from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import ColorInterp
from rasterio.transform import from_origin

from thermoai.annotation import render_tile_png
from thermoai.inference import (_open_asset_window_reader, _to_rgb_uint8, get_raster_display_profile, raster_window_to_rgb)
from thermoai.ingest import inspect_asset
from thermoai.tiling import make_tile_windows


def _write_two_band_thermal_alpha(path: Path) -> None:
    height, width = 16, 20
    thermal = np.linspace(1200, 9000, height * width, dtype=np.uint16).reshape(height, width)
    alpha = np.full((height, width), 255, dtype=np.uint8)
    alpha[:, :3] = 0
    with rasterio.open(
        path, "w", driver="GTiff", width=width, height=height, count=2,
        dtype="uint16", crs="EPSG:32643", transform=from_origin(100, 200, 0.1, 0.1),
    ) as dst:
        dst.write(thermal, 1)
        dst.write(alpha.astype(np.uint16), 2)
        dst.colorinterp = (ColorInterp.gray, ColorInterp.alpha)


def test_two_band_thermal_alpha_uses_dataset_mask_and_explicit_channel_first(tmp_path):
    path = tmp_path / "thermal_alpha.tif"
    _write_two_band_thermal_alpha(path)
    info = inspect_asset(path, calculate_hash=False)
    with _open_asset_window_reader(path, info) as (read_window, value_range):
        raw, valid = read_window(0, 0, 10, 10)
    assert raw.shape == (1, 10, 10)
    assert valid.shape == (1, 10, 10)
    assert not valid[0, 5, 0]  # Alpha band excludes the black/no-coverage border.
    assert valid[0, 5, 5]
    rgb = _to_rgb_uint8(raw, valid, value_range=value_range, channel_first=True)
    assert rgb.shape == (10, 10, 3)
    assert np.all(rgb[5, 0] == 0)
    assert np.any(rgb[5, 5] != 0)


def test_annotation_tile_uses_same_asset_wide_contrast_as_inference(tmp_path):
    path = tmp_path / "contrast.tif"
    height, width = 24, 24
    values = np.zeros((3, height, width), dtype=np.uint16)
    values[0] = np.arange(width, dtype=np.uint16)[None, :] * 250
    values[1] = np.arange(height, dtype=np.uint16)[:, None] * 200
    values[2] = 6000
    with rasterio.open(
        path, "w", driver="GTiff", width=width, height=height, count=3,
        dtype="uint16", crs="EPSG:32643", transform=from_origin(100, 200, 0.1, 0.1),
    ) as dst:
        dst.write(values)
    info = inspect_asset(path, calculate_hash=False)
    window = make_tile_windows(width, height, overlap_fraction=0.0, tile_width=12, tile_height=12)[0]
    with _open_asset_window_reader(path, info) as (read_window, value_range):
        raw, valid = read_window(window.x_off, window.y_off, window.width, window.height)
    inference_rgb = _to_rgb_uint8(raw, valid, value_range=value_range, channel_first=True)
    annotation_rgb = np.asarray(Image.open(__import__("io").BytesIO(render_tile_png(str(path), window))))
    assert np.array_equal(annotation_rgb, inference_rgb)


def test_asset_wide_display_profile_is_cached_by_file_identity(tmp_path):
    path = tmp_path / "profile.tif"
    _write_two_band_thermal_alpha(path)
    first = get_raster_display_profile(path)
    second = get_raster_display_profile(path)
    assert first == second
    assert first[0] == (1,)
    assert first[1] is not None


def test_palette_display_helper_respects_alpha_mask():
    indexes = np.array([[0, 1], [1, 0]], dtype=np.uint8)
    valid = np.array([[True, False], [True, True]], dtype=bool)
    palette = ((10, 20, 30), (200, 210, 220))

    rendered = raster_window_to_rgb(indexes, valid, None, palette, channel_first=False)

    assert rendered.shape == (2, 2, 3)
    assert rendered.dtype == np.uint8
    assert tuple(rendered[0, 0]) == (10, 20, 30)
    assert tuple(rendered[0, 1]) == (0, 0, 0)
    assert tuple(rendered[1, 0]) == (200, 210, 220)


def test_palette_raster_profile_loads_color_table_using_enum_name(tmp_path):
    path = tmp_path / "palette-profile.tif"
    values = np.zeros((8, 8), dtype=np.uint8)
    with rasterio.open(
        path, "w", driver="GTiff", width=8, height=8, count=1, dtype="uint8",
        crs="EPSG:32643", transform=from_origin(0, 8, 1, 1),
    ) as dataset:
        table = {index: (0, 255, 0, 255) for index in range(256)}
        table[0] = (255, 0, 0, 255)
        table[255] = (0, 0, 255, 255)
        dataset.write_colormap(1, table)
        dataset.write(values, 1)
    indexes, value_range, palette = get_raster_display_profile(path)
    assert indexes == (1,)
    assert value_range is None
    assert palette is not None
    assert palette[0] == (255, 0, 0)
    assert palette[255] == (0, 0, 255)


def test_palette_rendering_rejects_out_of_range_fractional_and_nonfinite_indexes():
    indexes = np.array([[-1.0, 0.0, 1.0, 2.0, 3.0, 1.5, np.nan]], dtype=np.float32)
    valid = np.ones(indexes.shape, dtype=bool)
    palette = ((10, 20, 30), (200, 210, 220), (30, 40, 50))

    rendered = raster_window_to_rgb(indexes, valid, None, palette, channel_first=False)

    assert tuple(rendered[0, 0]) == (0, 0, 0)
    assert tuple(rendered[0, 1]) == (10, 20, 30)
    assert tuple(rendered[0, 2]) == (200, 210, 220)
    assert tuple(rendered[0, 3]) == (30, 40, 50)
    assert tuple(rendered[0, 4]) == (0, 0, 0)
    assert tuple(rendered[0, 5]) == (0, 0, 0)
    assert tuple(rendered[0, 6]) == (0, 0, 0)


def test_raster_display_profile_cache_invalidates_when_content_changes_with_same_size_and_mtime(tmp_path):
    import os

    path = tmp_path / "same-stat-profile.tif"
    original = np.arange(32 * 32, dtype=np.uint16).reshape(32, 32)
    with rasterio.open(
        path, "w", driver="GTiff", width=32, height=32, count=1, dtype="uint16",
        crs="EPSG:32643", transform=from_origin(0, 32, 1, 1),
    ) as dataset:
        dataset.write(original, 1)

    first = get_raster_display_profile(path)
    before = path.stat()
    with rasterio.open(path, "r+") as dataset:
        dataset.write(original + np.uint16(5000), 1)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = path.stat()

    assert after.st_size == before.st_size
    assert after.st_mtime_ns == before.st_mtime_ns
    second = get_raster_display_profile(path)
    assert second[1] is not None and first[1] is not None
    assert second[1][0] > first[1][0]
    assert second[1][1] > first[1][1]


def test_raster_band_scale_and_offset_are_applied_for_display_inference(tmp_path):
    path = tmp_path / "scaled-multiband.tif"
    values = np.full((3, 16, 16), 100, dtype=np.uint16)
    with rasterio.open(
        path, "w", driver="GTiff", width=16, height=16, count=3, dtype="uint16",
        crs="EPSG:32643", transform=from_origin(0, 16, 1, 1),
    ) as dataset:
        dataset.write(values)
        dataset.scales = (0.1, 1.0, 2.0)
        dataset.offsets = (10.0, -5.0, 0.0)

    info = inspect_asset(path, calculate_hash=False)
    assert info.calibration_state == "raw_dn"  # Scale/offset metadata is not a sensor calibration proof.
    with _open_asset_window_reader(path, info) as (read_window, value_range):
        display_values, valid = read_window(0, 0, 16, 16)

    assert display_values.dtype == np.float32
    assert np.allclose(display_values[:, 0, 0], (20.0, 95.0, 200.0))
    assert valid.all()
    assert value_range is not None


def test_overflow_after_band_scale_offset_is_excluded_from_validity_mask(tmp_path):
    path = tmp_path / "scale-overflow.tif"
    values = np.full((8, 8), 65535, dtype=np.uint16)
    with rasterio.open(
        path, "w", driver="GTiff", width=8, height=8, count=1, dtype="uint16",
        crs="EPSG:32643", transform=from_origin(0, 8, 1, 1),
    ) as dataset:
        dataset.write(values, 1)
        dataset.scales = (1e38,)
        dataset.offsets = (0.0,)

    info = inspect_asset(path, calculate_hash=False)
    with _open_asset_window_reader(path, info) as (read_window, _value_range):
        display_values, valid = read_window(0, 0, 8, 8)

    assert not np.isfinite(display_values).any()
    assert not valid.any()
