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
