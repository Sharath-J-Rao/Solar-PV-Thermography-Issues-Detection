"""Annotation workspace backend: class taxonomy, orthomosaic tiling and dataset export.

Tiles are rendered with the same functions the inference pipeline uses
(`make_tile_windows`, `read_raster_window`, `_to_rgb_uint8`, `_pad_tile`), so a tile
that is annotated is pixel-identical to a tile the detector later sees.
"""
from __future__ import annotations
import logging

import json
import os
import math
import re
import shutil
import sqlite3
from bisect import bisect_right
from datetime import datetime, timezone
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any

from typing import TYPE_CHECKING
from pydantic import BaseModel, Field

from .config import canonical_class_taxonomy
from .ingest import inspect_asset
from .tiling import TileWindow, make_tile_windows

if TYPE_CHECKING:
    from fastapi import APIRouter


def load_annotation_classes() -> dict[str, Any]:
    """Backward-compatible access to the canonical 41-class taxonomy.

    Older annotation callers use this function name. Keep one taxonomy parser
    in thermoai.config and expose its canonical document here for compatibility.
    """
    return canonical_class_taxonomy()

_TILE_ID = re.compile(r"^r(\d{4,})_c(\d{4,})$")


class AnnotationError(ValueError):
    """Domain exception raised for annotation error failures."""
    pass


# ---------------------------------------------------------------- tiling helpers

@lru_cache(maxsize=8)
def _inspect_cached(path: str, mtime_ns: int, size: int):
    # Annotation previews need raster metadata, not a synchronous full-file digest.
    return inspect_asset(path, calculate_hash=False)


def _inspect(path: str):
    p = Path(path)
    try:
        st = p.stat()
    except OSError as exc:
        raise AnnotationError(f"Cannot access asset: {exc}") from exc
    return _inspect_cached(str(p), st.st_mtime_ns, st.st_size)


@lru_cache(maxsize=4)
def _grid(width: int, height: int, tw: int, th: int, overlap: float):
    windows = tuple(make_tile_windows(width, height, overlap_fraction=overlap, tile_width=tw, tile_height=th))
    xs = sorted({w.x_off for w in windows})
    ys = sorted({w.y_off for w in windows})
    return windows, xs, ys


def _window(info, tile_id: str, tw: int, th: int, overlap: float) -> TileWindow:
    windows, xs, ys = _grid(info.width, info.height, tw, th, overlap)
    if str(tile_id).strip().isdigit():
        idx = int(str(tile_id).strip())
        if idx < 0 or idx >= len(windows):
            raise AnnotationError(f"Tile index {idx} is outside 0..{len(windows) - 1}")
        return windows[idx]
    m = _TILE_ID.match(str(tile_id))
    if not m:
        raise AnnotationError(f"Invalid tile id: {tile_id}")
    row, col = int(m.group(1)), int(m.group(2))
    if row >= len(ys) or col >= len(xs):
        raise AnnotationError(f"Tile {tile_id} is outside the {len(ys)}x{len(xs)} grid")
    win = windows[row * len(xs) + col]
    if win.tile_id != tile_id:  # defensive: grid order must match the id scheme
        raise AnnotationError(f"Tile grid mismatch for {tile_id}")
    return win


def _render_tile_png_with_reader(info, win: TileWindow, read_window, value_range) -> bytes:
    """Render one tile using a caller-owned reader, allowing export workers to reuse handles."""
    from PIL import Image
    from .inference import _pad_tile, _to_rgb_uint8

    arr, valid = read_window(win.x_off, win.y_off, win.width, win.height)
    rgb = _pad_tile(
        _to_rgb_uint8(arr, valid, value_range=value_range, channel_first=(info.kind == "raster")), win
    )
    buf = BytesIO()
    # HR-63-BATCH-PERF: Fast lossless zlib level 1 cuts 1024x1024 PNG encode latency ~4x with identical pixels.
    Image.fromarray(rgb).save(buf, format="PNG", compress_level=1)
    return buf.getvalue()


def render_tile_png(path: str, win: TileWindow, *, kind: str | None = None) -> bytes:
    """Execute render tile png."""
    from .inference import _open_asset_window_reader

    info = _inspect(path)
    if kind and info.kind != kind:
        raise AnnotationError(f"Requested asset kind {kind!r} does not match detected kind {info.kind!r}")
    with _open_asset_window_reader(Path(path), info) as (read_window, value_range):
        return _render_tile_png_with_reader(info, win, read_window, value_range)


def _write_annotation_tiles_bounded(info, windows, tile_indices, image_root: Path, stem: str, *, workers: int = 4) -> None:
    """Render dataset tiles in parallel with one independent, reused reader per worker."""
    from concurrent.futures import ThreadPoolExecutor
    from .inference import _open_asset_window_reader

    selected = list(tile_indices)
    if not selected:
        return
    worker_count = min(max(1, int(workers)), len(selected))
    chunks = [selected[index::worker_count] for index in range(worker_count)]

    def write_chunk(indices):
        # Each worker owns its own Rasterio/Pillow reader; handles are never shared.
        with _open_asset_window_reader(Path(info.path), info) as (read_window, value_range):
            for tile_index in indices:
                win = windows[tile_index]
                output = image_root / f"{stem}_{win.tile_id}.png"
                output.write_bytes(_render_tile_png_with_reader(info, win, read_window, value_range))

    with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="annotation-raster-reader") as pool:
        futures = [pool.submit(write_chunk, chunk) for chunk in chunks]
        for future in futures:
            future.result()


def auto_lift_crushed_dark_rgb(rgb: Any, valid_2d: Any | None = None) -> Any:
    """Auto-stretch only genuinely crushed near-black thermal previews (92nd percentile < 42) while keeping normal rasters untouched."""
    import numpy as np
    arr = np.asarray(rgb, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] < 3 or arr.size == 0:
        return arr
    h, w = arr.shape[:2]
    if h < 16 or w < 16:
        return arr
    interior = np.ones((h, w), dtype=bool) if valid_2d is None else np.asarray(valid_2d, dtype=bool).copy()
    zero_px = np.all(arr[:, :, :3] <= 1, axis=2)
    edge = np.zeros((h, w), dtype=bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    if np.count_nonzero(edge & zero_px) >= 0.20 * np.count_nonzero(edge):
        col = np.zeros((h, w), dtype=bool)
        q = [tuple(int(x) for x in pt) for pt in np.argwhere(edge & zero_px)]
        for rs, cs in q:
            col[rs, cs] = True
        qi = 0
        while qi < len(q):
            cr, cc = q[qi]
            qi += 1
            for nr, nc in ((cr - 1, cc), (cr + 1, cc), (cr, cc - 1), (cr, cc + 1)):
                if 0 <= nr < h and 0 <= nc < w and not col[nr, nc] and zero_px[nr, nc]:
                    col[nr, nc] = True
                    q.append((nr, nc))
        if np.count_nonzero(interior & ~col) >= 32:
            interior &= ~col
    if np.count_nonzero(interior) < 32:
        return arr
    luma = arr[:, :, :3].max(axis=2)[interior]
    p1, p92, p995 = (float(v) for v in np.percentile(luma, (1.0, 92.0, 99.5)))
    if p92 >= 42.0 or (p995 <= 1.0 and p92 <= 1.0):
        return arr
    work = arr[:, :, :3].astype(np.float32)
    lo = max(0.0, p1 - 3.0) if p1 > 1.0 else 0.0
    hi = max(p995, lo + 6.0)
    stretched = np.clip((work - lo) / (hi - lo), 0.0, 1.0)
    med = max(0.012, float(np.median(stretched[interior])))
    if med < 0.26:
        gamma = max(0.20, min(0.85, math.log(0.38) / math.log(med)))
        stretched = np.power(stretched, gamma)
    out = np.clip(np.round(stretched * 255.0), 0, 255).astype(np.uint8)
    out[~interior] = 0
    return out


def enhance_display_rgb_uint8(rgb: Any, valid_2d: Any | None = None) -> Any:
    """Stretch dark / low-contrast thermal uint8 previews & XYZ tiles while preserving NoData/collar black."""
    import numpy as np
    arr = np.asarray(rgb, dtype=np.uint8)
    if arr.ndim != 3 or arr.shape[2] < 3 or arr.size == 0:
        return arr
    h, w = arr.shape[:2]
    interior = np.ones((h, w), dtype=bool) if valid_2d is None else np.asarray(valid_2d, dtype=bool).copy()
    if h >= 8 and w >= 8:
        zero_px = np.all(arr[:, :, :3] <= 2, axis=2)
        white_px = np.all(arr[:, :, :3] >= 253, axis=2)
        edge = np.zeros((h, w), dtype=bool)
        edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
        for cand_m in (zero_px, white_px):
            if np.count_nonzero(edge & cand_m) >= 0.20 * np.count_nonzero(edge):
                col = np.zeros((h, w), dtype=bool)
                q = [tuple(int(x) for x in pt) for pt in np.argwhere(edge & cand_m)]
                for rs, cs in q:
                    col[rs, cs] = True
                qi = 0
                while qi < len(q):
                    cr, cc = q[qi]
                    qi += 1
                    for nr, nc in ((cr - 1, cc), (cr + 1, cc), (cr, cc - 1), (cr, cc + 1)):
                        if 0 <= nr < h and 0 <= nc < w and not col[nr, nc] and cand_m[nr, nc]:
                            col[nr, nc] = True
                            q.append((nr, nc))
                if np.count_nonzero(interior & ~col) >= 16:
                    interior &= ~col
    if np.count_nonzero(interior) < 8:
        return arr
    work = arr[:, :, :3].astype(np.float32)
    samples = work[interior]
    lo, hi = float(np.percentile(samples, 1.0)), float(np.percentile(samples, 99.5))
    out = arr[:, :, :3].copy()
    if hi > lo + 1e-3:
        stretched = np.clip((work - lo) / (hi - lo), 0.0, 1.0)
        med = float(np.median(stretched[interior]))
        if 0.005 < med < 0.28:
            gamma = max(0.45, min(0.85, math.log(0.42) / math.log(med)))
            stretched = np.power(stretched, gamma)
        out_u8 = np.clip(np.round(stretched * 255.0), 0, 255).astype(np.uint8)
        out_u8[~interior] = 0
        out = out_u8
    try:
        from .thermal_contrast import apply_thermal_contrast_normalization
        out = apply_thermal_contrast_normalization(out, valid_mask=interior, method="clahe")
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal fallback at line 235", exc_info=True)
    return out


def render_overview_png(path: str, width: int, height: int, max_side: int, *, enhance: bool = False) -> bytes:
    """Render a bounded bilinear overview for either GeoTIFF/raster or ordinary image assets."""
    from PIL import Image

    scale = min(1.0, max_side / max(width, height))
    ow, oh = max(1, round(width * scale)), max(1, round(height * scale))
    source_path = Path(path)
    # HR-64-HYBRID-RAM-LOADER: Slice & downsample overview directly from the active 1-site RAM cache when preloaded!
    if source_path.suffix.lower() in {".tif", ".tiff", ".btf", ".mbtiles"}:
        try:
            from .inference import get_cached_in_memory_orthomosaic
            cached_mem = get_cached_in_memory_orthomosaic(source_path)
        except Exception:
            cached_mem = None
        if cached_mem is not None:
            c_rgb, c_val = cached_mem
            eff_rgb = enhance_display_rgb_uint8(c_rgb, c_val) if enhance else auto_lift_crushed_dark_rgb(c_rgb, c_val)
            preview = Image.fromarray(eff_rgb).resize((ow, oh), Image.Resampling.BILINEAR)
            buf = BytesIO()
            preview.save(buf, format="PNG", compress_level=1)
            return buf.getvalue()
    if source_path.suffix.lower() in {".tif", ".tiff", ".btf", ".mbtiles"}:
        import numpy as np
        import rasterio
        from rasterio.enums import Resampling
        from .inference import raster_window_to_rgb, get_raster_display_profile, _apply_raster_display_scaling

        indexes, value_range, palette_values = get_raster_display_profile(source_path)
        ov_resampling = Resampling.nearest if palette_values is not None else Resampling.bilinear
        with rasterio.open(source_path) as ds:
            data = ds.read(indexes=list(indexes), out_shape=(len(indexes), oh, ow),
                           resampling=ov_resampling, masked=True)
            dataset_valid = ds.dataset_mask(out_shape=(oh, ow), resampling=Resampling.nearest) > 0
            values = np.asarray(data.data)
            if palette_values is None:
                values = _apply_raster_display_scaling(values, indexes, ds.scales, ds.offsets)
        valid = ~np.ma.getmaskarray(data)
        valid &= dataset_valid[None, :, :] & np.isfinite(values)
        rgb = raster_window_to_rgb(
            values, valid, value_range, palette_values, channel_first=True
        )
        if palette_values is None:
            eff_valid_2d = dataset_valid & np.any(valid, axis=0)
            rgb = enhance_display_rgb_uint8(rgb, eff_valid_2d) if enhance else auto_lift_crushed_dark_rgb(rgb, eff_valid_2d)
        preview = Image.fromarray(rgb)
    else:
        with Image.open(source_path) as source:
            if source.mode in {"I", "F"} or source.mode.startswith("I;16"):
                import numpy as np
                from .vlm_review import _scale_channel
                scaled = _scale_channel(np.asarray(source, dtype=np.float32))
                preview = Image.fromarray(scaled, mode="L").convert("RGB")
                preview.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            else:
                source.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
                preview = source.convert("RGB").copy()
        if enhance:
            import numpy as np
            preview = Image.fromarray(enhance_display_rgb_uint8(np.asarray(preview)))

    buf = BytesIO()
    preview.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------- export

class LabelIn(BaseModel):
    """Validated request/response schema for label in."""
    class_id: int
    points: list[list[float]]


class ExportRequest(BaseModel):
    """Validated request/response schema for export request."""
    asset_path: str = Field(min_length=1)
    out_dir: str = Field(min_length=1)
    tile_width: int = Field(default=1024, ge=64, le=4096)
    tile_height: int = Field(default=1024, ge=64, le=4096)
    overlap: float = Field(default=0.2, ge=0.0, le=0.5)
    labels: list[LabelIn] = Field(default_factory=list, max_length=200000)
    reviewed_tile_ids: list[str] = Field(default_factory=list, max_length=500000)
    # These optional fields let the existing annotation exporter create a reviewed-miss
    # source without introducing a second crop/label/YAML implementation.
    training_only: bool = False
    reviewed_missed_issues: bool = False
    confirmed_positive_feedback: bool = False
    known_active_classes: list[int] = Field(default_factory=list, max_length=41)
    module_type: str | None = Field(default=None, max_length=40)
    consolidate_classes: bool = True
    review_annotation_id: str | None = Field(default=None, max_length=80)
    single_tile_per_label: bool = False


def _axis_hits(starts: list[int], size: int, total: int, lo: float, hi: float) -> list[int]:
    hits = []
    for i in range(bisect_right(starts, lo) - 1, -1, -1):
        s = starts[i]
        if s + size < hi:
            break
        if s + min(size, total - s) >= hi:
            hits.append(i)
    return hits


def export_dataset(req: ExportRequest, taxonomy: dict[str, Any]) -> dict[str, Any]:
    """Execute export dataset."""
    info = _inspect(req.asset_path)
    W, H = info.width, info.height
    by_id = {int(c["class_id"]): c for c in taxonomy["classes"]}
    by_model_idx = {int(c["model_index"]): c for c in taxonomy["classes"]}
    windows, xs, ys = _grid(W, H, req.tile_width, req.tile_height, req.overlap)
    cols = len(xs)

    norm_export_mt: str | None = None
    excl_export_names: frozenset[str] = frozenset()
    if req.module_type and str(req.module_type).strip() and str(req.module_type).strip().casefold() != "auto":
        try:
            from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, consolidate_class_index_for_technology, normalize_module_type
            norm_export_mt = normalize_module_type(str(req.module_type), allow_mixed=False)
            excl_export_names = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_export_mt, frozenset())
        except ValueError:
            norm_export_mt = None

    normalized_labels: list[LabelIn] = []
    for i, lab in enumerate(req.labels):
        cid_val = int(lab.class_id)
        if cid_val not in by_id and cid_val in by_model_idx:
            cid_val = int(by_model_idx[cid_val]["class_id"])
        if cid_val not in by_id:
            raise AnnotationError(f"Label {i + 1}: class_id {lab.class_id} is not in the annotation taxonomy")
        cls_obj = by_id[cid_val]
        if norm_export_mt in {"crystalline_silicon", "thin_film"} and str(cls_obj["name"]) in excl_export_names:
            raise AnnotationError(
                f"Label {i + 1}: class '{cls_obj['name']}' is not applicable to {norm_export_mt} PV modules."
            )
        if norm_export_mt in {"crystalline_silicon", "thin_film"} and req.consolidate_classes:
            mapped_midx = consolidate_class_index_for_technology(int(cls_obj["model_index"]), norm_export_mt, consolidate=True)
            cid_val = int(by_model_idx[mapped_midx]["class_id"])
        if len(lab.points) != 4 or any(len(p) != 2 or not all(math.isfinite(v) for v in p) for p in lab.points):
            raise AnnotationError(f"Label {i + 1}: expected 4 finite [x, y] corner points")
        normalized_labels.append(LabelIn(class_id=cid_val, points=lab.points))
    req = req.model_copy(update={"labels": normalized_labels})

    # Keep every export on the same full taxonomy index order. If each dataset
    # only included classes observed in that orthomosaic, a parent-folder merge
    # could silently mix class 0 from one site with a different class 0 at another.
    taxonomy_classes = sorted(taxonomy["classes"], key=lambda item: int(item["model_index"]))
    model_index = {int(item["class_id"]): int(item["model_index"]) for item in taxonomy_classes}
    used = sorted({lab.class_id for lab in req.labels})
    raw_req_active = [int(value) for value in req.known_active_classes]
    if norm_export_mt in {"crystalline_silicon", "thin_film"} and raw_req_active:
        from .module_types import consolidate_class_index_for_technology
        remapped_req_active = []
        for act_idx in raw_req_active:
            if act_idx in by_model_idx and str(by_model_idx[act_idx]["name"]) in excl_export_names:
                continue
            remapped_req_active.append(
                consolidate_class_index_for_technology(act_idx, norm_export_mt, consolidate=bool(req.consolidate_classes))
            )
        requested_active = sorted(set(remapped_req_active))
    else:
        requested_active = sorted(set(raw_req_active))
    valid_indices = set(model_index.values())
    if any(index not in valid_indices for index in requested_active):
        raise AnnotationError("known_active_classes contains an index outside the canonical 41-class taxonomy.")
    label_indices = {model_index[cid] for cid in used}
    if req.training_only and not (req.reviewed_missed_issues or req.confirmed_positive_feedback):
        raise AnnotationError("Training-only annotation exports must be marked as reviewed missed issues or confirmed positive feedback.")
    if req.reviewed_missed_issues and not req.training_only:
        raise AnnotationError("Reviewed missed-issue sources must be training-only.")
    if req.reviewed_missed_issues and not label_indices:
        raise AnnotationError("A reviewed missed-issue dataset must contain at least one labelled issue.")
    if requested_active and not label_indices.issubset(set(requested_active)):
        raise AnnotationError("The active supervision mask does not include every label class in this export.")
    if req.reviewed_missed_issues and len(requested_active) != 1:
        raise AnnotationError("Each reviewed-missed-issue source must activate exactly its annotated class.")

    from shapely.geometry import Polygon, box
    per_tile: dict[int, list[tuple[int, list[list[float]]]]] = {}
    partial_tile_indices: set[int] = set()
    unassigned: list[dict[str, Any]] = []
    for i, lab in enumerate(req.labels):
        px = [p[0] for p in lab.points]
        py = [p[1] for p in lab.points]
        _area = 0.5 * abs(sum(px[k] * py[(k + 1) % 4] - px[(k + 1) % 4] * py[k] for k in range(4)))
        polygon = Polygon(lab.points)
        reason = None
        if not polygon.is_valid or polygon.area < 1.0:
            reason = "degenerate or invalid OBB polygon"
        else:
            outside_source = min(px) < 0 or min(py) < 0 or max(px) > W or max(py) > H
            eff_points = lab.points
            if outside_source:
                # HR-89-EDGE-CROP-PADDING: Clamp edge-touching manual OBBs that overlap the image instead of discarding them.
                img_box = box(0.0, 0.0, float(W), float(H))
                overlap_poly = polygon.intersection(img_box)
                if overlap_poly.is_empty or float(overlap_poly.area) < 1.0:
                    reason = "outside raster bounds; entire OBB discarded"
                else:
                    eff_points = [[min(float(W), max(0.0, float(x_v))), min(float(H), max(0.0, float(y_v)))] for x_v, y_v in lab.points]
                    px = [p[0] for p in eff_points]
                    py = [p[1] for p in eff_points]
                    outside_source = False
            if not outside_source:
                cx = _axis_hits(xs, req.tile_width, W, min(px), max(px))
                cy = _axis_hits(ys, req.tile_height, H, min(py), max(py))
                if not cx or not cy:
                    if req.reviewed_missed_issues and req.single_tile_per_label:
                        cx_mid = 0.5 * (min(px) + max(px))
                        cy_mid = 0.5 * (min(py) + max(py))
                        x_off_c = max(0, min(max(0, W - req.tile_width), int(round(cx_mid - req.tile_width / 2.0))))
                        y_off_c = max(0, min(max(0, H - req.tile_height), int(round(cy_mid - req.tile_height / 2.0))))
                        win_w = min(req.tile_width, W - x_off_c)
                        win_h = min(req.tile_height, H - y_off_c)
                        centered_win = TileWindow(
                            tile_id=f"r{y_off_c:05d}_c{x_off_c:05d}",
                            x_off=x_off_c,
                            y_off=y_off_c,
                            width=win_w,
                            height=win_h,
                            tile_width=req.tile_width,
                            tile_height=req.tile_height,
                            pad_right=req.tile_width - win_w,
                            pad_bottom=req.tile_height - win_h,
                            source_width=W,
                            source_height=H,
                        )
                        windows = (*windows, centered_win)
                        centered_idx = len(windows) - 1
                        clipped_pts = [
                            [min(float(x_off_c + win_w), max(float(x_off_c), float(x_v))),
                             min(float(y_off_c + win_h), max(float(y_off_c), float(y_v)))]
                            for x_v, y_v in eff_points
                        ]
                        per_tile.setdefault(centered_idx, []).append((lab.class_id, clipped_pts))
                    else:
                        reason = "does not fit entirely inside any single tile"
                else:
                    candidates = [r * cols + c for r in cy for c in cx]
                    if req.single_tile_per_label:
                        # Select the tile with the greatest minimum edge margin around
                        # this OBB. This prevents duplicate copies of one reviewer issue.
                        center_x = sum(px) / len(px)
                        center_y = sum(py) / len(py)
                        def tile_margin(tile_index: int) -> tuple[float, float]:
                            win = windows[tile_index]
                            left = min(px) - win.x_off
                            top = min(py) - win.y_off
                            right = win.x_off + win.width - max(px)
                            bottom = win.y_off + win.height - max(py)
                            return (min(left, top, right, bottom), -abs(center_x - (win.x_off + win.width / 2)) - abs(center_y - (win.y_off + win.height / 2)))
                        chosen = max(candidates, key=tile_margin)
                        per_tile.setdefault(chosen, []).append((lab.class_id, lab.points))
                    else:
                        for tile_index in candidates:
                            per_tile.setdefault(tile_index, []).append((lab.class_id, lab.points))

            # Do not export a tile containing only a cropped fragment of this issue.
            # Also suppress it when another valid issue is present on the same tile;
            # otherwise the cropped fragment would become an unlabelled defect.
            min_x, max_x = min(px), max(px)
            min_y, max_y = min(py), max(py)
            for r, y in enumerate(ys):
                valid_h = min(req.tile_height, H - y)
                if y >= max_y or y + valid_h <= min_y:
                    continue
                for c, x in enumerate(xs):
                    valid_w = min(req.tile_width, W - x)
                    if x >= max_x or x + valid_w <= min_x:
                        continue
                    tile_index = r * cols + c
                    tile_extent = box(x, y, x + valid_w, y + valid_h)
                    intersection = polygon.intersection(tile_extent)
                    if intersection.is_empty or intersection.area <= 1e-6:
                        continue
                    if outside_source or not tile_extent.covers(polygon):
                        partial_tile_indices.add(tile_index)
        if reason:
            unassigned.append({"label_number": i + 1, "class_name": by_id[lab.class_id]["name"],
                                "class_display_name": by_id[lab.class_id]["display_name"], "reason": reason})

    # A partially intersected tile is never exported, even when it also contains
    # another valid labelled issue; this avoids teaching YOLO that a cropped defect
    # fragment is background. Empty tiles are never generated as negatives here.
    for tile_index in partial_tile_indices:
        per_tile.pop(tile_index, None)
    used = sorted({class_id for tile_items in per_tile.values() for class_id, _ in tile_items})

    # Marking a tile reviewed is a review-workflow action, not permission to
    # create an implicit background training sample. Only tiles with valid OBBs export.
    if not per_tile:
        raise AnnotationError(
            "No fully in-bounds labelled tiles are available to export. Reviewed/empty tiles are not exported as negatives. "
            "Register background images explicitly under Train → Negative Samples."
        )

    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(req.asset_path).stem) or "asset"
    root = Path(req.out_dir) / f"{stem}_dataset"
    if root.exists():
        raise FileExistsError(f"Output folder already exists: {root}. Choose another location or remove it first.")
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()

    tiles_meta: list[dict[str, Any]] = []
    labelled = negatives = instances = 0
    tile_indices = sorted(per_tile)
    # Reuse one independent open reader per worker instead of reopening a multi-GB
    # orthomosaic for every tile; bounded parallelism keeps memory and file handles capped.
    _write_annotation_tiles_bounded(info, windows, tile_indices, root / "images", stem, workers=4)
    for idx in tile_indices:
        win = windows[idx]
        items = per_tile.get(idx, [])
        name = f"{stem}_{win.tile_id}"
        image_path = root / "images" / f"{name}.png"
        crs_value = getattr(info, "crs_wkt", None) or info.crs
        if crs_value and info.transform:
            from .georeference import write_png_georeference
            write_png_georeference(image_path, info.transform, crs_value, win.x_off, win.y_off)
        lines = []
        for cid, pts in items:
            coords = []
            for x, y in pts:
                coords.append(f"{min(1.0, max(0.0, (x - win.x_off) / win.tile_width)):.6f}")
                coords.append(f"{min(1.0, max(0.0, (y - win.y_off) / win.tile_height)):.6f}")
            lines.append(f"{model_index[cid]} " + " ".join(coords))
        (root / "labels" / f"{name}.txt").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        labelled += 1 if items else 0
        negatives += 0 if items else 1
        instances += len(items)
        tiles_meta.append({"tile_id": win.tile_id, "x_off": win.x_off, "y_off": win.y_off,
                           "valid_width": win.width, "valid_height": win.height,
                           "image_path": str(image_path.resolve()),
                           "label_path": str((root / "labels" / f"{name}.txt").resolve()),
                           "labels": len(items), "negative": not items})

    mapping = [
        {"model_index": int(item["model_index"]), "class_id": int(item["class_id"]), "name": item["name"],
         "display_name": item["display_name"], "color": item["color"], "group": item["group"]}
        for item in taxonomy_classes
    ]
    names_yaml = "\n".join(f"  {m['model_index']}: {json.dumps(m['name'], ensure_ascii=False)}" for m in mapping)
    yaml_fields = []
    if req.training_only:
        yaml_fields.append("training_only: true")
    if req.reviewed_missed_issues:
        yaml_fields.append("reviewed_missed_issues: true")
    elif req.confirmed_positive_feedback:
        yaml_fields.append("reviewed_missed_issues: false")
        yaml_fields.append("confirmed_positive_feedback: true")
    if requested_active:
        yaml_fields.append("known_active_classes: [" + ", ".join(str(value) for value in requested_active) + "]")
    if req.module_type and str(req.module_type).strip():
        try:
            from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type, resolve_technology_class_consolidation
            norm_mt = normalize_module_type(str(req.module_type), allow_mixed=False)
            yaml_fields.append("module_type: " + json.dumps(norm_mt))
            excl_m = sorted(MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_mt, frozenset()))
            yaml_fields.append("known_absent_classes: " + json.dumps(excl_m))
            if req.consolidate_classes:
                _t_cls, rem_src = resolve_technology_class_consolidation(norm_mt)
                rem_abs = sorted(set(rem_src) - set(excl_m))
                if rem_abs:
                    yaml_fields.append("remapped_absent_classes: " + json.dumps(rem_abs))
        except ValueError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 578")
    if req.review_annotation_id:
        yaml_fields.append("review_annotation_id: " + json.dumps(req.review_annotation_id))
    yaml_extra = "\n".join(yaml_fields)
    (root / "data.yaml").write_text(
        "# Generated by HelioRise — Solar PV Thermography Workstation annotation export.\n"
        + ("# This reviewer-derived source is training-only; it is excluded from validation.\n" if req.training_only else "")
        + f"path: {json.dumps(root.resolve().as_posix(), ensure_ascii=False)}\ntrain: images\nval: images\nnc: {len(mapping)}\nnames:\n{names_yaml}\n"
        + (yaml_extra + "\n" if yaml_extra else ""),
        encoding="utf-8")
    (root / "export_manifest.json").write_text(json.dumps({
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "asset_path": info.path, "asset_sha256": info.sha256, "asset_size_px": [W, H],
        "native_crs": info.crs, "native_crs_wkt": getattr(info, "crs_wkt", None),
        "native_transform": list(info.transform) if info.transform else None,
        "tile_width": req.tile_width, "tile_height": req.tile_height, "overlap": req.overlap,
        "taxonomy_name": taxonomy["name"], "taxonomy_schema_version": taxonomy["schema_version"],
        "taxonomy_hash": taxonomy["hash"], "num_classes": len(mapping),
        "training_only": bool(req.training_only),
        "reviewed_missed_issues": bool(req.reviewed_missed_issues),
        "confirmed_positive_feedback": bool(req.confirmed_positive_feedback),
        "known_active_classes": requested_active,
        "module_type": (req.module_type if req.module_type else None),
        "review_annotation_id": req.review_annotation_id,
        "classes_used": [{"class_id": int(cid), "class_name": by_id[cid]["name"],
                          "class_display_name": by_id[cid]["display_name"]} for cid in used],
        "tiles": tiles_meta, "unassigned_labels": unassigned,
        "labels_source_px": [{"class_id": lbl.class_id, "class_name": by_id[lbl.class_id]["name"],
                              "class_display_name": by_id[lbl.class_id]["display_name"],
                              "points": lbl.points} for lbl in req.labels],
    }, indent=2), encoding="utf-8")

    return {"dataset_dir": str(root.resolve()), "data_yaml": str((root / "data.yaml").resolve()),
            "tiles_written": len(tiles_meta), "labelled_tiles": labelled, "negative_tiles": negatives,
            "labels_total": len(req.labels), "label_instances_written": instances,
            "image_paths": [item["image_path"] for item in tiles_meta],
            "label_paths": [item["label_path"] for item in tiles_meta],
            "training_only": bool(req.training_only),
            "reviewed_missed_issues": bool(req.reviewed_missed_issues),
            "known_active_classes": requested_active,
            "taxonomy_hash": taxonomy["hash"], "num_classes": len(mapping),
            "unassigned_count": len(unassigned), "unassigned": unassigned[:25], "classes": mapping}


def _normalize_export_asset_path(asset_path: str | Path | None) -> str:
    if not asset_path or not str(asset_path).strip():
        return ""
    return str(Path(str(asset_path)).expanduser().resolve(strict=False)).replace("\\", "/").casefold()


def _review_export_db(root: Path) -> sqlite3.Connection:
    """Open the small SQLite index used for reviewer-derived dataset exports."""
    root.mkdir(parents=True, exist_ok=True)
    from .core.sqlite import open_tuned_sqlite
    connection = open_tuned_sqlite(root / ".review_export_index.sqlite3", busy_timeout_ms=30000, wal=True, row_factory=sqlite3.Row)
    connection.execute("""CREATE TABLE IF NOT EXISTS review_export_index (
        annotation_id TEXT PRIMARY KEY,
        manifest_path TEXT NOT NULL UNIQUE,
        data_yaml_path TEXT NOT NULL,
        asset_sha256 TEXT,
        class_index INTEGER,
        created_utc TEXT,
        asset_path_norm TEXT,
        issues_sha256 TEXT
    )""")
    # HR-67-SQLITE-PURGE: Idempotently add indexed asset_path_norm & issues_sha256 columns to pre-existing DBs.
    existing_cols = {str(r[1]) for r in connection.execute("PRAGMA table_info(review_export_index)").fetchall()}
    if "asset_path_norm" not in existing_cols:
        connection.execute("ALTER TABLE review_export_index ADD COLUMN asset_path_norm TEXT")
    if "issues_sha256" not in existing_cols:
        connection.execute("ALTER TABLE review_export_index ADD COLUMN issues_sha256 TEXT")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_review_export_created ON review_export_index(created_utc)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_review_export_asset_path ON review_export_index(asset_path_norm)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_review_export_asset_sha ON review_export_index(asset_sha256)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_review_export_asset_issues ON review_export_index(asset_path_norm, issues_sha256)")
    connection.execute("""CREATE TABLE IF NOT EXISTS review_export_index_meta (
        key TEXT PRIMARY KEY, value TEXT NOT NULL
    )""")
    connection.commit()
    return connection


def _bootstrap_review_export_index(root: Path) -> None:
    """Import legacy export manifests once and backfill asset_path_norm/issues_sha256 once; later lookups use SQLite only."""
    connection = _review_export_db(root)
    try:
        ready = connection.execute(
            "SELECT value FROM review_export_index_meta WHERE key='legacy_scan_complete'"
        ).fetchone()
        if not (ready and ready["value"] == "1"):
            for manifest_path in root.glob("class_*/**/export_manifest.json"):
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    annotation_id = str(manifest.get("review_annotation_id") or "")
                    if not annotation_id or manifest.get("training_only") is not True or not (manifest.get("reviewed_missed_issues") is True or manifest.get("confirmed_positive_feedback") is True):
                        continue
                    active = manifest.get("known_active_classes") or []
                    class_index = int(active[0]) if len(active) == 1 else None
                    ap_norm = _normalize_export_asset_path(manifest.get("asset_path"))
                    iss_sha = str(manifest.get("issues_sha256") or "").strip().lower() or None
                    connection.execute(
                        """INSERT OR IGNORE INTO review_export_index
                        (annotation_id, manifest_path, data_yaml_path, asset_sha256, class_index, created_utc, asset_path_norm, issues_sha256)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (annotation_id, str(manifest_path.resolve()),
                         str((manifest_path.parent / "data.yaml").resolve()),
                         manifest.get("asset_sha256"), class_index, manifest.get("created_utc"),
                         ap_norm or None, iss_sha),
                    )
                except (OSError, json.JSONDecodeError, TypeError, ValueError):
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/annotation.py:716", exc_info=True)
                    continue
            connection.execute(
                "INSERT OR REPLACE INTO review_export_index_meta(key,value) VALUES('legacy_scan_complete','1')"
            )
            connection.execute(
                "INSERT OR REPLACE INTO review_export_index_meta(key,value) VALUES('v2_asset_issues_backfill','1')"
            )
            connection.commit()
            return

        # One-time backfill for existing SQLite indexes created prior to v2.9.67.67
        backfilled = connection.execute(
            "SELECT value FROM review_export_index_meta WHERE key='v2_asset_issues_backfill'"
        ).fetchone()
        if not (backfilled and backfilled["value"] == "1"):
            missing_rows = connection.execute(
                "SELECT annotation_id, manifest_path FROM review_export_index WHERE asset_path_norm IS NULL"
            ).fetchall()
            updates: list[tuple[str | None, str | None, str]] = []
            for mrow in missing_rows:
                mp = Path(str(mrow["manifest_path"] or ""))
                ap_norm = ""
                iss_sha: str | None = None
                if mp.is_file():
                    try:
                        doc = json.loads(mp.read_text(encoding="utf-8"))
                        ap_norm = _normalize_export_asset_path(doc.get("asset_path"))
                        iss_sha = str(doc.get("issues_sha256") or "").strip().lower() or None
                    except (OSError, json.JSONDecodeError, TypeError, ValueError):
                        logging.getLogger(__name__).debug("Skipped unreadable review manifest metadata", exc_info=True)
                updates.append((ap_norm or "", iss_sha, str(mrow["annotation_id"])))
            if updates:
                connection.executemany(
                    "UPDATE review_export_index SET asset_path_norm=?, issues_sha256=? WHERE annotation_id=?",
                    updates,
                )
            connection.execute(
                "INSERT OR REPLACE INTO review_export_index_meta(key,value) VALUES('v2_asset_issues_backfill','1')"
            )
            connection.commit()
    finally:
        connection.close()


def _register_review_export(root: Path, manifest_path: Path) -> None:
    """Register one freshly written reviewed-miss dataset in the SQLite index."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    annotation_id = str(manifest.get("review_annotation_id") or "")
    if not annotation_id:
        return
    active = manifest.get("known_active_classes") or []
    class_index = int(active[0]) if len(active) == 1 else None
    ap_norm = _normalize_export_asset_path(manifest.get("asset_path")) or None
    iss_sha = str(manifest.get("issues_sha256") or "").strip().lower() or None
    connection = _review_export_db(root)
    try:
        connection.execute(
            """INSERT OR REPLACE INTO review_export_index
            (annotation_id, manifest_path, data_yaml_path, asset_sha256, class_index, created_utc, asset_path_norm, issues_sha256)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (annotation_id, str(manifest_path.resolve()),
             str((manifest_path.parent / "data.yaml").resolve()),
             manifest.get("asset_sha256"), class_index, manifest.get("created_utc"),
             ap_norm, iss_sha),
        )
        connection.commit()
    finally:
        connection.close()


def _review_export_rows(root: Path) -> list[sqlite3.Row]:
    _bootstrap_review_export_index(root)
    connection = _review_export_db(root)
    try:
        return connection.execute(
            "SELECT * FROM review_export_index ORDER BY created_utc, annotation_id"
        ).fetchall()
    finally:
        connection.close()


def _review_export_count(root: Path) -> int:
    _bootstrap_review_export_index(root)
    connection = _review_export_db(root)
    try:
        row = connection.execute("SELECT COUNT(*) AS count FROM review_export_index").fetchone()
        return int(row["count"] if row else 0)
    finally:
        connection.close()


def _resolve_review_export_mask_metadata(
    module_type: str | None,
    *,
    consolidate_classes: bool = True,
) -> tuple[str | None, list[str], list[str]]:
    """Resolve training-safe module_type (`crystalline_silicon` | `thin_film` | `other` | None) and absent masks."""
    raw = str(module_type or "").strip()
    if not raw:
        return None, [], []
    try:
        from .module_types import (
            MODULE_TYPE_EXCLUDED_CLASS_NAMES,
            normalize_module_type,
            resolve_technology_class_consolidation,
        )
        norm_mt = normalize_module_type(raw, allow_mixed=False)
    except ValueError:
        return None, [], []
    excl_m = sorted(MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_mt, frozenset()))
    rem_abs: list[str] = []
    if consolidate_classes and norm_mt in {"crystalline_silicon", "thin_film"}:
        _target, rem_src = resolve_technology_class_consolidation(norm_mt)
        rem_abs = sorted(set(rem_src) - set(excl_m))
    return norm_mt, excl_m, rem_abs


def export_reviewed_missed_issue(
    *, asset_path: str | Path, polygon: list[list[float]], class_id: int,
    class_index: int, output_root: str | Path, annotation_id: str,
    project_id: str, job_id: str, taxonomy: dict[str, Any] | None = None,
    oversample_missed: bool = True, module_type: str | None = None,
    consolidate_classes: bool = True,
) -> dict[str, Any]:
    """Export one existing manual OBB through the normal annotation tile exporter.

    There is intentionally no second crop/OBB/YAML writer for the review workflow.
    Stable sample identity makes repeat clicks idempotent; a changed correction with
    the same identity is rejected rather than creating a second sample.
    """
    from uuid import NAMESPACE_URL, uuid5
    from .config import canonical_class_taxonomy

    document = taxonomy or canonical_class_taxonomy()
    classes = sorted(document["classes"], key=lambda item: int(item["model_index"]))
    class_item = next((item for item in classes if int(item["class_id"]) == int(class_id)
                       and int(item["model_index"]) == int(class_index)), None)
    if class_item is None:
        raise AnnotationError("The supplied class_id and model_index do not match the canonical 41-class taxonomy.")
    client_id = str(annotation_id)
    if not re.fullmatch(r"(?:man|tp)-[A-Za-z0-9._-]{8,72}", client_id):
        raise AnnotationError("The annotation ID is not a valid existing manual Draw Box annotation ID.")
    source = Path(asset_path).expanduser().resolve(strict=True)
    info = _inspect(str(source))
    points = [[float(point[0]), float(point[1])] for point in polygon]
    if len(points) != 4 or any(len(point) != 2 or not all(math.isfinite(value) for value in point) for point in points):
        raise AnnotationError("The existing manual OBB must contain four finite source-image corner points.")
    if any(x < 0 or y < 0 or x > info.width or y > info.height for x, y in points):
        xs_o = [pt[0] for pt in points]
        ys_o = [pt[1] for pt in points]
        if max(xs_o) <= 0 or max(ys_o) <= 0 or min(xs_o) >= info.width or min(ys_o) >= info.height:
            raise AnnotationError("The existing manual OBB falls completely outside the original image bounds.")
        points = [[min(float(info.width), max(0.0, x)), min(float(info.height), max(0.0, y))] for x, y in points]
    # The UUID is stable for this manual box, source asset, project and inference job.
    identity = "|".join((str(project_id), str(job_id), info.sha256 or str(source), client_id))
    sample_id = uuid5(NAMESPACE_URL, identity).hex
    safe_class = re.sub(r"[^a-z0-9]+", "_", str(class_item["name"]).casefold()).strip("_") or "class"
    resolved_root = Path(output_root).expanduser().resolve()
    sample_parent = resolved_root / f"class_{int(class_index):02d}_{safe_class}" / sample_id
    _dataset_dir = sample_parent / f"{source.stem}_dataset"

    # One initial migration imports legacy manifests; repeat lookups are indexed in SQLite.
    _bootstrap_review_export_index(resolved_root)
    connection = _review_export_db(resolved_root)
    try:
        indexed = connection.execute(
            "SELECT manifest_path FROM review_export_index WHERE annotation_id=?", (client_id,)
        ).fetchone()
        manifest_path = Path(indexed["manifest_path"]) if indexed else None
    finally:
        connection.close()
    had_existing = manifest_path is not None
    if manifest_path is not None and manifest_path.is_file():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}
        old_labels = existing.get("labels_source_px") or []
        old_active = sorted(int(value) for value in existing.get("known_active_classes") or [])
        norm_mt_single, _excl_s, _rem_s = _resolve_review_export_mask_metadata(
            module_type, consolidate_classes=consolidate_classes
        )
        same_sample = (
            existing.get("review_annotation_id") == client_id
            and existing.get("asset_sha256") == info.sha256
            and len(old_labels) == 1
            and int(old_labels[0].get("class_id", -1)) == int(class_id)
            and old_labels[0].get("points") == points
            and old_active == [int(class_index)]
            and existing.get("training_only") is True
            and bool(existing.get("reviewed_missed_issues")) == bool(oversample_missed)
            and (norm_mt_single is None or existing.get("module_type") == norm_mt_single)
        )
        if same_sample:
            tile = next((item for item in existing.get("tiles", []) if int(item.get("labels", 0)) > 0), None)
            existing_dir = manifest_path.parent
            if tile and Path(tile.get("image_path", "")).is_file() and Path(tile.get("label_path", "")).is_file():
                return {
                    "annotation_id": client_id, "sample_id": sample_id,
                    "dataset_dir": str(existing_dir), "dataset_yaml": str((existing_dir / "data.yaml").resolve()),
                    "image_path": tile["image_path"], "label_path": tile["label_path"],
                    "sample_count": _review_export_count(resolved_root),
                    "created": False, "updated": False,
                    "tiles_written": int(existing.get("tiles_written", 1)),
                    "active_class_indices": [int(class_index)], "training_only": True,
                }
        # Latest edit wins: remove the superseded sample directory (including across class changes)
        # so the updated geometry/class replaces the previous sample without leaving duplicates.
        try:
            old_sample_parent = manifest_path.resolve().parent.parent
            if resolved_root in old_sample_parent.parents and not old_sample_parent.is_symlink():
                shutil.rmtree(old_sample_parent, ignore_errors=True)
        except OSError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 842")

    if sample_parent.exists() and resolved_root in sample_parent.resolve().parents and not sample_parent.is_symlink():
        shutil.rmtree(sample_parent, ignore_errors=True)

    norm_mt_req, _, _ = _resolve_review_export_mask_metadata(
        module_type, consolidate_classes=consolidate_classes
    )
    req = ExportRequest(
        asset_path=str(source), out_dir=str(sample_parent), tile_width=1024, tile_height=1024,
        overlap=0.20, labels=[LabelIn(class_id=int(class_id), points=points)],
        training_only=True, reviewed_missed_issues=bool(oversample_missed), confirmed_positive_feedback=(not bool(oversample_missed)),
        known_active_classes=[int(class_index)], module_type=norm_mt_req,
        consolidate_classes=bool(consolidate_classes), review_annotation_id=client_id,
        single_tile_per_label=True,
    )
    exported = export_dataset(req, document)
    if int(exported.get("label_instances_written", 0)) != 1 or len(exported.get("image_paths") or []) != 1:
        raise AnnotationError("The existing annotation exporter did not create exactly one reviewed-miss sample. No duplicate sample was registered.")
    _register_review_export(resolved_root, Path(exported["dataset_dir"]) / "export_manifest.json")
    return {
        "annotation_id": client_id, "sample_id": sample_id,
        "dataset_dir": exported["dataset_dir"], "dataset_yaml": exported["data_yaml"],
        "image_path": exported["image_paths"][0], "label_path": exported["label_path" if "label_path" in exported else "label_paths"][0],
        "sample_count": _review_export_count(resolved_root),
        "created": not had_existing, "updated": had_existing,
        "tiles_written": exported["tiles_written"],
        "active_class_indices": [int(class_index)], "training_only": True,
    }


def delete_reviewed_missed_issue(*, output_root: str | Path, annotation_id: str) -> bool:
    """Remove a deleted or rejected manual/positive-feedback box from its review export folder and SQLite index."""
    client_id = str(annotation_id)
    if not re.fullmatch(r"(?:man|tp)-[A-Za-z0-9._-]{8,72}", client_id):
        return False
    resolved_root = Path(output_root).expanduser().resolve()
    if not resolved_root.is_dir():
        return False
    _bootstrap_review_export_index(resolved_root)
    connection = _review_export_db(resolved_root)
    try:
        indexed = connection.execute(
            "SELECT manifest_path FROM review_export_index WHERE annotation_id=?", (client_id,)
        ).fetchone()
        connection.execute("DELETE FROM review_export_index WHERE annotation_id=?", (client_id,))
        connection.commit()
    finally:
        connection.close()
    if indexed and indexed["manifest_path"]:
        try:
            old_sample_parent = Path(str(indexed["manifest_path"])).resolve().parent.parent
            if resolved_root in old_sample_parent.parents and old_sample_parent.is_dir() and not old_sample_parent.is_symlink():
                shutil.rmtree(old_sample_parent, ignore_errors=True)
        except OSError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 897")
    return bool(indexed)


def delete_reviewed_exports_bulk(
    *,
    output_root: str | Path,
    annotation_ids: list[str] | tuple[str, ...] | set[str],
) -> int:
    """Remove many manual/positive-feedback boxes in ONE SQLite transaction instead of per-ID opens."""
    valid_ids = sorted({
        str(cid)
        for cid in annotation_ids
        if re.fullmatch(r"(?:man|tp)-[A-Za-z0-9._-]{8,72}", str(cid or ""))
    })
    if not valid_ids:
        return 0
    resolved_root = Path(output_root).expanduser().resolve()
    if not resolved_root.is_dir():
        return 0
    _bootstrap_review_export_index(resolved_root)
    conn = _review_export_db(resolved_root)
    manifest_paths: list[Path] = []
    try:
        for b_start in range(0, len(valid_ids), 200):
            chunk = valid_ids[b_start:b_start + 200]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT manifest_path FROM review_export_index WHERE annotation_id IN ({ph})",
                chunk,
            ).fetchall()
            for r in rows:
                if r["manifest_path"]:
                    manifest_paths.append(Path(str(r["manifest_path"])))
            conn.execute(f"DELETE FROM review_export_index WHERE annotation_id IN ({ph})", chunk)
        conn.commit()
    finally:
        conn.close()
    for mp in manifest_paths:
        try:
            old_sample_parent = mp.resolve().parent.parent
            if resolved_root in old_sample_parent.parents and old_sample_parent.is_dir() and not old_sample_parent.is_symlink():
                shutil.rmtree(old_sample_parent, ignore_errors=True)
        except OSError:
            logging.getLogger(__name__).debug("Non-fatal bulk cleanup skip for %s", mp)
    return len(manifest_paths)


def remove_confirmed_positive_feedback_bulk(
    tp_root: str | Path,
    *,
    job_id: str,
    detection_ids: list[str] | tuple[str, ...] | set[str],
    asset_path: str | Path | None = None,
) -> int:
    """Remove confirmed-positive (1.0x) feedback exports for many cleared detections in ONE SQLite pass."""
    import hashlib
    root = Path(tp_root).expanduser()
    if not root.is_dir():
        return 0
    clean_dets = [str(d).strip() for d in detection_ids if str(d or "").strip()]
    if not clean_dets:
        return 0
    resolved_root = root.resolve()
    _bootstrap_review_export_index(resolved_root)
    target_ap_cf = _normalize_export_asset_path(asset_path)
    conn = _review_export_db(resolved_root)
    try:
        if target_ap_cf:
            existing_rows = conn.execute(
                "SELECT annotation_id, manifest_path, issues_sha256 FROM review_export_index "
                "WHERE asset_path_norm = ?",
                (target_ap_cf,),
            ).fetchall()
        else:
            existing_rows = conn.execute(
                "SELECT annotation_id, manifest_path, issues_sha256 FROM review_export_index"
            ).fetchall()
    finally:
        conn.close()
    if not existing_rows:
        return 0

    existing_ids = {str(r["annotation_id"]) for r in existing_rows if r["annotation_id"]}
    issue_scopes = {
        f"issues_{str(r['issues_sha256']).strip()[:16]}"
        for r in existing_rows
        if r["issues_sha256"] and str(r["issues_sha256"]).strip()
    }
    scopes = [str(job_id), "asset_latest", *sorted(issue_scopes)]
    # cp0054 writes job|scope|path|detection, earlier exporters used scope|path|detection.
    scopes += [f"{job_id}|{scope}" for scope in scopes]
    ortho_cands: list[str] = []
    if asset_path and str(asset_path).strip():
        ortho_cands = list(dict.fromkeys([
            str(Path(str(asset_path)).expanduser().resolve(strict=False)),
            str(Path(str(asset_path)).expanduser()),
            str(asset_path),
        ]))

    to_delete: set[str] = set()
    for det_str in clean_dets:
        if det_str in existing_ids:
            to_delete.add(det_str)
        tp_id = f"tp-{hashlib.sha256(f'{job_id}|{det_str}'.encode('utf-8')).hexdigest()[:16]}"
        if tp_id in existing_ids:
            to_delete.add(tp_id)
        for ortho_cand in ortho_cands:
            for scope_token in scopes:
                gid = f"tp-geo-{hashlib.sha256(f'{scope_token}|{ortho_cand}|{det_str}'.encode('utf-8')).hexdigest()[:16]}"
                if gid in existing_ids:
                    to_delete.add(gid)
    if not to_delete:
        return 0
    return delete_reviewed_exports_bulk(output_root=resolved_root, annotation_ids=to_delete)


def purge_reviewed_exports_for_asset(
    *,
    output_root: str | Path,
    asset_path: str | Path | None = None,
    asset_sha256: str | None = None,
    issues_sha256: str | None = None,
) -> int:
    """Purge previously harvested feedback samples for one orthomosaic before a batch/replace re-run."""
    # HR-60-RERUN-REPLACE: Prevent duplicate 2.0x missed and 1.0x TP crops when re-running the same orthomosaic.
    resolved_root = Path(output_root).expanduser().resolve()
    if not resolved_root.is_dir():
        return 0
    norm_ap_cf = _normalize_export_asset_path(asset_path)
    want_sha = str(asset_sha256 or "").strip().lower()
    want_issues = str(issues_sha256 or "").strip().lower()
    if not norm_ap_cf and not want_sha:
        return 0
    _bootstrap_review_export_index(resolved_root)
    conn = _review_export_db(resolved_root)
    to_remove: list[tuple[str, Path]] = []
    try:
        # HR-67-SQLITE-PURGE: Query indexed SQLite columns directly (zero export_manifest.json disk reads!).
        where_clauses: list[str] = []
        params: list[Any] = []
        if norm_ap_cf:
            where_clauses.append("asset_path_norm = ?")
            params.append(norm_ap_cf)
        if want_sha:
            where_clauses.append("lower(COALESCE(asset_sha256, '')) = ?")
            params.append(want_sha)
        sql = (
            "SELECT annotation_id, manifest_path, issues_sha256 "
            f"FROM review_export_index WHERE ({' OR '.join(where_clauses)})"
        )
        if want_issues:
            sql += " AND (issues_sha256 IS NULL OR issues_sha256 = '' OR lower(issues_sha256) = ?)"
            params.append(want_issues)
        rows = conn.execute(sql, params).fetchall()
        for row in rows:
            aid = str(row["annotation_id"] or "")
            mp = Path(str(row["manifest_path"] or ""))
            if aid:
                to_remove.append((aid, mp))
        if to_remove:
            for b_start in range(0, len(to_remove), 200):
                chunk = [aid for aid, _ in to_remove[b_start:b_start + 200]]
                ph = ",".join("?" for _ in chunk)
                conn.execute(f"DELETE FROM review_export_index WHERE annotation_id IN ({ph})", chunk)
            conn.commit()
    finally:
        conn.close()
    for _aid, mp in to_remove:
        try:
            old_sample_parent = mp.resolve().parent.parent
            if resolved_root in old_sample_parent.parents and old_sample_parent.is_dir() and not old_sample_parent.is_symlink():
                shutil.rmtree(old_sample_parent, ignore_errors=True)
        except OSError:
            logging.getLogger(__name__).debug("Non-fatal cleanup skip for %s", mp)
    return len(to_remove)



def deduplicate_reviewed_feedback_keep_latest(output_root: str | Path) -> dict[str, int]:
    """Deduplicate exact identical reviewed-feedback exports under output_root, keeping only the latest copy.

    Uses a fast (img_byte_size, canonical_label_lines, active_classes) pre-filter so full SHA-256
    hashing is performed ONLY on true size/label collision candidates. Distinct boxes on the same
    tile are NEVER removed here (they are merged during Scan & Prepare).
    """
    import hashlib
    resolved_root = Path(output_root).expanduser().resolve()
    if not resolved_root.is_dir() or resolved_root.is_symlink():
        return {"scanned": 0, "removed": 0, "kept": 0}
    _bootstrap_review_export_index(resolved_root)
    conn = _review_export_db(resolved_root)
    try:
        rows = conn.execute(
            "SELECT annotation_id, manifest_path FROM review_export_index"
        ).fetchall()
    finally:
        conn.close()

    pre_groups: dict[tuple[int, tuple[str, ...], tuple[int, ...]], list[tuple[int, str, Path, Path, Path]]] = {}
    scanned = 0
    for row in rows:
        aid = str(row["annotation_id"] or "").strip()
        mp = Path(str(row["manifest_path"] or ""))
        if not aid or not mp.is_file() or mp.is_symlink():
            continue
        try:
            mp_res = mp.resolve()
            if resolved_root not in mp_res.parents:
                continue
            sample_parent = mp_res.parent.parent
            if resolved_root not in sample_parent.parents or sample_parent.is_symlink():
                continue
            doc = json.loads(mp_res.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/annotation.py:1199", exc_info=True)
            continue
        tiles = [t for t in (doc.get("tiles") or []) if isinstance(t, dict) and int(t.get("labels", 0)) > 0]
        if len(tiles) != 1:
            continue
        img_p = Path(str(tiles[0].get("image_path") or ""))
        lbl_p = Path(str(tiles[0].get("label_path") or ""))
        if not img_p.is_file() or not lbl_p.is_file() or img_p.is_symlink() or lbl_p.is_symlink():
            continue
        try:
            img_st = img_p.stat()
            lbl_st = lbl_p.stat()
            mp_st = mp_res.stat()
            raw_lines = [
                " ".join(ln.strip().split())
                for ln in lbl_p.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
        except OSError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/annotation.py:1217", exc_info=True)
            continue
        if not raw_lines:
            continue
        active_cls = tuple(sorted(int(v) for v in (doc.get("known_active_classes") or [])))
        latest_mtime = max(int(img_st.st_mtime_ns), int(lbl_st.st_mtime_ns), int(mp_st.st_mtime_ns))
        pre_key = (int(img_st.st_size), tuple(sorted(set(raw_lines))), active_cls)
        pre_groups.setdefault(pre_key, []).append((latest_mtime, aid, mp_res, sample_parent, img_p))
        scanned += 1

    to_delete_ids: list[str] = []
    to_delete_dirs: list[Path] = []
    for candidates in pre_groups.values():
        if len(candidates) <= 1:
            continue
        by_sha: dict[str, list[tuple[int, str, Path, Path]]] = {}
        for latest_mtime, aid, mp_res, sample_parent, img_p in candidates:
            try:
                h = hashlib.sha256()
                with img_p.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                        h.update(chunk)
                img_sha = h.hexdigest()
            except OSError:
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/annotation.py:1240", exc_info=True)
                continue
            by_sha.setdefault(img_sha, []).append((latest_mtime, aid, mp_res, sample_parent))
        for entries in by_sha.values():
            if len(entries) <= 1:
                continue
            entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
            for _mt, old_aid, _old_mp, old_parent in entries[1:]:
                to_delete_ids.append(old_aid)
                to_delete_dirs.append(old_parent)

    if to_delete_ids:
        conn2 = _review_export_db(resolved_root)
        try:
            for i0 in range(0, len(to_delete_ids), 200):
                chunk = to_delete_ids[i0:i0 + 200]
                ph = ",".join("?" for _ in chunk)
                conn2.execute(f"DELETE FROM review_export_index WHERE annotation_id IN ({ph})", chunk)
            conn2.commit()
        finally:
            conn2.close()
        for old_dir in to_delete_dirs:
            try:
                if resolved_root in old_dir.parents and old_dir.is_dir() and not old_dir.is_symlink():
                    shutil.rmtree(old_dir, ignore_errors=True)
            except OSError:
                logging.getLogger(__name__).debug("Skipped cleanup of older duplicate feedback dir %s", old_dir)

    return {"scanned": scanned, "removed": len(to_delete_ids), "kept": max(0, scanned - len(to_delete_ids))}


def list_deduplicated_review_dataset_yamls(app_home: str | Path, project_id: str) -> list[Path]:
    """Run keep-latest deduplication on both reviewed feedback pools and return all surviving dataset YAMLs."""
    base = Path(app_home).expanduser()
    review_root = base / "reviewed_missed_issues" / str(project_id)
    tp_root = base / "reviewed_confirmed_positives" / str(project_id)
    for root_dir in (review_root, tp_root):
        try:
            deduplicate_reviewed_feedback_keep_latest(root_dir)
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal keep-latest feedback dedup skipped for %s", root_dir, exc_info=True)
    return list_review_dataset_yamls(review_root) + list_review_dataset_yamls(tp_root)


def export_reviewed_missed_issues_batch(
    *,
    asset_path: str | Path,
    items: list[dict[str, Any]],
    output_root: str | Path,
    project_id: str,
    job_id: str,
    tile_width: int = 1024,
    tile_height: int = 1024,
    overlap: float = 0.20,
    taxonomy: dict[str, Any] | None = None,
    oversample_missed: bool = True,
    module_type: str | None = None,
    consolidate_classes: bool = True,
    identity_scope: str | None = None,
    issues_sha256: str | None = None,
) -> list[dict[str, Any]]:
    """Export many missed-issue OBBs from one asset using a single open reader & cached tile PNGs."""
    if not items:
        return []
    from uuid import NAMESPACE_URL, uuid5
    from shapely.geometry import Polygon, box
    from .inference import _open_asset_window_reader

    document = taxonomy or canonical_class_taxonomy()
    taxonomy_classes = sorted(document["classes"], key=lambda item: int(item["model_index"]))
    by_index = {int(c["model_index"]): c for c in taxonomy_classes}
    mapping = [
        {"model_index": int(item["model_index"]), "class_id": int(item["class_id"]), "name": item["name"],
         "display_name": item["display_name"], "color": item["color"], "group": item["group"]}
        for item in taxonomy_classes
    ]
    names_yaml = "\n".join(f"  {m['model_index']}: {json.dumps(m['name'], ensure_ascii=False)}" for m in mapping)

    source = Path(asset_path).expanduser().resolve(strict=True)
    info = _inspect(str(source))
    W, H = int(info.width), int(info.height)
    windows, xs, ys = _grid(W, H, tile_width, tile_height, overlap)
    cols = len(xs)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", source.stem) or "asset"
    resolved_root = Path(output_root).expanduser().resolve()
    _bootstrap_review_export_index(resolved_root)

    existing_manifests: dict[str, Path] = {}
    conn = _review_export_db(resolved_root)
    try:
        for row in conn.execute("SELECT annotation_id, manifest_path FROM review_export_index").fetchall():
            existing_manifests[str(row["annotation_id"])] = Path(str(row["manifest_path"]))
    finally:
        conn.close()

    tile_png_cache: dict[int, bytes] = {}
    exported_records: list[dict[str, Any]] = []
    index_upserts: list[tuple[str, str, str, str | None, int, str, str | None, str | None]] = []
    batch_ap_norm = _normalize_export_asset_path(info.path) or None
    batch_issues_norm = str(issues_sha256 or "").strip().lower() or None
    crs_value = getattr(info, "crs_wkt", None) or info.crs
    created_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
    norm_mt_batch, excl_batch, rem_abs_batch = _resolve_review_export_mask_metadata(
        module_type, consolidate_classes=consolidate_classes
    )

    with _open_asset_window_reader(source, info) as (read_window, value_range):
        for entry in items:
            client_id = str(entry["annotation_id"])
            cls_idx = int(entry["class_index"])
            class_item = by_index.get(cls_idx)
            if class_item is None:
                continue
            cls_id = int(class_item["class_id"])
            points = [[float(pt[0]), float(pt[1])] for pt in entry["training_polygon"]]
            px = [p[0] for p in points]
            py = [p[1] for p in points]

            # HR-60-RERUN-REPLACE: Use stable identity_scope ("asset_latest") during batch/replace runs.
            eff_scope = str(identity_scope) if identity_scope else str(job_id)
            identity = "|".join((str(project_id), eff_scope, info.sha256 or str(source), client_id))
            sample_id = uuid5(NAMESPACE_URL, identity).hex
            safe_class = re.sub(r"[^a-z0-9]+", "_", str(class_item["name"]).casefold()).strip("_") or "class"
            is_missed_flag = bool(entry.get("oversample_missed", oversample_missed))
            sample_parent = resolved_root / f"class_{cls_idx:02d}_{safe_class}" / sample_id
            dataset_dir = sample_parent / f"{stem}_dataset"

            old_manifest_path = existing_manifests.get(client_id)
            had_existing = old_manifest_path is not None and old_manifest_path.is_file()
            if had_existing and old_manifest_path is not None:
                try:
                    existing_doc = json.loads(old_manifest_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    existing_doc = {}
                old_labels = existing_doc.get("labels_source_px") or []
                old_active = sorted(int(v) for v in existing_doc.get("known_active_classes") or [])
                if (
                    existing_doc.get("review_annotation_id") == client_id
                    and existing_doc.get("asset_sha256") == info.sha256
                    and len(old_labels) == 1
                    and int(old_labels[0].get("class_id", -1)) == cls_id
                    and old_labels[0].get("points") == points
                    and old_active == [cls_idx]
                    and (norm_mt_batch is None or existing_doc.get("module_type") == norm_mt_batch)
                ):
                    tile_doc = next((t for t in existing_doc.get("tiles", []) if int(t.get("labels", 0)) > 0), None)
                    if tile_doc and Path(tile_doc.get("image_path", "")).is_file() and Path(tile_doc.get("label_path", "")).is_file():
                        exported_records.append({
                            "annotation_id": client_id,
                            "sample_id": sample_id,
                            "dataset_dir": str(old_manifest_path.parent),
                            "dataset_yaml": str((old_manifest_path.parent / "data.yaml").resolve()),
                            "image_path": tile_doc["image_path"],
                            "label_path": tile_doc["label_path"],
                            "created": False,
                            "updated": False,
                        })
                        continue
                try:
                    old_parent = old_manifest_path.resolve().parent.parent
                    if resolved_root in old_parent.parents and not old_parent.is_symlink():
                        shutil.rmtree(old_parent, ignore_errors=True)
                except OSError:
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 1014")

            # Pick the best 1024x1024 tile window covering `points`
            cx_hits = _axis_hits(xs, tile_width, W, min(px), max(px))
            cy_hits = _axis_hits(ys, tile_height, H, min(py), max(py))
            if cx_hits and cy_hits:
                candidates = [r * cols + c for r in cy_hits for c in cx_hits]
                center_x = sum(px) / 4.0
                center_y = sum(py) / 4.0
                chosen_idx = max(
                    candidates,
                    key=lambda tidx: (
                        min(
                            min(px) - windows[tidx].x_off,
                            min(py) - windows[tidx].y_off,
                            windows[tidx].x_off + windows[tidx].width - max(px),
                            windows[tidx].y_off + windows[tidx].height - max(py),
                        ),
                        -abs(center_x - (windows[tidx].x_off + windows[tidx].width / 2.0))
                        - abs(center_y - (windows[tidx].y_off + windows[tidx].height / 2.0)),
                    ),
                )
            else:
                # Fallback for very large polygons spanning tile seams: pick max-overlap tile
                poly_obj = Polygon(points)
                best_idx = 0
                best_area = -1.0
                for tidx, win_cand in enumerate(windows):
                    if win_cand.x_off >= max(px) or win_cand.x_off + win_cand.width <= min(px):
                        continue
                    if win_cand.y_off >= max(py) or win_cand.y_off + win_cand.height <= min(py):
                        continue
                    ia = float(poly_obj.intersection(box(win_cand.x_off, win_cand.y_off, win_cand.x_off + win_cand.width, win_cand.y_off + win_cand.height)).area)
                    if ia > best_area:
                        best_area = ia
                        best_idx = tidx
                chosen_idx = best_idx

            win = windows[chosen_idx]
            png_bytes = tile_png_cache.get(chosen_idx)
            if png_bytes is None:
                if len(tile_png_cache) >= 48:
                    tile_png_cache.clear()
                png_bytes = _render_tile_png_with_reader(info, win, read_window, value_range)
                tile_png_cache[chosen_idx] = png_bytes

            if sample_parent.exists() and resolved_root in sample_parent.resolve().parents and not sample_parent.is_symlink():
                shutil.rmtree(sample_parent, ignore_errors=True)
            (dataset_dir / "images").mkdir(parents=True, exist_ok=True)
            (dataset_dir / "labels").mkdir(parents=True, exist_ok=True)

            tile_name = f"{stem}_{win.tile_id}"
            img_out = dataset_dir / "images" / f"{tile_name}.png"
            lbl_out = dataset_dir / "labels" / f"{tile_name}.txt"
            img_out.write_bytes(png_bytes)
            if crs_value and info.transform:
                from .georeference import write_png_georeference
                write_png_georeference(img_out, info.transform, crs_value, win.x_off, win.y_off)

            coords = []
            for x_pt, y_pt in points:
                coords.append(f"{min(1.0, max(0.0, (x_pt - win.x_off) / win.tile_width)):.6f}")
                coords.append(f"{min(1.0, max(0.0, (y_pt - win.y_off) / win.tile_height)):.6f}")
            lbl_out.write_text(f"{cls_idx} " + " ".join(coords) + "\n", encoding="utf-8")

            extra_yaml_lines = ""
            if norm_mt_batch is not None:
                extra_yaml_lines += f"module_type: {json.dumps(norm_mt_batch)}\n"
                extra_yaml_lines += f"known_absent_classes: {json.dumps(excl_batch)}\n"
                if rem_abs_batch and class_item["name"] not in rem_abs_batch:
                    extra_yaml_lines += f"remapped_absent_classes: {json.dumps(rem_abs_batch)}\n"
            yaml_out = dataset_dir / "data.yaml"
            yaml_out.write_text(
                "# Generated by HelioRise — Solar PV Thermography Workstation annotation export.\n"
                "# This reviewer-derived source is training-only; it is excluded from validation.\n"
                f"path: {json.dumps(dataset_dir.resolve().as_posix(), ensure_ascii=False)}\n"
                f"train: images\nval: images\nnc: {len(mapping)}\nnames:\n{names_yaml}\n"
                f"training_only: true\nreviewed_missed_issues: {'true' if is_missed_flag else 'false'}\n"
                f"confirmed_positive_feedback: {'false' if is_missed_flag else 'true'}\n"
                f"known_active_classes: [{cls_idx}]\n"
                + extra_yaml_lines
                + f"review_annotation_id: {json.dumps(client_id)}\n",
                encoding="utf-8",
            )
            manifest_out = dataset_dir / "export_manifest.json"
            tiles_meta = [{
                "tile_id": win.tile_id, "x_off": win.x_off, "y_off": win.y_off,
                "valid_width": win.width, "valid_height": win.height,
                "image_path": str(img_out.resolve()), "label_path": str(lbl_out.resolve()),
                "labels": 1, "negative": False,
            }]
            manifest_out.write_text(json.dumps({
                "created_utc": created_utc,
                "asset_path": info.path, "asset_sha256": info.sha256, "issues_sha256": issues_sha256, "asset_size_px": [W, H],
                "native_crs": info.crs, "native_crs_wkt": getattr(info, "crs_wkt", None),
                "native_transform": list(info.transform) if info.transform else None,
                "tile_width": tile_width, "tile_height": tile_height, "overlap": overlap,
                "taxonomy_name": document["name"], "taxonomy_schema_version": document["schema_version"],
                "taxonomy_hash": document["hash"], "num_classes": len(mapping),
                "training_only": True, "reviewed_missed_issues": is_missed_flag, "confirmed_positive_feedback": (not is_missed_flag),
                "known_active_classes": [cls_idx], "module_type": norm_mt_batch, "known_absent_classes": excl_batch, "remapped_absent_classes": (rem_abs_batch if (rem_abs_batch and class_item["name"] not in rem_abs_batch) else []), "review_annotation_id": client_id,
                "classes_used": [{"class_id": cls_id, "class_name": class_item["name"], "class_display_name": class_item["display_name"]}],
                "tiles": tiles_meta, "unassigned_labels": [],
                "labels_source_px": [{"class_id": cls_id, "class_name": class_item["name"], "class_display_name": class_item["display_name"], "points": points}],
            }, indent=2), encoding="utf-8")

            index_upserts.append((
                client_id, str(manifest_out.resolve()), str(yaml_out.resolve()),
                info.sha256, cls_idx, created_utc, batch_ap_norm, batch_issues_norm,
            ))
            exported_records.append({
                "annotation_id": client_id,
                "sample_id": sample_id,
                "dataset_dir": str(dataset_dir.resolve()),
                "dataset_yaml": str(yaml_out.resolve()),
                "image_path": str(img_out.resolve()),
                "label_path": str(lbl_out.resolve()),
                "created": not had_existing,
                "updated": had_existing,
            })

    if index_upserts:
        conn = _review_export_db(resolved_root)
        try:
            conn.executemany(
                """INSERT OR REPLACE INTO review_export_index
                (annotation_id, manifest_path, data_yaml_path, asset_sha256, class_index, created_utc, asset_path_norm, issues_sha256)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                index_upserts,
            )
            conn.commit()
        finally:
            conn.close()

    total_samples = _review_export_count(resolved_root)
    for rec in exported_records:
        rec["sample_count"] = total_samples
    return exported_records


def sync_confirmed_positive_feedback_for_detection(
    *,
    store: Any,
    app_home: str | Path,
    job_id: str,
    detection_id: str,
    asset_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Export or update the latest confirmed model detection in `reviewed_confirmed_positives` (1.0x pool)."""
    import hashlib
    from .config import canonical_class_entries, canonical_class_taxonomy
    from .missed_geojson_import import _training_tile_obb_for_polygon
    from .module_types import consolidate_class_index_for_technology

    det_str = str(detection_id or "").strip()
    if not det_str or det_str.startswith("man-"):
        return None
    eff_job_id = str(job_id or "").strip()
    ctx = store.get_detection_inference_context(det_str) if hasattr(store, "get_detection_inference_context") else None
    if not eff_job_id and isinstance(ctx, dict):
        eff_job_id = str(ctx.get("job_id") or "").strip()
    if not eff_job_id:
        return None
    job = store.get_job_summary(eff_job_id)
    if not isinstance(job, dict) or job.get("kind") != "inference" or not job.get("run_id"):
        return None
    project_id = str(job.get("project_id") or (ctx or {}).get("project_id") or "").strip()
    run_id = str(job.get("run_id") or "").strip()
    if not project_id or not run_id:
        return None
    rows = store.list_detections_by_ids(run_id, [det_str])
    if not rows:
        return None
    row = rows[0]
    if row.get("excluded") or str(row.get("review_status") or "") != "confirmed":
        return None
    raw_asset = str(asset_path or row.get("asset_path") or (ctx or {}).get("asset_path") or "").strip()
    if not raw_asset:
        return None
    source = Path(raw_asset).expanduser().resolve(strict=True)
    info = _inspect(str(source))
    geom = row.get("geometry") if isinstance(row.get("geometry"), dict) else {}
    poly = geom.get("polygon") or row.get("polygon") or []
    if not isinstance(poly, list) or len(poly) != 4:
        return None
    pts = [[float(p[0]), float(p[1])] for p in poly]
    train_pts = _training_tile_obb_for_polygon([(p[0], p[1]) for p in pts], int(info.width), int(info.height))
    raw_cls_idx = int(row.get("model_index", row.get("class_index", 0)) or 0)
    j_req_cfg = (job.get("request") or {}) if isinstance(job.get("request"), dict) else {}
    j_res_cfg = (job.get("result") or {}) if isinstance(job.get("result"), dict) else {}
    run_mod_type = str(j_req_cfg.get("module_type") or j_res_cfg.get("module_type") or "")
    run_consolidate = bool(j_req_cfg.get("consolidate_technology_classes", True))
    train_cls_idx = consolidate_class_index_for_technology(raw_cls_idx, run_mod_type, consolidate=run_consolidate)
    entries_list = sorted(canonical_class_entries(), key=lambda item: int(item["model_index"]))
    train_cls_item = next((item for item in entries_list if int(item["model_index"]) == train_cls_idx), None)
    if train_cls_item is None:
        return None
    if run_mod_type.strip():
        try:
            from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type
            _tp_mt = normalize_module_type(run_mod_type, allow_mixed=False)
            if str(train_cls_item["name"]) in MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(_tp_mt, frozenset()):
                return None
        except ValueError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 1218")
    tp_hash = hashlib.sha256(f"{eff_job_id}|{source}|{det_str}".encode("utf-8")).hexdigest()[:16]
    ann_id = f"tp-geo-{tp_hash}"
    tp_root = Path(app_home).expanduser().resolve() / "reviewed_confirmed_positives" / project_id
    taxonomy = canonical_class_taxonomy()
    saved = export_reviewed_missed_issue(
        asset_path=source,
        polygon=train_pts,
        class_id=int(train_cls_item["class_id"]),
        class_index=int(train_cls_idx),
        output_root=tp_root,
        annotation_id=ann_id,
        project_id=project_id,
        job_id=eff_job_id,
        taxonomy=taxonomy,
        oversample_missed=False,
        module_type=run_mod_type,
        consolidate_classes=run_consolidate,
    )
    store.register_dataset(
        project_id,
        "Reviewed Confirmed Positives",
        tp_root,
        taxonomy_profile=taxonomy["name"],
        summary={
            "kind": "reviewed_confirmed_positives",
            "training_only": True,
            "class_count": 41,
            "sample_count": saved["sample_count"],
            "taxonomy_hash": taxonomy["hash"],
        },
    )
    return saved


def remove_confirmed_positive_feedback_for_detection(
    output_root: str | Path,
    *,
    job_id: str,
    detection_id: str,
    asset_path: str | Path | None = None,
) -> bool:
    """Remove any exported `1.0x` Confirmed Positive training sample if a detection is later rejected, excluded, or cleared."""
    import hashlib
    root = Path(output_root).expanduser()
    if not root.is_dir():
        return False
    det_str = str(detection_id or "").strip()
    if not det_str:
        return False
    candidate_ann_ids: set[str] = {det_str}
    if asset_path:
        for ortho_cand in (
            str(Path(str(asset_path)).expanduser().resolve(strict=False)),
            str(Path(str(asset_path)).expanduser()),
            str(asset_path),
        ):
            for scope_token in (str(job_id), "asset_latest"):
                tp_hash = hashlib.sha256(f"{scope_token}|{ortho_cand}|{det_str}".encode("utf-8")).hexdigest()[:16]
                candidate_ann_ids.add(f"tp-geo-{tp_hash}")
    # HR-67-SQLITE-PURGE: Query only indexed tp-geo-* rows matching this asset_path_norm (avoids full project manifest scan).
    try:
        target_ap_cf = _normalize_export_asset_path(asset_path)
        resolved_tp_root = root.resolve()
        _bootstrap_review_export_index(resolved_tp_root)
        conn_tp = _review_export_db(resolved_tp_root)
        try:
            if target_ap_cf:
                tp_rows = conn_tp.execute(
                    "SELECT annotation_id, manifest_path, issues_sha256 FROM review_export_index "
                    "WHERE annotation_id LIKE 'tp-geo-%' AND asset_path_norm = ?",
                    (target_ap_cf,),
                ).fetchall()
            else:
                tp_rows = conn_tp.execute(
                    "SELECT annotation_id, manifest_path, issues_sha256 FROM review_export_index "
                    "WHERE annotation_id LIKE 'tp-geo-%'"
                ).fetchall()
        finally:
            conn_tp.close()
        for row in tp_rows:
            aid = str(row["annotation_id"])
            if aid in candidate_ann_ids:
                continue
            doc_issues = str(row["issues_sha256"] or "").strip()
            scopes = [str(job_id), "asset_latest"]
            if doc_issues:
                scopes.append(f"issues_{doc_issues[:16]}")
            scopes += [f"{job_id}|{scope}" for scope in scopes]
            # Check fast in-memory candidates first when asset_path was supplied
            matched_fast = False
            if asset_path:
                for ortho_cand in (
                    str(Path(str(asset_path)).expanduser().resolve(strict=False)),
                    str(Path(str(asset_path)).expanduser()),
                    str(asset_path),
                ):
                    for scope_token in scopes:
                        h_chk = hashlib.sha256(f"{scope_token}|{ortho_cand}|{det_str}".encode("utf-8")).hexdigest()[:16]
                        if aid == f"tp-geo-{h_chk}":
                            candidate_ann_ids.add(aid)
                            matched_fast = True
                            break
                    if matched_fast:
                        break
            if matched_fast:
                continue
            mp = Path(str(row["manifest_path"]))
            if not mp.is_file():
                continue
            doc = json.loads(mp.read_text(encoding="utf-8"))
            ap_doc = str(doc.get("asset_path") or "")
            if not ap_doc:
                continue
            for scope_token in scopes:
                h_chk = hashlib.sha256(f"{scope_token}|{ap_doc}|{det_str}".encode("utf-8")).hexdigest()[:16]
                if aid == f"tp-geo-{h_chk}":
                    candidate_ann_ids.add(aid)
                    break
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal fallback scanning issue-scoped TP exports", exc_info=True)
    removed_any = False
    for ann_id in sorted(candidate_ann_ids):
        if delete_reviewed_missed_issue(output_root=root, annotation_id=ann_id):
            removed_any = True
    return removed_any


def list_review_dataset_yamls(output_root: str | Path) -> list[Path]:
    """List reviewer-derived sources via the SQLite index after one legacy import."""
    root = Path(output_root).expanduser().resolve()
    if not root.is_dir():
        return []
    # HR-87-FAST-SCAN-PREPARE-V2: Parallelize reviewed-feedback YAML validation across threads.
    rows = list(_review_export_rows(root))
    found: list[Path] = []
    stale: list[str] = []

    def _check_review_row(row: Any) -> tuple[Path | None, str | None]:
        ann_id = str(row["annotation_id"])
        candidate = Path(row["data_yaml_path"])
        if not os.path.isfile(candidate):
            return None, ann_id
        images_dir, labels_dir = candidate.parent / "images", candidate.parent / "labels"
        if not os.path.isdir(images_dir) or not os.path.isdir(labels_dir):
            return None, ann_id
        has_img = False
        try:
            with os.scandir(images_dir) as it_im:
                for ent in it_im:
                    if ent.is_file():
                        has_img = True
                        break
        except OSError:
            return None, ann_id
        has_lbl = False
        if has_img:
            try:
                with os.scandir(labels_dir) as it_lb:
                    for ent in it_lb:
                        if ent.name.endswith(".txt") and ent.is_file():
                            has_lbl = True
                            break
            except OSError:
                return None, ann_id
        if has_img and has_lbl:
            return candidate, None
        return None, ann_id

    if len(rows) >= 64:
        from concurrent.futures import ThreadPoolExecutor as _RevPool
        with _RevPool(max_workers=min(8, max(2, os.cpu_count() or 4))) as pool:
            checked = list(pool.map(_check_review_row, rows))
    else:
        checked = [_check_review_row(r) for r in rows]
    for ok_path, stale_id in checked:
        if ok_path is not None:
            found.append(ok_path)
        elif stale_id is not None:
            stale.append(stale_id)
    if stale:
        connection = _review_export_db(root)
        try:
            connection.executemany("DELETE FROM review_export_index WHERE annotation_id=?", [(item,) for item in stale])
            connection.commit()
        finally:
            connection.close()
    return found


# ---------------------------------------------------------------- router

def _constrain_annotation_path(
    raw_path: str,
    *,
    allowed_root: str | Path | None,
    must_exist: bool = True,
    label: str = "Annotation path",
) -> str:
    """Enforce hosted SOLARPV_DATA_ROOT path-jail and symlink rejection on annotation routes."""
    if allowed_root is None:
        return str(raw_path)
    from .filesystem import reject_linked_path_components, resolve_within_root

    boundary = Path(allowed_root).expanduser().resolve(strict=True)
    candidate = Path(str(raw_path).strip()).expanduser()
    target = candidate if candidate.is_absolute() else (boundary / candidate)
    reject_linked_path_components(boundary, target, label=label)
    return str(resolve_within_root(boundary, target, label=label, must_exist=must_exist))



class FolderImageLabelsIn(BaseModel):
    """Validated request/response schema for folder image labels in."""
    image_path: str = Field(min_length=1)
    labels: list[LabelIn] = Field(default_factory=list, max_length=50000)
    reviewed: bool = False


class FolderExportRequest(BaseModel):
    """Validated request/response schema for folder export request."""
    folder_path: str = Field(min_length=1)
    out_dir: str = Field(min_length=1)
    items: list[FolderImageLabelsIn] = Field(default_factory=list, max_length=50000)
    module_type: str | None = Field(default=None, max_length=40)
    consolidate_classes: bool = True


_ANNOT_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".btf", ".mbtiles"}


def list_annotation_folder_images(folder_path: str) -> dict[str, Any]:
    """Execute list annotation folder images."""
    from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file

    root = Path(folder_path).expanduser()
    if is_link_or_reparse_point(root) or not root.is_dir():
        raise AnnotationError(f"Image folder does not exist or is not a real directory: {folder_path}")
    resolved_root = root.resolve(strict=True)
    candidates: list[Path] = []
    for p in sorted(resolved_root.rglob("*"), key=lambda x: x.as_posix().casefold()):
        if p.suffix.lower() in _ANNOT_IMAGE_SUFFIXES and not is_link_or_reparse_point(p) and is_regular_nonsymlink_file(p):
            candidates.append(p)
            if len(candidates) >= 5000:
                break
    if not candidates:
        raise AnnotationError(f"No supported thermal/RGB images (.jpg, .png, .tif, .webp, .bmp) found in {resolved_root}")
    items: list[dict[str, Any]] = []
    for idx, img_p in enumerate(candidates):
        try:
            inf = _inspect(str(img_p))
            w, h = int(inf.width), int(inf.height)
        except Exception:
            w, h = 1024, 1024
        items.append({
            "index": idx,
            "path": str(img_p),
            "name": img_p.name,
            "rel_path": str(img_p.relative_to(resolved_root)),
            "width": w,
            "height": h,
        })
    first = items[0]
    return {
        "mode": "folder",
        "path": str(resolved_root),
        "folder_path": str(resolved_root),
        "width": first["width"],
        "height": first["height"],
        "tile_width": first["width"],
        "tile_height": first["height"],
        "overlap": 0.0,
        "rows": 1,
        "cols": len(items),
        "tile_count": len(items),
        "total_tiles": len(items),
        "items": items,
    }


def export_folder_dataset(req: FolderExportRequest, taxonomy: dict[str, Any]) -> dict[str, Any]:
    """Execute export folder dataset."""
    from PIL import Image
    from .filesystem import is_link_or_reparse_point

    taxonomy_classes = sorted(taxonomy["classes"], key=lambda item: int(item["model_index"]))
    by_id = {int(c["class_id"]): c for c in taxonomy_classes}
    by_model_idx = {int(c["model_index"]): c for c in taxonomy_classes}
    norm_folder_mt: str | None = None
    excl_folder_names: frozenset[str] = frozenset()
    if req.module_type and str(req.module_type).strip() and str(req.module_type).strip().casefold() != "auto":
        try:
            from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type
            norm_folder_mt = normalize_module_type(str(req.module_type), allow_mixed=False)
            excl_folder_names = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_folder_mt, frozenset())
        except ValueError:
            norm_folder_mt = None

    labelled_entries = [it for it in req.items if it.labels]
    if not labelled_entries:
        raise AnnotationError("Draw at least one OBB label on an image in the folder before exporting a YOLO-OBB dataset.")

    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(req.folder_path).name) or "image_folder"
    out_root = Path(req.out_dir).expanduser() / f"{stem}_folder_dataset"
    if out_root.exists():
        raise FileExistsError(f"Output folder already exists: {out_root}. Choose another location or remove it first.")
    (out_root / "images").mkdir(parents=True)
    (out_root / "labels").mkdir()

    written_images = 0
    written_instances = 0
    used_class_ids: set[int] = set()

    for idx, entry in enumerate(labelled_entries):
        src = Path(entry.image_path).expanduser()
        if is_link_or_reparse_point(src) or not src.is_file():
            continue
        inf = _inspect(str(src))
        W, H = max(1, int(inf.width)), max(1, int(inf.height))
        safe_stem = f"{idx:04d}_" + (re.sub(r"[^A-Za-z0-9._-]+", "_", src.stem) or f"img_{idx:04d}")
        lines: list[str] = []
        for lab in entry.labels:
            if len(lab.points) != 4:
                continue
            cid_val = int(lab.class_id)
            if cid_val in by_id:
                m_idx = int(by_id[cid_val]["model_index"])
                canon_cid = cid_val
            elif cid_val in by_model_idx:
                m_idx = cid_val
                canon_cid = int(by_model_idx[cid_val]["class_id"])
            else:
                raise AnnotationError(f"Class ID {lab.class_id} is outside the canonical 41-class taxonomy.")
            if norm_folder_mt in {"crystalline_silicon", "thin_film"}:
                cls_nm = str(by_model_idx[m_idx]["name"])
                if cls_nm in excl_folder_names:
                    raise AnnotationError(f"Class '{cls_nm}' is not applicable to {norm_folder_mt} PV modules.")
                if req.consolidate_classes:
                    from .module_types import consolidate_class_index_for_technology
                    m_idx = consolidate_class_index_for_technology(m_idx, norm_folder_mt, consolidate=True)
                    canon_cid = int(by_model_idx[m_idx]["class_id"])
            coords = []
            for x_pt, y_pt in lab.points:
                coords.append(f"{min(1.0, max(0.0, float(x_pt) / W)):.6f}")
                coords.append(f"{min(1.0, max(0.0, float(y_pt) / H)):.6f}")
            lines.append(f"{m_idx} " + " ".join(coords))
            used_class_ids.add(canon_cid)
            written_instances += 1
        if not lines:
            continue
        if src.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".webp"}:
            dst_img = out_root / "images" / f"{safe_stem}{src.suffix.lower()}"
            shutil.copy2(src, dst_img)
        else:
            dst_img = out_root / "images" / f"{safe_stem}.png"
            dst_img.write_bytes(render_overview_png(str(src), W, H, max(W, H)))
        (out_root / "labels" / f"{safe_stem}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        written_images += 1

    if written_images == 0:
        raise AnnotationError("No valid labelled images were available to export.")

    mapping = [
        {"model_index": int(c["model_index"]), "class_id": int(c["class_id"]), "name": c["name"],
         "display_name": c["display_name"], "color": c["color"], "group": c["group"]}
        for c in taxonomy_classes
    ]
    names_yaml = "\n".join(f"  {m['model_index']}: {json.dumps(m['name'], ensure_ascii=False)}" for m in mapping)
    folder_yaml_extra = ""
    if norm_folder_mt is not None:
        from .module_types import resolve_technology_class_consolidation
        excl_f_list = sorted(excl_folder_names)
        folder_yaml_extra += f"module_type: {json.dumps(norm_folder_mt)}\nknown_absent_classes: {json.dumps(excl_f_list)}\n"
        if req.consolidate_classes and norm_folder_mt in {"crystalline_silicon", "thin_film"}:
            _ft, rem_f_src = resolve_technology_class_consolidation(norm_folder_mt)
            rem_f_abs = sorted(set(rem_f_src) - set(excl_f_list))
            if rem_f_abs:
                folder_yaml_extra += f"remapped_absent_classes: {json.dumps(rem_f_abs)}\n"
    (out_root / "data.yaml").write_text(
        "# Generated by HelioRise — Solar PV Thermography Workstation folder annotation export.\n"
        f"path: {json.dumps(out_root.resolve().as_posix(), ensure_ascii=False)}\ntrain: images\nval: images\nnc: {len(mapping)}\nnames:\n{names_yaml}\n"
        + folder_yaml_extra,
        encoding="utf-8",
    )
    (out_root / "export_manifest.json").write_text(json.dumps({
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "folder",
        "folder_path": str(Path(req.folder_path).expanduser().resolve(strict=False)),
        "images_written": written_images,
        "label_instances_written": written_instances,
        "num_classes": len(mapping),
        "classes_used": [int(cid) for cid in sorted(used_class_ids)],
    }, indent=2), encoding="utf-8")
    return {
        "dataset_dir": str(out_root.resolve()),
        "data_yaml": str((out_root / "data.yaml").resolve()),
        "images_written": written_images,
        "tiles_written": written_images,
        "labelled_tiles": written_images,
        "label_instances_written": written_instances,
        "num_classes": len(mapping),
    }

def build_router(*, allowed_root: str | Path | None = None) -> "APIRouter":
    """Execute build router."""
    from fastapi import APIRouter, HTTPException, Query
    from fastapi.responses import Response
    from .filesystem import PathBoundaryError

    router = APIRouter(prefix="/api/v1/annotation")
    boundary = Path(allowed_root).expanduser().resolve(strict=True) if allowed_root is not None else None

    def fail(exc: Exception, code: int = 422) -> HTTPException:
        return HTTPException(status_code=code, detail=str(exc))

    @router.get("/classes")
    def classes() -> dict[str, Any]:
        try:
            return canonical_class_taxonomy()
        except AnnotationError as exc:
            raise fail(exc) from exc

    @router.get("/inspect")
    def inspect_annotation_asset(path: str = Query(..., min_length=1)) -> dict[str, Any]:
        """HR-199-API-01: Lightweight path-jailed raster dimension & CRS inspection endpoint for Review/Zoom UI."""
        try:
            safe_path = _constrain_annotation_path(path, allowed_root=boundary, must_exist=True, label="Annotation asset")
            info = _inspect(safe_path)
        except PathBoundaryError as exc:
            raise fail(exc, 403) from exc
        except Exception as exc:
            raise fail(exc) from exc
        return {
            "path": info.path,
            "kind": info.kind,
            "width": info.width,
            "height": info.height,
            "band_count": info.band_count,
            "dtypes": list(info.dtypes),
            "crs": info.crs,
            "georeferenced": info.crs is not None,
            "calibration_state": info.calibration_state,
            "warnings": list(info.warnings),
            "sha256": info.sha256,
        }

    @router.get("/asset")
    def asset(path: str = Query(..., min_length=1), tile_width: int = Query(1024, ge=64, le=4096),
              tile_height: int = Query(1024, ge=64, le=4096), overlap: float = Query(0.2, ge=0.0, le=0.5)) -> dict[str, Any]:
        try:
            safe_path = _constrain_annotation_path(path, allowed_root=boundary, must_exist=True, label="Annotation asset")
            info = _inspect(safe_path)
            windows, xs, ys = _grid(info.width, info.height, tile_width, tile_height, overlap)
        except PathBoundaryError as exc:
            raise fail(exc, 403) from exc
        except Exception as exc:
            raise fail(exc) from exc
        return {"path": info.path, "kind": info.kind, "width": info.width, "height": info.height,
                "band_count": info.band_count, "dtypes": list(info.dtypes), "crs": info.crs,
                "georeferenced": info.crs is not None, "calibration_state": info.calibration_state,
                "warnings": list(info.warnings), "sha256": info.sha256,
                "tile_width": tile_width, "tile_height": tile_height, "overlap": overlap,
                "rows": len(ys), "cols": len(xs), "tile_count": len(windows), "total_tiles": len(windows), "x_starts": xs, "y_starts": ys}

    @router.get("/tile", response_model=None)
    def tile(path: str = Query(..., min_length=1), tile_id: str = Query(...), tile_width: int = Query(1024, ge=64, le=4096),
             tile_height: int = Query(1024, ge=64, le=4096), overlap: float = Query(0.2, ge=0.0, le=0.5)) -> Any:
        try:
            safe_path = _constrain_annotation_path(path, allowed_root=boundary, must_exist=True, label="Annotation asset")
            info = _inspect(safe_path)
            png = render_tile_png(info.path, _window(info, tile_id, tile_width, tile_height, overlap), kind=info.kind)
        except PathBoundaryError as exc:
            raise fail(exc, 403) from exc
        except Exception as exc:
            raise fail(exc) from exc
        return Response(content=png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})

    @router.get("/overview", response_model=None)
    def overview(
        path: str = Query(..., min_length=1),
        max_side: int = Query(768, ge=128, le=4096),
        enhance: bool = Query(False),
    ) -> Any:
        try:
            safe_path = _constrain_annotation_path(path, allowed_root=boundary, must_exist=True, label="Annotation asset")
            info = _inspect(safe_path)
            png = render_overview_png(info.path, info.width, info.height, max_side, enhance=bool(enhance))
        except PathBoundaryError as exc:
            raise fail(exc, 403) from exc
        except Exception as exc:
            raise fail(exc) from exc
        return Response(content=png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})

    @router.post("/export-dataset")
    def export(request: ExportRequest) -> dict[str, Any]:
        try:
            safe_req = request
            if boundary is not None:
                safe_asset = _constrain_annotation_path(request.asset_path, allowed_root=boundary, must_exist=True, label="Annotation asset")
                safe_out = _constrain_annotation_path(request.out_dir, allowed_root=boundary, must_exist=False, label="Annotation export folder")
                safe_req = request.model_copy(update={"asset_path": safe_asset, "out_dir": safe_out})
            return export_dataset(safe_req, canonical_class_taxonomy())
        except PathBoundaryError as exc:
            raise fail(exc, 403) from exc
        except FileExistsError as exc:
            raise fail(exc, 409) from exc
        except Exception as exc:
            raise fail(exc) from exc

    @router.get("/folder")
    def annotation_folder(path: str = Query(..., min_length=1)) -> dict[str, Any]:
        try:
            safe_dir = _constrain_annotation_path(path, allowed_root=boundary, must_exist=True, label="Annotation image folder")
            return list_annotation_folder_images(safe_dir)
        except PathBoundaryError as exc:
            raise fail(exc, 403) from exc
        except Exception as exc:
            raise fail(exc) from exc

    @router.post("/export-folder-dataset")
    def export_folder(request: FolderExportRequest) -> dict[str, Any]:
        try:
            safe_req = request
            if boundary is not None:
                safe_folder = _constrain_annotation_path(request.folder_path, allowed_root=boundary, must_exist=True, label="Annotation image folder")
                safe_out = _constrain_annotation_path(request.out_dir, allowed_root=boundary, must_exist=False, label="Annotation export folder")
                safe_items = [
                    it.model_copy(update={"image_path": _constrain_annotation_path(it.image_path, allowed_root=boundary, must_exist=True, label="Annotation image")})
                    for it in request.items
                ]
                safe_req = request.model_copy(update={"folder_path": safe_folder, "out_dir": safe_out, "items": safe_items})
            return export_folder_dataset(safe_req, canonical_class_taxonomy())
        except PathBoundaryError as exc:
            raise fail(exc, 403) from exc
        except FileExistsError as exc:
            raise fail(exc, 409) from exc
        except Exception as exc:
            raise fail(exc) from exc

    return router
