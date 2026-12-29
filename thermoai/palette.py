"""Strict false-colour palette decoding helpers.

No named palette is guessed. The caller must supply the exact RGB lookup table
and the calibrated temperature endpoints for the source export.
"""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np


class PaletteError(ValueError):
    """Domain exception raised for palette error failures."""
    pass


@dataclass(frozen=True)
class PaletteDecodeResult:
    """Encapsulates palette decode result state and operations."""
    temperature_c: np.ndarray
    valid_mask: np.ndarray
    max_rgb_distance: float
    state: str = "palette_calibrated"
    approximate: bool = True


def build_temperature_lut(palette_rgb: np.ndarray, min_temp_c: float, max_temp_c: float) -> np.ndarray:
    """Return 256 temperatures corresponding to an exact 256-entry palette."""
    palette = np.asarray(palette_rgb)
    if palette.shape != (256, 3):
        raise PaletteError(f"Expected palette shape (256, 3), got {palette.shape}")
    if not np.issubdtype(palette.dtype, np.integer) or np.any((palette < 0) | (palette > 255)):
        raise PaletteError("Palette entries must be integer RGB values in [0,255]")
    if not np.isfinite([min_temp_c, max_temp_c]).all() or max_temp_c <= min_temp_c:
        raise PaletteError("Temperature bounds must be finite and max_temp_c > min_temp_c")
    return np.linspace(float(min_temp_c), float(max_temp_c), 256, dtype=np.float32)


def decode_palette_image(
    rgb_image: np.ndarray,
    palette_rgb: np.ndarray,
    min_temp_c: float,
    max_temp_c: float,
    *,
    max_colour_distance: float = 2.0,
    nodata_mask: np.ndarray | None = None,
) -> PaletteDecodeResult:
    """Map RGB pixels to nearest exact palette entry, rejecting poor matches.

    The resulting temperatures are explicitly marked approximate. JPEG artefacts,
    contrast changes, and resampling can invalidate this inverse mapping; callers
    must only enable it for a validated source export pipeline.
    """
    image = np.asarray(rgb_image)
    palette = np.asarray(palette_rgb)
    if image.ndim != 3 or image.shape[-1] != 3:
        raise PaletteError("rgb_image must have shape (height, width, 3)")
    if image.dtype != np.uint8:
        raise PaletteError("rgb_image must be uint8")
    if palette.shape != (256, 3) or not np.issubdtype(palette.dtype, np.integer):
        raise PaletteError("palette_rgb must be a 256x3 integer array")
    if not np.isfinite([min_temp_c, max_temp_c, max_colour_distance]).all() or max_temp_c <= min_temp_c:
        raise PaletteError("Invalid temperature bounds or colour tolerance")
    if max_colour_distance < 0:
        raise PaletteError("max_colour_distance cannot be negative")

    h, w, _ = image.shape
    flat = image.reshape(-1, 3).astype(np.int16)
    pal = palette.astype(np.int16)
    # Work in chunks to bound memory for large images.
    indices = np.empty(flat.shape[0], dtype=np.uint8)
    distances = np.empty(flat.shape[0], dtype=np.float32)
    chunk = 200_000
    for start in range(0, flat.shape[0], chunk):
        block = flat[start:start + chunk]
        diff = block[:, None, :] - pal[None, :, :]
        dist2 = np.sum(diff.astype(np.int32) ** 2, axis=2)
        nearest = np.argmin(dist2, axis=1)
        indices[start:start + len(block)] = nearest.astype(np.uint8)
        distances[start:start + len(block)] = np.sqrt(dist2[np.arange(len(block)), nearest])

    temp_lut = build_temperature_lut(palette, min_temp_c, max_temp_c)
    temp = temp_lut[indices].reshape(h, w)
    valid = (distances.reshape(h, w) <= float(max_colour_distance))
    if nodata_mask is not None:
        nodata = np.asarray(nodata_mask, dtype=bool)
        if nodata.shape != (h, w):
            raise PaletteError("nodata_mask shape must match image height and width")
        valid &= ~nodata
    temp = temp.astype(np.float32, copy=False)
    temp[~valid] = np.nan
    max_dist = float(np.max(distances[valid.ravel()])) if valid.any() else float("inf")
    return PaletteDecodeResult(temp, valid, max_dist)
