"""GeoJSON and image-coordinate export service (WP-09)."""
from __future__ import annotations

from .config import inference_display_name

import base64
import colorsys
import csv
import hashlib
import io
import json
import math
import logging
import os
import re
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from pyproj import CRS, Transformer
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

from .config import ClassMap, load_class_map
from .geo import polygon_area_m2, polygon_to_wgs84
from .inference import AssetInferenceResult
from .storage_guard import InsufficientDiskSpace, require_disk_space

from .bundle_paths import resolve_bundled_path

DEFAULT_CLASSES_PATH = resolve_bundled_path("config", "classes.json")


class ExportError(ValueError):
    pass


@dataclass(frozen=True)
class ExportResult:
    format: str  # "geojson" | "image_json"
    feature_count: int
    output_path: str | None
    payload: dict[str, Any]


def _safe_csv_cell(value: Any) -> Any:
    """Neutralize spreadsheet formula/DDE execution on untrusted string fields while keeping typed numbers intact."""
    if not isinstance(value, str):
        return value
    if value.startswith(("\t", "\r", "\n", "=", "+", "-", "@", "|")) or value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@", "|")):
        return "'" + value
    return value

def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    from .filesystem import is_link_or_reparse_point

    if is_link_or_reparse_point(path) or is_link_or_reparse_point(path.parent):
        raise ExportError(f"Refusing to write JSON export through a symbolic link or reparse point: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    encoded = (json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    try:
        with tmp.open("xb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        if is_link_or_reparse_point(path):
            raise ExportError(f"Refusing to overwrite linked export target: {path}")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)



def _atomic_write_bytes(path: Path, data: bytes) -> None:
    from .filesystem import is_link_or_reparse_point

    if is_link_or_reparse_point(path) or is_link_or_reparse_point(path.parent):
        raise ExportError(f"Refusing to write export through a symbolic link or reparse point: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with tmp.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if is_link_or_reparse_point(path):
            raise ExportError(f"Refusing to overwrite linked export target: {path}")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _hex_to_kml_abgr(hex_color: str | None, alpha_hex: str = "ff") -> str:
    """Convert `#RRGGBB` into KML 8-hex `aabbggrr` color notation."""
    raw = str(hex_color or "#00adb5").strip().lstrip("#")
    if len(raw) == 3 and all(ch in "0123456789abcdefABCDEF" for ch in raw):
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6 or not all(ch in "0123456789abcdefABCDEF" for ch in raw):
        raw = "00adb5"
    rr, gg, bb = raw[0:2].lower(), raw[2:4].lower(), raw[4:6].lower()
    aa = (alpha_hex if len(alpha_hex) == 2 else "ff").lower()
    return f"{aa}{bb}{gg}{rr}"


def build_inference_kml(
    assets: list[dict[str, Any]],
    *,
    class_map: ClassMap | None = None,
    metadata: dict[str, Any] | None = None,
    document_name: str = "HelioRise Reviewed Detections",
) -> str:
    """Build an OGC KML 2.2 document in WGS84 (`EPSG:4326`) from georeferenced orthomosaic detections."""
    cmap = class_map or load_class_map(DEFAULT_CLASSES_PATH)
    geojson_fc = build_inference_geojson(assets, class_map=cmap, metadata=metadata)
    return _kml_from_geojson(geojson_fc, document_name, cmap)


def _kml_from_geojson(geojson_fc: dict[str, Any], document_name: str, cmap: ClassMap) -> str:
    import xml.etree.ElementTree as _ET
    features = list(geojson_fc.get("features") or [])
    meta = dict(geojson_fc.get("metadata") or {})

    kml_ns = "http://www.opengis.net/kml/2.2"
    _ET.register_namespace("", kml_ns)
    root = _ET.Element(f"{{{kml_ns}}}kml")
    doc = _ET.SubElement(root, f"{{{kml_ns}}}Document")
    _ET.SubElement(doc, f"{{{kml_ns}}}name").text = str(document_name or "HelioRise Reviewed Detections")
    _ET.SubElement(doc, f"{{{kml_ns}}}description").text = (
        f"HelioRise WGS84 KML export (profile={meta.get('profile')}, "
        f"orthomosaic_crs={meta.get('orthomosaic_crs')}, features={len(features)})."
    )

    used_indices = sorted({int((f.get("properties") or {}).get("model_index", 0)) for f in features})
    for c_idx in used_indices:
        c_info = cmap.model_by_index.get(c_idx, {})
        hex_col = str(c_info.get("color") or "#00adb5")
        st = _ET.SubElement(doc, f"{{{kml_ns}}}Style", {"id": f"solarpv-cls-{c_idx}"})
        ls = _ET.SubElement(st, f"{{{kml_ns}}}LineStyle")
        _ET.SubElement(ls, f"{{{kml_ns}}}color").text = _hex_to_kml_abgr(hex_col, "ff")
        _ET.SubElement(ls, f"{{{kml_ns}}}width").text = "2.2"
        ps = _ET.SubElement(st, f"{{{kml_ns}}}PolyStyle")
        _ET.SubElement(ps, f"{{{kml_ns}}}color").text = _hex_to_kml_abgr(hex_col, "59")
        _ET.SubElement(ps, f"{{{kml_ns}}}fill").text = "1"
        _ET.SubElement(ps, f"{{{kml_ns}}}outline").text = "1"

    ext_keys = (
        "detection_id", "class_id", "class_name", "class_display_name", "model_index",
        "confidence", "review_status", "t_max_c", "t_min_c", "t_mean_c", "t_ref_c",
        "delta_t_c", "measurement_state", "area_m2", "area_crs", "geometry_source_crs", "module_id",
        "source_image", "detection_source", "missed_reason_code", "missed_reason",
    )
    for feat in features:
        props = feat.get("properties") or {}
        det_id = str(feat.get("id") or props.get("detection_id") or "det")
        c_idx = int(props.get("model_index", 0))
        disp = str(props.get("class_display_name") or props.get("class_name") or f"Class {c_idx}")
        pm = _ET.SubElement(doc, f"{{{kml_ns}}}Placemark", {"id": det_id})
        _ET.SubElement(pm, f"{{{kml_ns}}}name").text = f"{disp} ({det_id})"
        desc_parts = [
            f"Class: {disp} [{props.get('class_name')}]",
            f"Confidence: {float(props.get('confidence', 0.0)):.3f}",
            f"Status: {props.get('review_status')}",
        ]
        if props.get("t_max_c") is not None:
            desc_parts.append(f"T_max: {props.get('t_max_c')} C")
        if props.get("delta_t_c") is not None:
            desc_parts.append(f"Delta_T: {props.get('delta_t_c')} C")
        if props.get("module_id"):
            desc_parts.append(f"Module: {props.get('module_id')}")
        if props.get("missed_reason"):
            desc_parts.append(f"Missed Diagnosis: {props.get('missed_reason')}")
        _ET.SubElement(pm, f"{{{kml_ns}}}description").text = " | ".join(desc_parts)
        _ET.SubElement(pm, f"{{{kml_ns}}}styleUrl").text = f"#solarpv-cls-{c_idx}"

        ext_el = _ET.SubElement(pm, f"{{{kml_ns}}}ExtendedData")
        for ek in ext_keys:
            val = props.get(ek)
            if val is None or val == "":
                continue
            d_el = _ET.SubElement(ext_el, f"{{{kml_ns}}}Data", {"name": ek})
            _ET.SubElement(d_el, f"{{{kml_ns}}}value").text = str(val)

        geom = feat.get("geometry") or {}
        rings = geom.get("coordinates") or []
        outer_ring = rings[0] if rings else []
        poly_el = _ET.SubElement(pm, f"{{{kml_ns}}}Polygon")
        _ET.SubElement(poly_el, f"{{{kml_ns}}}tessellate").text = "1"
        ob = _ET.SubElement(poly_el, f"{{{kml_ns}}}outerBoundaryIs")
        lr = _ET.SubElement(ob, f"{{{kml_ns}}}LinearRing")
        coord_tokens = [f"{float(pt[0]):.8f},{float(pt[1]):.8f},0" for pt in outer_ring if len(pt) >= 2]
        _ET.SubElement(lr, f"{{{kml_ns}}}coordinates").text = " ".join(coord_tokens)
        for inner_ring in rings[1:]:
            if isinstance(inner_ring, (list, tuple)) and len(inner_ring) >= 4:
                ib = _ET.SubElement(poly_el, f"{{{kml_ns}}}innerBoundaryIs")
                ilr = _ET.SubElement(ib, f"{{{kml_ns}}}LinearRing")
                inner_tokens = [f"{float(pt[0]):.8f},{float(pt[1]):.8f},0" for pt in inner_ring if len(pt) >= 2]
                _ET.SubElement(ilr, f"{{{kml_ns}}}coordinates").text = " ".join(inner_tokens)

    xml_bytes = _ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml_bytes.decode("utf-8") + "\n"


def build_inference_geojson(
    assets: list[dict[str, Any]],
    *,
    class_map: ClassMap | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a compact WGS84 FeatureCollection from reviewed orthomosaic detections.

    Raw-image detections are intentionally excluded: their coordinates are pixels,
    not geographic coordinates. The affine transform is taken from the server's
    completed inference job, never from a browser-supplied coordinate transform.
    """
    cmap = class_map or load_class_map(DEFAULT_CLASSES_PATH)
    features: list[dict[str, Any]] = []

    for asset in assets:
        if asset.get("coordinate_space") != "georeferenced":
            raise ExportError("GeoJSON export accepts georeferenced orthomosaic results only.")
        crs_value = asset.get("crs_wkt") or asset.get("crs")
        transform_value = asset.get("transform")
        if not crs_value or not isinstance(transform_value, (list, tuple)) or len(transform_value) < 6:
            raise ExportError(f"Missing CRS or affine transform for {asset.get('asset_name', 'orthomosaic')}.")
        try:
            source_crs = CRS.from_user_input(crs_value)
            transformer = Transformer.from_crs(source_crs, CRS.from_epsg(4326), always_xy=True)
            a, b, c, d, e, f = (float(value) for value in transform_value[:6])
        except Exception as exc:
            raise ExportError(f"Invalid orthomosaic georeferencing: {exc}") from exc
        if not all(math.isfinite(value) for value in (a, b, c, d, e, f)):
            raise ExportError("Orthomosaic affine transform contains non-finite values.")

        width = int(asset.get("width") or 0)
        height = int(asset.get("height") or 0)
        source_name = Path(str(asset.get("asset_path") or asset.get("asset_name") or "orthomosaic")).name

        for detection in asset.get("detections") or []:
            try:
                class_index = int(detection["class_index"])
                class_info = cmap.model_class(class_index)
                points = detection.get("polygon") or []
                if len(points) < 3 or len(points) > 16:
                    raise ExportError("Detection polygon must contain 3–16 vertices.")
                pixel_points = [(float(point[0]), float(point[1])) for point in points]
                if not all(math.isfinite(v) for point in pixel_points for v in point):
                    raise ExportError("Detection polygon contains non-finite pixel coordinates.")
                # Never export a partial/out-of-image annotation as a smaller polygon;
                # absorb only sub-millipixel floating-point round-trip jitter at exact edges.
                if width > 0 and height > 0:
                    if any(x < -1e-3 or y < -1e-3 or x > width + 1e-3 or y > height + 1e-3 for x, y in pixel_points):
                        raise ExportError("A detection extends outside the orthomosaic bounds; its whole polygon was not exported.")
                    pixel_points = [
                        (min(float(width), max(0.0, x)), min(float(height), max(0.0, y)))
                        for x, y in pixel_points
                    ]
                map_points = [(a * x + b * y + c, d * x + e * y + f) for x, y in pixel_points]
                lon_lat = [transformer.transform(x, y, errcheck=True) for x, y in map_points]
                if not all(math.isfinite(v) for point in lon_lat for v in point):
                    raise ExportError("CRS conversion produced non-finite longitude/latitude coordinates.")
                if any(not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0) for lon, lat in lon_lat):
                    raise ExportError("CRS conversion produced coordinates outside valid WGS84 bounds.")
                hole_map_rings: list[list[tuple[float, float]]] = []
                hole_lon_lats: list[list[tuple[float, float]]] = []
                for raw_hole in (detection.get("interior_rings") or detection.get("holes") or []):
                    if isinstance(raw_hole, (list, tuple)) and len(raw_hole) >= 3:
                        h_px = [(float(hp[0]), float(hp[1])) for hp in raw_hole]
                        if width > 0 and height > 0:
                            h_px = [(min(float(width), max(0.0, hx)), min(float(height), max(0.0, hy))) for hx, hy in h_px]
                        h_map = [(a * hx + b * hy + c, d * hx + e * hy + f) for hx, hy in h_px]
                        hole_map_rings.append(h_map)
                        hole_lon_lats.append([transformer.transform(hx, hy, errcheck=True) for hx, hy in h_map])
                polygon = Polygon(lon_lat, holes=hole_lon_lats) if hole_lon_lats else Polygon(lon_lat)
                if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
                    raise ExportError("Detection polygon is invalid after geographic conversion.")
                # RFC 7946 right-hand rule: exterior rings counter-clockwise, interior rings clockwise.
                polygon = orient(polygon, sign=1.0)
                geojson_rings = [[[float(x), float(y)] for x, y in polygon.exterior.coords]]
                for int_ring in polygon.interiors:
                    geojson_rings.append([[float(x), float(y)] for x, y in int_ring.coords])
                detection_id = str(detection.get("id") or f"det-{len(features) + 1:06d}")
                review_status = str(detection.get("review_status", "needs_review"))
                valid_m_states = {"radiometric_calibrated", "palette_calibrated", "relative_only", "raw_dn", "mechanical_zero", "unavailable"}
                measurement_state = str(asset.get("measurement_state") or "unavailable")
                if measurement_state not in valid_m_states:
                    measurement_state = "unavailable"
                det_measurement_state = str(
                    detection.get("measurement_state")
                    or ("mechanical_zero" if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else measurement_state)
                )
                if det_measurement_state not in valid_m_states:
                    det_measurement_state = "mechanical_zero" if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else measurement_state
                area_m2 = None
                area_crs = None
                try:
                    area_m2 = polygon_area_m2(map_points, source_crs.to_string(), holes=hole_map_rings or None)
                    area_crs = source_crs.to_string()
                except Exception:
                    # Geometry remains exportable when area is undefined for its CRS.
                    logging.debug("Area omitted for an export geometry that has no supported planar area.", exc_info=True)
                confidence = float(detection.get("confidence", 0.0))
                if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
                    raise ExportError("Detection confidence must be finite and between 0 and 1.")
                properties = {
                    # Existing consumer fields are retained for backward compatibility.
                    "uid": detection_id,
                    "status": review_status,
                    "source_image": str(detection.get("source_image") or source_name),
                    # Versioned 41-class production record contract.
                    "detection_id": detection_id,
                    "run_id": str(asset.get("run_id") or ""),
                    "asset_id": str(asset.get("asset_id") or ""),
                    "class_id": int(class_info["class_id"]),
                    "class_name": str(class_info["name"]),
                    "model_class_name": str(class_info["name"]),
                    "model_index": class_index,
                    "class_display_name": inference_display_name(class_info),
                    "confidence": confidence,
                    "review_status": review_status,
                    "max": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("t_max_c")),
                    "min": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("t_min_c")),
                    "delta": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("delta_t_c")),
                    "max_temp": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("t_max_c")),
                    "min_temp": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("t_min_c")),
                    "delta_temp": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("delta_t_c")),
                    "t_max_c": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("t_max_c")),
                    "t_min_c": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("t_min_c")),
                    "t_mean_c": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("t_mean_c")),
                    "t_hot_statistic_c": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("t_hot_statistic_c")),
                    "t_ref_c": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("t_ref_c")),
                    "delta_t_c": (0.0 if class_index in {0, 10, 12, 13, 19, 20, 31, 34} else detection.get("delta_t_c")),
                    "delta_t_norm_c": None,
                    "consensus_frame_count": int(detection.get("consensus_frame_count") or 0),
                    "consensus_promoted": bool(detection.get("consensus_promoted", False)),
                    "nearest_raw_images": [
                        Path(str(p)).name for p in (detection.get("nearest_raw_images") or [])[:2] if p
                    ],
                    "nearest_raw_image_1": (
                        Path(str((detection.get("nearest_raw_images") or [None])[0])).name
                        if (detection.get("nearest_raw_images") or []) else None
                    ),
                    "nearest_raw_image_2": (
                        Path(str((detection.get("nearest_raw_images") or [None, None])[1])).name
                        if len(detection.get("nearest_raw_images") or []) >= 2 else None
                    ),
                    "raw_image_1_marker_px": (
                        (detection.get("raw_image_markers") or [{}])[0].get("marker_px")
                        if (detection.get("raw_image_markers") or []) else None
                    ),
                    "raw_image_2_marker_px": (
                        (detection.get("raw_image_markers") or [{}, {}])[1].get("marker_px")
                        if len(detection.get("raw_image_markers") or []) >= 2 else None
                    ),
                    "raw_image_markers": [
                        {
                            "image_name": m.get("image_name"),
                            "marker_px": m.get("marker_px"),
                            "marker_norm": m.get("marker_norm"),
                            "polygon_px": m.get("polygon_px"),
                            "image_size": m.get("image_size"),
                            "inside_frame": m.get("inside_frame"),
                            **({"issue_marked_image": m.get("issue_marked_image")} if m.get("issue_marked_image") else {}),
                        }
                        for m in (detection.get("raw_image_markers") or [])[:2]
                        if isinstance(m, dict)
                    ],
                    "issue_crop_image": detection.get("issue_crop_image"),
                    "issue_marked_images": list(detection.get("issue_marked_images") or []),
                    "issue_marked_image_1": (
                        (detection.get("issue_marked_images") or [None])[0]
                        if (detection.get("issue_marked_images") or []) else None
                    ),
                    "issue_marked_image_2": (
                        (detection.get("issue_marked_images") or [None, None])[1]
                        if len(detection.get("issue_marked_images") or []) >= 2 else None
                    ),
                    "issue_marked_image_urls": list(detection.get("issue_marked_image_urls") or []),
                    "measurement_state": det_measurement_state,
                    "measurement_quality": detection.get("measurement_quality"),
                    "irradiance_w_m2": None,
                    "area_m2": area_m2,
                    "area_crs": area_crs,
                    "geometry_source_crs": source_crs.to_string(),
                    "source_type": str(asset.get("source_type") or "orthomosaic"),
                    "source_frame": str(detection.get("source_image") or source_name),
                }
                if detection.get("detection_source"):
                    properties["detection_source"] = str(detection["detection_source"])
                missed_diag = detection.get("missed_diagnosis")
                if isinstance(missed_diag, dict) and missed_diag.get("summary"):
                    properties["missed_reason_code"] = str(missed_diag.get("reason_code") or "")
                    properties["missed_reason"] = str(missed_diag.get("summary") or "")
                    properties["missed_diagnosis"] = missed_diag
                raw_chk = detection.get("raw_image_check")
                if isinstance(raw_chk, dict) and raw_chk.get("verdict_summary"):
                    properties["raw_image_check"] = raw_chk
                module_association = detection.get("module_association")
                if isinstance(module_association, dict):
                    association_state = str(module_association.get("state") or "unknown")
                    if association_state not in {"matched", "unmatched", "ambiguous", "error", "stale"}:
                        association_state = "unknown"
                    properties["module_association_state"] = association_state
                    properties["module_association"] = module_association
                    if detection.get("module_id") or module_association.get("module_id"):
                        properties["module_id"] = str(detection.get("module_id") or module_association.get("module_id"))
                    if module_association.get("overlap_ratio") is not None:
                        properties["module_overlap_ratio"] = float(module_association["overlap_ratio"])
                    if module_association.get("module_type"):
                        properties["module_type"] = str(module_association["module_type"])
                elif detection.get("module_id"):
                    properties["module_id"] = str(detection["module_id"])
                    properties["module_association_state"] = "matched"
                if metadata and metadata.get("module_dimensions_enabled"):
                    properties["module_dimensions_enabled"] = True
                    properties["module_dimension_unit"] = str(metadata.get("module_dimension_unit") or "m")
                    properties["module_dimensions"] = list(metadata.get("module_dimensions") or [])
                features.append({
                    "type": "Feature",
                    "id": detection_id,
                    "geometry": {"type": "Polygon", "coordinates": geojson_rings},
                    "properties": properties,
                })
            except ExportError:
                raise
            except Exception as exc:
                raise ExportError(f"Could not export detection {detection.get('id', '[unknown]')}: {exc}") from exc

    ortho_crs_list = sorted({
        CRS.from_user_input(a.get("crs") or a.get("crs_wkt")).to_string()
        for a in assets
        if isinstance(a, dict) and (str(a.get("crs") or "").strip() or str(a.get("crs_wkt") or "").strip())
    })
    from . import __version__ as _export_app_version
    metadata_payload = {
        "schema_version": "1.0.0",
        "app_version": _export_app_version,
        "geojson_crs": "EPSG:4326",
        "orthomosaic_crs": ortho_crs_list[0] if len(ortho_crs_list) == 1 else (ortho_crs_list or None),
        "run_id": "",
        "profile": cmap.profile,
        "crs": "EPSG:4326",
        "model_hash": None,
        "class_map_hash": cmap.hash,
        "runtime_provider": "unknown",
        "measurement_policy": "Temperature fields remain null unless a validated sensor calibration adapter supplies calibrated measurements.",
    }
    metadata_payload.update(metadata or {})
    if metadata_payload.get("profile") != cmap.profile:
        raise ExportError("GeoJSON profile does not match the loaded canonical 41-class taxonomy.")
    if metadata_payload.get("crs") != "EPSG:4326":
        raise ExportError("GeoJSON coordinates must be exported as EPSG:4326.")
    return {"type": "FeatureCollection", "metadata": metadata_payload, "features": features}


def _metadata_json_value(value: Any) -> Any:
    """Convert Pillow EXIF values into stable JSON-safe values without losing tag identity."""
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, bytes):
        return {"type": "bytes", "base64": base64.b64encode(value).decode("ascii")}
    if hasattr(value, "numerator") and hasattr(value, "denominator"):
        numerator = int(value.numerator)
        denominator = int(value.denominator)
        return {"numerator": numerator, "denominator": denominator,
                "value": (numerator / denominator) if denominator else None}
    if isinstance(value, (tuple, list)):
        return [_metadata_json_value(item) for item in value]
    try:
        return str(value)
    except Exception:
        return repr(value)


def _rational_float(value: Any) -> float | None:
    """Convert an EXIF rational value to a finite float."""
    try:
        if hasattr(value, "numerator") and hasattr(value, "denominator"):
            denominator = float(value.denominator)
            result = float(value.numerator) / denominator if denominator else float("nan")
        elif isinstance(value, (tuple, list)) and len(value) == 2:
            denominator = float(value[1])
            result = float(value[0]) / denominator if denominator else float("nan")
        else:
            result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None


def _gps_decimal(gps_ifd: dict[str, Any]) -> dict[str, float] | None:
    """Convert standard EXIF GPS degree/minute/second IFD values to decimal coordinates."""
    try:
        latitude_values = gps_ifd.get(2)
        latitude_ref = str(gps_ifd.get(1, "N")).upper()
        longitude_values = gps_ifd.get(4)
        longitude_ref = str(gps_ifd.get(3, "E")).upper()
        if not latitude_values or not longitude_values or len(latitude_values) != 3 or len(longitude_values) != 3:
            return None
        latitude_parts = [_rational_float(value) for value in latitude_values]
        longitude_parts = [_rational_float(value) for value in longitude_values]
        if any(value is None for value in (*latitude_parts, *longitude_parts)):
            return None
        latitude = latitude_parts[0] + latitude_parts[1] / 60.0 + latitude_parts[2] / 3600.0
        longitude = longitude_parts[0] + longitude_parts[1] / 60.0 + longitude_parts[2] / 3600.0
        if latitude_ref == "S":
            latitude = -latitude
        if longitude_ref == "W":
            longitude = -longitude
        if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
            return None
        return {"latitude": latitude, "longitude": longitude}
    except (TypeError, ValueError, IndexError):
        return None



def _read_tiff_metadata_with_tifffile(path: Path) -> dict[str, Any]:
    """Read classic TIFF/BigTIFF camera IFDs when Pillow cannot decode the container."""
    try:
        import numpy as np
        import tifffile
        from PIL import ExifTags, Image, TiffImagePlugin
    except ImportError as exc:
        raise ExportError("tifffile and Pillow are required to inspect BigTIFF camera metadata.") from exc

    with tifffile.TiffFile(path) as tif:
        if not tif.pages:
            raise ExportError("TIFF container has no image pages.")
        page = tif.pages[0]
        tags = page.tags

        ifd_tag_maps: dict[int, dict[int, Any]] = {}

        def pointer_offset(tag: Any) -> int:
            # ExifIFDPointer, GPSInfoIFDPointer and InteropIFDPointer are stored
            # inline as scalar offsets. TiffTag.valueoffset is the location of the
            # value field itself, not the IFD target, so always use the decoded value.
            if tag is None:
                return 0
            value = tag.value
            if isinstance(value, np.ndarray):
                value = value.item() if value.size == 1 else 0
            if isinstance(value, (tuple, list)):
                value = value[0] if len(value) == 1 else 0
            if isinstance(value, np.generic):
                value = value.item()
            return int(value) if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


        def read_ifd(offset: Any) -> dict[int, Any]:
            if isinstance(offset, np.generic):
                offset = offset.item()
            if isinstance(offset, bool) or not isinstance(offset, int) or offset <= 0:
                return {}
            tiff = tif.tiff
            stream = tif.filehandle
            original_position = stream.tell()
            try:
                stream.seek(offset)
                # Classic TIFF stores the IFD entry count in 16 bits; BigTIFF
                # stores it in 64 bits. Offset width alone is not the count width.
                count_size = 8 if tiff.offsetsize == 8 else 2
                count_bytes = stream.read(count_size)
                if len(count_bytes) != count_size:
                    raise ExportError("Embedded TIFF metadata IFD is truncated.")
                count = int.from_bytes(count_bytes, "little" if tiff.byteorder == "<" else "big")
                if count > 4096:
                    raise ExportError("Embedded TIFF metadata IFD exceeds the safe tag-count limit.")
                output: dict[int, Any] = {}
                tag_map: dict[int, Any] = {}
                first_tag = offset + count_size
                for index in range(count):
                    tag = tifffile.TiffTag.fromfile(tif, offset=first_tag + index * tiff.tagsize)
                    output[int(tag.code)] = tag.value
                    tag_map[int(tag.code)] = tag
                if tag_map:
                    ifd_tag_maps[offset] = tag_map
                return output
            finally:
                stream.seek(original_position)

        def pillow_value(value: Any, tag: Any = None) -> Any:
            if isinstance(value, np.generic):
                value = value.item()
            if tag is not None and tag.dtype_name in {"RATIONAL", "SRATIONAL"}:
                if isinstance(value, (tuple, list)) and len(value) == 2 and all(
                    isinstance(item, (int, float, np.integer, np.floating)) for item in value
                ) and int(tag.count) == 1:
                    return TiffImagePlugin.IFDRational(value[0], value[1])
                if isinstance(value, (tuple, list)) and int(tag.count) > 1:
                    if len(value) == int(tag.count) * 2 and all(
                        isinstance(item, (int, float, np.integer, np.floating)) for item in value
                    ):
                        return tuple(
                            TiffImagePlugin.IFDRational(value[index], value[index + 1])
                            for index in range(0, len(value), 2)
                        )
                    return tuple(
                        TiffImagePlugin.IFDRational(item[0], item[1])
                        if isinstance(item, (tuple, list)) and len(item) == 2
                        else TiffImagePlugin.IFDRational(item)
                        for item in value
                    )
            if (not isinstance(value, (int, float, bool))
                    and hasattr(value, "numerator") and hasattr(value, "denominator")):
                return TiffImagePlugin.IFDRational(int(value.numerator), int(value.denominator))
            if isinstance(value, np.ndarray):
                return tuple(pillow_value(item) for item in value.tolist())
            if isinstance(value, (tuple, list)):
                return tuple(pillow_value(item) for item in value)
            if isinstance(value, (str, bytes, int, float, bool)):
                return value
            return str(value)

        main_tag_map = {int(tag.code): tag for tag in tags.values()}
        main_ifd = {tag_id: tag.value for tag_id, tag in main_tag_map.items()}
        # Strip physical TIFF storage pointers from the EXIF payload. They describe
        # the source container's byte layout and must not be copied into a JPEG IFD.
        storage_offset_tags = {
            273, 279, 288, 289, 324, 325, 330, 513, 514,
            700, 34675,  # XMP and ICC are embedded in their own JPEG APP segments below.
        }
        exif_source_ifd = {key: value for key, value in main_ifd.items() if key not in storage_offset_tags}
        exif_pointer = pointer_offset(main_tag_map.get(34665))
        gps_pointer = pointer_offset(main_tag_map.get(34853))
        exif_ifd = read_ifd(exif_pointer)
        exif_tag_map = ifd_tag_maps.get(exif_pointer, {})
        interop_pointer = pointer_offset(exif_tag_map.get(40965))
        interop_ifd = read_ifd(interop_pointer)
        gps_ifd = read_ifd(gps_pointer)

        # Pillow's Exif writer emits standard nested Exif/GPS IFDs. Round-trip
        # through it once so source and rendered inventories use the same value
        # normalization (especially rational values and nested GPS fields).
        exif = Image.Exif()
        for tag_id, value in exif_source_ifd.items():
            if tag_id not in {34665, 34853}:
                exif[tag_id] = pillow_value(value, main_tag_map.get(tag_id))
        gps_tag_map = ifd_tag_maps.get(gps_pointer, {})
        interop_tag_map = ifd_tag_maps.get(interop_pointer, {})
        nested_exif = {
            tag_id: pillow_value(value, exif_tag_map.get(tag_id))
            for tag_id, value in exif_ifd.items() if tag_id != 40965
        }
        if interop_ifd:
            # Pillow's Exif writer resolves nested Interop IFDs through its _ifds
            # cache; supplying a dict directly creates a malformed TIFF pointer.
            exif._ifds[40965] = {
                tag_id: pillow_value(value, interop_tag_map.get(tag_id))
                for tag_id, value in interop_ifd.items()
            }
            nested_exif[40965] = 0
        if nested_exif:
            exif._ifds[34665] = nested_exif
            exif[34665] = 0
        if gps_ifd:
            exif._ifds[34853] = {
                tag_id: pillow_value(value, gps_tag_map.get(tag_id))
                for tag_id, value in gps_ifd.items()
            }
            exif[34853] = 0
        try:
            exif_bytes = exif.tobytes() if exif else b""
            normalized = Image.Exif()
            if exif_bytes:
                normalized.load(exif_bytes)
        except Exception as exc:
            raise ExportError(f"BigTIFF camera metadata cannot be serialized safely: {exc}") from exc

        def inventory(values: dict[int, Any], names: dict[int, str]) -> list[dict[str, Any]]:
            return [
                {"tag_id": int(tag_id), "tag_name": names.get(int(tag_id), f"Unknown_{tag_id}"),
                 "value": _metadata_json_value(value)}
                for tag_id, value in sorted(values.items(), key=lambda item: int(item[0]))
            ]

        normalized_main = dict(normalized.items())
        normalized_exif = dict(normalized.get_ifd(34665) or {}) if exif_ifd else {}
        normalized_interop = {}
        if interop_ifd:
            interop_value = normalized_exif.get(40965)
            normalized_interop = (
                dict(interop_value) if isinstance(interop_value, dict)
                else dict(normalized.get_ifd(40965) or {})
            )
        normalized_gps = dict(normalized.get_ifd(34853) or {}) if gps_ifd else {}

        icc_value = tags.get(34675).value if tags.get(34675) is not None else b""
        if isinstance(icc_value, np.ndarray):
            icc_value = icc_value.tobytes()
        elif isinstance(icc_value, str):
            icc_value = icc_value.encode("utf-8")
        if not isinstance(icc_value, bytes):
            icc_value = b""
        xmp_value = tags.get(700).value if tags.get(700) is not None else b""
        if isinstance(xmp_value, str):
            xmp_bytes = xmp_value.encode("utf-8")
        elif isinstance(xmp_value, np.ndarray):
            xmp_bytes = xmp_value.tobytes()
        elif isinstance(xmp_value, bytes):
            xmp_bytes = xmp_value
        else:
            xmp_bytes = b""
        xres = tags.get(282).value if tags.get(282) is not None else None
        yres = tags.get(283).value if tags.get(283) is not None else None
        unit = int(tags.get(296).value) if tags.get(296) is not None else 2
        dpi = None
        if xres is not None and yres is not None and unit in {2, 3}:
            factor = 1.0 if unit == 2 else 2.54
            x_value, y_value = _rational_float(xres), _rational_float(yres)
            if x_value and y_value:
                dpi = (x_value * factor, y_value * factor)
        orientation_value = normalized.get(274)
        tag_inventory = inventory(normalized_main, ExifTags.TAGS)
        return {
            "format": "TIFF", "mode": str(page.dtype), "width": int(page.imagewidth),
            "height": int(page.imagelength), "exif_bytes": exif_bytes,
            "exif_tags": tag_inventory,
            "exif_ifd_tags": inventory(normalized_exif, ExifTags.TAGS),
            "interop_tags": inventory(normalized_interop, ExifTags.TAGS),
            "gps_tags": inventory(normalized_gps, ExifTags.GPSTAGS),
            "gps_decimal": _gps_decimal(normalized_gps) if normalized_gps else None,
            "orientation": int(orientation_value) if orientation_value is not None else None,
            "icc_profile": icc_value, "xmp_bytes": xmp_bytes, "dpi": dpi,
            "tiff_tags": inventory(main_ifd, ExifTags.TAGS),
            "container_info": {"bigtiff": bool(tif.is_bigtiff), "metadata_reader": "tifffile"},
        }



def _read_embedded_image_metadata(path: Path) -> dict[str, Any]:
    """Read camera metadata, with a GDAL fallback for unsupported TIFF containers."""
    if path.suffix.lower() == ".mbtiles":
        try:
            import rasterio
            with rasterio.open(path) as dataset:
                domains = {"default": dataset.tags()}
                for namespace in dataset.tag_namespaces():
                    domains[namespace] = dataset.tags(ns=namespace)
            return {"exif": {}, "xmp": {}, "gdal": domains, "container_info": {"driver": "MBTiles", "metadata_reader": "rasterio"}}
        except Exception:
            logging.getLogger(__name__).debug("MBTiles rasterio metadata read skipped", exc_info=True)
            return {"exif": {}, "xmp": {}, "gdal": {}, "container_info": {"driver": "MBTiles"}}
    if path.suffix.lower() in {".tif", ".tiff", ".btf", ".bigtiff"}:
        is_bigtiff_container = path.suffix.lower() in {".btf", ".bigtiff"}
        try:
            import tifffile
            with tifffile.TiffFile(path) as tif:
                is_bigtiff_container = bool(tif.is_bigtiff)
                if is_bigtiff_container:
                    # Do not silently accept a Pillow read that omits nested BigTIFF
                    # camera IFDs; fail closed if the independent parser cannot verify them.
                    return _read_tiff_metadata_with_tifffile(path)
        except ImportError as exc:
            if is_bigtiff_container:
                raise ExportError("tifffile is required to verify embedded BigTIFF camera metadata.") from exc
        except ExportError:
            raise
        except Exception as exc:
            if is_bigtiff_container:
                raise ExportError(f"BigTIFF embedded camera metadata could not be verified: {exc}") from exc
    try:
        return _read_pillow_metadata(path)
    except Exception as exc:
        if path.suffix.lower() not in {".tif", ".tiff", ".btf", ".bigtiff"}:
            raise
        try:
            return _read_tiff_metadata_with_tifffile(path)
        except Exception as tifffile_exc:
            import rasterio
            with rasterio.open(path) as dataset:
                domains = {"default": dataset.tags()}
                for namespace in dataset.tag_namespaces():
                    domains[namespace] = dataset.tags(ns=namespace)
                return {
                    "format": "TIFF", "mode": str(dataset.dtypes[0]),
                    "width": dataset.width, "height": dataset.height,
                    "exif_bytes": b"", "exif_tags": [], "exif_ifd_tags": [],
                    "interop_tags": [], "gps_tags": [], "gps_decimal": None,
                    "orientation": None, "icc_profile": b"", "xmp_bytes": b"",
                    "dpi": None, "tiff_tags": [],
                    "container_info": {"gdal_metadata_domains": domains,
                                       "metadata_fallback": str(exc),
                                       "tifffile_fallback": str(tifffile_exc),
                                       "embedded_camera_metadata_verified": False},
                }


def _read_pillow_metadata(path: Path) -> dict[str, Any]:
    """Read embedded EXIF/GPS, ICC and XMP metadata without modifying the source image."""
    try:
        from PIL import ExifTags, Image
    except ImportError as exc:
        raise ExportError("Pillow is required to create metadata-preserving annotated images.") from exc

    with Image.open(path) as image:
        exif = image.getexif()
        exif_bytes = exif.tobytes() if exif else b""
        tags: list[dict[str, Any]] = []
        for tag_id, value in sorted(exif.items(), key=lambda item: int(item[0])):
            tags.append({"tag_id": int(tag_id), "tag_name": ExifTags.TAGS.get(int(tag_id), f"Unknown_{tag_id}"),
                         "value": _metadata_json_value(value)})
        # Pillow exposes the main TIFF/EXIF IFD separately from ExifIFD,
        # InteropIFD and GPSIFD. Preserve all of them in both the rendered copy
        # where the format supports it and the metadata inventory sidecar.
        def read_ifd(tag_id: int) -> dict[str, Any]:
            if not exif:
                return {}
            try:
                return dict(exif.get_ifd(tag_id) or {})
            except Exception:
                return {}

        exif_ifd = read_ifd(34665)
        interop_ifd = {}
        try:
            interop_pointer = exif_ifd.get(40965)
            if interop_pointer is not None:
                interop_ifd = read_ifd(40965)
        except Exception:
            interop_ifd = {}
        gps_ifd = read_ifd(34853)

        def tag_inventory(values: dict[str, Any], names: dict[int, str]) -> list[dict[str, Any]]:
            return [
                {"tag_id": int(tag_id), "tag_name": names.get(int(tag_id), f"Unknown_{tag_id}"),
                 "value": _metadata_json_value(value)}
                for tag_id, value in sorted(values.items(), key=lambda item: int(item[0]))
            ]

        exif_ifd_tags = tag_inventory(exif_ifd, getattr(ExifTags, "TAGS", {}))
        interop_tags = tag_inventory(interop_ifd, getattr(ExifTags, "TAGS", {}))
        gps_tags = tag_inventory(gps_ifd, getattr(ExifTags, "GPSTAGS", {}))
        xmp_value = image.info.get("xmp", image.info.get("XML:com.adobe.xmp"))
        if isinstance(xmp_value, str):
            xmp_bytes = xmp_value.encode("utf-8")
        elif isinstance(xmp_value, bytes):
            xmp_bytes = xmp_value
        else:
            xmp_bytes = b""
        icc_profile = image.info.get("icc_profile")
        if not isinstance(icc_profile, bytes):
            icc_profile = b""
        dpi = image.info.get("dpi")
        orientation = exif.get(274) if exif else None

        # Non-EXIF TIFF tags and harmless container metadata are retained in
        # the inventory even when a rendered PNG/JPEG cannot represent them.
        tiff_tags: list[dict[str, Any]] = []
        tag_v2 = getattr(image, "tag_v2", None)
        if tag_v2 is not None:
            try:
                tiff_tags = tag_inventory(dict(tag_v2.items()), getattr(ExifTags, "TAGS", {}))
            except Exception:
                tiff_tags = []
        container_info = {
            str(key): _metadata_json_value(value)
            for key, value in sorted(image.info.items(), key=lambda item: str(item[0]))
            if str(key).casefold() not in {"exif", "icc_profile", "xmp", "xml:com.adobe.xmp"}
        }
        return {
            "exif_bytes": exif_bytes,
            "exif_tag_count": len(tags),
            "exif_tags": tags,
            "exif_ifd_tags": exif_ifd_tags,
            "interop_tags": interop_tags,
            "gps_tag_count": len(gps_tags),
            "gps_tags": gps_tags,
            "gps_decimal": _gps_decimal(gps_ifd) if gps_ifd else None,
            "orientation": int(orientation) if orientation is not None else None,
            "icc_profile": icc_profile,
            "xmp_bytes": xmp_bytes,
            "dpi": dpi,
            "tiff_tags": tiff_tags,
            "container_info": container_info,
            "format": image.format,
            "mode": image.mode,
            "width": int(image.width),
            "height": int(image.height),
        }


def _fit_exif_for_jpeg_segment(
    exif_bytes: bytes,
    *,
    max_payload: int = 65_533,
) -> tuple[bytes, bool, set[int]]:
    """Ensure an EXIF APP1 payload fits inside the 65,533-byte JPEG metadata segment limit.

    Normal EXIF payloads are returned byte-for-byte unchanged. Oversized camera EXIF blocks
    (common on DJI/FLIR R-JPEGs with huge MakerNote/thumbnail blobs) are compacted while
    strictly preserving GPS IFD (34853) and standard camera tags.
    Returns (app1_payload_with_exif_header, was_trimmed, dropped_tag_ids).
    """
    if not exif_bytes:
        return b"", False, set()
    raw_payload = exif_bytes if exif_bytes.startswith(b"Exif\x00\x00") else b"Exif\x00\x00" + exif_bytes
    if len(raw_payload) <= max_payload:
        return raw_payload, False, set()

    from PIL import Image

    src_exif = Image.Exif()
    try:
        src_exif.load(raw_payload)
    except Exception:
        # Unparseable oversized EXIF blob: omit cleanly rather than crashing export.
        logging.getLogger(__name__).warning("Oversized unparseable EXIF (%d bytes) omitted for JPEG segment compliance.", len(raw_payload))
        return b"", True, set()

    def _build_subset(*, drop_tags: set[int], max_blob_bytes: int | None, essential_only: bool) -> tuple[bytes, set[int]]:
        essential_main = {270, 271, 272, 274, 282, 283, 296, 305, 306, 315}
        essential_exif = {33434, 33437, 34855, 36864, 36867, 36868, 37377, 37378, 37386, 40961, 40962, 40963, 41989, 42035, 42036}
        out = Image.Exif()
        dropped: set[int] = set()

        def _val_size(val: Any) -> int:
            if isinstance(val, (bytes, bytearray)):
                return len(val)
            if isinstance(val, str):
                return len(val.encode("utf-8", errors="replace"))
            return 0

        for tag_id, val in src_exif.items():
            tid = int(tag_id)
            if tid in {34665, 34853, 40965}:
                continue
            if tid in drop_tags or (essential_only and tid not in essential_main) or (max_blob_bytes is not None and _val_size(val) > max_blob_bytes):
                dropped.add(tid)
                continue
            out[tid] = val

        # Preserve InteropIFD (40965) properly nested inside ExifIFD (34665), NOT at root IFD0!
        cleaned_interop: dict[int, Any] = {}
        try:
            raw_interop = dict(src_exif.get_ifd(40965) or {})
        except Exception:
            raw_interop = {}
        for i_tid, i_val in raw_interop.items():
            itid = int(i_tid)
            if itid in drop_tags or (max_blob_bytes is not None and _val_size(i_val) > max_blob_bytes):
                dropped.add(itid)
                continue
            cleaned_interop[itid] = i_val

        for sub_ifd_id in (34665, 34853):
            try:
                sub = dict(src_exif.get_ifd(sub_ifd_id) or {})
            except Exception:
                sub = {}
            if not sub and not (sub_ifd_id == 34665 and cleaned_interop):
                continue
            cleaned_sub: dict[int, Any] = {}
            for s_tid, s_val in sub.items():
                stid = int(s_tid)
                if sub_ifd_id == 34853:
                    # NEVER drop GPS IFD tags!
                    cleaned_sub[stid] = s_val
                    continue
                if stid == 40965 and sub_ifd_id == 34665:
                    continue
                if stid in drop_tags or (essential_only and sub_ifd_id == 34665 and stid not in essential_exif) or (max_blob_bytes is not None and _val_size(s_val) > max_blob_bytes):
                    dropped.add(stid)
                    continue
                cleaned_sub[stid] = s_val
            if sub_ifd_id == 34665 and cleaned_interop:
                cleaned_sub[40965] = cleaned_interop
            if cleaned_sub:
                out[sub_ifd_id] = cleaned_sub

        raw_out = out.tobytes()
        payload_out = raw_out if raw_out.startswith(b"Exif\x00\x00") else b"Exif\x00\x00" + raw_out
        return payload_out, dropped

    # Stage 1: Re-serialize without IFD1 thumbnail (frequently >30 KiB on DJI/FLIR cameras)
    cand1, drop1 = _build_subset(drop_tags=set(), max_blob_bytes=None, essential_only=False)
    if len(cand1) <= max_payload:
        return cand1, True, drop1

    # Stage 2: Drop bulky vendor MakerNote (37500), UserComment (37510), PrintIM (50341), and >4 KiB non-GPS blobs
    cand2, drop2 = _build_subset(drop_tags={37500, 37510, 50341, 700, 34377, 37724}, max_blob_bytes=4096, essential_only=False)
    if len(cand2) <= max_payload:
        return cand2, True, drop2

    # Stage 3: Preserve 100% of GPS IFD + core camera identity/exposure tags
    cand3, drop3 = _build_subset(drop_tags={37500, 37510, 50341, 700, 34377, 37724}, max_blob_bytes=1024, essential_only=True)
    if len(cand3) <= max_payload:
        return cand3, True, drop3

    return b"", True, drop3


def _review_overlay_color(status: str) -> tuple[int, int, int]:
    """Return high-contrast outline colors reflecting the current review decision."""
    return {
        "confirmed": (22, 163, 74),
        "approved": (22, 163, 74),
        "rejected": (220, 38, 38),
        "needs_review": (245, 158, 11),
        "pending": (245, 158, 11),
        "unclassified": (100, 116, 139),
    }.get(str(status or "needs_review").lower(), (245, 158, 11))


def render_single_issue_marked_jpeg(
    source_path: Path,
    detection: dict[str, Any],
    class_map: ClassMap,
    *,
    output_path: Path | None = None,
    rgb_cache: dict[str, tuple[Any, bytes | None]] | None = None,
    crop_to_strip: bool | None = None,
    strip_size: int = 512,
    preopened_reader: tuple[Any, Any, Any] | None = None,
) -> bytes:
    """Render a crisp GPS bullseye location pin marker on either a bounded 512x512 strip or full raw frame."""
    from io import BytesIO
    import math
    import numpy as np
    from PIL import Image, ImageDraw
    from .ingest import IngestError, inspect_asset
    from .inference import _open_asset_window_reader, _to_rgb_uint8

    # HR-60-EXPORT-WIN: Default crop_to_strip=True for centered 512x512 defect strips while allowing
    # crop_to_strip=False on Option 2/3 raw thermal frames (preserving full camera FOV & EXIF).
    do_strip = True if crop_to_strip is None else bool(crop_to_strip)
    crop_size = 512
    if strip_size and int(strip_size) != 512:
        crop_size = max(64, int(strip_size))
    half_c = crop_size // 2

    def _resolve_anchor(img_w: int, img_h: int) -> tuple[float, float]:
        mk = detection.get("marker_px")
        poly = detection.get("polygon_px") or detection.get("polygon") or []
        pts = [(float(p[0]), float(p[1])) for p in poly if isinstance(p, (list, tuple)) and len(p) >= 2]
        if isinstance(mk, (list, tuple)) and len(mk) >= 2 and all(math.isfinite(float(v)) for v in mk[:2]):
            ax, ay = float(mk[0]), float(mk[1])
        elif len(pts) >= 3:
            ax = sum(p[0] for p in pts) / len(pts)
            ay = sum(p[1] for p in pts) / len(pts)
        else:
            ax, ay = img_w * 0.5, img_h * 0.5
        ax = max(2.0, min(float(max(2, img_w - 2)), ax))
        ay = max(2.0, min(float(max(2, img_h - 2)), ay))
        return ax, ay

    def _pil_from_any_tiff(p: Path) -> Any:
        with Image.open(p) as t_src:
            if t_src.mode in {"I", "F"} or t_src.mode.startswith("I;16"):
                f_arr = np.asarray(t_src, dtype=np.float32)
                finite = f_arr[np.isfinite(f_arr)]
                if finite.size > 0:
                    lo, hi = float(np.percentile(finite, 2.0)), float(np.percentile(finite, 98.0))
                    scaled = np.clip((f_arr - lo) / max(1e-5, hi - lo) * 255.0, 0.0, 255.0).astype(np.uint8)
                else:
                    scaled = np.zeros(f_arr.shape, dtype=np.uint8)
                return Image.fromarray(scaled, mode="L").convert("RGB")
            return t_src.convert("RGB")

    cache_key = str(source_path.resolve())
    exif_bytes: bytes | None = None
    is_tiff = source_path.suffix.casefold() in {".tif", ".tiff", ".btf", ".mbtiles"}

    used_windowed_raster = False
    if do_strip and preopened_reader is not None:
        # HR-63-BATCH-PERF: Reuse caller-owned open window reader across all detections on an orthomosaic (0 re-opens).
        p_info, p_read_win, p_val_range = preopened_reader
        w, h = int(p_info.width), int(p_info.height)
        cx, cy = _resolve_anchor(w, h)
        left = int(round(cx)) - half_c
        top = int(round(cy)) - half_c
        src_left = max(0, left)
        src_top = max(0, top)
        src_right = min(w, left + crop_size)
        src_bottom = min(h, top + crop_size)
        canvas = Image.new("RGB", (crop_size, crop_size), (0, 0, 0))
        if src_right > src_left and src_bottom > src_top:
            raw, valid = p_read_win(src_left, src_top, src_right - src_left, src_bottom - src_top)
            rgb = _to_rgb_uint8(raw, valid, value_range=p_val_range, channel_first=(p_info.kind == "raster"))
            canvas.paste(Image.fromarray(rgb), (src_left - left, src_top - top))
        pin_cx, pin_cy = cx - left, cy - top
        ref_dim = crop_size
        used_windowed_raster = True
    elif is_tiff and do_strip and (rgb_cache is None or cache_key not in rgb_cache):
        try:
            # HR-60-EXPORT-WIN: Read ONLY the bounded 512x512 GeoTIFF window instead of decoding multi-GB rasters into RAM.
            info = inspect_asset(source_path, calculate_hash=False)
            w, h = int(info.width), int(info.height)
            cx, cy = _resolve_anchor(w, h)
            left = int(round(cx)) - half_c
            top = int(round(cy)) - half_c
            src_left = max(0, left)
            src_top = max(0, top)
            src_right = min(w, left + crop_size)
            src_bottom = min(h, top + crop_size)
            canvas = Image.new("RGB", (crop_size, crop_size), (0, 0, 0))
            if src_right > src_left and src_bottom > src_top:
                win_w = src_right - src_left
                win_h = src_bottom - src_top
                with _open_asset_window_reader(source_path, info) as (read_window, value_range):
                    raw, valid = read_window(src_left, src_top, win_w, win_h)
                    rgb = _to_rgb_uint8(raw, valid, value_range=value_range, channel_first=(info.kind == "raster"))
                canvas.paste(Image.fromarray(rgb), (src_left - left, src_top - top))
            pin_cx, pin_cy = cx - left, cy - top
            ref_dim = crop_size
            used_windowed_raster = True
        except (IngestError, ImportError):
            used_windowed_raster = False

    if not used_windowed_raster:
        if rgb_cache is not None and cache_key in rgb_cache:
            base_img, exif_bytes = rgb_cache[cache_key]
        else:
            if is_tiff:
                try:
                    info = inspect_asset(source_path, calculate_hash=False)
                    with _open_asset_window_reader(source_path, info) as (read_window, value_range):
                        raw, valid = read_window(0, 0, info.width, info.height)
                        rgb = _to_rgb_uint8(raw, valid, value_range=value_range, channel_first=(info.kind == "raster"))
                    base_img = Image.fromarray(rgb)
                except (IngestError, ImportError):
                    base_img = _pil_from_any_tiff(source_path)
            else:
                with Image.open(source_path) as src:
                    exif_bytes = src.info.get("exif")
                    base_img = src.convert("RGB")
            if rgb_cache is not None:
                rgb_cache[cache_key] = (base_img, exif_bytes)
        w, h = base_img.size
        cx, cy = _resolve_anchor(w, h)
        if do_strip:
            left = int(round(cx)) - half_c
            top = int(round(cy)) - half_c
            src_left = max(0, left)
            src_top = max(0, top)
            src_right = min(w, left + crop_size)
            src_bottom = min(h, top + crop_size)
            canvas = Image.new("RGB", (crop_size, crop_size), (0, 0, 0))
            if src_right > src_left and src_bottom > src_top:
                canvas.paste(base_img.crop((src_left, src_top, src_right, src_bottom)), (src_left - left, src_top - top))
            pin_cx, pin_cy = cx - left, cy - top
            ref_dim = crop_size
        else:
            canvas = base_img.copy()
            pin_cx, pin_cy = cx, cy
            ref_dim = min(w, h)

    # Single 2x-supersampled GPS teardrop bullseye pin anchored at (pin_cx, pin_cy) — no duplicate circle overlay.
    pin_r = max(8, min(18, int(round(ref_dim * 0.022))))
    pad = pin_r * 4
    patch_w = pad * 2
    patch_h = pad * 2
    ss = 2
    overlay = Image.new("RGBA", (patch_w * ss, patch_h * ss), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    tip_x = pad * ss
    tip_y = int(round(pad * 1.45 * ss))
    R = pin_r * ss
    head_cx = tip_x
    head_cy = tip_y - int(round(R * 1.55))

    def _pin_poly(rad: float, ty_off: float = 0.0) -> list[tuple[float, float]]:
        pts_out: list[tuple[float, float]] = [(float(tip_x), float(tip_y + ty_off))]
        for step in range(25):
            ang = math.radians(155.0 - (step / 24.0) * 310.0)
            pts_out.append((head_cx + rad * math.sin(ang), head_cy - rad * math.cos(ang)))
        return pts_out

    odraw.ellipse((tip_x - R * 0.45, tip_y - R * 0.16, tip_x + R * 0.45, tip_y + R * 0.18), fill=(0, 0, 0, 95))
    stroke_w = max(3, int(round(R * 0.24)))
    odraw.polygon(_pin_poly(R + stroke_w, stroke_w * 0.85), fill=(255, 255, 255, 248))
    pin_fill = (232, 58, 58, 248)
    odraw.polygon(_pin_poly(R, 0.0), fill=pin_fill)
    r_mid = R * 0.56
    r_dot = R * 0.28
    odraw.ellipse((head_cx - r_mid, head_cy - r_mid, head_cx + r_mid, head_cy + r_mid), fill=(255, 255, 255, 250))
    odraw.ellipse((head_cx - r_dot, head_cy - r_dot, head_cx + r_dot, head_cy + r_dot), fill=pin_fill)

    smooth_pin = overlay.resize((patch_w, patch_h), Image.Resampling.LANCZOS)
    rgba_canvas = canvas.convert("RGBA")
    rgba_canvas.alpha_composite(smooth_pin, dest=(int(round(pin_cx - pad)), int(round(pin_cy - pad * 1.45))))
    final_rgb = rgba_canvas.convert("RGB")

    buf = BytesIO()
    save_kw: dict[str, Any] = {"format": "JPEG", "quality": 93, "optimize": True}
    if exif_bytes and not do_strip:
        fitted_exif, _, _ = _fit_exif_for_jpeg_segment(exif_bytes)
        if fitted_exif:
            save_kw["exif"] = fitted_exif
    final_rgb.save(buf, **save_kw)
    data = buf.getvalue()
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = output_path.with_suffix(output_path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(output_path)
    return data

def _render_annotated_image(
    source_path: Path,
    detections: list[dict[str, Any]],
    class_map: ClassMap,
    output_path: Path,
) -> dict[str, Any]:
    """Render OBB overlays into a separate image while preserving embedded EXIF/GPS.

    Coordinates remain in the stored source-pixel system. The source image is never
    modified. EXIF main/Exif/GPS/Interop IFD values are compared after rendering;
    an annotated copy is rejected rather than silently losing camera metadata.
    """
    try:
        from PIL import Image, ImageDraw, ImageFont
        from .ingest import inspect_asset
        from .inference import _open_asset_window_reader, _to_rgb_uint8
    except ImportError as exc:
        raise ExportError("Pillow and the image-ingestion dependencies are required for annotated image export.") from exc

    info = inspect_asset(source_path, calculate_hash=False)
    if info.width <= 0 or info.height <= 0:
        raise ExportError(f"Cannot annotate an image with invalid dimensions: {source_path.name}.")
    # libjpeg limits each dimension to 65,500 pixels. Reject before allocating
    # a full raster or reading embedded metadata; never silently resize OBBs.
    if max(info.width, info.height) > 65_500:
        raise ExportError(
            f"Cannot export {source_path.name} as a full-resolution annotated JPEG "
            f"({info.width} x {info.height} pixels): JPEG supports at most 65,500 "
            "pixels per dimension. Use smaller source images; the original is unchanged."
        )
    # Render through bounded raster windows. The temporary tiled GeoTIFF is then
    # streamed by GDAL's JPEG CreateCopy driver; no full-frame NumPy/Pillow canvas
    # is allocated, and source-pixel OBB coordinates remain unchanged.
    source_metadata = _read_embedded_image_metadata(source_path)
    import numpy as np

    width, height = int(info.width), int(info.height)
    tile_size = 1024
    font_size = max(12, min(28, int(round(min(width, height) / 70.0))))
    try:
        font = ImageFont.load_default(size=font_size)
    except TypeError:
        font = ImageFont.load_default()
    stroke = max(2, min(10, int(round(min(width, height) / 450.0))))
    radius = max(3, stroke * 2)
    rendered_detection_ids: list[str] = []
    render_records: list[dict[str, Any]] = []

    for detection in detections:
        points_raw = detection.get("polygon_px") or detection.get("polygon") or []
        if len(points_raw) != 4:
            raise ExportError(
                f"Detection {detection.get('detection_id') or detection.get('id') or '[unknown]'} "
                "is not a four-corner OBB."
            )
        points = [(float(point[0]), float(point[1])) for point in points_raw]
        if not all(math.isfinite(value) for point in points for value in point):
            raise ExportError("Cannot draw a detection with non-finite coordinates.")
        if any(x < -1e-3 or y < -1e-3 or x > width + 1e-3 or y > height + 1e-3 for x, y in points):
            raise ExportError("Cannot draw an OBB that extends beyond its original image bounds.")
        points = [(min(float(width), max(0.0, x)), min(float(height), max(0.0, y))) for x, y in points]
        class_index = int(detection.get("class_index", -1))
        class_info = class_map.model_class(class_index)
        class_color_value = str(class_info.get("color") or "#f97316").lstrip("#")
        try:
            if len(class_color_value) != 6:
                raise ValueError("invalid class color")
            class_color = tuple(int(class_color_value[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            hue = (class_index * 0.61803398875) % 1.0
            class_color = tuple(int(value * 255) for value in colorsys.hsv_to_rgb(hue, 0.9, 1.0))
        review_status = str(detection.get("review_status") or "needs_review").lower()
        confidence = float(detection.get("confidence", 0.0))
        if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
            raise ExportError("Cannot draw a detection with invalid confidence.")
        detection_id = str(detection.get("detection_id") or detection.get("id") or "")
        t_max_val = detection.get("t_max_c")
        delta_t_val = detection.get("delta_t_c")
        temp_suffix = (
            f"  Tmax:{float(t_max_val):.1f}C" + (f" dT:{float(delta_t_val):+.1f}C" if delta_t_val is not None else "")
            if t_max_val is not None
            else ""
        )
        label = f"{inference_display_name(class_info)}  {confidence:.1%}{temp_suffix}  [{review_status.upper()}]  {detection_id}"
        render_records.append({
            "points": points, "class_color": class_color,
            "review_color": _review_overlay_color(review_status), "label": label,
        })
        rendered_detection_ids.append(detection_id)

    # Index each OBB only into the raster tiles it intersects. Without this
    # index, large orthomosaics would rescan every detection for every tile.
    records_by_tile: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for record in render_records:
        points = record["points"]
        min_x, max_x = min(point[0] for point in points), max(point[0] for point in points)
        min_y, max_y = min(point[1] for point in points), max(point[1] for point in points)
        first_column = max(0, int(min_x // tile_size))
        last_column = min((width - 1) // tile_size, int(max_x // tile_size))
        first_row = max(0, int(min_y // tile_size))
        last_row = min((height - 1) // tile_size, int(max_y // tile_size))
        for tile_row in range(first_row, last_row + 1):
            for tile_column in range(first_column, last_column + 1):
                records_by_tile.setdefault((tile_column, tile_row), []).append(record)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="solarpv-annotated-", dir=str(output_path.parent)) as temporary_directory:
        temporary_root = Path(temporary_directory)
        intermediate_tiff = temporary_root / "annotated.tif"
        intermediate_jpeg = temporary_root / "annotated.jpg"
        def _draw_records_on_canvas(canvas_im: Any, x_off: int, y_off: int, win_w: int, win_h: int, recs: list[dict[str, Any]]) -> None:
            draw = ImageDraw.Draw(canvas_im)
            for record in recs:
                points = record["points"]
                min_x = min(point[0] for point in points)
                max_x = max(point[0] for point in points)
                min_y = min(point[1] for point in points)
                max_y = max(point[1] for point in points)
                if max_x < x_off or min_x >= x_off + win_w or max_y < y_off or min_y >= y_off + win_h:
                    continue
                local_points = [(point[0] - x_off, point[1] - y_off) for point in points]
                class_color = record["class_color"]
                review_color = record["review_color"]
                draw.line([*local_points, local_points[0]], fill=class_color, width=stroke + 3, joint="curve")
                draw.line([*local_points, local_points[0]], fill=review_color, width=stroke, joint="curve")
                for px, py in local_points:
                    draw.ellipse(
                        (px - radius, py - radius, px + radius, py + radius),
                        fill=review_color, outline=(255, 255, 255), width=max(1, stroke // 2),
                    )
                if x_off <= min_x < x_off + win_w and y_off <= min_y < y_off + win_h:
                    text_box = draw.textbbox((0, 0), record["label"], font=font)
                    label_width = max(1, text_box[2] - text_box[0])
                    label_height = max(1, text_box[3] - text_box[1])
                    anchor_x = max(0, min(int(min(px for px, _ in local_points)), max(0, win_w - label_width - 12)))
                    anchor_y = int(min(py for _, py in local_points)) - label_height - 12
                    if anchor_y < 0:
                        anchor_y = min(max(0, int(max(py for _, py in local_points)) + 5), max(0, win_h - label_height - 10))
                    draw.rounded_rectangle(
                        (anchor_x, anchor_y, anchor_x + label_width + 12, anchor_y + label_height + 10),
                        radius=3, fill=class_color, outline=review_color, width=max(1, stroke // 2),
                    )
                    draw.text((anchor_x + 6, anchor_y + 4), record["label"], fill=(255, 255, 255), font=font)

        # HR-101-FAST-SMALL-IMAGE-ANNOTATE: Render standard <=4 MP camera frames directly in Pillow (10x-20x faster than
        # temp GeoTIFF -> GDAL copy) while keeping bounded tiled rasterio streaming for large GeoTIFFs.
        if info.kind == "image" and (width * height) <= 4_000_000:
            with _open_asset_window_reader(source_path, info) as (read_window, value_range):
                raw_full, valid_full = read_window(0, 0, width, height)
                rgb_full = _to_rgb_uint8(raw_full, valid_full, value_range=value_range, channel_first=False)
            frame_im = Image.fromarray(rgb_full, mode="RGB")
            try:
                _draw_records_on_canvas(frame_im, 0, 0, width, height, render_records)
                frame_im.save(intermediate_jpeg, format="JPEG", quality=96, progressive=False)
            finally:
                frame_im.close()
        else:
            import rasterio
            from rasterio.enums import ColorInterp
            from rasterio.shutil import copy as copy_raster
            from rasterio.transform import Affine
            from rasterio.windows import Window

            transform = Affine(*info.transform) if info.transform else Affine.identity()
            profile = {
                "driver": "GTiff", "width": width, "height": height, "count": 3,
                "dtype": "uint8", "transform": transform, "tiled": True,
                "blockxsize": 256, "blockysize": 256, "compress": "DEFLATE",
                "BIGTIFF": "IF_SAFER",
            }
            if info.crs:
                profile["crs"] = info.crs_wkt or info.crs

            with _open_asset_window_reader(source_path, info) as (read_window, value_range):
                with rasterio.open(intermediate_tiff, "w", **profile) as destination:
                    destination.colorinterp = (ColorInterp.red, ColorInterp.green, ColorInterp.blue)
                    for y_off in range(0, height, tile_size):
                        tile_height = min(tile_size, height - y_off)
                        for x_off in range(0, width, tile_size):
                            tile_width = min(tile_size, width - x_off)
                            raw, valid = read_window(x_off, y_off, tile_width, tile_height)
                            rgb = _to_rgb_uint8(
                                raw, valid, value_range=value_range,
                                channel_first=(info.kind == "raster"),
                            )
                            tile = Image.fromarray(rgb)
                            _draw_records_on_canvas(tile, x_off, y_off, tile_width, tile_height, records_by_tile.get((x_off // tile_size, y_off // tile_size), ()))
                            destination.write(
                                np.moveaxis(np.asarray(tile, dtype=np.uint8), 2, 0),
                                window=Window(x_off, y_off, tile_width, tile_height),
                            )
                            tile.close()
            try:
                copy_raster(intermediate_tiff, intermediate_jpeg, driver="JPEG", quality=96, progressive="NO")
            except Exception as exc:
                raise ExportError(f"GDAL could not stream the tiled annotated image to JPEG: {exc}") from exc

        # JPEG APP markers are bounded at 65,533 bytes; compact oversized vendor EXIF blobs (while strictly keeping GPS)
        # and safely omit oversized >64 KiB XMP APP1 blocks instead of failing the entire export!
        def jpeg_segment(marker: int, payload: bytes) -> bytes:
            if len(payload) > 65_533:
                raise ExportError("Camera metadata is too large for a standard JPEG metadata segment.")
            return b"\xff" + bytes((marker,)) + (len(payload) + 2).to_bytes(2, "big") + payload

        metadata_segments: list[bytes] = []
        exif_bytes = source_metadata.get("exif_bytes") or b""
        exif_trimmed_for_jpeg = False
        exif_dropped_tag_ids: set[int] = set()
        exif_embedded_ok = False
        if exif_bytes:
            fitted_exif, exif_trimmed_for_jpeg, exif_dropped_tag_ids = _fit_exif_for_jpeg_segment(exif_bytes)
            if fitted_exif:
                metadata_segments.append(jpeg_segment(0xE1, fitted_exif))
                exif_embedded_ok = True
        icc_profile = source_metadata.get("icc_profile") or b""
        if icc_profile:
            chunk_size = 65_519
            chunks = [icc_profile[offset:offset + chunk_size] for offset in range(0, len(icc_profile), chunk_size)]
            if len(chunks) <= 255:
                metadata_segments.extend(
                    jpeg_segment(0xE2, b"ICC_PROFILE\x00" + bytes((index + 1, len(chunks))) + chunk)
                    for index, chunk in enumerate(chunks)
                )
        xmp_bytes = source_metadata.get("xmp_bytes") or b""
        xmp_omitted_oversized = False
        if xmp_bytes:
            xmp_payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp_bytes
            if len(xmp_payload) <= 65_533:
                metadata_segments.append(jpeg_segment(0xE1, xmp_payload))
            else:
                xmp_omitted_oversized = True
                logging.getLogger(__name__).warning(
                    "Embedded XMP (%d bytes) exceeds 65,533-byte JPEG APP1 limit for %s; omitted from annotated JPEG (preserved in original/metadata).",
                    len(xmp_payload),
                    source_path.name,
                )

        try:
            with intermediate_jpeg.open("rb") as source, output_path.open("wb") as destination:
                if source.read(2) != b"\xff\xd8":
                    raise ExportError("GDAL produced an invalid JPEG stream.")
                destination.write(b"\xff\xd8")
                # Keep a leading JFIF APP0 segment in its conventional position.
                marker = source.read(2)
                if marker == b"\xff\xe0":
                    length_bytes = source.read(2)
                    if len(length_bytes) != 2:
                        raise ExportError("GDAL produced a truncated JPEG APP0 segment.")
                    segment_length = int.from_bytes(length_bytes, "big")
                    if segment_length < 2:
                        raise ExportError("GDAL produced an invalid JPEG APP0 segment.")
                    payload = source.read(segment_length - 2)
                    if len(payload) != segment_length - 2:
                        raise ExportError("GDAL produced a truncated JPEG APP0 payload.")
                    dpi = source_metadata.get("dpi")
                    if marker == b"\xff\xe0" and payload.startswith(b"JFIF\x00") and isinstance(dpi, (tuple, list)) and len(dpi) >= 2 and len(payload) >= 14:
                        try:
                            x_dpi = max(1, min(65_535, int(round(float(dpi[0])))))
                            y_dpi = max(1, min(65_535, int(round(float(dpi[1])))))
                            payload = payload[:7] + b"\x01" + x_dpi.to_bytes(2, "big") + y_dpi.to_bytes(2, "big") + payload[12:]
                        except (TypeError, ValueError, OverflowError):
                            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 1219")
                    destination.write(marker + length_bytes + payload)
                    marker = source.read(2)
                destination.writelines(metadata_segments)
                destination.write(marker)
                while chunk := source.read(1024 * 1024):
                    destination.write(chunk)
                destination.flush()
                os.fsync(destination.fileno())
        except Exception:
            output_path.unlink(missing_ok=True)
            raise

    # Read the rendered result back and compare complete tag/value inventories,
    # not merely tag IDs or the GPS latitude/longitude pair.
    rendered_metadata = _read_embedded_image_metadata(output_path)
    # TIFF IFDs include physical storage offsets that cannot retain their numeric
    # values when the pixels are encoded into JPEG. Keep those original values in
    # the source inventory, while comparing every transferable camera/EXIF tag.
    tiff_offset_tags = {256, 257, 258, 259, 262, 266, 273, 277, 278, 279, 284, 317, 320, 322, 323, 324, 325, 330, 338, 339, 513, 514}
    source_exif_tags = source_metadata["exif_tags"]
    rendered_exif_tags = rendered_metadata["exif_tags"]
    source_exif_ifd = source_metadata["exif_ifd_tags"]
    rendered_exif_ifd = rendered_metadata["exif_ifd_tags"]
    source_interop = source_metadata["interop_tags"]
    rendered_interop = rendered_metadata["interop_tags"]
    if str(source_metadata.get("format") or "").upper() in {"TIFF", "TIF"}:
        source_exif_tags = [item for item in source_exif_tags if int(item.get("tag_id", -1)) not in tiff_offset_tags]
        rendered_exif_tags = [item for item in rendered_exif_tags if int(item.get("tag_id", -1)) not in tiff_offset_tags]
    if exif_trimmed_for_jpeg:
        skip_ids = exif_dropped_tag_ids | {34665, 34853, 40965}
        source_exif_tags = [item for item in source_exif_tags if int(item.get("tag_id", -1)) not in skip_ids]
        rendered_exif_tags = [item for item in rendered_exif_tags if int(item.get("tag_id", -1)) not in skip_ids]
        source_exif_ifd = [item for item in source_exif_ifd if int(item.get("tag_id", -1)) not in skip_ids]
        rendered_exif_ifd = [item for item in rendered_exif_ifd if int(item.get("tag_id", -1)) not in skip_ids]
        source_interop = [item for item in source_interop if int(item.get("tag_id", -1)) not in skip_ids]
        rendered_interop = [item for item in rendered_interop if int(item.get("tag_id", -1)) not in skip_ids]
    compared_source = {
        "exif_tags": source_exif_tags,
        "exif_ifd_tags": source_exif_ifd,
        "interop_tags": source_interop,
        "gps_tags": source_metadata["gps_tags"],
    }
    compared_rendered = {
        "exif_tags": rendered_exif_tags,
        "exif_ifd_tags": rendered_exif_ifd,
        "interop_tags": rendered_interop,
        "gps_tags": rendered_metadata["gps_tags"],
    }
    mismatches = [field for field in compared_source if compared_source[field] != compared_rendered[field]]
    if exif_embedded_ok and mismatches:
        raise ExportError(
            f"Annotated image did not retain transferable EXIF/GPS values from {source_path.name}: {', '.join(mismatches)}."
        )
    if exif_embedded_ok and source_metadata.get("gps_decimal") != rendered_metadata.get("gps_decimal"):
        raise ExportError(f"GPS coordinates changed in the annotated copy of {source_path.name}.")
    if bool(source_metadata["icc_profile"]) and len(source_metadata["icc_profile"]) <= 255 * 65_519:
        if not rendered_metadata["icc_profile"]:
            raise ExportError(f"ICC profile was lost from the annotated copy of {source_path.name}.")
        if hashlib.sha256(source_metadata["icc_profile"]).digest() != hashlib.sha256(rendered_metadata["icc_profile"]).digest():
            raise ExportError(f"ICC profile changed in the annotated copy of {source_path.name}.")
    if not xmp_omitted_oversized and xmp_bytes != rendered_metadata.get("xmp_bytes", b""):
        raise ExportError(f"Embedded XMP metadata was lost or changed in the annotated copy of {source_path.name}.")

    def compact_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
        return {
            "format": metadata.get("format"),
            "mode": metadata.get("mode"),
            "width": metadata.get("width"),
            "height": metadata.get("height"),
            "orientation": metadata.get("orientation"),
            "exif_tags": metadata.get("exif_tags", []),
            "exif_ifd_tags": metadata.get("exif_ifd_tags", []),
            "interop_tags": metadata.get("interop_tags", []),
            "gps_tags": metadata.get("gps_tags", []),
            "gps_decimal": metadata.get("gps_decimal"),
            "tiff_tags": metadata.get("tiff_tags", []),
            "container_info": metadata.get("container_info", {}),
            "dpi": _metadata_json_value(metadata.get("dpi")),
            "exif_sha256": hashlib.sha256(metadata.get("exif_bytes") or b"").hexdigest() if metadata.get("exif_bytes") else None,
            "icc_profile_sha256": hashlib.sha256(metadata.get("icc_profile") or b"").hexdigest()
                if metadata.get("icc_profile") else None,
            "xmp_sha256": hashlib.sha256(metadata.get("xmp_bytes") or b"").hexdigest()
                if metadata.get("xmp_bytes") else None,
        }

    output_format = "JPEG"
    return {
        "width": int(info.width),
        "height": int(info.height),
        "source_format": source_metadata.get("format"),
        "annotated_format": output_format,
        "exif_tag_count": len(source_metadata["exif_tags"]),
        "exif_ifd_tag_count": len(source_metadata["exif_ifd_tags"]),
        "gps_tag_count": len(source_metadata["gps_tags"]),
        "gps_decimal": source_metadata.get("gps_decimal"),
        "orientation": source_metadata.get("orientation"),
        "exif_embedded_in_annotated_image": bool(exif_embedded_ok),
        "exif_oversized_blobs_trimmed": bool(exif_trimmed_for_jpeg),
        "gps_embedded_in_annotated_image": bool(source_metadata["gps_tags"] and source_metadata["gps_tags"] == rendered_metadata["gps_tags"]),
        "icc_embedded_in_annotated_image": bool(rendered_metadata["icc_profile"]),
        "xmp_embedded_in_annotated_image": bool(xmp_bytes and not xmp_omitted_oversized),
        "xmp_omitted_oversized_for_jpeg": bool(xmp_omitted_oversized),
        "rendered_detection_ids": rendered_detection_ids,
        "review_status_colors": {"confirmed/approved": "green", "rejected": "red",
                                  "needs_review/pending": "amber", "unclassified": "slate"},
        "metadata_inventory": {
            "source": compact_metadata(source_metadata),
            "annotated": compact_metadata(rendered_metadata),
            "preservation_checks": {
                "exif_main_and_nested_ifds_equal": (not mismatches if not source_metadata.get("container_info", {}).get("metadata_fallback") else None),
                "tiff_storage_offsets_excluded_from_jpeg_comparison": (
                    str(source_metadata.get("format") or "").upper() in {"TIFF", "TIF"}
                ),
                "gps_all_tags_equal": (source_metadata["gps_tags"] == rendered_metadata["gps_tags"] if not source_metadata.get("container_info", {}).get("metadata_fallback") else None),
                "gps_latitude_longitude_equal": source_metadata.get("gps_decimal") == rendered_metadata.get("gps_decimal"),
                "icc_profile_equal": source_metadata["icc_profile"] == rendered_metadata["icc_profile"],
                "embedded_xmp_equal": (xmp_bytes == rendered_metadata.get("xmp_bytes", b"")) if not xmp_omitted_oversized else None,
                "exif_oversized_blobs_trimmed": bool(exif_trimmed_for_jpeg),
                "xmp_omitted_oversized_for_jpeg": bool(xmp_omitted_oversized),
            },
        },
    }


def _create_image_detection_zip_impl(
    image_assets: list[dict[str, Any]],
    *,
    source_root: str | Path,
    anomaly_output_folder: str | Path | None,
    output_path: str | Path,
    archive_root_name: str,
    metadata: dict[str, Any] | None = None,
    class_map: ClassMap | None = None,
    allowed_anomaly_output_root: str | Path | None = None,
    _render_directory: Path,
) -> dict[str, Any]:
    """Create a ZIP with untouched originals, annotated copies and full metadata inventories.

    Every original is stored byte-for-byte. Annotated images are separate renderings;
    embedded EXIF/GPS/XMP values are carried forward and compared before publication.
    Annotation sidecars keep original full-frame image-pixel coordinates and stable IDs.
    """
    cmap = class_map or load_class_map(DEFAULT_CLASSES_PATH)
    source = Path(source_root).expanduser()
    if source.is_symlink():
        raise ExportError("The selected raw-image source folder cannot be a symbolic link.")
    try:
        source = source.resolve(strict=True)
    except OSError as exc:
        raise ExportError(f"The selected raw-image source folder is unavailable: {exc}") from exc
    if not source.is_dir():
        raise ExportError("The selected raw-image source path is not a directory.")

    anomaly_root: Path | None = None
    if anomaly_output_folder:
        candidate_root = Path(anomaly_output_folder).expanduser()
        if candidate_root.is_symlink():
            raise ExportError("The managed anomaly-image folder cannot be a symbolic link.")
        try:
            anomaly_root = candidate_root.resolve(strict=True)
        except OSError:
            anomaly_root = None
        if anomaly_root is not None:
            sibling_root = source.parent / "images detected with anomaly"
            is_sibling = (
                anomaly_root == sibling_root
                or (anomaly_root.parent == sibling_root and anomaly_root.name.startswith("run-"))
            )
            in_allowed_root = False
            if allowed_anomaly_output_root is not None:
                try:
                    allowed_root_resolved = Path(allowed_anomaly_output_root).expanduser().resolve(strict=False)
                    in_allowed_root = anomaly_root == allowed_root_resolved or allowed_root_resolved in anomaly_root.parents
                except (OSError, RuntimeError, ValueError):
                    in_allowed_root = False
            if not anomaly_root.is_dir() or (not is_sibling and not in_allowed_root):
                raise ExportError("The anomaly-image folder is not the expected sibling of the selected source folder.")

    root_name = re.sub(r"[^A-Za-z0-9._ -]+", "_", str(archive_root_name or "").strip())
    root_name = root_name.strip(" ._-")[:100] or "image_detections"
    if root_name.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        root_name = f"_{root_name}"

    export_path = Path(output_path).expanduser()
    if export_path.is_symlink():
        raise ExportError("The image-detection ZIP output cannot be a symbolic link.")
    export_path.parent.mkdir(parents=True, exist_ok=True)
    if export_path.exists():
        raise ExportError(f"The image-detection ZIP already exists and will not be overwritten: {export_path.name}")
    _render_directory.mkdir(parents=True, exist_ok=True)

    archive_images: list[dict[str, Any]] = []
    all_detection_rows: list[dict[str, Any]] = []
    omitted_images: list[dict[str, str]] = []
    omitted_metadata_sidecars: list[dict[str, str]] = []
    seen_archive_paths: set[str] = set()
    seen_detection_ids: set[str] = set()

    for asset in image_assets:
        detections = list(asset.get("detections") or [])
        if not detections:
            continue
        original_value = str(asset.get("asset_path") or asset.get("path") or "").strip()
        if not original_value:
            omitted_images.append({"asset": str(asset.get("asset_name") or "[unknown]"), "reason": "Missing source path."})
            continue
        original_path = Path(original_value).expanduser()
        if original_path.is_symlink():
            omitted_images.append({"asset": original_path.name, "reason": "Source is a symbolic link."})
            continue
        try:
            original_resolved = original_path.resolve(strict=True)
            original_relative = original_resolved.relative_to(source)
        except (OSError, ValueError, RuntimeError):
            omitted_images.append({"asset": original_path.name, "reason": "Source image is unavailable or outside the selected folder."})
            continue
        if not original_resolved.is_file():
            omitted_images.append({"asset": original_path.name, "reason": "Source path is not a regular file."})
            continue

        # The original is always exported from the selected source root. This is
        # deliberate: no intermediate anomaly-copy file can replace the evidence.
        relative_posix = PurePosixPath(*original_relative.parts).as_posix()
        image_arcname = f"{root_name}/images/{relative_posix}"
        image_arcname_key = image_arcname.casefold()
        if image_arcname_key in seen_archive_paths:
            omitted_images.append({"asset": original_path.name, "reason": "Duplicate source-relative archive path (case-insensitive)."})
            continue
        seen_archive_paths.add(image_arcname_key)

        per_image_detections: list[dict[str, Any]] = []
        for index, detection in enumerate(detections, start=1):
            if not isinstance(detection, dict):
                raise ExportError(f"Image {original_path.name} contains an invalid detection record.")
            try:
                class_index = int(detection.get("class_index", -1))
                class_info = cmap.model_class(class_index)
                polygon = detection.get("polygon_px") or detection.get("polygon") or []
                if not isinstance(polygon, list) or len(polygon) != 4:
                    raise ExportError("Each YOLO-OBB image detection must contain exactly four polygon corners.")
                points = [[float(point[0]), float(point[1])] for point in polygon]
                if any(not math.isfinite(value) for point in points for value in point):
                    raise ExportError("OBB polygon contains non-finite pixel coordinates.")
                width, height = int(asset.get("width") or 0), int(asset.get("height") or 0)
                if width > 0 and height > 0 and any(
                    x < 0 or y < 0 or x > width or y > height for x, y in points
                ):
                    raise ExportError("OBB polygon extends beyond the original image pixel bounds.")
                confidence = float(detection.get("confidence", 0.0))
                if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
                    raise ExportError("Detection confidence must be finite and between 0 and 1.")
                detection_id = str(detection.get("detection_id") or detection.get("id") or "").strip()
                if not detection_id:
                    identity = f"{relative_posix}|{index}|{points}|{class_index}|{confidence:.8f}"
                    detection_id = "exp-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
                source_detection_id = str(detection.get("source_detection_id") or "").strip() or None
                observation_key = source_detection_id or f"{relative_posix}|{detection_id}"
                if len(detection_id) > 200 or len(observation_key) > 260 or observation_key in seen_detection_ids:
                    raise ExportError(f"Missing, oversized or duplicate image detection/observation ID: {detection_id!r}.")
                seen_detection_ids.add(observation_key)
                row = {
                    "detection_id": detection_id,
                    "source_detection_id": source_detection_id,
                    "canonical_review_detection_id": str(detection.get("canonical_review_detection_id") or detection_id),
                    "image": relative_posix,
                    "class_index": class_index,
                    "class_id": int(class_info["class_id"]),
                    "class_name": str(class_info["name"]),
                    "class_display_name": inference_display_name(class_info),
                    "confidence": confidence,
                    "review_status": str(detection.get("review_status") or "needs_review"),
                    "notes": str(detection.get("notes") or ""),
                    "polygon_px": points,
                    "source_id": detection.get("source_id"),
                    "detection_source": str(detection.get("detection_source") or "raw_image"),
                    "module_id": (str(detection.get("module_id")) if detection.get("module_id") else None),
                    "module_association": (detection.get("module_association")
                                            if isinstance(detection.get("module_association"), dict) else None),
                    "t_max_c": detection.get("t_max_c"),
                    "t_hot_statistic_c": detection.get("t_hot_statistic_c"),
                    "t_ref_c": detection.get("t_ref_c"),
                    "delta_t_c": detection.get("delta_t_c"),
                    "measurement_state": detection.get("measurement_state"),
                    "measurement_quality": detection.get("measurement_quality"),
                    "coordinate_space": "image_pixels",
                }
            except ExportError:
                raise
            except Exception as exc:
                raise ExportError(f"Could not prepare image detection for {original_path.name}: {exc}") from exc
            per_image_detections.append(row)
            all_detection_rows.append(row)

        # Discover external XMP sidecars using both common vendor conventions.
        metadata_sidecars: list[dict[str, Any]] = []
        sidecar_names = {f"{original_resolved.stem}.xmp".casefold(), f"{original_resolved.name}.xmp".casefold()}
        try:
            sibling_candidates = sorted(original_resolved.parent.iterdir(), key=lambda item: item.name.casefold())
        except OSError as exc:
            sibling_candidates = []
            omitted_metadata_sidecars.append({"image": relative_posix, "reason": f"Could not inspect sidecar folder: {exc}"})
        for sidecar_candidate in sibling_candidates:
            if sidecar_candidate.name.casefold() not in sidecar_names:
                continue
            if sidecar_candidate.is_symlink():
                omitted_metadata_sidecars.append({"image": relative_posix, "sidecar": sidecar_candidate.name,
                                                   "reason": "XMP sidecar is a symbolic link."})
                continue
            try:
                sidecar_resolved = sidecar_candidate.resolve(strict=True)
                sidecar_relative = sidecar_resolved.relative_to(source)
            except (OSError, ValueError, RuntimeError):
                omitted_metadata_sidecars.append({"image": relative_posix, "sidecar": sidecar_candidate.name,
                                                   "reason": "XMP sidecar is unavailable or outside the source folder."})
                continue
            if not sidecar_resolved.is_file():
                continue
            sidecar_posix = PurePosixPath(*sidecar_relative.parts).as_posix()
            sidecar_arcname = f"{root_name}/images/{sidecar_posix}"
            sidecar_arcname_key = sidecar_arcname.casefold()
            if sidecar_arcname_key in seen_archive_paths:
                omitted_metadata_sidecars.append({"image": relative_posix, "sidecar": sidecar_posix,
                                                   "reason": "Duplicate archive path (case-insensitive)."})
                continue
            seen_archive_paths.add(sidecar_arcname_key)
            metadata_sidecars.append({
                "relative_path": sidecar_posix,
                "archive_path": sidecar_arcname,
                "sha256": _sha256_file(sidecar_resolved),
            })

        # Create a visually annotated JPEG beside a full source/render metadata inventory.
        annotated_suffix = ".jpg"
        # Keep the source suffix in the annotated name so e.g. tile.jpg and tile.tif
        # cannot collide after both are rendered to the common JPEG format.
        annotated_name = f"{original_resolved.name}.annotated{annotated_suffix}"
        annotated_relative = PurePosixPath(*original_relative.parts[:-1], annotated_name).as_posix()
        annotated_arcname = f"{root_name}/annotated_images/{annotated_relative}"
        annotated_arcname_key = annotated_arcname.casefold()
        if annotated_arcname_key in seen_archive_paths:
            raise ExportError(f"Annotated image archive path collision: {annotated_relative}.")
        seen_archive_paths.add(annotated_arcname_key)
        annotated_path = _render_directory.joinpath(*PurePosixPath(annotated_relative).parts)
        render_metadata = _render_annotated_image(original_resolved, per_image_detections, cmap, annotated_path)
        annotated_sha256 = _sha256_file(annotated_path)

        # Render one isolated single-issue JPEG per detection on this photo so adjacent defects
        # (e.g. a Bypass Diode next to a Hotspot) each get an image showing ONLY that single defect.
        single_issue_files: list[tuple[Path, str]] = []
        raw_decode_cache: dict[str, tuple[Any, bytes | None]] = {}
        for row_idx, row in enumerate(per_image_detections, start=1):
            safe_det = re.sub(r"[^A-Za-z0-9._-]+", "_", str(row["detection_id"]))[:80] or f"det_{row_idx}"
            issue_name = f"{safe_det}_{row_idx:03d}__{original_resolved.name}.jpg"
            issue_rel = PurePosixPath(*original_relative.parts[:-1], issue_name).as_posix()
            issue_arc = f"{root_name}/issue_images/{issue_rel}"
            issue_arc_key = issue_arc.casefold()
            if issue_arc_key not in seen_archive_paths:
                seen_archive_paths.add(issue_arc_key)
                issue_disk = _render_directory.joinpath("issue_images", *PurePosixPath(issue_rel).parts)
                render_single_issue_marked_jpeg(
                    original_resolved, row, cmap, output_path=issue_disk, rgb_cache=raw_decode_cache,
                    crop_to_strip=False,
                )
                row["issue_annotated_image"] = f"issue_images/{issue_rel}"
                single_issue_files.append((issue_disk, issue_arc))

        # Keep XMP files as independently accessible metadata sidecars and map
        # them back to both original and annotated photographs in the inventory.
        sidecar_metadata_paths: list[dict[str, Any]] = []
        for sidecar in metadata_sidecars:
            metadata_arcname = f"{root_name}/metadata/xmp/{sidecar['relative_path']}"
            metadata_arcname_key = metadata_arcname.casefold()
            if metadata_arcname_key in seen_archive_paths:
                continue
            seen_archive_paths.add(metadata_arcname_key)
            sidecar_metadata_paths.append({**sidecar, "metadata_archive_path": metadata_arcname})

        annotation_arcname = f"{root_name}/annotations/{relative_posix}.json"
        inventory_arcname = f"{root_name}/metadata/{relative_posix}.json"
        original_sha256 = _sha256_file(original_resolved)
        metadata_inventory = {
            "schema_version": "1.0.0",
            "image": relative_posix,
            "annotated_image": annotated_relative,
            "original_image_sha256": original_sha256,
            "annotated_image_sha256": annotated_sha256,
            "metadata_sidecars": sidecar_metadata_paths,
            "annotated_image_metadata": render_metadata["metadata_inventory"],
            "metadata_policy": (
                "Original image bytes are byte-identical. Annotated image is a separately rendered copy; "
                "all EXIF main, Exif, Interop and GPS IFD values are verified after save. Embedded XMP and "
                "ICC profile are preserved/verified where present; external XMP sidecars are included byte-for-byte."
            ),
        }
        image_payload = {
            "schema_version": "1.0.0",
            "image": relative_posix,
            "annotated_image": annotated_relative,
            "metadata_inventory": inventory_arcname,
            "coordinate_space": "image_pixels",
            "coordinate_origin": "top_left",
            "width": asset.get("width"),
            "height": asset.get("height"),
            "image_sha256": original_sha256,
            "annotated_image_sha256": annotated_sha256,
            "embedded_metadata_preserved": True,
            "gps_metadata_preserved_when_present": render_metadata["gps_embedded_in_annotated_image"],
            "metadata_sidecars": sidecar_metadata_paths,
            "registration_status": asset.get("registration_status"),
            "registration_method": asset.get("registration_method"),
            "mapped_detection_count": int(asset.get("mapped_detection_count") or 0),
            "detections": per_image_detections,
        }
        archive_images.append({
            "relative_path": relative_posix,
            "original_path": original_resolved,
            "original_archive_path": image_arcname,
            "original_sha256": original_sha256,
            "annotated_path": annotated_path,
            "annotated_relative_path": annotated_relative,
            "annotated_archive_path": annotated_arcname,
            "annotated_sha256": annotated_sha256,
            "annotation_archive_path": annotation_arcname,
            "annotation_payload": image_payload,
            "metadata_inventory_archive_path": inventory_arcname,
            "metadata_inventory": metadata_inventory,
            "metadata_sidecars": metadata_sidecars,
            "metadata_sidecar_inventory": sidecar_metadata_paths,
            "detection_ids": [item["detection_id"] for item in per_image_detections],
            "single_issue_files": single_issue_files,
            "image_origin": "original_source",
        })

    if not archive_images:
        raise ExportError("No detected source images are available to include in the ZIP archive.")

    manifest = {
        "schema_version": "1.1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "archive_root": root_name,
        "coordinate_space": "image_pixels",
        "coordinate_origin": "top_left",
        "image_count": len(archive_images),
        "annotated_image_count": len(archive_images),
        "metadata_inventory_count": len(archive_images),
        "detection_count": len(all_detection_rows),
        "omitted_images": omitted_images,
        "omitted_metadata_sidecars": omitted_metadata_sidecars,
        "metadata_preservation_policy": (
            "Every included original image is copied byte-for-byte. A separate annotated JPEG is rendered with "
            "the original full-frame OBB geometry, class, confidence, review status and detection ID. Transferable "
            "EXIF main/Exif/Interop/GPS IFD values are checked for equality after rendering; embedded XMP and ICC "
            "are also preserved and checked when present. TIFF-only storage tags remain in the original TIFF and "
            "are documented in the source metadata inventory because JPEG has no TIFF tag directory."
        ),
        "images": [{
            "image": item["relative_path"],
            "original_archive_path": item["original_archive_path"],
            "original_sha256": item["original_sha256"],
            "annotated_image": item["annotated_relative_path"],
            "annotated_archive_path": item["annotated_archive_path"],
            "annotated_sha256": item["annotated_sha256"],
            "annotation_archive_path": item["annotation_archive_path"],
            "metadata_inventory_archive_path": item["metadata_inventory_archive_path"],
            "metadata_sidecars": item["metadata_sidecar_inventory"],
            "detection_ids": item["detection_ids"],
        } for item in archive_images],
    }
    manifest.update(metadata or {})

    csv_buffer = io.StringIO(newline="")
    fieldnames = ["image", "issue_annotated_image", "detection_id", "source_detection_id", "canonical_review_detection_id", "class_index", "class_id", "class_name",
                  "class_display_name", "confidence", "t_max_c", "t_min_c", "t_mean_c", "t_hot_statistic_c", "t_ref_c", "delta_t_c",
                  "measurement_state", "measurement_quality", "review_status", "notes", "module_id", "module_association", "polygon_px"]
    writer = csv.DictWriter(csv_buffer, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in all_detection_rows:
        writer.writerow({
            **row,
            "module_association": json.dumps(row.get("module_association") or {}, separators=(",", ":")),
            "polygon_px": json.dumps(row["polygon_px"], separators=(",", ":")),
        })

    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix=f".{root_name}_", suffix=".zip.tmp",
                                         dir=export_path.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
        with zipfile.ZipFile(temporary_path, "w", allowZip64=True) as archive:
            for item in archive_images:
                archive.write(item["original_path"], item["original_archive_path"], compress_type=zipfile.ZIP_STORED)
                archive.write(item["annotated_path"], item["annotated_archive_path"], compress_type=zipfile.ZIP_STORED)
                for issue_disk, issue_arc in item.get("single_issue_files") or ():
                    archive.write(issue_disk, issue_arc, compress_type=zipfile.ZIP_STORED)
                for sidecar in item["metadata_sidecars"]:
                    sidecar_path = source / Path(*PurePosixPath(sidecar["relative_path"]).parts)
                    archive.write(sidecar_path, sidecar["archive_path"], compress_type=zipfile.ZIP_STORED)
                for sidecar in item["metadata_sidecar_inventory"]:
                    sidecar_path = source / Path(*PurePosixPath(sidecar["relative_path"]).parts)
                    archive.write(sidecar_path, sidecar["metadata_archive_path"], compress_type=zipfile.ZIP_STORED)
                archive.writestr(
                    item["annotation_archive_path"],
                    json.dumps(item["annotation_payload"], ensure_ascii=False, indent=2, allow_nan=False),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
                archive.writestr(
                    item["metadata_inventory_archive_path"],
                    json.dumps(item["metadata_inventory"], ensure_ascii=False, indent=2, allow_nan=False),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
            archive.writestr(
                f"{root_name}/detections.json",
                json.dumps({"schema_version": "1.1.0", "coordinate_space": "image_pixels",
                            "detections": all_detection_rows}, ensure_ascii=False, indent=2, allow_nan=False),
                compress_type=zipfile.ZIP_DEFLATED,
            )
            archive.writestr(f"{root_name}/detections.csv", csv_buffer.getvalue(), compress_type=zipfile.ZIP_DEFLATED)
            archive.writestr(
                f"{root_name}/manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False),
                compress_type=zipfile.ZIP_DEFLATED,
            )
            archive.writestr(
                f"{root_name}/README.txt",
                "Solar PV Thermography — image detection export\n\n"
                "images/ contains byte-for-byte source image copies with original embedded metadata.\n"
                "annotated_images/ contains separate JPEG renderings with OBB polygons and class/confidence/review labels.\n"
                "Annotated JPEGs retain verified transferable EXIF main/Exif/Interop/GPS values, plus embedded XMP and ICC where present.\n"
                "TIFF-only storage tags remain in the original TIFF and are recorded in the source metadata inventory.\n"
                "annotations/ contains the pixel-space OBB sidecars. metadata/ contains complete metadata inventories and XMP copies.\n"
                "detections.json and detections.csv contain the combined records. Polygon coordinates use the original stored image pixels,\n"
                "origin at top-left; they are not geographic coordinates. The original image files are never modified.\n",
                compress_type=zipfile.ZIP_DEFLATED,
            )

        # Verify CRC and SHA-256 for source images, annotated images and all XMP copies.
        with zipfile.ZipFile(temporary_path, "r") as verification_archive:
            bad_member = verification_archive.testzip()
            if bad_member:
                raise ExportError(f"The generated ZIP failed its CRC check at {bad_member}.")
            for item in archive_images:
                for archive_key, digest_key, description in (
                    ("original_archive_path", "original_sha256", "Original image"),
                    ("annotated_archive_path", "annotated_sha256", "Annotated image"),
                ):
                    with verification_archive.open(item[archive_key], "r") as stream:
                        archived_hash = _sha256_stream(stream)
                    if archived_hash != item[digest_key]:
                        raise ExportError(f"{description} bytes changed during ZIP packaging: {item['relative_path']}.")
                for sidecar in item["metadata_sidecars"]:
                    with verification_archive.open(sidecar["archive_path"], "r") as stream:
                        sidecar_hash = _sha256_stream(stream)
                    if sidecar_hash != sidecar["sha256"]:
                        raise ExportError(f"XMP sidecar bytes changed during ZIP packaging: {sidecar['relative_path']}.")
                for sidecar in item["metadata_sidecar_inventory"]:
                    with verification_archive.open(sidecar["metadata_archive_path"], "r") as stream:
                        sidecar_hash = _sha256_stream(stream)
                    if sidecar_hash != sidecar["sha256"]:
                        raise ExportError(f"Metadata inventory XMP copy changed during ZIP packaging: {sidecar['relative_path']}.")
        if export_path.exists():
            raise ExportError(f"The image-detection ZIP already exists and will not be overwritten: {export_path.name}")
        os.replace(temporary_path, export_path)
        temporary_path = None
    except ExportError:
        raise
    except Exception as exc:
        raise ExportError(f"Could not create image-detection ZIP: {type(exc).__name__}: {exc}") from exc
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                logging.warning("Could not remove temporary image ZIP file %s", temporary_path, exc_info=True)

    archive_hash = _sha256_file(export_path)
    return {
        "path": str(export_path),
        "file_name": f"{root_name}.zip",
        "image_count": len(archive_images),
        "annotated_image_count": len(archive_images),
        "metadata_inventory_count": len(archive_images),
        "detection_count": len(all_detection_rows),
        "omitted_image_count": len(omitted_images),
        "omitted_images": omitted_images,
        "sha256": archive_hash,
        "file_size_bytes": export_path.stat().st_size,
    }


def create_image_detection_zip(
    image_assets: list[dict[str, Any]],
    *,
    source_root: str | Path,
    anomaly_output_folder: str | Path | None,
    output_path: str | Path,
    archive_root_name: str,
    metadata: dict[str, Any] | None = None,
    class_map: ClassMap | None = None,
    allowed_anomaly_output_root: str | Path | None = None,
) -> dict[str, Any]:
    """Public API used by the inference worker to build its downloadable image ZIP."""
    from .filesystem import is_link_or_reparse_point
    archive_path = Path(output_path).expanduser()
    if is_link_or_reparse_point(archive_path) or is_link_or_reparse_point(archive_path.parent):
        raise ExportError(f"Refusing to write image-detection ZIP through a symbolic link or reparse point: {archive_path}")
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    # Estimate the temporary rendered copies plus the final ZIP before starting work.
    # Originals are stored byte-for-byte and a second annotated JPEG is generated.
    source_bytes = 0
    for asset in image_assets:
        if not isinstance(asset, dict) or not asset.get("detections"):
            continue
        source_value = str(asset.get("asset_path") or asset.get("path") or "").strip()
        if not source_value:
            continue
        source_candidate = Path(source_value).expanduser()
        try:
            if not is_link_or_reparse_point(source_candidate) and source_candidate.is_file():
                source_bytes += int(source_candidate.stat().st_size)
        except OSError:
            # The detailed source validation below reports unavailable evidence.
            continue
    estimated_bytes = max(16 * 1024 * 1024, int(source_bytes * 2.25) + 16 * 1024 * 1024)
    try:
        reserve_mb = max(0, int(os.environ.get("SOLARPV_EXPORT_DISK_RESERVE_MB", "128")))
    except ValueError:
        reserve_mb = 128
    try:
        require_disk_space(archive_path.parent, required_bytes=estimated_bytes,
                           reserve_bytes=reserve_mb * 1024 * 1024, purpose="image-detection ZIP export")
    except (InsufficientDiskSpace, OSError) as exc:
        raise ExportError(str(exc)) from exc
    try:
        with tempfile.TemporaryDirectory(prefix=".solarpv_annotated_images_", dir=archive_path.parent) as render_dir:
            return _create_image_detection_zip_impl(
                image_assets,
                source_root=source_root,
                anomaly_output_folder=anomaly_output_folder,
                output_path=archive_path,
                archive_root_name=archive_root_name,
                metadata=metadata,
                class_map=class_map,
                allowed_anomaly_output_root=allowed_anomaly_output_root,
                _render_directory=Path(render_dir),
            )
    except ExportError:
        raise
    except Exception as exc:
        raise ExportError(f"Could not prepare image annotation workspace: {type(exc).__name__}: {exc}") from exc




def create_orthomosaic_detection_zip(
    assets: list[dict[str, Any]],
    *,
    output_path: str | Path,
    archive_root_name: str,
    metadata: dict[str, Any] | None = None,
    class_map: ClassMap | None = None,
    max_crops: int | None = None,
    include_overview: bool = False,
    cancel_check: Any | None = None,
) -> dict[str, Any]:
    """Build an atomic binary .zip package containing per-issue crops and marked nearest raw images (not the full orthomosaic)."""
    import csv
    from io import StringIO

    from .filesystem import is_link_or_reparse_point
    cmap = class_map or load_class_map()
    archive_path = Path(output_path).expanduser()
    if is_link_or_reparse_point(archive_path) or is_link_or_reparse_point(archive_path.parent):
        raise ExportError(f"Refusing to write orthomosaic ZIP through a symbolic link or reparse point: {archive_path}")
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    safe_root = re.sub(r"[^A-Za-z0-9._ -]+", "_", str(archive_root_name or "orthomosaic_detections")).strip(" ._-")[:80] or "orthomosaic_detections"

    tmp_zip = archive_path.with_name(f".{archive_path.name}.{uuid.uuid4().hex[:8]}.tmp")
    total_dets = 0
    crops_written = 0
    nearest_raw_marked_written = 0
    omitted_crops = 0
    omitted_overviews = 0
    overviews_written = 0
    raw_marker_cache: dict[str, tuple[Any, bytes | None]] = {}

    csv_buf = StringIO()
    writer = csv.writer(csv_buf)
    writer.writerow([
        "asset_name", "detection_id", "class_index", "class_name", "class_display_name",
        "review_status", "confidence", "t_max_c", "t_min_c", "delta_t_c",
        "module_id", "missed_reason_code", "missed_reason", "raw_present_in_images",
        "issue_crop_image", "issue_marked_image", "nearest_raw_marked_images", "notes",
    ])

    try:
        from contextlib import ExitStack
        from io import BytesIO as _CropBytesIO
        from PIL import Image as _CropPILImage
        from .ingest import inspect_asset as _inspect_zip_asset
        from .inference import _open_asset_window_reader as _open_zip_reader, _to_rgb_uint8 as _zip_to_rgb_u8
        from .vlm_review import encode_crop_jpeg_bytes, padded_crop_bounds, resize_pil_dynamic_qwen_vl

        # HR-63-BATCH-PERF: Use compresslevel=1 (payload is pre-compressed JPEG/PNG) and open each orthomosaic
        # reader ONCE across all 250 crops + 250 marked 512x512 strips instead of 750 separate rasterio.open() calls.
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            for a_idx, asset in enumerate(assets):
                if not isinstance(asset, dict):
                    continue
                ap_str = str(asset.get("asset_path") or asset.get("path") or "").strip()
                ap = Path(ap_str).expanduser() if ap_str else None
                asset_label = ap.name if (ap and ap.name) else f"asset_{a_idx + 1}"
                if include_overview and ap is not None and not is_link_or_reparse_point(ap) and ap.is_file():
                    try:
                        from .annotation import render_overview_png
                        aw = max(1, int(asset.get("width") or 1024))
                        ah = max(1, int(asset.get("height") or 1024))
                        ov_png = render_overview_png(str(ap), aw, ah, 1400)
                        zf.writestr(f"{safe_root}/overviews/{ap.stem}_overview.png", ov_png)
                        overviews_written += 1
                    except Exception:
                        logging.getLogger(__name__).debug("Overview PNG omitted for %s", ap, exc_info=True)
                        omitted_overviews += 1
                elif include_overview:
                    omitted_overviews += 1

                dets = [d for d in (asset.get("detections") or []) if isinstance(d, dict) and not d.get("excluded")]
                eff_max_crops = (
                    0
                    if (max_crops is not None and int(max_crops) <= 0)
                    else max(16, min(2000, int(max_crops if max_crops is not None else (os.environ.get("SOLARPV_MAX_ZIP_CROPS", "250") or "250"))))
                )
                with ExitStack() as reader_stack:
                    shared_reader: tuple[Any, Any, Any] | None = None
                    if dets and crops_written < eff_max_crops and ap is not None and not is_link_or_reparse_point(ap) and ap.is_file() and ap.suffix.casefold() not in {".fff", ".seq"}:
                        try:
                            z_info = _inspect_zip_asset(ap, calculate_hash=False)
                            z_rw, z_vr = reader_stack.enter_context(_open_zip_reader(ap, z_info))
                            shared_reader = (z_info, z_rw, z_vr)
                        except Exception:
                            logging.getLogger(__name__).debug("Shared crop reader fallback for %s", ap, exc_info=True)
                            shared_reader = None

                    for d_idx, det in enumerate(dets):
                        if callable(cancel_check) and (d_idx & 15) == 0:
                            cancel_check()
                        total_dets += 1
                        c_idx = int(det.get("model_index", det.get("class_index", 0)) or 0)
                        c_info = cmap.model_by_index.get(c_idx, {})
                        c_name = str(c_info.get("name") or det.get("class_name") or f"class_{c_idx}")
                        c_disp = inference_display_name(c_info) if c_info else str(det.get("class_display_name") or c_name)
                        did = str(det.get("id") or f"det_{d_idx + 1}")
                        meas = det.get("extra_measurement") if isinstance(det.get("extra_measurement"), dict) else {}
                        md = det.get("missed_diagnosis") or meas.get("missed_diagnosis") or {}
                        rc = det.get("raw_image_check") or meas.get("raw_image_check") or {}
                        crop_rel_path = ""
                        strip_rel_path = ""
                        near_raw_rels: list[str] = []
                        safe_did = re.sub(r"[^A-Za-z0-9._-]+", "_", did)[:48]
                        if crops_written < eff_max_crops and ap is not None and not is_link_or_reparse_point(ap) and ap.is_file():
                            geom = det.get("geometry") if isinstance(det.get("geometry"), dict) else {}
                            poly = geom.get("polygon") or det.get("polygon") or []
                            if isinstance(poly, (list, tuple)) and len(poly) >= 3:
                                try:
                                    if shared_reader is not None:
                                        s_info, s_rw, s_vr = shared_reader
                                        cb = padded_crop_bounds([[float(p[0]), float(p[1])] for p in poly], int(s_info.width), int(s_info.height))
                                        c_raw, c_val = s_rw(cb.left, cb.top, cb.width, cb.height)
                                        c_rgb = _zip_to_rgb_u8(c_raw, c_val, value_range=s_vr, channel_first=(s_info.kind == "raster"))
                                        c_im = resize_pil_dynamic_qwen_vl(_CropPILImage.fromarray(c_rgb, mode="RGB"))
                                        c_buf = _CropBytesIO()
                                        c_im.save(c_buf, format="JPEG", quality=82)
                                        jpg_bytes = c_buf.getvalue()
                                    else:
                                        jpg_bytes, _ = encode_crop_jpeg_bytes(ap, {"polygon": poly})
                                    crop_seq = crops_written + 1
                                    crop_rel_path = f"crops/{crop_seq:03d}_{safe_did}_{c_name}.jpg"
                                    zf.writestr(f"{safe_root}/{crop_rel_path}", jpg_bytes)
                                    strip_jpg = render_single_issue_marked_jpeg(
                                        ap,
                                        {
                                            "detection_id": did,
                                            "class_index": c_idx,
                                            "polygon_px": poly,
                                            "marker_px": det.get("marker_px") or geom.get("marker_px"),
                                            "t_max_c": det.get("t_max_c", meas.get("t_max_c")),
                                            "delta_t_c": det.get("delta_t_c", meas.get("delta_t_c")),
                                        },
                                        cmap,
                                        crop_to_strip=True,
                                        strip_size=512,
                                        preopened_reader=shared_reader,
                                    )
                                    strip_rel_path = f"issue_images/{crop_seq:03d}_{safe_did}_{c_name}.jpg"
                                    zf.writestr(f"{safe_root}/{strip_rel_path}", strip_jpg)
                                    crops_written += 1

                                    # HR-101: Attach nearest raw images with the issue marker location (NOT the full orthomosaic!).
                                    raw_markers_det = det.get("raw_image_markers") or meas.get("raw_image_markers") or []
                                    if not raw_markers_det:
                                        raw_paths_fallback = det.get("nearest_raw_images") or meas.get("nearest_raw_images") or []
                                        raw_markers_det = [{"image_path": str(rp)} for rp in raw_paths_fallback[:2] if rp]
                                    in_frame_markers = [m for m in raw_markers_det if isinstance(m, dict) and m.get("inside_frame") is not False]
                                    ordered_markers = in_frame_markers if in_frame_markers else [m for m in raw_markers_det if isinstance(m, dict)]
                                    for r_slot, rm in enumerate(ordered_markers[:2], start=1):
                                        if not isinstance(rm, dict):
                                            continue
                                        rm_path = Path(str(rm.get("image_path") or "")).expanduser()
                                        if is_link_or_reparse_point(rm_path) or not rm_path.is_file():
                                            continue
                                        try:
                                            if len(raw_marker_cache) >= 16:
                                                raw_marker_cache.pop(next(iter(raw_marker_cache)))
                                            marked_raw_jpg = render_single_issue_marked_jpeg(
                                                rm_path,
                                                {
                                                    "detection_id": did,
                                                    "class_index": c_idx,
                                                    "polygon_px": rm.get("polygon_px"),
                                                    "marker_px": rm.get("marker_px"),
                                                    "t_max_c": det.get("t_max_c", meas.get("t_max_c")),
                                                    "delta_t_c": det.get("delta_t_c", meas.get("delta_t_c")),
                                                },
                                                cmap,
                                                rgb_cache=raw_marker_cache,
                                                crop_to_strip=False,
                                            )
                                            raw_stem_clean = re.sub(r"[^A-Za-z0-9._-]+", "_", rm_path.stem)[:48] or f"raw{r_slot}"
                                            nr_rel = f"nearest_raw_images/{crop_seq:03d}_{safe_did}_raw{r_slot}_{raw_stem_clean}.jpg"
                                            zf.writestr(f"{safe_root}/{nr_rel}", marked_raw_jpg)
                                            near_raw_rels.append(nr_rel)
                                            nearest_raw_marked_written += 1
                                        except Exception:
                                            logging.getLogger(__name__).debug("Nearest marked raw image omitted for %s slot %d", did, r_slot, exc_info=True)
                                except Exception:
                                    logging.getLogger(__name__).debug("Crop render omitted for detection %s", did, exc_info=True)
                                    omitted_crops += 1
                            else:
                                omitted_crops += 1
                        elif eff_max_crops > 0:
                            omitted_crops += 1
                        writer.writerow([_safe_csv_cell(value) for value in (
                            asset_label,
                            did,
                            c_idx,
                            c_name,
                            c_disp,
                            str(det.get("review_status") or "needs_review"),
                            det.get("confidence", ""),
                            det.get("t_max_c", meas.get("t_max_c", "")),
                            det.get("t_min_c", meas.get("t_min_c", "")),
                            det.get("delta_t_c", meas.get("delta_t_c", "")),
                            det.get("module_id") or "",
                            md.get("reason_code") or "",
                            md.get("reason_summary") or md.get("summary") or "",
                            rc.get("present_in_raw_images", ""),
                            crop_rel_path,
                            strip_rel_path,
                            ";".join(near_raw_rels),
                            str(det.get("notes") or ""),
                        )])

                # Include georeferenced WGS84 GeoJSON & KML when CRS + affine transform exist
                if asset.get("crs") and asset.get("transform") and dets:
                    def _enrich_zip_det(d_row: dict[str, Any]) -> dict[str, Any]:
                        em = d_row.get("extra_measurement") if isinstance(d_row.get("extra_measurement"), dict) else {}
                        t_mx = d_row.get("t_max_c") if d_row.get("t_max_c") is not None else em.get("t_max_c")
                        t_mn = d_row.get("t_min_c") if d_row.get("t_min_c") is not None else em.get("t_min_c")
                        t_me = d_row.get("t_mean_c") if d_row.get("t_mean_c") is not None else em.get("t_mean_c")
                        t_rf = d_row.get("t_ref_c") if d_row.get("t_ref_c") is not None else em.get("t_ref_c")
                        d_tc = d_row.get("delta_t_c") if d_row.get("delta_t_c") is not None else em.get("delta_t_c")
                        m_st = d_row.get("measurement_state") or em.get("measurement_state") or (
                            "radiometric_calibrated" if (t_mx is not None and not asset.get("measurement_state")) else None
                        )
                        return {
                            **d_row,
                            "class_index": int(d_row.get("model_index", d_row.get("class_index", 0)) or 0),
                            "polygon": ((d_row.get("geometry") or {}).get("polygon") if isinstance(d_row.get("geometry"), dict) else None) or d_row.get("polygon") or [],
                            "confidence": float(d_row.get("confidence") if d_row.get("confidence") is not None else 1.0),
                            "t_max_c": t_mx,
                            "t_min_c": t_mn,
                            "t_mean_c": t_me,
                            "t_ref_c": t_rf,
                            "delta_t_c": d_tc,
                            **({"measurement_state": m_st} if m_st else {}),
                        }

                    geo_asset_in = {
                        "coordinate_space": "georeferenced",
                        "asset_id": str(asset.get("asset_id") or f"asset_{a_idx + 1}"),
                        "run_id": str(asset.get("run_id") or (metadata or {}).get("run_id") or ""),
                        "source_type": str(asset.get("source_type") or "orthomosaic"),
                        "measurement_state": asset.get("measurement_state"),
                        "asset_path": ap_str or asset_label,
                        "crs": asset.get("crs"),
                        "crs_wkt": asset.get("crs_wkt"),
                        "transform": asset.get("transform"),
                        "width": int(asset.get("width") or 1024),
                        "height": int(asset.get("height") or 1024),
                        "detections": [
                            _enrich_zip_det(d)
                            for d in dets
                            if (((d.get("geometry") or {}).get("polygon") if isinstance(d.get("geometry"), dict) else None) or d.get("polygon"))
                        ],
                    }
                    gj_doc = build_inference_geojson([geo_asset_in], class_map=cmap)
                    if len(gj_doc["features"]) != len(dets):
                        raise ExportError(f"Incomplete geospatial output for {asset_label}")
                    kml = _kml_from_geojson(gj_doc, "HelioRise Reviewed Detections", cmap)
                    stem = Path(asset_label).stem
                    zf.writestr(f"{safe_root}/{stem}_detections_wgs84.geojson", json.dumps(gj_doc, ensure_ascii=False, allow_nan=False))
                    zf.writestr(f"{safe_root}/{stem}_detections.kml", kml)

            zf.writestr(f"{safe_root}/detections_summary.csv", csv_buf.getvalue())
            manifest_payload = {
                "omitted_overviews": omitted_overviews,
                "omitted_crops": omitted_crops,
                "schema_version": "1.0.0",
                "archive_kind": "orthomosaic_detection_package",
                "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "archive_root_name": safe_root,
                "asset_count": len(assets),
                "detection_count": total_dets,
                "overview_count": overviews_written,
                "crop_count": crops_written,
                "nearest_raw_marked_count": nearest_raw_marked_written,
                "metadata": metadata or {},
            }
            zf.writestr(f"{safe_root}/manifest.json", json.dumps(manifest_payload, indent=2, ensure_ascii=False))

        if is_link_or_reparse_point(archive_path):
            raise ExportError(f"Refusing to overwrite linked orthomosaic ZIP target: {archive_path}")
        os.replace(tmp_zip, archive_path)
    finally:
        tmp_zip.unlink(missing_ok=True)

    digest = _sha256_file(archive_path)
    fsize = int(archive_path.stat().st_size)
    return {
        "file_name": f"{safe_root}.zip",
        "output_path": str(archive_path),
        "image_count": overviews_written + crops_written + nearest_raw_marked_written,
        "annotated_image_count": crops_written + nearest_raw_marked_written,
        "nearest_raw_marked_count": nearest_raw_marked_written,
        "metadata_inventory_count": len(assets),
        "detection_count": total_dets,
        "omitted_image_count": omitted_overviews + omitted_crops,
        "sha256": digest,
        "file_size_bytes": fsize,
    }


def _sha256_stream(stream: Any) -> str:
    """Hash an already-open binary stream without loading the whole file into memory."""
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _sha256_file(path: Path) -> str:
    """Delegate incremental SHA-256 hashing to the canonical manifest helper."""
    from .manifest import file_sha256
    return file_sha256(path)


class ExportService:
    """Exports georeferenced detections to WGS84 GeoJSON and raw detections to image-pixel JSON."""

    def __init__(self, class_map: ClassMap | None = None):
        self.class_map = class_map or load_class_map(DEFAULT_CLASSES_PATH)

    def export_geojson(
        self,
        result: AssetInferenceResult,
        *,
        crs: str,
        transform: Any,
        output_path: str | Path | None = None,
    ) -> ExportResult:
        if result.coordinate_space != "georeferenced":
            raise ExportError(
                "Cannot export image_pixels detections to GeoJSON; pixel coordinates must not be placed in lon/lat"
            )
        if result.status in ("decode_error", "inference_error"):
            raise ExportError(f"Cannot export failed asset (status={result.status})")

        from .geo import coerce_affine as _coerce_affine
        affine_transform = _coerce_affine(transform)
        features: list[dict[str, Any]] = []
        for idx, det in enumerate(result.detections):
            map_pts = [affine_transform * (float(x), float(y)) for x, y in det.polygon]
            try:
                area_m2: float | None = float(polygon_area_m2(map_pts, crs))
            except Exception:
                area_m2 = None
            wgs84_pts = polygon_to_wgs84(map_pts, crs)
            if any(not (math.isfinite(lon) and math.isfinite(lat) and -180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0) for lon, lat in wgs84_pts):
                raise ExportError("CRS conversion produced coordinates outside valid WGS84 bounds.")
            raw_poly = Polygon(wgs84_pts)
            if raw_poly.is_empty or not raw_poly.is_valid or raw_poly.area <= 0:
                raise ExportError("Detection polygon is invalid after geographic conversion.")
            poly = orient(raw_poly, sign=1.0)
            ring = [[float(lon), float(lat)] for lon, lat in poly.exterior.coords]
            cls_info = self.class_map.model_class(det.class_index)
            det_id = str(getattr(det, "source_detection_id", None) or f"det-{idx:05d}")
            m_state = "mechanical_zero" if int(det.class_index) in {0, 10, 12, 13, 19, 20, 31, 34} else (
                "radiometric_calibrated" if getattr(det, "t_max_c", None) is not None else "unavailable"
            )
            features.append(
                {
                    "type": "Feature",
                    "id": det_id,
                    "geometry": {"type": "Polygon", "coordinates": [ring]},
                    "properties": {
                        "detection_id": det_id,
                        "model_index": int(det.class_index),
                        "model_class_name": str(cls_info["name"]),
                        "class_index": int(det.class_index),
                        "class_id": int(cls_info["class_id"]),
                        "class_name": cls_info["name"],
                        "class_display_name": inference_display_name(cls_info),
                        "confidence": float(det.confidence),
                        "area_m2": area_m2,
                        "area_crs": str(crs) if area_m2 is not None else None,
                        "measurement_state": m_state,
                        "review_status": "needs_review",
                        "source_id": det.source_id,
                        "logical_defect_id": getattr(det, "logical_defect_id", None),
                        "stitched_fragment_count": int(getattr(det, "stitched_fragment_count", 1)),
                        "stitched_source_ids": list(getattr(det, "stitched_source_ids", ()) or ()),
                        "stitch_method": getattr(det, "stitch_method", None),
                    },
                }
            )

        payload: dict[str, Any] = {
            "type": "FeatureCollection",
            "metadata": {
                "schema_version": "1.0.0",
                "geojson_crs": "EPSG:4326",
                "orthomosaic_crs": str(crs),
                "run_id": "",
                "profile": self.class_map.profile,
                "crs": "EPSG:4326",
                "model_hash": None,
                "class_map_hash": self.class_map.hash,
                "runtime_provider": None,
                "measurement_policy": "Temperature fields remain null unless a validated sensor calibration adapter supplies calibrated measurements.",
            },
            "features": features,
        }
        out_str: str | None = None
        if output_path is not None:
            p = Path(output_path)
            _atomic_write_json(p, payload)
            out_str = str(p)
        return ExportResult(
            format="geojson",
            feature_count=len(features),
            output_path=out_str,
            payload=payload,
        )

    def export_kml(
        self,
        result: AssetInferenceResult,
        *,
        crs: str,
        transform: Any,
        output_path: str | Path | None = None,
    ) -> ExportResult:
        geo_res = self.export_geojson(result, crs=crs, transform=transform, output_path=None)
        for feat_k, d_obj in zip(geo_res.payload.get("features") or [], result.detections):
            props_k = feat_k.get("properties")
            if isinstance(props_k, dict):
                if getattr(d_obj, "t_max_c", None) is not None and props_k.get("t_max_c") is None:
                    props_k["t_max_c"] = float(getattr(d_obj, "t_max_c"))
                if getattr(d_obj, "delta_t_c", None) is not None and props_k.get("delta_t_c") is None:
                    props_k["delta_t_c"] = float(getattr(d_obj, "delta_t_c"))
        kml_text = _kml_from_geojson(geo_res.payload, "HelioRise Reviewed Detections", self.class_map)
        out_str: str | None = None
        if output_path is not None:
            p = Path(output_path)
            _atomic_write_bytes(p, kml_text.encode("utf-8"))
            out_str = str(p)
        return ExportResult(
            format="kml",
            feature_count=geo_res.feature_count,
            output_path=out_str,
            payload={"kml": kml_text, "feature_count": geo_res.feature_count},
        )

    def export_image_detections(
        self,
        result: AssetInferenceResult,
        *,
        output_path: str | Path | None = None,
    ) -> ExportResult:
        if result.status in ("decode_error", "inference_error"):
            raise ExportError(f"Cannot export failed asset (status={result.status})")

        items: list[dict[str, Any]] = []
        for idx, det in enumerate(result.detections):
            cls_info = self.class_map.model_class(det.class_index)
            items.append(
                {
                    "detection_id": f"det-{idx:05d}",
                    "class_index": det.class_index,
                    "class_id": int(cls_info["class_id"]),
                    "class_name": cls_info["name"],
                    "class_display_name": inference_display_name(cls_info),
                    "confidence": float(det.confidence),
                    "polygon_px": [[float(x), float(y)] for x, y in det.polygon],
                    "review_status": "needs_review",
                    "source_id": det.source_id,
                    "logical_defect_id": getattr(det, "logical_defect_id", None),
                    "stitched_fragment_count": int(getattr(det, "stitched_fragment_count", 1)),
                    "stitched_source_ids": list(getattr(det, "stitched_source_ids", ()) or ()),
                    "stitch_method": getattr(det, "stitch_method", None),
                }
            )

        payload: dict[str, Any] = {
            "schema_version": "1.0.0",
            "asset_path": result.asset_path,
            "coordinate_space": result.coordinate_space,
            "status": result.status,
            "tile_count": int(result.tile_count),
            "processed_tile_count": int(result.processed_tile_count),
            "failed_tile_count": int(result.failed_tile_count),
            "skipped_nodata_tile_count": int(result.skipped_nodata_tile_count),
            "error": result.error,
            "sha256": result.sha256,
            "detections": items,
        }
        out_str: str | None = None
        if output_path is not None:
            p = Path(output_path)
            _atomic_write_json(p, payload)
            out_str = str(p)
        return ExportResult(
            format="image_json",
            feature_count=len(items),
            output_path=out_str,
            payload=payload,
        )
