"""Image sharpness metrics used to propose hybrid fallback areas."""
from __future__ import annotations
import numpy as np


class SharpnessError(ValueError):
    """Domain exception raised for sharpness error failures."""
    pass


def _to_gray(image: np.ndarray) -> np.ndarray:
    arr = np.asarray(image)
    if arr.ndim == 2:
        return arr.astype(np.float32)
    if arr.ndim == 3 and arr.shape[2] >= 3:
        # Fixed luma transform for RGB-like arrays.
        return (0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]).astype(np.float32)
    raise SharpnessError("image must be HxW or HxWx3/4")


def laplacian_variance(image: np.ndarray) -> float:
    """Return variance of a 4-neighbour discrete Laplacian."""
    gray = _to_gray(image)
    if min(gray.shape) < 3:
        raise SharpnessError("image must be at least 3x3")
    lap = (-4 * gray[1:-1, 1:-1] + gray[:-2, 1:-1] + gray[2:, 1:-1]
           + gray[1:-1, :-2] + gray[1:-1, 2:])
    return float(np.var(lap, dtype=np.float64))


def sharpness_grid(image: np.ndarray, window_size: int = 256) -> np.ndarray:
    """Execute sharpness grid."""
    gray = _to_gray(image)
    if window_size < 3:
        raise SharpnessError("window_size must be >= 3")
    h, w = gray.shape
    values = []
    for y in range(0, h, window_size):
        row = []
        for x in range(0, w, window_size):
            crop = gray[y:min(y + window_size, h), x:min(x + window_size, w)]
            if min(crop.shape) < 3:
                row.append(0.0)
            else:
                row.append(laplacian_variance(crop))
        values.append(row)
    return np.asarray(values, dtype=np.float32)


def fallback_mask(sharpness: np.ndarray, minimum_variance: float) -> np.ndarray:
    """Execute fallback mask."""
    if not np.isfinite(minimum_variance) or minimum_variance < 0:
        raise SharpnessError("minimum_variance must be finite and non-negative")
    grid = np.asarray(sharpness, dtype=float)
    if grid.ndim != 2:
        raise SharpnessError("sharpness grid must be 2D")
    return (~np.isfinite(grid)) | (grid < minimum_variance)
