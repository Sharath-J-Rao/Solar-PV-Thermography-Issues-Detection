from pathlib import Path

import numpy as np
import pytest

from thermoai.thermal_contrast import DEFAULT_PROFILE, SUPPORTED_PROFILES, active_profile_name, estimate_value_range


def test_legacy_percentile_profile_matches_existing_one_to_ninety_nine_stretch():
    values = np.linspace(10, 30, 1000, dtype=np.float32)
    values[-1] = 1000
    expected = tuple(float(value) for value in np.percentile(values, (1.0, 99.0)))
    assert estimate_value_range(values, DEFAULT_PROFILE) == expected


def test_mad_profile_reduces_effect_of_high_outliers_without_modifying_input():
    values = np.linspace(18, 25, 1000, dtype=np.float32)
    values[-30:] = 1000
    original = values.copy()
    percentile_range = estimate_value_range(values, "percentile_1_99")
    robust_range = estimate_value_range(values, "mad_4")
    assert robust_range is not None and percentile_range is not None
    assert robust_range[1] < percentile_range[1]
    np.testing.assert_array_equal(values, original)


def test_invalid_environment_profile_falls_back_to_legacy(monkeypatch):
    monkeypatch.setenv("SOLARPV_THERMAL_CONTRAST_PROFILE", "unknown")
    assert active_profile_name() == DEFAULT_PROFILE


def test_shared_raster_reader_uses_same_profile_for_dataset_and_inference(tmp_path: Path, monkeypatch):
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin
    from thermoai.inference import _open_asset_window_reader
    from thermoai.ingest import inspect_asset

    path = tmp_path / "thermal.tif"
    data = np.linspace(18, 25, 32 * 32, dtype=np.float32).reshape(32, 32)
    data[:4, :8] = 1000  # rare high-temperature reflections/outliers
    with rasterio.open(path, "w", driver="GTiff", width=32, height=32, count=1,
                       dtype="float32", transform=from_origin(0, 32, 1, 1), crs="EPSG:32643") as dataset:
        dataset.write(data, 1)
    monkeypatch.setenv("SOLARPV_THERMAL_CONTRAST_PROFILE", "mad_4")
    info = inspect_asset(path, calculate_hash=False)
    with _open_asset_window_reader(path, info) as (_reader, value_range):
        expected = estimate_value_range(data.reshape(-1), "mad_4")
    assert value_range == expected
    assert active_profile_name() == "mad_4"


def test_generator_samples_match_array_samples():
    values = [10.0, 20.0, 30.0, 40.0]
    assert estimate_value_range(iter(values), DEFAULT_PROFILE) == estimate_value_range(values, DEFAULT_PROFILE)


def test_cached_profile_changes_with_environment(tmp_path, monkeypatch):
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin
    from thermoai.inference import get_raster_display_profile

    path = tmp_path / "profile.tif"
    data = np.linspace(18, 25, 1024, dtype=np.float32).reshape(32, 32)
    data[:2] = 1000
    with rasterio.open(path, "w", driver="GTiff", width=32, height=32, count=1,
                       dtype="float32", transform=from_origin(0, 32, 1, 1)) as dataset:
        dataset.write(data, 1)
    for profile in ("percentile_1_99", "mad_4"):
        monkeypatch.setenv("SOLARPV_THERMAL_CONTRAST_PROFILE", profile)
        assert get_raster_display_profile(path)[1] == estimate_value_range(data, profile)
