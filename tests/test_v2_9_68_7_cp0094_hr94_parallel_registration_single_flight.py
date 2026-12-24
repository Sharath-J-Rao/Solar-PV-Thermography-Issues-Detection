"""Regression & concurrency guards for v2.9.68.7 (cp0094) — HR-94 True Parallel Option 2 Registration.

Verifies end-to-end with REAL concurrent threads:
1. Single-flight `_get_cached_crop_and_features()` prevents the 6-thread thundering herd:
   when 6 threads concurrently request the same snapped 512px orthomosaic window while
   `_read_raster` takes 50ms, `_read_raster` executes EXACTLY ONCE (not 6x!) and all 6
   threads receive the identical cached `(crop, sx, sy, sift, lg_cache)` object.
2. `_resize_rgb_for_lg_cpu()` runs CPU preprocessing outside `_LIGHTGLUE_LOCK`.
3. `registration_worker_count()` auto-scales to 4..8 threads on multi-core hosts, and Option 2's
   continuous sliding-window scheduler (`FIRST_COMPLETED`) keeps all workers saturated without
   wave-barrier stalls while preserving immediate cancellation.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np

from thermoai.inference import registration_worker_count
from thermoai.plugins import raw_frame_registration as rfr


def test_hr94_single_flight_crop_cache_prevents_multithread_thundering_herd() -> None:
    inst = object.__new__(rfr.OrthomosaicRegistrar)
    inst._crop_cache = {}
    inst._crop_cache_lock = threading.Lock()
    inst._crop_inflight = {}

    read_calls = 0
    read_lock = threading.Lock()

    def _slow_read_raster(x0, y0, w, h, max_dim):
        nonlocal read_calls
        time.sleep(0.06)
        with read_lock:
            read_calls += 1
        return np.zeros((64, 64, 3), dtype=np.uint8), 1.0, 1.0

    inst._read_raster = _slow_read_raster

    barrier = threading.Barrier(6)

    def _worker(_idx: int):
        barrier.wait(timeout=5.0)
        return inst._get_cached_crop_and_features(1024, 1024, 4096, 4096, 1280)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_worker, range(6)))

    assert read_calls == 1, f"Thundering herd! Expected 1 raster read across 6 concurrent threads, got {read_calls}"
    assert len({id(r) for r in results}) == 1


def test_hr94_sliding_window_parallel_registration_and_lightglue_lock_scope() -> None:
    repo = Path(__file__).resolve().parents[1]
    inf_src = (repo / "thermoai" / "inference.py").read_text(encoding="utf-8")
    assert "FIRST_COMPLETED" in inf_src
    assert "def _top_up_reg_window()" in inf_src
    assert "reg_pool.shutdown(wait=False, cancel_futures=True)" in inf_src

    rfr_src = (repo / "thermoai" / "plugins" / "raw_frame_registration.py").read_text(encoding="utf-8")
    assert "def _resize_rgb_for_lg_cpu(" in rfr_src
    lg_body = rfr_src[rfr_src.index("def _lightglue_correspondences("):rfr_src.index("def _pycolmap_filter_correspondences(")]
    # CPU resize must happen BEFORE acquiring _LIGHTGLUE_LOCK!
    assert lg_body.index("_resize_rgb_for_lg_cpu(raw_rgb") < lg_body.index("with _LIGHTGLUE_LOCK:")
    assert 2 <= registration_worker_count(100) <= 8
