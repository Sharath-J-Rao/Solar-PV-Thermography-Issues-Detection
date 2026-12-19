from __future__ import annotations

from pathlib import Path

import pytest
import rasterio
from rasterio.transform import from_origin

from thermoai.cog import COGError, create_cloud_optimized_geotiff


def _small_geotiff(path: Path) -> Path:
    import numpy as np

    with rasterio.open(
        path, "w", driver="GTiff", width=32, height=32, count=1, dtype="uint16",
        crs="EPSG:32643", transform=from_origin(500000, 1500000, 1, 1),
    ) as dataset:
        dataset.write(np.arange(1024, dtype=np.uint16).reshape(32, 32), 1)
    return path


def test_cog_rejects_symlink_source_before_resolving_it(tmp_path: Path):
    source = _small_geotiff(tmp_path / "source.tif")
    alias = tmp_path / "alias.tif"
    try:
        alias.symlink_to(source)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable in this environment")
    with pytest.raises(COGError, match="regular, non-symlink|path is not safe"):
        create_cloud_optimized_geotiff(alias, tmp_path / "converted.tif")


def test_cog_rejects_symlink_destination_parent(tmp_path: Path):
    source = _small_geotiff(tmp_path / "source.tif")
    real_dir = tmp_path / "real-output"
    real_dir.mkdir()
    alias_dir = tmp_path / "output-link"
    try:
        alias_dir.symlink_to(real_dir, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable in this environment")
    with pytest.raises(COGError, match="destination directory is not safe|COG source/destination path is not safe"):
        create_cloud_optimized_geotiff(source, alias_dir / "converted.tif")


@pytest.mark.parametrize("blocksize", [512.5, True, "512"])
def test_cog_rejects_non_integer_blocksize(tmp_path: Path, blocksize):
    source = _small_geotiff(tmp_path / "source.tif")
    with pytest.raises(COGError, match="blocksize must be an integer"):
        create_cloud_optimized_geotiff(source, tmp_path / "converted.tif", blocksize=blocksize)


def test_cog_rejects_dangling_symlink_destination(tmp_path: Path):
    source = _small_geotiff(tmp_path / "source.tif")
    destination = tmp_path / "dangling-output.tif"
    try:
        destination.symlink_to(tmp_path / "does-not-exist.tif")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable in this environment")
    with pytest.raises(COGError, match="destination directory is not safe|destination must be absent"):
        create_cloud_optimized_geotiff(source, destination)


def test_cog_successfully_publishes_validated_geotiff(tmp_path: Path):
    source = _small_geotiff(tmp_path / "source.tif")
    with rasterio.Env() as environment:
        if "COG" not in environment.drivers():
            pytest.skip("GDAL COG driver is unavailable")
    destination = tmp_path / "converted.tif"
    result = create_cloud_optimized_geotiff(source, destination)
    assert result == destination
    assert result.is_file()
    with rasterio.open(result) as dataset:
        assert (dataset.width, dataset.height, dataset.count) == (32, 32, 1)
        assert dataset.crs.to_string() == "EPSG:32643"
