from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

import numpy as np
import pytest

rasterio = pytest.importorskip("rasterio")
from rasterio.transform import from_origin

from thermoai.raster_cache import close_thread_rasters, get_thread_raster


def _make_raster(path: Path, value: int = 10) -> None:
    with rasterio.open(
        path, "w", driver="GTiff", width=32, height=32, count=3,
        dtype="uint8", transform=from_origin(0, 32, 1, 1),
    ) as ds:
        ds.write(np.full((3, 32, 32), value, dtype=np.uint8))


def test_thread_raster_reuses_handle_in_same_thread(tmp_path):
    path = tmp_path / "map.tif"
    _make_raster(path)
    try:
        first = get_thread_raster(path)
        second = get_thread_raster(path)
        assert first is second
        assert not first.closed
    finally:
        close_thread_rasters()


def test_thread_raster_handles_are_not_shared_between_threads(tmp_path):
    path = tmp_path / "map.tif"
    _make_raster(path)
    barrier = threading.Barrier(2)
    identities = []

    def open_in_thread():
        dataset = get_thread_raster(path)
        identities.append(id(dataset))
        barrier.wait(timeout=5)
        close_thread_rasters()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: open_in_thread(), range(2)))
    assert len(set(identities)) == 2


def test_thread_raster_reopens_when_file_identity_changes(tmp_path):
    path = tmp_path / "map.tif"
    _make_raster(path, 10)
    try:
        first = get_thread_raster(path)
        first_value = int(first.read(1)[0, 0])
        first.close()
        _make_raster(path, 25)
        second = get_thread_raster(path)
        assert second is not first
        assert int(second.read(1)[0, 0]) == 25
        assert first_value == 10
    finally:
        close_thread_rasters()
