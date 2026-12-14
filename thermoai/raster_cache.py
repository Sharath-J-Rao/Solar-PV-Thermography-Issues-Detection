"""Thread-local, bounded Rasterio dataset reuse for repeated map tile requests."""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import threading
import os
import logging

_LOCAL = threading.local()
_MAX_OPEN_PER_THREAD = 4


def _close_dataset(dataset) -> None:
    """Release a cached handle consistently and record unexpected close failures."""
    try:
        dataset.close()
    except Exception:
        logging.getLogger(__name__).warning("Could not close cached raster", exc_info=True)


def get_thread_raster(path: str | Path):
    """Return a thread-owned Rasterio dataset, reopening when its file changes.

    Rasterio/GDAL dataset handles are not shared across request threads. Each
    worker thread owns a small LRU so panning a map does not reopen the same
    GeoTIFF for every 256px tile request.
    """
    import rasterio

    source = Path(path).expanduser().resolve(strict=True)
    stat = source.stat()
    key = (str(source), stat.st_dev, stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size)
    cache = getattr(_LOCAL, "datasets", None)
    # Never reuse a GDAL handle inherited from a different process.
    if getattr(_LOCAL, "pid", None) != os.getpid():
        cache = None
        _LOCAL.pid = os.getpid()
    if cache is None:
        cache = OrderedDict()
        _LOCAL.datasets = cache

    dataset = cache.pop(key, None)
    if dataset is not None and not dataset.closed:
        cache[key] = dataset
        return dataset

    # Close stale entries for the same path before opening the new file version.
    for old_key in list(cache):
        if old_key[0] == str(source):
            old = cache.pop(old_key)
            _close_dataset(old)

    dataset = rasterio.open(source)
    cache[key] = dataset
    while len(cache) > _MAX_OPEN_PER_THREAD:
        _, evicted = cache.popitem(last=False)
        _close_dataset(evicted)
    return dataset


def close_thread_rasters() -> None:
    """Close every dataset owned by the current worker/request thread."""
    # A child process must not explicitly close its parent's GDAL handles.
    if getattr(_LOCAL, "pid", None) != os.getpid():
        return
    cache = getattr(_LOCAL, "datasets", None)
    if not cache:
        return
    while cache:
        _, dataset = cache.popitem(last=False)
        _close_dataset(dataset)
