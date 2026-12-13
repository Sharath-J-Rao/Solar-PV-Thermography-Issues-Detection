"""Ground-sampling-distance measurement and comparison helpers.

GSD metadata is advisory only: this module never resamples imagery or changes
pixel/coordinate measurements.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any


def estimate_gsd_from_transform(transform: Any, crs_value: Any, width: int, height: int) -> dict[str, Any]:
    """Measure horizontal/vertical pixel size in metres for a raster affine transform."""
    result: dict[str, Any] = {
        "x_m_per_px": None, "y_m_per_px": None, "mean_m_per_px": None, "method": None,
    }
    try:
        from pyproj import CRS, Geod

        crs = CRS.from_user_input(crs_value)
        col_vector = (float(transform.a), float(transform.d))
        row_vector = (float(transform.b), float(transform.e))
        if crs.is_projected:
            x_factor = float(crs.axis_info[0].unit_conversion_factor or 1.0)
            y_factor = float(crs.axis_info[1].unit_conversion_factor or x_factor)
            gsd_x = math.hypot(*col_vector) * x_factor
            gsd_y = math.hypot(*row_vector) * y_factor
            method = "projected_affine_vectors_converted_to_metres"
        elif crs.is_geographic:
            geod = crs.get_geod() or Geod(ellps="WGS84")
            centre = transform * (float(width) / 2.0, float(height) / 2.0)
            next_col = (centre[0] + col_vector[0], centre[1] + col_vector[1])
            next_row = (centre[0] + row_vector[0], centre[1] + row_vector[1])
            gsd_x = abs(geod.inv(centre[0], centre[1], next_col[0], next_col[1])[2])
            gsd_y = abs(geod.inv(centre[0], centre[1], next_row[0], next_row[1])[2])
            method = "geodesic_affine_vectors_at_raster_centre"
        else:
            result["method"] = "unsupported_crs_units"
            return result
        if not all(math.isfinite(value) and value > 0 for value in (gsd_x, gsd_y)):
            result["method"] = "invalid_or_non_positive_pixel_size"
            return result
        return {
            "x_m_per_px": float(gsd_x), "y_m_per_px": float(gsd_y),
            "mean_m_per_px": float((gsd_x + gsd_y) / 2.0), "method": method,
        }
    except Exception as exc:
        result["method"] = f"unavailable: {type(exc).__name__}: {exc}"
        return result


def estimate_raster_gsd(path: str | Path) -> dict[str, Any]:
    """Read raster metadata and calculate native GSD without touching pixel values."""
    try:
        import rasterio

        with rasterio.open(Path(path).expanduser().resolve(strict=True)) as source:
            if source.crs is None:
                return {"x_m_per_px": None, "y_m_per_px": None,
                        "mean_m_per_px": None, "method": "raster_has_no_crs"}
            return estimate_gsd_from_transform(source.transform, source.crs, source.width, source.height)
    except Exception as exc:
        return {"x_m_per_px": None, "y_m_per_px": None,
                "mean_m_per_px": None, "method": f"unavailable: {type(exc).__name__}: {exc}"}


def normalize_gsd_metadata(value: Any) -> dict[str, Any] | None:
    """Accept only finite, positive GSD values from trusted local dataset metadata."""
    if not isinstance(value, dict):
        return None
    try:
        mean = float(value.get("mean_m_per_px"))
        x_value = float(value.get("x_m_per_px", mean))
        y_value = float(value.get("y_m_per_px", mean))
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(item) and item > 0 for item in (mean, x_value, y_value)):
        return None
    return {
        "x_m_per_px": x_value, "y_m_per_px": y_value,
        "mean_m_per_px": mean, "method": str(value.get("method") or "dataset_metadata"),
    }


def load_dataset_gsd(yaml_path: str | Path, config: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Read GSD from generated YAML or its sibling export manifest, never following a manifest link."""
    yaml_file = Path(yaml_path).expanduser().resolve()
    yaml_config = config if isinstance(config, dict) else {}
    gsd = normalize_gsd_metadata(yaml_config.get("solar_pv_gsd"))
    if gsd is not None:
        return gsd
    manifest_path = yaml_file.parent / "export_manifest.json"
    try:
        if manifest_path.is_symlink() or not manifest_path.is_file():
            return None
        import json
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        return normalize_gsd_metadata(manifest.get("orthomosaic_gsd") if isinstance(manifest, dict) else None)
    except (OSError, ValueError, TypeError):
        return None


def summarize_training_gsd(sources: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Summarize per-source native GSD with a median; unknown sources are not guessed."""
    measurements = []
    for source in sources:
        gsd = normalize_gsd_metadata(source.get("gsd"))
        if gsd is None:
            continue
        measurements.append({
            "dataset": str(source.get("dataset_dir") or source.get("dataset") or ""),
            "yaml": str(source.get("yaml_path") or source.get("yaml") or ""),
            "mean_m_per_px": gsd["mean_m_per_px"],
            "x_m_per_px": gsd["x_m_per_px"], "y_m_per_px": gsd["y_m_per_px"],
        })
    if not measurements:
        return None
    values = sorted(item["mean_m_per_px"] for item in measurements)
    mid = len(values) // 2
    median = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2.0
    return {
        "median_m_per_px": float(median), "min_m_per_px": float(values[0]),
        "max_m_per_px": float(values[-1]), "source_count": len(measurements),
        "sources": measurements,
        "method": "median_of_verified_source_dataset_gsd",
    }


def compare_gsd(input_gsd: Any, training_gsd: Any, *, threshold_factor: float = 2.0) -> dict[str, Any]:
    """Compare measured input GSD with training median; report only, never rescale."""
    input_value = normalize_gsd_metadata(input_gsd)
    training_value = None
    if isinstance(training_gsd, dict):
        try:
            training_mean = float(training_gsd.get("median_m_per_px"))
            if math.isfinite(training_mean) and training_mean > 0:
                training_value = training_mean
        except (TypeError, ValueError, OverflowError):
            training_value = None
    try:
        factor = float(threshold_factor)
    except (TypeError, ValueError, OverflowError):
        factor = 2.0
    if not math.isfinite(factor):
        factor = 2.0
    factor = min(10.0, max(1.1, factor))
    result = {
        "status": "unavailable", "input_gsd_m_per_px": (input_value or {}).get("mean_m_per_px"),
        "training_median_gsd_m_per_px": training_value, "ratio": None,
        "threshold_factor": factor, "resampled": False,
    }
    if input_value is None or training_value is None:
        result["reason"] = "A measured input GSD or training-dataset GSD is unavailable; no scale comparison was made."
        return result
    ratio = max(input_value["mean_m_per_px"], training_value) / min(input_value["mean_m_per_px"], training_value)
    result["ratio"] = float(ratio)
    if ratio > factor:
        result["status"] = "warning"
        result["warning"] = (
            f"Input orthomosaic GSD differs from the model's training median by {ratio:.2f}× "
            f"(warning threshold {factor:.2f}×). Detection scale and recall may vary. "
            "Source pixels were not resampled."
        )
    else:
        result["status"] = "within_threshold"
        result["message"] = "Input GSD is within the configured scale-comparison threshold; source pixels were not resampled."
    return result
