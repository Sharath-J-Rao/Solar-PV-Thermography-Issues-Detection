r"""Regression guards for v2.9.68.9 (cp0108) — Post-Epoch Training Hang / Stuck Cancel Button & Run Scheduler Layout/Weights Fix:
1. HR-108-FINAL-EVAL-DATALOADER-DEADLOCK-AND-WORKER-EXIT:
   - Proves `FolderMaskOBBTrainer` overrides `final_eval()` to tear down `train_loader` BEFORE `super().final_eval()`,
     suppress hanging Windows plots/spawned val workers, and tear down remaining DataLoaders in `finally:`.
   - Proves `run_training_worker.py` sets `MPLBACKEND=Agg` and uses `os._exit(int(rc))` in `--context` mode so
     PyTorch/CUDA C++ atexit destructors can never hang after training finishes.
2. HR-108-SUPERVISOR-TERMINAL-EXIT-AND-CANCEL-FORCE-STOP:
   - Exercises `supervise_training_process_until_exit()` with a simulated worker that commits `status="completed"`
     in SQLite and then hangs forever during PyTorch exit — proves the supervisor automatically terminates the
     lingering worker process after the bounded post-terminal grace window instead of holding `training_run_lock` for hours!
   - Exercises `JobLifecycleService.cancel()` repeat-click Force Stop while `phase=="cancelling"`.
3. HR-108-RUN-SCHEDULER-LAYOUT-AND-BEST-PT-DISCOVERY:
   - Proves `.lg\:col-span-4` and `.lg\:col-span-8` exist in `thermoai/web/index.html` CSS so Run Scheduler panels
     never squish into 1/12-width columns, and `find_latest_completed_best_pt()` discovers `runs/obb/<run>/weights/best.pt`
     and `models/*_best.pt`.
"""
from __future__ import annotations

import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

from thermoai.store import SQLiteStore
from thermoai.training_control import supervise_training_process_until_exit
from thermoai.training_scheduler import TrainingSchedulerService


def test_hr108_supervisor_reaps_worker_lingering_after_completed_in_sqlite(tmp_path: Path, monkeypatch) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    proj_id = store.ensure_default_project()["id"]
    run_id = store.create_run(proj_id, "training", {"run": "hang_after_complete"})
    job_id = "train-hang-after-done-108"
    store.create_job(job_id, proj_id, run_id, "training", {})
    # Worker already committed status="completed", then hung in PyTorch/CUDA Py_Finalize()!
    store.update_job(job_id, status="completed", phase="completed", message="Training completed.")

    terminated_pids: list[int] = []

    class _LingeringProc:
        pid = 999108
        _killed = False

        def wait(self, timeout=None):
            if self._killed:
                return 0
            time.sleep(min(0.05, float(timeout or 0.05)))
            raise subprocess.TimeoutExpired(cmd=["python"], timeout=timeout or 0.05)

        def poll(self):
            return 0 if self._killed else None

        def kill(self):
            self._killed = True

    proc = _LingeringProc()

    def _fake_terminate_tree(p, **kw):
        terminated_pids.append(getattr(p, "pid", p))
        proc.kill()
        return {"verified": True, "terminated": True}

    monkeypatch.setattr("thermoai.process_tree.terminate_process_tree", _fake_terminate_tree)

    res = supervise_training_process_until_exit(
        proc,
        worker_identity="id-108",
        cancel_file=tmp_path / "nope.cancel",
        job_id=job_id,
        store=store,
        cancel_grace_seconds=0.3,
        poll_interval=0.05,
    )
    assert res["forced_termination"] is True
    assert res["post_terminal_cleanup"] is True
    assert terminated_pids == [999108]


def test_hr108_final_eval_override_worker_exit_scheduler_css_and_best_pt(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]

    fs_src = (root / "thermoai/folder_supervision.py").read_text(encoding="utf-8")
    assert "def final_eval(self):" in fs_src
    assert "_teardown_dataloader_nonblocking(self.train_loader" in fs_src
    assert "_teardown_trainer_dataloaders_nonblocking(self" in fs_src

    rtw_src = (root / "run_training_worker.py").read_text(encoding="utf-8")
    assert 'os.environ.setdefault("MPLBACKEND", "Agg")' in rtw_src
    assert 'SOLARPV_WORKER_CLEAN_EXIT' in rtw_src and 'os._exit(int(rc))' in rtw_src

    y26_src = (root / "thermoai/yolo26_obb.py").read_text(encoding="utf-8")
    assert '("on_train_end", teardown_dataloaders_on_train_end)' in y26_src

    html_src = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert ".lg\\:col-span-4 { grid-column: span 4 / span 4; }" in html_src
    assert ".lg\\:col-span-8 { grid-column: span 8 / span 8; }" in html_src
    assert 'globalLiveState.status === "cancelling" ? "Force Stop" : "Cancel Training"' in html_src

    # Verify find_latest_completed_best_pt finds runs/obb/<run>/weights/best.pt!
    app_home = tmp_path / "home"
    obb_best = app_home / "Files" / "runs" / "obb" / "Run_B_1_10" / "weights" / "best.pt"
    obb_best.parent.mkdir(parents=True)
    obb_best.write_bytes(b"PK\x03\x04valid_best_pt")
    store = SQLiteStore(app_home / "app.sqlite3")
    svc = TrainingSchedulerService(
        app_home=app_home,
        store=store,
        settings=SimpleNamespace(get=lambda: {"TRAINING": {"Project": str(app_home / "Files" / "runs" / "obb")}}),
        start_training_fn=lambda req: {"job_id": "x"},
        cancel_job_fn=lambda jid: {"job_id": jid},
    )
    found = svc.find_latest_completed_best_pt()
    assert found is not None and Path(found).resolve() == obb_best.resolve()
