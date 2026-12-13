"""CRS transforms and GeoJSON feature construction."""
from __future__ import annotations

from typing import Iterable, Any
import math
from functools import lru_cache
import numpy as np
from pyproj import CRS, Transformer
from shapely.geometry import Polygon, mapping


class GeoError(ValueError):
    pass


@lru_cache(maxsize=64)
def _cached_crs(crs_input: str) -> CRS:
    """Cache normalized CRS objects so repeated features do not reparse PROJ metadata."""
    return CRS.from_user_input(crs_input)


@lru_cache(maxsize=64)
def _cached_transformer(source_crs: str, target_crs: str) -> Transformer:
    """Cache axis-order-safe transforms shared by repeated feature exports."""
    return Transformer.from_crs(_cached_crs(source_crs), _cached_crs(target_crs), always_xy=True)


def transform_points(points: Iterable[Iterable[float]], source_crs: str, target_crs: str) -> np.ndarray:
    pts = np.asarray(list(points), dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2 or not np.isfinite(pts).all():
        raise GeoError("points must be a finite Nx2 array")
    try:
        transformer = _cached_transformer(str(source_crs), str(target_crs))
        x, y = transformer.transform(pts[:, 0], pts[:, 1], errcheck=True)
    except Exception as exc:
        raise GeoError(f"Unable to transform {source_crs} to {target_crs}: {exc}") from exc
    out = np.column_stack([x, y])
    if not np.isfinite(out).all():
        raise GeoError("CRS transform produced non-finite coordinates")
    return out


def polygon_area_m2(points: Iterable[Iterable[float]], source_crs: str) -> float:
    """Calculate planar area in square metres for any projected linear CRS.

    The axis conversion factors support both metres and valid projected foot-based
    systems without silently treating feet as metres. Geographic CRS is rejected.
    """
    try:
        crs = _cached_crs(str(source_crs))
    except Exception as exc:
        raise GeoError(f"Invalid area CRS {source_crs!r}: {exc}") from exc
    if crs.is_geographic or not crs.is_projected:
        raise GeoError("Area requires a projected CRS; geographic CRS and geocentric CRS are not supported")
    axes = crs.axis_info
    if len(axes) < 2:
        raise GeoError("Projected CRS does not define two horizontal axes")
    factors = [axis.unit_conversion_factor for axis in axes[:2]]
    if any(factor is None or not math.isfinite(float(factor)) or float(factor) <= 0 for factor in factors):
        raise GeoError("Projected CRS has unsupported horizontal unit conversion factors")
    poly = Polygon(np.asarray(list(points), dtype=float))
    if not poly.is_valid or poly.area <= 0:
        raise GeoError("Cannot calculate area for invalid/zero-area polygon")
    return float(poly.area) * float(factors[0]) * float(factors[1])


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
