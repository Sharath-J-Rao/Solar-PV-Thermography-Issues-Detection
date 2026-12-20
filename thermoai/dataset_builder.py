"""Build a full-taxonomy YOLO-OBB dataset from a georeferenced orthomosaic and issue GeoJSON.

SolarPV version 2.9.67.22; persistent publication locks and transaction semantics.
"""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
import math
import os
import re
import shutil
import threading
from uuid import uuid4
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pyproj import CRS, Transformer
from shapely import make_valid
from shapely.geometry import Polygon, box, shape
from shapely.strtree import STRtree

from .dataset_control import DatasetBuildCancelled
from .filesystem import is_link_or_reparse_point, reject_linked_path_components, is_regular_nonsymlink_file, sha256_file
from .georeference import write_png_georeference
from .ingest import IngestError, inspect_asset
from .inference import _open_asset_window_reader, _pad_tile, _to_rgb_uint8
from .thermal_contrast import active_profile_name, apply_thermal_contrast_normalization, resolve_contrast_method
from .tiling import TileWindow, make_tile_windows
from .module_types import (
    MODULE_TYPE_EXCLUDED_CLASS_NAMES,
    module_type_folder_name,
    normalize_module_type,
    resolve_technology_class_consolidation,
)
from .defect_stitching import build_parent_defect_groups


class DatasetBuildError(ValueError):
    """Raised for invalid input data or an unrecoverable dataset-build step."""


def _load_geojson(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetBuildError(f"Cannot read GeoJSON {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("features"), list):
        raise DatasetBuildError("GeoJSON must be a FeatureCollection with a 'features' list")
    return data


def _geojson_crs(data: dict[str, Any], override: str | None) -> CRS:
    """Use an explicit user CRS, legacy GeoJSON CRS metadata, or RFC 7946 WGS84."""
    candidate: Any = override.strip() if isinstance(override, str) and override.strip() else None
    if candidate is None:
        legacy = data.get("crs")
        if isinstance(legacy, str):
            candidate = legacy
        elif isinstance(legacy, dict):
            props = legacy.get("properties") or {}
            candidate = props.get("name") or props.get("href")
        if candidate is None:
            metadata = data.get("metadata") or {}
            if isinstance(metadata, dict):
                candidate = metadata.get("crs")
    if candidate is None:
        candidate = "EPSG:4326"  # GeoJSON RFC 7946 default coordinate reference system.
    try:
        return CRS.from_user_input(candidate)
    except Exception as exc:
        raise DatasetBuildError(f"Invalid issue GeoJSON CRS '{candidate}': {exc}") from exc


def _polygon_parts(geometry: Any) -> list[Any]:
    """Return polygon parts recursively, including repaired GeometryCollections."""
    if geometry.is_empty:
        return []
    if geometry.geom_type == "Polygon":
        return [geometry]
    if geometry.geom_type in ("MultiPolygon", "GeometryCollection"):
        parts: list[Any] = []
        for child in geometry.geoms:
            parts.extend(_polygon_parts(child))
        return parts
    return []


# These annotations describe conditions that commonly span multiple adjacent tiles.
# Keep their visible portions in each tile instead of dropping every intersecting tile.
# Other issue classes retain the strict complete-object crop guard below.
_TILE_SPANNING_ISSUE_CLASSES = frozenset({
    "tracker_malfunction",     # Tracker Malfunction
    "string_failure",          # String Hot
    "string_reverse_polarity", # String Short Circuit
    "table_disorientation",    # Table Disorientation
    "combiner_box_offline",    # Combiner Box Offline
    "table",                   # Table container
    "strings",                 # String container
})


def _fit_inbounds_obb_corners(
    component: Any,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    min_area_px: float = 4.0,
) -> list[tuple[float, float]] | None:
    """Fit a valid 4-corner OBB strictly inside ``[x0..x1, y0..y1]`` for a tile-clipped polygon."""
    import numpy as np

    eps = 1e-7
    mrr = component.minimum_rotated_rectangle
    if mrr.geom_type == "Polygon" and mrr.area >= min_area_px:
        raw_corners = [(float(px), float(py)) for px, py in list(mrr.exterior.coords)[:4]]
        if len(raw_corners) == 4:
            if all(x0 - eps <= px <= x1 + eps and y0 - eps <= py <= y1 + eps for px, py in raw_corners):
                return [(min(x1, max(x0, px)), min(y1, max(y0, py))) for px, py in raw_corners]

            p0, p1, p2, p3 = [np.asarray(pt, dtype=np.float64) for pt in raw_corners]
            e01 = p1 - p0
            e12 = p2 - p1
            len01 = float(np.linalg.norm(e01))
            len12 = float(np.linalg.norm(e12))
            if len01 > 1e-6 and len12 > 1e-6:
                if len01 >= len12:
                    u, v = e01 / len01, e12 / len12
                    half_L, half_W = 0.5 * len01, 0.5 * len12
                else:
                    u, v = e12 / len12, e01 / len01
                    half_L, half_W = 0.5 * len12, 0.5 * len01
                center = 0.25 * (p0 + p1 + p2 + p3)

                t_lo, t_hi = -half_L, half_L
                feasible = True
                for s2 in (-1.0, 1.0):
                    base_x = float(center[0] + s2 * half_W * v[0])
                    base_y = float(center[1] + s2 * half_W * v[1])
                    for coord_base, dir_comp, lo_b, hi_b in (
                        (base_x, float(u[0]), x0, x1),
                        (base_y, float(u[1]), y0, y1),
                    ):
                        if abs(dir_comp) <= 1e-12:
                            if coord_base < lo_b - eps or coord_base > hi_b + eps:
                                feasible = False
                                break
                        else:
                            b1 = (lo_b - coord_base) / dir_comp
                            b2 = (hi_b - coord_base) / dir_comp
                            t_lo = max(t_lo, min(b1, b2))
                            t_hi = min(t_hi, max(b1, b2))
                    if not feasible:
                        break

                if feasible and (t_hi - t_lo) > 0.5 and (t_hi - t_lo) * (2.0 * half_W) >= min_area_px:
                    c_new = center + 0.5 * (t_lo + t_hi) * u
                    new_half_L = 0.5 * (t_hi - t_lo)
                    inscribed = [
                        c_new - new_half_L * u - half_W * v,
                        c_new + new_half_L * u - half_W * v,
                        c_new + new_half_L * u + half_W * v,
                        c_new - new_half_L * u + half_W * v,
                    ]
                    clamped = [
                        (min(x1, max(x0, float(pt[0]))), min(y1, max(y0, float(pt[1]))))
                        for pt in inscribed
                    ]
                    poly_chk = Polygon(clamped)
                    if poly_chk.is_valid and poly_chk.area >= min_area_px:
                        return clamped

            xs = [pt[0] for pt in raw_corners]
            ys = [pt[1] for pt in raw_corners]
            if (max(xs) - min(xs)) <= (x1 - x0) and (max(ys) - min(ys)) <= (y1 - y0):
                dx = (x0 - min(xs)) if min(xs) < x0 else ((x1 - max(xs)) if max(xs) > x1 else 0.0)
                dy = (y0 - min(ys)) if min(ys) < y0 else ((y1 - max(ys)) if max(ys) > y1 else 0.0)
                shifted = [
                    (min(x1, max(x0, px + dx)), min(y1, max(y0, py + dy)))
                    for px, py in raw_corners
                ]
                poly_chk = Polygon(shifted)
                if poly_chk.is_valid and poly_chk.area >= min_area_px:
                    return shifted

    bx0, by0, bx1, by1 = component.bounds
    bx0 = min(x1, max(x0, float(bx0)))
    by0 = min(y1, max(y0, float(by0)))
    bx1 = min(x1, max(x0, float(bx1)))
    by1 = min(y1, max(y0, float(by1)))
    if (bx1 - bx0) * (by1 - by0) >= min_area_px and (bx1 - bx0) > 0.5 and (by1 - by0) > 0.5:
        return [(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)]
    return None


def _components_for_tile(
    polygon: Any,
    source_class_name: str,
    tile_extent: Any,
    *,
    min_area_px: float,
    source_width: int,
    source_height: int,
    fully_covered: bool | None = None,
) -> tuple[list[Any], bool]:
    """Return labelable polygon components and whether an unsafe partial remains."""
    if fully_covered is None:
        fully_covered = tile_extent.covers(polygon)
    if fully_covered:
        return [part for part in _polygon_parts(polygon) if part.area >= min_area_px], False

    if source_class_name not in _TILE_SPANNING_ISSUE_CLASSES:
        try:
            inter = polygon.intersection(tile_extent)
            if inter.is_empty or inter.area <= 0.5:
                return [], False
        except Exception:
            pass
        return [], True

    min_x, min_y, max_x, max_y = polygon.bounds
    eps = 1e-7
    work_poly = polygon
    if min_x < -eps or min_y < -eps or max_x > source_width + eps or max_y > source_height + eps:
        raster_box = box(0.0, 0.0, float(source_width), float(source_height))
        try:
            inside_raster = polygon.intersection(raster_box)
        except Exception:
            return [], True
        total_area = float(getattr(polygon, "area", 0.0) or 0.0)
        inside_area = float(getattr(inside_raster, "area", 0.0) or 0.0)
        if total_area <= 0.0 or (inside_area / total_area) < 0.60 or inside_area < min_area_px:
            return [], True
        work_poly = inside_raster

    try:
        clipped = work_poly.intersection(tile_extent)
    except Exception:
        return [], True
    if clipped.is_empty or float(clipped.area) < min_area_px:
        return [], False
    components = [part for part in _polygon_parts(clipped) if part.area >= min_area_px]
    return components, False


def _first_geojson_xy(features: list[Any]) -> tuple[float, float] | None:
    """Return the first finite (x, y) vertex from a GeoJSON feature list."""
    def _dig(coords: Any) -> tuple[float, float] | None:
        if isinstance(coords, (list, tuple)):
            if len(coords) >= 2 and isinstance(coords[0], (int, float)) and isinstance(coords[1], (int, float)):
                x, y = float(coords[0]), float(coords[1])
                if math.isfinite(x) and math.isfinite(y):
                    return (x, y)
            for item in coords:
                hit = _dig(item)
                if hit is not None:
                    return hit
        return None

    for feat in features:
        if isinstance(feat, dict):
            geom = feat.get("geometry")
            if isinstance(geom, dict) and "coordinates" in geom:
                hit = _dig(geom["coordinates"])
                if hit is not None:
                    return hit
    return None


def _build_raster_valid_interior_mask(tif_path: Path, width: int, height: int) -> tuple[Any, float, float] | None:
    """Build a bounded (~1024px) boolean mask of valid non-collar pixels so Master GeoJSONs exclude neighboring blocks in rotated margins."""
    try:
        import numpy as np
        import rasterio
        from rasterio.enums import Resampling
        mh = max(1, min(1024, int(height)))
        mw = max(1, min(1024, int(width)))
        with rasterio.open(tif_path) as ds:
            valid = ds.dataset_mask(out_shape=(mh, mw), resampling=Resampling.nearest) > 0
            if mh >= 16 and mw >= 16 and np.any(valid):
                b1 = np.asarray(ds.read(1, out_shape=(mh, mw), resampling=Resampling.nearest))
                edge = np.zeros((mh, mw), dtype=bool)
                edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
                edge_vals = b1[edge & valid]
                if edge_vals.size >= 16:
                    u_vals, u_cnts = np.unique(edge_vals, return_counts=True)
                    dom_i = int(np.argmax(u_cnts))
                    dom_v = float(u_vals[dom_i])
                    if u_cnts[dom_i] >= 0.20 * edge_vals.size and (
                        dom_v in {0.0, 255.0, 65535.0, 32767.0, -32768.0, -9999.0, 9999.0, -10000.0}
                        or abs(dom_v) >= 1.0e15
                    ):
                        if ds.count >= 3:
                            all_b = np.asarray(ds.read(list(range(1, min(4, ds.count) + 1)), out_shape=(min(3, ds.count), mh, mw), resampling=Resampling.nearest))
                            same_c = np.all(np.isclose(all_b, dom_v, rtol=0.0, atol=1e-4), axis=0)
                        else:
                            same_c = np.isclose(b1, dom_v, rtol=0.0, atol=1e-4)
                        seeds = np.argwhere(edge & same_c)
                        if seeds.size > 0:
                            collar = np.zeros((mh, mw), dtype=bool)
                            q = [tuple(int(x) for x in pt) for pt in seeds]
                            for rs, cs in q:
                                collar[rs, cs] = True
                            qi = 0
                            while qi < len(q):
                                cr, cc = q[qi]
                                qi += 1
                                for nr, nc in ((cr - 1, cc), (cr + 1, cc), (cr, cc - 1), (cr, cc + 1)):
                                    if 0 <= nr < mh and 0 <= nc < mw and not collar[nr, nc] and same_c[nr, nc]:
                                        collar[nr, nc] = True
                                        q.append((nr, nc))
                            if np.count_nonzero(valid & ~collar) >= max(16, int(0.01 * mh * mw)):
                                valid = valid & ~collar
        if not np.any(valid):
            return None
        return valid, (mw / float(max(1, width))), (mh / float(max(1, height)))
    except Exception:
        return None


def _build_dataset_from_geojson_impl(
    tif_path: str | Path,
    geojson_path: str | Path,
    out_dir: str | Path,
    *,
    tile_width: int = 1024,
    tile_height: int = 1024,
    overlap: float = 0.2,
    min_area_px: float = 4.0,
    geojson_crs: str | None = None,
    include_background_tiles: bool = False,
    map_selected_classes_to_hotspot: bool = True,
    thermal_contrast_normalization: bool = False,
    thermal_contrast_method: str = "none",
    thermal_contrast_tables_only: bool = False,
    module_type: str = "other",
    cancel_check: Callable[[], None] | None = None,
    progress_callback: Callable[[str, int, int], None] | None = None,
    max_workers: int | None = None,
) -> dict[str, Any]:
    """Convert classified issue polygons to per-tile YOLO-OBB labels.

    All configured QC classes (currently 41) are written to YAML in stable class-ID order,
    even if some do not occur in this orthomosaic. The issue geometries are transformed into
    the orthomosaic's native CRS, then into its pixel grid. PNG training tiles receive .pgw
    and .prj sidecars so their georeferencing remains identical to the source orthomosaic.
    """
    from PIL import Image
    from .config import canonical_class_taxonomy

    try:
        inferred_module_warning: str | None = None
        if str(module_type or "").strip().casefold() in {"", "auto"}:
            explicit_path_t = next((t for p in reversed(Path(str(tif_path)).parts) for t in [_explicit_folder_technology(p)] if t in {"crystalline_silicon", "thin_film"}), None)
            if explicit_path_t is None:
                module_type = "crystalline_silicon"
                inferred_module_warning = (
                    "module_type='auto' found no poly/thin_film path token; defaulted to 'crystalline_silicon'. "
                    "Select 'thin_film' explicitly if this site uses Thin-Film / CdTe modules."
                )
            else:
                module_type = explicit_path_t
        else:
            module_type = normalize_module_type(module_type, allow_mixed=False)
    except ValueError as exc:
        raise DatasetBuildError(str(exc)) from exc
    # Technology-inapplicable classes are positively known absent for this
    # dataset. Other unlabelled classes remain unknown and are masked by the
    # folder-supervision trainer rather than being treated as negatives.
    excluded_class_names = MODULE_TYPE_EXCLUDED_CLASS_NAMES[module_type]
    tif_path, geojson_path, out_dir = Path(tif_path), Path(geojson_path), Path(out_dir)
    if not tif_path.is_file():
        raise DatasetBuildError(f"Orthomosaic GeoTIFF not found: {tif_path}")
    if not geojson_path.is_file():
        raise DatasetBuildError(f"Issue GeoJSON not found: {geojson_path}")
    if tile_width < 64 or tile_height < 64:
        raise DatasetBuildError("tile_width and tile_height must be at least 64 px")
    if not math.isfinite(overlap) or not 0.0 <= overlap <= 0.8:
        raise DatasetBuildError("overlap must be finite and between 0% and 80%")
    if not math.isfinite(min_area_px) or min_area_px <= 0:
        raise DatasetBuildError("min_area_px must be finite and greater than zero")
    if include_background_tiles:
        raise DatasetBuildError("Automatic background tiles are disabled. Add background images explicitly under Train → Negative Samples.")

    source_data = _load_geojson(geojson_path)
    features = source_data["features"]
    try:
        info = inspect_asset(tif_path, calculate_hash=False)
    except IngestError as exc:
        raise DatasetBuildError(str(exc)) from exc
    tile_workers = max(1, min(int(max_workers or min(8, max(2, os.cpu_count() or 4))), 12))
    hash_pool: ThreadPoolExecutor | None = None
    sha256_future = None
    if info.kind != "raster" or not info.crs or not info.transform:
        raise DatasetBuildError("Orthomosaic must be a georeferenced GeoTIFF with a valid CRS and affine transform")

    try:
        from .geo import coerce_affine
        source_transform = coerce_affine(info.transform)
        inverse_transform = ~source_transform
        input_crs = _geojson_crs(source_data, geojson_crs)
        raster_crs = CRS.from_user_input(info.crs_wkt or info.crs)
        if not (geojson_crs and str(geojson_crs).strip()) and input_crs.is_geographic and raster_crs.is_projected:
            sample_xy = _first_geojson_xy(features)
            if sample_xy is not None and (abs(sample_xy[0]) > 180.0 or abs(sample_xy[1]) > 90.0):
                input_crs = raster_crs
        transformer = Transformer.from_crs(input_crs, raster_crs, always_xy=True)
    except Exception as exc:
        raise DatasetBuildError(f"Could not initialise the orthomosaic/GeoJSON CRS transform: {exc}") from exc

    width, height = int(info.width), int(info.height)
    taxonomy = canonical_class_taxonomy()
    taxonomy_classes = sorted(taxonomy["classes"], key=lambda item: int(item["model_index"]))
    names = [item["name"] for item in taxonomy_classes]
    name_to_index = {str(item["name"]): int(item["model_index"]) for item in taxonomy_classes}
    class_by_id = {int(item["class_id"]): item for item in taxonomy_classes}

    # Preserve original feature boundaries. Two adjacent defects are never unioned.
    # Default-on technology consolidation maps localized classes to 'hotspot' in Poly
    # and to 'cell_failure' in Thin-Film (including the 4 positional thin-film cell-hot classes).
    # Suspected Crack Module / PID ('potential_induced_degradation') and Coldspot remain separate.
    remap_target_class, remap_source_classes_frozen = resolve_technology_class_consolidation(module_type)
    hotspot_source_classes = set(remap_source_classes_frozen)
    effective_remap = bool(map_selected_classes_to_hotspot and remap_target_class is not None)
    remap_target_index = name_to_index.get(remap_target_class or "") if remap_target_class else None
    if effective_remap and remap_target_index is None:
        raise DatasetBuildError(f"The configured taxonomy does not contain target class {remap_target_class!r}")
    if effective_remap and remap_target_class in excluded_class_names:
        raise DatasetBuildError(
            f"Target consolidation class {remap_target_class!r} is excluded for {module_type} modules."
        )
    feature_polygons: list[tuple[int, int, str, str, Any]] = []
    classes_used: set[str] = set()
    source_classes_used: set[str] = set()
    feature_class_mappings: dict[str, dict[str, Any]] = {}
    skipped_invalid = 0
    skipped_non_polygon = 0
    import numpy as np
    skipped_outside_raster = 0
    raster_pixel_box = box(0.0, 0.0, float(width), float(height))
    valid_interior_info = _build_raster_valid_interior_mask(tif_path, width, height)
    for feature_number, feature in enumerate(features, 1):
        if cancel_check is not None and feature_number % 256 == 1:
            cancel_check()
        if not isinstance(feature, dict):
            skipped_invalid += 1
            continue
        props = feature.get("properties") or {}
        class_name = str(props.get("class_name") or "").strip()
        raw_id = props.get("class_id")
        # Legacy Clip Boundary is a preparation marker, never a detector label.
        if str(raw_id).strip() == "318" or class_name == "clip_boundary":
            if class_name not in ("", "clip_boundary") or raw_id not in (None, "", 318, "318"):
                raise DatasetBuildError(f"Feature {feature_number} has conflicting Clip Boundary class fields")
            continue
        class_item = None
        if raw_id not in (None, ""):
            try:
                class_item = class_by_id.get(int(raw_id))
            except (TypeError, ValueError) as exc:
                raise DatasetBuildError(f"Feature {feature_number} has non-numeric class_id '{raw_id}'") from exc
            if class_item is None:
                raise DatasetBuildError(f"Feature {feature_number} uses unknown class_id '{raw_id}'")
        if class_name and class_item and class_name != class_item["name"]:
            raise DatasetBuildError(
                f"Feature {feature_number} has conflicting class_name/class_id: '{class_name}' vs {raw_id}"
            )
        if not class_name and class_item:
            class_name = class_item["name"]
        if not class_name:
            skipped_invalid += 1
            continue
        if class_name not in name_to_index:
            raise DatasetBuildError(
                f"Feature {feature_number} uses unknown class_name '{class_name}'. "
                "Use one of the configured classes in config/classes.json."
            )
        geom_json = feature.get("geometry") or {}
        if geom_json.get("type") not in ("Polygon", "MultiPolygon"):
            skipped_non_polygon += 1
            continue
        try:
            geometry = shape(geom_json)
            if not geometry.is_valid:
                geometry = make_valid(geometry)
            parts = _polygon_parts(geometry)
            if not parts:
                skipped_invalid += 1
                continue
            in_footprint_parts: list[Any] = []
            for part_no, part in enumerate(parts, 1):
                def project_coords(coords):
                    xy = [(float(point[0]), float(point[1])) for point in coords]
                    xs, ys = transformer.transform([point[0] for point in xy], [point[1] for point in xy], errcheck=True)
                    projected = [inverse_transform * (float(x), float(y)) for x, y in zip(xs, ys)]
                    if not all(math.isfinite(x) and math.isfinite(y) for x, y in projected):
                        raise DatasetBuildError(f"Feature {feature_number} produced non-finite pixel coordinates")
                    return projected

                exterior = project_coords(part.exterior.coords)
                interiors = [project_coords(ring.coords) for ring in part.interiors]
                pixel_geometry = Polygon(exterior, interiors)
                if not pixel_geometry.is_valid:
                    pixel_geometry = make_valid(pixel_geometry)
                for pixel_part in _polygon_parts(pixel_geometry):
                    if pixel_part.area <= 0:
                        skipped_invalid += 1
                        continue
                    if not pixel_part.intersects(raster_pixel_box):
                        skipped_outside_raster += 1
                        continue
                    clipped_in = pixel_part.intersection(raster_pixel_box)
                    if clipped_in.is_empty or float(clipped_in.area) <= 0.0:
                        skipped_outside_raster += 1
                        continue
                    if valid_interior_info is not None:
                        v_mask, v_sx, v_sy = valid_interior_info
                        vm_h, vm_w = v_mask.shape
                        rep_pt = clipped_in.representative_point()
                        rx_i = min(vm_w - 1, max(0, int(float(rep_pt.x) * v_sx)))
                        ry_i = min(vm_h - 1, max(0, int(float(rep_pt.y) * v_sy)))
                        if not bool(v_mask[ry_i, rx_i]):
                            bx0, by0, bx1, by1 = clipped_in.bounds
                            ix0 = min(vm_w - 1, max(0, int(math.floor(bx0 * v_sx))))
                            iy0 = min(vm_h - 1, max(0, int(math.floor(by0 * v_sy))))
                            ix1 = min(vm_w, max(ix0 + 1, int(math.ceil(bx1 * v_sx))))
                            iy1 = min(vm_h, max(iy0 + 1, int(math.ceil(by1 * v_sy))))
                            if not bool(np.any(v_mask[iy0:iy1, ix0:ix1])):
                                skipped_outside_raster += 1
                                continue
                    in_footprint_parts.append(pixel_part)

            if not in_footprint_parts:
                continue
            if class_name in excluded_class_names:
                raise DatasetBuildError(
                    f"Feature {feature_number} uses '{class_name}', which is not applicable to "
                    f"the selected {module_type} module technology. Correct the source GeoJSON or "
                    "select the matching technology; do not combine technologies in one dataset folder."
                )
            feature_id = str(feature.get("id") or props.get("feature_id") or props.get("id") or f"feature-{feature_number:06d}")
            source_class_index = name_to_index[class_name]
            mapped_class_name = (
                str(remap_target_class)
                if effective_remap and remap_target_class and class_name in hotspot_source_classes
                else class_name
            )
            mapped_class_index = name_to_index[mapped_class_name]
            feature_class_mappings[feature_id] = {
                "source_class_name": class_name,
                "source_model_index": source_class_index,
                "training_class_name": mapped_class_name,
                "training_model_index": mapped_class_index,
                "remapped_to_hotspot": mapped_class_name != class_name,
            }
            for pixel_part in in_footprint_parts:
                feature_polygons.append((mapped_class_index, source_class_index, class_name, feature_id, pixel_part))
                classes_used.add(mapped_class_name)
                source_classes_used.add(class_name)
        except DatasetBuildError:
            raise
        except Exception as exc:
            raise DatasetBuildError(f"Could not reproject issue feature {feature_number}: {exc}") from exc

    if not feature_polygons:
        raise DatasetBuildError("No valid classified Polygon/MultiPolygon issue geometries remained after CRS conversion")

    # STRtree avoids checking every defect against every tile on large orthomosaics.
    indexed_geometries = [item[4] for item in feature_polygons]
    spatial_index = STRtree(indexed_geometries)
    # Estimate the full grid before materialising it so an accidental high-overlap
    # setting cannot allocate an excessive number of windows on a large orthomosaic.
    step_x = max(1, int(round(tile_width * (1.0 - overlap))))
    step_y = max(1, int(round(tile_height * (1.0 - overlap))))
    def axis_window_count(length: int, extent: int, step: int) -> int:
        if length <= extent:
            return 1
        regular = (length - extent) // step + 1
        last = length - extent
        return regular + (1 if (regular - 1) * step != last else 0)
    estimated_windows = axis_window_count(width, tile_width, step_x) * axis_window_count(height, tile_height, step_y)
    if estimated_windows > 50000:
        raise DatasetBuildError(
            f"The selected tile profile and overlap would create {estimated_windows:,} tiles "
            "(limit 50,000). Reduce overlap or choose a larger tile profile."
        )
    windows = make_tile_windows(width, height, overlap_fraction=overlap,
                                tile_width=tile_width, tile_height=tile_height)
    # Single-pass OBB evaluation per window avoids repeating STRtree queries and
    # Shapely clipping/minimum_rotated_rectangle work in a second loop.
    def _evaluate_window_labels(window: TileWindow, *, mask_partial_with_nodata: bool = False) -> dict[str, Any] | None:
        tile_extent = box(window.x_off, window.y_off,
                          window.x_off + window.width, window.y_off + window.height)
        raw_indices = spatial_index.query(tile_extent, predicate="intersects")
        if not len(raw_indices):
            return None
        lines: list[str] = []
        feature_ids: list[str] = []
        covered_indices: list[int] = []
        emitted_tile_polys: list[Any] = []
        partial_clip_polys: list[Any] = []
        nodata_mask_boxes: list[tuple[int, int, int, int]] = []
        tile_source_classes: set[str] = set()
        tile_training_classes: set[str] = set()
        defect_fragments: list[dict[str, Any]] = []
        partial_issue_in_tile = False
        window_skipped_partial = 0
        tile_clipped_labels = 0
        tile_clipped_feature_ids: set[str] = set()
        tile_clipped_source_classes: set[str] = set()
        candidate_indices = sorted(int(index) for index in raw_indices)
        eps = 1e-7
        x0_win, y0_win = float(window.x_off), float(window.y_off)
        x1_win, y1_win = float(window.x_off + window.width), float(window.y_off + window.height)
        for index in candidate_indices:
            class_index, _source_class_index, source_class_name, feature_id, polygon = feature_polygons[index]
            fully_covered = tile_extent.covers(polygon)
            components, unsafe_partial = _components_for_tile(
                polygon, source_class_name, tile_extent,
                min_area_px=min_area_px, source_width=width, source_height=height,
                fully_covered=fully_covered,
            )
            if unsafe_partial:
                window_skipped_partial += 1
                partial_issue_in_tile = True
                try:
                    p_clip = polygon.intersection(tile_extent)
                    if not p_clip.is_empty and p_clip.area > 0.0:
                        partial_clip_polys.append(p_clip)
                except Exception:
                    pass
                continue
            if not components:
                continue
            if not fully_covered:
                tile_clipped_labels += 1
                tile_clipped_feature_ids.add(feature_id)
                tile_clipped_source_classes.add(source_class_name)
            feature_emitted = False
            for component in components:
                corners = _fit_inbounds_obb_corners(
                    component, x0_win, y0_win, x1_win, y1_win, min_area_px=min_area_px
                )
                if corners is None or len(corners) != 4:
                    window_skipped_partial += 1
                    partial_issue_in_tile = True
                    partial_clip_polys.append(component)
                    continue
                normalized = []
                for px, py in corners:
                    nx = (px - window.x_off) / window.tile_width
                    ny = (py - window.y_off) / window.tile_height
                    if not (-eps <= nx <= 1.0 + eps and -eps <= ny <= 1.0 + eps):
                        normalized = []
                        break
                    normalized.extend((f"{min(1.0, max(0.0, nx)):.6f}", f"{min(1.0, max(0.0, ny)):.6f}"))
                if len(normalized) != 8:
                    window_skipped_partial += 1
                    partial_issue_in_tile = True
                    partial_clip_polys.append(component)
                    continue
                lines.append(f"{class_index} " + " ".join(normalized))
                feature_ids.append(feature_id)
                emitted_tile_polys.append(Polygon(corners))
                feature_emitted = True
                tile_source_classes.add(source_class_name)
                tile_training_classes.add(names[class_index])
                defect_fragments.append({
                    "parent_defect_id": feature_id,
                    "source_class_name": source_class_name,
                    "training_class_name": names[class_index],
                    "fragment_index": len(defect_fragments),
                    "clipped_at_tile_seam": feature_id in tile_clipped_feature_ids,
                    "polygon_tile_norm": [float(value) for value in normalized],
                })
            if feature_emitted:
                covered_indices.append(index)

        auto_mask = mask_partial_with_nodata or bool(tile_source_classes & _TILE_SPANNING_ISSUE_CLASSES)
        if partial_issue_in_tile and lines and auto_mask and partial_clip_polys:
            can_mask_all = True
            computed_masks: list[tuple[int, int, int, int]] = []
            for p_poly in partial_clip_polys:
                if any(
                    ep.intersects(p_poly) and float(ep.intersection(p_poly).area) > 1.0
                    for ep in emitted_tile_polys
                ):
                    can_mask_all = False
                    break
                pbx0, pby0, pbx1, pby1 = p_poly.bounds
                mx0 = max(0, int(math.floor(pbx0 - window.x_off)) - 2)
                my0 = max(0, int(math.floor(pby0 - window.y_off)) - 2)
                mx1 = min(window.width, int(math.ceil(pbx1 - window.x_off)) + 2)
                my1 = min(window.height, int(math.ceil(pby1 - window.y_off)) + 2)
                if mx1 > mx0 and my1 > my0:
                    computed_masks.append((mx0, my0, mx1, my1))
            if can_mask_all:
                nodata_mask_boxes = computed_masks
                partial_issue_in_tile = False

        return {
            "window": window,
            "lines": lines,
            "feature_ids": feature_ids,
            "covered_indices": covered_indices,
            "nodata_mask_boxes": nodata_mask_boxes,
            "tile_source_classes": tile_source_classes,
            "tile_training_classes": tile_training_classes,
            "defect_fragments": defect_fragments,
            "partial_issue_in_tile": partial_issue_in_tile,
            "skipped_partial": window_skipped_partial,
            "tile_clipped_labels": tile_clipped_labels,
            "tile_clipped_feature_ids": tile_clipped_feature_ids,
            "tile_clipped_source_classes": tile_clipped_source_classes,
        }

    prepared_tiles: list[dict[str, Any]] = []
    covered_issue_indices: set[int] = set()
    skipped_partial_tile_labels = 0
    partial_tile_ids: set[str] = set()
    try:
        for window_index, window in enumerate(windows):
            if cancel_check is not None and window_index % 32 == 0:
                cancel_check()
            if progress_callback is not None and window_index % 128 == 0:
                progress_callback("preflight", window_index, len(windows))
            evaluated = _evaluate_window_labels(window)
            if evaluated is None:
                continue
            skipped_partial_tile_labels += evaluated["skipped_partial"]
            if evaluated["partial_issue_in_tile"]:
                partial_tile_ids.add(window.tile_id)
                continue
            if not evaluated["lines"]:
                continue
            covered_issue_indices.update(evaluated["covered_indices"])
            prepared_tiles.append(evaluated)

        eps_bounds = 1e-7
        existing_offsets = {(w.x_off, w.y_off) for w in (t["window"] for t in prepared_tiles)}
        rec_seq = 0
        for idx_int, (_, _, source_class_name, _, polygon) in enumerate(feature_polygons):
            if idx_int in covered_issue_indices or polygon.area < min_area_px:
                continue
            min_x, min_y, max_x, max_y = polygon.bounds
            is_spanning = source_class_name in _TILE_SPANNING_ISSUE_CLASSES
            if not is_spanning:
                if min_x < -eps_bounds or min_y < -eps_bounds or max_x > width + eps_bounds or max_y > height + eps_bounds:
                    continue
                if (max_x - min_x) > tile_width or (max_y - min_y) > tile_height:
                    continue
                centers = [((min_x + max_x) / 2.0, (min_y + max_y) / 2.0)]
            else:
                cl_min_x = max(0.0, float(min_x))
                cl_min_y = max(0.0, float(min_y))
                cl_max_x = min(float(width), float(max_x))
                cl_max_y = min(float(height), float(max_y))
                if cl_max_x <= cl_min_x or cl_max_y <= cl_min_y:
                    continue
                span_w = cl_max_x - cl_min_x
                span_h = cl_max_y - cl_min_y
                stride_x = max(64.0, tile_width * 0.8)
                stride_y = max(64.0, tile_height * 0.8)
                nx_steps = max(1, int(math.ceil(span_w / stride_x)))
                ny_steps = max(1, int(math.ceil(span_h / stride_y)))
                centers = []
                for ix in range(nx_steps):
                    cx_s = cl_min_x + (ix + 0.5) * (span_w / nx_steps)
                    for iy in range(ny_steps):
                        cy_s = cl_min_y + (iy + 0.5) * (span_h / ny_steps)
                        centers.append((cx_s, cy_s))

            for cx, cy in centers:
                x_off = int(round(max(0.0, min(float(max(0, width - tile_width)), cx - tile_width / 2.0))))
                y_off = int(round(max(0.0, min(float(max(0, height - tile_height)), cy - tile_height / 2.0))))
                if (x_off, y_off) in existing_offsets:
                    continue
                w_win = min(tile_width, width - x_off)
                h_win = min(tile_height, height - y_off)
                if w_win < 1 or h_win < 1:
                    continue
                rec_window = TileWindow(
                    tile_id=f"c{idx_int:04d}_{rec_seq:03d}",
                    x_off=x_off,
                    y_off=y_off,
                    width=w_win,
                    height=h_win,
                    tile_width=tile_width,
                    tile_height=tile_height,
                    pad_right=max(0, tile_width - w_win),
                    pad_bottom=max(0, tile_height - h_win),
                    source_width=width,
                    source_height=height,
                )
                rec_seq += 1
                rec_eval = _evaluate_window_labels(rec_window, mask_partial_with_nodata=True)
                if (
                    rec_eval is not None
                    and not rec_eval["partial_issue_in_tile"]
                    and rec_eval["lines"]
                    and idx_int in rec_eval["covered_indices"]
                ):
                    existing_offsets.add((x_off, y_off))
                    windows.append(rec_window)
                    skipped_partial_tile_labels += rec_eval["skipped_partial"]
                    covered_issue_indices.update(rec_eval["covered_indices"])
                    prepared_tiles.append(rec_eval)

        candidate_tile_count = len(prepared_tiles)
        estimated_tile_bytes = (tile_width * tile_height * 3 + 65536) * candidate_tile_count
        estimated_metadata_bytes = 10 * 1024 * 1024
        estimated_output_bytes = estimated_tile_bytes + estimated_metadata_bytes
        try:
            from .storage_guard import require_disk_space

            raw_reserve = os.environ.get("SOLARPV_MAKE_DATASET_DISK_RESERVE_BYTES", str(512 * 1024 * 1024))
            try:
                reserve_bytes = max(0, int(raw_reserve))
            except (TypeError, ValueError):
                reserve_bytes = 512 * 1024 * 1024
            disk_report = require_disk_space(
                out_dir, required_bytes=estimated_output_bytes, reserve_bytes=reserve_bytes,
                purpose="Make Dataset raster tile generation",
            )
        except OSError as exc:
            raise DatasetBuildError(str(exc)) from exc

        stem = re.sub(r"[^A-Za-z0-9._-]+", "_", tif_path.stem) or "orthomosaic"
        dataset_dir = out_dir / f"{stem}_dataset"
        if dataset_dir.exists():
            raise FileExistsError(f"Output folder already exists: {dataset_dir}. Choose another folder or remove it first.")
        images_dir, labels_dir = dataset_dir / "images", dataset_dir / "labels"
        images_dir.mkdir(parents=True)
        labels_dir.mkdir(parents=True)

        mapping = [
            {"model_index": int(item["model_index"]), "class_id": int(item["class_id"]), "name": item["name"],
             "display_name": item["display_name"], "color": item["color"], "group": item["group"]}
            for item in taxonomy_classes
        ]
        tile_records: list[dict[str, Any]] = []
        saved_tiles = saved_labels = negative_tiles = 0
        clipped_partial_tile_labels = 0
        assigned_feature_ids: set[str] = set()
        all_feature_ids = {item[3] for item in feature_polygons}

        effective_contrast_method = resolve_contrast_method(
            thermal_contrast_method,
            legacy_enabled=thermal_contrast_normalization,
        )
        if not info.sha256:
            hash_pool = ThreadPoolExecutor(max_workers=1)
            sha256_future = hash_pool.submit(sha256_file, tif_path)
        normalized_orthomosaic_rgb = None
        dense_coverage = (
            bool(thermal_contrast_tables_only)
            or (len(prepared_tiles) * tile_width * tile_height) >= 0.45 * max(1, width * height)
        )
        with _open_asset_window_reader(tif_path, info) as (read_window, value_range):
            if effective_contrast_method != "none" and info.kind == "raster" and dense_coverage and (width * height) <= 120_000_000:
                full_raw, full_valid = read_window(0, 0, width, height)
                full_rgb = _to_rgb_uint8(full_raw, full_valid, value_range=value_range, channel_first=True)
                del full_raw
                normalized_orthomosaic_rgb = apply_thermal_contrast_normalization(
                    full_rgb,
                    full_valid,
                    method=effective_contrast_method,
                    tables_only=thermal_contrast_tables_only,
                )
                del full_valid, full_rgb

            read_lock = threading.Lock()
            progress_lock = threading.Lock()
            completed_tiles = 0
            total_prepared = max(1, len(prepared_tiles))
            crs_value = info.crs_wkt or info.crs

            def _write_single_tile(item: dict[str, Any]) -> dict[str, Any]:
                nonlocal completed_tiles
                if cancel_check is not None:
                    cancel_check()
                win: TileWindow = item["window"]
                if normalized_orthomosaic_rgb is not None:
                    tile_rgb = normalized_orthomosaic_rgb[
                        win.y_off : win.y_off + win.height,
                        win.x_off : win.x_off + win.width,
                    ].copy()
                else:
                    with read_lock:
                        raw, valid = read_window(win.x_off, win.y_off, win.width, win.height)
                    tile_rgb = _to_rgb_uint8(raw, valid, value_range=value_range, channel_first=(info.kind == "raster"))
                    if effective_contrast_method != "none":
                        tile_rgb = apply_thermal_contrast_normalization(
                            tile_rgb,
                            valid,
                            method=effective_contrast_method,
                            tables_only=thermal_contrast_tables_only,
                        )
                mask_boxes = item.get("nodata_mask_boxes") or ()
                if mask_boxes:
                    tile_rgb = tile_rgb.copy()
                    for mx0, my0, mx1, my1 in mask_boxes:
                        tile_rgb[my0:my1, mx0:mx1] = 0
                rgb = _pad_tile(tile_rgb, win)
                image_name = f"{stem}_{win.tile_id}.png"
                image_path = images_dir / image_name
                Image.fromarray(rgb).save(image_path, format="PNG", compress_level=1)
                georef = write_png_georeference(image_path, source_transform, crs_value, win.x_off, win.y_off)
                label_path = labels_dir / f"{stem}_{win.tile_id}.txt"
                label_path.write_text("\n".join(item["lines"]) + "\n", encoding="utf-8")
                if progress_callback is not None:
                    with progress_lock:
                        completed_tiles += 1
                        if completed_tiles == total_prepared or completed_tiles % 16 == 0:
                            progress_callback("generating", completed_tiles, total_prepared)
                return {
                    "tile_id": win.tile_id, "image": f"images/{image_name}", "label": f"labels/{label_path.name}",
                    "x_off": win.x_off, "y_off": win.y_off,
                    "valid_width": win.width, "valid_height": win.height,
                    "output_width": win.tile_width, "output_height": win.tile_height,
                    "labels": len(item["lines"]), "feature_ids": item["feature_ids"],
                    "defect_fragments": item["defect_fragments"],
                    "source_classes": sorted(item["tile_source_classes"]),
                    "training_classes": sorted(item["tile_training_classes"]),
                    "clipped_partial_feature_ids": sorted(item["tile_clipped_feature_ids"]),
                    "clipped_partial_source_classes": sorted(item["tile_clipped_source_classes"]),
                    "georeference": georef,
                }

            if len(prepared_tiles) <= 1 or tile_workers <= 1:
                tile_records = [_write_single_tile(item) for item in prepared_tiles]
            else:
                with ThreadPoolExecutor(max_workers=min(tile_workers, len(prepared_tiles))) as pool:
                    tile_records = list(pool.map(_write_single_tile, prepared_tiles))

            for item in prepared_tiles:
                saved_tiles += 1
                saved_labels += len(item["lines"])
                clipped_partial_tile_labels += item["tile_clipped_labels"]
                assigned_feature_ids.update(item["feature_ids"])
        orthomosaic_sha256 = info.sha256 or (sha256_future.result() if sha256_future is not None else "")
    finally:
        if hash_pool is not None:
            hash_pool.shutdown(wait=True)

    if saved_tiles == 0:
        raise DatasetBuildError(
            "No usable training tiles were produced. The issue polygons may be too small, outside the raster, "
            "or clipped by every candidate tile. Increase overlap, choose a different tile profile, or review "
            "the GeoJSON CRS and issue geometry. "
            f"Tiles considered: {len(windows)}; tiles blocked by partial issues: {len(partial_tile_ids)}; "
            f"features without a complete tile: {len(all_feature_ids - assigned_feature_ids)}."
        )

    logical_defect_groups = build_parent_defect_groups(tile_records)
    yaml_names = "\n".join(f"  {item['model_index']}: {json.dumps(item['name'], ensure_ascii=False)}" for item in mapping)
    data_yaml_path = dataset_dir / "data.yaml"
    # Compute source GSD before writing the YAML once.
    from . import __version__ as _app_version
    from .gsd import estimate_gsd_from_transform

    gsd = estimate_gsd_from_transform(source_transform, raster_crs, width, height)
    data_yaml_path.write_text(
        f"# Generated by HelioRise — Solar PV Thermography Workstation v{_app_version}. All 41 configured QC classes are retained.\n"
        "# Training/validation are prepared by the Train workspace; do not use this single-folder YAML directly for final metrics.\n"
        f"path: {json.dumps(dataset_dir.resolve().as_posix(), ensure_ascii=False)}\n"
        f"module_type: {json.dumps(module_type)}\n"
        f"known_absent_classes: {json.dumps(sorted(excluded_class_names))}\n"
        f"remapped_absent_classes: {json.dumps(sorted(hotspot_source_classes - set(excluded_class_names)) if effective_remap else [])}\n"
        f"train: images\nval: images\nnc: {len(mapping)}\nnames:\n{yaml_names}\n"
        f"solar_pv_gsd: {json.dumps(gsd, allow_nan=False)}\n",
        encoding="utf-8",
    )
    # Preserve the native CRS WKT captured from this specific orthomosaic.
    raster_wkt = info.crs_wkt

    manifest = {
        "schema_version": "2.1.0",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "make_dataset_tab",
        "orthomosaic_path": str(tif_path.resolve()), "orthomosaic_sha256": orthomosaic_sha256,
        "orthomosaic_size_px": [width, height],
        "orthomosaic_crs": info.crs, "orthomosaic_crs_wkt": raster_wkt,
        "orthomosaic_transform": list(info.transform),
        "orthomosaic_gsd": gsd,
        "source_pixels_resampled": False,
        "issue_geojson_path": str(geojson_path.resolve()),
        "issue_geojson_crs": input_crs.to_string(),
        "geometry_processing_crs": raster_crs.to_string(),
        "tile_width": tile_width, "tile_height": tile_height, "overlap": overlap,
        "disk_space_preflight": {
            "path": disk_report.path, "free_bytes": disk_report.free_bytes,
            "estimated_required_bytes": disk_report.required_bytes,
            "safety_reserve_bytes": disk_report.reserve_bytes,
            "candidate_tile_count": candidate_tile_count,
            "estimated_rgb_png_bytes": estimated_tile_bytes,
            "metadata_overhead_bytes": estimated_metadata_bytes,
        },
        "min_area_px": min_area_px, "include_background_tiles": False,
        "taxonomy_name": taxonomy["name"], "taxonomy_schema_version": taxonomy["schema_version"],
        "taxonomy_hash": taxonomy["hash"], "num_classes": len(mapping),
        "module_type": module_type,
        "module_type_inferred_warning": inferred_module_warning,
        "known_absent_classes": sorted(excluded_class_names),
        "classes_used": [{"class_name": item["name"], "class_display_name": item["display_name"],
                          "class_id": int(item["class_id"])}
                         for item in taxonomy_classes if item["name"] in classes_used],
        "source_classes_used": [{"class_name": item["name"], "class_display_name": item["display_name"],
                                  "class_id": int(item["class_id"])}
                                 for item in taxonomy_classes if item["name"] in source_classes_used],
        "hotspot_remap": {
            "enabled": bool(effective_remap),
            "target_class": str(remap_target_class) if effective_remap else None,
            "source_classes": sorted(hotspot_source_classes) if effective_remap else [],
            "coldspot_excluded": True,
            "potential_induced_degradation_excluded": True,
            "feature_mapping": feature_class_mappings,
        },
        "input_geojson_features": len(features),
        "valid_polygon_features": len(all_feature_ids),
        "tiles_considered": len(windows),
        "tiles_written": saved_tiles,
        "tiles_omitted_due_to_partial_issues": len(partial_tile_ids),
        "partial_tile_ids": sorted(partial_tile_ids),
        "clipped_partial_tile_labels": clipped_partial_tile_labels,
        "tile_spanning_issue_classes_clipped_at_internal_seams": sorted(_TILE_SPANNING_ISSUE_CLASSES),
        "partial_issue_policy": (
            "Tracker Malfunction, String Hot, String Short Circuit and Table Disorientation "
            "geometries are clipped to internal tile boundaries and labelled per tile. These "
            "classes do not cause a tile to be omitted merely because the issue crosses a tile "
            "seam. Source-orthomosaic-edge truncation and partial fragments of other classes "
            "continue to block the affected tile to avoid unlabelled defects."
        ),
        "features_without_any_complete_tile": sorted(all_feature_ids - assigned_feature_ids),
        "features_with_complete_tile": sorted(assigned_feature_ids),
        "positive_label_instances": saved_labels,
        "logical_defect_groups": logical_defect_groups,
        "logical_defect_group_policy": (
            "All tile fragments derived from one source GeoJSON feature retain the same parent_defect_id "
            "in export_manifest.json. Standard YOLO OBB learns per-tile geometry, not cross-image identity; "
            "inference reconstructs configured string/tracker/table seam groups after tile NMS."
        ),
        "negative_tiles_written": negative_tiles, "tiles": tile_records,
        "skipped_invalid_features": skipped_invalid,
        "skipped_non_polygon_features": skipped_non_polygon,
        "skipped_partial_tile_labels": skipped_partial_tile_labels,
        "adjacent_feature_policy": "Independent GeoJSON features are not unioned; neighbouring defects preserve their own class index and OBB row.",
        "crs_policy": "Issue coordinates are transformed to orthomosaic native CRS before pixel mapping. PNG tiles preserve the source CRS and per-tile affine transform through .pgw, .prj and GDAL PAM .aux.xml sidecars.",
        "gsd_policy": "Source GSD is recorded in metres per pixel where CRS units permit; imagery is never resampled or normalized to a common GSD.",
        "tile_rgb_conversion": "Shared inference asset-wide display range; embedded single-band palettes are expanded to RGB; source pixels are not resampled.",
        "tile_display_value_range": list(value_range) if value_range is not None else None,
        "thermal_contrast_profile": active_profile_name(),
        "thermal_contrast_normalization": effective_contrast_method != "none",
        "thermal_contrast_method": effective_contrast_method,
        "thermal_contrast_tables_only": bool(thermal_contrast_tables_only),
        "thermal_contrast_policy": "shared valid-sample profile used by inference raster preprocessing; source radiometry is never modified",
    }
    (dataset_dir / "export_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "dataset_dir": str(dataset_dir.resolve()), "data_yaml": str(data_yaml_path.resolve()),
        "input_geojson_features": len(features),
        "valid_polygon_features": len(all_feature_ids),
        "tiles_considered": len(windows),
        "tiles_written": saved_tiles,
        "tiles_omitted_due_to_partial_issues": len(partial_tile_ids),
        "features_without_any_complete_tile": sorted(all_feature_ids - assigned_feature_ids),
        "features_with_complete_tile": sorted(assigned_feature_ids),
        "label_instances_written": saved_labels,
        "negative_tiles_written": negative_tiles, "classes": [item["display_name"] for item in taxonomy_classes],
        "classes_used": [item["name"] for item in taxonomy_classes if item["name"] in classes_used],
        "source_classes_used": [item["name"] for item in taxonomy_classes if item["name"] in source_classes_used],
        "hotspot_remap_enabled": bool(effective_remap),
        "thermal_contrast_normalization": effective_contrast_method != "none",
        "thermal_contrast_method": effective_contrast_method,
        "thermal_contrast_tables_only": bool(thermal_contrast_tables_only),
        "module_type": module_type,
        "known_absent_classes": sorted(excluded_class_names),
        "orthomosaic_gsd": gsd,
        "manifest_path": str((dataset_dir / "export_manifest.json").resolve()),
        "disk_space_preflight": manifest["disk_space_preflight"],
        "taxonomy_hash": taxonomy["hash"], "num_classes": len(mapping),
        "orthomosaic_crs": raster_crs.to_string(), "issue_geojson_crs": input_crs.to_string(),
        "skipped_invalid_features": skipped_invalid,
        "skipped_non_polygon_features": skipped_non_polygon,
        "skipped_partial_tile_labels": skipped_partial_tile_labels,
        "clipped_partial_tile_labels": clipped_partial_tile_labels,
    }

def _validate_staged_dataset(dataset_dir: Path, result: dict[str, Any], *,
                             cancel_check: Callable[[], None] | None = None,
                             progress_callback: Callable[[str, int, int], None] | None = None) -> dict[str, Any]:
    """Validate the generated YOLO-OBB package before its final folder is published.

    This is a production build gate, not a test-suite invocation. It checks the
    exact files and labels generated by Make Dataset so partially written or
    misconfigured folders are never promoted to a user-visible dataset.
    """
    import yaml
    from PIL import Image
    from .config import canonical_class_taxonomy

    root = dataset_dir.resolve(strict=True)
    yaml_path = root / "data.yaml"
    manifest_path = root / "export_manifest.json"
    if not is_regular_nonsymlink_file(yaml_path):
        raise DatasetBuildError("Make Dataset did not produce a safe data.yaml file.")
    if not is_regular_nonsymlink_file(manifest_path):
        raise DatasetBuildError("Make Dataset did not produce its export manifest.")
    try:
        config = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise DatasetBuildError(f"Generated dataset metadata is invalid: {exc}") from exc
    if not isinstance(config, dict) or not isinstance(manifest, dict):
        raise DatasetBuildError("Generated dataset YAML/manifest has an invalid structure.")

    taxonomy = canonical_class_taxonomy()
    expected_names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: int(item["model_index"]))]
    configured_names = config.get("names")
    if isinstance(configured_names, dict):
        try:
            configured_names = [configured_names[index] for index in sorted(configured_names, key=lambda key: int(key))]
        except (KeyError, TypeError, ValueError) as exc:
            raise DatasetBuildError("Generated data.yaml class names are not indexed consecutively from zero.") from exc
    if int(config.get("nc", -1)) != len(expected_names) or configured_names != expected_names:
        raise DatasetBuildError("Generated data.yaml does not match the canonical 41-class taxonomy and order.")
    if str(config.get("train")) != "images" or str(config.get("val")) != "images":
        raise DatasetBuildError("Generated data.yaml must point train and val to the staged images folder.")
    try:
        module_type = normalize_module_type(config.get("module_type"), allow_mixed=False)
    except ValueError as exc:
        raise DatasetBuildError(f"Generated data.yaml has invalid module_type metadata: {exc}") from exc
    if manifest.get("module_type") != module_type:
        raise DatasetBuildError("Generated data.yaml and export_manifest.json module technology do not match.")
    expected_absent = sorted(MODULE_TYPE_EXCLUDED_CLASS_NAMES[module_type])
    if sorted(config.get("known_absent_classes") or []) != expected_absent:
        raise DatasetBuildError("Generated data.yaml has an invalid module-specific known_absent_classes mask.")
    yaml_root = Path(str(config.get("path") or "")).expanduser()
    if not yaml_root.is_absolute() or yaml_root.resolve() != root:
        raise DatasetBuildError("Generated data.yaml root does not resolve to the staged dataset directory.")

    tiles = manifest.get("tiles")
    if not isinstance(tiles, list) or len(tiles) != int(result.get("tiles_written", -1)):
        raise DatasetBuildError("Export manifest tile count does not match the generated build summary.")
    tile_ids: set[str] = set()
    for tile in tiles:
        if not isinstance(tile, dict):
            raise DatasetBuildError("Export manifest contains an invalid tile record.")
        tile_id = str(tile.get("tile_id") or "")
        if not tile_id or tile_id in tile_ids:
            raise DatasetBuildError("Export manifest contains a missing or duplicate tile ID.")
        tile_ids.add(tile_id)

    val_lock = threading.Lock()
    validated_count = 0
    num_expected_classes = len(expected_names)

    def _validate_one_tile(tile: dict[str, Any]) -> int:
        nonlocal validated_count
        if cancel_check is not None:
            cancel_check()
        tile_id = str(tile.get("tile_id") or "")
        resolved_paths: dict[str, Path] = {}
        for field in ("image", "label"):
            relative = Path(str(tile.get(field) or ""))
            if relative.is_absolute() or not relative.parts or any(part in {"..", ""} for part in relative.parts):
                raise DatasetBuildError(f"Tile {tile_id} has an unsafe {field} path.")
            candidate = root.joinpath(relative)
            if is_link_or_reparse_point(candidate):
                raise DatasetBuildError(f"Tile {tile_id} {field} path must not be a symbolic link.")
            try:
                reject_linked_path_components(root, candidate, label="Generated dataset file")
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(root)
            except (OSError, ValueError, RuntimeError) as exc:
                raise DatasetBuildError(f"Tile {tile_id} {field} file is missing or escapes the dataset folder.") from exc
            if not resolved.is_file():
                raise DatasetBuildError(f"Tile {tile_id} {field} path is not a regular file.")
            resolved_paths[field] = resolved

        expected_width = int(tile.get("output_width") or 0)
        expected_height = int(tile.get("output_height") or 0)
        if expected_width < 1 or expected_height < 1:
            raise DatasetBuildError(f"Tile {tile_id} has invalid expected output dimensions.")
        try:
            with Image.open(resolved_paths["image"]) as image:
                if image.size != (expected_width, expected_height):
                    raise DatasetBuildError(
                        f"Tile {tile_id} image size {image.size} does not match expected "
                        f"{expected_width}×{expected_height}."
                    )
                if image.format != "PNG":
                    raise DatasetBuildError(f"Tile {tile_id} is not a PNG training image.")
                image.verify()
        except DatasetBuildError:
            raise
        except Exception as exc:
            raise DatasetBuildError(f"Tile {tile_id} image cannot be decoded: {exc}") from exc

        try:
            label_lines = [line.strip() for line in resolved_paths["label"].read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        except (OSError, UnicodeDecodeError) as exc:
            raise DatasetBuildError(f"Tile {tile_id} label file cannot be read: {exc}") from exc
        if not label_lines:
            raise DatasetBuildError(f"Positive tile {tile_id} has an empty OBB label file.")
        if len(label_lines) != int(tile.get("labels", -1)):
            raise DatasetBuildError(f"Tile {tile_id} label count does not match its manifest.")
        for line_number, line in enumerate(label_lines, 1):
            values = line.split()
            if len(values) != 9:
                raise DatasetBuildError(f"Tile {tile_id} label line {line_number} must contain class + 8 OBB coordinates.")
            try:
                class_index = int(values[0])
                coordinates = [float(value) for value in values[1:]]
            except ValueError as exc:
                raise DatasetBuildError(f"Tile {tile_id} label line {line_number} is not numeric.") from exc
            if not 0 <= class_index < num_expected_classes:
                raise DatasetBuildError(f"Tile {tile_id} label line {line_number} uses class index {class_index} outside 0–40.")
            if not all(math.isfinite(value) and 0.0 <= value <= 1.0 for value in coordinates):
                raise DatasetBuildError(f"Tile {tile_id} label line {line_number} contains non-finite or non-normalized coordinates.")
        if progress_callback is not None:
            with val_lock:
                validated_count += 1
                if validated_count == len(tiles) or validated_count % 32 == 0:
                    progress_callback("validating", validated_count, len(tiles))
        return len(label_lines)

    val_workers = max(1, min(len(tiles), min(8, max(2, os.cpu_count() or 4))))
    if val_workers <= 1:
        total_labels = sum(_validate_one_tile(t) for t in tiles)
    else:
        with ThreadPoolExecutor(max_workers=val_workers) as pool:
            total_labels = sum(pool.map(_validate_one_tile, tiles))

    if total_labels != int(result.get("label_instances_written", -1)):
        raise DatasetBuildError("Generated OBB label total does not match the build summary.")
    if total_labels != int(manifest.get("positive_label_instances", -1)):
        raise DatasetBuildError("Generated OBB label total does not match export_manifest.json.")

    validation = {
        "passed": True,
        "scope": "pre-promotion structural validation; no model training or tests executed",
        "validated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tile_count": len(tiles),
        "label_instance_count": total_labels,
        "class_count": len(expected_names),
        "image_files_decoded": len(tiles),
        "label_files_parsed": len(tiles),
    }
    manifest["post_build_validation"] = validation
    temporary_manifest = manifest_path.with_suffix(".json.tmp")
    temporary_manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temporary_manifest.replace(manifest_path)
    return validation


def build_dataset_from_geojson(
    tif_path: str | Path,
    geojson_path: str | Path,
    out_dir: str | Path,
    *,
    tile_width: int = 1024,
    tile_height: int = 1024,
    overlap: float = 0.2,
    min_area_px: float = 4.0,
    geojson_crs: str | None = None,
    include_background_tiles: bool = False,
    map_selected_classes_to_hotspot: bool = True,
    thermal_contrast_normalization: bool = False,
    thermal_contrast_method: str = "none",
    thermal_contrast_tables_only: bool = False,
    dataset_name: str | None = None,
    module_type: str = "other",
    grayscale_mirror_parent: str | Path | None = None,
    cancel_check: Callable[[], None] | None = None,
    progress_callback: Callable[[str, int, int], None] | None = None,
    max_workers: int | None = None,
) -> dict[str, Any]:
    """Build a dataset transactionally; no partial final folder is left after failure."""
    import yaml

    raw_tif = Path(tif_path).expanduser()
    raw_geojson = Path(geojson_path).expanduser()
    raw_output = Path(out_dir).expanduser()
    if any(is_link_or_reparse_point(path) for path in (raw_tif, raw_geojson, raw_output)):
        raise DatasetBuildError("Make Data inputs and output cannot be symbolic links or junctions")
    tif = raw_tif.resolve()
    output_parent = raw_output.resolve()
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", tif.stem) or "orthomosaic"
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(dataset_name or f"{stem}_dataset")).strip("._-")
    if not safe_name or safe_name in {".", ".."}:
        raise DatasetBuildError("Dataset output name is empty or unsafe")
    final_dir = output_parent / safe_name
    output_parent.mkdir(parents=True, exist_ok=True)
    if final_dir.exists() or is_link_or_reparse_point(final_dir):
        raise FileExistsError(
            f"Output folder already exists: {final_dir}. Choose another folder or remove it first."
        )

    # A unique staging parent is on the same filesystem so folder promotion is atomic.
    staging_parent = output_parent / f".{final_dir.name}.{uuid4().hex}.building"
    # Reserve the output name across cooperating processes before building.
    from filelock import FileLock, Timeout
    # OS-backed locks release on process exit; retain the lock file to avoid inode races.
    lock_path = output_parent / f".{final_dir.name}.publish.lock"
    if is_link_or_reparse_point(lock_path):
        raise DatasetBuildError("Dataset publication lock cannot be a link")
    reservation = FileLock(str(lock_path))
    staging_parent.mkdir(mode=0o700, parents=False, exist_ok=False)
    promoted = False
    reserved = False
    try:
        try:
            reservation.acquire(timeout=0)
        except Timeout as exc:
            raise DatasetBuildError(f"Dataset output is reserved by another build: {final_dir}") from exc
        reserved = True
        if final_dir.exists() or is_link_or_reparse_point(final_dir):
            raise FileExistsError(f"Output folder already exists: {final_dir}")
        result = _build_dataset_from_geojson_impl(
            tif, geojson_path, staging_parent,
            tile_width=tile_width, tile_height=tile_height, overlap=overlap,
            min_area_px=min_area_px, geojson_crs=geojson_crs,
            include_background_tiles=include_background_tiles,
            map_selected_classes_to_hotspot=map_selected_classes_to_hotspot,
            thermal_contrast_normalization=thermal_contrast_normalization,
            thermal_contrast_method=thermal_contrast_method,
            thermal_contrast_tables_only=thermal_contrast_tables_only,
            module_type=module_type,
            cancel_check=cancel_check,
            progress_callback=progress_callback,
            max_workers=max_workers,
        )
        staged_dir = Path(result["dataset_dir"]).resolve()
        if not staged_dir.is_dir():
            raise DatasetBuildError("Dataset builder finished without producing its staging directory")
        # Do not publish the dataset until every tile, OBB label, class index and
        # generated path has been validated against the authoritative manifest.
        result["post_build_validation"] = _validate_staged_dataset(
            staged_dir, result, cancel_check=cancel_check, progress_callback=progress_callback,
        )
        # Prepare the final YAML while the dataset is still private.
        yaml_path = staged_dir / "data.yaml"
        yaml_text = yaml_path.read_text(encoding="utf-8")
        old_root = json.dumps(staged_dir.as_posix(), ensure_ascii=False)
        new_root = json.dumps(final_dir.as_posix(), ensure_ascii=False)
        yaml_text = yaml_text.replace(f"path: {old_root}\n", f"path: {new_root}\n", 1)
        temporary_yaml = yaml_path.with_suffix(".yaml.tmp")
        with temporary_yaml.open("x", encoding="utf-8") as stream:
            stream.write(yaml_text)
        temporary_yaml.replace(yaml_path)
        try:
            promoted_config = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise DatasetBuildError(f"Promoted data.yaml could not be re-read: {exc}") from exc
        if Path(str((promoted_config or {}).get("path") or "")).resolve() != final_dir.resolve():
            raise DatasetBuildError("Promoted data.yaml does not reference the final dataset folder.")

        if cancel_check is not None:
            cancel_check()  # Never publish a cancelled staging directory.
        if final_dir.exists() or is_link_or_reparse_point(final_dir):
            raise FileExistsError(f"Output folder appeared during the build: {final_dir}")
        staged_dir.replace(final_dir)
        promoted = True
        result["dataset_dir"] = str(final_dir)
        result["data_yaml"] = str((final_dir / "data.yaml").resolve())
        result["manifest_path"] = str((final_dir / "export_manifest.json").resolve())
        if grayscale_mirror_parent is not None:
            from .grayscale_dataset import create_grayscale_dataset_mirror
            mirror_result = create_grayscale_dataset_mirror(final_dir, grayscale_mirror_parent)
            result["grayscale_mirror"] = mirror_result
            result["grayscale_dataset_dir"] = mirror_result["dataset_dir"]
        return result
    except Exception:
        if promoted:
            shutil.rmtree(final_dir, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(staging_parent, ignore_errors=True)
        if reserved:
            try:
                reservation.release()
            except OSError:
                # Cleanup failure must not mask the build error or invalidate a published dataset.
                logging.getLogger(__name__).warning(
                    "Could not remove dataset output reservation %s", reservation, exc_info=True
                )


# GeoTIFF and JSON files are paired only within the same source folder. JSON metadata
# files are ignored unless they contain a GeoJSON-like FeatureCollection.
_RASTER_SUFFIXES = {".tif", ".tiff", ".btf"}
_JSON_SUFFIXES = {".json", ".geojson"}
_MAX_DISCOVERY_GEOJSON_BYTES = 256 * 1024 * 1024


def _normalised_pair_stem(path: Path) -> str:
    """Normalise common export suffixes so orthomosaic/issue files can be paired."""
    stem = path.stem.casefold()
    stem = re.sub(r"(?:[_ .-](?:issues?|annotations?|labels?|geojson|features?))+$", "", stem)
    return re.sub(r"[^a-z0-9]+", "", stem)


def _block_stem(path: Path) -> str:
    # Survey exports may name a block M25-B25.tif and its labels M25-actual issues.json.
    stem = path.stem.casefold()
    match = re.fullmatch(r"m(\d+)(?:[-_ .]+(?:b\1|actual[-_ .]+issues?))?", stem)
    return "m" + match[1] if match else _normalised_pair_stem(path)


def _match_issue_files(tifs: list[Path], labels: list[Path]) -> dict[Path, Path]:
    """Pair only unique candidates in both directions, strongest key first."""
    matched: dict[Path, Path] = {}
    used: set[Path] = set()
    for key in (lambda p: p.stem.casefold(), _normalised_pair_stem, _block_stem):
        images: dict[str, list[Path]] = {}
        refs: dict[str, list[Path]] = {}
        for p in tifs:
            if p not in matched:
                images.setdefault(key(p), []).append(p)
        for p in labels:
            if p not in used:
                refs.setdefault(key(p), []).append(p)
        for name, group in images.items():
            candidates = refs.get(name, [])
            if name and len(group) == len(candidates) == 1:
                matched[group[0]] = candidates[0]
                used.add(candidates[0])
    return matched


def _is_issue_geojson(path: Path) -> bool:
    """Return True only for regular FeatureCollection JSON/GeoJSON files accepted by _load_geojson."""
    if not is_regular_nonsymlink_file(path):
        return False
    try:
        st_size = int(path.stat().st_size)
        if st_size <= 2 or st_size > _MAX_DISCOVERY_GEOJSON_BYTES:
            return False
        with path.open("rb") as stream:
            head = stream.read(256).lstrip(b"\xef\xbb\xbf \t\r\n")
        if not head or head[0:1] != b"{":
            return False
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    features = data.get("features")
    if isinstance(features, list):
        geo_type = str(data.get("type") or "FeatureCollection").casefold()
        return geo_type in {"featurecollection", "geojson"}
    return False


def _explicit_folder_technology(name: str) -> str | None:
    """Return canonical technology when a folder name explicitly declares one."""
    try:
        tech = normalize_module_type(name, allow_mixed=True)
    except ValueError:
        return None
    return tech if tech in {"crystalline_silicon", "thin_film", "mixed", "other"} else None


def discover_orthomosaic_geojson_pairs(source_root: str | Path, *,
                                       exclude_root: str | Path | None = None,
                                       target_module_type: str | None = None,
                                       cancel_check: Callable[[], None] | None = None,
                                       master_geojson_path: str | Path | None = None,
                                       allow_folder_master_geojson: bool = False) -> dict[str, Any]:
    """Find TIFF + issue-GeoJSON pairs in the selected folder and its subfolders.

    Files are paired within their containing folder only. A unique TIFF + unique
    FeatureCollection JSON is paired automatically; otherwise matching normalised
    stems are used. Ambiguous folders are reported instead of guessing.
    """
    raw_root = Path(source_root).expanduser()
    if is_link_or_reparse_point(raw_root):
        raise DatasetBuildError("Selected source root must not be a symbolic link")
    root = raw_root.resolve(strict=True)
    if not root.is_dir():
        raise DatasetBuildError(f"Selected source root is not a regular directory: {root}")
    excluded = None
    if exclude_root:
        try:
            excluded = Path(exclude_root).expanduser().resolve()
        except OSError:
            excluded = None
        if excluded == root or (excluded is not None and root in excluded.parents):
            raise DatasetBuildError("Dataset output folder must be outside the selected source folder")

    pairs: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    filtered_technology_folders: list[str] = []
    filter_tech = (
        target_module_type
        if target_module_type in {"crystalline_silicon", "thin_film", "other"}
        else None
    )
    root_explicit_tech = _explicit_folder_technology(root.name)
    if (
        filter_tech is not None
        and root_explicit_tech in {"crystalline_silicon", "thin_film"}
        and root_explicit_tech != filter_tech
    ):
        filtered_technology_folders.append(str(root))
        return {
            "source_root": str(root),
            "pairs": [],
            "skipped_folders": [],
            "filtered_technology_folders": filtered_technology_folders,
        }

    resolved_master_geo: Path | None = None
    if master_geojson_path is not None and str(master_geojson_path).strip():
        mg_cand = Path(str(master_geojson_path).strip()).expanduser()
        if is_link_or_reparse_point(mg_cand) or not mg_cand.is_file():
            raise DatasetBuildError(f"Master GeoJSON file not found or invalid: {master_geojson_path}")
        if not _is_issue_geojson(mg_cand):
            raise DatasetBuildError(f"Master GeoJSON is not a valid GeoJSON FeatureCollection: {master_geojson_path}")
        resolved_master_geo = mg_cand.resolve(strict=True)
    folder_master_geo: dict[Path, Path] = {}

    for current, directories, filenames in os.walk(root, topdown=True, followlinks=False):
        if cancel_check is not None:
            cancel_check()
        folder = Path(current)
        safe_directories: list[str] = []
        for dirname in directories:
            child = folder / dirname
            try:
                resolved_child = child.resolve(strict=True)
            except OSError:
                continue
            if is_link_or_reparse_point(child) or is_link_or_reparse_point(resolved_child):
                continue
            if excluded is not None and (resolved_child == excluded or excluded in resolved_child.parents):
                continue
            if dirname.startswith(".") or dirname.casefold() in {".git", "__pycache__", "node_modules"}:
                continue
            if filter_tech is not None:
                dir_tech = _explicit_folder_technology(dirname)
                if dir_tech in {"crystalline_silicon", "thin_film"} and dir_tech != filter_tech:
                    filtered_technology_folders.append(str(child))
                    continue
                if dir_tech == "other" and filter_tech in {"crystalline_silicon", "thin_film"}:
                    filtered_technology_folders.append(str(child))
                    continue
            safe_directories.append(dirname)
        directories[:] = safe_directories

        tif_files = sorted((folder / name for name in filenames
                            if Path(name).suffix.casefold() in _RASTER_SUFFIXES
                            and not is_link_or_reparse_point(folder / name)), key=lambda p: p.name.casefold())
        json_files = sorted((folder / name for name in filenames
                             if Path(name).suffix.casefold() in _JSON_SUFFIXES
                             and not is_link_or_reparse_point(folder / name)), key=lambda p: p.name.casefold())
        geojson_files = [path for path in json_files if _is_issue_geojson(path)]
        if allow_folder_master_geojson and len(geojson_files) == 1:
            folder_master_geo[folder] = geojson_files[0].resolve()
        if not tif_files and not geojson_files:
            continue
        if not tif_files and geojson_files and (resolved_master_geo is not None or (allow_folder_master_geojson and len(geojson_files) == 1)):
            # Folder holds a master GeoJSON for child subfolders; do not report a false "Incomplete pair" skip.
            continue
        folder_pairs: list[tuple[Path, Path]] = []
        used_json: set[Path] = set()
        unmatched_tifs: list[Path] = []
        if resolved_master_geo is not None:
            folder_pairs = [(tif, resolved_master_geo) for tif in tif_files]
        elif len(tif_files) == 1 and len(geojson_files) == 1:
            folder_pairs = [(tif_files[0], geojson_files[0])]
            used_json.add(geojson_files[0])
        elif tif_files and geojson_files:
            matched = _match_issue_files(tif_files, geojson_files)
            folder_pairs = [(tif, matched[tif]) for tif in tif_files if tif in matched]
            used_json.update(matched.values())
            unmatched_tifs = [tif for tif in tif_files if tif not in matched]
            if allow_folder_master_geojson and len(geojson_files) == 1 and (not folder_pairs or unmatched_tifs):
                # Single folder-level Master GeoJSON applies to all GeoTIFF blocks in this folder.
                folder_pairs = [(tif, geojson_files[0]) for tif in tif_files]
                unmatched_tifs = []
            if not folder_pairs:
                relative = folder.relative_to(root).as_posix() or "."
                skipped.append({
                    "folder": str(folder),
                    "relative_folder": relative,
                    "reason": (f"Ambiguous pairing: found {len(tif_files)} GeoTIFF(s) and "
                               f"{len(geojson_files)} GeoJSON file(s) with no matching stems. "
                               "Use matching file names or put each pair in its own folder."),
                })
                continue
            if unmatched_tifs:
                relative = folder.relative_to(root).as_posix() or "."
                skipped.append({
                    "folder": str(folder),
                    "relative_folder": relative,
                    "reason": (
                        f"Paired {len(folder_pairs)} matching file(s); skipped {len(unmatched_tifs)} "
                        f"unmatched GeoTIFF(s): {', '.join(p.name for p in unmatched_tifs[:5])}."
                    ),
                })
        else:
            inherited_master: Path | None = None
            if allow_folder_master_geojson and tif_files and not geojson_files:
                anc = folder.parent
                while True:
                    if anc in folder_master_geo:
                        inherited_master = folder_master_geo[anc]
                        break
                    if anc == root or root not in anc.parents:
                        break
                    anc = anc.parent
            if inherited_master is not None:
                folder_pairs = [(tif, inherited_master) for tif in tif_files]
            else:
                relative = folder.relative_to(root).as_posix() or "."
                skipped.append({
                    "folder": str(folder),
                    "relative_folder": relative,
                    "reason": (f"Incomplete pair: found {len(tif_files)} GeoTIFF(s) and "
                               f"{len(geojson_files)} valid issue GeoJSON file(s)."),
                })
                continue

        relative = folder.relative_to(root).as_posix() or "."
        for tif, geojson in folder_pairs:
            pairs.append({
                "source_folder": str(folder),
                "relative_folder": relative,
                "tif_path": str(tif.resolve()),
                "geojson_path": str(geojson.resolve()),
            })

    pairs.sort(key=lambda item: (item["relative_folder"].casefold(), item["tif_path"].casefold()))
    return {"source_root": str(root), "pairs": pairs, "skipped_folders": skipped, "filtered_technology_folders": filtered_technology_folders}


def _module_type_for_source_pair(
    source_root: Path,
    pair: dict[str, str],
    fallback_module_type: str | None = None,
) -> tuple[str | None, str | None]:
    """Resolve a pair's technology from a named ancestor folder; never infer from pixels."""
    try:
        root_type = normalize_module_type(source_root.name, allow_mixed=True)
    except ValueError:
        root_type = None
    relative = Path(str(pair.get("relative_folder") or "."))
    candidates: list[str] = []
    # Include the selected root itself as an ancestor marker, but still inspect
    # descendants so selecting `poly` cannot hide a conflicting `thin_film`
    # folder nested below it.
    if root_type in {"crystalline_silicon", "thin_film", "mixed", "other"}:
        candidates.append(root_type)
    for part in relative.parts:
        try:
            candidate = normalize_module_type(part, allow_mixed=True)
        except ValueError:
            continue
        if candidate in {"crystalline_silicon", "thin_film", "mixed", "other"}:
            candidates.append(candidate)
    unique = set(candidates)
    if len(unique) > 1:
        return None, "Conflicting module-technology folders were found in this source path. Keep each source under only one poly or thin_film folder."
    if not unique:
        if fallback_module_type:
            return fallback_module_type, None
        return None, (
            "Module technology is not identified by the source folder. Place this site under a 'poly' "
            "or 'thin_film' folder, or select a default module technology in Make Dataset."
        )
    module_type = next(iter(unique))
    if module_type == "mixed":
        return None, "Mixed sites are supported for inference, but must be split into separate poly and thin_film source folders before creating training datasets."
    return module_type, None


def build_datasets_from_folder(source_root: str | Path, out_dir: str | Path, *,
                               tile_width: int = 1024, tile_height: int = 1024,
                               overlap: float = 0.2, min_area_px: float = 4.0,
                               geojson_crs: str | None = None,
                               map_selected_classes_to_hotspot: bool = True,
                               thermal_contrast_normalization: bool = False,
                               thermal_contrast_method: str = "none",
                               thermal_contrast_tables_only: bool = False,
                               module_type: str | None = None,
                               master_geojson_path: str | Path | None = None,
                               allow_folder_master_geojson: bool = False,
                               create_grayscale_mirror: bool = False,
                               cancel_check: Callable[[], None] | None = None,
                               progress_callback: Callable[[str, int, int], None] | None = None,
                               max_workers: int | None = None) -> dict[str, Any]:
    """Create independent technology-separated datasets from recursively discovered source pairs.

    Expected source layout is ``source_root/poly/site/...`` and/or
    ``source_root/thin_film/site/...``. Selecting the technology folder itself
    is also supported. ``module_type`` is a fallback for source folders whose
    ancestry does not identify a technology; explicit poly/thin-film ancestry
    always takes precedence. A mixed source path is never assigned to training.
    """
    fallback_module_type = None
    if module_type not in (None, "", "auto", "AUTO"):
        try:
            fallback_module_type = normalize_module_type(module_type, allow_mixed=False)
        except ValueError as exc:
            raise DatasetBuildError(str(exc)) from exc
    raw_root = Path(source_root).expanduser()
    raw_output = Path(out_dir).expanduser()
    if is_link_or_reparse_point(raw_root):
        raise DatasetBuildError("Selected source root must not be a symbolic link")
    if is_link_or_reparse_point(raw_output):
        raise DatasetBuildError("Dataset output folder must not be a symbolic link")
    root = raw_root.resolve(strict=True)
    output_root = raw_output.resolve()
    if not root.is_dir():
        raise DatasetBuildError(f"Selected source root is not a directory: {root}")
    if output_root == root or root in output_root.parents:
        raise DatasetBuildError("Dataset output folder must be outside the selected source folder")

    discovery = discover_orthomosaic_geojson_pairs(
        root,
        exclude_root=output_root,
        target_module_type=fallback_module_type,
        cancel_check=cancel_check,
        master_geojson_path=master_geojson_path,
        allow_folder_master_geojson=bool(allow_folder_master_geojson or master_geojson_path),
    )
    filtered_tech_folders = list(discovery.get("filtered_technology_folders") or [])
    if not discovery["pairs"]:
        if filtered_tech_folders and fallback_module_type:
            raise DatasetBuildError(
                f"No orthomosaic / issue-GeoJSON pairs matched selected module technology '{fallback_module_type}'. "
                f"Excluded {len(filtered_tech_folders)} folder(s) belonging to other module technologies."
            )
        raise DatasetBuildError(
            "No unambiguous orthomosaic / issue-GeoJSON pairs were found. Each site folder must contain "
            "a .tif/.tiff file and a .json/.geojson FeatureCollection. "
            f"Folders skipped: {len(discovery['skipped_folders'])}."
        )

    classified_pairs: list[tuple[dict[str, str], str]] = []
    skipped = list(discovery["skipped_folders"])
    for pair in discovery["pairs"]:
        pair_module_type, reason = _module_type_for_source_pair(root, pair, fallback_module_type)
        if pair_module_type is None:
            skipped.append({
                "folder": pair["source_folder"],
                "relative_folder": pair["relative_folder"],
                "reason": reason or "Module technology is not identified.",
            })
            continue
        if fallback_module_type is not None and pair_module_type != fallback_module_type:
            filtered_tech_folders.append(pair["source_folder"])
            continue
        classified_pairs.append((pair, pair_module_type))
    if not classified_pairs:
        if filtered_tech_folders and fallback_module_type:
            raise DatasetBuildError(
                f"No source pairs matched selected module technology '{fallback_module_type}'. "
                f"Excluded {len(filtered_tech_folders)} folder(s) belonging to other module technologies."
            )
        raise DatasetBuildError(
            "No source pairs could be safely assigned to a module technology. Put each site under "
            "<source_root>/poly/<site>/ or <source_root>/thin_film/<site>/, or choose a default "
            "technology for unclassified source folders. Mixed sites must be split before training."
        )

    output_root.mkdir(parents=True, exist_ok=True)
    cpu_budget = min(12, max(2, os.cpu_count() or 4))
    site_workers = max(1, min(len(classified_pairs), int(max_workers))) if max_workers is not None else (min(len(classified_pairs), max(1, cpu_budget // 2)) if len(classified_pairs) > 1 else 1)
    per_site_tile_workers = max(2, cpu_budget // site_workers)
    batch_progress_lock = threading.Lock()
    finished_sites = 0
    total_sites = len(classified_pairs)

    def _build_one_site(indexed_item: tuple[int, tuple[dict[str, str], str]]) -> dict[str, Any]:
        nonlocal finished_sites
        _pair_index, (pair, pair_tech) = indexed_item
        if cancel_check is not None:
            cancel_check()
        relative = Path(pair["relative_folder"])
        parts = list(relative.parts) if str(relative) != "." else []
        leaf_parts: list[str] = []
        for part in parts:
            try:
                kind = normalize_module_type(part, allow_mixed=True)
            except ValueError:
                kind = None
            if kind in {"crystalline_silicon", "thin_film"}:
                continue
            leaf_parts.append(part)
        relative_token = "__".join(re.sub(r"[^A-Za-z0-9._-]+", "_", part) for part in leaf_parts)
        tif = Path(pair["tif_path"])
        file_token = re.sub(r"[^A-Za-z0-9._-]+", "_", tif.stem) or "orthomosaic"
        dataset_name = f"{relative_token}__{file_token}_dataset" if relative_token else f"{file_token}_dataset"
        if len(dataset_name) > 140:
            import hashlib
            digest = hashlib.sha256(dataset_name.encode("utf-8")).hexdigest()[:12]
            dataset_name = f"{dataset_name[:115]}_{digest}_dataset"
        bucket = output_root / module_type_folder_name(pair_tech)
        try:
            result = build_dataset_from_geojson(
                tif, pair["geojson_path"], bucket,
                tile_width=tile_width, tile_height=tile_height,
                overlap=overlap, min_area_px=min_area_px,
                geojson_crs=geojson_crs,
                map_selected_classes_to_hotspot=map_selected_classes_to_hotspot,
                thermal_contrast_normalization=thermal_contrast_normalization,
                thermal_contrast_method=thermal_contrast_method,
                thermal_contrast_tables_only=thermal_contrast_tables_only,
                dataset_name=dataset_name,
                module_type=pair_tech,
                grayscale_mirror_parent=(output_root / "gray scale" / bucket.name if create_grayscale_mirror else None),
                cancel_check=cancel_check,
                max_workers=per_site_tile_workers,
            )
            entry = {
                "status": "completed", "module_type": pair_tech,
                "technology_folder": bucket.name,
                "source_folder": pair["source_folder"],
                "tif_path": pair["tif_path"], "geojson_path": pair["geojson_path"],
                "dataset_dir": result["dataset_dir"], "data_yaml": result["data_yaml"],
                "grayscale_dataset_dir": result.get("grayscale_dataset_dir"),
                "grayscale_mirror": result.get("grayscale_mirror"),
                "tiles_written": int(result.get("tiles_written", 0)),
                "label_instances_written": int(result.get("label_instances_written", 0)),
                "classes_used": result.get("classes_used", []),
                "result": result,
            }
        except DatasetBuildCancelled:
            raise
        except Exception as exc:
            logging.exception("Batch Make Dataset failed for source folder %s", pair["source_folder"])
            entry = {
                "status": "failed", "module_type": pair_tech,
                "technology_folder": bucket.name,
                "source_folder": pair["source_folder"],
                "tif_path": pair["tif_path"], "geojson_path": pair["geojson_path"],
                "error": f"{type(exc).__name__}: {exc}",
            }
        if progress_callback is not None:
            with batch_progress_lock:
                finished_sites += 1
                progress_callback("batch", finished_sites, total_sites)
        return entry

    if progress_callback is not None:
        progress_callback("batch", 0, total_sites)
    indexed_pairs = list(enumerate(classified_pairs))
    if site_workers <= 1:
        results = [_build_one_site(item) for item in indexed_pairs]
    else:
        with ThreadPoolExecutor(max_workers=site_workers) as pool:
            results = list(pool.map(_build_one_site, indexed_pairs))

    completed = [item for item in results if item["status"] == "completed"]
    failed = [item for item in results if item["status"] == "failed"]
    return {
        "status": "completed" if completed and not failed and not skipped else "partial" if completed else "failed",
        "source_root": str(root), "out_dir": str(output_root),
        "selected_module_type": fallback_module_type,
        "filtered_technology_folders": filtered_tech_folders,
        "discovered_count": len(discovery["pairs"]),
        "classified_count": len(classified_pairs),
        "built_count": len(completed), "failed_count": len(failed),
        "skipped_folders": skipped, "datasets": results,
        "technology_folders": sorted({item["technology_folder"] for item in completed}),
        "module_types": sorted({item["module_type"] for item in completed}),
        "grayscale_mirrors": [
            {"source_dataset_dir": item["dataset_dir"], **(item.get("grayscale_mirror") or {})}
            for item in completed if item.get("grayscale_mirror")
        ],
        "tiles_written": sum(item.get("tiles_written", 0) for item in completed),
        "label_instances_written": sum(item.get("label_instances_written", 0) for item in completed),
    }
