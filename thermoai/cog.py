"""Optional Cloud-Optimized GeoTIFF conversion helpers for hosted ingestion."""
from __future__ import annotations
import logging

import tempfile
from pathlib import Path

from .filesystem import (PathBoundaryError, is_link_or_reparse_point, is_regular_nonsymlink_file, reject_linked_path_components)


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
    src_input = Path(source).expanduser().absolute()
    dst_input = Path(destination).expanduser().absolute()
    # Check the caller-supplied path before resolving it: resolve() follows a
    # symlink and would make a later is_symlink() check ineffective. Validate
    # every existing path component as well as the final source file.
    try:
        reject_linked_path_components(src_input.anchor, src_input, label="COG source path")
        reject_linked_path_components(dst_input.anchor, dst_input.parent, label="COG destination directory")
    except (PathBoundaryError, OSError, RuntimeError) as exc:
        raise COGError(f"COG source/destination path is not safe: {exc}") from exc
    if not is_regular_nonsymlink_file(src_input) or src_input.suffix.casefold() not in {".tif", ".tiff", ".btf"}:
        raise COGError("COG source must be a regular, non-symlink GeoTIFF/BigTIFF file.")
    src = src_input.resolve(strict=True)
    if isinstance(blocksize, bool) or not isinstance(blocksize, int) or blocksize < 128 or blocksize > 1024 or blocksize % 16:
        raise COGError("COG blocksize must be an integer multiple of 16 between 128 and 1024 pixels.")
    resampling = str(overview_resampling).strip().casefold()
    if resampling not in _ALLOWED_RESAMPLING:
        raise COGError(f"Unsupported COG overview resampling method: {overview_resampling!r}.")
    dst_input.parent.mkdir(parents=True, exist_ok=True)
    try:
        reject_linked_path_components(dst_input.anchor, dst_input.parent, label="COG destination directory")
    except (PathBoundaryError, OSError, RuntimeError) as exc:
        raise COGError(f"COG destination directory is not safe: {exc}") from exc
    if is_link_or_reparse_point(dst_input) or (dst_input.exists() and not is_regular_nonsymlink_file(dst_input)):
        raise COGError("COG destination must be absent or a regular non-linked file.")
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
        from .core.filesystem import atomic_replace_with_retry
        atomic_replace_with_retry(temporary_name, dst)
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
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 98")
