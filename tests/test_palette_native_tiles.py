from __future__ import annotations

from io import BytesIO
from pathlib import Path

import numpy as np
import rasterio
from fastapi.testclient import TestClient
from PIL import Image
from rasterio.enums import ColorInterp
from rasterio.transform import from_origin

from thermoai.api import create_app


def test_native_palette_tiles_do_not_interpolate_palette_indices(tmp_path: Path):
    app = create_app(tmp_path / "palette-tiles.sqlite3")
    raster_path = tmp_path / "two-colour-palette.tif"
    values = np.zeros((512, 512), dtype=np.uint8)
    values[:, 256:] = 255
    with rasterio.open(
        raster_path, "w", driver="GTiff", width=512, height=512, count=1,
        dtype="uint8", crs="EPSG:32643", transform=from_origin(500000, 1500000, 0.1, 0.1),
    ) as dataset:
        color_table = {index: (0, 255, 0, 255) for index in range(256)}
        color_table[0] = (255, 0, 0, 255)
        color_table[255] = (0, 0, 255, 255)
        # Write the color table before the pixels so GDAL marks the band as
        # palette-indexed from dataset creation rather than changing its
        # photometric interpretation after data writing has started.
        dataset.write_colormap(1, color_table)
        dataset.write(values, 1)

    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "ortho_only", {})
    asset_id = store.register_asset(
        project["id"], {"asset_path": str(raster_path), "source_type": "orthomosaic"}
    )
    store.link_run_asset(run_id, asset_id, "inference_input")

    with TestClient(app) as client:
        response = client.get(f"/api/v1/runs/{run_id}/tiles/{asset_id}/0/0/0.png")

    assert response.status_code == 200, response.text
    with Image.open(BytesIO(response.content)) as tile:
        rgb = np.asarray(tile.convert("RGB"))
    unique = {tuple(int(v) for v in color) for color in np.unique(rgb.reshape(-1, 3), axis=0)}
    assert unique == {(255, 0, 0), (0, 0, 255)}


def test_native_pixel_coordinate_lookup_is_run_scoped_and_crs_aware(tmp_path: Path):
    """A run-linked pixel resolves to its raster's own CRS and WGS84."""
    app = create_app(tmp_path / "coordinate-tiles.sqlite3")
    raster_path = tmp_path / "coordinates.tif"
    with rasterio.open(
        raster_path, "w", driver="GTiff", width=32, height=32,
        count=1, dtype="uint8", crs="EPSG:32643",
        transform=from_origin(500000, 1500000, 0.1, 0.1),
    ) as dataset:
        dataset.write(np.full((32, 32), 127, dtype=np.uint8), 1)
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "ortho_only", {})
    asset_id = store.register_asset(
        project["id"], {"asset_path": str(raster_path), "source_type": "orthomosaic"}
    )
    store.link_run_asset(run_id, asset_id, "inference_input")
    prefix = f"/api/v1/runs/{run_id}/tiles/{asset_id}/coordinates"
    with TestClient(app) as client:
        response = client.get(prefix, params={"pixel_x": 5, "pixel_y": 10})
        assert response.status_code == 200, response.text
        location = response.json()
        assert location["crs"] == "EPSG:32643"
        assert location["native_x"] == 500000.5
        assert location["native_y"] == 1499999.0
        assert -180 <= location["longitude"] <= 180
        assert -90 <= location["latitude"] <= 90
        assert client.get(prefix, params={"pixel_x": 32, "pixel_y": 0}).status_code == 422
        assert client.get(prefix, params={"pixel_x": "nan", "pixel_y": 1}).status_code == 422
        assert client.get(
            f"/api/v1/runs/{run_id}/tiles/nonexistent/coordinates",
            params={"pixel_x": 1, "pixel_y": 1},
        ).status_code == 404
