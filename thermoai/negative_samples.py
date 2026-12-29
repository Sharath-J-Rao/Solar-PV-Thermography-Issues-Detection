"""Persistent registry for background-only images shared by all training runs."""
from __future__ import annotations
import logging

import hashlib
import json
import os
import re
import shutil
import base64
import io
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .training import IMAGE_EXTENSIONS, EXCLUDED_DIRS, validate_negative_scope

NEGATIVE_SOURCE_EXTENSIONS = IMAGE_EXTENSIONS | {".btf", ".mbtiles"}

NEGATIVE_COUNT_CACHE_TTL = timedelta(minutes=10)

NEGATIVE_CATEGORIES = {
    "ground": "Ground",
    "sky": "Sky",
    "vegetation": "Vegetation",
    "reflections_glare": "Reflections / glare",
    "tracker_structure": "Tracker / mounting structures",
    "normal_pv": "Normal PV modules / non-defect surfaces",
    "other": "Other background",
}


def _iter_images(folder: Path):
    """Yield supported images recursively via os.scandir without per-file resolve() syscalls."""
    root_resolved = Path(folder).expanduser().resolve()
    stack: list[str] = [str(root_resolved)]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                subdirs: list[str] = []
                for entry in entries:
                    try:
                        name = entry.name
                        if entry.is_dir(follow_symlinks=False):
                            if not name.startswith(".") and name.lower() not in EXCLUDED_DIRS:
                                subdirs.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            dot = name.rfind(".")
                            if dot != -1 and name[dot:].lower() in IMAGE_EXTENSIONS:
                                yield Path(entry.path)
                    except OSError:
                        logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/negative_samples.py:54", exc_info=True)
                        continue
                if subdirs:
                    subdirs.sort(reverse=True)
                    stack.extend(subdirs)
        except OSError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/negative_samples.py:59", exc_info=True)
            continue


def _validate_crop_bounds(x: int, y: int, width: int, height: int, image_width: int, image_height: int) -> tuple[int, int, int, int]:
    """Validate crop selection: allows edge overhang (zero-padded automatically during read) if overlapping the source."""
    x, y, width, height = int(x), int(y), int(width), int(height)
    if width < 16 or height < 16:
        raise ValueError("The selected negative region must be at least 16 × 16 pixels")
    ix0, iy0 = max(0, x), max(0, y)
    ix1, iy1 = min(int(image_width), x + width), min(int(image_height), y + height)
    if ix1 <= ix0 or iy1 <= iy0:
        raise ValueError("The selected crop does not overlap the source image")
    return x, y, width, height


def _expand_edge_crop_box(
    xs: list[float], ys: list[float], pad_x: int, pad_y: int, image_width: int, image_height: int, min_side: int = 16
) -> tuple[int, int, int, int]:
    """Compute a padded crop box around (xs, ys); if clamping to an edge leaves < min_side, expand with zero-padding."""
    import math as _m
    raw_l = int(_m.floor(min(xs) - pad_x))
    raw_t = int(_m.floor(min(ys) - pad_y))
    raw_r = int(_m.ceil(max(xs) + pad_x))
    raw_b = int(_m.ceil(max(ys) + pad_y))
    left = max(0, raw_l)
    top = max(0, raw_t)
    right = min(int(image_width), raw_r)
    bottom = min(int(image_height), raw_b)
    if right <= left or bottom <= top:
        raise ValueError("Detection polygon does not overlap the source image")
    if right - left < min_side:
        need = min_side - (right - left)
        add_l = need // 2
        add_r = need - add_l
        left -= add_l
        right += add_r
    if bottom - top < min_side:
        need = min_side - (bottom - top)
        add_t = need // 2
        add_b = need - add_t
        top -= add_t
        bottom += add_b
    return left, top, right, bottom


def _raster_preview(path: Path, max_side: int = 2400) -> tuple[str, int, int, bool, dict[str, Any] | None]:
    """Create a small display preview from a raster without loading the full orthomosaic."""
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    from .inference import _fast_gdal_env, _safe_rasterio_open
    with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, path) as dataset:
        width, height = int(dataset.width), int(dataset.height)
        scale = min(1.0, float(max_side) / max(width, height))
        out_width = max(1, int(round(width * scale)))
        out_height = max(1, int(round(height * scale)))
        from .inference import (
            get_raster_display_profile, _apply_raster_display_scaling, raster_window_to_rgb,
        )
        indexes, value_range, palette_values = get_raster_display_profile(path)
        data = dataset.read(
            indexes=list(indexes), out_shape=(len(indexes), out_height, out_width),
            resampling=Resampling.nearest if palette_values is not None else Resampling.bilinear,
            masked=True,
        )
        valid = ~np.ma.getmaskarray(data)
        valid &= (dataset.dataset_mask(out_shape=(out_height, out_width),
                                       resampling=Resampling.nearest) > 0)[None, :, :]
        values = np.asarray(data.data)
        if palette_values is None:
            values = _apply_raster_display_scaling(values, indexes, dataset.scales, dataset.offsets)
            valid &= np.isfinite(values)
        rgb = raster_window_to_rgb(values, valid, value_range, palette_values, channel_first=True)
        from PIL import Image
        output = io.BytesIO()
        Image.fromarray(rgb, mode="RGB").save(output, format="JPEG", quality=92, optimize=True)
        is_georeferenced = bool(dataset.crs)
        geo_ref: dict[str, Any] | None = None
        if is_georeferenced and dataset.transform is not None:
            try:
                from rasterio.warp import transform as warp_transform, transform_bounds
                x0, y0 = dataset.transform * (0.0, 0.0)
                x1, y1 = dataset.transform * (float(width), 0.0)
                x2, y2 = dataset.transform * (0.0, float(height))
                lons, lats = warp_transform(dataset.crs, "EPSG:4326", [x0, x1, x2], [y0, y1, y2])
                wgs84_bounds = list(transform_bounds(dataset.crs, "EPSG:4326", *dataset.bounds))
                geo_ref = {
                    "crs": str(dataset.crs),
                    "native_transform": [float(v) for v in tuple(dataset.transform)[:6]],
                    "wgs84_bounds": [float(v) for v in wgs84_bounds],
                    "wgs84_basis": {
                        "origin": [float(lons[0]), float(lats[0])],
                        "u_vec": [float(lons[1] - lons[0]), float(lats[1] - lats[0])],
                        "v_vec": [float(lons[2] - lons[0]), float(lats[2] - lats[0])],
                    },
                }
            except Exception:
                geo_ref = None
        return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii"), width, height, is_georeferenced, geo_ref


def preview_negative_source(path_value: str) -> dict[str, Any]:
    """Return a display preview and original pixel dimensions for an image or orthomosaic."""
    source = Path(path_value).expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in NEGATIVE_SOURCE_EXTENSIONS:
        raise ValueError(f"Unsupported or missing image: {source}")
    if source.suffix.lower() in {".tif", ".tiff", ".btf", ".mbtiles"}:
        try:
            import math
            data_uri, width, height, is_georeferenced, geo_ref = _raster_preview(source)
            max_zoom = max(0, int(math.ceil(math.log2(max(width, height) / 256.0))))
            return {"preview": data_uri, "width": width, "height": height,
                    "is_orthomosaic": is_georeferenced, "preview_kind": "raster",
                    "geo_ref": geo_ref, "max_zoom": max_zoom, "tile_size": 256}
        except ImportError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 124")
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("Pillow is required for the Negative Samples crop editor. Install the app image dependencies.") from exc
    with Image.open(source) as image:
        width, height = image.size
        if image.mode in {"I", "F"} or image.mode.startswith("I;16"):
            import numpy as np
            from .vlm_review import _scale_channel
            scaled = _scale_channel(np.asarray(image, dtype=np.float32))
            display = Image.fromarray(scaled, mode="L").convert("RGB")
            display.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        else:
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            display = image.convert("RGB")
        output = io.BytesIO()
        display.save(output, format="JPEG", quality=88, optimize=True)
    return {"preview": "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii"),
            "width": width, "height": height, "is_orthomosaic": False, "preview_kind": "image"}


def render_negative_raster_tile(path_value: str, z: int, x: int, y: int, *, allowed_root: str | Path | None = None) -> bytes:
    """Render one bounded 256px native-pixel PNG tile for Negative Samples zoom clarity."""
    import math
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.windows import Window
    from PIL import Image
    from .inference import raster_window_to_rgb, get_raster_display_profile, _apply_raster_display_scaling

    from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file, reject_linked_path_components, resolve_within_root
    raw_src = Path(str(path_value)).expanduser()
    if is_link_or_reparse_point(raw_src):
        raise ValueError("Negative-sample raster path cannot be a symbolic link or reparse point.")
    if allowed_root is not None:
        boundary = Path(allowed_root).expanduser().resolve(strict=True)
        reject_linked_path_components(boundary, raw_src, label="Negative-sample raster")
        source = resolve_within_root(boundary, raw_src, label="Negative-sample raster", must_exist=True)
    else:
        source = raw_src.resolve(strict=True)
    if not is_regular_nonsymlink_file(source) or source.suffix.lower() not in {".tif", ".tiff", ".btf", ".mbtiles"}:
        raise ValueError(f"Unsupported raster for tiled preview: {source}")
    if not 0 <= z <= 24:
        raise ValueError("Tile zoom is outside the supported range.")
    tile_count = 1 << z
    if x < 0 or y < 0 or x >= tile_count or y >= tile_count:
        raise ValueError("Tile coordinates are outside the XYZ matrix.")

    from .inference import _fast_gdal_env, _safe_rasterio_open
    with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, source) as dataset:
        if not dataset.count or dataset.width < 1 or dataset.height < 1:
            raise ValueError("The raster has no readable image bands.")
        max_zoom = max(0, int(math.ceil(math.log2(max(dataset.width, dataset.height) / 256.0))))
        if z > max_zoom:
            raise ValueError("Tile zoom exceeds this raster's native pyramid.")
        indexes, value_range, palette_values = get_raster_display_profile(source)
        tile_span = 256 * (1 << (max_zoom - z))
        col_off, row_off = x * tile_span, y * tile_span
        if col_off >= dataset.width or row_off >= dataset.height:
            raise ValueError("Tile does not intersect the source raster.")
        window = Window(col_off, row_off, tile_span, tile_span)
        resampling = Resampling.nearest if palette_values is not None else Resampling.bilinear
        data = dataset.read(
            indexes=list(indexes), window=window,
            out_shape=(len(indexes), 256, 256),
            boundless=True, masked=True, resampling=resampling,
        )
        dataset_valid = dataset.dataset_mask(
            window=window, out_shape=(256, 256), boundless=True,
            resampling=Resampling.nearest,
        ) > 0
        pixel_centers = (np.arange(256, dtype=np.float64) + 0.5) * (tile_span / 256)
        dataset_valid &= (
            (row_off + pixel_centers[:, None] < dataset.height)
            & (col_off + pixel_centers[None, :] < dataset.width)
        )
        valid = ~np.ma.getmaskarray(data)
        valid &= dataset_valid[None, :, :]
        values = np.asarray(data.data)
        if palette_values is None:
            values = _apply_raster_display_scaling(values, indexes, dataset.scales, dataset.offsets)
            valid &= np.isfinite(values)
        rgb = raster_window_to_rgb(values, valid, value_range, palette_values, channel_first=True)
        alpha = (dataset_valid & np.any(valid, axis=0)).astype(np.uint8) * 255
        rgba = np.dstack((rgb, alpha))
        buf = io.BytesIO()
        Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")
        return buf.getvalue()


def _tile_offsets(length: int, tile_size: int, overlap: float) -> list[int]:
    """Return aligned tile starts that cover a dimension without tiny trailing slivers."""
    if length <= tile_size:
        return [0]
    step = max(1, int(round(tile_size * (1.0 - overlap))))
    starts = [0]
    while starts[-1] + tile_size < length:
        next_start = starts[-1] + step
        if next_start + tile_size >= length:
            next_start = length - tile_size
        if next_start <= starts[-1]:
            break
        starts.append(next_start)
    return starts


class NegativeSampleStore:
    """Read/write global background-sample folder references under the permanent Files directory."""

    def __init__(self, manifest_path: str | Path):
        self.path = Path(manifest_path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _read(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            sources = data.get("sources", []) if isinstance(data, dict) else []
            if not isinstance(sources, list):
                raise ValueError("The negative-sample manifest must contain a sources list")
            return [item for item in sources if isinstance(item, dict)]
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            raise ValueError(f"Cannot read the negative-sample registry {self.path}: {exc}") from exc

    def _write(self, sources: list[dict[str, Any]]) -> None:
        payload = {"schema_version": 1, "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "sources": sources}
        from .core.filesystem import atomic_write_json
        atomic_write_json(self.path, payload, indent=2, ensure_ascii=False, mode=0o644)

    def list_sources(self, *, refresh_counts: bool = False) -> list[dict[str, Any]]:
        """Return registered sources using manifest-cached counts for ordinary settings reads.

        Counts are refreshed on explicit request, when missing, or after a short TTL;
        this prevents a recursive walk of every background folder on every UI refresh.
        """
        result: list[dict[str, Any]] = []
        sources = self._read()
        changed = False
        now = datetime.now(timezone.utc)
        for item in sources:
            folder = Path(str(item.get("path", ""))).expanduser()
            cached_at = None
            try:
                cached_at = datetime.fromisoformat(str(item.get("count_scanned_utc", "")).replace("Z", "+00:00"))
                if cached_at.tzinfo is None:
                    cached_at = cached_at.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 281")
            cached_count = item.get("image_count")
            fresh = (
                not refresh_counts and isinstance(cached_count, int) and cached_count >= 0
                and cached_at is not None and now - cached_at <= NEGATIVE_COUNT_CACHE_TTL
            )
            if fresh:
                count = int(cached_count)
            else:
                count = sum(1 for _ in _iter_images(folder)) if folder.is_dir() else 0
                item["image_count"] = count
                item["count_scanned_utc"] = now.isoformat(timespec="seconds")
                changed = True
            category = str(item.get("category", "other"))
            result.append({"id": str(item.get("id", "")), "path": str(folder),
                           "category": category, "category_label": NEGATIVE_CATEGORIES.get(category, "Other background"),
                           "image_count": count, "added_utc": item.get("added_utc", "")})
        if changed:
            self._write(sources)
        return result

    def add_folder(
        self,
        folder_value: str,
        category: str,
        *,
        hard_negative: bool = False,
        negative_weight: float | None = None,
        negative_class_indices: list[int] | None = None,
        asset_path: str | None = None,
    ) -> dict[str, Any]:
        """Execute add folder on ``NegativeSampleStore``."""
        if category not in NEGATIVE_CATEGORIES:
            raise ValueError(f"Unsupported negative-sample category: {category}")
        folder = Path(folder_value).expanduser().resolve()
        cache_root = (self.path.parent.parent / "cache").resolve()
        if folder == cache_root or folder.is_relative_to(cache_root):
            raise ValueError("Negative-sample source folders cannot be inside the temporary application cache")
        if not folder.is_dir():
            raise ValueError(f"Negative-sample folder does not exist: {folder}")
        image_count = sum(1 for _ in _iter_images(folder))
        if image_count == 0:
            raise ValueError(f"No supported images were found in: {folder}")
        clean_cls_indices: list[int] | None = None
        if negative_class_indices is not None:
            from .config import load_class_map
            clean_cls_indices = validate_negative_scope(negative_class_indices, len(load_class_map().model_by_index))
        normalized = str(folder).casefold()
        sources = self._read()
        for item in sources:
            if str(item.get("path", "")).casefold() == normalized:
                if asset_path:
                    item["asset_path"] = asset_path
                item["category"] = category
                item["id"] = hashlib.sha256((normalized + "|" + category).encode("utf-8")).hexdigest()[:16]
                item["image_count"] = image_count
                item["count_scanned_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                if hard_negative:
                    item["hard_negative"] = True
                if negative_weight is not None:
                    item["negative_weight"] = float(negative_weight)
                if clean_cls_indices is not None:
                    item["negative_class_indices"] = clean_cls_indices
                self._write(sources)
                return {"id": item["id"], "path": str(folder), "category": category,
                        "category_label": NEGATIVE_CATEGORIES[category], "image_count": image_count,
                        "negative_class_indices": clean_cls_indices,
                        "already_registered": True}
        source_id = hashlib.sha256((normalized + "|" + category).encode("utf-8")).hexdigest()[:16]
        scanned_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        entry: dict[str, Any] = {
            "id": source_id, "path": str(folder), "category": category,
            "added_utc": scanned_at, "image_count": image_count,
            "count_scanned_utc": scanned_at,
        }
        if asset_path:
            entry["asset_path"] = asset_path
        if hard_negative:
            entry["hard_negative"] = True
        if negative_weight is not None:
            entry["negative_weight"] = float(negative_weight)
        if clean_cls_indices is not None:
            entry["negative_class_indices"] = clean_cls_indices
        sources.append(entry)
        self._write(sources)
        return {"id": source_id, "path": str(folder), "category": category,
                "category_label": NEGATIVE_CATEGORIES[category], "image_count": image_count,
                "negative_class_indices": clean_cls_indices,
                "already_registered": False}

    def clip_region(
        self, source_value: str, x: int, y: int, width: int, height: int, category: str,
        *, tile_orthomosaic: bool = False, tile_width: int = 1024, tile_height: int = 1024,
        overlap: float = 0.10,
    ) -> dict[str, Any]:
        """Save only a selected clean region, optionally splitting orthomosaics into training tiles."""
        if category not in NEGATIVE_CATEGORIES:
            raise ValueError(f"Unsupported negative-sample category: {category}")
        if tile_width < 64 or tile_height < 64 or tile_width > 8192 or tile_height > 8192:
            raise ValueError("Tile dimensions must be between 64 and 8192 pixels")
        if not 0.0 <= float(overlap) < 0.5:
            raise ValueError("Tile overlap must be between 0% and less than 50%")
        source = Path(source_value).expanduser().resolve(strict=True)
        if not source.is_file() or source.suffix.lower() not in NEGATIVE_SOURCE_EXTENSIONS:
            raise ValueError(f"Unsupported or missing image: {source}")
        x, y, width, height = (int(x), int(y), int(width), int(height))
        output_dir = self.path.parent / "clipped" / category
        output_dir.mkdir(parents=True, exist_ok=True)
        clip_id = uuid.uuid4().hex[:12]
        saved: list[dict[str, Any]] = []
        georeferenced = False

        if source.suffix.lower() in {".tif", ".tiff", ".btf", ".mbtiles"}:
            # Raster negatives must use the same global display normalization as
            # positive PNG tiles; raw uint16/float32 TIFFs create a training shortcut.
            from PIL import Image
            from .ingest import inspect_asset
            from .inference import _open_asset_window_reader, _to_rgb_uint8
            info = inspect_asset(source, calculate_hash=False)
            x, y, width, height = _validate_crop_bounds(x, y, width, height, info.width, info.height)
            georeferenced = bool(info.crs)
            do_tile = bool(tile_orthomosaic or georeferenced)
            offsets_x = _tile_offsets(width, tile_width, overlap) if do_tile else [0]
            offsets_y = _tile_offsets(height, tile_height, overlap) if do_tile else [0]
            with _open_asset_window_reader(source, info) as (read_window, value_range):
                for row_index, offset_y in enumerate(offsets_y):
                    for col_index, offset_x in enumerate(offsets_x):
                        tile_w = min(tile_width, width - offset_x) if do_tile else width
                        tile_h = min(tile_height, height - offset_y) if do_tile else height
                        crop_x, crop_y = x + offset_x, y + offset_y
                        array, valid = read_window(crop_x, crop_y, tile_w, tile_h)
                        rgb = _to_rgb_uint8(
                            array, valid, value_range=value_range, channel_first=True
                        )
                        out_path = output_dir / f"{clip_id}_{row_index:04d}_{col_index:04d}.png"
                        Image.fromarray(rgb).save(out_path, format="PNG", optimize=True)
                        saved.append({
                            "path": str(out_path), "x": crop_x, "y": crop_y,
                            "width": tile_w, "height": tile_h,
                            "source_crs": info.crs, "source_transform": list(info.transform),
                            "source_dtype": list(info.dtypes), "normalization": "shared_asset_percentile_rgb_uint8",
                        })
        else:
            try:
                from PIL import Image
            except ImportError as exc:
                raise ValueError("Pillow is required for the Negative Samples crop editor. Install the app image dependencies.") from exc
            with Image.open(source) as image:
                x, y, width, height = _validate_crop_bounds(x, y, width, height, image.width, image.height)
                region = image.crop((x, y, x + width, y + height))
                do_tile = bool(tile_orthomosaic)
                offsets_x = _tile_offsets(width, tile_width, overlap) if do_tile else [0]
                offsets_y = _tile_offsets(height, tile_height, overlap) if do_tile else [0]
                for row_index, offset_y in enumerate(offsets_y):
                    for col_index, offset_x in enumerate(offsets_x):
                        tile_w = min(tile_width, width - offset_x) if do_tile else width
                        tile_h = min(tile_height, height - offset_y) if do_tile else height
                        tile = region.crop((offset_x, offset_y, offset_x + tile_w, offset_y + tile_h))
                        # PNG keeps the decoded source pixels losslessly, regardless of the original JPEG compression.
                        out_path = output_dir / f"{clip_id}_{row_index:04d}_{col_index:04d}.png"
                        if tile.mode not in {"1", "L", "LA", "P", "RGB", "RGBA", "I", "I;16", "F"}:
                            tile = tile.convert("RGB")
                        if tile.mode == "P":
                            tile = tile.convert("RGBA" if "transparency" in tile.info else "RGB")
                        tile.save(out_path, format="PNG", optimize=True)
                        saved.append({"path": str(out_path), "x": x + offset_x, "y": y + offset_y,
                                      "width": tile_w, "height": tile_h})

        if not saved:
            raise ValueError("The selected region did not produce any negative-sample images")
        registration = self.add_folder(str(output_dir), category)
        record = {
            "clip_id": clip_id, "source_image": str(source), "source_name": source.name,
            "category": category, "category_label": NEGATIVE_CATEGORIES[category],
            "selection": {"x": x, "y": y, "width": width, "height": height},
            "tiled": len(saved) > 1 or bool(tile_orthomosaic or georeferenced),
            "tile_size": {"width": tile_width, "height": tile_height}, "overlap": float(overlap),
            "georeferenced_source": georeferenced, "saved_images": saved,
            "source_normalization": "shared_asset_percentile_rgb_uint8" if source.suffix.lower() in {".tif", ".tiff", ".btf", ".mbtiles"} else "decoded_rgb_png",
            "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        manifest_path = self.path.parent / "clipped_samples.json"
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"schema_version": 1, "clips": []}
            clips = existing.get("clips", []) if isinstance(existing, dict) else []
            clips.append(record)
            from .core.filesystem import atomic_write_json
            atomic_write_json(manifest_path, {"schema_version": 1, "clips": clips}, indent=2, ensure_ascii=False, mode=0o644)
        except (OSError, json.JSONDecodeError, TypeError):
            # The images and registry are authoritative; metadata is supplementary.
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 437")
        return {"clip_id": clip_id, "source_image": str(source), "category": category,
                "saved_count": len(saved), "saved_images": saved, "output_folder": str(output_dir),
                "registered_source": registration, "tiled": record["tiled"],
                "georeferenced_source": georeferenced, "tile_width": tile_width,
                "tile_height": tile_height, "overlap": float(overlap)}

    def remove(self, source_id: str) -> bool:
        """Execute remove on ``NegativeSampleStore``."""
        sources = self._read()
        retained = [item for item in sources if str(item.get("id", "")) != source_id]
        if len(retained) == len(sources):
            return False
        self._write(retained)
        return True

    def collect_images(self) -> list[dict[str, Any]]:
        """Return a deduplicated list of source image paths and their background category / class-scoped mask."""
        output: list[dict[str, Any]] = []
        seen: set[str] = set()
        from .config import load_class_map
        class_count = len(load_class_map().model_by_index)
        for item in self._read():
            folder = Path(str(item.get("path", ""))).expanduser()
            if not folder.is_dir():
                raise ValueError(f"Registered negative-sample folder is missing: {folder}")
            category = str(item.get("category", "other"))
            is_hard = bool(item.get("hard_negative")) or ("hard_negatives" in {p.casefold() for p in folder.parts})
            raw_cls_idx = item.get("negative_class_indices")
            cls_idx_list = validate_negative_scope(raw_cls_idx, class_count)
            if "reviewer_verified_fp" in folder.parts and not cls_idx_list:
                logging.warning("Skipping legacy reviewer crops with no class scope. Re-review these examples in %s", folder)
                continue
            meta_path = folder.parent / "class_only_negative_manifest.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
            allowed = {Path(p).name for p in meta.get("images", [])}
            if meta and (not cls_idx_list or cls_idx_list != meta.get("negative_class_indices")):
                raise ValueError(f"Conflicting negative class scope in {meta_path}")
            neg_w = item.get("negative_weight")
            for image_path in _iter_images(folder):
                if meta and image_path.name not in allowed:
                    continue
                key = str(image_path).casefold()
                if key in seen:
                    continue
                seen.add(key)
                rec_out: dict[str, Any] = {"path": str(image_path), "category": category, "source": str(folder)}
                if item.get("asset_path") or meta.get("asset_path"):
                    rec_out["asset_path"] = item.get("asset_path") or meta["asset_path"]
                if is_hard:
                    rec_out["hard_negative"] = "1"
                if cls_idx_list:
                    rec_out["negative_class_indices"] = cls_idx_list
                if neg_w is not None:
                    rec_out["negative_weight"] = float(neg_w)
                output.append(rec_out)
        return output


def export_excluded_detection_crops(
    records: list[dict[str, Any]], output_dir: str | Path, *, run_id: str, module_type: str,
    padding_fraction: float = 0.20,
) -> dict[str, Any]:
    """Export only reviewer-excluded detections as technology-separated hard negatives.

    All persisted detection polygons use source-pixel coordinates, including those
    associated with georeferenced rasters. The affine is retained as provenance.
    Unsupported or unsafe records are skipped rather than assigned guessed coordinates.
    """
    import math
    import re
    from .module_types import normalize_module_type, module_type_folder_name

    technology = normalize_module_type(module_type, allow_mixed=False)
    folder_name = module_type_folder_name(technology)
    if not math.isfinite(float(padding_fraction)) or not 0.0 <= float(padding_fraction) <= 1.0:
        raise ValueError("Crop padding must be between 0 and 1")
    output = Path(output_dir).expanduser()
    if output.exists() and output.is_symlink():
        raise ValueError("Hard-negative output cannot be a symbolic link")
    output.mkdir(parents=True, exist_ok=False)
    images_dir = output / "images"
    images_dir.mkdir()
    exported: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for record in records:
        detection_id = str(record.get("id") or "")
        if not record.get("excluded") or not record.get("excluded_at"):
            skipped.append({"detection_id": detection_id, "reason": "Detection was not explicitly excluded by a reviewer."})
            continue
        asset_value = str(record.get("asset_path") or "")
        try:
            asset = Path(asset_value).expanduser()
            if asset.is_symlink() or not asset.is_file():
                raise ValueError("Source asset is missing or linked")
            asset = asset.resolve(strict=True)
            geometry = record.get("geometry") if isinstance(record.get("geometry"), dict) else {}
            polygon = geometry.get("polygon") or []
            points = [(float(point[0]), float(point[1])) for point in polygon]
            if len(points) < 3 or not all(math.isfinite(value) for point in points for value in point):
                raise ValueError("Detection polygon is invalid")
            measurement = record.get("measurement") if isinstance(record.get("measurement"), dict) else {}
            coordinate_space = str(geometry.get("coordinate_space") or measurement.get("coordinate_space") or "")
            stem = re.sub(r"[^A-Za-z0-9_-]+", "_", detection_id)[:80] or uuid.uuid4().hex
            xs, ys = [point[0] for point in points], [point[1] for point in points]
            source_crs = None
            source_transform = None
            crop_window_px = None
            if asset.suffix.lower() in {".tif", ".tiff", ".btf", ".mbtiles"}:
                from PIL import Image
                if coordinate_space not in {"georeferenced", "image_pixels"}:
                    raise ValueError("Unsupported coordinate space; refusing to guess crop coordinates")
                px, py = xs, ys
                pad_x = max(8, int((max(px) - min(px)) * padding_fraction))
                pad_y = max(8, int((max(py) - min(py)) * padding_fraction))
                try:
                    from .ingest import inspect_asset
                    from .inference import _open_asset_window_reader, _to_rgb_uint8
                    info = inspect_asset(asset, calculate_hash=False)
                    source_crs = info.crs
                    source_transform = list(info.transform) if info.transform else None
                    left, top, right, bottom = _expand_edge_crop_box(px, py, pad_x, pad_y, info.width, info.height, min_side=16)
                    crop_window_px = [left, top, right - left, bottom - top]
                    with _open_asset_window_reader(asset, info) as (read_window, value_range):
                        data, valid = read_window(left, top, right - left, bottom - top)
                    rgb = _to_rgb_uint8(data, valid, value_range=value_range, channel_first=True)
                except Exception as raster_exc:
                    if "does not overlap" in str(raster_exc):
                        raise
                    import numpy as np
                    import tifffile
                    from .vlm_review import _scale_channel
                    arr_t = tifffile.imread(str(asset))
                    if arr_t.ndim == 3 and arr_t.shape[0] in (1, 3, 4) and arr_t.shape[2] not in (1, 3, 4):
                        arr_t = np.moveaxis(arr_t, 0, 2)
                    th, tw = int(arr_t.shape[0]), int(arr_t.shape[1])
                    left, top, right, bottom = _expand_edge_crop_box(px, py, pad_x, pad_y, tw, th, min_side=16)
                    crop_window_px = [left, top, right - left, bottom - top]
                    cw, ch = right - left, bottom - top
                    ix0, iy0 = max(0, left), max(0, top)
                    ix1, iy1 = min(tw, right), min(th, bottom)
                    if ix0 == left and iy0 == top and ix1 == right and iy1 == bottom:
                        sub_t = arr_t[top:bottom, left:right]
                    else:
                        out_shape = (ch, cw) if arr_t.ndim == 2 else (ch, cw, arr_t.shape[2])
                        sub_t = np.zeros(out_shape, dtype=arr_t.dtype)
                        dx, dy = ix0 - left, iy0 - top
                        sub_t[dy:dy + (iy1 - iy0), dx:dx + (ix1 - ix0)] = arr_t[iy0:iy1, ix0:ix1]
                    if sub_t.ndim == 2:
                        g8 = sub_t if sub_t.dtype == np.uint8 else _scale_channel(sub_t)
                        rgb = np.repeat(g8[:, :, None], 3, axis=2)
                    elif sub_t.dtype == np.uint8 and sub_t.shape[2] >= 3:
                        rgb = sub_t[:, :, :3].copy()
                    else:
                        chs = [_scale_channel(sub_t[:, :, idx]) for idx in range(min(3, sub_t.shape[2]))]
                        rgb = np.stack(chs[:3], axis=2) if len(chs) >= 3 else np.repeat(chs[0][:, :, None], 3, axis=2)
                crop_path = images_dir / f"{stem}.png"
                Image.fromarray(rgb).save(crop_path, format="PNG", optimize=True)
            else:
                from PIL import Image
                # Persisted OBB polygons use source pixels for both raw frames and georeferenced PNG/JPEG assets.
                if coordinate_space not in {"georeferenced", "image_pixels"}:
                    raise ValueError("Unsupported coordinate space; refusing to guess crop coordinates")
                with Image.open(asset) as image:
                    pad_x = max(8, int((max(xs) - min(xs)) * padding_fraction))
                    pad_y = max(8, int((max(ys) - min(ys)) * padding_fraction))
                    left, top, right, bottom = _expand_edge_crop_box(xs, ys, pad_x, pad_y, image.width, image.height, min_side=16)
                    crop_window_px = [left, top, right - left, bottom - top]
                    crop = image.crop((left, top, right, bottom))
                    if crop.mode == "RGBA":
                        crop = crop.convert("RGB")
                    crop_path = images_dir / f"{stem}.png"
                    crop.save(crop_path, format="PNG")
            exported.append({
                "detection_id": detection_id, "source_asset": str(asset),
                "crop": crop_path.relative_to(output).as_posix(), "excluded_at": record.get("excluded_at"),
                "review_status": record.get("review_status"), "notes": record.get("notes", ""),
                "coordinate_space": coordinate_space, "crop_window_px": crop_window_px,
                "source_crs": source_crs, "source_transform": source_transform,
                "normalization": "shared_asset_percentile_rgb_uint8" if source_crs is not None or asset.suffix.lower() in {".tif", ".tiff", ".btf", ".mbtiles"} else "decoded_rgb_png",
            })
        except Exception as exc:
            skipped.append({"detection_id": detection_id, "reason": f"{type(exc).__name__}: {exc}"})

    manifest = {
        "schema_version": 1, "run_id": str(run_id), "module_type": technology,
        "dataset_folder": folder_name, "purpose": "reviewer_verified_false_positive_hard_negatives",
        "images": exported, "skipped": skipped,
    }
    (output / "hard_negative_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return {"output_dir": str(output), "module_type": technology, "exported_count": len(exported),
            "skipped_count": len(skipped), "exported": exported, "skipped": skipped,
            "manifest_path": str(output / "hard_negative_manifest.json")}


def sync_reviewer_hard_negative_crop(
    *,
    store: Any,
    app_home: Path,
    job_id: str,
    detection_id: str,
) -> bool:
    """Export a single human-reviewed false-positive detection crop into `hard_negatives` (2.0x BCE weight).

    Manual/GeoJSON boxes (`man-*`) are never mined as hard negatives.
    """
    det_str = str(detection_id or "").strip()
    if not det_str or (det_str.startswith("man-") and not det_str.startswith("man-det-")):
        return False
    job = (store.get_job_summary(job_id) or store.get_job(job_id) or {}) if job_id else {}
    run_id = str(job.get("run_id") or "")
    if not run_id:
        ctx = store.get_detection_inference_context(det_str) or {}
        run_id = str(ctx.get("run_id") or "")
        job_id = str(ctx.get("job_id") or job_id or "")
        if job_id and not job:
            job = store.get_job_summary(job_id) or store.get_job(job_id) or {}
    if not run_id:
        return False
    rows = store.list_detections_by_ids(run_id, [det_str])
    if not rows:
        return False
    rec = dict(rows[0])
    if bool(rec.get("manual")) and not det_str.startswith("man-det-"):
        return False
    # Ensure export_excluded_detection_crops sees excluded=True + excluded_at timestamp for human-rejected items
    if not rec.get("excluded"):
        rec["excluded"] = True
    if not rec.get("excluded_at"):
        rec["excluded_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    from .module_types import module_type_folder_name, normalize_module_type
    raw_mod = str((job.get("request") or {}).get("module_type") or (job.get("result") or {}).get("module_type") or "other")
    try:
        eff_tech = normalize_module_type(raw_mod, allow_mixed=False)
    except ValueError:
        eff_tech = "other"
    folder_slug = module_type_folder_name(eff_tech)

    pool_dir = Path(app_home) / "negative_samples" / "hard_negatives" / folder_slug / "reviewer_verified_fp"
    from .config import load_class_map
    idx = rec.get("model_index", rec.get("class_index"))
    if type(idx) is not int or idx not in load_class_map().model_by_index:
        return False
    if not rec.get("asset_path"):
        return False
    source_path = str(Path(str(rec["asset_path"])).resolve())
    source_key = hashlib.sha256(source_path.casefold().encode("utf-8")).hexdigest()[:16]
    pool_dir = pool_dir / f"c{idx}_{source_key}"
    images_dir = pool_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{run_id[:10]}_{det_str}")[:88]
    target_png = images_dir / f"{safe_stem}.png"
    if not target_png.is_file():
        tmp_stage = Path(app_home) / "cache" / f"hn_stage_{uuid.uuid4().hex[:10]}"
        try:
            rec_copy = {**rec, "id": safe_stem}
            res = export_excluded_detection_crops([rec_copy], tmp_stage, run_id=run_id, module_type=eff_tech)
            if int(res.get("exported_count") or 0) < 1:
                return False
            built_png = tmp_stage / res["exported"][0]["crop"]
            if not built_png.is_file():
                return False
            shutil.copy2(built_png, target_png)
        finally:
            shutil.rmtree(tmp_stage, ignore_errors=True)

    neg_store = NegativeSampleStore(Path(app_home) / "negative_samples" / "negative_samples.json")
    neg_store.add_folder(str(images_dir), "normal_pv", hard_negative=True, negative_weight=2.0,
                         negative_class_indices=[idx], asset_path=source_path)
    return True


def remove_reviewer_hard_negative_crop(
    *,
    store: Any,
    app_home: Path,
    job_id: str,
    detection_id: str,
) -> bool:
    """Remove a previously harvested human-reviewed hard-negative PNG if the reviewer undoes or confirms the box."""
    det_str = str(detection_id or "").strip()
    if not det_str:
        return False
    run_id = ""
    if job_id:
        j = store.get_job_summary(job_id) or {}
        run_id = str(j.get("run_id") or "")
    if not run_id:
        ctx = store.get_detection_inference_context(det_str) or {}
        run_id = str(ctx.get("run_id") or "")
    hn_root = Path(app_home) / "negative_samples" / "hard_negatives"
    if not hn_root.is_dir():
        return False
    safe_tail = re.sub(r"[^A-Za-z0-9_-]+", "_", det_str)[:70]
    safe_full = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{run_id[:10]}_{det_str}")[:88] if run_id else ""
    removed = False
    neg_json = Path(app_home) / "negative_samples" / "negative_samples.json"
    neg_store = NegativeSampleStore(neg_json)
    for png in list(hn_root.rglob("*.png")):
        if png.stem == safe_full or png.stem == safe_tail or png.stem.endswith(f"_{safe_tail}"):
            parent_imgs = png.parent
            png.unlink(missing_ok=True)
            removed = True
            # If the registered images folder is now empty, unregister it cleanly so NegativeSampleStore never sees an empty dir
            if parent_imgs.is_dir() and not any(parent_imgs.glob("*.png")):
                for src_item in list(neg_store._read()):
                    if Path(str(src_item.get("path", ""))).expanduser().resolve(strict=False) == parent_imgs.resolve(strict=False):
                        neg_store.remove(str(src_item.get("id", "")))
    return removed


def import_negative_samples_from_geojson(
    *,
    neg_store: NegativeSampleStore,
    app_home: str | Path,
    source_path: str | Path,
    geojson_path: str | Path,
    geojson_crs: str | None = None,
    category: str = "normal_pv",
    as_hard_negative_2x: bool = False,
    module_type: str = "crystalline_silicon",
    tile_clean_modules_1024: bool = True,
    padding_fraction: float = 0.25,
) -> dict[str, Any]:
    """Import clean module polygons (1.0x 1024x1024 background tiles) or false-issue polygons (2.0x hard-negative crops) from a GeoJSON."""
    import math
    import numpy as np
    from PIL import Image
    from pyproj import CRS, Transformer
    from shapely.geometry import Polygon, box, shape
    from shapely.ops import unary_union
    from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
    from .geo import coerce_affine
    from .inference import _open_asset_window_reader, _pad_tile, _to_rgb_uint8
    from .ingest import inspect_asset
    from .missed_geojson_import import _first_sample_coord, _geojson_crs, _polygon_parts
    from .module_types import module_type_folder_name, normalize_module_type
    from .tiling import make_tile_windows

    if category not in NEGATIVE_CATEGORIES:
        raise ValueError(f"Unsupported negative-sample category: {category}")
    src = Path(source_path).expanduser()
    if is_link_or_reparse_point(src) or not is_regular_nonsymlink_file(src):
        raise ValueError(f"Orthomosaic / raster file not found: {source_path}")
    src = src.resolve(strict=True)
    gj = Path(geojson_path).expanduser()
    if is_link_or_reparse_point(gj) or not is_regular_nonsymlink_file(gj):
        raise ValueError(f"GeoJSON file not found: {geojson_path}")
    gj = gj.resolve(strict=True)

    info = inspect_asset(src, calculate_hash=False)
    W, H = int(info.width), int(info.height)
    crs_text = getattr(info, "crs_wkt", None) or info.crs
    transform_vals = info.transform
    if not crs_text or not transform_vals:
        prj_p = src.with_suffix(".prj")
        if prj_p.is_file():
            crs_text = prj_p.read_text(encoding="utf-8", errors="ignore").strip() or None
        for wf_ext in (".tfw", ".pgw", ".jgw", ".wld"):
            wf_p = src.with_suffix(wf_ext)
            if wf_p.is_file():
                nums = [float(x.strip()) for x in wf_p.read_text(encoding="utf-8").splitlines() if x.strip()]
                if len(nums) >= 6:
                    a_w, d_w, b_w, e_w, c_c, f_c = nums[:6]
                    transform_vals = (a_w, b_w, c_c - 0.5 * a_w - 0.5 * b_w, d_w, e_w, f_c - 0.5 * d_w - 0.5 * e_w)
                    break
    if not crs_text or not transform_vals:
        raise ValueError("GeoJSON negative import requires a georeferenced orthomosaic with a valid CRS and affine transform.")

    doc = json.loads(gj.read_text(encoding="utf-8-sig"))
    features = doc.get("features") if isinstance(doc, dict) else None
    if not isinstance(features, list) or not features:
        raise ValueError("GeoJSON must be a FeatureCollection with at least 1 polygon feature.")

    raster_crs = CRS.from_user_input(crs_text)
    explicit_crs = geojson_crs.strip() if isinstance(geojson_crs, str) and geojson_crs.strip() else None
    sample_xy = _first_sample_coord(features)
    if explicit_crs:
        input_crs = CRS.from_user_input(explicit_crs)
    elif sample_xy is not None and (abs(sample_xy[0]) > 180.0 or abs(sample_xy[1]) > 90.0) and raster_crs.is_projected:
        try:
            dec = _geojson_crs(doc, None)
            input_crs = raster_crs if dec.is_geographic else dec
        except Exception:
            input_crs = raster_crs
    else:
        try:
            input_crs = _geojson_crs(doc, None)
        except Exception:
            input_crs = CRS.from_epsg(4326)

    inv_aff = ~coerce_affine(transform_vals[:6])
    transformer = Transformer.from_crs(input_crs, raster_crs, always_xy=True)
    raster_box = box(0.0, 0.0, float(W), float(H))

    px_polys: list[Polygon] = []
    for feat in features:
        if not isinstance(feat, dict):
            continue
        geom_j = feat.get("geometry")
        if not isinstance(geom_j, dict) or geom_j.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        try:
            g_obj = shape(geom_j)
            for part in _polygon_parts(g_obj):
                xy = [(float(pt[0]), float(pt[1])) for pt in part.exterior.coords]
                if input_crs != raster_crs:
                    xs, ys = transformer.transform([p[0] for p in xy], [p[1] for p in xy], errcheck=True)
                else:
                    xs, ys = [p[0] for p in xy], [p[1] for p in xy]
                ring_px = [inv_aff * (float(x), float(y)) for x, y in zip(xs, ys)]
                if not all(math.isfinite(x) and math.isfinite(y) for x, y in ring_px):
                    continue
                p_px = Polygon(ring_px).intersection(raster_box)
                for sp in _polygon_parts(p_px):
                    if sp.area >= 4.0:
                        px_polys.append(sp)
        except Exception:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/negative_samples.py:944", exc_info=True)
            continue

    if not px_polys:
        raise ValueError("0 GeoJSON polygons overlapped this orthomosaic's bounds. Check the CRS or selected orthomosaic.")

    home = Path(app_home).expanduser().resolve()
    batch_id = hashlib.sha256(f"{src}|{gj}|{len(px_polys)}|{as_hard_negative_2x}".encode("utf-8")).hexdigest()[:10]
    if as_hard_negative_2x:
        norm_tech = normalize_module_type(module_type, allow_mixed=False)
        folder_slug = module_type_folder_name(norm_tech)
        out_dir = home / "negative_samples" / "hard_negatives" / folder_slug / f"geojson_fp_{src.stem[:24]}_{batch_id}" / "images"
    else:
        out_dir = neg_store.path.parent / "geojson_clean" / category / f"{src.stem[:28]}_{batch_id}"
    out_dir.mkdir(parents=True, exist_ok=True)

    saved_files: list[str] = []
    with _open_asset_window_reader(src, info) as (read_window, value_range):
        if (not as_hard_negative_2x) and tile_clean_modules_1024:
            union_geom = unary_union(px_polys)
            windows = make_tile_windows(W, H, overlap_fraction=0.10, tile_width=1024, tile_height=1024)
            for win in windows:
                w_box = box(float(win.x_off), float(win.y_off), float(win.x_off + win.width), float(win.y_off + win.height))
                if not union_geom.intersects(w_box):
                    continue
                arr, valid = read_window(win.x_off, win.y_off, win.width, win.height)
                if not np.any(valid):
                    continue
                rgb = _pad_tile(_to_rgb_uint8(arr, valid, value_range=value_range, channel_first=(info.kind == "raster")), win)
                out_p = out_dir / f"clean_{win.tile_id}_{batch_id}.png"
                Image.fromarray(rgb).save(out_p, format="PNG", optimize=True)
                saved_files.append(str(out_p))
        else:
            for idx, poly in enumerate(px_polys[:1500]):
                bx0, by0, bx1, by1 = poly.bounds
                span_w = max(16.0, bx1 - bx0)
                span_h = max(16.0, by1 - by0)
                pad_x = max(48.0, span_w * float(padding_fraction))
                pad_y = max(48.0, span_h * float(padding_fraction))
                cx0 = max(0, int(math.floor(bx0 - pad_x)))
                cy0 = max(0, int(math.floor(by0 - pad_y)))
                cx1 = min(W, int(math.ceil(bx1 + pad_x)))
                cy1 = min(H, int(math.ceil(by1 + pad_y)))
                cw, ch = cx1 - cx0, cy1 - cy0
                if cw < 16 or ch < 16:
                    continue
                arr, valid = read_window(cx0, cy0, cw, ch)
                if not np.any(valid):
                    continue
                rgb = _to_rgb_uint8(arr, valid, value_range=value_range, channel_first=(info.kind == "raster"))
                out_p = out_dir / f"{'fp2x' if as_hard_negative_2x else 'neg1x'}_{idx:04d}_{batch_id}.png"
                Image.fromarray(rgb).save(out_p, format="PNG", optimize=True)
                saved_files.append(str(out_p))

    if not saved_files:
        raise ValueError("No valid raster pixels were found inside the imported GeoJSON polygons.")

    reg = neg_store.add_folder(str(out_dir), category)
    return {
        "status": "imported",
        "matched_polygons": len(px_polys),
        "saved_count": len(saved_files),
        "weight": "2.0x_hard_negative" if as_hard_negative_2x else "1.0x_negative",
        "output_folder": str(out_dir),
        "registered_source": reg,
        "sources": neg_store.list_sources(refresh_counts=True),
    }


def export_class_only_negative_tiles(
    *,
    store: Any,
    app_home: str | Path,
    job_id: str,
    class_indices: list[int],
    asset_path: str | Path | None = None,
    max_tiles: int = 32,
    negative_weight: float = 2.0,
    retire_from_review: bool = True,
    tile_size: int = 1024,
) -> dict[str, Any]:
    """Export 1024x1024 tiles where selected false classes fired into a class-scoped 2.0x negative pool.

    Only the selected `class_indices` are activated as absent (with `negative_weight` BCE penalty) in
    `supervision_manifest.json`; all other defect classes inside the same tiles are masked as unknown
    so genuine defects (e.g. Hotspots, Module Hot, String Hot) are never penalized.
    """
    import re
    from .annotation import _render_tile_png_with_reader
    from .config import load_class_map
    from .ingest import inspect_asset
    from .inference import _open_asset_window_reader
    from .tiling import make_tile_windows

    cmap = load_class_map()
    valid_indices = sorted({
        int(c) for c in (class_indices or [])
        if not isinstance(c, bool) and int(c) in cmap.model_by_index
    })
    if not valid_indices:
        raise ValueError("Select at least one valid class index to send as class-only 2.0x negative feedback.")

    job = store.get_job_summary(job_id)
    if job is None or job.get("kind") != "inference" or not job.get("run_id"):
        raise ValueError("Class-only 2.0x negative feedback requires an inference job.")
    run_id = str(job["run_id"])
    req_doc = job.get("request") if isinstance(job.get("request"), dict) else {}
    res_doc = job.get("result") if isinstance(job.get("result"), dict) else {}

    resolved_asset_str = str(asset_path or "").strip()
    if not resolved_asset_str:
        assets_list = res_doc.get("assets") or []
        if assets_list and isinstance(assets_list[0], dict):
            resolved_asset_str = str(assets_list[0].get("asset_path") or assets_list[0].get("path") or "").strip()
    if not resolved_asset_str:
        resolved_asset_str = str(req_doc.get("asset_path") or "").strip()
    if not resolved_asset_str:
        raise ValueError("Could not resolve source orthomosaic/image path for this run.")

    source = Path(resolved_asset_str).expanduser().resolve(strict=True)
    info = inspect_asset(str(source), calculate_hash=False)
    W, H = int(info.width), int(info.height)

    valid_set = set(valid_indices)
    norm_src_cf = str(source).replace("\\", "/").casefold()
    raw_run_rows = store.list_detections(
        run_id, limit=-1, include_retired=False, include_excluded=True
    )
    all_rows = [
        r for r in raw_run_rows
        if not r.get("asset_path")
        or str(Path(str(r["asset_path"])).expanduser().resolve(strict=False)).replace("\\", "/").casefold() == norm_src_cf
    ]
    matching_rows: list[dict[str, Any]] = []
    matching_ids: list[str] = []
    for row in all_rows:
        c_idx = int(row.get("model_index", row.get("class_index", -1)))
        if c_idx in valid_set:
            if row.get("review_status") in {"approved", "confirmed"} or row.get("manual"):
                raise ValueError("Selected class has confirmed or manual detections. Reject individual false boxes instead.")
            matching_rows.append(row)
            rid = str(row.get("id") or "").strip()
            if rid:
                matching_ids.append(rid)

    if not matching_rows:
        raise ValueError("No active detections on this run match the selected false classes.")

    tw = min(int(tile_size), max(64, W))
    th = min(int(tile_size), max(64, H))
    windows = make_tile_windows(W, H, overlap_fraction=0.10, tile_width=tw, tile_height=th)

    tile_hits: dict[int, int] = {}
    for row in matching_rows:
        pts = ((row.get("geometry") or {}).get("polygon") if isinstance(row.get("geometry"), dict) else None) or row.get("polygon") or []
        if not isinstance(pts, list) or len(pts) < 3:
            continue
        try:
            cx = sum(float(p[0]) for p in pts) / len(pts)
            cy = sum(float(p[1]) for p in pts) / len(pts)
        except (TypeError, ValueError, IndexError):
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/negative_samples.py:1104", exc_info=True)
            continue
        for w_idx, win in enumerate(windows):
            if win.x_off <= cx <= (win.x_off + win.width) and win.y_off <= cy <= (win.y_off + win.height):
                tile_hits[w_idx] = tile_hits.get(w_idx, 0) + 1
                break

    cap_tiles = max(1, min(128, int(max_tiles or 32)))
    ranked_tile_indices = [idx for idx, _ in sorted(tile_hits.items(), key=lambda kv: (-kv[1], kv[0]))[:cap_tiles]]
    if not ranked_tile_indices:
        raise ValueError("No selected false detections could be located on this image.")

    cls_sig = "_".join(str(c) for c in valid_indices)
    cls_hash = hashlib.sha256(f"{source.resolve()}|{cls_sig}".encode("utf-8")).hexdigest()[:10]
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", source.stem)[:24] or "site"
    home = Path(app_home).expanduser().resolve()
    out_parent = home / "negative_samples" / "class_only_2x" / f"{safe_stem}_{cls_hash}"
    out_images = out_parent / "images"
    out_images.mkdir(parents=True, exist_ok=True)

    exported_files: list[str] = []
    with _open_asset_window_reader(source, info) as (read_window, value_range):
        for rank_i, w_idx in enumerate(ranked_tile_indices):
            win = windows[w_idx]
            png_bytes = _render_tile_png_with_reader(info, win, read_window, value_range)
            if not png_bytes:
                continue
            out_png = out_images / f"clsneg2x_{rank_i:03d}_{win.tile_id}.png"
            out_png.write_bytes(png_bytes)
            exported_files.append(str(out_png.resolve()))

    if not exported_files:
        raise ValueError("Could not render any valid tiles for the selected false classes.")

    class_names = [
        str(cmap.model_by_index[c].get("display_name") or cmap.model_by_index[c].get("name"))
        for c in valid_indices
    ]
    eff_weight = max(1.0, min(10.0, float(negative_weight or 2.0)))
    manifest_doc = {
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "purpose": "class_only_2x_negative_feedback",
        "job_id": str(job_id),
        "run_id": run_id,
        "asset_path": str(source),
        "negative_class_indices": valid_indices,
        "negative_class_names": class_names,
        "negative_weight": eff_weight,
        "tile_count": len(exported_files),
        "false_box_count": len(matching_rows),
        "images": exported_files,
    }
    (out_parent / "class_only_negative_manifest.json").write_text(
        json.dumps(manifest_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    neg_store = NegativeSampleStore(home / "negative_samples" / "negative_samples.json")
    reg_info = neg_store.add_folder(
        str(out_images),
        "other",
        hard_negative=True,
        negative_weight=eff_weight,
        negative_class_indices=valid_indices,
    )

    retired_count = 0
    if retire_from_review and matching_ids:
        if hasattr(store, "retire_detections_bulk"):
            retired_count = int(store.retire_detections_bulk(job_id, matching_ids))
        else:
            for mid in matching_ids:
                store.retire_detection(job_id, mid)
                retired_count += 1

    return {
        "status": "exported",
        "job_id": str(job_id),
        "run_id": run_id,
        "class_indices": valid_indices,
        "class_names": class_names,
        "negative_weight": eff_weight,
        "tiles_exported": len(exported_files),
        "false_box_count": len(matching_rows),
        "retired_count": retired_count,
        "folder": str(out_images),
        "source_id": reg_info.get("id"),
    }
