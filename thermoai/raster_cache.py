"""Thread-local, bounded Rasterio dataset reuse for repeated map tile requests."""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import threading

_LOCAL = threading.local()
_MAX_OPEN_PER_THREAD = 4


def get_thread_raster(path: str | Path):
    """Return a thread-owned Rasterio dataset, reopening when its file changes.

    Rasterio/GDAL dataset handles are not shared across request threads. Each
    worker thread owns a small LRU so panning a map does not reopen the same
    GeoTIFF for every 256px tile request.
    """
    import rasterio

    source = Path(path).expanduser().resolve(strict=True)
    stat = source.stat()
    key = (str(source), stat.st_mtime_ns, stat.st_size)
    cache = getattr(_LOCAL, "datasets", None)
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
            try:
                old.close()
            except Exception:
                pass

    dataset = rasterio.open(source)
    cache[key] = dataset
    while len(cache) > _MAX_OPEN_PER_THREAD:
        _, evicted = cache.popitem(last=False)
        try:
            evicted.close()
        except Exception:
            pass
    return dataset


def close_thread_rasters() -> None:
    """Close every dataset owned by the current worker/request thread."""
    cache = getattr(_LOCAL, "datasets", None)
    if not cache:
        return
    while cache:
        _, dataset = cache.popitem(last=False)
        try:
            dataset.close()
        except Exception:
            pass
