"""Tests for Negative Samples native-pixel tile streaming and preview metadata."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image

from thermoai.negative_samples import preview_negative_source, render_negative_raster_tile


def test_negative_preview_and_native_tile_rendering(tmp_path: Path) -> None:
    import rasterio
    from rasterio.transform import from_origin

    tif_path = tmp_path / "site_ortho.tif"
    data = np.full((3, 512, 512), 110, dtype=np.uint8)
    data[0, 100:200, 100:200] = 220
    transform = from_origin(500000.0, 4000000.0, 0.05, 0.05)
    with rasterio.open(
        tif_path, "w", driver="GTiff", height=512, width=512, count=3,
        dtype="uint8", crs="EPSG:32643", transform=transform,
    ) as ds:
        ds.write(data)

    preview = preview_negative_source(str(tif_path))
    assert preview["width"] == 512
    assert preview["height"] == 512
    assert preview["max_zoom"] == 1
    assert preview["tile_size"] == 256

    tile_bytes = render_negative_raster_tile(str(tif_path), z=1, x=0, y=0)
    with Image.open(BytesIO(tile_bytes)) as img:
        assert img.size == (256, 256)
        assert img.mode == "RGBA"
