"""CRS transforms and GeoJSON feature construction."""
from __future__ import annotations

from typing import Iterable, Any
import math
import numpy as np
from pyproj import CRS, Transformer
from shapely.geometry import Polygon, mapping


class GeoError(ValueError):
    pass


def transform_points(points: Iterable[Iterable[float]], source_crs: str, target_crs: str) -> np.ndarray:
    pts = np.asarray(list(points), dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2 or not np.isfinite(pts).all():
        raise GeoError("points must be a finite Nx2 array")
    try:
        transformer = Transformer.from_crs(CRS.from_user_input(source_crs), CRS.from_user_input(target_crs), always_xy=True)
        x, y = transformer.transform(pts[:, 0], pts[:, 1])
    except Exception as exc:
        raise GeoError(f"Unable to transform {source_crs} to {target_crs}: {exc}") from exc
    out = np.column_stack([x, y])
    if not np.isfinite(out).all():
        raise GeoError("CRS transform produced non-finite coordinates")
    return out


def polygon_area_m2(points: Iterable[Iterable[float]], source_crs: str) -> float:
    """Calculate area in the source projected CRS; reject geographic CRS."""
    crs = CRS.from_user_input(source_crs)
    if crs.is_geographic:
        raise GeoError("Area must not be calculated in a geographic CRS such as EPSG:4326")
    axes = crs.axis_info
    if len(axes) < 2 or any((axis.unit_name or "").lower() not in ("metre", "meter") for axis in axes[:2]):
        raise GeoError("Area CRS must use metres on both horizontal axes")
    poly = Polygon(np.asarray(list(points), dtype=float))
    if not poly.is_valid or poly.area <= 0:
        raise GeoError("Cannot calculate area for invalid/zero-area polygon")
    return float(poly.area)


def polygon_to_wgs84(points: Iterable[Iterable[float]], source_crs: str) -> list[list[float]]:
    transformed = transform_points(points, source_crs, "EPSG:4326")
    if len(transformed) < 3:
        raise GeoError("Polygon must have at least three vertices")
    ring = transformed.tolist()
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return ring


def build_feature(
    polygon_points: Iterable[Iterable[float]], source_crs: str, properties: dict[str, Any],
    *, calculate_area: bool = True,
) -> dict[str, Any]:
    points = np.asarray(list(polygon_points), dtype=float)
    area = polygon_area_m2(points, source_crs) if calculate_area else None
    ring = polygon_to_wgs84(points, source_crs)
    if not all(math.isfinite(v) for xy in ring for v in xy):
        raise GeoError("GeoJSON coordinates must be finite")
    props = dict(properties)
    if calculate_area:
        props["area_m2"] = area
        props["area_crs"] = source_crs
    props["geometry_source_crs"] = source_crs
    return {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": props}


def build_feature_collection(features: list[dict[str, Any]], metadata: dict[str, Any]) -> dict[str, Any]:
    if metadata.get("crs") != "EPSG:4326":
        raise GeoError("GeoJSON metadata.crs must be EPSG:4326")
    return {"type": "FeatureCollection", "metadata": dict(metadata), "features": list(features)}
