"""Safe metadata-first inspection and windowed reading for image/raster assets.

This module does not claim to decode proprietary radiometric JPEG formats. It
provides a strict adapter boundary and returns an explicit unsupported state
until a tested, licensed sensor adapter is installed.
"""
from __future__ import annotations

import logging

from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Protocol, Any
import mimetypes
import numpy as np

from .filesystem import sha256_file


class IngestError(RuntimeError):
    """Domain exception raised for ingest error failures."""
    pass


@dataclass(frozen=True)
class AssetInspection:
    """Encapsulates asset inspection state and operations."""
    path: str
    sha256: str
    kind: str
    media_type: str | None
    width: int | None
    height: int | None
    band_count: int | None
    dtypes: tuple[str, ...]
    crs: str | None
    transform: tuple[float, ...] | None
    nodata: tuple[float | None, ...]
    calibration_state: str
    adapter_name: str | None
    warnings: tuple[str, ...] = ()
    crs_wkt: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Execute to dict on ``AssetInspection``."""
        return asdict(self)


class ThermalAssetAdapter(Protocol):
    """Encapsulates thermal asset adapter state and operations."""
    name: str
    def can_open(self, path: Path) -> bool: ...
    def inspect(self, path: Path) -> AssetInspection: ...
    def read_measurement(self, path: Path, window: tuple[int, int, int, int] | None = None) -> Any: ...


class AdapterRegistry:
    """Encapsulates adapter registry state and operations."""
    def __init__(self, adapters: list[ThermalAssetAdapter] | None = None):
        self.adapters = list(adapters or [])

    def register(self, adapter: ThermalAssetAdapter) -> None:
        """Execute register on ``AdapterRegistry``."""
        if not getattr(adapter, "name", None):
            raise IngestError("Adapter must have a non-empty name")
        if any(existing.name == adapter.name for existing in self.adapters):
            raise IngestError(f"Duplicate adapter name: {adapter.name}")
        self.adapters.append(adapter)

    def find(self, path: Path) -> ThermalAssetAdapter | None:
        """Execute find on ``AdapterRegistry``."""
        for adapter in self.adapters:
            try:
                if adapter.can_open(path):
                    return adapter
            except Exception as exc:
                raise IngestError(f"Adapter {adapter.name} failed during capability check: {exc}") from exc
        return None



DEFAULT_MAX_IMAGE_PIXELS = 250_000_000
_RASTER_EXTENSIONS = {".tif", ".tiff", ".btf", ".mbtiles"}
_VECTOR_MBTILES_FORMATS = {"pbf", "mvt", "protobuf", "application/vnd.mapbox-vector-tile"}
_RASTER_MBTILES_FORMATS = {"png", "png8", "jpg", "jpeg", "webp"}


def validate_raster_mbtiles(path: str | Path) -> dict[str, Any]:
    """Verify a .mbtiles file is a readable raster SQLite tileset and reject vector .pbf/.mvt MBTiles."""
    import sqlite3
    import urllib.parse

    src = Path(path).expanduser().resolve(strict=True)
    if not src.is_file():
        raise IngestError(f"MBTiles file not found: {src}")
    try:
        with src.open("rb") as fh:
            header = fh.read(16)
    except OSError as exc:
        raise IngestError(f"Could not read MBTiles header: {exc}") from exc
    if header != b"SQLite format 3\x00":
        raise IngestError("File with .mbtiles extension is not a valid SQLite MBTiles archive.")

    from .core.sqlite import open_tuned_sqlite
    conn = None
    try:
        conn = open_tuned_sqlite(src, busy_timeout_ms=30000, wal=False, read_only=True, row_factory=None)
        tables = {
            str(r[0]).casefold()
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')").fetchall()
        }
        if "tiles" not in tables:
            raise IngestError("MBTiles archive is missing the required 'tiles' table.")
        meta: dict[str, str] = {}
        if "metadata" in tables:
            for k, v in conn.execute("SELECT name, value FROM metadata").fetchall():
                if k is not None:
                    meta[str(k).strip().casefold()] = str(v or "").strip()
        fmt = meta.get("format", "").casefold()
        if fmt in _VECTOR_MBTILES_FORMATS:
            raise IngestError(
                "Vector MBTiles (.pbf/.mvt) are not supported for YOLO orthomosaic detection; "
                "export raster PNG/JPEG/WEBP MBTiles or GeoTIFF."
            )
        sample_row = conn.execute(
            "SELECT zoom_level, tile_data FROM tiles WHERE tile_data IS NOT NULL ORDER BY zoom_level DESC LIMIT 1"
        ).fetchone()
        if sample_row is None or not sample_row[1]:
            raise IngestError("MBTiles archive contains no readable raster tiles.")
        blob = bytes(sample_row[1][:16])
        is_png = blob.startswith(b"\x89PNG\r\n\x1a\n")
        is_jpg = blob.startswith(b"\xff\xd8\xff")
        is_webp = len(blob) >= 12 and blob[:4] == b"RIFF" and blob[8:12] == b"WEBP"
        if blob.startswith(b"\x1f\x8b") and not (is_png or is_jpg or is_webp):
            raise IngestError(
                "Vector/gzipped MBTiles tiles (.pbf) are not supported; export raster PNG/JPEG/WEBP MBTiles or GeoTIFF."
            )
        if fmt and fmt not in _RASTER_MBTILES_FORMATS and not (is_png or is_jpg or is_webp):
            raise IngestError(f"Unsupported MBTiles tile format {fmt!r}; expected PNG, JPEG, or WEBP raster tiles.")
        if not fmt and not (is_png or is_jpg or is_webp):
            raise IngestError("MBTiles tiles are not PNG, JPEG, or WEBP raster images.")
        return {
            "format": fmt or ("png" if is_png else "jpg" if is_jpg else "webp"),
            "max_zoom": int(sample_row[0]),
            "bounds": meta.get("bounds"),
        }
    except IngestError:
        raise
    except sqlite3.Error as exc:
        raise IngestError(f"Could not read MBTiles SQLite archive: {exc}") from exc
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                logging.getLogger(__name__).debug("MBTiles SQLite connection close failed", exc_info=True)
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
_FLIR_RAW_EXTENSIONS = {".fff", ".seq"}


def _resolve_asset_path(path: str | Path) -> Path:
    """Resolve an existing regular file and normalize filesystem failures."""
    try:
        resolved = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise IngestError(f"Unable to resolve asset path: {exc}") from exc
    if not resolved.is_file():
        raise IngestError(f"Asset does not exist or is not a regular file: {resolved}")
    return resolved


def _validated_window(x_off: int, y_off: int, width: int, height: int) -> tuple[int, int, int, int]:
    """Reject booleans, floats and invalid window dimensions before native I/O."""
    values = (x_off, y_off, width, height)
    if any(isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)) for value in values):
        raise IngestError("Window offsets and dimensions must be integers")
    x_off, y_off, width, height = (int(value) for value in values)
    if x_off < 0 or y_off < 0 or width < 1 or height < 1:
        raise IngestError("Window offsets must be non-negative and dimensions positive")
    return x_off, y_off, width, height


def inspect_asset(
    path: str | Path,
    *,
    max_image_pixels: int = DEFAULT_MAX_IMAGE_PIXELS,
    calculate_hash: bool = True,
) -> AssetInspection:
    """Inspect a supported asset before hashing it or allowing pixel reads.

    The pixel cap applies to ordinary still images only. Large GeoTIFFs are
    intentionally supported through bounded window reads.
    """
    if isinstance(max_image_pixels, bool) or not isinstance(max_image_pixels, int) or max_image_pixels < 1:
        raise IngestError("max_image_pixels must be a positive integer")
    asset_path = _resolve_asset_path(path)
    suffix = asset_path.suffix.lower()
    media_type = mimetypes.guess_type(asset_path.name)[0]

    if suffix in _RASTER_EXTENSIONS:
        if suffix == ".mbtiles":
            validate_raster_mbtiles(asset_path)
        try:
            import rasterio
        except ImportError as exc:
            raise IngestError("rasterio is required to inspect GeoTIFF/MBTiles raster assets") from exc
        try:
            from .inference import _fast_gdal_env, _safe_rasterio_open
            with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, asset_path) as ds:
                if ds.width <= 0 or ds.height <= 0 or ds.count <= 0:
                    raise IngestError("Invalid raster dimensions or band count")
                dtypes = tuple(str(value) for value in ds.dtypes)
                transform = tuple(float(value) for value in ds.transform)[:6]
                if len(transform) != 6 or not np.isfinite(np.asarray(transform, dtype=np.float64)).all():
                    raise IngestError("Raster geotransform contains invalid or non-finite coefficients")
                nodata = tuple(
                    float(ds.nodatavals[index]) if ds.nodatavals[index] is not None else None
                    for index in range(ds.count)
                )
                native_crs = ds.crs
                if native_crs and ds.transform.is_degenerate:
                    raise IngestError("Georeferenced raster has a non-invertible affine transform")
                crs = native_crs.to_string() if native_crs else None
                try:
                    crs_wkt = native_crs.to_wkt() if native_crs else None
                except Exception:
                    crs_wkt = None
                warnings: list[str] = []
                calibration = "raw_dn"
                if any(dtype in {"uint8", "int8"} for dtype in dtypes):
                    calibration = "relative_only"
                    warnings.append(
                        "8-bit raster is visual/relative-only unless an exact palette LUT and min/max temperature range are validated."
                    )
                if any(dtype in {"uint16", "int16", "uint32", "int32"} for dtype in dtypes):
                    calibration = "raw_dn"
                    warnings.append(
                        "Integer samples are raw digital numbers unless a sensor-specific calibration adapter proves Celsius conversion."
                    )
                if crs is None:
                    warnings.append("Raster has no CRS; map export is disabled until georeferencing is provided.")
                colorinterp = tuple(str(getattr(value, "name", value)).split(".")[-1].casefold() for value in ds.colorinterp)
                if str(getattr(ds, "driver", "") or "").casefold() == "mbtiles":
                    warnings.append(
                        "Raster MBTiles uses 8-bit RGBA display tiles in EPSG:3857 (visual detection supported; raw radiometric Celsius is unavailable)."
                    )
                if "palette" in colorinterp:
                    warnings.append(
                        "Palette-indexed raster detected; exact LUT and temperature range must be verified before temperature conversion."
                    )
                inspection = AssetInspection(
                    path=str(asset_path), sha256="", kind="raster", media_type=media_type,
                    width=ds.width, height=ds.height, band_count=ds.count, dtypes=dtypes,
                    crs=crs, transform=transform, nodata=nodata,
                    calibration_state=calibration, adapter_name="rasterio_metadata",
                    warnings=tuple(warnings), crs_wkt=crs_wkt,
                )
        except IngestError:
            raise
        except Exception as exc:
            raise IngestError(f"Unable to inspect raster {asset_path.name}: {exc}") from exc
    elif suffix in _IMAGE_EXTENSIONS:
        try:
            from PIL import Image
            # Inspect dimensions before verify() and before any full-file hash.
            with Image.open(asset_path) as image:
                width, height = image.size
                if width <= 0 or height <= 0 or width * height > max_image_pixels:
                    raise IngestError(
                        f"Image dimensions are outside allowed range: {width}x{height} (limit {max_image_pixels:,} pixels)"
                    )
                mode = image.mode
                bands = image.getbands()
                image.verify()
            warnings = ["No calibrated thermal decoder has been applied; temperature fields must remain null."]
            if suffix in {".jpg", ".jpeg"}:
                warnings.append(
                    "Radiometric JPEG support requires a validated FLIR/DJI sensor adapter; file extension alone is not proof of radiometry."
                )
            inspection = AssetInspection(
                path=str(asset_path), sha256="", kind="image", media_type=media_type,
                width=width, height=height, band_count=len(bands), dtypes=(mode,),
                crs=None, transform=None, nodata=tuple(None for _ in bands),
                calibration_state="unavailable", adapter_name="pillow_metadata", warnings=tuple(warnings),
            )
        except IngestError:
            raise
        except Exception as exc:
            raise IngestError(f"Unable to inspect image {asset_path.name}: {exc}") from exc
    elif suffix in _FLIR_RAW_EXTENSIONS:
        from .flir_radiometry import render_flir_raw_visual_uint8
        gray_u8 = render_flir_raw_visual_uint8(asset_path)
        if gray_u8 is None:
            raise IngestError(f"Unable to decode FLIR raw thermal frame: {asset_path.name}")
        height, width = int(gray_u8.shape[0]), int(gray_u8.shape[1])
        if width <= 0 or height <= 0 or width * height > max_image_pixels:
            raise IngestError(f"FLIR frame dimensions are outside allowed range: {width}x{height}")
        inspection = AssetInspection(
            path=str(asset_path), sha256="", kind="image", media_type="application/octet-stream",
            width=width, height=height, band_count=1, dtypes=("uint8",),
            crs=None, transform=None, nodata=(None,),
            calibration_state="radiometric_calibrated", adapter_name="flir_fff_native",
            warnings=(),
        )
    else:
        raise IngestError(f"Unsupported asset extension: {suffix or '[none]'}")

    # Hash only after type, dimensions and metadata have passed validation.
    try:
        digest = sha256_file(asset_path) if calculate_hash else ""
    except OSError as exc:
        raise IngestError(f"Unable to calculate asset checksum: {exc}") from exc
    return AssetInspection(**{**asdict(inspection), "sha256": digest})


def read_raster_window(
    path: str | Path,
    x_off: int,
    y_off: int,
    width: int,
    height: int,
    *,
    indexes: int | list[int] | tuple[int, ...] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Read a bounded Rasterio window and reject masked or non-finite samples."""
    x_off, y_off, width, height = _validated_window(x_off, y_off, width, height)
    asset_path = _resolve_asset_path(path)
    try:
        import rasterio
        from rasterio.windows import Window
        from .inference import _fast_gdal_env, _safe_rasterio_open
        with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, asset_path) as dataset:
            if x_off + width > dataset.width or y_off + height > dataset.height:
                raise IngestError("Requested window exceeds raster dimensions")
            if indexes is None:
                read_indexes = list(range(1, dataset.count + 1))
            elif isinstance(indexes, (int, np.integer)) and not isinstance(indexes, (bool, np.bool_)):
                read_indexes = [int(indexes)]
            elif isinstance(indexes, (list, tuple)) and indexes:
                if any(isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)) for value in indexes):
                    raise IngestError("Raster band indexes must be integers")
                read_indexes = [int(value) for value in indexes]
            else:
                raise IngestError("Raster band indexes must be a positive integer or non-empty sequence")
            if any(value < 1 or value > dataset.count for value in read_indexes):
                raise IngestError(f"Raster band indexes must be within 1..{dataset.count}")
            if len(set(read_indexes)) != len(read_indexes):
                raise IngestError("Raster band indexes must not contain duplicates")
            read_argument: int | list[int] = read_indexes[0] if isinstance(indexes, (int, np.integer)) and not isinstance(indexes, (bool, np.bool_)) else read_indexes
            data = dataset.read(indexes=read_argument, window=Window(x_off, y_off, width, height), masked=True)
            values = np.asarray(data.data)
            valid = ~np.ma.getmaskarray(data)
            if np.issubdtype(values.dtype, np.number):
                valid &= np.isfinite(values)
            return values, valid
    except IngestError:
        raise
    except ImportError as exc:
        raise IngestError("rasterio is required for windowed raster reads") from exc
    except Exception as exc:
        raise IngestError(f"Raster window read failed: {exc}") from exc


def read_palette_colormap(path: str | Path, band: int = 1) -> np.ndarray:
    """Return an embedded 256-entry RGBA/RGB colormap as RGB or raise clearly."""
    try:
        asset_path = _resolve_asset_path(path)
        if isinstance(band, bool) or not isinstance(band, (int, np.integer)) or int(band) < 1:
            raise IngestError("Palette band index must be a positive integer")
        import rasterio
        from .inference import _fast_gdal_env, _safe_rasterio_open
        with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, asset_path) as ds:
            if int(band) > ds.count:
                raise IngestError(f"Palette band index must be within 1..{ds.count}")
            cmap = ds.colormap(int(band))
    except IngestError:
        raise
    except Exception as exc:
        raise IngestError(f"Unable to read embedded palette: {exc}") from exc
    if len(cmap) != 256 or any(index not in cmap for index in range(256)):
        raise IngestError(f"Expected a complete 256-entry palette; found {len(cmap)} entries")
    rgb = np.array([tuple(cmap[index][:3]) for index in range(256)], dtype=np.uint8)
    return rgb



def read_image_window(
    path: str | Path,
    x_off: int,
    y_off: int,
    width: int,
    height: int,
    *,
    max_image_pixels: int = DEFAULT_MAX_IMAGE_PIXELS,
) -> tuple[np.ndarray, np.ndarray]:
    """Read a bounded ordinary-image crop without changing its pixel geometry."""
    x_off, y_off, width, height = _validated_window(x_off, y_off, width, height)
    if isinstance(max_image_pixels, bool) or not isinstance(max_image_pixels, int) or max_image_pixels < 1:
        raise IngestError("max_image_pixels must be a positive integer")
    asset_path = _resolve_asset_path(path)
    if asset_path.suffix.lower() in _FLIR_RAW_EXTENSIONS:
        from .flir_radiometry import render_flir_raw_visual_uint8
        gray_u8 = render_flir_raw_visual_uint8(asset_path)
        if gray_u8 is None:
            raise IngestError(f"Image window read failed for {asset_path.name}: corrupt FLIR FFF/SEQ")
        sh_h, sh_w = int(gray_u8.shape[0]), int(gray_u8.shape[1])
        if x_off + width > sh_w or y_off + height > sh_h:
            raise IngestError("Requested image window exceeds image dimensions")
        crop_u8 = gray_u8[y_off:y_off + height, x_off:x_off + width].copy()
        return crop_u8, np.ones(crop_u8.shape, dtype=bool)
    try:
        from PIL import Image
        with Image.open(asset_path) as source:
            if source.width <= 0 or source.height <= 0 or source.width * source.height > max_image_pixels:
                raise IngestError(
                    f"Image dimensions are outside allowed range: {source.width}x{source.height} (limit {max_image_pixels:,} pixels)"
                )
            if x_off + width > source.width or y_off + height > source.height:
                raise IngestError("Requested image window exceeds image dimensions")
            crop = source.crop((x_off, y_off, x_off + width, y_off + height))
            if crop.mode in ("1", "L", "I", "I;16", "I;16B", "I;16L", "F"):
                values = np.asarray(crop).copy()
                valid = np.isfinite(values)
                return values, valid
            rgba = np.asarray(crop.convert("RGBA"))
            values = rgba[:, :, :3].copy()
            valid = (rgba[:, :, 3] > 0) & np.isfinite(values).all(axis=2)
            return values, valid
    except IngestError:
        raise
    except Exception as exc:
        raise IngestError(f"Image window read failed for {asset_path.name}: {exc}") from exc



def read_asset_window(
    path: str | Path,
    x_off: int,
    y_off: int,
    width: int,
    height: int,
    *,
    kind: str | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Read an indexed window without re-hashing the full source file.

    Supplying the already inspected asset kind avoids a metadata round-trip.
    When kind is omitted, metadata inspection deliberately skips SHA-256 because
    the caller requested pixels rather than a new provenance record.
    """
    asset_path = _resolve_asset_path(path)
    if kind is None:
        kind = inspect_asset(asset_path, calculate_hash=False).kind
    if kind == "raster":
        return read_raster_window(asset_path, x_off, y_off, width, height)
    if kind == "image":
        return read_image_window(asset_path, x_off, y_off, width, height)
    raise IngestError(f"Unsupported asset kind for window reading: {kind}")

