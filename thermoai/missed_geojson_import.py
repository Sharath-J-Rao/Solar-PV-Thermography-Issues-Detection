"""Diff an external manual QC GeoJSON against active orthomosaic detections and import only missed issues."""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Callable

import numpy as np
from pyproj import CRS, Transformer
from shapely import make_valid
from shapely.geometry import Polygon, box, shape
from shapely.ops import unary_union
from .obb import _spatial_candidates, _spatial_index

from .annotation import export_reviewed_missed_issues_batch
from .config import canonical_class_entries, canonical_class_taxonomy
from .dataset_builder import _geojson_crs, _polygon_parts
from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
from .inference import _pixel_to_local_metres_matrix
from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type, resolve_technology_class_consolidation
from .store import SQLiteStore


class MissedGeoJSONImportError(ValueError):
    """Raised when an external manual GeoJSON cannot be safely projected or diffed."""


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
                pass

    if raw_cid not in (None, "") and not isinstance(raw_cid, bool):
        try:
            parsed_cid = int(raw_cid)
            if parsed_cid in by_id:
                entry = by_id[parsed_cid]
                if entry["name"] in skip_set:
                    return None, "layout"
                return entry, None
        except (TypeError, ValueError):
            pass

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


def import_missed_issues_from_geojson(
    *,
    store: SQLiteStore,
    app_home: Path,
    job_id: str,
    asset_path: str | None = None,
    reflectance_map_path: str | None = None,
    geojson_path: str | None = None,
    geojson_data: dict[str, Any] | None = None,
    geojson_crs: str | None = None,
    default_class_index: int | None = None,
    use_default_class_for_unclassified: bool = False,
    match_same_class_only: bool = False,
    include_layout_features: bool = False,
    replace_existing: bool = False,
    review_geojson_only: bool = False,
    reward_matched_positives: bool = True,
    penalize_unmatched_false_positives: bool = False,
    exclude_hotspots_from_2x_weight: bool = True,
    _batch_in_progress: bool = False,
    overlap_iou_threshold: float = 0.20,
    containment_threshold: float = 0.45,
    min_area_px: float = 4.0,
    refresh_detection_module_association: Callable[[str, str], Any] | None = None,
) -> dict[str, Any]:
    """Compare an external manual GeoJSON against active detections on an orthomosaic and import only missed issues."""
    from .geo import coerce_affine as _coerce_affine

    job = store.get_job_summary(job_id)
    comparing = bool(_batch_in_progress and job and job.get("status") == "running"
                     and job.get("phase") == "geojson_compare")
    if not job or job.get("kind") != "inference" or not job.get("run_id") or (
        job.get("status") != "completed" and not comparing
    ):
        raise MissedGeoJSONImportError("Select a completed orthomosaic inference run before importing missed issues.")
    run_id = str(job["run_id"])
    result = job.get("result") or {}
    assets = [a for a in (result.get("assets") or []) if isinstance(a, dict)]

    source_asset: dict[str, Any] | None = None
    if asset_path and str(asset_path).strip():
        target = Path(str(asset_path)).expanduser().resolve(strict=True)
        for item in assets:
            try:
                if Path(str(item.get("asset_path") or "")).expanduser().resolve(strict=True) == target:
                    source_asset = item
                    break
            except (OSError, RuntimeError):
                continue
        if source_asset is None:
            raise MissedGeoJSONImportError("The selected orthomosaic does not belong to this inference run.")
    else:
        source_asset = next((item for item in assets if item.get("coordinate_space") == "georeferenced"), None)
    if source_asset is None:
        raise MissedGeoJSONImportError("This inference run has no georeferenced orthomosaic asset to align GeoJSON coordinates against.")
    if source_asset.get("coordinate_space") != "georeferenced" or not source_asset.get("crs") or not source_asset.get("transform"):
        raise MissedGeoJSONImportError("GeoJSON missed-issue import requires a georeferenced orthomosaic with a valid CRS and affine transform.")

    ortho_path = Path(str(source_asset["asset_path"])).expanduser().resolve(strict=True)
    width = int(source_asset.get("width") or 0)
    height = int(source_asset.get("height") or 0)
    if width < 1 or height < 1:
        raise MissedGeoJSONImportError("Orthomosaic pixel dimensions are unavailable.")

    if geojson_data is not None:
        doc = geojson_data
        source_label = "uploaded GeoJSON"
    elif geojson_path and str(geojson_path).strip():
        gpath = Path(str(geojson_path)).expanduser()
        if is_link_or_reparse_point(gpath):
            raise MissedGeoJSONImportError("GeoJSON path cannot be a symbolic link or reparse point.")
        resolved_gpath = gpath.resolve(strict=True)
        if not is_regular_nonsymlink_file(resolved_gpath):
            raise MissedGeoJSONImportError(f"GeoJSON file was not found: {geojson_path}")
        if resolved_gpath.stat().st_size > 128 * 1024 * 1024:
            raise MissedGeoJSONImportError("GeoJSON file exceeds the 128 MiB safety limit.")
        try:
            doc = json.loads(resolved_gpath.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MissedGeoJSONImportError(f"Could not parse GeoJSON file: {exc}") from exc
        source_label = resolved_gpath.name
    else:
        raise MissedGeoJSONImportError("Pick a .geojson / .json file or enter a GeoJSON path first.")

    if not isinstance(doc, dict) or not isinstance(doc.get("features"), list):
        raise MissedGeoJSONImportError("GeoJSON must be a FeatureCollection containing a 'features' list.")
    features = doc["features"]
    if not features:
        raise MissedGeoJSONImportError("The supplied GeoJSON contains 0 features.")
    if len(features) > 100000:
        raise MissedGeoJSONImportError("GeoJSON exceeds the 100,000-feature safety limit.")

    crs_text = source_asset.get("crs_wkt") or source_asset.get("crs")
    raster_crs = CRS.from_user_input(crs_text)
    explicit_override = geojson_crs.strip() if isinstance(geojson_crs, str) and geojson_crs.strip() else None
    sample_xy = _first_sample_coord(features)
    if explicit_override:
        try:
            input_crs = CRS.from_user_input(explicit_override)
        except Exception as exc:
            raise MissedGeoJSONImportError(f"Invalid GeoJSON CRS override {explicit_override!r}: {exc}") from exc
    elif sample_xy is not None and (abs(sample_xy[0]) > 180.0 or abs(sample_xy[1]) > 90.0) and raster_crs.is_projected:
        try:
            declared_cand = _geojson_crs(doc, None)
            input_crs = raster_crs if declared_cand.is_geographic else declared_cand
        except Exception:
            input_crs = raster_crs
    else:
        try:
            input_crs = _geojson_crs(doc, None)
        except Exception:
            input_crs = CRS.from_epsg(4326)

    source_transform = _coerce_affine(source_asset["transform"][:6])
    inverse_transform = ~source_transform
    transformer = Transformer.from_crs(input_crs, raster_crs, always_xy=True)

    raw_mod_type = (job.get("request") or {}).get("module_type") or result.get("module_type") or "other"
    try:
        norm_mod_type = normalize_module_type(str(raw_mod_type), allow_mixed=True)
    except ValueError:
        norm_mod_type = "other"
    excluded_class_names = (
        MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_mod_type, frozenset())
        if norm_mod_type in {"crystalline_silicon", "thin_film"}
        else frozenset()
    )

    by_index, by_id, by_slug = _build_class_resolver()

    cleared_before_import = 0
    if replace_existing:
        cleared_res = store.clear_all_detections(job_id, asset_path=str(ortho_path))
        cleared_before_import = int(cleared_res.get("cleared_count") or 0)
        proj_for_clear = str(job.get("project_id") or "")
        if proj_for_clear:
            from .annotation import delete_reviewed_missed_issue, remove_confirmed_positive_feedback_for_detection
            tp_clear_root = app_home / "reviewed_confirmed_positives" / proj_for_clear
            missed_clear_root = app_home / "reviewed_missed_issues" / proj_for_clear
            for cid in cleared_res.get("cleared_ids") or []:
                delete_reviewed_missed_issue(output_root=missed_clear_root, annotation_id=str(cid))
                remove_confirmed_positive_feedback_for_detection(
                    tp_clear_root, job_id=job_id, detection_id=str(cid), asset_path=ortho_path
                )

    # Load all active non-rejected existing detections on this orthomosaic
    existing_rows: list[dict[str, Any]] = []
    cursor: str | None = None
    seen_cursors: set[str] = set()
    while True:
        page = store.list_detections_page(
            run_id, limit=2000, cursor=cursor,
            include_retired=False, include_excluded=False,
            asset_path=str(ortho_path),
        )
        for item in page.get("items") or []:
            if str(item.get("review_status") or "") == "rejected":
                continue
            existing_rows.append(item)
        if not page.get("has_more") or not page.get("next_cursor") or page["next_cursor"] in seen_cursors:
            break
        seen_cursors.add(str(page["next_cursor"]))
        cursor = str(page["next_cursor"])

    px_to_m = _pixel_to_local_metres_matrix(source_asset["transform"], crs_text, width, height)

    def _to_comparison_poly(pts_px: list[list[float]] | tuple[tuple[float, float], ...]) -> Polygon | None:
        arr = np.asarray(pts_px, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] != 2 or len(arr) < 3 or not np.isfinite(arr).all():
            return None
        mapped = (arr @ px_to_m.T) if px_to_m is not None else arr
        poly = Polygon(mapped)
        if not poly.is_valid:
            poly = poly.buffer(0)
        return poly if (not poly.is_empty and poly.area > 1e-9) else None

    from .obb import SPANNING_STRING_CLASS_INDICES, SUB_STRING_THERMAL_CLASS_INDICES

    existing_polys: list[Polygon] = []
    existing_classes: list[int] = []
    existing_det_rows: list[dict[str, Any]] = []
    for item in existing_rows:
        geom_pts = (item.get("geometry") or {}).get("polygon") or []
        c_idx = int(item.get("model_index", item.get("class_index", 0)))
        if by_index.get(c_idx, {}).get("name") in _LAYOUT_SKIP_CLASS_NAMES:
            continue
        epoly = _to_comparison_poly(geom_pts)
        if epoly is not None:
            existing_polys.append(epoly)
            existing_classes.append(c_idx)
            existing_det_rows.append(item)

    matched_existing_indices: set[int] = set()
    nested_in_string_existing_indices: set[int] = set()
    matched_geojson_review_items: list[dict[str, Any]] = []

    ex_tree, ex_id_map, ex_wkb_map, ex_tree_indices = _spatial_index(existing_polys)

    skipped_layout = 0
    skipped_excluded_or_rejected = 0
    skipped_unclassified = 0
    skipped_inapplicable_tech = 0
    skipped_non_polygon = 0
    skipped_outside_or_invalid = 0
    skipped_already_detected = 0
    skipped_duplicate_in_geojson = 0

    ortho_nodata_mask_2d = None
    ortho_mask_sx = 1.0
    ortho_mask_sy = 1.0
    if ortho_path.suffix.casefold() in {".tif", ".tiff", ".btf"}:
        try:
            import rasterio
            from rasterio.enums import Resampling
            with rasterio.open(ortho_path) as _mds:
                mw = min(int(_mds.width), 1024)
                mh = min(int(_mds.height), 1024)
                if mw >= 8 and mh >= 8:
                    mask_2d = (_mds.dataset_mask(out_shape=(mh, mw), resampling=Resampling.nearest) > 0)
                    if bool(np.all(mask_2d)) and int(_mds.count) >= 1:
                        band_idxs = list(range(1, min(int(_mds.count), 3) + 1))
                        ov_bands = _mds.read(indexes=band_idxs, out_shape=(len(band_idxs), mh, mw), resampling=Resampling.nearest)
                        if ov_bands.dtype == np.uint8:
                            is_black = np.all(ov_bands <= 1, axis=0)
                            is_white = np.all(ov_bands >= 254, axis=0)
                            for cand_bg in (is_black, is_white):
                                border_hits = (
                                    int(cand_bg[0, :].sum()) + int(cand_bg[-1, :].sum())
                                    + int(cand_bg[:, 0].sum()) + int(cand_bg[:, -1].sum())
                                )
                                if border_hits >= max(16, (mw + mh) // 5):
                                    visited = _exterior_pixels(cand_bg)
                                    if int(visited.sum()) < int(0.95 * mh * mw):
                                        mask_2d = mask_2d & (~visited)
                    ortho_nodata_mask_2d = mask_2d
                    ortho_mask_sx = float(mw) / float(width)
                    ortho_mask_sy = float(mh) / float(height)
        except Exception:
            ortho_nodata_mask_2d = None

    missed_candidates: list[dict[str, Any]] = []
    imported_comp_polys: list[tuple[Polygon, int]] = []

    for feat_no, feature in enumerate(features, start=1):
        if not isinstance(feature, dict):
            skipped_outside_or_invalid += 1
            continue
        props = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
        if props.get("excluded") is True or str(props.get("excluded") or "").strip().casefold() == "true":
            skipped_excluded_or_rejected += 1
            continue
        if str(props.get("review_status") or props.get("status") or "").strip().casefold() == "rejected":
            skipped_excluded_or_rejected += 1
            continue
        cls_entry, skip_reason = _resolve_feature_class(
            props, by_index, by_id, by_slug,
            default_class_index=default_class_index,
            use_default_for_unclassified=use_default_class_for_unclassified,
            include_layout_features=include_layout_features,
        )
        if cls_entry is None:
            if skip_reason == "layout":
                skipped_layout += 1
            else:
                skipped_unclassified += 1
            continue
        if cls_entry["name"] in excluded_class_names:
            skipped_inapplicable_tech += 1
            continue
        original_geojson_class_name = str(cls_entry["name"])
        was_consolidated_for_thermal = False
        req_consolidate = bool((job.get("request") or {}).get("consolidate_technology_classes", True))
        if req_consolidate and norm_mod_type in {"crystalline_silicon", "thin_film"}:
            c_target, c_sources = resolve_technology_class_consolidation(norm_mod_type)
            if c_target and cls_entry["name"] in c_sources and c_target in by_slug:
                cls_entry = by_slug[c_target]
                was_consolidated_for_thermal = (str(cls_entry["name"]) != original_geojson_class_name)

        geom_json = feature.get("geometry")
        if not isinstance(geom_json, dict) or geom_json.get("type") not in ("Polygon", "MultiPolygon"):
            skipped_non_polygon += 1
            continue

        try:
            geom = shape(geom_json)
            if not geom.is_valid:
                geom = make_valid(geom)
            parts = _polygon_parts(geom)
        except Exception:
            skipped_outside_or_invalid += 1
            continue
        if not parts:
            skipped_outside_or_invalid += 1
            continue

        cls_idx = int(cls_entry["model_index"])
        raw_notes = str(props.get("notes") or props.get("comment") or props.get("description") or "").strip()
        missed_prefix = "[Missed by Model] " if review_geojson_only else ""
        note_text = (missed_prefix + raw_notes[:915] + f" [GeoJSON: {source_label}]") if raw_notes else f"{missed_prefix}Imported missed issue from {source_label}"

        for part in parts:
            try:
                xy = [(float(pt[0]), float(pt[1])) for pt in part.exterior.coords]
                if input_crs != raster_crs:
                    xs, ys = transformer.transform([p[0] for p in xy], [p[1] for p in xy], errcheck=True)
                else:
                    xs, ys = [p[0] for p in xy], [p[1] for p in xy]
                px_ring = [inverse_transform * (float(x), float(y)) for x, y in zip(xs, ys)]
                if not all(math.isfinite(x) and math.isfinite(y) for x, y in px_ring):
                    skipped_outside_or_invalid += 1
                    continue
                px_poly = Polygon(px_ring)
                if not px_poly.is_valid:
                    px_poly = make_valid(px_poly)
            except Exception:
                skipped_outside_or_invalid += 1
                continue

            sub_parts = _polygon_parts(px_poly)
            if not sub_parts:
                skipped_outside_or_invalid += 1
                continue
            raster_box_px = box(0.0, 0.0, float(width), float(height))
            for sub in sub_parts:
                if sub.area < float(min_area_px):
                    skipped_outside_or_invalid += 1
                    continue
                in_area = float(sub.intersection(raster_box_px).area)
                if in_area < float(min_area_px) or (sub.area > 16.0 and (in_area / float(sub.area)) < 0.25):
                    skipped_outside_or_invalid += 1
                    continue
                obb_pts = _fit_valid_inbounds_obb(sub, 0.0, 0.0, float(width), float(height), width, height)
                if obb_pts is None:
                    skipped_outside_or_invalid += 1
                    continue
                if ortho_nodata_mask_2d is not None:
                    mh_arr, mw_arr = ortho_nodata_mask_2d.shape
                    oxs = [pt[0] * ortho_mask_sx for pt in obb_pts]
                    oys = [pt[1] * ortho_mask_sy for pt in obb_pts]
                    mx0 = max(0, min(mw_arr - 1, int(math.floor(min(oxs)))))
                    mx1 = max(mx0 + 1, min(mw_arr, int(math.ceil(max(oxs)))))
                    my0 = max(0, min(mh_arr - 1, int(math.floor(min(oys)))))
                    my1 = max(my0 + 1, min(mh_arr, int(math.ceil(max(oys)))))
                    sub_valid = ortho_nodata_mask_2d[my0:my1, mx0:mx1]
                    if sub_valid.size > 0 and float(np.mean(sub_valid)) < 0.25:
                        skipped_outside_or_invalid += 1
                        continue
                comp_poly = _to_comparison_poly(obb_pts)
                if comp_poly is None:
                    skipped_outside_or_invalid += 1
                    continue

                # 1. Check against active existing detections on this orthomosaic
                already_hit = False
                overlapping_existing: list[tuple[int, Polygon]] = []
                if ex_tree is not None:
                    cand_hits = _spatial_candidates(
                        ex_tree, ex_id_map, ex_wkb_map, ex_tree_indices, comp_poly, len(existing_polys)
                    )
                    area_m = float(comp_poly.area)
                    for e_idx in sorted(cand_hits):
                        if e_idx < 0 or e_idx >= len(existing_polys):
                            continue
                        epoly = existing_polys[e_idx]
                        if not comp_poly.intersects(epoly):
                            continue
                        inter = float(comp_poly.intersection(epoly).area)
                        if inter <= 0.0:
                            continue
                        area_e = float(epoly.area)
                        ex_cls = existing_classes[e_idx]
                        if (
                            cls_idx in SPANNING_STRING_CLASS_INDICES
                            and ex_cls in SUB_STRING_THERMAL_CLASS_INDICES
                            and area_m >= 1.35 * area_e
                            and (inter / max(1e-12, area_e)) >= 0.65
                        ):
                            nested_in_string_existing_indices.add(e_idx)
                            continue
                        if (
                            ex_cls in SPANNING_STRING_CLASS_INDICES
                            and cls_idx in SUB_STRING_THERMAL_CLASS_INDICES
                            and area_e >= 1.35 * area_m
                            and (inter / max(1e-12, area_m)) >= 0.65
                        ):
                            already_hit = True
                            matched_existing_indices.add(e_idx)
                            break
                        if match_same_class_only and ex_cls != cls_idx:
                            continue
                        overlapping_existing.append((e_idx, epoly))
                        smaller = min(area_m, area_e)
                        larger = max(area_m, area_e)
                        union = area_m + area_e - inter
                        iou = inter / union if union > 1e-12 else 0.0
                        area_ratio = larger / smaller if smaller > 1e-12 else float("inf")
                        if area_ratio <= 5.5:
                            if iou >= float(overlap_iou_threshold) or (inter / smaller) >= float(containment_threshold):
                                already_hit = True
                                matched_existing_indices.add(e_idx)
                                break
                        else:
                            if (inter / area_m) >= float(containment_threshold):
                                already_hit = True
                                matched_existing_indices.add(e_idx)
                                break
                    if not already_hit and len(overlapping_existing) >= 2:
                        covered = float(unary_union([p for _, p in overlapping_existing]).intersection(comp_poly).area)
                        if (covered / area_m) >= float(containment_threshold):
                            already_hit = True
                            for hit_i, _ in overlapping_existing:
                                matched_existing_indices.add(hit_i)

                if already_hit:
                    skipped_already_detected += 1
                    if review_geojson_only:
                        imported_comp_polys.append((comp_poly, cls_idx))
                        best_conf = 0.0
                        best_cls_name = str(cls_entry["display_name"])
                        matched_model_row: dict[str, Any] = {}
                        for h_i, _ in overlapping_existing:
                            if 0 <= h_i < len(existing_det_rows):
                                r_c = float(existing_det_rows[h_i].get("confidence") or 0.0)
                                if r_c >= best_conf or not matched_model_row:
                                    best_conf = r_c
                                    matched_model_row = existing_det_rows[h_i]
                                    best_cls_name = str(existing_det_rows[h_i].get("class_display_name") or existing_det_rows[h_i].get("class_name") or best_cls_name)
                        rounded_sig_m = [[round(pt[0], 1), round(pt[1], 1)] for pt in obb_pts]
                        mdigest = hashlib.sha256(
                            json.dumps([job_id, str(ortho_path), "matched", cls_idx, rounded_sig_m], separators=(",", ":")).encode("utf-8")
                        ).hexdigest()[:16]
                        conf_tag = f" · YOLO conf={best_conf:.2f} ({best_cls_name})" if best_conf > 0 else ""
                        matched_note = (f"[Detected by Model{conf_tag}] " + (raw_notes if raw_notes else f"Reference issue from {source_label}"))[:1000]
                        matched_geojson_review_items.append({
                            "annotation_id": f"man-det-{mdigest}",
                            "class_index": cls_idx,
                            "class_entry": cls_entry,
                            "polygon": obb_pts,
                            "training_polygon": _training_tile_obb_for_polygon(obb_pts, width, height),
                            "notes": matched_note,
                            "properties": props,
                            "matched_model_confidence": round(best_conf, 4) if best_conf > 0 else None,
                            "matched_model_class": best_cls_name,
                            "matched_model_row": matched_model_row,
                            "original_geojson_class": original_geojson_class_name,
                            "consolidated_for_thermal": was_consolidated_for_thermal,
                        })
                    continue

                # 2. Check against duplicates inside the same imported GeoJSON
                dup_internal = False
                area_m = float(comp_poly.area)
                for prev_poly, prev_cls in imported_comp_polys:
                    if match_same_class_only and prev_cls != cls_idx:
                        continue
                    if not comp_poly.intersects(prev_poly):
                        continue
                    inter = float(comp_poly.intersection(prev_poly).area)
                    if inter <= 0.0:
                        continue
                    smaller = min(area_m, float(prev_poly.area))
                    union = area_m + float(prev_poly.area) - inter
                    if (inter / union if union > 1e-12 else 0.0) >= float(overlap_iou_threshold) or (inter / smaller) >= 0.65:
                        dup_internal = True
                        break
                if dup_internal:
                    skipped_duplicate_in_geojson += 1
                    continue

                imported_comp_polys.append((comp_poly, cls_idx))
                rounded_sig = [[round(pt[0], 1), round(pt[1], 1)] for pt in obb_pts]
                stable_digest = hashlib.sha256(
                    json.dumps([job_id, str(ortho_path), cls_idx, rounded_sig], separators=(",", ":")).encode("utf-8")
                ).hexdigest()[:16]
                ann_id = f"man-geo-{stable_digest}"
                train_obb = _training_tile_obb_for_polygon(obb_pts, width, height)
                missed_candidates.append({
                    "annotation_id": ann_id,
                    "class_index": cls_idx,
                    "class_entry": cls_entry,
                    "polygon": obb_pts,
                    "training_polygon": train_obb,
                    "notes": note_text[:1000],
                    "properties": props,
                    "original_geojson_class": original_geojson_class_name,
                    "consolidated_for_thermal": was_consolidated_for_thermal,
                })

    context = store.get_review_asset_context(job_id, ortho_path, _batch_in_progress=comparing)
    output_root = app_home / "reviewed_missed_issues" / context["project_id"]
    taxonomy = canonical_class_taxonomy()

    imported_ids: list[str] = []
    sample_count = 0
    missed_hotspots_1x_count = 0
    if missed_candidates:
        missed_2x_items = [
            c for c in missed_candidates
            if not (exclude_hotspots_from_2x_weight and str(c["class_entry"]["name"]) == "hotspot")
        ]
        missed_1x_hotspot_items = [
            {**c, "oversample_missed": False}
            for c in missed_candidates
            if (exclude_hotspots_from_2x_weight and str(c["class_entry"]["name"]) == "hotspot")
        ]
        missed_hotspots_1x_count = len(missed_1x_hotspot_items)
        batch_saved_2x = export_reviewed_missed_issues_batch(
            asset_path=ortho_path,
            items=missed_2x_items,
            output_root=output_root,
            project_id=context["project_id"],
            job_id=job_id,
            taxonomy=taxonomy,
            oversample_missed=True,
            module_type=norm_mod_type,
            consolidate_classes=req_consolidate,
        ) if missed_2x_items else []
        tp_1x_root_for_hotspots = app_home / "reviewed_confirmed_positives" / context["project_id"]
        batch_saved_1x = export_reviewed_missed_issues_batch(
            asset_path=ortho_path,
            items=missed_1x_hotspot_items,
            output_root=tp_1x_root_for_hotspots,
            project_id=context["project_id"],
            job_id=job_id,
            taxonomy=taxonomy,
            oversample_missed=False,
            module_type=norm_mod_type,
            consolidate_classes=req_consolidate,
        ) if missed_1x_hotspot_items else []
        batch_saved = [*batch_saved_2x, *batch_saved_1x]
        saved_by_ann = {rec["annotation_id"]: rec for rec in batch_saved}
        sample_count = int(batch_saved_2x[-1].get("sample_count", len(batch_saved_2x))) if batch_saved_2x else 0
        dataset_id_2x = store.register_dataset(
            context["project_id"],
            "Reviewed Missed Issues",
            output_root,
            taxonomy_profile=taxonomy["name"],
            summary={
                "kind": "reviewed_missed_issues",
                "training_only": True,
                "class_count": 41,
                "sample_count": sample_count,
                "taxonomy_hash": taxonomy["hash"],
            },
        ) if batch_saved_2x else None
        dataset_id_1x = store.register_dataset(
            context["project_id"],
            "Reviewed Confirmed Positives",
            tp_1x_root_for_hotspots,
            taxonomy_profile=taxonomy["name"],
            summary={
                "kind": "reviewed_confirmed_positives",
                "training_only": True,
                "class_count": 41,
                "sample_count": int(batch_saved_1x[-1].get("sample_count", len(batch_saved_1x))),
                "taxonomy_hash": taxonomy["hash"],
            },
        ) if batch_saved_1x else None
        dataset_id = dataset_id_2x or dataset_id_1x or ""
        full_job = store.get_job(job_id) or {}
        full_res = full_job.get("result") if isinstance(full_job.get("result"), dict) else {}
        reg_attempts = (
            ((full_res.get("raw_manifest") or {}).get("image_registration") or {}).get("registration_attempts")
            or ((full_res.get("registration") or {}).get("registration_attempts"))
            or []
        )
        registered_frames = [
            row for row in reg_attempts
            if isinstance(row, dict) and row.get("homography") and row.get("width") and row.get("height")
        ]
        local_raw_by_name: dict[str, Path] = {}
        raw_folder_cfg = str((full_job.get("request") or {}).get("raw_folder_path") or "").strip()
        if raw_folder_cfg:
            rf_path = Path(raw_folder_cfg).expanduser()
            if rf_path.is_dir():
                for rp in rf_path.rglob("*"):
                    if rp.suffix.lower() in {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"} and rp.is_file():
                        local_raw_by_name.setdefault(rp.name.casefold(), rp)

        # Strictly measure temperatures ONLY from raw thermal images OR an explicitly provided Thermal Reflectance Map
        eff_refl_path = str(
            reflectance_map_path
            or (full_job.get("request") or {}).get("reflectance_map_path")
            or full_res.get("reflectance_map_path")
            or ""
        ).strip() or None
        refl_measured_list: list[dict[str, object]] = []
        if eff_refl_path:
            try:
                from .inference_paths import resolve_orthomosaic_or_zip_path
                from .radiometry import measure_reflectance_map_temperatures
                resolved_refl = resolve_orthomosaic_or_zip_path(eff_refl_path)
                refl_measured_list = measure_reflectance_map_temperatures(
                    resolved_refl,
                    [{"class_index": c["class_index"], "class_name": c["class_entry"]["name"], "polygon": c["polygon"]} for c in missed_candidates],
                    ortho_transform=source_asset.get("transform"),
                    ortho_crs=crs_text,
                    ortho_width=width,
                    ortho_height=height,
                )
            except Exception:
                refl_measured_list = []

        for cand_i, cand in enumerate(missed_candidates):
            ann_id = cand["annotation_id"]
            saved_rec = saved_by_ann.get(ann_id)
            if saved_rec is None:
                continue
            cls_entry = cand["class_entry"]
            c_props = cand.get("properties") or {}
            extra_meas: dict[str, Any] = {"imported_from_geojson": True, "model_matched": False, "geojson_match_state": "missed_by_model", "original_geojson_class": cand.get("original_geojson_class"), "consolidated_for_thermal": bool(cand.get("consolidated_for_thermal"))}
            for src_k, dst_k in (
                ("temperature_max", "t_max_c"), ("t_max_c", "t_max_c"), ("max_temp", "t_max_c"), ("max", "t_max_c"),
                ("temperature_min", "t_min_c"), ("t_min_c", "t_min_c"), ("min_temp", "t_min_c"), ("min", "t_min_c"),
                ("temperature_difference", "delta_t_c"), ("delta_t_c", "delta_t_c"), ("delta_temp", "delta_t_c"), ("delta", "delta_t_c"),
            ):
                val_t = c_props.get(src_k)
                if val_t is not None and dst_k not in extra_meas:
                    try:
                        fv = float(val_t)
                        if math.isfinite(fv):
                            extra_meas[dst_k] = fv
                    except (TypeError, ValueError):
                        pass

            near_paths_out: list[str] = []
            near_markers_out: list[dict[str, Any]] = []
            if registered_frames:
                try:
                    from .inference import project_ortho_box_to_nearest_raw_frames
                    p_paths, p_markers = project_ortho_box_to_nearest_raw_frames(cand["polygon"], registered_frames, top_k=4)
                    near_paths_out = list(p_paths)
                    near_markers_out = list(p_markers)
                except Exception:
                    pass
            if not near_markers_out and local_raw_by_name:
                from urllib.parse import unquote
                for att in list(c_props.get("attachments") or []) + list(c_props.get("raw_images") or []):
                    if not isinstance(att, dict):
                        continue
                    loc = att.get("location")
                    px_loc = [float(loc[0]), float(loc[1])] if (isinstance(loc, (list, tuple)) and len(loc) == 2 and (loc[0] or loc[1])) else None
                    if px_loc is None:
                        continue
                    raw_key = ""
                    if isinstance(att.get("service"), dict):
                        raw_key = str(att["service"].get("key") or "")
                    if not raw_key and att.get("src"):
                        raw_key = unquote(str(att["src"]))
                    bname = Path(raw_key.split("&")[0].replace("\\", "/")).name.casefold()
                    matched_local = local_raw_by_name.get(bname)
                    if matched_local is not None and str(matched_local) not in near_paths_out:
                        iw, ih = 640, 512
                        try:
                            from PIL import Image
                            with Image.open(matched_local) as im_chk:
                                iw, ih = im_chk.size
                        except Exception:
                            pass
                        near_paths_out.append(str(matched_local))
                        near_markers_out.append({
                            "image_path": str(matched_local),
                            "image_name": matched_local.name,
                            "marker_px": px_loc,
                            "image_size": [iw, ih],
                            "inside_frame": True,
                        })
                        if len(near_markers_out) >= 4:
                            break
            if near_paths_out:
                extra_meas["nearest_raw_images"] = near_paths_out
            if near_markers_out:
                extra_meas["raw_image_markers"] = near_markers_out
            # Measure from raw thermal frames first when available; fall back to explicit Reflectance Map when provided
            if near_markers_out and "t_max_c" not in extra_meas:
                try:
                    from .radiometry import is_mechanical_zero_class, measure_raw_frame_temperatures, mechanical_zero_measurement, reconcile_multiframe_glare_temperatures
                    if is_mechanical_zero_class(cand["class_index"]):
                        extra_meas.update(mechanical_zero_measurement())
                    else:
                        raw_views_tm = []
                        for pm in near_markers_out[:2]:
                            if pm.get("inside_frame") and pm.get("image_path") and (pm.get("polygon_px") or pm.get("marker_px")):
                                poly_q = pm.get("polygon_px")
                                if not poly_q and pm.get("marker_px"):
                                    mx_p, my_p = float(pm["marker_px"][0]), float(pm["marker_px"][1])
                                    poly_q = [[mx_p - 8, my_p - 8], [mx_p + 8, my_p - 8], [mx_p + 8, my_p + 8], [mx_p - 8, my_p + 8]]
                                tm_r = measure_raw_frame_temperatures(pm["image_path"], [{"class_index": cand["class_index"], "polygon_px": poly_q}])
                                if tm_r and tm_r[0] and tm_r[0].get("t_max_c") is not None:
                                    raw_views_tm.append(tm_r[0])
                        if raw_views_tm:
                            extra_meas.update(reconcile_multiframe_glare_temperatures(raw_views_tm))
                except Exception:
                    pass
            if cand_i < len(refl_measured_list) and refl_measured_list[cand_i]:
                for tk, tv in refl_measured_list[cand_i].items():
                    if tk not in extra_meas or extra_meas[tk] is None:
                        extra_meas[tk] = tv

            try:
                from .missed_diagnostics import diagnose_missed_issue
                extra_meas["missed_diagnosis"] = diagnose_missed_issue(
                    app_home=app_home,
                    store=store,
                    job_id=job_id,
                    detection_id=ann_id,
                    asset_path=ortho_path,
                    polygon=cand["polygon"],
                    class_index=int(cand["class_index"]),
                    class_name=str(cls_entry["name"]),
                    origin="geojson_imported",
                    near_markers=near_markers_out,
                    probe_model=False,
                )
            except Exception:
                pass

            store.record_reviewed_missed_issue(
                _batch_in_progress=comparing,
                job_id=job_id,
                asset_id=context["asset_id"],
                dataset_id=(dataset_id_1x if (exclude_hotspots_from_2x_weight and str(cls_entry["name"]) == "hotspot" and dataset_id_1x) else dataset_id),
                annotation_id=ann_id,
                model_index=int(cand["class_index"]),
                class_id=int(cls_entry["class_id"]),
                class_name=str(cls_entry["name"]),
                class_display_name=str(cls_entry["display_name"]),
                polygon=cand["polygon"],
                coordinate_space="georeferenced",
                width=width,
                height=height,
                sample_image_path=saved_rec["image_path"],
                sample_label_path=saved_rec["label_path"],
                notes=cand["notes"],
                review_status="confirmed",
                extra_measurement=extra_meas,
            )
            if callable(refresh_detection_module_association):
                try:
                    refresh_detection_module_association(job_id, ann_id)
                except Exception:
                    pass
            imported_ids.append(ann_id)

    matched_geojson_imported_ids: list[str] = []
    retired_raw_model_count = 0
    if review_geojson_only:
        # Persist matched GeoJSON features onto the review canvas (tagged Detected by Model + exported 1.0x to reviewed_confirmed_positives)
        if matched_geojson_review_items:
            tp_geo_root = app_home / "reviewed_confirmed_positives" / context["project_id"]
            tp_geo_saved = export_reviewed_missed_issues_batch(
                asset_path=ortho_path,
                items=matched_geojson_review_items,
                output_root=tp_geo_root,
                project_id=context["project_id"],
                job_id=job_id,
                taxonomy=taxonomy,
                oversample_missed=False,
                module_type=norm_mod_type,
                consolidate_classes=req_consolidate,
            )
            tp_saved_map = {rec["annotation_id"]: rec for rec in tp_geo_saved}
            tp_ds_id = store.register_dataset(
                context["project_id"],
                "Reviewed Confirmed Positives",
                tp_geo_root,
                taxonomy_profile=taxonomy["name"],
                summary={
                    "kind": "reviewed_confirmed_positives",
                    "training_only": True,
                    "class_count": 41,
                    "sample_count": int(tp_geo_saved[-1].get("sample_count", len(tp_geo_saved))) if tp_geo_saved else 0,
                    "taxonomy_hash": taxonomy["hash"],
                },
            )
            for m_item in matched_geojson_review_items:
                m_ann_id = m_item["annotation_id"]
                m_saved = tp_saved_map.get(m_ann_id)
                if m_saved is None:
                    continue
                m_cls_entry = m_item["class_entry"]
                m_row_prev = m_item.get("matched_model_row") or {}
                m_meas: dict[str, Any] = {
                    "imported_from_geojson": True,
                    "model_matched": True,
                    "geojson_match_state": "detected_by_model",
                    "matched_model_confidence": m_item.get("matched_model_confidence"),
                    "matched_model_class": m_item.get("matched_model_class"),
                    "original_geojson_class": m_item.get("original_geojson_class"),
                    "consolidated_for_thermal": bool(m_item.get("consolidated_for_thermal")),
                }
                for tk_inh in ("t_max_c", "t_min_c", "t_mean_c", "t_hot_statistic_c", "t_ref_c", "delta_t_c", "measurement_state", "measurement_quality", "nearest_raw_images", "raw_image_markers"):
                    if m_row_prev.get(tk_inh) is not None:
                        m_meas[tk_inh] = m_row_prev[tk_inh]
                for src_k, dst_k in (
                    ("temperature_max", "t_max_c"), ("t_max_c", "t_max_c"), ("max_temp", "t_max_c"),
                    ("temperature_min", "t_min_c"), ("t_min_c", "t_min_c"), ("min_temp", "t_min_c"),
                    ("temperature_difference", "delta_t_c"), ("delta_t_c", "delta_t_c"), ("delta_temp", "delta_t_c"),
                ):
                    vt = (m_item.get("properties") or {}).get(src_k)
                    if vt is not None and dst_k not in m_meas:
                        try:
                            fv = float(vt)
                            if math.isfinite(fv):
                                m_meas[dst_k] = fv
                        except (TypeError, ValueError):
                            pass
                if "t_max_c" not in m_meas:
                    try:
                        m_job_doc = store.get_job(job_id) or {}
                        m_res_doc = m_job_doc.get("result") if isinstance(m_job_doc.get("result"), dict) else {}
                        m_refl = str(reflectance_map_path or (m_job_doc.get("request") or {}).get("reflectance_map_path") or m_res_doc.get("reflectance_map_path") or "").strip()
                        if m_refl:
                            from .inference_paths import resolve_orthomosaic_or_zip_path
                            from .radiometry import measure_reflectance_map_temperatures
                            tm_m = measure_reflectance_map_temperatures(
                                resolve_orthomosaic_or_zip_path(m_refl),
                                [{"class_index": m_item["class_index"], "class_name": m_cls_entry["name"], "polygon": m_item["polygon"]}],
                                ortho_transform=source_asset.get("transform"),
                                ortho_crs=crs_text,
                                ortho_width=width,
                                ortho_height=height,
                            )
                            if tm_m and tm_m[0]:
                                m_meas.update(tm_m[0])
                    except Exception:
                        pass
                store.record_reviewed_missed_issue(
                    _batch_in_progress=comparing,
                    job_id=job_id,
                    asset_id=context["asset_id"],
                    dataset_id=tp_ds_id,
                    annotation_id=m_ann_id,
                    model_index=int(m_item["class_index"]),
                    class_id=int(m_cls_entry["class_id"]),
                    class_name=str(m_cls_entry["name"]),
                    class_display_name=str(m_cls_entry["display_name"]),
                    polygon=m_item["polygon"],
                    coordinate_space="georeferenced",
                    width=width,
                    height=height,
                    sample_image_path=m_saved["image_path"],
                    sample_label_path=m_saved["label_path"],
                    notes=m_item["notes"],
                    review_status="confirmed",
                    extra_measurement=m_meas,
                )
                matched_geojson_imported_ids.append(m_ann_id)
        # Retire raw model predictions from this Batch review canvas WITHOUT penalizing unmatched ones as false positives!
        for ex_row in existing_rows:
            ex_id = str(ex_row.get("id") or "")
            if ex_id and not ex_id.startswith("man-"):
                store.retire_detection(job_id, ex_id, _batch_in_progress=comparing)
                retired_raw_model_count += 1

    # 3. Auto-grade matched True Positives (1.0x positive feedback) & unmatched False Positives (2.0x hard negatives)
    confirmed_true_positive_count = 0
    penalized_false_positive_count = 0
    ignored_nested_in_string_count = len(nested_in_string_existing_indices - matched_existing_indices)

    for n_idx in sorted(nested_in_string_existing_indices - matched_existing_indices):
        n_row = existing_det_rows[n_idx]
        n_id = str(n_row.get("id") or "")
        if n_id and not n_id.startswith("man-"):
            try:
                store.set_detection_excluded(n_id, True)
                store.review_detection(
                    n_id,
                    {"status": "rejected", "notes": "[Ignored redundant sub-module box inside String Hot / CB Offline]"},
                )
            except Exception:
                pass

    if review_geojson_only:
        confirmed_true_positive_count = len(matched_geojson_imported_ids)
    elif reward_matched_positives and matched_existing_indices:
        tp_export_items: list[dict[str, Any]] = []
        for m_idx in sorted(matched_existing_indices):
            m_row = existing_det_rows[m_idx]
            m_id = str(m_row.get("id") or "")
            if not m_id:
                continue
            cur_st = str(m_row.get("review_status") or "needs_review")
            old_note = str(m_row.get("notes") or "").strip()
            tp_tag = f"[Verified True Positive vs {source_label}]"
            new_note = (f"{old_note} {tp_tag}".strip() if tp_tag not in old_note else old_note)[:1000]
            try:
                if cur_st != "confirmed" or tp_tag not in old_note:
                    store.review_detection(m_id, {"status": "confirmed", "notes": new_note})
                confirmed_true_positive_count += 1
            except Exception:
                pass
            if not m_id.startswith("man-"):
                m_pts = (m_row.get("geometry") or {}).get("polygon") or []
                m_cls = int(m_row.get("model_index", m_row.get("class_index", 0)))
                if len(m_pts) == 4 and m_cls in by_index:
                    tp_hash = hashlib.sha256(f"{job_id}|{ortho_path}|{m_id}".encode("utf-8")).hexdigest()[:16]
                    tp_export_items.append({
                        "annotation_id": f"tp-geo-{tp_hash}",
                        "class_index": m_cls,
                        "class_entry": by_index[m_cls],
                        "polygon": [[float(p[0]), float(p[1])] for p in m_pts],
                        "training_polygon": _training_tile_obb_for_polygon([(float(p[0]), float(p[1])) for p in m_pts], width, height),
                        "oversample_missed": False,
                    })
        if tp_export_items:
            try:
                tp_output_root = app_home / "reviewed_confirmed_positives" / context["project_id"]
                tp_saved = export_reviewed_missed_issues_batch(
                    asset_path=ortho_path,
                    items=tp_export_items,
                    output_root=tp_output_root,
                    project_id=context["project_id"],
                    job_id=job_id,
                    taxonomy=taxonomy,
                    oversample_missed=False,
                    module_type=norm_mod_type,
                    consolidate_classes=req_consolidate,
                )
                if tp_saved:
                    tp_sample_count = int(tp_saved[-1].get("sample_count", len(tp_saved)))
                    store.register_dataset(
                        context["project_id"],
                        "Reviewed Confirmed Positives",
                        tp_output_root,
                        taxonomy_profile=taxonomy["name"],
                        summary={
                            "kind": "reviewed_confirmed_positives",
                            "training_only": True,
                            "class_count": 41,
                            "sample_count": tp_sample_count,
                            "taxonomy_hash": taxonomy["hash"],
                        },
                    )
            except Exception:
                pass

    if penalize_unmatched_false_positives and (not review_geojson_only) and existing_det_rows:
        fp_ids_to_export: list[str] = []
        for idx_e, e_row in enumerate(existing_det_rows):
            if idx_e in matched_existing_indices or idx_e in nested_in_string_existing_indices:
                continue
            e_id = str(e_row.get("id") or "")
            if not e_id or e_id.startswith("man-") or bool(e_row.get("manual")):
                continue
            store.review_detection(
                e_id,
                {"status": "rejected", "notes": f"[Unmatched false positive vs {source_label} — 2.0x hard negative]"},
            )
            store.set_detection_excluded(e_id, True)
            fp_ids_to_export.append(e_id)
        if fp_ids_to_export:
            penalized_false_positive_count = _export_penalties(
                store, run_id, job_id, fp_ids_to_export, app_home, norm_mod_type
            )

    if not comparing:
        raw_j = store.get_raw_job_result(job_id)
        if isinstance(raw_j, dict) and isinstance(raw_j.get("result"), dict):
            upd_res = dict(raw_j["result"])
            upd_res["detection_count"] = upd_res["persisted_detection_count"] = store.active_detection_count(run_id)
            store.update_job(job_id, result=upd_res)
    return {
        "status": "completed",
        "job_id": job_id,
        "asset_path": str(ortho_path),
        "input_crs": input_crs.to_string(),
        "orthomosaic_crs": raster_crs.to_string(),
        "total_geojson_features": len(features),
        "existing_active_detections": len(existing_polys),
        "cleared_existing_count": cleared_before_import,
        "imported_missed_count": len(imported_ids),
        "exclude_hotspots_from_2x_weight": bool(exclude_hotspots_from_2x_weight),
        "missed_hotspots_1x_count": missed_hotspots_1x_count,
        "missed_2x_count": len(imported_ids) - missed_hotspots_1x_count,
        "reflectance_map_used": bool(eff_refl_path) if missed_candidates else False,
        "imported_ids": imported_ids[:500],
        "already_detected_skipped": skipped_already_detected,
        "review_geojson_only": bool(review_geojson_only),
        "matched_geojson_imported_count": len(matched_geojson_imported_ids),
        "retired_raw_model_detections_count": retired_raw_model_count,
        "confirmed_true_positive_count": confirmed_true_positive_count,
        "penalized_false_positive_count": penalized_false_positive_count,
        "ignored_nested_in_string_count": ignored_nested_in_string_count,
        "duplicate_in_geojson_skipped": skipped_duplicate_in_geojson,
        "layout_features_skipped": skipped_layout,
        "excluded_or_rejected_skipped": skipped_excluded_or_rejected,
        "unclassified_skipped": skipped_unclassified,
        "inapplicable_technology_skipped": skipped_inapplicable_tech,
        "non_polygon_skipped": skipped_non_polygon,
        "outside_or_invalid_skipped": skipped_outside_or_invalid,
        "reviewed_missed_issues_total_samples": sample_count,
        "dataset_path": str(output_root),
        "training_only": True,
    }
