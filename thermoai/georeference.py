"""Write geospatial sidecars for training PNG tiles without changing their pixels."""
from __future__ import annotations

from functools import lru_cache
import math
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET


@lru_cache(maxsize=64)
def _cached_crs_sidecar_info(crs_text: str) -> tuple[str, str, str]:
    """Parse CRS string/WKT once per orthomosaic instead of once per tile."""
    from pyproj import CRS

    parsed = CRS.from_user_input(crs_text)
    wkt = parsed.to_wkt()
    axes = parsed.axis_info
    mapping = (
        "2,1"
        if len(axes) >= 2
        and axes[0].direction.lower() in {"north", "south"}
        and axes[1].direction.lower() in {"east", "west"}
        else "1,2"
    )
    return parsed.to_string(), wkt, mapping


def write_png_georeference(image_path: str | Path, source_transform: Any, crs: str | None,
                           x_off: int = 0, y_off: int = 0) -> dict[str, Any] | None:
    """Write PNG world-file, projection and GDAL PAM georeferencing sidecars.

    PNG remains the image consumed by YOLO. The world file preserves the affine transform,
    the PRJ preserves the CRS for GIS software that reads standalone projection sidecars,
    and the PAM ``.aux.xml`` makes Rasterio/GDAL reliably expose both CRS and transform.
    """
    if not crs or source_transform is None:
        return None
    try:
        from .geo import _SimpleAffine, coerce_affine

        base_t = coerce_affine(source_transform)
        try:
            from affine import Affine
            tile_transform = base_t * Affine.translation(int(x_off), int(y_off))
        except ImportError:
            tile_transform = _SimpleAffine(*tuple(base_t)[:6]) * _SimpleAffine.translation(int(x_off), int(y_off))
        # World-file order: A, D, B, E, C, F; C/F locate the centre of the top-left pixel.
        values = (
            tile_transform.a,
            tile_transform.d,
            tile_transform.b,
            tile_transform.e,
            tile_transform.c + 0.5 * tile_transform.a + 0.5 * tile_transform.b,
            tile_transform.f + 0.5 * tile_transform.d + 0.5 * tile_transform.e,
        )
        # Validate all metadata before creating any sidecar.
        if not all(math.isfinite(v) for v in values) or tile_transform.determinant == 0:
            raise ValueError("Invalid or singular tile affine transform")
        crs_str, wkt, mapping = _cached_crs_sidecar_info(str(crs))
        image = Path(image_path)
        pgw_path = image.with_suffix(".pgw")
        prj_path = image.with_suffix(".prj")
        pgw_path.write_text("".join(f"{v:.15g}\n" for v in values), encoding="ascii")
        prj_path.write_text(wkt, encoding="utf-8")

        # PAM is the GDAL-standard metadata sidecar for raster formats such as PNG that
        # do not store georeferencing internally. GDAL GeoTransform order is c, a, b, f, d, e.
        pam = ET.Element("PAMDataset")
        srs = ET.SubElement(pam, "SRS", {"dataAxisToSRSAxisMapping": mapping})
        srs.text = wkt
        geotransform = ET.SubElement(pam, "GeoTransform")
        geotransform.text = ",".join(f"{value:.15g}" for value in (
            tile_transform.c, tile_transform.a, tile_transform.b,
            tile_transform.f, tile_transform.d, tile_transform.e,
        ))
        aux_path = image.with_suffix(image.suffix + ".aux.xml")
        aux_path.write_text(ET.tostring(pam, encoding="unicode"), encoding="utf-8")
        return {
            "crs": crs_str,
            "crs_wkt": wkt,
            "transform": [float(tile_transform.a), float(tile_transform.b), float(tile_transform.c),
                          float(tile_transform.d), float(tile_transform.e), float(tile_transform.f)],
            "world_file": str(pgw_path),
            "projection_file": str(prj_path),
            "gdal_pam_file": str(aux_path),
        }
    except Exception as exc:
        raise ValueError(f"Could not write native-CRS sidecars for {image_path}: {exc}") from exc
