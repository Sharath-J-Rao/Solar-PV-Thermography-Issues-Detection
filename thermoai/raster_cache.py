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
        self._local = threading.local()
        self._pid = os.getpid()

    @contextmanager
    def borrow(self, path):
        """Execute borrow on ``RasterCacheLifecycle``."""
        with self._condition:
            if self._closing or self._pid != os.getpid():
                raise RuntimeError("Raster cache is unavailable during shutdown")
            self._active += 1
        try:
            # Register the cache before opening so failed opens remain tracked.
            with self._condition:
                if not hasattr(self._local, "datasets"):
                    self._local.datasets = OrderedDict()
                    self._local.pid = self._pid
                cache = self._local.datasets
                self._caches[id(cache)] = cache
            dataset = get_thread_raster(path, _local=self._local)
            yield dataset
        except Exception:
            # Release failed readers before decrementing active admission.
            close_thread_rasters(_local=self._local)
            raise
        finally:
            with self._condition:
                self._active -= 1
                self._condition.notify_all()

    def close(self):
        """Execute close on ``RasterCacheLifecycle``."""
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


def get_thread_raster(path: str | Path, *, _local=_LOCAL):
    """Return a thread-owned Rasterio dataset, reopening when its file changes.

    Rasterio/GDAL dataset handles are not shared across request threads. Each
    worker thread owns a small LRU so panning a map does not reopen the same
    GeoTIFF for every 256px tile request.
    """
    import rasterio

    source = Path(path).expanduser().resolve(strict=True)
    stat = source.stat()
    key = (str(source), stat.st_dev, stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size)
    cache = getattr(_local, "datasets", None)
    # Never reuse a GDAL handle inherited from a different process.
    if getattr(_local, "pid", None) != os.getpid():
        cache = None
        _local.pid = os.getpid()
    if cache is None:
        cache = OrderedDict()
        _local.datasets = cache

    dataset = cache.pop(key, None)
    if dataset is not None and not dataset.closed:
        cache[key] = dataset
        return dataset

    # Close stale entries for the same path before opening the new file version.
    for old_key in list(cache):
        if old_key[0] == str(source):
            old = cache.pop(old_key)
            _close_dataset(old)

    from .inference import _fast_gdal_env, _safe_rasterio_open
    with _fast_gdal_env(rasterio):
        dataset = _safe_rasterio_open(rasterio, source)
    cache[key] = dataset
    while len(cache) > _MAX_OPEN_PER_THREAD:
        _, evicted = cache.popitem(last=False)
        _close_dataset(evicted)
    return dataset


def close_thread_rasters(*, _local=_LOCAL) -> None:
    """Close every dataset owned by the current worker/request thread."""
    # A child process must not explicitly close its parent's GDAL handles.
    if getattr(_local, "pid", None) != os.getpid():
        return
    cache = getattr(_local, "datasets", None)
    if not cache:
        return
    while cache:
        _, dataset = cache.popitem(last=False)
        _close_dataset(dataset)
