"""Traceable thermal measurements with conservative calibration/normalisation gates."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Literal
import numpy as np

MeasurementState = Literal["radiometric_calibrated", "palette_calibrated", "relative_only", "raw_dn", "unavailable"]


class RadiometryError(ValueError):
    pass


@dataclass(frozen=True)
class MeasurementResult:
    t_max_c: float | None
    t_hot_statistic_c: float | None
    t_ref_c: float | None
    delta_t_c: float | None
    delta_t_norm_c: float | None
    measurement_state: MeasurementState
    measurement_quality: str
    hot_pixel_count: int
    baseline_pixel_count: int
    hot_statistic: str
    baseline_statistic: str
    baseline_method: str
    normalisation_method: str | None = None
    normalisation_exponent: float | None = None
    irradiance_w_m2: float | None = None
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return asdict(self)


def polygon_mask(shape: tuple[int, int], polygon: np.ndarray) -> np.ndarray:
    """Rasterise a polygon in pixel coordinates using pixel-centre ray casting."""
    height, width = shape
    pts = np.asarray(polygon, dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 3 or not np.isfinite(pts).all():
        raise RadiometryError("polygon must be a finite Nx2 array with N>=3")
    x0 = max(0, int(np.floor(np.min(pts[:, 0])))); x1 = min(width, int(np.ceil(np.max(pts[:, 0]))))
    y0 = max(0, int(np.floor(np.min(pts[:, 1])))); y1 = min(height, int(np.ceil(np.max(pts[:, 1]))))
    mask = np.zeros((height, width), dtype=bool)
    if x1 <= x0 or y1 <= y0:
        return mask
    yy, xx = np.mgrid[y0:y1, x0:x1]; xx = xx + 0.5; yy = yy + 0.5
    inside = np.zeros(xx.shape, dtype=bool)
    xj, yj = pts[-1]
    for xi, yi in pts:
        cross = ((yi > yy) != (yj > yy)) & (xx < (xj - xi) * (yy - yi) / ((yj - yi) + 1e-20) + xi)
        inside ^= cross; xj, yj = xi, yi
    mask[y0:y1, x0:x1] = inside
    return mask


def measure_delta_t(
    values: np.ndarray,
    detection_polygon: np.ndarray,
    baseline_mask: np.ndarray | None,
    *,
    measurement_state: MeasurementState,
    valid_mask: np.ndarray | None = None,
    hot_percentile: float = 99.0,
    min_hot_pixels: int = 3,
    min_baseline_pixels: int = 20,
    baseline_method: str = "qualified_peer_region",
    irradiance_w_m2: float | None = None,
    normalisation_enabled: bool = False,
    normalisation_method: str | None = None,
    normalisation_exponent: float | None = None,
    reference_irradiance_w_m2: float = 1000.0,
) -> MeasurementResult:
    """Compute robust hotspot-vs-peer Delta-T.

    `t_max_c` is the true pixel maximum. `t_hot_statistic_c` is the selected
    percentile and is used for the robust Delta-T. Absolute values are emitted
    only for calibrated Celsius or explicitly palette-calibrated inputs. Palette
    values remain approximate and carry a warning.

    Irradiance scaling is disabled unless the site method explicitly supplies
    the approved IEC-style exponent and method identifier. The exponent is not
    guessed here; an inspector/site method must provide it for the anomaly type.
    """
    arr = np.asarray(values, dtype=np.float32)
    if arr.ndim != 2:
        raise RadiometryError("values must be a 2D single-channel measurement array")
    if not 0 < hot_percentile <= 100 or min_hot_pixels < 1 or min_baseline_pixels < 1:
        raise RadiometryError("invalid percentile or minimum pixel counts")
    hmask = polygon_mask(arr.shape, detection_polygon)
    finite = np.isfinite(arr)
    if valid_mask is not None:
        vm = np.asarray(valid_mask, dtype=bool)
        if vm.shape != arr.shape:
            raise RadiometryError("valid_mask shape must match values")
        finite &= vm
    hvals = arr[hmask & finite]

    def empty(quality: str, warning: str, baseline_count: int = 0) -> MeasurementResult:
        return MeasurementResult(None, None, None, None, None, measurement_state, quality,
                                 int(hvals.size), baseline_count, f"p{hot_percentile:g}", "median",
                                 baseline_method, warnings=(warning,))

    if measurement_state not in ("radiometric_calibrated", "palette_calibrated"):
        return empty("not_calibrated", "Temperature output suppressed: source samples are not calibrated.")
    if hvals.size < min_hot_pixels:
        return empty("insufficient_pixels", "Too few valid pixels inside the detection polygon.")
    if baseline_mask is None:
        return empty("weak_baseline", "No independently selected healthy peer baseline was supplied.")
    bmask = np.asarray(baseline_mask, dtype=bool)
    if bmask.shape != arr.shape:
        raise RadiometryError("baseline_mask shape must match values")
    bvals = arr[bmask & finite]
    if bvals.size < min_baseline_pixels:
        return empty("insufficient_baseline", "Too few valid pixels in the healthy peer region.", int(bvals.size))
    if np.any(hmask & bmask):
        return empty("contaminated_baseline", "Detection and baseline masks overlap.", int(bvals.size))

    t_max = float(np.max(hvals))
    t_hot = float(np.percentile(hvals, hot_percentile))
    t_ref = float(np.median(bvals))
    delta = t_hot - t_ref
    norm = None
    warnings: list[str] = []
    if measurement_state == "palette_calibrated":
        warnings.append("Palette-derived temperature is approximate; verify the exact source palette, endpoints, export and resampling pipeline.")
    if normalisation_enabled:
        if normalisation_method != "iec_ts_62446_3_project_approved":
            warnings.append("Irradiance normalisation was not applied: no approved project method identifier was supplied.")
        elif normalisation_exponent is None or not np.isfinite(normalisation_exponent) or normalisation_exponent < 0:
            warnings.append("Irradiance normalisation was not applied: an approved anomaly-specific exponent is required.")
        elif irradiance_w_m2 is None or not np.isfinite(irradiance_w_m2) or irradiance_w_m2 <= 0:
            warnings.append("Irradiance missing or invalid; Delta-T was not normalised.")
        elif reference_irradiance_w_m2 <= 0 or not np.isfinite(reference_irradiance_w_m2):
            raise RadiometryError("reference_irradiance_w_m2 must be finite and positive")
        else:
            norm = delta * (reference_irradiance_w_m2 / float(irradiance_w_m2)) ** float(normalisation_exponent)
    return MeasurementResult(
        t_max, t_hot, t_ref, delta, norm, measurement_state,
        "approximate_palette" if measurement_state == "palette_calibrated" else "valid",
        int(hvals.size), int(bvals.size), f"p{hot_percentile:g}", "median", baseline_method,
        normalisation_method if norm is not None else None,
        float(normalisation_exponent) if norm is not None else None,
        float(irradiance_w_m2) if irradiance_w_m2 is not None else None,
        tuple(warnings),
    )
