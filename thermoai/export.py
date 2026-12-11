"""GeoJSON and image-coordinate export service (WP-09)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import math

from pyproj import CRS, Transformer
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

from .config import ClassMap, load_class_map
from .geo import polygon_area_m2, polygon_to_wgs84
from .inference import AssetInferenceResult

DEFAULT_CLASSES_PATH = Path(__file__).resolve().parents[1] / "config" / "classes.json"


class ExportError(ValueError):
    pass


@dataclass(frozen=True)
class ExportResult:
    format: str  # "geojson" | "image_json"
    feature_count: int
    output_path: str | None
    payload: dict[str, Any]


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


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
        crs_value = asset.get("crs")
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
                # Never export a partial/out-of-image annotation as a smaller polygon.
                if width > 0 and height > 0 and any(
                    x < 0 or y < 0 or x > width or y > height for x, y in pixel_points
                ):
                    raise ExportError("A detection extends outside the orthomosaic bounds; its whole polygon was not exported.")
                map_points = [(a * x + b * y + c, d * x + e * y + f) for x, y in pixel_points]
                lon_lat = [transformer.transform(x, y) for x, y in map_points]
                if not all(math.isfinite(v) for point in lon_lat for v in point):
                    raise ExportError("CRS conversion produced non-finite longitude/latitude coordinates.")
                if any(not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0) for lon, lat in lon_lat):
                    raise ExportError("CRS conversion produced coordinates outside valid WGS84 bounds.")
                polygon = Polygon(lon_lat)
                if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
                    raise ExportError("Detection polygon is invalid after geographic conversion.")
                # RFC 7946 right-hand rule: exterior rings counter-clockwise.
                polygon = orient(polygon, sign=1.0)
                ring = [[float(x), float(y)] for x, y in polygon.exterior.coords]
                detection_id = str(detection.get("id") or f"det-{len(features) + 1:06d}")
                review_status = str(detection.get("review_status", "needs_review"))
                measurement_state = str(asset.get("measurement_state") or "unavailable")
                if measurement_state not in {"radiometric_calibrated", "palette_calibrated", "relative_only", "raw_dn", "unavailable"}:
                    measurement_state = "unavailable"
                area_m2 = None
                area_crs = None
                try:
                    area_m2 = polygon_area_m2(map_points, source_crs.to_string())
                    area_crs = source_crs.to_string()
                except Exception:
                    # Geometry remains exportable where its CRS is geographic or
                    # uses non-metre units; area is intentionally left unavailable.
                    pass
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
                    "class_display_name": str(class_info["display_name"]),
                    "confidence": float(detection.get("confidence", 0.0)),
                    "review_status": review_status,
                    "t_max_c": None,
                    "t_ref_c": None,
                    "delta_t_c": None,
                    "delta_t_norm_c": None,
                    "measurement_state": measurement_state,
                    "measurement_quality": None,
                    "irradiance_w_m2": None,
                    "area_m2": area_m2,
                    "area_crs": area_crs,
                    "source_type": str(asset.get("source_type") or "orthomosaic"),
                    "source_frame": str(detection.get("source_image") or source_name),
                }
                if detection.get("detection_source"):
                    properties["detection_source"] = str(detection["detection_source"])
                if metadata and metadata.get("module_dimensions_enabled"):
                    properties["module_dimensions_enabled"] = True
                    properties["module_dimension_unit"] = str(metadata.get("module_dimension_unit") or "mm")
                    properties["module_dimensions"] = list(metadata.get("module_dimensions") or [])
                features.append({
                    "type": "Feature",
                    "id": detection_id,
                    "geometry": {"type": "Polygon", "coordinates": [ring]},
                    "properties": properties,
                })
            except ExportError:
                raise
            except Exception as exc:
                raise ExportError(f"Could not export detection {detection.get('id', '[unknown]')}: {exc}") from exc

    metadata_payload = {
        "schema_version": "1.0.0",
        "run_id": "",
        "profile": cmap.profile,
        "crs": "EPSG:4326",
        "model_hash": None,
        "class_map_hash": cmap.hash,
        "runtime_provider": "Ultralytics/PyTorch",
        "measurement_policy": "Temperature fields remain null unless a validated sensor calibration adapter supplies calibrated measurements.",
    }
    metadata_payload.update(metadata or {})
    if metadata_payload.get("profile") != cmap.profile:
        raise ExportError("GeoJSON profile does not match the loaded canonical 41-class taxonomy.")
    if metadata_payload.get("crs") != "EPSG:4326":
        raise ExportError("GeoJSON coordinates must be exported as EPSG:4326.")
    return {"type": "FeatureCollection", "metadata": metadata_payload, "features": features}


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

        features: list[dict[str, Any]] = []
        for idx, det in enumerate(result.detections):
            map_pts = [transform * (float(x), float(y)) for x, y in det.polygon]
            area_m2 = polygon_area_m2(map_pts, crs)
            wgs84_pts = polygon_to_wgs84(map_pts, crs)
            ring = [[float(lon), float(lat)] for lon, lat in wgs84_pts]
            if ring[0] != ring[-1]:
                ring.append(ring[0])
            cls_info = self.class_map.model_class(det.class_index)
            features.append(
                {
                    "type": "Feature",
                    "id": f"det-{idx:05d}",
                    "geometry": {"type": "Polygon", "coordinates": [ring]},
                    "properties": {
                        "class_index": det.class_index,
                        "class_id": int(cls_info["class_id"]),
                        "class_name": cls_info["name"],
                        "class_display_name": cls_info["display_name"],
                        "confidence": float(det.confidence),
                        "area_m2": float(area_m2),
                        "review_status": "needs_review",
                        "source_id": det.source_id,
                    },
                }
            )

        payload: dict[str, Any] = {
            "type": "FeatureCollection",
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
                    "class_display_name": cls_info["display_name"],
                    "confidence": float(det.confidence),
                    "polygon_px": [[float(x), float(y)] for x, y in det.polygon],
                    "review_status": "needs_review",
                    "source_id": det.source_id,
                }
            )

        payload: dict[str, Any] = {
            "schema_version": "1.0.0",
            "asset_path": result.asset_path,
            "coordinate_space": result.coordinate_space,
            "status": result.status,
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
