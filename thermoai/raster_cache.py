"""Thread-local, bounded Rasterio dataset reuse for repeated map tile requests."""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import threading
import os
import logging
from contextlib import contextmanager

_LOCAL = threading.local()
_MAX_OPEN_PER_THREAD = 4


class RasterCacheLifecycle:
    """Application-owned admission and cleanup for idle thread-local caches."""

    def __init__(self):
        self._condition = threading.Condition()
        self._active = 0
        self._closing = False
        self._caches = {}
        self._pid = os.getpid()

    @contextmanager
    def borrow(self, path):
        with self._condition:
            if self._closing or self._pid != os.getpid():
                raise RuntimeError("Raster cache is unavailable during shutdown")
            self._active += 1
        try:
            dataset = get_thread_raster(path)
            with self._condition:
                cache = _LOCAL.datasets
                self._caches[id(cache)] = cache
            yield dataset
        except Exception:
            # Release failed readers before decrementing active admission.
            close_thread_rasters()
            raise
        finally:
            with self._condition:
                self._active -= 1
                self._condition.notify_all()

    def close(self):
        if self._pid != os.getpid():
            return
        with self._condition:
            self._closing = True
            while self._active:
                self._condition.wait()
            for cache in self._caches.values():
                while cache:
                    _, dataset = cache.popitem(last=False)
                    _close_dataset(dataset)
            self._caches.clear()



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
