"""Regression guards for v2.9.68.7 (cp0090) — HR-90 Training Cancellation Unstuck.

Verifies end-to-end with REAL subprocesses and REAL callbacks:
1. TrainingCancelled(BaseException) immediately aborts an in-progress training batch loop
   at the very next batch boundary without executing remaining batches, validation(), or
   final_eval() — even when the trainer wraps the loop in ``except Exception:``.
2. supervise_training_process_until_exit() enforces a bounded grace window on a REAL hung
   child subprocess that ignores the .cancel file, force-terminating the child process tree
   so the API supervisor thread NEVER blocks forever or leaks training_run_lock.
3. supervise_training_process_until_exit() exits immediately without force-kill when a child
   process honors the .cancel file cooperatively.
4. JobLifecycleService.cancel() immediately transitions an orphaned training job whose
   recorded worker_pid/worker_identity is already dead to status='cancelled' and cleans
   up stale .pause/.cancel markers.
5. api.py, training_job_runner.py, training_worker_service.py, run_training_worker.py,
   yolo26_obb.py, and index.html all wire the complete non-blocking cancellation contract.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from thermoai.job_lifecycle import JobLifecycleService
from thermoai.store import process_identity_for_pid
from thermoai.training_control import (
    TrainingCancelled,
    is_training_cancel_requested,
    supervise_training_process_until_exit,
    wait_if_training_paused,
)


def test_hr90_training_cancelled_breaks_batch_loop_immediately_past_except_exception(tmp_path: Path) -> None:
    cancel_file = tmp_path / "job.cancel"
    pause_file = tmp_path / "job.pause"

    class _FakeTrainer:
        stop = False

    trainer = _FakeTrainer()
    batches_executed = 0
    val_executed = False
    final_eval_executed = False

    # Simulate Ultralytics BaseTrainer._do_train() where an internal `except Exception:` exists
    # and self.stop is NOT checked inside the inner batch loop!
    raised_cancel = False
    try:
        try:
            for batch_i in range(50):
                if batch_i == 2:
                    cancel_file.write_text("cancel", encoding="utf-8")
                wait_if_training_paused(
                    trainer,
                    pause_file=pause_file,
                    cancel_file=cancel_file,
                    raise_on_cancel=True,
                )
                batches_executed += 1
            # Simulate Ultralytics post-epoch validate() and final_eval()
            val_executed = True
            final_eval_executed = True
        except Exception:
            # Must NOT swallow TrainingCancelled!
            raise AssertionError("TrainingCancelled was wrongly caught by except Exception:")
    except TrainingCancelled:
        raised_cancel = True

    assert raised_cancel is True
    assert trainer.stop is True
    assert batches_executed == 2  # Stopped immediately before batch 2, NOT after 50!
    assert val_executed is False
    assert final_eval_executed is False


def test_hr90_supervisor_watchdog_terminates_hung_cancelled_worker_process(tmp_path: Path) -> None:
    cancel_file = tmp_path / "stuck.cancel"
    # Spawn a real isolated child process that sleeps forever (simulating a hung CUDA/DataLoader worker)
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=(os.name != "nt"),
    )
    try:
        wid = process_identity_for_pid(proc.pid)
        cancel_file.write_text("cancel-now", encoding="utf-8")
        t0 = time.monotonic()
        res = supervise_training_process_until_exit(
            proc,
            worker_identity=wid,
            cancel_file=cancel_file,
            job_id="stuck-job-1",
            cancel_grace_seconds=0.4,
            poll_interval=0.05,
        )
        elapsed = time.monotonic() - t0
        assert res["cancel_detected"] is True
        assert res["forced_termination"] is True
        assert proc.poll() is not None
        assert elapsed < 8.0, f"Watchdog took too long ({elapsed:.2f}s) to reap hung worker!"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2.0)


def test_hr90_supervisor_allows_cooperative_exit_without_force_kill(tmp_path: Path) -> None:
    cancel_file = tmp_path / "coop.cancel"
    script = (
        "import pathlib, time; p = pathlib.Path(r'" + str(cancel_file) + "'); "
        "deadline = time.monotonic() + 10.0\n"
        "while time.monotonic() < deadline:\n"
        "    if p.is_file(): break\n"
        "    time.sleep(0.05)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=(os.name != "nt"),
    )
    try:
        wid = process_identity_for_pid(proc.pid)
        cancel_file.write_text("cancel-now", encoding="utf-8")
        res = supervise_training_process_until_exit(
            proc,
            worker_identity=wid,
            cancel_file=cancel_file,
            job_id="coop-job-1",
            cancel_grace_seconds=5.0,
            poll_interval=0.05,
        )
        assert res["exit_code"] == 0
        assert res["forced_termination"] is False
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2.0)


def test_hr90_job_lifecycle_cancel_recovers_dead_orphan_training_worker_and_clears_pause(tmp_path: Path) -> None:
    class _MemStore:
        def __init__(self, item: dict) -> None:
            self.item = item
            self.updates: list[dict] = []

        def get_job_status(self, _jid: str) -> dict:
            return self.item

        def update_job(self, _jid: str, **kw) -> None:
            self.updates.append(kw)
            self.item.update({k: v for k, v in kw.items() if k in {"status", "phase", "message", "progress", "error"}})

    # Spawn and immediately finish a child process so its PID is guaranteed dead (stale identity)
    dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
    dead_pid = dead_proc.pid
    dead_proc.wait(timeout=5.0)

    worker_dir = tmp_path / "cache" / "training_workers"
    worker_dir.mkdir(parents=True, exist_ok=True)
    pause_marker = worker_dir / "orphan-train-1.pause"
    pause_marker.write_text("paused", encoding="utf-8")

    store = _MemStore({
        "job_id": "orphan-train-1",
        "kind": "training",
        "status": "running",
        "phase": "cancelling",
        "progress": {
            "worker_pid": dead_pid,
            "worker_identity": "stale-dead-identity-0000",
        },
    })
    svc = JobLifecycleService(store=store, app_home=tmp_path)
    out = svc.cancel("orphan-train-1")
    assert out["status"] == "cancelled"
    assert store.item["status"] == "cancelled"
    assert store.item["phase"] == "cancelled"
    assert not pause_marker.exists()
    assert not (worker_dir / "orphan-train-1.cancel").exists()


def test_hr90_wiring_across_api_runner_worker_yolo_and_ui() -> None:
    repo = Path(__file__).resolve().parents[1]
    assert "supervise_training_process_until_exit(" in (repo / "thermoai" / "api.py").read_text(encoding="utf-8")
    tjr_src = (repo / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    assert "except TrainingCancelled:" in tjr_src
    assert "_abort_if_cancelled(" in tjr_src
    assert "_finalize_early_cancellation()" in tjr_src
    yolo_src = (repo / "thermoai" / "yolo26_obb.py").read_text(encoding="utf-8")
    assert "raise TrainingCancelled(" in yolo_src
    assert 'callbacks.append(("on_val_batch_start", request_safe_stop))' in yolo_src
    assert "raise_on_cancel=True" in yolo_src
    tws_src = (repo / "thermoai" / "training_worker_service.py").read_text(encoding="utf-8")
    assert "isinstance(exc, TrainingCancelled)" in tws_src
    rtw_src = (repo / "run_training_worker.py").read_text(encoding="utf-8")
    assert "os._exit(int(rc))" in rtw_src
    html_src = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert '["queued", "preparing", "running", "paused", "cancelling"]' in html_src
    assert ('String(jobStatus).toLowerCase() === "cancelling" ? "Force Stop" : "Cancel"' in html_src or "Cancelling… (Retry)" in html_src)
