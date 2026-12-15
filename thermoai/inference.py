"""Three-mode Solar PV thermal inference pipeline (WP-07)."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import lru_cache
from enum import Enum
from pathlib import Path
from typing import Any, Callable

import numpy as np
import hashlib
import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed

from .ingest import IngestError, inspect_asset, _validated_window
from .manifest import new_manifest
from .obb import (
    OBBDetection,
    _spatial_candidates,
    _spatial_index,
    _valid_polygon,
    deduplicate_tile_detections,
    distinct_source_frame_count,
    pose_view_weight,
)
from .tiling import TileWindow, make_tile_windows
from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type
from .defect_stitching import stitch_tile_spanning_detections


class InferenceError(RuntimeError):
    pass


def registration_worker_count(image_count: int, requested: int | None = None) -> int:
    """Return a safe bounded worker count for independent raw-frame registration.

    The default is at most four threads. Operators can lower/raise it with
    SOLARPV_REGISTRATION_WORKERS, but the value is always clamped to [1, 4].
    """
    count = max(0, int(image_count))
    if count <= 1:
        return count
    if requested is None:
        configured = os.environ.get("SOLARPV_REGISTRATION_WORKERS", "2")
        try:
            requested = int(configured)
        except (TypeError, ValueError):
            requested = 2
    if isinstance(requested, bool):
        requested = 1
    return min(count, 4, max(1, int(requested)))


MODULE_TYPE_EXCLUDED_CLASSES = MODULE_TYPE_EXCLUDED_CLASS_NAMES


def module_type_excluded_class_indices(module_type: str, class_map: Any) -> frozenset[int]:
    """Resolve module-specific excluded classes by canonical name, never by hard-coded index."""
    try:
        module_key = normalize_module_type(module_type)
    except ValueError as exc:
        raise InferenceError(str(exc)) from exc
    excluded_names = MODULE_TYPE_EXCLUDED_CLASSES.get(module_key, frozenset())
    if not excluded_names:
        return frozenset()
    found: dict[str, int] = {}
    for index, entry in class_map.model_by_index.items():
        name = str(entry.get("name", "")).strip().casefold()
        if name in excluded_names:
            found[name] = int(index)
    missing = excluded_names.difference(found)
    if missing:
        raise InferenceError(
            "The configured QC taxonomy is missing module-specific classes: " + ", ".join(sorted(missing))
        )
    return frozenset(found.values())


def filter_detections_for_module_type(detections: list[Any], class_map: Any,
                                      module_type: str) -> list[Any]:
    """Remove predictions that are not applicable to the selected PV module technology."""
    excluded_indices = module_type_excluded_class_indices(module_type, class_map)
    if not excluded_indices:
        return list(detections)
    return [item for item in detections if int(getattr(item, "class_index", -1)) not in excluded_indices]


class InferenceCancelled(BaseException):
    """Cooperative stop signal; BaseException prevents broad per-tile handlers swallowing it."""


class InferenceMode(str, Enum):
    ORTHOMOSAIC_ONLY = "orthomosaic_only"
    ORTHOMOSAIC_WITH_RAW_FALLBACK = "orthomosaic_with_raw_fallback"
    STANDALONE_THERMAL_BATCH = "standalone_thermal_batch"


@dataclass(frozen=True)
class InferenceConfig:
    mode: InferenceMode = InferenceMode.ORTHOMOSAIC_ONLY
    tile_width: int = 1024
    tile_height: int = 1024
    overlap_fraction: float = 0.2
    conf_thresh: float = 0.25
    iou_thresh: float = 0.45
    class_agnostic_nms: bool = False
    raw_batch_size: int = 8
    raw_workers: int = 4
    tile_batch_size: int = 8
    tile_reader_workers: int = 4
    tile_prefetch_batches: int = 4
    nodata_skip_fraction: float = 0.01
    raw_consensus_floor: float = 0.15
    multi_view_consensus_min_frames: int = 3
    thermal_contrast_normalization: bool = False
    thermal_contrast_method: str = "none"
    thermal_contrast_tables_only: bool = False
    tile_raw_images: bool = True

    def __post_init__(self) -> None:
        if self.tile_width < 64 or self.tile_height < 64:
            raise ValueError("Tile width and height must be at least 64 pixels")
        if not np.isfinite(self.overlap_fraction) or not 0.0 <= self.overlap_fraction < 1.0:
            raise ValueError("Tile overlap must be finite and in [0, 1)")
        if not np.isfinite(self.conf_thresh) or not 0.0 <= self.conf_thresh <= 1.0:
            raise ValueError("Confidence threshold must be in [0, 1]")
        if not np.isfinite(self.iou_thresh) or not 0.0 <= self.iou_thresh <= 1.0:
            raise ValueError("IoU threshold must be in [0, 1]")
        if isinstance(self.raw_batch_size, bool) or not isinstance(self.raw_batch_size, int) or not 1 <= self.raw_batch_size <= 32:
            raise ValueError("Raw image batch size must be an integer in [1, 32]")
        if isinstance(self.raw_workers, bool) or not isinstance(self.raw_workers, int) or not 1 <= self.raw_workers <= 16:
            raise ValueError("Raw image loading workers must be an integer in [1, 16]")
        if isinstance(self.tile_batch_size, bool) or not isinstance(self.tile_batch_size, int) or not 1 <= self.tile_batch_size <= 32:
            raise ValueError("Orthomosaic tile batch size must be an integer in [1, 32]")
        if isinstance(self.tile_reader_workers, bool) or not isinstance(self.tile_reader_workers, int) or not 1 <= self.tile_reader_workers <= 4:
            raise ValueError("Orthomosaic tile reader workers must be an integer in [1, 4]")
        if isinstance(self.tile_prefetch_batches, bool) or not isinstance(self.tile_prefetch_batches, int) or not 1 <= self.tile_prefetch_batches <= 4:
            raise ValueError("Orthomosaic tile prefetch batches must be an integer in [1, 4]")
        if (isinstance(self.nodata_skip_fraction, bool) or not np.isfinite(self.nodata_skip_fraction)
                or not 0.0 <= float(self.nodata_skip_fraction) < 1.0):
            raise ValueError("NoData skip fraction must be finite and in [0, 1)")
        if not np.isfinite(self.raw_consensus_floor) or not 0.0 <= self.raw_consensus_floor <= 1.0:
            raise ValueError("Raw consensus floor must be finite and in [0, 1]")
        if isinstance(self.multi_view_consensus_min_frames, bool) or not 2 <= int(self.multi_view_consensus_min_frames) <= 20:
            raise ValueError("Multi-view consensus requires between 2 and 20 distinct frames")


@dataclass(frozen=True)
class AssetInferenceResult:
    asset_path: str
    coordinate_space: str  # "georeferenced" | "image_pixels"
    status: str  # "needs_review" | "partial_error" | "clean" | "decode_error" | "inference_error"
    detections: tuple[OBBDetection, ...]
    tile_count: int = 0
    processed_tile_count: int = 0
    failed_tile_count: int = 0
    skipped_nodata_tile_count: int = 0
    error: str | None = None
    sha256: str | None = None
    width: int | None = None
    height: int | None = None
    crs: str | None = None
    transform: tuple[float, ...] | None = None
    processing_unit: str = "tiles"  # "tiles" for orthomosaics, "full_image" for raw frames
    anomaly_copy_path: str | None = None
    anomaly_copy_error: str | None = None
    source_type: str = "asset"  # "primary_map" | "raw_image" | "asset"
    display_name: str | None = None
    detail_only: bool = False
    registration_status: str | None = None
    registration_method: str | None = None
    registration_inliers: int = 0
    registration_matches: int = 0
    registration_inlier_ratio: float | None = None
    registration_error: float | None = None
    registration_message: str | None = None
    mapped_detection_count: int = 0
    crs_wkt: str | None = None


DetectorFn = Callable[[np.ndarray], list[OBBDetection]]
ProgressFn = Callable[[dict[str, Any]], None]


def _apply_raster_display_scaling(
    values: np.ndarray,
    indexes: tuple[int, ...],
    scales: tuple[float, ...] | list[float],
    offsets: tuple[float, ...] | list[float],
) -> np.ndarray:
    """Apply per-band GeoTIFF scale/offset for display without claiming calibration."""
    array = np.asarray(values)
    if array.ndim != 3 or array.shape[0] != len(indexes):
        raise InferenceError("Raster display samples must have shape (selected_bands, height, width)")
    try:
        selected_scales = np.asarray([scales[index - 1] for index in indexes], dtype=np.float64)
        selected_offsets = np.asarray([offsets[index - 1] for index in indexes], dtype=np.float64)
    except (IndexError, TypeError, ValueError) as exc:
        raise InferenceError("Raster band scale/offset metadata does not match the selected bands") from exc
    if not np.isfinite(selected_scales).all() or not np.isfinite(selected_offsets).all():
        raise InferenceError("Raster band scale/offset metadata must be finite")
    if np.all(selected_scales == 1.0) and np.all(selected_offsets == 0.0):
        return array
    # Evaluate metadata in its native precision before deciding whether the
    # result can safely use the compact display dtype.
    scaled = array.astype(np.float64, copy=True)
    with np.errstate(over="ignore", invalid="ignore"):
        scaled *= selected_scales[:, None, None]
        scaled += selected_offsets[:, None, None]
    limit = np.finfo(np.float32).max
    # Display/model tensors cannot represent values beyond float32 safely.
    # Keeping huge finite float64 numbers bypasses validity masks and causes
    # numeric overflow later when converting a tile to the model input dtype.
    if array.dtype.itemsize <= 4 and not np.any(np.abs(scaled) > limit):
        return scaled.astype(np.float32)
    if np.any(~np.isfinite(scaled) | (np.abs(scaled) > limit)):
        scaled = scaled.copy()
        scaled[~np.isfinite(scaled) | (np.abs(scaled) > limit)] = np.nan
    return scaled


@lru_cache(maxsize=32)
def _cached_raster_display_profile(
    asset_value: str, mtime_ns: int, ctime_ns: int, size_bytes: int, device_id: int, inode: int,
    small_file_fingerprint: str, contrast_profile: str,
):
    """Cache stable display bands, palette and asset-wide stretch by file identity."""
    try:
        import rasterio
    except ImportError as exc:
        raise InferenceError("rasterio is required for GeoTIFF inference") from exc

    asset = Path(asset_value)
    with rasterio.open(asset) as ds:
        colorinterp = tuple(str(getattr(value, "name", value)).split(".")[-1].casefold() for value in ds.colorinterp)
        is_palette = ds.count == 1 and bool(colorinterp) and colorinterp[0] == "palette"
        indexes = (1,) if ds.count < 3 or is_palette else (1, 2, 3)
        if ds.count >= 3 and not is_palette:
            # Explicit GDAL colour roles take precedence over storage order.
            roles = ("red", "green", "blue")
            if all(colorinterp.count(role) == 1 for role in roles):
                indexes = tuple(colorinterp.index(role) + 1 for role in roles)
            else:
                # Accept exact descriptive band names, never guess from band count.
                descriptions = tuple(str(value or "").strip().casefold() for value in ds.descriptions)
                if all(descriptions.count(role) == 1 for role in roles):
                    indexes = tuple(descriptions.index(role) + 1 for role in roles)
                else:
                    # Only use explicitly unit-labelled centre wavelengths.
                    candidates = {role: [] for role in roles}
                    for band in range(1, ds.count + 1):
                        tags = {str(k).casefold(): str(v).strip().casefold()
                                for k, v in ds.tags(band).items()}
                        raw = tags.get("center_wavelength", tags.get("wavelength"))
                        unit = tags.get("wavelength_units", tags.get("wavelength_unit", ""))
                        try:
                            wavelength = float(raw)
                        except (TypeError, ValueError):
                            continue
                        if unit in {"um", "µm", "micrometer", "micrometers", "micrometre", "micrometres"}:
                            wavelength *= 1000.0
                        elif unit not in {"nm", "nanometer", "nanometers", "nanometre", "nanometres"}:
                            continue
                        for role, low, high in (("blue", 450, 495), ("green", 500, 570), ("red", 620, 690)):
                            if low <= wavelength <= high:
                                candidates[role].append(band)
                    if all(len(candidates[role]) == 1 for role in roles):
                        indexes = tuple(candidates[role][0] for role in roles)
        palette_values = None
        if is_palette:
            try:
                cmap = ds.colormap(1)
                expected_indexes = range(256)
                if len(cmap) != 256 or any(index not in cmap for index in expected_indexes):
                    raise InferenceError(
                        f"Palette-indexed raster {asset.name} does not contain a complete 256-entry colour table"
                    )
                palette = np.zeros((256, 3), dtype=np.uint8)
                for index, color in cmap.items():
                    palette[int(index)] = np.asarray(color[:3], dtype=np.uint8)
                palette_values = tuple(tuple(int(v) for v in row) for row in palette)
            except InferenceError:
                raise
            except Exception as exc:
                raise InferenceError(f"Could not read the embedded palette from {asset.name}: {exc}") from exc

        value_range = None
        # Explicit physical units, not band count or pixel magnitude, identify reflectance.
        reflectance = not is_palette and all(
            str(ds.units[i - 1] or "").strip().casefold() in {"reflectance", "unitless reflectance"}
            for i in indexes
        )
        if reflectance:
            value_range = (0.0, 1.0)
        if not reflectance and not is_palette and any(str(ds.dtypes[i - 1]).lower() not in {"uint8", "int8"} for i in indexes):
            try:
                # Sample the entire footprint with bounded memory, including interior rows.
                sample_h, sample_w = min(1024, ds.height), min(1024, ds.width)
                sample = ds.read(indexes=list(indexes),
                                 out_shape=(len(indexes), sample_h, sample_w), masked=True)
                values = _apply_raster_display_scaling(
                    np.asarray(sample.data), indexes, ds.scales, ds.offsets
                ).astype(np.float32, copy=False)
                valid = ~np.ma.getmaskarray(sample) & np.isfinite(values)
                valid &= (ds.dataset_mask(out_shape=(sample_h, sample_w)) > 0)[None, :, :]
                if np.any(valid):
                    from .thermal_contrast import estimate_value_range
                    measured = estimate_value_range(values[valid], contrast_profile)
                    value_range = measured
                    # Independent stretches are opt-in: thermal colour ratios stay intact.
                    if ds.tags().get("SOLARPV_NORMALIZATION", "").strip().casefold() == "per_band" and len(indexes) == 3:
                        ranges = []
                        for band_values, band_valid in zip(values, valid):
                            measured = estimate_value_range(band_values[band_valid], contrast_profile)
                            ranges.append(measured or (0.0, 0.0))
                        value_range = tuple(ranges)
            except Exception:
                logging.warning("Could not calculate a raster-wide display range for %s; using local scaling", asset, exc_info=True)
        return indexes, value_range, palette_values


_SMALL_RASTER_PROFILE_HASH_LIMIT = 8 * 1024 * 1024


def _small_raster_profile_fingerprint(path: Path, size_bytes: int) -> str:
    """Hash small raster assets so Windows same-size/same-timestamp edits invalidate cache.

    Large orthomosaics deliberately remain stat-keyed: hashing multi-gigabyte files for
    each map tile request would defeat the bounded windowed raster pipeline.
    """
    if size_bytes < 0 or size_bytes > _SMALL_RASTER_PROFILE_HASH_LIMIT:
        return ""
    digest = hashlib.blake2b(digest_size=16)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def get_raster_display_profile(asset: str | Path):
    """Return a cached asset-wide display profile shared by inference, annotation and XYZ tiles."""
    path = Path(asset).expanduser().resolve(strict=True)
    stat = path.stat()
    from .thermal_contrast import active_profile_name
    fingerprint = _small_raster_profile_fingerprint(path, int(stat.st_size))
    return _cached_raster_display_profile(
        str(path), stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size,
        int(getattr(stat, "st_dev", 0)), int(getattr(stat, "st_ino", 0)), fingerprint, active_profile_name(),
    )


@contextmanager
def _open_asset_window_reader(asset: Path, info, *, model_profile=None):
    """Open an asset once and serve all tile windows with a consistent display profile."""
    if info.kind == "raster":
        try:
            import rasterio
            from rasterio.windows import Window
        except ImportError as exc:
            raise InferenceError("rasterio is required for GeoTIFF inference") from exc
        if model_profile is None:
            indexes, value_range, palette_values = get_raster_display_profile(asset)
        else:
            indexes, value_range = model_profile
            palette_values = None
        with rasterio.open(asset) as ds:
            if (ds.width, ds.height) != (info.width, info.height):
                raise InferenceError("Raster dimensions changed after asset inspection.")
            if info.transform is not None and tuple(ds.transform)[:6] != tuple(info.transform):
                raise InferenceError("Raster geotransform changed after asset inspection.")
            from rasterio.crs import CRS
            expected_crs = CRS.from_user_input(info.crs_wkt or info.crs) if (info.crs_wkt or info.crs) else None
            if ds.crs != expected_crs:
                raise InferenceError("Raster CRS changed after asset inspection.")
            if model_profile is not None and (
                not indexes or any(index < 1 or index > ds.count for index in indexes)
            ):
                raise InferenceError("Raster does not contain the ONNX model's declared input bands.")
            def read_window(x_off: int, y_off: int, width: int, height: int):
                x_off, y_off, width, height = _validated_window(x_off, y_off, width, height)
                if x_off + width > ds.width or y_off + height > ds.height:
                    raise InferenceError("Requested inference window is outside the raster bounds.")
                win = Window(x_off, y_off, width, height)
                dataset_valid = ds.dataset_mask(window=win) > 0
                if palette_values is not None:
                    indexed = ds.read(1, window=win, masked=True)
                    values = np.asarray(indexed.data)
                    valid = (~np.ma.getmaskarray(indexed)) & dataset_valid
                    valid &= _palette_index_valid_mask(values, len(palette_values))
                    rgb = raster_window_to_rgb(values, valid, value_range, palette_values, channel_first=False)
                    rgb_chw = np.moveaxis(rgb, -1, 0)
                    return rgb_chw, np.repeat(valid[None, :, :], 3, axis=0)
                data = ds.read(indexes=list(indexes), window=win, masked=True)
                valid = ~np.ma.getmaskarray(data)
                valid &= dataset_valid[None, :, :]
                values = _apply_raster_display_scaling(
                    np.asarray(data.data), indexes, ds.scales, ds.offsets
                )
                valid &= np.isfinite(values)
                return values, valid

            yield read_window, value_range
        return

    if model_profile is not None:
        raise InferenceError("Multiband ONNX models require raster input with the declared bands.")
    try:
        from PIL import Image
    except ImportError as exc:
        raise InferenceError("Pillow is required for standard-image inference") from exc
    with Image.open(asset) as source:
        def read_window(x_off: int, y_off: int, width: int, height: int):
            crop = source.crop((x_off, y_off, x_off + width, y_off + height))
            if crop.mode in ("1", "L", "I", "I;16", "I;16B", "I;16L", "F"):
                values = np.asarray(crop).copy()
                return values, np.isfinite(values)
            if crop.mode == "RGB":
                rgb = np.asarray(crop).copy()
                return rgb, np.ones(rgb.shape[:2], dtype=bool)
            if crop.mode == "RGBA":
                rgba = np.asarray(crop)
                return rgba[:, :, :3].copy(), rgba[:, :, 3] > 0
            if "A" in crop.getbands() or "transparency" in crop.info:
                rgba = np.asarray(crop.convert("RGBA"))
                return rgba[:, :, :3].copy(), rgba[:, :, 3] > 0
            rgb = np.asarray(crop.convert("RGB"))
            return rgb, np.ones(rgb.shape[:2], dtype=bool)

        yield read_window, None


def _to_rgb_uint8(
    arr: np.ndarray,
    valid_mask: np.ndarray | None = None,
    value_range: tuple[float, float] | tuple[tuple[float, float], ...] | None = None,
    *,
    channel_first: bool | None = None,
) -> np.ndarray:
    """Convert a raster window to RGB uint8 using only valid samples for scaling.

    Validity is retained per band. A masked band does not erase otherwise valid
    colour channels at the same pixel, while pixels with no valid selected bands
    remain black. A single shared min/max preserves the source colour ratios.
    """
    a = np.asarray(arr)
    is_channel_first = (
        bool(channel_first) if channel_first is not None
        else a.ndim == 3 and a.shape[0] in (1, 3, 4) and a.shape[2] not in (1, 3, 4)
    )
    if is_channel_first:
        a = np.transpose(a, (1, 2, 0))
    if a.ndim == 2:
        a = np.repeat(a[:, :, None], 3, axis=2)
    elif a.ndim == 3 and a.shape[2] == 1:
        a = np.repeat(a, 3, axis=2)
    elif a.ndim == 3 and a.shape[2] >= 3:
        a = a[:, :, :3]
    else:
        raise InferenceError(f"Unsupported tile array shape: {a.shape}")

    channel_valid = np.isfinite(a)
    if valid_mask is not None:
        mask = np.asarray(valid_mask, dtype=bool)
        mask_channel_first = (
            bool(channel_first) if channel_first is not None
            else mask.ndim == 3 and mask.shape[0] in (1, 3, 4) and mask.shape[2] not in (1, 3, 4)
        )
        if mask_channel_first:
            mask = np.transpose(mask, (1, 2, 0))
        if mask.ndim == 2:
            if mask.shape != a.shape[:2]:
                raise InferenceError(f"Validity mask shape {mask.shape} does not match tile {a.shape[:2]}")
            mask = mask[:, :, None]
        elif mask.ndim == 3:
            if mask.shape[:2] != a.shape[:2]:
                raise InferenceError(f"Validity mask shape {mask.shape} does not match tile {a.shape}")
            if mask.shape[2] == 1:
                mask = np.repeat(mask, a.shape[2], axis=2)
            elif mask.shape[2] >= a.shape[2]:
                mask = mask[:, :, :a.shape[2]]
            else:
                raise InferenceError(f"Validity mask has {mask.shape[2]} bands; tile has {a.shape[2]}")
        else:
            raise InferenceError(f"Unsupported validity mask shape: {mask.shape}")
        channel_valid &= mask

    if a.dtype == np.uint8 and value_range is None:
        result = a.copy()
        result[~channel_valid] = 0
        return result

    valid_values = a[channel_valid]
    if valid_values.size == 0:
        return np.zeros(a.shape, dtype=np.uint8)
    if value_range is not None and np.asarray(value_range).shape == (3, 2):
        ranges = np.asarray(value_range, dtype=np.float32)
        lo, hi = ranges[:, 0], ranges[:, 1]
        usable = np.isfinite(lo) & np.isfinite(hi) & (hi > lo)
        denominator = np.where(usable, hi - lo, 1.0)
        scaled = np.clip((a.astype(np.float32) - np.where(usable, lo, 0.0)) / denominator * 255.0, 0.0, 255.0)
        result = np.nan_to_num(scaled, nan=0.0, posinf=0.0, neginf=0.0).astype(np.uint8)
        result[~channel_valid | ~usable] = 0
        return result
    lo, hi = value_range if value_range is not None else (float(np.min(valid_values)), float(np.max(valid_values)))
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        return np.zeros(a.shape, dtype=np.uint8)

    # Convert only finite, valid values; masked/NaN/Inf samples are explicitly zeroed.
    scaled = np.clip((a.astype(np.float32) - lo) / (hi - lo) * 255.0, 0.0, 255.0)
    result = np.nan_to_num(scaled, nan=0.0, posinf=0.0, neginf=0.0).astype(np.uint8)
    result[~channel_valid] = 0
    return result


def _palette_index_valid_mask(indexes: np.ndarray, palette_size: int) -> np.ndarray:
    """Return true only for finite integer indices represented by the palette."""
    values = np.asarray(indexes)
    if palette_size < 1:
        raise InferenceError("Raster color table is empty")
    try:
        finite = np.isfinite(values)
        integral = finite & (values == np.floor(values))
        return integral & (values >= 0) & (values < palette_size)
    except (TypeError, ValueError) as exc:
        raise InferenceError("Palette indices must be finite numeric values") from exc


def _to_multiband_float(
    arr: np.ndarray, valid_mask: np.ndarray | None,
    ranges: tuple[tuple[float, float], ...],
) -> np.ndarray:
    """Normalize declared raster input bands to finite HWC float32 [0,1]."""
    source = np.asarray(arr)
    if source.ndim != 3 or source.shape[0] != len(ranges):
        raise InferenceError("Raster input bands do not match the ONNX model's explicit profile.")
    values = np.moveaxis(source, 0, -1)
    bounds = np.asarray(ranges, dtype=np.float64)
    if (bounds.shape != (source.shape[0], 2) or not np.isfinite(bounds).all()
            or np.any(bounds[:, 1] <= bounds[:, 0])):
        raise InferenceError("ONNX band normalization ranges are invalid.")
    valid = np.isfinite(values)
    if valid_mask is not None:
        mask = np.asarray(valid_mask, dtype=bool)
        if mask.shape != source.shape:
            raise InferenceError("Multiband raster validity mask has a mismatched shape.")
        valid &= np.moveaxis(mask, 0, -1)
    # Work one band at a time in float64 to avoid float32 overflow and
    # avoid allocating a full multispectral float64 image.
    normalized = np.empty(values.shape, dtype=np.float32)
    for index, (low, high) in enumerate(bounds):
        band = np.where(valid[..., index], values[..., index], low).astype(np.float64, copy=False)
        np.clip(band, low, high, out=band)
        with np.errstate(over="ignore"):
            span = high - low
        if np.isfinite(span):
            # Subtract first to preserve closely spaced representable bounds.
            band = (band - low) / span
        else:
            # Only rescale when the finite endpoints have an overflowing span.
            scale = max(abs(low), abs(high))
            lo, hi = low / scale, high / scale
            band = (band / scale - lo) / (hi - lo)
        normalized[..., index] = np.clip(band, 0.0, 1.0)
    normalized[~valid] = 0.0
    return normalized


def raster_window_to_rgb(
    arr: np.ndarray,
    valid_mask: np.ndarray | None,
    value_range: tuple[float, float] | tuple[tuple[float, float], ...] | None,
    palette_values: tuple[tuple[int, int, int], ...] | None = None,
    *,
    channel_first: bool = True,
) -> np.ndarray:
    """Render one Rasterio window using the shared asset-wide display profile.

    Palette-indexed rasters are expanded through their GDAL color table; all other
    arrays use the same finite/masked percentile stretch as inference. The result
    is always H×W×3 uint8 and is suitable for previews, annotations and XYZ tiles.
    """
    values = np.asarray(arr)
    if palette_values is not None:
        if values.ndim == 3 and channel_first:
            indexes = values[0]
        elif values.ndim == 3 and not channel_first:
            indexes = values[:, :, 0]
        elif values.ndim == 2:
            indexes = values
        else:
            raise InferenceError(f"Unsupported palette raster shape: {values.shape}")
        palette = np.asarray(palette_values, dtype=np.uint8)
        if palette.ndim != 2 or palette.shape[1] != 3 or palette.shape[0] == 0:
            raise InferenceError("Raster color table must contain RGB entries")
        valid_indexes = _palette_index_valid_mask(indexes, len(palette))
        if valid_mask is not None:
            mask = np.asarray(valid_mask, dtype=bool)
            if mask.ndim == 3:
                mask = mask[0] if channel_first else mask[:, :, 0]
            if mask.shape != indexes.shape:
                raise InferenceError(f"Palette validity mask {mask.shape} does not match raster {indexes.shape}")
            valid_indexes &= mask
        rgb = np.zeros((*indexes.shape, 3), dtype=np.uint8)
        if np.any(valid_indexes):
            lookup = np.asarray(indexes[valid_indexes], dtype=np.int64)
            rgb[valid_indexes] = palette[lookup]
        return rgb
    return _to_rgb_uint8(values, valid_mask, value_range=value_range, channel_first=channel_first)


def _pad_tile(tile_rgb: np.ndarray, win: TileWindow) -> np.ndarray:
    if win.pad_right == 0 and win.pad_bottom == 0:
        return tile_rgb
    return np.pad(
        tile_rgb,
        ((0, win.pad_bottom), (0, win.pad_right), (0, 0)),
        mode="constant",
        constant_values=0,
    )


def _map_tile_detection_to_parent(det: OBBDetection, win: TileWindow) -> OBBDetection | None:
    """Map a complete OBB to parent pixels; reject any box outside real tile pixels.

    Do not clip detections at tile/image edges: that would turn a partial issue
    into a smaller, misleading annotation. Overlapping tiles provide another
    opportunity to detect the complete issue on a neighbouring tile.
    """
    points = np.asarray(det.polygon, dtype=float)
    if points.shape != (4, 2) or not np.isfinite(points).all():
        return None
    # The detector sees padded tiles, but only these coordinates are real source pixels.
    # Correct sub-pixel trigonometric jitter only where this tile touches the actual
    # outer orthomosaic perimeter. Internal tile seams remain strictly non-clipping.
    points = points.copy()
    outer_epsilon = 0.5
    if win.x_off == 0:
        left_jitter = (points[:, 0] < 0.0) & (points[:, 0] >= -outer_epsilon)
        points[left_jitter, 0] = 0.0
    if win.y_off == 0:
        top_jitter = (points[:, 1] < 0.0) & (points[:, 1] >= -outer_epsilon)
        points[top_jitter, 1] = 0.0
    if win.source_width is not None and win.x_off + win.width >= win.source_width:
        right_jitter = (points[:, 0] > float(win.width)) & (points[:, 0] <= float(win.width) + outer_epsilon)
        points[right_jitter, 0] = float(win.width)
    if win.source_height is not None and win.y_off + win.height >= win.source_height:
        bottom_jitter = (points[:, 1] > float(win.height)) & (points[:, 1] <= float(win.height) + outer_epsilon)
        points[bottom_jitter, 1] = float(win.height)
    if (
        np.any(points[:, 0] < 0.0) or np.any(points[:, 1] < 0.0)
        or np.any(points[:, 0] > float(win.width))
        or np.any(points[:, 1] > float(win.height))
    ):
        return None
    # Perimeter snapping can collapse very small boxes; never export invalid geometry.
    if _valid_polygon(points) is None:
        return None
    shifted = tuple((float(x) + win.x_off, float(y) + win.y_off) for x, y in points)
    # Preserve all detector provenance (frame IDs, consensus, view weights and
    # stitched identity) while changing only the tile-local polygon and source ID.
    # Reconstructing an OBBDetection here silently dropped these fields.
    return replace(det, polygon=shifted, source_id=det.source_id or win.tile_id)


def apply_multiview_consensus(
    detections: list[OBBDetection], *, confidence_threshold: float, minimum_frames: int = 3,
) -> tuple[list[OBBDetection], int]:
    """Keep ordinary detections and promote only low-confidence, distinct-frame consensus.

    Confidence is never inflated. The output carries a promotion flag and the number
    of unique source frames so downstream reviewers can distinguish evidence from score.
    """
    kept: list[OBBDetection] = []
    promoted = 0
    for detection in detections:
        frame_count = distinct_source_frame_count(detection)
        if float(detection.confidence) >= float(confidence_threshold):
            kept.append(replace(detection, consensus_frame_count=frame_count))
        elif frame_count >= int(minimum_frames):
            kept.append(replace(detection, consensus_frame_count=frame_count, consensus_promoted=True))
            promoted += 1
    return kept, promoted


class InferencePipeline:
    """Deterministic three-mode inference pipeline."""

    def __init__(
        self,
        detector_fn: DetectorFn,
        config: InferenceConfig | None = None,
        progress_callback: ProgressFn | None = None,
        batch_detector_fn: Callable[[list[np.ndarray]], list[list[OBBDetection]]] | None = None,
        cancel_check: Callable[[], bool] | None = None,
        raw_batch_detector_fn: Callable[[list[np.ndarray], float], list[list[OBBDetection]]] | None = None,
        multiband_profile: tuple[tuple[int, ...], tuple[tuple[float, float], ...]] | None = None,
    ):
        self.detector_fn = detector_fn
        self.batch_detector_fn = batch_detector_fn
        self.raw_batch_detector_fn = raw_batch_detector_fn
        self.config = config or InferenceConfig()
        self.progress_callback = progress_callback
        self.cancel_check = cancel_check
        self._adaptive_raw_batch_size = self.config.raw_batch_size
        self._adaptive_tile_batch_size = self.config.tile_batch_size
        self.multiband_profile = multiband_profile

    def _check_cancelled(self) -> None:
        if self.cancel_check is not None and self.cancel_check():
            raise InferenceCancelled("Inference cancellation requested; stopped at a safe processing boundary.")

    def _progress(self, **values: Any) -> None:
        self._check_cancelled()
        if self.progress_callback is not None:
            try:
                self.progress_callback(values)
            except Exception:
                # UI/progress reporting must never interrupt image inference, but
                # the lost update must remain visible in the application log.
                logging.warning("Inference progress callback failed; continuing image processing.", exc_info=True)

    def _predict_tile_batch(self, images: list[np.ndarray]) -> list[tuple[list[OBBDetection] | None, str | None]]:
        """Predict a bounded tile batch; split on CUDA OOM and isolate tile failures."""
        self._check_cancelled()
        if not images:
            return []
        if self.batch_detector_fn is None or len(images) == 1:
            results: list[tuple[list[OBBDetection] | None, str | None]] = []
            for image in images:
                self._check_cancelled()
                try:
                    results.append((self.detector_fn(image), None))
                except InferenceCancelled:
                    raise
                except Exception as exc:
                    if self._is_fatal_provider_error(exc):
                        raise InferenceError(f"Inference provider/session failed: {exc}") from exc
                    results.append((None, str(exc)))
            return results
        try:
            batch_results = self.batch_detector_fn(images)
            if not isinstance(batch_results, list) or len(batch_results) != len(images):
                raise InferenceError("Batched detector returned an unexpected number of tile results.")
            return [(list(detections), None) for detections in batch_results]
        except InferenceCancelled:
            raise
        except Exception as exc:
            if self._is_memory_error(exc) and len(images) > 1:
                self._release_cuda_cache()
                midpoint = max(1, len(images) // 2)
                self._adaptive_tile_batch_size = min(self._adaptive_tile_batch_size, midpoint)
                return self._predict_tile_batch(images[:midpoint]) + self._predict_tile_batch(images[midpoint:])
            if self._is_fatal_provider_error(exc):
                raise InferenceError(f"Batched inference provider/session failed; refusing repeated per-tile retries: {exc}") from exc
            # Preserve the root batch error and check cancellation before every fallback call.
            import logging
            logging.warning("Tile batch inference failed; retrying individually: %s", exc, exc_info=True)
            results = []
            consecutive_failures = 0
            for image in images:
                self._check_cancelled()
                try:
                    results.append((self.detector_fn(image), None))
                    consecutive_failures = 0
                except InferenceCancelled:
                    raise
                except Exception as single_exc:
                    results.append((None, str(single_exc)))
                    consecutive_failures += 1
                    if self._is_fatal_provider_error(single_exc) or consecutive_failures >= 3:
                        remaining = len(images) - len(results)
                        results.extend([(None, f"Aborted after repeated tile inference failures: {single_exc}")] * remaining)
                        break
            return results

    def run_asset(self, path: str | Path, *, coordinate_space: str, inspection=None) -> AssetInferenceResult:
        """Run orthomosaic inference on overlapping tiles, never on the full mosaic."""
        asset = Path(path)
        try:
            info = inspection or inspect_asset(asset, calculate_hash=False)
        except (IngestError, OSError) as exc:
            return AssetInferenceResult(
                asset_path=str(asset), coordinate_space=coordinate_space, status="decode_error",
                detections=(), tile_count=0, error=str(exc), sha256=None,
            )

        digest = info.sha256 or None
        windows = make_tile_windows(
            info.width, info.height, overlap_fraction=self.config.overlap_fraction,
            tile_width=self.config.tile_width, tile_height=self.config.tile_height,
        )
        all_dets: list[OBBDetection] = []
        tile_errors: list[str] = []
        processed_tile_count = 0
        skipped_nodata_tile_count = 0
        tile_offset = 0
        self._adaptive_tile_batch_size = self.config.tile_batch_size
        self._progress(
            phase="tiling", asset_path=str(asset), tile_current=0, tile_total=len(windows),
            message=f"Created {len(windows)} overlapping {self.config.tile_width}×{self.config.tile_height} tiles.",
        )
        try:
            import queue
            import threading

            # A bounded reader pool decompresses independent windows concurrently.
            # Each task owns a Rasterio/Pillow reader context; no dataset handle is
            # shared across threads. A four-batch queue overlaps decoding with GPU work.
            from concurrent.futures import ThreadPoolExecutor
            # Bound prepared image buffers independently of model/GDAL memory.
            channels = 3 if self.multiband_profile is None else len(self.multiband_profile[0])
            bytes_per_channel = 1 if self.multiband_profile is None else 4
            tile_bytes = self.config.tile_width * self.config.tile_height * channels * bytes_per_channel
            buffer_budget = 256 * 1024 * 1024
            # Reserve one batch for the consumer and one for the producer.
            memory_batch_limit = max(1, buffer_budget // max(1, 3 * tile_bytes))
            effective_batch_size = min(self.config.tile_batch_size, memory_batch_limit)
            queue_limit = max(1, min(self.config.tile_prefetch_batches,
                                     buffer_budget // max(1, effective_batch_size * tile_bytes) - 2))
            batch_queue: queue.Queue = queue.Queue(maxsize=queue_limit)
            producer_stop = threading.Event()
            producer_done = object()

            def publish(item) -> bool:
                while not producer_stop.is_set():
                    try:
                        batch_queue.put(item, timeout=0.2)
                        return True
                    except queue.Full:
                        continue
                return False

            reader_local = threading.local()
            reader_contexts = []
            reader_contexts_lock = threading.Lock()

            def initialize_reader() -> None:
                """Open one independent dataset handle for each persistent pool thread."""
                context = (_open_asset_window_reader(asset, info) if self.multiband_profile is None
                           else _open_asset_window_reader(asset, info, model_profile=self.multiband_profile))
                reader = context.__enter__()
                reader_local.context = context
                reader_local.reader = reader
                with reader_contexts_lock:
                    reader_contexts.append(context)

            from .thermal_contrast import apply_thermal_contrast_normalization, resolve_contrast_method

            effective_contrast_method = resolve_contrast_method(
                self.config.thermal_contrast_method,
                legacy_enabled=self.config.thermal_contrast_normalization,
            )
            normalized_orthomosaic_rgb = None
            normalized_orthomosaic_valid = None
            if effective_contrast_method != "none" and self.multiband_profile is None and info.kind == "raster" and (info.width * info.height) <= 120_000_000:
                with _open_asset_window_reader(asset, info) as (full_read_window, full_value_range):
                    full_raw, full_valid = full_read_window(0, 0, info.width, info.height)
                    full_rgb = _to_rgb_uint8(full_raw, full_valid, value_range=full_value_range, channel_first=True)
                    del full_raw
                    normalized_orthomosaic_rgb = apply_thermal_contrast_normalization(
                        full_rgb,
                        full_valid,
                        method=effective_contrast_method,
                        tables_only=self.config.thermal_contrast_tables_only,
                    )
                    if full_valid is not None:
                        v = np.asarray(full_valid, dtype=bool)
                        normalized_orthomosaic_valid = np.any(v, axis=0) if v.ndim == 3 else v
                    del full_valid, full_rgb

            def _read_tile_chunk(chunk: list[TileWindow]):
                """Read a lane using the calling pool thread's persistent reader handle."""
                prepared: list[tuple[TileWindow, np.ndarray | None, str | None, bool]] = []
                read_window, value_range = reader_local.reader
                for win in chunk:
                    if producer_stop.is_set():
                        break
                    try:
                        if normalized_orthomosaic_rgb is not None:
                            if normalized_orthomosaic_valid is not None:
                                v_slice = normalized_orthomosaic_valid[win.y_off:win.y_off + win.height, win.x_off:win.x_off + win.width]
                                valid_fraction = float(v_slice.mean()) if v_slice.size else 0.0
                                if valid_fraction == 0.0 or valid_fraction < self.config.nodata_skip_fraction:
                                    prepared.append((win, None, None, True))
                                    continue
                            tile_data = normalized_orthomosaic_rgb[
                                win.y_off:win.y_off + win.height,
                                win.x_off:win.x_off + win.width,
                            ].copy()
                        else:
                            raw_win, valid_mask = read_window(win.x_off, win.y_off, win.width, win.height)
                            if valid_mask is not None:
                                valid = np.asarray(valid_mask, dtype=bool)
                                # A pixel is usable if at least one selected display band is valid.
                                pixel_valid = np.any(valid, axis=0) if valid.ndim == 3 else valid
                                valid_fraction = float(pixel_valid.mean()) if pixel_valid.size else 0.0
                                if valid_fraction == 0.0 or valid_fraction < self.config.nodata_skip_fraction:
                                    prepared.append((win, None, None, True))
                                    continue
                            tile_data = (
                                _to_rgb_uint8(raw_win, valid_mask, value_range=value_range,
                                              channel_first=(info.kind == "raster"))
                                if self.multiband_profile is None else
                                _to_multiband_float(raw_win, valid_mask, self.multiband_profile[1])
                            )
                            if effective_contrast_method != "none" and self.multiband_profile is None:
                                tile_data = apply_thermal_contrast_normalization(
                                    tile_data,
                                    valid_mask,
                                    method=effective_contrast_method,
                                    tables_only=self.config.thermal_contrast_tables_only,
                                )
                        tile_rgb = _pad_tile(tile_data, win)
                        prepared.append((win, tile_rgb, None, False))
                    except Exception as read_exc:
                        prepared.append((win, None, f"{win.tile_id}: tile read/preparation failed: {read_exc}", False))
                        logging.warning("Could not prepare orthomosaic tile %s", win.tile_id, exc_info=True)
                return prepared

            def produce_tile_batches() -> None:
                nonlocal skipped_nodata_tile_count
                try:
                    offset = 0
                    reader_count = min(int(self.config.tile_reader_workers), 4)
                    with ThreadPoolExecutor(max_workers=reader_count, thread_name_prefix="solar-tile-reader",
                                            initializer=initialize_reader) as readers:
                        while offset < len(windows) and not producer_stop.is_set():
                            batch_size = max(1, min(effective_batch_size, self._adaptive_tile_batch_size))
                            batch_windows = windows[offset:offset + batch_size]
                            # Keep each worker on a deterministic subset and retain order
                            # when the chunk results are merged for inference.
                            chunks = [batch_windows[index::reader_count] for index in range(reader_count)]
                            chunks = [chunk for chunk in chunks if chunk]
                            chunk_results = list(readers.map(_read_tile_chunk, chunks))
                            by_tile: dict[str, tuple[TileWindow, np.ndarray | None, str | None, bool]] = {}
                            for chunk_result in chunk_results:
                                for result in chunk_result:
                                    by_tile[result[0].tile_id] = result
                            batch_images: list[np.ndarray] = []
                            valid_windows: list[TileWindow] = []
                            batch_errors: list[str] = []
                            for win in batch_windows:
                                result = by_tile.get(win.tile_id)
                                if result is None:
                                    continue
                                _, tile_rgb, error_message, skipped = result
                                if skipped:
                                    skipped_nodata_tile_count += 1
                                elif error_message:
                                    batch_errors.append(error_message)
                                elif tile_rgb is not None:
                                    batch_images.append(tile_rgb)
                                    valid_windows.append(win)
                            if producer_stop.is_set():
                                break
                            if not publish((offset, batch_windows, batch_images, valid_windows, batch_errors)):
                                break
                            offset += len(batch_windows)
                except BaseException as producer_exc:
                    logging.exception("Orthomosaic tile producer failed for %s", asset)
                    publish(("producer_error", producer_exc))
                finally:
                    # ThreadPoolExecutor.__exit__ has joined every reader thread.
                    # Close thread-owned GDAL handles only after no worker can still
                    # be inside ds.read() or ds.dataset_mask(), even on exceptions.
                    for context in reader_contexts:
                        try:
                            context.__exit__(None, None, None)
                        except Exception:
                            logging.debug("Could not close a tile reader cleanly", exc_info=True)
                    publish(producer_done)
            producer = threading.Thread(
                target=produce_tile_batches, daemon=True,
                name=f"ortho-tile-prefetch-{asset.stem[:24]}",
            )
            producer.start()
            pending_batch_tiles = 0
            try:
                while True:
                    self._check_cancelled()
                    try:
                        item = batch_queue.get(timeout=0.2)
                    except queue.Empty:
                        if not producer.is_alive() and batch_queue.empty():
                            break
                        continue
                    if item is producer_done:
                        break
                    if isinstance(item, tuple) and item and item[0] == "producer_error":
                        producer_error = item[1]
                        # Cooperative cancellation is a control-flow signal, not
                        # a failed tile. Preserve BaseException subclasses so the
                        # job/worker layer can mark the run cancelled accurately.
                        if isinstance(producer_error, BaseException) and not isinstance(producer_error, Exception):
                            raise producer_error
                        raise InferenceError(f"Tile reader failed: {producer_error}") from producer_error

                    batch_start, batch_windows, batch_images, valid_windows, batch_errors = item
                    tile_errors.extend(batch_errors)
                    tile_offset = batch_start + len(batch_windows)
                    pending_batch_tiles = len(valid_windows)
                    if batch_images:
                        self._progress(
                            phase="detecting_tiles", asset_path=str(asset),
                            tile_current=batch_start, tile_total=len(windows), batch_size=len(batch_images),
                            message=(f"Running YOLO26-OBB on tile batch: {batch_start + 1}–"
                                     f"{batch_start + len(batch_windows)} of {len(windows)}."),
                        )
                        predictions = self._predict_tile_batch(batch_images)
                        for win, (tile_dets, prediction_error) in zip(valid_windows, predictions):
                            self._check_cancelled()
                            pending_batch_tiles = max(0, pending_batch_tiles - 1)
                            if prediction_error or tile_dets is None:
                                tile_errors.append(f"{win.tile_id}: inference failed: {prediction_error or 'no result'}")
                                continue
                            processed_tile_count += 1
                            for det in tile_dets:
                                confidence = float(det.confidence)
                                if np.isfinite(confidence) and confidence >= self.config.conf_thresh:
                                    mapped = _map_tile_detection_to_parent(det, win)
                                    if mapped is not None:
                                        all_dets.append(mapped)
                    pending_batch_tiles = 0
                    self._progress(
                        phase="detecting_tiles", asset_path=str(asset), tile_current=tile_offset,
                        tile_total=len(windows), batch_size=len(batch_windows),
                        message=f"Processed {tile_offset} of {len(windows)} orthomosaic tiles.",
                    )
            finally:
                producer_stop.set()
                # Stop publishing immediately, then wait for active reads and handle cleanup.
                # Returning early would allow a subsequent job to race with live GDAL readers.
                producer.join()

        except Exception as exc:
            return AssetInferenceResult(
                asset_path=str(asset), coordinate_space=coordinate_space, status="inference_error",
                detections=(), tile_count=len(windows),
                error=f"Tile processing failed for {asset.name}: {exc}", sha256=digest,
                processed_tile_count=processed_tile_count,
                failed_tile_count=len(tile_errors) + pending_batch_tiles + max(0, len(windows) - tile_offset),
                skipped_nodata_tile_count=skipped_nodata_tile_count,
                width=info.width, height=info.height, crs=info.crs, transform=info.transform, crs_wkt=info.crs_wkt,
            )

        self._progress(
            phase="merging", asset_path=str(asset), tile_current=len(windows), tile_total=len(windows),
            message="Merging duplicate OBB detections across overlapping tiles.",
        )
        merged = deduplicate_tile_detections(
            all_dets, iou_threshold=self.config.iou_thresh,
            class_agnostic=self.config.class_agnostic_nms,
            ground_transform=info.transform if coordinate_space == "georeferenced" and info.crs else None,
        )
        # Standard tile NMS removes duplicate observations; this second, stricter
        # class-aware pass reconstructs one logical defect from adjacent tile fragments
        # for the explicitly configured string/tracker/table classes only.
        merged = stitch_tile_spanning_detections(merged)
        if coordinate_space == "georeferenced" and info.crs and info.transform and len(merged) > 1:
            from .geo_nms import GeoNMSConfig, geospatial_nms

            a, b, c, d, e, f = info.transform[:6]
            geo_inputs = [
                {
                    "_idx": idx,
                    "class_index": det.class_index,
                    "confidence": det.confidence,
                    "geo_polygon": [[a * x + b * y + c, d * x + e * y + f] for x, y in det.polygon],
                }
                for idx, det in enumerate(merged)
            ]
            kept_geo = geospatial_nms(
                geo_inputs,
                config=GeoNMSConfig(
                    iou_threshold=self.config.iou_thresh,
                    class_agnostic=self.config.class_agnostic_nms,
                ),
            )
            merged = [merged[item["_idx"]] for item in kept_geo]
        error = None
        if tile_errors:
            error = f"{len(tile_errors)} tile(s) could not be processed. First issue: {tile_errors[0]}"
        if skipped_nodata_tile_count == len(windows) and not merged and not tile_errors:
            # An entirely NoData raster must never be reported as a successful clean scan.
            status = "inference_error"
            error = ("No valid image pixels were available: every orthomosaic tile was skipped "
                     f"because valid coverage was below {self.config.nodata_skip_fraction:.1%}.")
        else:
            status = ("partial_error" if tile_errors and merged else
                      "inference_error" if tile_errors else "needs_review" if merged else "clean")
        return AssetInferenceResult(
            asset_path=str(asset), coordinate_space=coordinate_space, status=status,
            detections=tuple(merged), tile_count=len(windows),
            processed_tile_count=processed_tile_count, failed_tile_count=len(tile_errors),
            skipped_nodata_tile_count=skipped_nodata_tile_count,
            error=error, sha256=digest,
            width=info.width, height=info.height, crs=info.crs, transform=info.transform, crs_wkt=info.crs_wkt,
        )

    def run_full_image(self, path: str | Path) -> AssetInferenceResult:
        """Infer once on a complete raw image. Raw images are never tiled."""
        asset = Path(path)
        try:
            info = inspect_asset(asset, calculate_hash=False)
            if info.width <= 0 or info.height <= 0:
                raise InferenceError("The raw image has invalid dimensions.")
        except Exception as exc:
            return AssetInferenceResult(
                asset_path=str(asset), coordinate_space="image_pixels", status="decode_error",
                detections=(), tile_count=0, error=str(exc), sha256=None,
                processing_unit="full_image",
            )

        self._progress(
            phase="processing_images", asset_path=str(asset), asset_current=0,
            asset_total=1, image_width=info.width, image_height=info.height,
            message=f"Reading full raw image {asset.name} ({info.width}×{info.height}); no tiling.",
        )
        try:
            with (_open_asset_window_reader(asset, info) if self.multiband_profile is None
                  else _open_asset_window_reader(asset, info, model_profile=self.multiband_profile)) as reader:
                read_window, value_range = reader
                # Read the complete source image as one array. There is deliberately
                # no call to make_tile_windows() in this raw-image code path.
                image_array, valid_mask = read_window(0, 0, info.width, info.height)
                image_rgb = (
                    _to_rgb_uint8(image_array, valid_mask, value_range=value_range,
                                  channel_first=(info.kind == "raster"))
                    if self.multiband_profile is None else
                    _to_multiband_float(image_array, valid_mask, self.multiband_profile[1])
                )
                self._progress(
                    phase="detecting_full_image", asset_path=str(asset), asset_current=1,
                    asset_total=1, image_width=info.width, image_height=info.height,
                    message=f"Running YOLO26-OBB once on full image {asset.name}.",
                )
                raw_detections = self.detector_fn(image_rgb)
                detections = tuple(
                    detection for detection in raw_detections
                    if np.isfinite(float(detection.confidence))
                    and float(detection.confidence) >= self.config.conf_thresh
                )
        except Exception as exc:
            return AssetInferenceResult(
                asset_path=str(asset), coordinate_space="image_pixels", status="inference_error",
                detections=(), tile_count=0,
                error=f"Full-image inference failed for {asset.name}: {exc}",
                sha256=None, width=info.width, height=info.height,
                crs=None, transform=None, processing_unit="full_image",
            )

        status = "needs_review" if detections else "clean"
        self._progress(
            phase="image_complete", asset_path=str(asset), asset_current=1, asset_total=1,
            detection_count=len(detections),
            message=f"Finished full image {asset.name}: {len(detections)} detection(s).",
        )
        return AssetInferenceResult(
            asset_path=str(asset), coordinate_space="image_pixels", status=status,
            detections=detections, tile_count=0, error=None, sha256=None,
            width=info.width, height=info.height, crs=None, transform=None,
            processing_unit="full_image",
        )

    @staticmethod
    def _copy_anomaly_image(source: Path, source_root: Path, output_folder: Path, *, anomaly_root: Path | None = None) -> Path:
        """Copy a detected raw image without following source/output symlinks."""
        import shutil

        if source.is_symlink() or output_folder.is_symlink():
            raise InferenceError("Symbolic links are not accepted for raw input or anomaly output.")
        source_resolved = source.resolve(strict=True)
        root_resolved = source_root.resolve(strict=True)
        try:
            relative = source_resolved.relative_to(root_resolved)
        except ValueError as exc:
            raise InferenceError(f"Raw image is outside the selected source folder: {source}") from exc
        destination_root = output_folder.resolve(strict=True)
        # Batch output is inside a unique run-* directory. The previous sibling-only
        # check accidentally rejected every such run directory and prevented copies.
        expected_root = (anomaly_root if anomaly_root is not None
                         else root_resolved.parent / "images detected with anomaly").resolve(strict=True)
        if destination_root != expected_root and (
            destination_root.parent != expected_root or not destination_root.name.startswith("run-")
        ):
            raise InferenceError("Anomaly copies must stay inside the approved output root.")
        destination = destination_root / relative
        parent = destination_root
        for part in relative.parts[:-1]:
            parent = parent / part
            if parent.is_symlink():
                raise InferenceError("The anomaly output contains a symbolic-link directory; refusing to follow it.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_symlink() or destination.exists():
            raise InferenceError(f"Refusing to overwrite an untracked anomaly-output file: {destination}")
        resolved_parent = destination.parent.resolve(strict=True)
        if destination_root not in resolved_parent.parents and resolved_parent != destination_root:
            raise InferenceError("Refusing to write outside the anomaly output folder.")
        # Exclusive create prevents accidental overwrites from concurrent runs.
        with source_resolved.open("rb") as src, destination.open("xb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        try:
            shutil.copystat(source_resolved, destination, follow_symlinks=False)
        except OSError:
            logging.warning("Could not copy source file timestamps to anomaly image %s", destination, exc_info=True)
        return destination

    def run_orthomosaic(self, ortho_path: str | Path, *, inspection=None) -> AssetInferenceResult:
        return self.run_asset(ortho_path, coordinate_space="georeferenced", inspection=inspection)

    @staticmethod
    def _prepare_full_image(
        path: str | Path,
        multiband_profile=None,
        *,
        thermal_contrast_normalization: bool = False,
        thermal_contrast_method: str = "none",
        thermal_contrast_tables_only: bool = False,
    ) -> tuple[Path, Any, np.ndarray | None, str | None]:
        """Decode and normalize one complete raw image; this runs in a CPU worker."""
        asset = Path(path)
        try:
            info = inspect_asset(asset, calculate_hash=False)
            if info.width <= 0 or info.height <= 0:
                raise InferenceError("The raw image has invalid dimensions.")
            with (_open_asset_window_reader(asset, info) if multiband_profile is None
                  else _open_asset_window_reader(asset, info, model_profile=multiband_profile)) as reader:
                read_window, value_range = reader
                image_array, valid_mask = read_window(0, 0, info.width, info.height)
                image_rgb = (
                    _to_rgb_uint8(image_array, valid_mask, value_range=value_range,
                                  channel_first=(info.kind == "raster"))
                    if multiband_profile is None else
                    _to_multiband_float(image_array, valid_mask, multiband_profile[1])
                )
                from .thermal_contrast import apply_thermal_contrast_normalization, resolve_contrast_method
                effective_contrast_method = resolve_contrast_method(
                    thermal_contrast_method,
                    legacy_enabled=thermal_contrast_normalization,
                )
                if effective_contrast_method != "none" and multiband_profile is None:
                    image_rgb = apply_thermal_contrast_normalization(
                        image_rgb,
                        valid_mask,
                        method=effective_contrast_method,
                        tables_only=thermal_contrast_tables_only,
                    )
            return asset, info, image_rgb, None
        except Exception as exc:
            return asset, None, None, str(exc)

    @staticmethod
    def _is_memory_error(exc: BaseException) -> bool:
        message = str(exc).casefold()
        return any(token in message for token in (
            "out of memory", "cuda error: memory allocation", "cudnn_status_alloc_failed",
            "failed to allocate memory", "resource exhausted",
        ))

    @staticmethod
    def _is_fatal_provider_error(exc: BaseException) -> bool:
        message = str(exc).casefold()
        return any(token in message for token in (
            "execution provider", "provider failure", "provider is not", "onnxruntimeerror",
            "failed to create session", "invalid session", "cuda driver", "device lost",
            "dml execution", "directml", "cudnn_status_not_initialized",
        ))

    @staticmethod
    def _release_cuda_cache() -> None:
        """Best-effort release of cached CUDA allocator blocks after a batch OOM."""
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            logging.debug("Could not release the optional CUDA allocator cache.", exc_info=True)

    def _predict_raw_batch(self, images: list[np.ndarray]) -> list[tuple[list[OBBDetection] | None, str | None]]:
        """Predict a small batch, splitting on GPU OOM and isolating per-image errors."""
        self._check_cancelled()
        if not images:
            return []
        raw_floor = (min(self.config.raw_consensus_floor, self.config.conf_thresh)
                     if self.config.mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK
                     else self.config.conf_thresh)
        if self.raw_batch_detector_fn is not None and raw_floor < self.config.conf_thresh:
            try:
                batch_results = self.raw_batch_detector_fn(images, raw_floor)
                if not isinstance(batch_results, list) or len(batch_results) != len(images):
                    raise InferenceError("Raw-frame detector returned an unexpected number of results.")
                return [(list(detections), None) for detections in batch_results]
            except InferenceCancelled:
                raise
            except Exception as exc:
                if self._is_fatal_provider_error(exc):
                    raise InferenceError(f"Inference provider/session failed: {exc}") from exc
                if self._is_memory_error(exc) and len(images) > 1:
                    self._release_cuda_cache()
                    midpoint = max(1, len(images) // 2)
                    self._adaptive_raw_batch_size = min(self._adaptive_raw_batch_size, midpoint)
                    return self._predict_raw_batch(images[:midpoint]) + self._predict_raw_batch(images[midpoint:])
                logging.warning("Low-threshold raw-frame batch failed; falling back to configured detector threshold: %s", exc, exc_info=True)
        if self.batch_detector_fn is None or len(images) == 1:
            output: list[tuple[list[OBBDetection] | None, str | None]] = []
            consecutive_failures = 0
            for image in images:
                self._check_cancelled()
                try:
                    output.append((self.detector_fn(image), None))
                    consecutive_failures = 0
                except InferenceCancelled:
                    raise
                except Exception as exc:
                    if self._is_fatal_provider_error(exc):
                        raise InferenceError(f"Inference provider/session failed: {exc}") from exc
                    output.append((None, str(exc)))
                    consecutive_failures += 1
                    if consecutive_failures >= 3:
                        logging.warning("Stopping raw-image inference retries after repeated provider/tile failure: %s", exc, exc_info=True)
                        output.extend([(None, f"Aborted after repeated inference failures: {exc}")] * (len(images) - len(output)))
                        break
            return output

        try:
            batch_results = self.batch_detector_fn(images)
            if not isinstance(batch_results, list) or len(batch_results) != len(images):
                raise InferenceError(
                    f"Batched detector returned {len(batch_results) if isinstance(batch_results, list) else 'an invalid number of'} "
                    f"results for {len(images)} images."
                )
            return [(list(detections), None) for detections in batch_results]
        except Exception as exc:
            if self._is_fatal_provider_error(exc):
                raise InferenceError(f"Inference provider/session failed: {exc}") from exc
            if self._is_memory_error(exc) and len(images) > 1:
                self._release_cuda_cache()
                midpoint = max(1, len(images) // 2)
                self._adaptive_raw_batch_size = min(self._adaptive_raw_batch_size, midpoint)
                left = self._predict_raw_batch(images[:midpoint])
                right = self._predict_raw_batch(images[midpoint:])
                return left + right

            # Preserve the root batch exception in logs; retry only recoverable
            # per-image failures and stop promptly on a failed provider/session.
            logging.warning("Batched raw-image inference failed; isolating images: %s", exc, exc_info=True)
            output = []
            consecutive_failures = 0
            for index, image in enumerate(images):
                self._check_cancelled()
                try:
                    output.append((self.detector_fn(image), None))
                    consecutive_failures = 0
                except InferenceCancelled:
                    raise
                except Exception as single_exc:
                    if self._is_fatal_provider_error(single_exc):
                        raise InferenceError(f"Inference provider/session failed: {single_exc}") from single_exc
                    output.append((None, str(single_exc)))
                    consecutive_failures += 1
                    if consecutive_failures >= 3:
                        remaining = len(images) - len(output)
                        reason = f"Aborted after repeated tile inference failures: {single_exc}"
                        output.extend([(None, reason)] * remaining)
                        break
            return output

    def run_standalone_batch(
        self,
        image_paths: list[str | Path],
        *,
        batch_id: str,
        source_root: str | Path | None = None,
        anomaly_output_folder: str | Path | None = None,
        allowed_anomaly_output_root: str | Path | None = None,
    ) -> tuple[list[AssetInferenceResult], dict[str, Any]]:
        """Process full raw frames with overlapped CPU prefetch and one bounded GPU model batch."""
        import json
        from time import perf_counter
        from concurrent.futures import ThreadPoolExecutor

        results: list[AssetInferenceResult] = []
        manifest_items: list[dict[str, Any]] = []
        raw_root = Path(source_root).expanduser() if source_root is not None else None
        if raw_root is not None and raw_root.is_symlink():
            raise InferenceError("The selected raw-image folder cannot be a symbolic link.")
        root = raw_root.resolve(strict=True) if raw_root is not None else None
        raw_output = Path(anomaly_output_folder).expanduser() if anomaly_output_folder is not None else None
        if raw_output is not None:
            if root is None:
                raise InferenceError("A source folder is required when copying anomalous raw images.")
            if raw_output.is_symlink():
                raise InferenceError("The anomaly output folder cannot be a symbolic link.")
            sibling_root = root.parent / "images detected with anomaly"
            allowed_root = Path(allowed_anomaly_output_root).expanduser() if allowed_anomaly_output_root is not None else None
            if raw_output.name != "images detected with anomaly" or (
                raw_output.resolve(strict=False) != sibling_root.resolve(strict=False)
                and (allowed_root is None or raw_output.resolve(strict=False) != allowed_root.resolve(strict=False))
            ):
                raise InferenceError("Anomaly output must be the sibling folder or an explicitly approved managed directory.")
            if raw_output.exists() and not raw_output.is_dir():
                raise InferenceError("The anomaly output path exists but is not a directory.")
            raw_output.mkdir(parents=True, exist_ok=True)
        output = None
        copied_relative: list[str] = []
        if raw_output is not None:
            # Each execution owns a unique directory; never clear another run's copies.
            import tempfile
            output = Path(tempfile.mkdtemp(prefix="run-", dir=raw_output.resolve(strict=True)))

        total_images = len(image_paths)
        if total_images == 0:
            raise InferenceError("The selected raw-image folder contains no supported images.")
        batch_size = self.config.raw_batch_size
        workers = min(self.config.raw_workers, max(1, batch_size))
        self._adaptive_raw_batch_size = batch_size
        batch_total = (total_images + batch_size - 1) // batch_size
        self._progress(
            phase="raw_batch_start", asset_current=0, asset_total=total_images,
            batch_size=batch_size, workers=workers, batch_total=batch_total,
            message=f"Processing {total_images} full-frame raw images using {workers} CPU workers and GPU batches up to {batch_size}; no tiling.",
        )

        prediction_seconds = 0.0
        predicted_images = 0
        # Decode each batch in parallel. The next batch is scheduled only after
        # the current inference call returns, so CUDA-OOM backoff affects its size.
        # Executors are managed explicitly: cancellation must not block waiting for
        # a slow image decode in ThreadPoolExecutor.__exit__.
        loader_pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="raw-image-loader")
        prefetch_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="raw-image-prefetch")
        completed_normally = False

        def schedule(paths: list[str | Path]):
            stable_paths = list(paths)
            return prefetch_pool.submit(lambda: list(loader_pool.map(
                lambda path: self._prepare_full_image(
                    path,
                    self.multiband_profile,
                    thermal_contrast_normalization=self.config.thermal_contrast_normalization,
                    thermal_contrast_method=self.config.thermal_contrast_method,
                    thermal_contrast_tables_only=self.config.thermal_contrast_tables_only,
                ),
                stable_paths,
            )))

        def await_prepared(future):
            from concurrent.futures import TimeoutError as FutureTimeoutError
            while True:
                self._check_cancelled()
                try:
                    return future.result(timeout=0.20)
                except FutureTimeoutError:
                    continue

        try:
            offset = 0
            batch_index = 0
            current_size = max(1, min(batch_size, self._adaptive_raw_batch_size))
            current_paths = image_paths[offset:offset + current_size]
            current_future = schedule(current_paths)
            while current_paths:
                self._check_cancelled()
                prepared = await_prepared(current_future)
                batch_index += 1
                valid_items = [item for item in prepared if item[2] is not None and item[1] is not None]
                full_frame_items = [
                    item for item in valid_items
                    if not (
                        self.config.tile_raw_images
                        and (item[1].width > self.config.tile_width or item[1].height > self.config.tile_height)
                    )
                ]
                sahi_items = [
                    item for item in valid_items
                    if (
                        self.config.tile_raw_images
                        and (item[1].width > self.config.tile_width or item[1].height > self.config.tile_height)
                    )
                ]
                prediction_by_path: dict[str, tuple[Any, list[OBBDetection] | None, str | None, int, str]] = {}
                prediction_started = perf_counter()
                if full_frame_items:
                    predicted = self._predict_raw_batch([item[2] for item in full_frame_items])
                    for item, prediction in zip(full_frame_items, predicted):
                        prediction_by_path[str(item[0])] = (item[1], prediction[0], prediction[1], 0, "full_image")
                for item in sahi_items:
                    self._check_cancelled()
                    sahi_asset, sahi_info, sahi_rgb, _ = item
                    raw_windows = make_tile_windows(
                        sahi_info.width,
                        sahi_info.height,
                        overlap_fraction=self.config.overlap_fraction,
                        tile_width=self.config.tile_width,
                        tile_height=self.config.tile_height,
                    )
                    tile_images = [
                        _pad_tile(
                            sahi_rgb[w.y_off:w.y_off + w.height, w.x_off:w.x_off + w.width],
                            w,
                        )
                        for w in raw_windows
                    ]
                    sahi_dets: list[OBBDetection] = []
                    sahi_err: str | None = None
                    t_bs = max(1, int(self.config.tile_batch_size))
                    for start in range(0, len(tile_images), t_bs):
                        self._check_cancelled()
                        chunk_imgs = tile_images[start:start + t_bs]
                        chunk_wins = raw_windows[start:start + t_bs]
                        preds = self._predict_tile_batch(chunk_imgs)
                        for win, (tile_dets, pred_err) in zip(chunk_wins, preds):
                            if pred_err or tile_dets is None:
                                sahi_err = pred_err or "SAHI tile prediction failed"
                                break
                            for det in tile_dets:
                                mapped = _map_tile_detection_to_parent(det, win)
                                if mapped is not None:
                                    sahi_dets.append(mapped)
                        if sahi_err:
                            break
                    if sahi_err:
                        prediction_by_path[str(sahi_asset)] = (sahi_info, None, sahi_err, len(raw_windows), "sahi_tiled")
                    else:
                        merged_sahi = deduplicate_tile_detections(
                            sahi_dets,
                            iou_threshold=self.config.iou_thresh,
                            class_agnostic=self.config.class_agnostic_nms,
                        )
                        prediction_by_path[str(sahi_asset)] = (sahi_info, merged_sahi, None, len(raw_windows), "sahi_tiled")
                elapsed = perf_counter() - prediction_started
                prediction_seconds += elapsed
                predicted_images += len(valid_items)
                self._progress(
                    phase="raw_batch_inferred", batch_current=batch_index,
                    batch_total=max(batch_index, (total_images + max(1, self._adaptive_raw_batch_size) - 1)
                                    // max(1, self._adaptive_raw_batch_size)),
                    batch_size=len(valid_items), batch_inference_seconds=round(elapsed, 3),
                    average_seconds_per_image=round(elapsed / max(1, len(valid_items)), 3),
                    message=(f"GPU inference finished for batch {batch_index}: {len(valid_items)} image(s) in {elapsed:.2f}s "
                             f"({elapsed / max(1, len(valid_items)):.2f}s/image average)."),
                )

                # Select and begin decoding the next batch only after any adaptive
                # OOM backoff above has updated _adaptive_raw_batch_size.
                next_offset = offset + len(current_paths)
                next_size = max(1, min(batch_size, self._adaptive_raw_batch_size))
                next_paths = image_paths[next_offset:next_offset + next_size]
                next_future = schedule(next_paths) if next_paths else None
                remaining_batches = ((total_images - next_offset + next_size - 1) // next_size) if next_paths else 0
                current_batch_total = batch_index + remaining_batches
                self._progress(
                    phase="raw_batch_prepared", batch_current=batch_index, batch_total=current_batch_total,
                    asset_current=min(next_offset, total_images), asset_total=total_images,
                    batch_size=len(current_paths), loaded_count=len(valid_items), prefetching=bool(next_paths),
                    message=f"Prepared batch {batch_index}: {len(valid_items)} of {len(current_paths)} images decoded; next batch size {len(next_paths)}.",
                )

                for asset, info, image_rgb, prep_error in prepared:
                    self._check_cancelled()
                    if prep_error or info is None or image_rgb is None:
                        result = AssetInferenceResult(
                            asset_path=str(asset), coordinate_space="image_pixels", status="decode_error",
                            detections=(), tile_count=0, error=prep_error or "Image preparation failed.",
                            sha256=None, processing_unit="full_image", source_type="raw_image",
                        )
                    else:
                        _, detections, inference_error, item_tile_count, item_proc_unit = prediction_by_path.get(
                            str(asset), (info, None, "No detector result was returned for this image.", 0, "full_image")
                        )
                        if inference_error or detections is None:
                            result = AssetInferenceResult(
                                asset_path=str(asset), coordinate_space="image_pixels", status="inference_error",
                                detections=(), tile_count=item_tile_count,
                                error=f"Full-image inference failed for {asset.name}: {inference_error}",
                                sha256=None, width=info.width, height=info.height, processing_unit=item_proc_unit,
                                source_type="raw_image",
                            )
                        else:
                            raw_floor = (min(self.config.raw_consensus_floor, self.config.conf_thresh)
                                         if self.config.mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK
                                         else self.config.conf_thresh)
                            accepted = [
                                det for det in detections
                                if np.isfinite(float(det.confidence)) and float(det.confidence) >= raw_floor
                            ]
                            frame_key = hashlib.sha256(
                                str(Path(asset).resolve()).casefold().encode("utf-8")
                            ).hexdigest()[:16]
                            kept = tuple(
                                replace(
                                    det,
                                    source_id=f"raw:{Path(asset).name}",
                                    source_detection_id=f"{frame_key}-{det_index:05d}",
                                    source_frame_id=frame_key,
                                )
                                for det_index, det in enumerate(accepted, start=1)
                            )
                            if kept:
                                try:
                                    from .radiometry import measure_raw_frame_temperatures

                                    temp_metrics = measure_raw_frame_temperatures(asset, kept)
                                    if len(temp_metrics) == len(kept):
                                        kept = tuple(
                                            replace(det, **tm) if tm else det
                                            for det, tm in zip(kept, temp_metrics)
                                        )
                                except Exception:
                                    logging.debug("Raw-frame temperature extraction skipped for %s", asset, exc_info=True)
                            result = AssetInferenceResult(
                                asset_path=str(asset), coordinate_space="image_pixels",
                                status="needs_review" if kept else "clean", detections=kept,
                                tile_count=item_tile_count, error=None, sha256=None, width=info.width, height=info.height,
                                crs=None, transform=None, processing_unit=item_proc_unit, source_type="raw_image",
                            )

                    if result.detections and output is not None and root is not None:
                        try:
                            copied = self._copy_anomaly_image(Path(result.asset_path), root, output, anomaly_root=raw_output)
                            copied_relative.append(copied.relative_to(output).as_posix())
                            result = replace(result, anomaly_copy_path=str(copied))
                        except Exception as exc:
                            logging.warning("Could not copy anomalous source image %s", result.asset_path, exc_info=True)
                            result = replace(result, anomaly_copy_error=str(exc))
                    results.append(result)
                    payload: dict[str, Any] = {
                        "asset_path": result.asset_path, "coordinate_space": result.coordinate_space,
                        "status": result.status, "detection_count": len(result.detections), "tile_count": result.tile_count,
                        "processing_unit": result.processing_unit, "anomaly_copy_path": result.anomaly_copy_path,
                        "anomaly_copy_error": result.anomaly_copy_error,
                    }
                    if result.status in {"decode_error", "inference_error"}:
                        payload[result.status] = result.error
                    manifest_items.append(payload)
                    self._progress(
                        phase="raw_image_complete", asset_path=result.asset_path,
                        asset_current=len(results), asset_total=total_images,
                        detection_count=len(result.detections), status=result.status,
                        batch_current=batch_index, batch_total=current_batch_total,
                        message=f"Finished {len(results)}/{total_images}: {Path(result.asset_path).name} — {len(result.detections)} detection(s).",
                    )
                offset = next_offset
                current_paths = next_paths
                current_future = next_future
            completed_normally = True
        finally:
            if completed_normally:
                prefetch_pool.shutdown(wait=True)
                loader_pool.shutdown(wait=True)
            else:
                # Do not make cancellation wait for outstanding decode futures.
                prefetch_pool.shutdown(wait=False, cancel_futures=True)
                loader_pool.shutdown(wait=False, cancel_futures=True)

        if output is not None:
            manifest_path = output / ".solar_pv_anomaly_manifest.json"
            if manifest_path.is_symlink():
                raise InferenceError("Refusing to overwrite a symbolic-link anomaly manifest.")
            temporary_manifest = output / ".solar_pv_anomaly_manifest.json.tmp"
            if temporary_manifest.is_symlink() or temporary_manifest.exists():
                raise InferenceError("Refusing to overwrite an existing or symbolic-link anomaly manifest temporary file.")
            temporary_manifest.write_text(json.dumps({"generated_files": copied_relative}, indent=2), encoding="utf-8")
            temporary_manifest.replace(manifest_path)

        manifest = new_manifest(batch_id, manifest_items)
        from .thermal_contrast import active_profile_name
        manifest["thermal_contrast_profile"] = active_profile_name()
        manifest["processing_unit"] = "full_image"
        manifest["raw_batch_size"] = self._adaptive_raw_batch_size
        manifest["raw_workers"] = workers
        manifest["raw_prefetch"] = True
        manifest["total_gpu_inference_seconds"] = round(prediction_seconds, 3)
        manifest["average_gpu_seconds_per_image"] = round(prediction_seconds / max(1, predicted_images), 3)
        manifest["anomaly_output_folder"] = str(output) if output is not None else None
        manifest["anomaly_image_count"] = len(copied_relative)
        manifest["anomaly_copy_errors"] = sum(1 for result in results if result.anomaly_copy_error)
        return results, manifest

    @staticmethod
    def _map_raw_detection_to_orthomosaic(det: OBBDetection, homography: Any,
                                          width: int, height: int,
                                          source_name: str,
                                          support_polygon: tuple[tuple[float, float], ...] | None = None,
                                          view_weight: float | None = None) -> OBBDetection | None:
        """Transform one raw-frame polygon into orthomosaic pixel coordinates."""
        try:
            import cv2
            from shapely.geometry import Polygon, box
            points = np.asarray(det.polygon, dtype=np.float32).reshape(1, -1, 2)
            mapped = cv2.perspectiveTransform(points, np.asarray(homography, dtype=np.float64)).reshape(-1, 2)
            if not np.isfinite(mapped).all():
                return None
            polygon = Polygon(mapped)
            if not polygon.is_valid:
                polygon = polygon.buffer(0)
            if polygon.is_empty or polygon.area <= 0:
                return None
            # Avoid extrapolating a whole-frame homography far beyond the region
            # supported by RANSAC inlier features. Border detections that do not
            # overlap the validated support zone remain in their raw pixel space.
            if support_polygon and len(support_polygon) >= 3:
                support = Polygon(support_polygon)
                if support.is_valid and not support.is_empty:
                    raw_extent = max(
                        max(point[0] for point in support_polygon) - min(point[0] for point in support_polygon),
                        max(point[1] for point in support_polygon) - min(point[1] for point in support_polygon),
                    )
                    support_zone = support.buffer(max(24.0, raw_extent * 0.12))
                    supported_fraction = float(Polygon(det.polygon).intersection(support_zone).area) / max(float(Polygon(det.polygon).area), 1e-9)
                    if supported_fraction < 0.35:
                        return None
            # Do not turn a tiny edge fragment into a false map-space issue.
            # Keep the full detection in image-pixel results unless most of its
            # projected footprint is actually inside the orthomosaic extent.
            projected_area = float(polygon.area)
            clipped = polygon.intersection(box(0, 0, width, height))
            if clipped.is_empty:
                return None
            clipped_area = float(clipped.area)
            if projected_area <= 0 or clipped_area / projected_area < 0.60:
                return None
            if clipped.geom_type == "MultiPolygon":
                clipped = max(clipped.geoms, key=lambda part: part.area)
            if clipped.geom_type != "Polygon" or clipped.area < 1.0:
                return None
            # Clipping an OBB against the raster boundary can create 3–8
            # vertices. Persist a canonical four-corner OBB so editing,
            # reclassification and GeoJSON consumers share one geometry contract.
            clipped_obb = clipped.minimum_rotated_rectangle
            if clipped_obb.geom_type != "Polygon" or clipped_obb.area < 1.0:
                return None
            # A rotated envelope can extend beyond the clipped raster footprint.
            # Use an in-bounds axis-aligned envelope only for these edge cases.
            if not box(0, 0, width, height).covers(clipped_obb):
                clipped_obb = clipped.envelope
            if clipped_obb.area < 1.0:
                return None
            coords = np.asarray(clipped_obb.exterior.coords[:-1], dtype=float)
            if len(coords) != 4 or not np.isfinite(coords).all():
                return None
            return OBBDetection(
                polygon=tuple((float(x), float(y)) for x, y in coords),
                confidence=float(det.confidence),
                class_index=int(det.class_index),
                source_id=f"raw:{source_name}",
                source_detection_id=det.source_detection_id,
                source_detection_aliases=det.source_detection_aliases,
                view_weight=view_weight,
                source_frame_id=det.source_frame_id,
                source_frame_aliases=det.source_frame_aliases,
                consensus_frame_count=det.consensus_frame_count,
                consensus_promoted=det.consensus_promoted,
                t_max_c=det.t_max_c,
                t_hot_statistic_c=det.t_hot_statistic_c,
                t_ref_c=det.t_ref_c,
                delta_t_c=det.delta_t_c,
                measurement_state=det.measurement_state,
                measurement_quality=det.measurement_quality,
            )
        except Exception:
            logging.debug("Could not map a raw-frame detection into the orthomosaic; retaining it in image pixels.", exc_info=True)
            return None

    @staticmethod
    def _same_issue_on_map(first: OBBDetection, second: OBBDetection,
                           first_polygon: Any = None, second_polygon: Any = None) -> bool:
        """Conservative cross-source duplicate test; close neighbouring issues remain."""
        if int(first.class_index) != int(second.class_index):
            return False
        try:
            from shapely.geometry import Polygon
            a = first_polygon if first_polygon is not None else Polygon(first.polygon)
            b = second_polygon if second_polygon is not None else Polygon(second.polygon)
            if not a.is_valid or not b.is_valid or a.area <= 0 or b.area <= 0:
                return False
            intersection = float(a.intersection(b).area)
            if intersection <= 0:
                return False
            union = float(a.area) + float(b.area) - intersection
            iou = intersection / union if union > 0 else 0.0
            overlap_of_smaller = intersection / min(float(a.area), float(b.area))
            distance = float(a.centroid.distance(b.centroid))
            scale = float(np.sqrt(min(float(a.area), float(b.area))))
            return iou >= 0.20 or (overlap_of_smaller >= 0.62 and distance <= 0.35 * scale)
        except Exception:
            logging.debug("Could not compare two candidate map polygons during cross-source fusion.", exc_info=True)
            return False

    def run_orthomosaic_with_raw_fallback(
        self,
        ortho_path: str | Path,
        raw_image_paths: list[str | Path],
        *,
        batch_id: str,
        orthomosaic_inspection=None,
        orthomosaic_error: str | None = None,
        raw_source_root: str | Path | None = None,
        anomaly_output_folder: str | Path | None = None,
        allowed_anomaly_output_root: str | Path | None = None,
        calibration_path: str | Path | None = None,
        calibration_crs: str | None = None,
    ) -> dict[str, Any]:
        """Run raw images as primary detections and use orthomosaic results as gap-fill.

        Raw frames are always inferred. Where a raw-frame detection can be securely
        registered, its map vector is authoritative. An orthomosaic vector is kept
        only when no corresponding registered raw-image vector exists. Unregistered
        raw detections remain in their source-image pixel coordinates.
        """
        if orthomosaic_error:
            info = orthomosaic_inspection
            ortho_res = AssetInferenceResult(
                asset_path=str(Path(ortho_path)), coordinate_space="image_pixels", status="decode_error",
                detections=(), tile_count=0, error=orthomosaic_error, sha256=None,
                width=getattr(info, "width", None), height=getattr(info, "height", None),
                crs=getattr(info, "crs", None), transform=getattr(info, "transform", None),
            )
        else:
            try:
                ortho_res = self.run_orthomosaic(ortho_path, inspection=orthomosaic_inspection)
            except InferenceCancelled:
                # Cancellation is a deliberate terminal request, not a fallback trigger.
                raise
            except Exception as exc:
                # A tile-read or orthomosaic-inference error must not prevent the
                # raw-image primary pass from running. Preserve valid raster
                # georeferencing so feature registration can still be attempted.
                info = orthomosaic_inspection
                has_map_reference = bool(getattr(info, "crs", None) and getattr(info, "transform", None))
                ortho_res = AssetInferenceResult(
                    asset_path=str(Path(ortho_path)),
                    coordinate_space="georeferenced" if has_map_reference else "image_pixels",
                    status="inference_error", detections=(), tile_count=0,
                    error=f"Orthomosaic inference failed; continuing with raw-image inference: {type(exc).__name__}: {exc}",
                    sha256=None, width=getattr(info, "width", None), height=getattr(info, "height", None),
                    crs=getattr(info, "crs", None), transform=getattr(info, "transform", None),
                )

        # Option 2 is now a two-source workflow, not a conditional fallback.
        raw_results, manifest = self.run_standalone_batch(
            raw_image_paths, batch_id=batch_id, source_root=raw_source_root,
            anomaly_output_folder=anomaly_output_folder,
            allowed_anomaly_output_root=allowed_anomaly_output_root,
        )
        raw_results = [replace(result, source_type="raw_image") for result in raw_results]
        # Keep the original raw detections if a mid-registration failure invalidates
        # part of the geographic mapping; never hide them in a missing map layer.
        original_raw_results = list(raw_results)

        registration_rows: list[dict[str, Any]] = []
        unmapped_raw_assets: list[AssetInferenceResult] = []
        mapped_image_detections: list[OBBDetection] = []
        registrar_error: str | None = None
        pose_summary: dict[str, Any] | None = None
        registrations_available = False
        registration_workers_used = 0

        if ortho_res.coordinate_space == "georeferenced" and ortho_res.crs and ortho_res.transform:
            try:
                from .photo_registration import OrthomosaicRegistrar
                with OrthomosaicRegistrar(
                    ortho_path, target_crs=ortho_res.crs_wkt or ortho_res.crs,
                    calibration_path=calibration_path, calibration_crs=calibration_crs,
                    support_image_paths=raw_image_paths,
                ) as registrar:
                    registrations_available = True
                    registration_indices = [index for index, result in enumerate(raw_results) if result.detections]
                    registration_total = len(registration_indices)
                    registration_workers = registration_worker_count(registration_total)
                    registration_workers_used = registration_workers
                    registrations_by_index: dict[int, Any] = {}
                    if registration_total:
                        with ThreadPoolExecutor(max_workers=registration_workers,
                                                thread_name_prefix="raw-frame-registration") as pool:
                            future_indexes = {
                                pool.submit(registrar.register, raw_results[index].asset_path): index
                                for index in registration_indices
                            }
                            completed = 0
                            for future in as_completed(future_indexes):
                                result_index = future_indexes[future]
                                completed += 1
                                try:
                                    registrations_by_index[result_index] = future.result()
                                except InferenceCancelled:
                                    raise
                                except Exception as exc:
                                    # A single frame registration failure must not discard
                                    # valid results from other frames in the same survey.
                                    from .photo_registration import ImageRegistration
                                    logging.exception("Raw-frame registration failed for %s",
                                                      raw_results[result_index].asset_path)
                                    registrations_by_index[result_index] = ImageRegistration(
                                        "unregistered", None, None, 0, 0, 0.0, None, False,
                                        f"Registration attempt failed safely: {type(exc).__name__}: {exc}",
                                    )
                                self._progress(
                                    phase="registering_raw_images", asset_path=raw_results[result_index].asset_path,
                                    asset_current=completed, asset_total=registration_total,
                                    message=(f"Registered raw frame {completed}/{registration_total}: "
                                             f"{Path(raw_results[result_index].asset_path).name}; preserving source order."),
                                )
                    # Apply results to the lists in original input order. Registration
                    # completion order never affects detections, exports or review UI.
                    for result_index, result in enumerate(raw_results):
                        if not result.detections:
                            raw_results[result_index] = replace(
                                result, registration_status="not_needed_no_detections", detail_only=False)
                            continue
                        registration = registrations_by_index[result_index]
                        mapped_here: list[OBBDetection] = []
                        unmapped_here: list[OBBDetection] = []
                        if (registration.status == "registered" and registration.homography is not None
                                and registration.absolute_anchor_verified):
                            camera_pose = registrar.camera_pose_for(result.asset_path)
                            for detection in result.detections:
                                weight = pose_view_weight(
                                    getattr(camera_pose, "off_nadir_angle_deg", None),
                                    detection.polygon, result.width, result.height,
                                )
                                mapped = self._map_raw_detection_to_orthomosaic(
                                    detection, registration.homography, ortho_res.width or 0,
                                    ortho_res.height or 0, Path(result.asset_path).name,
                                    support_polygon=registration.support_polygon,
                                    view_weight=weight,
                                )
                                if mapped is not None:
                                    mapped_here.append(mapped)
                                elif np.isfinite(float(detection.confidence)) and float(detection.confidence) >= self.config.conf_thresh:
                                    unmapped_here.append(detection)
                            mapped_image_detections.extend(mapped_here)
                        else:
                            # Low-confidence detections are only eligible for
                            # multi-view promotion after registration. A frame that
                            # cannot be registered must not leak the consensus floor
                            # into final single-frame results.
                            unmapped_here = [
                                detection for detection in result.detections
                                if np.isfinite(float(detection.confidence))
                                and float(detection.confidence) >= self.config.conf_thresh
                            ]
                        any_mapped = bool(mapped_here)
                        if any_mapped:
                            display_registration_status = "registered"
                        elif registration.status == "registered":
                            display_registration_status = "registered_no_detections_inside_orthomosaic"
                        else:
                            display_registration_status = registration.status
                        raw_results[result_index] = replace(
                            result,
                            registration_status=display_registration_status,
                            registration_method=registration.method,
                            registration_inliers=registration.inliers,
                            registration_matches=registration.matches,
                            registration_inlier_ratio=registration.inlier_ratio,
                            registration_error=registration.median_reprojection_error,
                            registration_message=registration.error,
                            mapped_detection_count=len(mapped_here),
                            detections=(result.detections if any_mapped else tuple(unmapped_here)),
                            status="needs_review" if (any_mapped or unmapped_here) else "clean",
                            detail_only=any_mapped,
                            display_name=(f"Raw image evidence (mapped to primary map) — {Path(result.asset_path).name}"
                                          if any_mapped else None),
                        )
                        if any_mapped and unmapped_here:
                            unmapped_raw_assets.append(replace(
                                result, detections=tuple(unmapped_here),
                                display_name=f"Raw-only detections (outside map extent) — {Path(result.asset_path).name}",
                                source_type="raw_image_unmapped", detail_only=False,
                                registration_status="partially_registered",
                                registration_method=registration.method,
                                registration_inliers=registration.inliers,
                                registration_matches=registration.matches,
                                registration_inlier_ratio=registration.inlier_ratio,
                                registration_error=registration.median_reprojection_error,
                                registration_message="Some image detections fell outside the orthomosaic footprint or the validated feature-support area and remain in image pixels.",
                                mapped_detection_count=len(mapped_here),
                            ))
                        registration_rows.append({
                            "image": result.asset_path,
                            "status": display_registration_status,
                            "method": registration.method,
                            "feature_engine": registration.feature_engine,
                            "fallback_chain": list(registration.fallback_chain),
                            "absolute_anchor_verified": registration.absolute_anchor_verified,
                            "relative_reconstruction_only": bool(getattr(registration, "relative_reconstruction_only", False)),
                            "triangulated_points": int(getattr(registration, "triangulated_points", 0)),
                            "reconstruction_image_count": int(getattr(registration, "reconstruction_image_count", 0)),
                            "position_hint_used": registration.pose_used,
                            "matches": registration.matches,
                            "inliers": registration.inliers,
                            "inlier_ratio": round(float(registration.inlier_ratio), 4),
                            "median_reprojection_error_px": registration.median_reprojection_error,
                            "mapped_detection_count": len(mapped_here),
                            "detection_count": len(result.detections),
                            "message": registration.error,
                        })
                    pose_summary = dict(registrar.pose_summary)
            except InferenceCancelled:
                # A cancelled inspection must never be reported as successful.
                raise
            except Exception as exc:
                registrar_error = f"Image registration failed safely: {type(exc).__name__}: {exc}"
                # Discard partial mapping if registration fails mid-execution.
                registrations_available = False
                mapped_image_detections.clear()
                unmapped_raw_assets.clear()
                registration_rows.clear()
                pose_summary = None
                raw_results = original_raw_results

        if not registrations_available:
            for result_index, result in enumerate(raw_results):
                if result.detections:
                    message = registrar_error or "A georeferenced orthomosaic is not available for image registration."
                    accepted_detections = tuple(
                        item for item in result.detections
                        if np.isfinite(float(item.confidence)) and float(item.confidence) >= self.config.conf_thresh
                    )
                    raw_results[result_index] = replace(
                        result, detections=accepted_detections,
                        status="needs_review" if accepted_detections else "clean",
                        registration_status="unavailable", registration_message=message, detail_only=False)
                    registration_rows.append({"image": result.asset_path, "status": "unavailable",
                                              "message": message, "detection_count": len(result.detections),
                                              "mapped_detection_count": 0})
                elif result.registration_status is None:
                    raw_results[result_index] = replace(result, registration_status="not_needed_no_detections")

        # Deduplicate overlapping raw-frame observations before consulting ortho vectors.
        try:
            primary_image = deduplicate_tile_detections(
                mapped_image_detections, iou_threshold=0.20, center_distance_ratio=0.45,
                ground_transform=ortho_res.transform if ortho_res.coordinate_space == "georeferenced" and ortho_res.crs else None)
        except Exception as exc:
            logging.exception("Cross-frame raw-image deduplication failed; refusing to emit duplicate map detections")
            raise InferenceError(
                f"Cross-frame raw-image deduplication failed: {type(exc).__name__}: {exc}"
            ) from exc

        primary_image, consensus_promoted_count = apply_multiview_consensus(
            primary_image, confidence_threshold=self.config.conf_thresh,
            minimum_frames=self.config.multi_view_consensus_min_frames,
        )

        retained_ortho: list[OBBDetection] = []
        suppressed_ortho = 0
        if ortho_res.coordinate_space == "georeferenced":
            # Compare registered raw and orthomosaic detections in the same
            # native ground coordinate system, without changing exported pixels.
            from shapely.affinity import affine_transform
            transform = ortho_res.transform
            def ground_polygon(item):
                polygon = _valid_polygon(item.polygon)
                if polygon is None or transform is None:
                    return polygon
                a, b, _, d, e, _ = transform[:6]
                return affine_transform(polygon, [a, b, d, e, 0, 0])
            image_polygons = [ground_polygon(item) for item in primary_image]
            tree, identity_map, wkb_map, tree_indices = _spatial_index(image_polygons)
            for detection in ortho_res.detections:
                ortho_polygon = ground_polygon(detection)
                candidate_indexes = (
                    _spatial_candidates(tree, identity_map, wkb_map, tree_indices,
                                        ortho_polygon, len(primary_image))
                    if ortho_polygon is not None else set()
                )
                duplicate = any(
                    self._same_issue_on_map(
                        detection, primary_image[index], ortho_polygon, image_polygons[index]
                    )
                    for index in sorted(candidate_indexes)
                    if image_polygons[index] is not None
                )
                if duplicate:
                    suppressed_ortho += 1
                else:
                    retained_ortho.append(replace(detection, source_id="orthomosaic_gap_fill"))

        fused_detections = tuple([*primary_image, *retained_ortho])
        primary_map = None
        if ortho_res.coordinate_space == "georeferenced":
            primary_map = replace(
                ortho_res, status="needs_review" if fused_detections else ortho_res.status,
                detections=fused_detections, source_type="primary_map",
                display_name=f"Option 2 primary map — {Path(ortho_path).name}", detail_only=False,
            )

        mapped_count = len(primary_image)
        unmapped_raw_count = (
            sum(len(result.detections) for result in raw_results if result.detections and not result.detail_only)
            + sum(len(result.detections) for result in unmapped_raw_assets)
        )
        # Preserve every full-frame source result before removing mapped image
        # previews from the ordinary review layer. The image-coordinate archive
        # needs the original pixel polygons; map-layer polygons cannot be
        # transformed back reliably after registration and deduplication.
        accepted_source_ids: set[str] = set()
        for detection in primary_image:
            if detection.source_detection_id:
                accepted_source_ids.add(detection.source_detection_id)
            accepted_source_ids.update(detection.source_detection_aliases)
        raw_image_results = [
            replace(result, detections=tuple(
                detection for detection in result.detections
                if np.isfinite(float(detection.confidence)) and (
                    float(detection.confidence) >= self.config.conf_thresh
                    or (detection.source_detection_id and detection.source_detection_id in accepted_source_ids)
                )
            ))
            for result in raw_results
        ]

        # Mapped raw detections now exist only once on the primary map review
        # layer. Remove their duplicate preview from the ordinary editable
        # result list, but retain the source-frame records separately for export.
        raw_results = [result for result in raw_results if not result.detail_only]
        raw_results.extend(unmapped_raw_assets)
        from .thermal_contrast import active_profile_name
        manifest["thermal_contrast_profile"] = active_profile_name()
        manifest["option2_source_priority"] = "raw_image_primary_orthomosaic_gap_fill"
        manifest["raw_image_count"] = len(raw_image_paths)
        manifest["image_registration"] = {
            "calibration_input": str(calibration_path) if calibration_path else None,
            "camera_pose_summary": pose_summary,
            "registration_workers": registration_workers_used,
            "registration_attempts": registration_rows,
            "registered_image_count": sum(1 for row in registration_rows if row.get("status") == "registered"),
            "registered_without_map_detections_count": sum(1 for row in registration_rows if row.get("status") == "registered_no_detections_inside_orthomosaic"),
            "unregistered_image_count": sum(1 for row in registration_rows if str(row.get("status", "")).startswith("unregistered") or row.get("status") == "unavailable"),
            "mapped_raw_detection_count_before_deduplication": len(mapped_image_detections),
            "mapped_raw_detection_count_in_primary_layer": mapped_count,
            "multi_view_consensus_promoted_count": consensus_promoted_count,
            "multi_view_consensus_min_frames": self.config.multi_view_consensus_min_frames,
            "raw_consensus_confidence_floor": self.config.raw_consensus_floor,
            "orthomosaic_gap_fill_count": len(retained_ortho),
            "orthomosaic_duplicates_suppressed": suppressed_ortho,
            "unmapped_raw_detection_count": unmapped_raw_count,
            "registration_warning": registrar_error,
        }
        return {
            "mode": InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK.value,
            "raw_images_always_processed": True,
            "used_fallback": bool(orthomosaic_error or ortho_res.status in {"decode_error", "inference_error"}),
            "orthomosaic": ortho_res,
            "primary_map": primary_map,
            "raw_batch": {"results": raw_results, "image_results": raw_image_results, "manifest": manifest},
            "registration": manifest["image_registration"],
            "mapped_raw_detection_count": mapped_count,
            "orthomosaic_gap_fill_count": len(retained_ortho),
            "orthomosaic_duplicates_suppressed": suppressed_ortho,
            "unmapped_raw_detection_count": unmapped_raw_count,
        }

