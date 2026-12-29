"""CRS transforms and GeoJSON feature construction."""
from __future__ import annotations

from typing import Iterable, Any
import logging
import math
import os
from functools import lru_cache
import numpy as np
from pyproj import CRS, Transformer
from shapely.geometry import Polygon



class _SimpleAffine:
    """Pure-Python 2D affine transform fallback when optional `affine` is not installed."""

    __slots__ = ("a", "b", "c", "d", "e", "f")

    def __init__(self, a: float, b: float, c: float, d: float, e: float, f: float) -> None:
        self.a, self.b, self.c = float(a), float(b), float(c)
        self.d, self.e, self.f = float(d), float(e), float(f)

    @classmethod
    def translation(cls, xoff: float, yoff: float) -> "_SimpleAffine":
        return cls(1.0, 0.0, float(xoff), 0.0, 1.0, float(yoff))

    @property
    def determinant(self) -> float:
        return self.a * self.e - self.b * self.d

    @property
    def is_degenerate(self) -> bool:
        return self.determinant == 0.0

    def __iter__(self):
        return iter((self.a, self.b, self.c, self.d, self.e, self.f, 0.0, 0.0, 1.0))

    def __mul__(self, other):
        if isinstance(other, _SimpleAffine):
            return _SimpleAffine(
                self.a * other.a + self.b * other.d,
                self.a * other.b + self.b * other.e,
                self.a * other.c + self.b * other.f + self.c,
                self.d * other.a + self.e * other.d,
                self.d * other.b + self.e * other.e,
                self.d * other.c + self.e * other.f + self.f,
            )
        x, y = float(other[0]), float(other[1])
        return (self.a * x + self.b * y + self.c, self.d * x + self.e * y + self.f)

    def __invert__(self) -> "_SimpleAffine":
        det = self.determinant
        if det == 0.0:
            raise ValueError("Affine transform is singular and cannot be inverted")
        inv_det = 1.0 / det
        ra = self.e * inv_det
        rb = -self.b * inv_det
        rd = -self.d * inv_det
        re_ = self.a * inv_det
        rc = -ra * self.c - rb * self.f
        rf = -rd * self.c - re_ * self.f
        return _SimpleAffine(ra, rb, rc, rd, re_, rf)


def coerce_affine(value):
    """Coerce an Affine object or 6-element sequence into an Affine-compatible transform."""
    try:
        from affine import Affine as _RealAffine
        if isinstance(value, _RealAffine):
            return value
        return _RealAffine(*tuple(value)[:6])
    except ImportError:
        if isinstance(value, _SimpleAffine):
            return value
        return _SimpleAffine(*tuple(value)[:6])


class GeoError(ValueError):
    """Domain exception raised for geo error failures."""
    pass


@lru_cache(maxsize=64)
def _cached_crs(crs_input: str) -> CRS:
    """Cache normalized CRS objects so repeated features do not reparse PROJ metadata."""
    return CRS.from_user_input(crs_input)


_PROJ_NETWORK_CONFIGURED = False


def ensure_proj_datum_grids() -> bool:
    """Configure PROJ CDN datum-shift grids once (offline-safe default OFF; opt-in via SOLARPV_PROJ_NETWORK=1)."""
    global _PROJ_NETWORK_CONFIGURED
    raw_flag = str(os.environ.get("SOLARPV_PROJ_NETWORK", "0")).strip().lower()
    want_network = raw_flag in {"1", "true", "on", "yes"}
    if _PROJ_NETWORK_CONFIGURED and not want_network:
        return False
    _PROJ_NETWORK_CONFIGURED = True
    try:
        import pyproj.network as _proj_net
        if want_network and not _proj_net.is_network_enabled():
            _proj_net.set_network_enabled(True)
        elif not want_network and _proj_net.is_network_enabled():
            _proj_net.set_network_enabled(False)
        return bool(_proj_net.is_network_enabled())
    except Exception:
        return False


def create_accurate_transformer(source_crs: Any, target_crs: Any) -> Transformer:
    """Build an axis-order-safe Transformer with PROJ datum grids enabled and ballpark-fallback logging."""
    ensure_proj_datum_grids()
    src = source_crs if isinstance(source_crs, CRS) else _cached_crs(str(source_crs))
    dst = target_crs if isinstance(target_crs, CRS) else _cached_crs(str(target_crs))
    try:
        from pyproj.transformer import TransformerGroup
        tg = TransformerGroup(src, dst, always_xy=True)
        if not getattr(tg, "best_available", True):
            logging.getLogger(__name__).warning(
                "PROJ datum-shift grid unavailable for %s -> %s; falling back to lower-accuracy transform (%s). "
                "Re-exporting GeoJSON in the raster's native CRS avoids datum offset.",
                src.to_string(),
                dst.to_string(),
                tg.transformers[0].description if getattr(tg, "transformers", None) else "ballpark",
            )
    except Exception:
        logging.getLogger(__name__).debug("PROJ TransformerGroup diagnostic probe skipped", exc_info=True)
    return Transformer.from_crs(src, dst, always_xy=True)


@lru_cache(maxsize=64)
def _cached_transformer(source_crs: str, target_crs: str) -> Transformer:
    """Cache axis-order-safe transforms shared by repeated feature exports."""
    return create_accurate_transformer(_cached_crs(source_crs), _cached_crs(target_crs))


def transform_points(points: Iterable[Iterable[float]], source_crs: str, target_crs: str) -> np.ndarray:
    """Execute transform points."""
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


def polygon_area_m2(
    points: Iterable[Iterable[float]],
    source_crs: str,
    *,
    holes: Iterable[Iterable[Iterable[float]]] | None = None,
) -> float:
    """Calculate planar area in square metres for any projected linear CRS (subtracting interior holes).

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
    hole_arrays = [np.asarray(list(h), dtype=float) for h in (holes or ()) if h is not None]
    poly = Polygon(np.asarray(list(points), dtype=float), holes=hole_arrays if hole_arrays else None)
    if not poly.is_valid or poly.area <= 0:
        raise GeoError("Cannot calculate area for invalid/zero-area polygon")
    return float(poly.area) * float(factors[0]) * float(factors[1])


def geodesic_wgs84_polygon_area_m2(
    lon_lat_points: Iterable[Iterable[float]],
    *,
    holes: Iterable[Iterable[Iterable[float]]] | None = None,
) -> float:
    """Compute WGS84 ellipsoid geodesic area in m^2 for (lon, lat) rings, subtracting any interior holes."""
    ext_arr = np.asarray(list(lon_lat_points), dtype=float)
    if ext_arr.ndim != 2 or ext_arr.shape[1] != 2 or len(ext_arr) < 3 or not np.isfinite(ext_arr).all():
        raise GeoError("WGS84 geodesic area requires at least 3 finite (lon, lat) vertices")
    hole_arrays = [np.asarray(list(h), dtype=float) for h in (holes or ()) if h is not None]
    poly = Polygon(ext_arr, holes=hole_arrays if hole_arrays else None)
    if not poly.is_valid or poly.area <= 0:
        raise GeoError("Cannot calculate geodesic area for invalid/zero-area polygon")
    geod = _cached_crs("EPSG:4326").get_geod()
    if geod is None:
        raise GeoError("WGS84 ellipsoid unavailable for geodesic area calculation")
    ext_coords = np.asarray(poly.exterior.coords, dtype=float)
    ext_area, _ = geod.polygon_area_perimeter(ext_coords[:, 0], ext_coords[:, 1])
    total = abs(float(ext_area))
    for interior in poly.interiors:
        ic = np.asarray(interior.coords, dtype=float)
        h_area, _ = geod.polygon_area_perimeter(ic[:, 0], ic[:, 1])
        total -= abs(float(h_area))
    if not math.isfinite(total) or total <= 0.0:
        raise GeoError("WGS84 geodesic area calculation produced non-positive or non-finite area")
    return total


def polygon_area_m2_any_crs(
    points: Iterable[Iterable[float]],
    source_crs: str,
    *,
    holes: Iterable[Iterable[Iterable[float]]] | None = None,
) -> tuple[float, str]:
    """CALC-04: Compute polygon area in m^2 for both projected CRS (planar) and geographic CRS (WGS84 geodesic)."""
    try:
        crs = _cached_crs(str(source_crs))
    except Exception as exc:
        raise GeoError(f"Invalid area CRS {source_crs!r}: {exc}") from exc
    if crs.is_geographic:
        wgs_ext = transform_points(points, str(source_crs), "EPSG:4326")
        wgs_holes = [transform_points(h, str(source_crs), "EPSG:4326") for h in (holes or ()) if h is not None]
        return geodesic_wgs84_polygon_area_m2(wgs_ext, holes=wgs_holes or None), "EPSG:4326 (geodesic)"
    return polygon_area_m2(points, str(source_crs), holes=holes), crs.to_string()


def polygon_to_wgs84(points: Iterable[Iterable[float]], source_crs: str) -> list[list[float]]:
    """Execute polygon to wgs84."""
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
    """Execute build feature."""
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
    """Execute build feature collection."""
    if metadata.get("crs") != "EPSG:4326":
        raise GeoError("GeoJSON metadata.crs must be EPSG:4326")
    return {"type": "FeatureCollection", "metadata": dict(metadata), "features": list(features)}
