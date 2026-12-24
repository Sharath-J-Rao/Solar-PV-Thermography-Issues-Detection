"""Deterministic rectangular, overlapping raster tiling with reversible transforms."""
from __future__ import annotations
from dataclasses import dataclass
import math
import numpy as np


class TilingError(ValueError):
    pass


@dataclass(frozen=True)
class TileWindow:
    tile_id: str
    x_off: int
    y_off: int
    width: int                 # Valid source pixels in this window
    height: int                # Valid source pixels in this window
    tile_width: int            # Requested output width, including padding
    tile_height: int           # Requested output height, including padding
    pad_right: int
    pad_bottom: int
    source_width: int | None = None
    source_height: int | None = None

    @property
    def tile_size(self) -> int | None:
        """Compatibility convenience; None when this is a rectangular tile."""
        return self.tile_width if self.tile_width == self.tile_height else None


def _axis_starts(length: int, tile_extent: int, step: int) -> list[int]:
    if length <= 0 or tile_extent <= 0 or step <= 0:
        raise TilingError("axis length, tile extent and step must be positive")
    if length <= tile_extent:
        return [0]
    starts = list(range(0, length - tile_extent + 1, step))
    last = length - tile_extent
    if not starts or starts[-1] != last:
        starts.append(last)
    return starts


def make_tile_windows(
    width: int,
    height: int,
    tile_size: int | None = None,
    overlap_fraction: float = 0.2,
    *,
    tile_width: int | None = None,
    tile_height: int | None = None,
) -> list[TileWindow]:
    """Create full-coverage tile windows.

    `tile_size` preserves the legacy square-call form. New code should pass
    `tile_width` and `tile_height`, e.g. 640x512 or 1280x1024. Edge windows are
    padded, never resampled. Padding pixels must be excluded by the returned
    validity mask from `extract_padded_tile_with_mask`.
    """
    dimensions = (width, height, tile_size, tile_width, tile_height)
    if any(isinstance(v, (bool, np.bool_)) or not isinstance(v, (int, np.integer))
           for v in dimensions if v is not None):
        raise TilingError("Raster and tile dimensions must be integers")
    if width <= 0 or height <= 0:
        raise TilingError("source width and height must be positive")
    if not math.isfinite(overlap_fraction) or not 0 <= overlap_fraction < 1:
        raise TilingError("overlap_fraction must be finite and in [0,1)")
    if tile_size is not None:
        if tile_size <= 0:
            raise TilingError("tile_size must be positive")
        if tile_width is None:
            tile_width = tile_size
        if tile_height is None:
            tile_height = tile_size
    if tile_width is None or tile_height is None:
        raise TilingError("provide tile_size or both tile_width and tile_height")
    if tile_width <= 0 or tile_height <= 0:
        raise TilingError("tile_width and tile_height must be positive")

    step_x = max(1, int(round(tile_width * (1.0 - overlap_fraction))))
    step_y = max(1, int(round(tile_height * (1.0 - overlap_fraction))))
    xs = _axis_starts(width, tile_width, step_x)
    ys = _axis_starts(height, tile_height, step_y)
    windows: list[TileWindow] = []
    for row, y in enumerate(ys):
        for col, x in enumerate(xs):
            valid_w = min(tile_width, width - x)
            valid_h = min(tile_height, height - y)
            windows.append(TileWindow(
                tile_id=f"r{row:04d}_c{col:04d}",
                x_off=x, y_off=y, width=valid_w, height=valid_h,
                tile_width=tile_width, tile_height=tile_height,
                pad_right=tile_width - valid_w, pad_bottom=tile_height - valid_h,
                source_width=width, source_height=height,
            ))
    return windows


def extract_padded_tile(array: np.ndarray, window: TileWindow, *, pad_value: float = 0) -> np.ndarray:
    """Extract a tile preserving dtype/channels, padding only at bottom/right."""
    arr = np.asarray(array)
    if arr.ndim not in (2, 3):
        raise TilingError("array must be HxW or HxWxC")
    if window.x_off < 0 or window.y_off < 0 or window.width <= 0 or window.height <= 0:
        raise TilingError("window offsets and extents are invalid")
    if window.pad_right < 0 or window.pad_bottom < 0 or window.width + window.pad_right != window.tile_width or window.height + window.pad_bottom != window.tile_height:
        raise TilingError("window padding does not match requested tile dimensions")
    tile = arr[window.y_off:window.y_off + window.height, window.x_off:window.x_off + window.width]
    if tile.shape[0] != window.height or tile.shape[1] != window.width:
        raise TilingError("window exceeds source array bounds")
    pad = ((0, window.pad_bottom), (0, window.pad_right)) + (((0, 0),) if arr.ndim == 3 else ())
    return np.pad(tile, pad, mode="constant", constant_values=pad_value)


def extract_padded_tile_with_mask(
    array: np.ndarray,
    window: TileWindow,
    *,
    source_valid_mask: np.ndarray | None = None,
    pad_value: float = 0,
) -> tuple[np.ndarray, np.ndarray]:
    """Return tile plus HxW validity mask; padded and source-nodata pixels are false."""
    tile = extract_padded_tile(array, window, pad_value=pad_value)
    valid = np.zeros((window.tile_height, window.tile_width), dtype=bool)
    valid[:window.height, :window.width] = True
    if source_valid_mask is not None:
        source_mask = np.asarray(source_valid_mask, dtype=bool)
        if source_mask.shape != np.asarray(array).shape[:2]:
            raise TilingError("Source validity mask must match the source image dimensions")
        if source_mask.ndim != 2:
            raise TilingError("source_valid_mask must be a 2D array")
        cut = source_mask[window.y_off:window.y_off + window.height,
                          window.x_off:window.x_off + window.width]
        if cut.shape != (window.height, window.width):
            raise TilingError("source_valid_mask does not cover the requested window")
        valid[:window.height, :window.width] &= cut
    return tile, valid


def tile_affine(source_transform, window: TileWindow):
    """Return the affine transform for a tile window without changing pixel size."""
    from .geo import _SimpleAffine, coerce_affine
    try:
        transform = coerce_affine(source_transform)
    except Exception as exc:
        raise TilingError(f"Source affine must contain 6 finite coefficients: {exc}") from exc
    if not all(math.isfinite(v) for v in tuple(transform)[:6]) or transform.is_degenerate:
        raise TilingError("Source affine must be finite and invertible")
    try:
        from affine import Affine
        return transform * Affine.translation(window.x_off, window.y_off)
    except ImportError:
        return _SimpleAffine(*tuple(transform)[:6]) * _SimpleAffine.translation(window.x_off, window.y_off)


def map_model_polygon_to_source(
    polygon: np.ndarray,
    window: TileWindow,
    *,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    pad_left: float = 0.0,
    pad_top: float = 0.0,
) -> np.ndarray:
    """Map model-input pixel corners to source-raster pixel coordinates.

    `scale_x`/`scale_y` describe the exact resize applied before inference. This
    transform intentionally does not clip; callers must clip against the true
    source/tile valid window and preserve any clipped/truncated flag.
    """
    pts = np.asarray(polygon, dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2 or not np.isfinite(pts).all():
        raise TilingError("polygon must be finite Nx2")
    if not all(math.isfinite(v) and v > 0 for v in (scale_x, scale_y)):
        raise TilingError("scales must be finite and positive")
    if not math.isfinite(pad_left) or not math.isfinite(pad_top):
        raise TilingError("padding offsets must be finite")
    out = pts.copy()
    out[:, 0] = (out[:, 0] - pad_left) / scale_x + window.x_off
    out[:, 1] = (out[:, 1] - pad_top) / scale_y + window.y_off
    if not np.isfinite(out).all():
        raise TilingError("Mapped polygon coordinates must remain finite")
    return out
