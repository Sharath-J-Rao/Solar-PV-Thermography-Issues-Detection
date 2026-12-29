"""Pure GeoJSON hashing, class-alias resolution, OBB fitting, and pixel-projection helpers.

Extracted from ``thermoai/missed_geojson_import.py`` (REM-01c) so standalone callers and tests
can exercise canonical GeoJSON issue hashing, taxonomy alias mapping, and rotated OBB fitting
independently while preserving 100% re-export parity in ``thermoai.missed_geojson_import``.
"""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty

import hashlib
import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any

import numpy as np
from shapely.geometry import Polygon, box

from .config import canonical_class_entries
from .dataset_builder import _polygon_parts
from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
from .store import SQLiteStore


class MissedGeoJSONImportError(ValueError):
    """Raised when an external manual GeoJSON cannot be safely projected or diffed."""


def _round_geojson_coords_recursive(coords: Any, precision: int = 6) -> Any:
    if isinstance(coords, (list, tuple)):
        if coords and isinstance(coords[0], (int, float)):
            return [round(float(v), precision) for v in coords[:2]]
        return [_round_geojson_coords_recursive(item, precision) for item in coords]
    return coords


def compute_geojson_issues_sha256(
    *,
    geojson_path: str | Path | None = None,
    geojson_data: dict[str, Any] | None = None,
) -> str | None:
    """Compute a deterministic SHA-256 over the canonical issue features of a GeoJSON layer.

    Same orthomosaic/site name with DIFFERENT issues yields a distinct hash; identical issues
    yield the same hash regardless of whitespace or JSON key ordering.
    """
    doc = geojson_data
    raw_bytes: bytes | None = None
    if doc is None and geojson_path and str(geojson_path).strip():
        gp = Path(str(geojson_path).strip()).expanduser()
        if is_link_or_reparse_point(gp) or not gp.is_file():
            return None
        try:
            raw_bytes = gp.read_bytes()
            doc = json.loads(raw_bytes.decode("utf-8-sig"))
        except Exception:
            return hashlib.sha256(raw_bytes).hexdigest() if raw_bytes else None
    if not isinstance(doc, dict) or not isinstance(doc.get("features"), list):
        return hashlib.sha256(raw_bytes).hexdigest() if raw_bytes else None

    canonical_rows: list[str] = []
    class_keys = (
        "class_index", "model_index", "class_id", "class_name", "class",
        "category", "defect_type", "anomaly_type", "issue_type", "type", "label", "name",
        "excluded", "review_status", "status",
    )
    for feat in doc["features"]:
        if not isinstance(feat, dict):
            continue
        geom = feat.get("geometry")
        if not isinstance(geom, dict) or not geom.get("type"):
            continue
        props = dict_or_empty(feat.get("properties"))
        cls_sig = {k: props[k] for k in class_keys if k in props and props[k] is not None}
        canonical_rows.append(
            json.dumps(
                [str(geom.get("type")), _round_geojson_coords_recursive(geom.get("coordinates")), cls_sig],
                sort_keys=True,
                separators=(",", ":"),
            )
        )
    canonical_rows.sort()
    h = hashlib.sha256()
    h.update(f"heliorise-issues-v1:{len(canonical_rows)}:".encode("utf-8"))
    for r_str in canonical_rows:
        h.update(r_str.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


_LAYOUT_SKIP_CLASS_NAMES: frozenset[str] = frozenset({
    "table", "modules", "strings", "train_boundary", "clip_boundary",
})

_COMMON_CLASS_ALIASES: dict[str, str] = {
    "suspected_crack": "potential_induced_degradation",
    "suspected_crack_module": "potential_induced_degradation",
    "pid": "potential_induced_degradation",
    "potential_induced_degradation_pid": "potential_induced_degradation",
    "bypass_diode": "diode_failure",
    "bypass_diode_active": "diode_failure",
    "bypass_diode_failure": "diode_failure",
    "module_hot": "module_failure",
    "module_short_circuit": "module_reverse_polarity",
    "string_hot": "string_failure",
    "string_short_circuit": "string_reverse_polarity",
    "shade_induced_hotspot": "shade_induced_module_short_circuit",
    "shifted_module": "misaligned_module",
    "shifted_misaligned_module": "misaligned_module",
    "cb_offline": "combiner_box_offline",
    "single_cell": "single_cell_hotspot",
    "multi_cell_hotspot": "multicell_hotspot",
}


def _slug(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").strip().casefold()).strip("_")


def _build_class_resolver() -> tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]], dict[str, dict[str, Any]]]:
    entries = sorted(canonical_class_entries(), key=lambda item: int(item["model_index"]))
    by_index: dict[int, dict[str, Any]] = {}
    by_id: dict[int, dict[str, Any]] = {}
    by_slug: dict[str, dict[str, Any]] = {}
    for item in entries:
        idx = int(item["model_index"])
        cid = int(item["class_id"])
        by_index[idx] = item
        by_id[cid] = item
        by_slug[_slug(item["name"])] = item
        by_slug[_slug(item["display_name"])] = item
    for alias_slug, target_name in _COMMON_CLASS_ALIASES.items():
        target = by_slug.get(_slug(target_name))
        if target is not None:
            by_slug[alias_slug] = target
    return by_index, by_id, by_slug


def _resolve_feature_class(
    props: dict[str, Any],
    by_index: dict[int, dict[str, Any]],
    by_id: dict[int, dict[str, Any]],
    by_slug: dict[str, dict[str, Any]],
    *,
    default_class_index: int | None = None,
    use_default_for_unclassified: bool = False,
    include_layout_features: bool = False,
) -> tuple[dict[str, Any] | None, str | None]:
    """Return ``(class_entry, skip_reason)`` for one GeoJSON feature's properties."""
    skip_set = frozenset({"clip_boundary"}) if include_layout_features else _LAYOUT_SKIP_CLASS_NAMES
    raw_cid = props.get("class_id")
    if str(raw_cid or "").strip() == "318":
        return None, "layout"
    for str_key in ("class_name", "class_display_name", "class", "issue_type", "defect_type", "anomaly_type", "label", "category", "type"):
        raw_val = props.get(str_key)
        if raw_val is not None and _slug(raw_val) in skip_set:
            return None, "layout"

    for str_key in ("class_name", "class_display_name", "class", "issue_type", "defect_type", "anomaly_type", "label", "category", "type", "name"):
        raw_val = props.get(str_key)
        if raw_val is None or not str(raw_val).strip():
            continue
        s_val = _slug(raw_val)
        if s_val in skip_set:
            return None, "layout"
        if s_val in by_slug:
            entry = by_slug[s_val]
            if entry["name"] in skip_set:
                return None, "layout"
            return entry, None

    for idx_key in ("class_index", "model_index"):
        raw_idx = props.get(idx_key)
        if raw_idx not in (None, "") and not isinstance(raw_idx, bool):
            try:
                parsed_idx = int(raw_idx)
                if parsed_idx in by_index:
                    entry = by_index[parsed_idx]
                    if entry["name"] in skip_set:
                        return None, "layout"
                    return entry, None
            except (TypeError, ValueError):
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 124")

    if raw_cid not in (None, "") and not isinstance(raw_cid, bool):
        try:
            parsed_cid = int(raw_cid)
            if parsed_cid in by_id:
                entry = by_id[parsed_cid]
                if entry["name"] in skip_set:
                    return None, "layout"
                return entry, None
        except (TypeError, ValueError):
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 135")

    if use_default_for_unclassified and default_class_index is not None and int(default_class_index) in by_index:
        entry = by_index[int(default_class_index)]
        if entry["name"] not in skip_set:
            return entry, None
    return None, "unclassified"


def _fit_valid_inbounds_obb(
    poly: Polygon,
    min_x: float,
    min_y: float,
    max_x: float,
    max_y: float,
    full_w: int,
    full_h: int,
) -> list[list[float]] | None:
    """Convert an arbitrary pixel-space Polygon into a validated convex 4-corner OBB inside [min_x..max_x, min_y..max_y]."""
    bounds_box = box(min_x, min_y, max_x, max_y)
    clipped = poly.intersection(bounds_box)
    if clipped.is_empty:
        return None
    parts = _polygon_parts(clipped)
    if not parts:
        return None
    best_part = max(parts, key=lambda p: float(p.area))
    if best_part.area <= 1.0:
        return None

    candidates: list[list[list[float]]] = []
    rect = best_part.minimum_rotated_rectangle
    if rect.geom_type == "Polygon" and rect.area > 1.0:
        rcoords = [[float(x), float(y)] for x, y in list(rect.exterior.coords)[:-1]]
        if len(rcoords) == 4:
            candidates.append(rcoords)
            # If rotated corners protrude slightly outside bounds, shift the rectangle inward preserving angle & size
            xs = [pt[0] for pt in rcoords]
            ys = [pt[1] for pt in rcoords]
            span_x = max(xs) - min(xs)
            span_y = max(ys) - min(ys)
            if span_x <= (max_x - min_x) and span_y <= (max_y - min_y):
                dx = 0.0
                dy = 0.0
                if min(xs) < min_x:
                    dx = min_x - min(xs)
                elif max(xs) > max_x:
                    dx = max_x - max(xs)
                if min(ys) < min_y:
                    dy = min_y - min(ys)
                elif max(ys) > max_y:
                    dy = max_y - max(ys)
                if dx != 0.0 or dy != 0.0:
                    candidates.append([[pt[0] + dx, pt[1] + dy] for pt in rcoords])

    # Axis-aligned fallback guaranteed strictly inside [min_x..max_x, min_y..max_y]
    bx0, by0, bx1, by1 = best_part.bounds
    bx0 = max(min_x, min(max_x, float(bx0)))
    by0 = max(min_y, min(max_y, float(by0)))
    bx1 = max(min_x, min(max_x, float(bx1)))
    by1 = max(min_y, min(max_y, float(by1)))
    if (bx1 - bx0) > 1.0 and (by1 - by0) > 1.0:
        candidates.append([[bx0, by0], [bx1, by0], [bx1, by1], [bx0, by1]])

    for cand in candidates:
        if any(pt[0] < min_x - 1e-6 or pt[0] > max_x + 1e-6 or pt[1] < min_y - 1e-6 or pt[1] > max_y + 1e-6 for pt in cand):
            continue
        clamped = [
            [max(min_x, min(max_x, float(pt[0]))), max(min_y, min(max_y, float(pt[1])))]
            for pt in cand
        ]
        try:
            return SQLiteStore._validate_review_obb_polygon(clamped, full_w, full_h)
        except Exception:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/missed_geojson_import.py:274", exc_info=True)
            continue
    return None


def _training_tile_obb_for_polygon(
    full_obb: list[list[float]],
    width: int,
    height: int,
    tile_width: int = 1024,
    tile_height: int = 1024,
    overlap: float = 0.20,
) -> list[list[float]]:
    """Return full_obb if it fits inside a single 1024x1024 tile; otherwise clip to the best-overlapping tile."""
    from .annotation import _axis_hits, _grid

    px = [pt[0] for pt in full_obb]
    py = [pt[1] for pt in full_obb]
    windows, xs, ys = _grid(width, height, tile_width, tile_height, overlap)
    if _axis_hits(xs, tile_width, width, min(px), max(px)) and _axis_hits(ys, tile_height, height, min(py), max(py)):
        return full_obb

    poly = Polygon(full_obb)
    best_win = max(
        windows,
        key=lambda w: float(poly.intersection(box(w.x_off, w.y_off, w.x_off + w.width, w.y_off + w.height)).area),
    )
    clipped_obb = _fit_valid_inbounds_obb(
        poly,
        float(best_win.x_off),
        float(best_win.y_off),
        float(best_win.x_off + best_win.width),
        float(best_win.y_off + best_win.height),
        width,
        height,
    )
    return clipped_obb or full_obb


def _first_sample_coord(features: list[Any]) -> tuple[float, float] | None:
    for feat in features:
        if not isinstance(feat, dict):
            continue
        geom = feat.get("geometry")
        if not isinstance(geom, dict):
            continue
        coords = geom.get("coordinates")
        cur = coords
        depth = 0
        while isinstance(cur, (list, tuple)) and cur and depth < 6:
            if len(cur) >= 2 and isinstance(cur[0], (int, float)) and isinstance(cur[1], (int, float)):
                return float(cur[0]), float(cur[1])
            cur = cur[0]
            depth += 1
    return None


def _exterior_pixels(cand_bg: np.ndarray) -> np.ndarray:
    """Return just the four-connected border component, retaining interior extremes."""
    try:
        import cv2
    except ImportError:
        return _exterior_pixels_python(cand_bg)
    # Join all edge seeds with a temporary one-pixel ring. Flood in native code.
    padded = np.pad(cand_bg.astype(np.uint8), 1, constant_values=1)
    cv2.floodFill(padded, None, (0, 0), 2, flags=4)
    return padded[1:-1, 1:-1] == 2


def _exterior_pixels_python(cand_bg: np.ndarray) -> np.ndarray:
    """Fallback for installations without the optional image extra."""
    from collections import deque as _deque
    mh, mw = cand_bg.shape
    visited = np.zeros((mh, mw), dtype=bool)
    q: _deque[tuple[int, int]] = _deque()
    for bx in range(mw):
        if cand_bg[0, bx] and not visited[0, bx]:
            visited[0, bx] = True
            q.append((0, bx))
        if cand_bg[mh - 1, bx] and not visited[mh - 1, bx]:
            visited[mh - 1, bx] = True
            q.append((mh - 1, bx))
    for by in range(mh):
        if cand_bg[by, 0] and not visited[by, 0]:
            visited[by, 0] = True
            q.append((by, 0))
        if cand_bg[by, mw - 1] and not visited[by, mw - 1]:
            visited[by, mw - 1] = True
            q.append((by, mw - 1))
    while q:
        cy, cx = q.popleft()
        if cy > 0 and cand_bg[cy - 1, cx] and not visited[cy - 1, cx]:
            visited[cy - 1, cx] = True
            q.append((cy - 1, cx))
        if cy + 1 < mh and cand_bg[cy + 1, cx] and not visited[cy + 1, cx]:
            visited[cy + 1, cx] = True
            q.append((cy + 1, cx))
        if cx > 0 and cand_bg[cy, cx - 1] and not visited[cy, cx - 1]:
            visited[cy, cx - 1] = True
            q.append((cy, cx - 1))
        if cx + 1 < mw and cand_bg[cy, cx + 1] and not visited[cy, cx + 1]:
            visited[cy, cx + 1] = True
            q.append((cy, cx + 1))
    return visited


def _purge_auto_hard_negatives_for_asset(
    app_home: Path,
    asset_path: str | Path,
    *,
    issues_sha256: str | None = None,
) -> int:
    """Remove prior auto-penalized `fp_*` hard-negative folders belonging to `asset_path` before a re-run."""
    # HR-60-RERUN-REPLACE: Deregister and delete superseded auto-penalized hard negatives for the same orthomosaic.
    from .negative_samples import NegativeSampleStore

    hn_root = Path(app_home).expanduser().resolve() / "negative_samples" / "hard_negatives"
    if not hn_root.is_dir():
        return 0
    norm_ap = str(Path(str(asset_path)).expanduser().resolve(strict=False)).replace("\\", "/").casefold()
    neg_store_path = Path(app_home).expanduser().resolve() / "negative_samples" / "negative_samples.json"
    neg_store = NegativeSampleStore(neg_store_path) if neg_store_path.is_file() else None
    removed_folders = 0
    for fp_dir in sorted(hn_root.glob("*/fp_*")):
        if not fp_dir.is_dir() or is_link_or_reparse_point(fp_dir):
            continue
        mf_path = fp_dir / "hard_negative_manifest.json"
        if not mf_path.is_file() or is_link_or_reparse_point(mf_path):
            continue
        try:
            doc = json.loads(mf_path.read_text(encoding="utf-8"))
            imgs = [im for im in (doc.get("images") or []) if isinstance(im, dict)]
            if not imgs:
                continue
            matches = [
                im for im in imgs
                if str(Path(str(im.get("source_asset") or "")).expanduser().resolve(strict=False)).replace("\\", "/").casefold() == norm_ap
            ]
            doc_issue_sha = str(doc.get("issues_sha256") or "").strip().lower()
            want_issue_sha = str(issues_sha256 or "").strip().lower()
            issues_compatible = (not want_issue_sha) or (not doc_issue_sha) or (doc_issue_sha == want_issue_sha)
            if len(matches) == len(imgs) and issues_compatible:
                if neg_store is not None:
                    img_dir_cf = str((fp_dir / "images").resolve(strict=False)).replace("\\", "/").casefold()
                    for src in list(neg_store.list_sources()):
                        s_cf = str(Path(str(src.get("path") or "")).expanduser().resolve(strict=False)).replace("\\", "/").casefold()
                        if s_cf == img_dir_cf and src.get("id"):
                            neg_store.remove(str(src["id"]))
                shutil.rmtree(fp_dir, ignore_errors=True)
                removed_folders += 1
        except (OSError, json.JSONDecodeError):
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/missed_geojson_import.py:424", exc_info=True)
            continue
    return removed_folders


def _export_penalties(store: SQLiteStore, run_id: str, job_id: str, ids: list[str],
                      app_home: Path, module_type: str) -> int:
    """Collect explicit exclusions in bounded queries and count only registered crops."""
    from .module_types import module_type_folder_name
    from .negative_samples import NegativeSampleStore, export_excluded_detection_crops

    records = []
    for offset in range(0, len(ids), 250):
        records.extend(store.list_detections_by_ids(run_id, ids[offset:offset + 250]))
    if len(records) != len(ids):
        raise MissedGeoJSONImportError("The selection changed during hard-negative export.")
    tech = module_type if module_type in {"crystalline_silicon", "thin_film", "other"} else "other"
    digest = hashlib.sha256(json.dumps([job_id, sorted(ids)]).encode()).hexdigest()[:16]
    root = app_home / "negative_samples"
    folder = root / "hard_negatives" / module_type_folder_name(tech) / f"fp_{run_id[:12]}_{digest}"
    manifest = folder / "hard_negative_manifest.json"
    if is_link_or_reparse_point(folder) or is_link_or_reparse_point(manifest):
        raise MissedGeoJSONImportError("Invalid hard-negative folder or manifest.")
    if folder.exists():
        saved = json.loads(manifest.read_text(encoding="utf-8"))
        exported = saved["images"]
        if saved["run_id"] != run_id:
            raise MissedGeoJSONImportError("Hard-negative manifest belongs to another run.")
    else:
        exported = export_excluded_detection_crops(
            records, folder, run_id=run_id, module_type=tech
        )["exported"]
    if {row["detection_id"] for row in exported} != set(ids):
        raise MissedGeoJSONImportError(f"Only {len(exported)} of {len(ids)} hard-negative crops were exported.")
    for row in exported:
        crop = folder / row["crop"]
        if crop.parent != folder / "images" or not is_regular_nonsymlink_file(crop):
            raise MissedGeoJSONImportError("Missing or invalid hard-negative crop.")
    NegativeSampleStore(root / "negative_samples.json").add_folder(str(folder / "images"), "normal_pv")
    return len(exported)
