import json
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import ColorInterp
from rasterio.transform import from_origin

from thermoai.negative_samples import NegativeSampleStore


def test_clipped_geotiff_negative_is_saved_as_normalized_rgb_png(tmp_path):
    path = tmp_path / "thermal_alpha.tif"
    thermal = np.linspace(1000, 9000, 64 * 64, dtype=np.uint16).reshape(64, 64)
    alpha = np.full((64, 64), 255, dtype=np.uint16)
    alpha[:, :4] = 0
    with rasterio.open(
        path, "w", driver="GTiff", width=64, height=64, count=2, dtype="uint16",
        crs="EPSG:32643", transform=from_origin(500, 1000, 0.1, 0.1),
    ) as ds:
        ds.write(thermal, 1)
        ds.write(alpha, 2)
        ds.colorinterp = (ColorInterp.gray, ColorInterp.alpha)

    store = NegativeSampleStore(tmp_path / "negative_samples.json")
    result = store.clip_region(str(path), 4, 4, 48, 48, "normal_pv")
    assert result["saved_count"] == 1
    saved = Path(result["saved_images"][0]["path"])
    assert saved.suffix == ".png"
    with Image.open(saved) as image:
        assert image.mode == "RGB"
        pixels = np.asarray(image)
        assert pixels.shape == (48, 48, 3)
        assert np.any(pixels != 0)
    assert result["saved_images"][0]["normalization"] == "shared_asset_percentile_rgb_uint8"
    assert result["saved_images"][0]["source_crs"] == "EPSG:32643"
    manifest = json.loads((tmp_path / "clipped_samples.json").read_text(encoding="utf-8"))
    assert manifest["clips"][0]["source_normalization"] == "shared_asset_percentile_rgb_uint8"
    assert all(Path(item["path"]).suffix == ".png" for item in store.collect_images())
