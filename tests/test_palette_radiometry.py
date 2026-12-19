import numpy as np
import pytest
from thermoai.palette import decode_palette_image, PaletteError
from thermoai.radiometry import measure_delta_t, polygon_mask, RadiometryError


def _fixture():
    values = np.full((20,20), 30.0, dtype=np.float32)
    values[2:8,2:8] = 50.0
    polygon = np.array([[1,1],[9,1],[9,9],[1,9]], dtype=float)
    baseline = np.zeros((20,20), dtype=bool); baseline[12:19,12:19] = True
    return values, polygon, baseline


def test_exact_palette_decode():
    palette = np.stack([np.arange(256), np.zeros(256), np.zeros(256)], axis=1).astype(np.uint8)
    image = np.array([[[0,0,0],[128,0,0]],[[255,0,0],[50,0,0]]], dtype=np.uint8)
    result = decode_palette_image(image, palette, 0, 100, max_colour_distance=0)
    assert result.state == 'palette_calibrated' and result.valid_mask.all()
    assert result.temperature_c[0,1] == pytest.approx(128 * 100 / 255)


def test_palette_bad_image_or_range_rejected():
    palette = np.zeros((256,3), dtype=np.uint8)
    with pytest.raises(PaletteError): decode_palette_image(np.zeros((4,4), dtype=np.uint8), palette, 0, 100)
    with pytest.raises(PaletteError): decode_palette_image(np.zeros((2,2,3), dtype=np.uint8), palette, 100, 0)


def test_noncalibrated_measurement_returns_null_temperatures():
    values = np.arange(100, dtype=np.float32).reshape(10,10)
    polygon = np.array([[1,1],[5,1],[5,5],[1,5]], dtype=float)
    baseline = np.zeros((10,10), dtype=bool); baseline[6:10,6:10] = True
    result = measure_delta_t(values, polygon, baseline, measurement_state='raw_dn', min_baseline_pixels=10)
    assert result.delta_t_c is None and result.t_max_c is None
    assert result.measurement_quality == 'not_calibrated'


def test_true_max_and_robust_hot_percentile_are_not_conflated():
    values, polygon, baseline = _fixture()
    values[3,3] = 90.0
    result = measure_delta_t(values, polygon, baseline, measurement_state='radiometric_calibrated', min_baseline_pixels=20)
    assert result.t_max_c == pytest.approx(90.0)
    assert result.t_hot_statistic_c < result.t_max_c
    assert result.delta_t_c == pytest.approx(result.t_hot_statistic_c - result.t_ref_c)


def test_missing_irradiance_does_not_normalise_delta_t():
    values, polygon, baseline = _fixture()
    result = measure_delta_t(values, polygon, baseline, measurement_state='radiometric_calibrated',
                             min_baseline_pixels=20, normalisation_enabled=True,
                             normalisation_method='iec_ts_62446_3_project_approved', irradiance_w_m2=None,
                             normalisation_exponent=0.5)
    assert result.delta_t_c == pytest.approx(20.0)
    assert result.delta_t_norm_c is None
    assert any('Irradiance missing' in w for w in result.warnings)


def test_irradiance_normalisation_requires_exponent_and_approved_id():
    values, polygon, baseline = _fixture()
    no_x = measure_delta_t(values, polygon, baseline, measurement_state='radiometric_calibrated',
        min_baseline_pixels=20, normalisation_enabled=True,
        normalisation_method='iec_ts_62446_3_project_approved', irradiance_w_m2=800)
    assert no_x.delta_t_norm_c is None
    assert any('exponent is required' in w for w in no_x.warnings)
    result = measure_delta_t(values, polygon, baseline, measurement_state='radiometric_calibrated',
        min_baseline_pixels=20, normalisation_enabled=True,
        normalisation_method='iec_ts_62446_3_project_approved', irradiance_w_m2=800,
        normalisation_exponent=0.5)
    assert result.delta_t_norm_c == pytest.approx(20.0 * (1000/800)**0.5)


def test_overlapping_baseline_rejected():
    values, polygon, _ = _fixture()
    baseline = polygon_mask((20,20), polygon)
    result = measure_delta_t(values, polygon, baseline, measurement_state='radiometric_calibrated', min_baseline_pixels=5)
    assert result.measurement_quality == 'contaminated_baseline'
