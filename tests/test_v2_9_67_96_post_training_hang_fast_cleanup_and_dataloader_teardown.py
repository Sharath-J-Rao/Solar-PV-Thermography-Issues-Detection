"""Regression guards for v2.9.67.96 (cp0062) — Post-Training Hang Fix:
1. HR-96-FAST-CACHE-CLEANUP: SQLiteStore.list_retryable_job_dataset_refs inspects ONLY active/retryable jobs
   without SELECT * FROM jobs or multi-MB result_json decoding (<150ms even with bulky completed jobs).
2. HR-96-NONBLOCKING-DATALOADER-TEARDOWN: _teardown_trainer_dataloaders_nonblocking cleanly closes responsive loaders
   AND bounds hung DataLoader .close()/_shutdown_workers() + live hung worker subprocesses within timeout_seconds
   while marking _shutdown=True so subsequent gc.collect() does not block.
3. HR-96-SNAPSHOT-BEFORE-CLEANUP: Terminal update_training_snapshot() fires immediately after SQLite terminal job commit
   and strictly BEFORE DataLoader teardown and cleanup_virtual_dataset_cache() across completed, cancelled, and failed paths,
   preserving exact terminal messages and structured error dicts.
"""
from __future__ import annotations

import gc
import multiprocessing
import threading
import time
from pathlib import Path

from thermoai.store import SQLiteStore
from thermoai.training_job_runner import (
    _release_trainer_memory,
    _teardown_dataloader_nonblocking,
    _teardown_trainer_dataloaders_nonblocking,
)
from thermoai.training_worker_services import TrainingWorkerServices


def _sleep_forever_worker() -> None:
    time.sleep(30.0)


def test_list_retryable_job_dataset_refs_skips_completed_result_blobs_fast(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "fast_cleanup.sqlite3")
    pid = store.ensure_default_project()["id"]

    big_blob = {"detections": [{"id": f"d-{i}", "poly": [[0, 0], [10, 0], [10, 10], [0, 10]]} for i in range(250)]}
    for idx in range(80):
        jid = f"done-job-{idx:04d}"
        store.create_job(jid, pid, None, "inference", {"asset_path": f"/ortho_{idx}.tif"})
        store.update_job(jid, status="completed", phase="completed", message="ok", result=big_blob)

    store.create_job("train-finishing", pid, None, "training", {"prepared_dataset_dir": "/cache/virtual_merge_self"})
    store.create_job("train-queued-other", pid, None, "training", {"prepared_dataset_dir": "/cache/virtual_merge_keep"})
    store.update_job("train-queued-other", status="interrupted", phase="interrupted", progress={"virtual_dataset_dir": "/cache/virtual_merge_keep2"})

    t0 = time.perf_counter()
    refs = store.list_retryable_job_dataset_refs(pid, exclude_job_id="train-finishing")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert len(refs) == 1
    assert refs[0]["id"] == "train-queued-other"
    assert refs[0]["request"]["prepared_dataset_dir"] == "/cache/virtual_merge_keep"
    assert refs[0]["progress"]["virtual_dataset_dir"] == "/cache/virtual_merge_keep2"
    assert "result" not in refs[0]
    assert elapsed_ms < 150.0, f"Expected O(1) indexed query <150ms, took {elapsed_ms:.1f}ms"


def test_nonblocking_dataloader_teardown_bounds_hung_close_and_kills_stuck_worker() -> None:
    events: list[str] = []

    class _FastIter:
        _shutdown = False
        _workers: list = []

        def _shutdown_workers(self) -> None:
            self._shutdown = True
            events.append("iter_shutdown")

    class _FastLoader:
        def __init__(self) -> None:
            self._iterator = _FastIter()

        def close(self) -> None:
            events.append("loader_close")

    fast_loader = _FastLoader()
    fast_res = _teardown_dataloader_nonblocking(fast_loader, timeout_seconds=1.0)
    assert fast_res["closed"] is True and fast_res["timed_out"] is False and fast_res["killed_workers"] == 0
    assert "loader_close" in events and "iter_shutdown" in events
    assert fast_loader._iterator is None

    block_ev = threading.Event()
    ctx = multiprocessing.get_context("fork") if "fork" in multiprocessing.get_all_start_methods() else multiprocessing.get_context("spawn")
    stuck_proc = ctx.Process(target=_sleep_forever_worker, daemon=True)
    stuck_proc.start()
    assert stuck_proc.is_alive()

    class _HungIter:
        def __init__(self, proc) -> None:
            self._shutdown = False
            self._workers = [proc]

        def _shutdown_workers(self) -> None:
            block_ev.wait(15.0)

        def __del__(self) -> None:
            if not self._shutdown:
                self._shutdown_workers()

    class _HungLoader:
        def __init__(self, proc) -> None:
            self.iterator = _HungIter(proc)
            self._iterator = self.iterator

        def close(self) -> None:
            block_ev.wait(15.0)

    class _DummyTrainer:
        def __init__(self, ldr) -> None:
            self.train_loader = ldr
            self.test_loader = ldr

    class _DummyModel:
        def __init__(self, tr) -> None:
            self.trainer = tr

    class _DummyAdapter:
        def __init__(self, mdl) -> None:
            self.model = mdl

    hung_loader = _HungLoader(stuck_proc)
    hung_iter_ref = hung_loader.iterator
    trainer = _DummyTrainer(hung_loader)
    adapter = _DummyAdapter(_DummyModel(trainer))

    t0 = time.perf_counter()
    res = _teardown_trainer_dataloaders_nonblocking(trainer, timeout_seconds=0.15)
    gc.collect(0)  # Check new iterator destructors without timing unrelated old objects from the full suite.
    _release_trainer_memory(adapter, timeout_seconds=0.10)
    elapsed = time.perf_counter() - t0
    block_ev.set()

    assert elapsed < 1.2, f"Non-blocking DataLoader teardown hung for {elapsed:.2f}s"
    assert res["timed_out"] is True
    assert res["killed_workers"] == 1
    assert hung_iter_ref._shutdown is True
    assert not stuck_proc.is_alive()
    assert trainer.train_loader is None and trainer.test_loader is None


def test_snapshot_completion_precedes_cleanup_and_preserves_terminal_message_and_error_dict(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    tjr_src = (root / "thermoai/training_job_runner.py").read_text(encoding="utf-8")

    assert 'hasattr(store, "list_retryable_job_dataset_refs")' in tjr_src

    idx_commit = tjr_src.index('store.update_job(training_job_id, status="completed"')
    idx_snap_done = tjr_src.index('status="completed", message="Training completed."', idx_commit)
    idx_dl_done = tjr_src.index("_teardown_trainer_dataloaders_nonblocking(trainer)", idx_snap_done)
    idx_clean_done = tjr_src.index("cache_cleanup = cleanup_virtual_dataset_cache()", idx_dl_done)
    assert idx_commit < idx_snap_done < idx_dl_done < idx_clean_done

    idx_cancel_fn = tjr_src.index("def _handle_training_cancellation_stage(")
    idx_cancel_commit = tjr_src.index('store.update_job(training_job_id, status="cancelled"', idx_cancel_fn)
    idx_cancel_snap = tjr_src.index('status="cancelled", message="Training stopped at a safe batch/epoch boundary."', idx_cancel_commit)
    idx_cancel_clean = tjr_src.index("cache_cleanup = cleanup_cache_fn()", idx_cancel_snap)
    assert idx_cancel_commit < idx_cancel_snap < idx_cancel_clean

    idx_fail_commit = tjr_src.index('store.update_job(training_job_id, status="failed"')
    idx_fail_snap = tjr_src.index('status="failed", message="Training failed."', idx_fail_commit)
    idx_fail_clean = tjr_src.index("cache_cleanup = cleanup_virtual_dataset_cache()", idx_fail_snap)
    assert idx_fail_commit < idx_fail_snap < idx_fail_clean

    store = SQLiteStore(tmp_path / "tws.sqlite3")
    pid = store.ensure_default_project()["id"]
    rid = store.create_run(pid, "training", {})
    store.create_job("job-tws-1", pid, rid, "training", {})

    class _Ctx:
        job_id = "job-tws-1"
        run_id = rid

    svc = TrainingWorkerServices(context=_Ctx(), app_home=tmp_path, store=store, settings=None)
    svc.update_training_snapshot(status="completed", run_name="Run_Clean")
    svc.update_training_snapshot(status="completed", run_name="Run_Clean", cache_cleanup={"enabled": True, "cleared": True})
    st = store.get_job_status("job-tws-1")
    assert st["status"] == "completed"
    assert st["message"] == "Training completed."
    assert st["progress"]["cache_cleanup"] == {"enabled": True, "cleared": True}

    rid2 = store.create_run(pid, "training", {})
    store.create_job("job-tws-2", pid, rid2, "training", {})

    class _Ctx2:
        job_id = "job-tws-2"
        run_id = rid2

    svc2 = TrainingWorkerServices(context=_Ctx2(), app_home=tmp_path, store=store, settings=None)
    svc2.update_training_snapshot(status="failed", error="RuntimeError: boom")
    st_fail = store.get_job_status("job-tws-2")
    assert st_fail["status"] == "failed"
    assert isinstance(st_fail["error"], dict) and "boom" in st_fail["error"]["message"]
