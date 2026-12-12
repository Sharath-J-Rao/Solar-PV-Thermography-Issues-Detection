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
