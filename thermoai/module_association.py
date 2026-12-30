"""Geometric association of georeferenced thermal detections with PV modules.

Module identities are taken from an actual polygon footprint layer. Physical
module dimensions are metadata/validation hints only; this module never
fabricates footprints or scales detection polygons from dimensions.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
from typing import Any

import numpy as np
from pyproj import CRS, Transformer
from shapely import make_valid
from shapely.geometry import Polygon, shape
from shapely.ops import transform as transform_geometry
from shapely.strtree import STRtree


class ModuleAssociationError(ValueError):
    """Raised when a module-footprint layer cannot be used safely."""


@dataclass(frozen=True)
class ModuleFootprint:
    """Encapsulates module footprint state and operations."""
    module_id: str
    geometry: Any
    properties: dict[str, Any]
    identifier_source: str


@dataclass
class ModuleCatalog:
    """Encapsulates module catalog state and operations."""
    source_path: str
    source_crs: str
    target_crs: str
    modules: list[ModuleFootprint]
    tree: STRtree
    geom_id_to_index: dict[int, int] = field(default_factory=dict)


_MAX_VECTOR_BYTES = 512 * 1024 * 1024
_MAX_MODULE_FEATURES = 1_000_000
_ALLOWED_VECTOR_SUFFIXES = {".geojson", ".json", ".gpkg", ".shp"}


def _regular_source(path: str | Path) -> Path:
    candidate = Path(path).expanduser()
    try:
        if candidate.is_symlink():
            raise ModuleAssociationError("Module-footprint source cannot be a symbolic link.")
        resolved = candidate.resolve(strict=True)
        info = resolved.stat()
    except ModuleAssociationError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise ModuleAssociationError(f"Module-footprint source is unavailable: {exc}") from exc
    if not resolved.is_file() or not os.path.isfile(resolved):
        raise ModuleAssociationError("Module-footprint source must be a regular vector file.")
    if resolved.suffix.lower() not in _ALLOWED_VECTOR_SUFFIXES:
        raise ModuleAssociationError("Supported module footprint formats are GeoJSON, GeoPackage and Shapefile.")
    if info.st_size <= 0 or info.st_size > _MAX_VECTOR_BYTES:
        raise ModuleAssociationError("Module-footprint file is empty or exceeds the 512 MB safety limit.")
    if resolved.suffix.lower() == ".shp":
        for extension in (".shx", ".dbf", ".prj", ".cpg"):
            sidecar = resolved.with_suffix(extension)
            if sidecar.is_symlink() or (sidecar.exists() and not sidecar.is_file()):
                raise ModuleAssociationError(f"Shapefile sidecar is not a regular file: {sidecar.name}")
            if sidecar.is_file() and sidecar.stat().st_size > _MAX_VECTOR_BYTES:
                raise ModuleAssociationError(f"Shapefile sidecar exceeds the 512 MB safety limit: {sidecar.name}")
        for required in (".shp", ".shx", ".dbf"):
            if not resolved.with_suffix(required).is_file():
                raise ModuleAssociationError(f"Shapefile is missing required sidecar {required}.")
    return resolved


def _geojson_crs(document: dict[str, Any]) -> CRS:
    """RFC 7946 defaults to WGS84; legacy named CRS members remain supported."""
    crs_value = document.get("crs")
    if not crs_value:
        return CRS.from_epsg(4326)
    try:
        properties = crs_value.get("properties", {}) if isinstance(crs_value, dict) else {}
        name = properties.get("name") or properties.get("href")
        if not name:
            raise ValueError("legacy GeoJSON CRS has no name")
        return CRS.from_user_input(name)
    except Exception as exc:
        raise ModuleAssociationError(f"GeoJSON declares an invalid coordinate system: {exc}") from exc


def _module_identity(properties: dict[str, Any], feature_id: Any, index: int) -> tuple[str, str]:
    for key in ("module_id", "module_uid", "moduleid", "module", "uid", "id", "name"):
        value = properties.get(key)
        if value is not None and str(value).strip():
            return str(value).strip(), f"property:{key}"
    if feature_id is not None and str(feature_id).strip():
        return str(feature_id).strip(), "feature_id"
    return f"module-{index:06d}", "generated_feature_order"


def _read_geojson(path: Path) -> tuple[list[tuple[Any, dict[str, Any], Any]], CRS]:
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModuleAssociationError(f"Could not read module GeoJSON: {exc}") from exc
    if not isinstance(document, dict) or document.get("type") != "FeatureCollection":
        raise ModuleAssociationError("Module GeoJSON must be a FeatureCollection.")
    features = document.get("features")
    if not isinstance(features, list) or not features:
        raise ModuleAssociationError("Module GeoJSON contains no features.")
    if len(features) > _MAX_MODULE_FEATURES:
        raise ModuleAssociationError("Module GeoJSON exceeds the 1,000,000-feature limit.")
    rows = []
    for feature in features:
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise ModuleAssociationError("Every module layer entry must be a GeoJSON Feature.")
        rows.append((feature.get("geometry"), feature.get("properties") or {}, feature.get("id")))
    return rows, _geojson_crs(document)


def _read_ogr_vector(path: Path) -> tuple[list[tuple[Any, dict[str, Any], Any]], CRS]:
    try:
        import fiona
    except ImportError as exc:
        raise ModuleAssociationError(
            "Shapefile/GeoPackage reading requires the optional Fiona vector dependency. "
            "Use GeoJSON or install the application's vector extra."
        ) from exc
    rows: list[tuple[Any, dict[str, Any], Any]] = []
    try:
        with fiona.open(path) as source:
            source_crs_value = source.crs_wkt or source.crs
            if not source_crs_value:
                raise ModuleAssociationError("Module vector has no declared CRS; association is disabled.")
            source_crs = CRS.from_user_input(source_crs_value)
            for index, feature in enumerate(source, start=1):
                if index > _MAX_MODULE_FEATURES:
                    raise ModuleAssociationError("Module vector exceeds the 1,000,000-feature limit.")
                rows.append((feature.get("geometry"), dict(feature.get("properties") or {}), feature.get("id")))
    except ModuleAssociationError:
        raise
    except Exception as exc:
        raise ModuleAssociationError(f"Could not read module vector: {exc}") from exc
    if not rows:
        raise ModuleAssociationError("Module vector contains no features.")
    return rows, source_crs


def inspect_module_footprint_file(path: str | Path) -> dict[str, Any]:
    """Validate a footprint source before spending time on model inference.

    This preflight validates the file, declared CRS, every polygon and all module
    identifiers. It deliberately does not transform or invent module geometry.
    """
    source_path = _regular_source(path)
    if source_path.suffix.lower() in {".geojson", ".json"}:
        rows, source = _read_geojson(source_path)
    else:
        rows, source = _read_ogr_vector(source_path)
    if not source:
        raise ModuleAssociationError("Module vector has no valid coordinate reference system.")

    seen: set[str] = set()
    identifier_sources: dict[str, int] = {}
    for index, (geometry_value, properties_value, feature_id) in enumerate(rows, start=1):
        if not geometry_value:
            raise ModuleAssociationError(f"Module feature {index} has no geometry.")
        properties = dict(properties_value) if isinstance(properties_value, dict) else {}
        try:
            geometry = shape(geometry_value)
            if geometry.geom_type not in {"Polygon", "MultiPolygon"}:
                raise ValueError(f"unsupported geometry type {geometry.geom_type}")
            if geometry.is_empty or not geometry.is_valid or geometry.area <= 0:
                raise ValueError("geometry is empty, invalid or has zero area")
            if not all(math.isfinite(float(value)) for value in geometry.bounds):
                raise ValueError("geometry bounds contain non-finite coordinates")
        except Exception as exc:
            raise ModuleAssociationError(f"Invalid module footprint at feature {index}: {exc}") from exc
        module_id, id_source = _module_identity(properties, feature_id, index)
        if not module_id or len(module_id) > 200:
            raise ModuleAssociationError(f"Module ID at feature {index} is empty or exceeds 200 characters.")
        if module_id.casefold() in seen:
            raise ModuleAssociationError(f"Module IDs must be unique; duplicate value: {module_id}")
        seen.add(module_id.casefold())
        identifier_sources[id_source] = identifier_sources.get(id_source, 0) + 1

    return {
        "source_path": str(source_path),
        "source_crs": source.to_string(),
        "module_count": len(rows),
        "identifier_sources": identifier_sources,
    }


def load_module_catalog(path: str | Path, target_crs: str) -> ModuleCatalog:
    """Load polygon footprints, transform once to the raster CRS, and index them."""
    source_path = _regular_source(path)
    try:
        target = CRS.from_user_input(target_crs)
    except Exception as exc:
        raise ModuleAssociationError(f"Orthomosaic coordinate system is invalid: {exc}") from exc
    if source_path.suffix.lower() in {".geojson", ".json"}:
        rows, source = _read_geojson(source_path)
    else:
        rows, source = _read_ogr_vector(source_path)
    if not source:
        raise ModuleAssociationError("Module vector has no valid coordinate reference system.")
    try:
        transformer = Transformer.from_crs(source, target, always_xy=True)
    except Exception as exc:
        raise ModuleAssociationError(f"Cannot transform module polygons into orthomosaic CRS: {exc}") from exc

    modules: list[ModuleFootprint] = []
    seen: set[str] = set()
    for index, (geometry_value, properties_value, feature_id) in enumerate(rows, start=1):
        if not geometry_value:
            raise ModuleAssociationError(f"Module feature {index} has no geometry.")
        properties = dict(properties_value) if isinstance(properties_value, dict) else {}
        try:
            geometry = shape(geometry_value)
            if geometry.geom_type not in {"Polygon", "MultiPolygon"}:
                raise ValueError(f"unsupported geometry type {geometry.geom_type}")
            if geometry.is_empty or not geometry.is_valid or geometry.area <= 0:
                raise ValueError("geometry is empty, invalid or has zero area")
            geometry = transform_geometry(transformer.transform, geometry)
            if not geometry.is_valid:
                geometry = make_valid(geometry)
            if geometry.is_empty or not geometry.is_valid or geometry.area <= 0:
                raise ValueError("geometry became invalid after CRS transformation")
            if (not math.isfinite(float(geometry.area))
                    or not all(math.isfinite(float(value)) for value in geometry.bounds)):
                raise ValueError("transformed geometry contains non-finite coordinates or area")
        except Exception as exc:
            raise ModuleAssociationError(f"Invalid module footprint at feature {index}: {exc}") from exc
        module_id, id_source = _module_identity(properties, feature_id, index)
        if len(module_id) > 200:
            raise ModuleAssociationError(f"Module ID at feature {index} exceeds 200 characters.")
        if module_id.casefold() in seen:
            raise ModuleAssociationError(f"Module IDs must be unique; duplicate value: {module_id}")
        seen.add(module_id.casefold())
        modules.append(ModuleFootprint(module_id, geometry, properties, id_source))

    geometries = [module.geometry for module in modules]
    geom_id_map = {id(geom): idx for idx, geom in enumerate(geometries)}
    try:
        tree = STRtree(geometries)
    except Exception as exc:
        raise ModuleAssociationError(f"Could not index module footprints: {exc}") from exc
    return ModuleCatalog(str(source_path), source.to_string(), target.to_string(), modules, tree, geom_id_map)


def _pixel_polygon_to_map(points: Any, transform_values: Any) -> Polygon:
    vertices = np.asarray(points, dtype=np.float64)
    if vertices.ndim != 2 or vertices.shape[1] != 2 or len(vertices) < 3 or not np.isfinite(vertices).all():
        raise ModuleAssociationError("Detection polygon must contain finite pixel-coordinate vertices.")
    coefficients = np.asarray(transform_values, dtype=np.float64)
    if coefficients.size < 6 or not np.isfinite(coefficients[:6]).all():
        raise ModuleAssociationError("Orthomosaic affine transform is missing or invalid.")
    a, b, c, d, e, f = coefficients[:6]
    map_points = np.column_stack((a * vertices[:, 0] + b * vertices[:, 1] + c,
                                  d * vertices[:, 0] + e * vertices[:, 1] + f))
    polygon = Polygon(map_points)
    if not polygon.is_valid:
        polygon = make_valid(polygon)
    if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
        raise ModuleAssociationError("Detection polygon is invalid after affine transformation.")
    return polygon


def associate_detection(
    detection: dict[str, Any],
    catalog: ModuleCatalog,
    transform_values: Any,
    *,
    min_detection_coverage: float = 0.25,
    ambiguity_tolerance: float = 0.03,
) -> dict[str, Any]:
    """Associate one map-pixel detection with its best real module footprint."""
    polygon = _pixel_polygon_to_map(detection.get("polygon") or [], transform_values)
    centre = polygon.centroid
    candidate_indices = catalog.tree.query(polygon)
    candidates: list[tuple[int, float, bool]] = []
    for candidate in candidate_indices:
        # Shapely >=2 returns integer positions; support geometry-returning STRtrees too.
        if isinstance(candidate, (int, np.integer)):
            index = int(candidate)
        else:
            mapped_idx = catalog.geom_id_to_index.get(id(candidate))
            index = (
                int(mapped_idx)
                if mapped_idx is not None
                else next((i for i, module in enumerate(catalog.modules) if module.geometry.equals(candidate)), -1)
            )
        if index < 0 or index >= len(catalog.modules):
            continue
        module = catalog.modules[index]
        if not module.geometry.intersects(polygon):
            continue
        overlap = float(module.geometry.intersection(polygon).area / polygon.area)
        centre_inside = bool(module.geometry.covers(centre))
        if overlap >= min_detection_coverage or centre_inside:
            candidates.append((index, overlap, centre_inside))
    if not candidates:
        return {"state": "unmatched", "reason": "no_module_footprint_overlap",
                "module_id": None, "footprint_crs": catalog.target_crs}

    # If exactly one polygon contains the detection centre, prefer it. Otherwise
    # use maximum detection coverage and refuse near-ties rather than guessing.
    centre_matches = [item for item in candidates if item[2]]
    ranked = sorted(centre_matches or candidates, key=lambda item: item[1], reverse=True)
    if len(ranked) > 1 and abs(ranked[0][1] - ranked[1][1]) <= ambiguity_tolerance:
        return {
            "state": "ambiguous", "reason": "multiple_module_footprints_have_similar_overlap",
            "module_id": None, "candidate_module_ids": [catalog.modules[item[0]].module_id for item in ranked[:3]],
            "candidate_overlap_ratios": [round(item[1], 6) for item in ranked[:3]],
            "footprint_crs": catalog.target_crs,
        }
    index, overlap, centre_inside = ranked[0]
    module = catalog.modules[index]
    module_type = next((str(module.properties[key]).strip()[:120] for key in
                        ("module_type", "module_family", "dimension_set", "module_set")
                        if module.properties.get(key) is not None and str(module.properties[key]).strip()), None)
    return {
        "state": "matched", "reason": "detection_polygon_overlap",
        "module_id": module.module_id, "module_identifier_source": module.identifier_source,
        "module_type": module_type, "overlap_ratio": round(overlap, 6),
        "detection_centroid_inside": centre_inside, "footprint_crs": catalog.target_crs,
    }



def split_multi_module_footprint_detections(
    asset: dict[str, Any],
    catalog: ModuleCatalog,
    *,
    min_per_module_share: float = 0.22,
) -> int:
    """Split single-module defect OBBs that span 2+ real module footprints into individual per-module OBBs."""
    if asset.get("coordinate_space") != "georeferenced":
        return 0
    transform_values = asset.get("transform")
    detections = asset.get("detections")
    if not isinstance(detections, list) or not detections or transform_values is None:
        return 0
    coeffs = np.asarray(transform_values, dtype=np.float64)
    if coeffs.size < 6 or not np.isfinite(coeffs[:6]).all():
        return 0
    from .geo import coerce_affine
    try:
        inv_aff = ~coerce_affine(coeffs[:6])
    except Exception:
        return 0

    skip_classes = {0, 5, 6, 10, 12, 13, 14, 15, 20, 29, 33, 34}
    new_list: list[dict[str, Any]] = []
    split_count = 0
    for det in detections:
        c_idx = det.get("class_index", det.get("model_index", -1))
        try:
            if int(c_idx) in skip_classes:
                new_list.append(det)
                continue
        except (TypeError, ValueError):
            new_list.append(det)
            continue
        try:
            map_poly = _pixel_polygon_to_map(det.get("polygon") or [], coeffs[:6])
        except ModuleAssociationError:
            new_list.append(det)
            continue
        hits: list[tuple[int, Any, float]] = []
        for cand in catalog.tree.query(map_poly):
            idx = int(cand) if isinstance(cand, (int, np.integer)) else catalog.geom_id_to_index.get(id(cand), -1)
            if 0 <= idx < len(catalog.modules):
                mod = catalog.modules[idx]
                if mod.geometry.intersects(map_poly):
                    inter = mod.geometry.intersection(map_poly)
                    share = float(inter.area / map_poly.area) if map_poly.area > 0 else 0.0
                    mod_cov = float(inter.area / mod.geometry.area) if mod.geometry.area > 0 else 0.0
                    if share >= min_per_module_share or mod_cov >= 0.35:
                        hits.append((idx, inter, float(inter.area)))
        if len(hits) < 2:
            new_list.append(det)
            continue
        hits.sort(key=lambda item: -item[2])
        candidate_parts: list[dict[str, Any]] = []
        base_id = str(det.get("id") or "det")
        for _m_idx, inter_geom, _a in hits:
            rect = inter_geom.minimum_rotated_rectangle
            if rect.geom_type != "Polygon" or rect.area <= 0:
                continue
            coords_m = list(rect.exterior.coords)[:4]
            if len(coords_m) < 4:
                continue
            px_pts = [list(inv_aff * (float(mx), float(my))) for mx, my in coords_m]
            sub_det = dict(det)
            sub_det["polygon"] = [[round(float(x), 3), round(float(y), 3)] for x, y in px_pts]
            part_num = len(candidate_parts) + 1
            if part_num > 1:
                sub_det["id"] = f"{base_id}-m{part_num}"
            candidate_parts.append(sub_det)
        if len(candidate_parts) >= 2:
            new_list.extend(candidate_parts)
            split_count += 1
        else:
            new_list.append(det)
    if split_count > 0:
        asset["detections"] = new_list
    return split_count


def associate_asset_detections(asset: dict[str, Any], catalog: ModuleCatalog) -> dict[str, Any]:
    """Split multi-module single-issue OBBs along real module footprints and attach module associations."""
    if asset.get("coordinate_space") != "georeferenced":
        return {"status": "skipped", "reason": "asset_is_not_georeferenced", "matched": 0,
                "unmatched": 0, "ambiguous": 0, "module_count": len(catalog.modules)}
    split_multi_module_footprint_detections(asset, catalog)
    transform_values = asset.get("transform")
    counts = {"matched": 0, "unmatched": 0, "ambiguous": 0, "error": 0}
    for detection in asset.get("detections") or []:
        try:
            association = associate_detection(detection, catalog, transform_values)
        except ModuleAssociationError as exc:
            association = {"state": "error", "reason": str(exc), "module_id": None,
                           "footprint_crs": catalog.target_crs}
        detection["module_association"] = association
        detection["module_id"] = association.get("module_id")
        state = association.get("state", "error")
        counts[state if state in counts else "error"] += 1
    identifier_sources: dict[str, int] = {}
    for module in catalog.modules:
        identifier_sources[module.identifier_source] = identifier_sources.get(module.identifier_source, 0) + 1
    return {
        "status": "completed", "module_count": len(catalog.modules),
        "matched": counts["matched"], "unmatched": counts["unmatched"],
        "ambiguous": counts["ambiguous"], "errors": counts["error"],
        "identifier_sources": identifier_sources,
        "footprint_source": catalog.source_path, "footprint_crs": catalog.source_crs,
        "analysis_crs": catalog.target_crs,
    }


def _map_polygon_to_pixel(geometry: Polygon, transform_values: Any) -> list[list[float]] | None:
    """Convert a map-CRS module footprint polygon back into orthomosaic pixel coordinates."""
    try:
        a, b, c, d, e, f = (float(v) for v in tuple(transform_values)[:6])
    except (TypeError, ValueError, OverflowError):
        return None
    det = a * e - b * d
    if abs(det) <= 1e-18:
        return None
    coords = list(geometry.exterior.coords)
    if len(coords) >= 2 and coords[0] == coords[-1]:
        coords = coords[:-1]
    if len(coords) < 3:
        return None
    px_pts: list[list[float]] = []
    for mx, my in coords:
        dx = float(mx) - c
        dy = float(my) - f
        px = (e * dx - b * dy) / det
        py = (-d * dx + a * dy) / det
        if not (math.isfinite(px) and math.isfinite(py)):
            return None
        px_pts.append([round(px, 2), round(py, 2)])
    return px_pts if len(px_pts) >= 3 else None


def discover_missing_module_gaps(
    ortho_path: str | Path | None,
    catalog: ModuleCatalog,
    *,
    existing_detections: list[dict[str, Any]] | None = None,
    min_valid_fraction: float = 0.60,
    zscore_threshold: float = 2.2,
    max_candidates: int = 500,
    ortho_array: np.ndarray | None = None,
    ortho_transform: Any = None,
) -> dict[str, Any]:
    """AUD-16: Layout-gap missing-module discovery strictly gated on a validated ModuleCatalog.

    Compares each catalog PV-module footprint patch on the orthomosaic against the local
    neighborhood median intensity & texture across sibling footprints. Footprints already
    covered by active detections or outside raster valid data are skipped. All returned
    candidates are conservative (`review_status="needs_review"`, `detection_source="layout_gap_discovery"`).
    """
    import hashlib
    from .config import inference_display_name, load_class_map

    if catalog is None or not catalog.modules:
        return {"enabled": False, "reason": "No validated module footprint catalog supplied.", "candidates": [], "evaluated_footprints": 0}

    cmap = load_class_map()
    missing_entry = None
    for idx_i, entry in cmap.model_by_index.items():
        if str(entry.get("name") or "").strip().casefold() == "missing_module":
            missing_entry = (int(idx_i), entry)
            break
    if missing_entry is None:
        raise ModuleAssociationError("Canonical 41-class taxonomy does not contain 'missing_module'.")
    missing_cls_idx, missing_cls_info = missing_entry
    missing_display = inference_display_name(missing_cls_info)

    existing_mod_ids: set[str] = set()
    existing_polys_px: list[Polygon] = []
    for d in existing_detections or []:
        if not isinstance(d, dict) or d.get("excluded"):
            continue
        mid = str(d.get("module_id") or (d.get("module_association") or {}).get("module_id") or "").strip()
        if mid:
            existing_mod_ids.add(mid)
        raw_p = d.get("polygon") or (d.get("geometry") or {}).get("polygon") or []
        if isinstance(raw_p, list) and len(raw_p) >= 3:
            try:
                sp = Polygon([(float(p[0]), float(p[1])) for p in raw_p])
                if sp.is_valid and sp.area > 1.0:
                    existing_polys_px.append(sp)
            except Exception:
                continue

    stats_rows: list[dict[str, Any]] = []

    def _collect_with_reader(tf: tuple[float, ...], width: int, height: int, read_patch) -> None:
        for fp in catalog.modules:
            if fp.module_id in existing_mod_ids:
                continue
            px_poly = _map_polygon_to_pixel(fp.geometry, tf)
            if not px_poly:
                continue
            xs = [p[0] for p in px_poly]
            ys = [p[1] for p in px_poly]
            x0 = max(0, int(math.floor(min(xs))))
            y0 = max(0, int(math.floor(min(ys))))
            x1 = min(width, int(math.ceil(max(xs))))
            y1 = min(height, int(math.ceil(max(ys))))
            if (x1 - x0) < 4 or (y1 - y0) < 4:
                continue
            cand_shp = Polygon([(p[0], p[1]) for p in px_poly])
            if not cand_shp.is_valid or cand_shp.area <= 1.0:
                continue
            if any(cand_shp.intersects(ep) and (cand_shp.intersection(ep).area / max(cand_shp.area, 1e-6)) >= 0.35 for ep in existing_polys_px):
                continue
            gray, valid_2d = read_patch(x0, y0, x1, y1)
            if float(valid_2d.mean()) < float(min_valid_fraction):
                continue
            vals = gray[valid_2d]
            if vals.size < 16:
                continue
            stats_rows.append({
                "fp": fp,
                "px_poly": px_poly,
                "mean": float(np.mean(vals)),
                "std": float(np.std(vals)),
                "cx": float(fp.geometry.centroid.x),
                "cy": float(fp.geometry.centroid.y),
            })

    if ortho_array is not None and ortho_transform is not None:
        arr_in = np.asarray(ortho_array, dtype=np.float32)
        if arr_in.ndim == 3 and arr_in.shape[0] in {1, 3, 4} and arr_in.shape[0] < min(arr_in.shape[1], arr_in.shape[2]):
            h_in, w_in = int(arr_in.shape[1]), int(arr_in.shape[2])
            gray_full = arr_in[:3].mean(axis=0)
        elif arr_in.ndim == 3:
            h_in, w_in = int(arr_in.shape[0]), int(arr_in.shape[1])
            gray_full = arr_in[:, :, :3].mean(axis=2)
        else:
            h_in, w_in = int(arr_in.shape[0]), int(arr_in.shape[1])
            gray_full = arr_in
        _collect_with_reader(
            tuple(float(v) for v in tuple(ortho_transform)[:6]),
            w_in,
            h_in,
            lambda x0, y0, x1, y1: (gray_full[y0:y1, x0:x1], np.isfinite(gray_full[y0:y1, x0:x1])),
        )
    else:
        import rasterio
        from rasterio.windows import Window
        ortho_file = _regular_source(ortho_path or "")
        with rasterio.open(ortho_file) as ds:
            if ds.crs is None:
                raise ModuleAssociationError("Orthomosaic lacks a valid CRS for layout-gap missing-module discovery.")
            indexes = [1, 2, 3] if ds.count >= 3 else [1]

            def _read_ds_patch(x0: int, y0: int, x1: int, y1: int):
                arr = ds.read(indexes=indexes, window=Window(x0, y0, x1 - x0, y1 - y0), masked=True)
                data = np.asarray(arr.data, dtype=np.float32)
                valid_mask = ~np.ma.getmaskarray(arr) & np.isfinite(data)
                valid_2d = np.all(valid_mask, axis=0) if valid_mask.ndim == 3 else valid_mask
                gray = data.mean(axis=0) if data.ndim == 3 else data
                return gray, valid_2d

            _collect_with_reader(tuple(ds.transform)[:6], int(ds.width), int(ds.height), _read_ds_patch)

    if len(stats_rows) < 4:
        return {
            "enabled": True,
            "evaluated_footprints": len(stats_rows),
            "candidates": [],
            "reason": "Need at least 4 valid module footprints inside orthomosaic bounds for baseline comparison.",
        }

    all_means = np.asarray([r["mean"] for r in stats_rows], dtype=np.float64)
    all_stds = np.asarray([r["std"] for r in stats_rows], dtype=np.float64)
    global_med = float(np.median(all_means))
    global_mad = max(1.0, 1.4826 * float(np.median(np.abs(all_means - global_med))))
    std_med = max(1e-3, float(np.median(all_stds)))

    coords_arr = np.asarray([[r["cx"], r["cy"]] for r in stats_rows], dtype=np.float64)
    candidates: list[dict[str, Any]] = []
    for idx_r, row in enumerate(stats_rows):
        dists = np.hypot(coords_arr[:, 0] - row["cx"], coords_arr[:, 1] - row["cy"])
        order = np.argsort(dists)
        nbr_indices = [int(j) for j in order[1:13]]
        nbr_means = all_means[nbr_indices] if len(nbr_indices) >= 3 else all_means
        local_med = float(np.median(nbr_means))
        local_mad = max(global_mad * 0.5, 1.4826 * float(np.median(np.abs(nbr_means - local_med))))
        z_drop = abs(row["mean"] - local_med) / max(local_mad, 1.0)
        flat_ratio = row["std"] / std_med
        if z_drop >= float(zscore_threshold) or (z_drop >= float(zscore_threshold) * 0.75 and flat_ratio <= 0.35):
            fp = row["fp"]
            det_id = "gap-" + hashlib.sha256(f"{fp.module_id}|{row['px_poly'][0]}".encode("utf-8")).hexdigest()[:12]
            score = min(0.88, max(0.35, 0.40 + 0.12 * min(z_drop, 4.0)))
            candidates.append({
                "id": det_id,
                "class_index": missing_cls_idx,
                "class_id": int(missing_cls_info["class_id"]),
                "class_name": "missing_module",
                "class_display_name": missing_display,
                "confidence": round(float(score), 4),
                "polygon": row["px_poly"],
                "review_status": "needs_review",
                "excluded": False,
                "detection_source": "layout_gap_discovery",
                "module_id": fp.module_id,
                "module_association": {
                    "state": "matched",
                    "module_id": fp.module_id,
                    "overlap_ratio": 1.0,
                    "catalog_source": str(catalog.source_path),
                    "gap_zscore": round(float(z_drop), 3),
                    "texture_ratio": round(float(flat_ratio), 3),
                },
            })
            if len(candidates) >= int(max_candidates):
                break

    return {
        "enabled": True,
        "catalog_source": str(catalog.source_path),
        "evaluated_footprints": len(stats_rows),
        "candidate_count": len(candidates),
        "candidates": candidates,
    }
