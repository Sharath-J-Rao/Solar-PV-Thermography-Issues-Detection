from __future__ import annotations

from affine import Affine
from pathlib import Path

from thermoai.gsd import (
    compare_gsd,
    estimate_gsd_from_transform,
    load_dataset_gsd,
    summarize_training_gsd,
)


def test_projected_gsd_is_converted_to_metres() -> None:
    result = estimate_gsd_from_transform(
        Affine(0.05, 0, 500000, 0, -0.05, 5000000), "EPSG:32632", 1000, 1000
    )
    assert result["method"] == "projected_affine_vectors_converted_to_metres"
    assert abs(result["x_m_per_px"] - 0.05) < 1e-9
    assert abs(result["y_m_per_px"] - 0.05) < 1e-9
    assert abs(result["mean_m_per_px"] - 0.05) < 1e-9


def test_geographic_gsd_uses_geodesic_distance() -> None:
    result = estimate_gsd_from_transform(
        Affine(0.00001, 0, 0, 0, -0.00001, 0.01), "EPSG:4326", 1000, 1000
    )
    assert result["method"] == "geodesic_affine_vectors_at_raster_centre"
    assert result["x_m_per_px"] > 1.0
    assert result["y_m_per_px"] > 1.0


def test_training_gsd_summary_uses_median_of_verified_sources() -> None:
    summary = summarize_training_gsd([
        {"dataset_dir": "a", "gsd": {"mean_m_per_px": 0.03}},
        {"dataset_dir": "b", "gsd": {"mean_m_per_px": 0.06}},
        {"dataset_dir": "c", "gsd": {"mean_m_per_px": 0.12}},
        {"dataset_dir": "unknown", "gsd": None},
    ])
    assert summary is not None
    assert summary["median_m_per_px"] == 0.06
    assert summary["source_count"] == 3


def test_dataset_yaml_gsd_is_read_only_when_finite_and_positive(tmp_path: Path) -> None:
    yaml_path = tmp_path / "data.yaml"
    gsd = {"x_m_per_px": 0.04, "y_m_per_px": 0.05, "mean_m_per_px": 0.045,
           "method": "projected_affine_vectors_converted_to_metres"}
    assert load_dataset_gsd(yaml_path, {"solar_pv_gsd": gsd}) == gsd
    assert load_dataset_gsd(yaml_path, {"solar_pv_gsd": {"mean_m_per_px": -1}}) is None


def test_gsd_scale_mismatch_warns_without_resampling() -> None:
    result = compare_gsd(
        {"mean_m_per_px": 0.15}, {"median_m_per_px": 0.05}, threshold_factor=2.0
    )
    assert result["status"] == "warning"
    assert abs(result["ratio"] - 3.0) < 1e-12
    assert result["resampled"] is False
    assert "Source pixels were not resampled" in result["warning"]


def test_gsd_comparison_is_neutral_when_either_measurement_is_missing() -> None:
    result = compare_gsd(None, {"median_m_per_px": 0.05})
    assert result["status"] == "unavailable"
    assert result["ratio"] is None
    assert result["resampled"] is False
