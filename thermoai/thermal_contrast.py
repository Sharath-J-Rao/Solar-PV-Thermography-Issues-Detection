"""Shared optional display normalization for thermal raster model inputs."""
from __future__ import annotations

import logging
import os
from typing import Iterable

import numpy as np

DEFAULT_PROFILE = "percentile_1_99"
SUPPORTED_PROFILES = frozenset({DEFAULT_PROFILE, "mad_4"})


def active_profile_name() -> str:
    """Return the application-wide contrast profile; legacy percentile scaling is default."""
    value = os.environ.get("SOLARPV_THERMAL_CONTRAST_PROFILE", DEFAULT_PROFILE).strip().casefold()
    if value not in SUPPORTED_PROFILES:
        logging.warning("Unsupported SOLARPV_THERMAL_CONTRAST_PROFILE=%r; using %s", value, DEFAULT_PROFILE)
        return DEFAULT_PROFILE
    return value


def estimate_value_range(values: Iterable[float] | np.ndarray, profile: str | None = None) -> tuple[float, float] | None:
    """Estimate one pooled range from valid samples, preserving the legacy default."""
    selected = profile or active_profile_name()
    if selected not in SUPPORTED_PROFILES:
        raise ValueError(f"Unsupported thermal contrast profile: {selected}")
    sample = (np.asarray(values, dtype=np.float32).reshape(-1)
              if isinstance(values, (np.ndarray, list, tuple))
              else np.fromiter(values, dtype=np.float32))
    sample = sample[np.isfinite(sample)]
    if sample.size < 2:
        return None
    minimum, maximum = float(sample.min()), float(sample.max())
    if maximum <= minimum:
        return None
    if selected == "mad_4":
        median = float(np.median(sample))
        mad = float(np.median(np.abs(sample - median)))
        robust_sigma = 1.4826 * mad
        if math_is_finite_positive(robust_sigma):
            low = max(minimum, median - 4.0 * robust_sigma)
            high = min(maximum, median + 4.0 * robust_sigma)
        else:
            low, high = np.percentile(sample, (1.0, 99.0))
    else:
        low, high = np.percentile(sample, (1.0, 99.0))
    low, high = float(low), float(high)
    return (low, high) if np.isfinite(low) and np.isfinite(high) and high > low else None


def math_is_finite_positive(value: float) -> bool:
    return bool(np.isfinite(value) and value > 1e-9)


def apply_thermal_contrast_normalization(
    rgb_uint8: np.ndarray,
    valid_mask: np.ndarray | None = None,
    *,
    clip_limit: float = 2.0,
    tile_grid_size: tuple[int, int] = (8, 8),
) -> np.ndarray:
    """Enhance local thermal contrast on an RGB uint8 tile without altering color palette hue.

    Applies valid-pixel 1st-99th percentile stretch followed by LAB L-channel CLAHE.
    Invalid/masked pixels remain zeroed so nodata or padded borders do not skew contrast.
    """
    arr = np.asarray(rgb_uint8)
    if arr.ndim != 3 or arr.shape[2] < 3:
        raise ValueError(f"Expected HxWx3 RGB uint8 array, got shape {arr.shape}")
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    rgb = arr[:, :, :3].copy()
    if rgb.shape[0] == 0 or rgb.shape[1] == 0:
        return rgb

    pixel_valid: np.ndarray | None = None
    if valid_mask is not None:
        mask = np.asarray(valid_mask, dtype=bool)
        if mask.ndim == 3:
            if mask.shape[0] in (1, 3, 4) and mask.shape[2] not in (1, 3, 4) and mask.shape[1:] == rgb.shape[:2]:
                mask = np.transpose(mask, (1, 2, 0))
            pixel_valid = np.any(mask, axis=2)
        elif mask.ndim == 2:
            pixel_valid = mask
        else:
            raise ValueError(f"Unsupported valid_mask shape: {mask.shape}")
        if pixel_valid.shape != rgb.shape[:2]:
            raise ValueError(f"valid_mask shape {pixel_valid.shape} does not match image {rgb.shape[:2]}")
        if not np.any(pixel_valid):
            return np.zeros_like(rgb)

    try:
        import cv2  # type: ignore

        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
        l_chan, a_chan, b_chan = cv2.split(lab)
        l_samples = l_chan[pixel_valid] if pixel_valid is not None else l_chan.reshape(-1)
        if l_samples.size >= 4:
            lo, hi = np.percentile(l_samples, (1.0, 99.0))
            if np.isfinite(lo) and np.isfinite(hi) and hi > lo + 1.0:
                l_stretched = np.clip((l_chan.astype(np.float32) - lo) / (hi - lo) * 255.0, 0.0, 255.0).astype(np.uint8)
            else:
                l_stretched = l_chan
        else:
            l_stretched = l_chan
        grid_w = max(2, min(int(tile_grid_size[0]), max(2, rgb.shape[1] // 8)))
        grid_h = max(2, min(int(tile_grid_size[1]), max(2, rgb.shape[0] // 8)))
        clahe = cv2.createCLAHE(clipLimit=float(max(0.5, clip_limit)), tileGridSize=(grid_w, grid_h))
        l_eq = clahe.apply(l_stretched)
        merged = cv2.merge((l_eq, a_chan, b_chan))
        out = cv2.cvtColor(merged, cv2.COLOR_LAB2RGB)
    except ImportError:
        # Pure-NumPy fallback: luminance-preserving valid-pixel percentile stretch.
        lum = (0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]).astype(np.float32)
        samples = lum[pixel_valid] if pixel_valid is not None else lum.reshape(-1)
        if samples.size >= 4:
            lo, hi = np.percentile(samples, (1.0, 99.0))
            if np.isfinite(lo) and np.isfinite(hi) and hi > lo + 1.0:
                scale = np.clip((lum - lo) / (hi - lo) * 255.0, 0.0, 255.0) / np.maximum(lum, 1.0)
                out = np.clip(rgb.astype(np.float32) * scale[:, :, None], 0.0, 255.0).astype(np.uint8)
            else:
                out = rgb
        else:
            out = rgb

    if pixel_valid is not None:
        out[~pixel_valid] = 0
    return out

