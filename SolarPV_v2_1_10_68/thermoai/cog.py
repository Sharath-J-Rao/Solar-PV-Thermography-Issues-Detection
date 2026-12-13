"""Optional Cloud-Optimized GeoTIFF conversion helpers for hosted ingestion."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


class COGError(RuntimeError):
    """Raised when an optional COG conversion cannot be completed safely."""


_ALLOWED_RESAMPLING = {"nearest", "average", "bilinear", "cubic", "mode"}


def create_cloud_optimized_geotiff(
    source: str | Path,
    destination: str | Path,
    *,
    blocksize: int = 512,
    overview_resampling: str = "average",
    compress: str = "DEFLATE",
) -> Path:
    """Create a COG beside the target and atomically publish it after conversion.

    The source is never modified. The caller explicitly chooses when conversion is
    appropriate because large rasters may require substantial temporary disk space.
    """
    src = Path(source).expanduser().resolve(strict=True)
    dst_input = Path(destination).expanduser()
    if src.is_symlink() or not src.is_file() or src.suffix.casefold() not in {".tif", ".tiff"}:
        raise COGError("COG source must be a regular, non-symlink GeoTIFF file.")
    if isinstance(blocksize, bool) or int(blocksize) < 128 or int(blocksize) > 1024 or int(blocksize) % 16:
        raise COGError("COG blocksize must be a multiple of 16 between 128 and 1024 pixels.")
    resampling = str(overview_resampling).strip().casefold()
    if resampling not in _ALLOWED_RESAMPLING:
        raise COGError(f"Unsupported COG overview resampling method: {overview_resampling!r}.")
    dst_input.parent.mkdir(parents=True, exist_ok=True)
    if dst_input.exists() and dst_input.is_symlink():
        raise COGError("COG destination cannot be a symbolic link.")
    dst_parent = dst_input.parent.resolve(strict=True)
    dst = dst_parent / dst_input.name
    if src == dst or dst.exists():
        raise COGError("COG destination must be a new path different from the source.")

    temporary_name = None
    try:
        import rasterio
        from rasterio.shutil import copy as raster_copy
    except ImportError as exc:
        raise COGError("Rasterio with GDAL COG driver support is required for COG conversion.") from exc

    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{dst.stem}.", suffix=".partial.tif", dir=dst_parent, delete=False
        ) as handle:
            temporary_name = handle.name
        raster_copy(
            str(src), temporary_name, driver="COG", BLOCKSIZE=int(blocksize),
            COMPRESS=str(compress).upper(), BIGTIFF="IF_SAFER",
            OVERVIEWS="AUTO", RESAMPLING=resampling,
        )
        with rasterio.open(temporary_name) as check:
            if check.driver != "GTiff" or check.width <= 0 or check.height <= 0 or check.count <= 0:
                raise COGError("GDAL produced an invalid COG raster.")
            if check.crs is None:
                # Non-georeferenced TIFFs are allowed only if the source was also non-georeferenced.
                with rasterio.open(src) as original:
                    if original.crs is not None:
                        raise COGError("COG conversion unexpectedly lost the source CRS.")
        os.replace(temporary_name, dst)
        temporary_name = None
        return dst
    except COGError:
        raise
    except Exception as exc:
        raise COGError(f"Could not create Cloud-Optimized GeoTIFF: {type(exc).__name__}: {exc}") from exc
    finally:
        if temporary_name:
            try:
                Path(temporary_name).unlink(missing_ok=True)
            except OSError:
                pass
