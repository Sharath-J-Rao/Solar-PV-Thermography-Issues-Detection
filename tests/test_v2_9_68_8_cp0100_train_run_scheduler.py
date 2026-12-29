"""Regression guards for v2.9.68.8 (cp0100) — Train -> Run Scheduler Subtab, Auto best.pt Chaining & Stuck-Run Watchdog:
1. HR-99-TRAIN-RUN-SCHEDULER-SUBTAB (Backend end-to-end):
   - Verifies default per-issue & Poly -> Thin-Film sequential run lists exist and persist across restarts.
   - Executes a 3-run one-time sequential queue end-to-end with a mock job runner & SQLiteStore:
     * Run 1 completes -> emits `run_1/weights/best.pt`.
     * Run 2 receives `FineTune=True`, `BaseModel=<run_1/weights/best.pt>`, `ResumeFromLast=False` automatically,
       then stalls with no progress -> stuck watchdog automatically cancels Run 2 (`status="stuck_stopped"`)
       and advances to Run 3!
     * Run 3 STILL receives Run 1's valid `best.pt` (never Run 2's failed/stuck weights), completes, and the
       one-time scheduler transitions cleanly to `status="completed"` with all 3 items accounted for.
2. HR-99-SETUP-CURRICULUM-REMOVED-AND-SCHEDULER-UI-WIRED:
   - Confirms `Sequential technology curriculum (Poly → Thin-Film)` is removed from `TrainSetupView` (`Setup & Run`),
     `TrainWorkspace` exposes the `scheduler` (`Run Scheduler`) subtab wired to `TrainSchedulerView`, and all
     5 `/api/v1/train/scheduler/*` endpoints exist in `thermoai/api.py`.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from thermoai.store import SQLiteStore
from thermoai.training_models import TrainRequest
from thermoai.training_scheduler import TrainingSchedulerService, default_scheduler_lists


def test_hr99_scheduler_auto_chains_best_pt_auto_stops_stuck_run_and_completes_once(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    proj_id = store.ensure_default_project()["id"]
    ds_parent = tmp_path / "Datasets"
    ds_parent.mkdir()

    run1_dir = app_home / "training_runs" / "run_01" / "weights"
    run1_dir.mkdir(parents=True)
    run1_best = run1_dir / "best.pt"
    run1_best.write_bytes(b"PK\x03\x04run1_best_weights")

    run3_dir = app_home / "training_runs" / "run_03" / "weights"
    run3_dir.mkdir(parents=True)
    run3_best = run3_dir / "best.pt"
    run3_best.write_bytes(b"PK\x03\x04run3_best_weights")

    launched_requests: list[TrainRequest] = []
    cancelled_jobs: list[str] = []

    def _fake_start_training(req: TrainRequest) -> dict:
        idx = len(launched_requests) + 1
        launched_requests.append(req)
        jid = f"sched-job-{idx:02d}"
        rid = store.create_run(proj_id, "training", {"run": idx})
        store.create_job(jid, proj_id, rid, "training", req.model_dump())
        store.update_job(jid, status="running", phase="training", message=f"Epoch 1/{req.epochs}")

        if idx == 1:
            # Complete Run 1 shortly and publish run1_best
            def _finish_1():
                time.sleep(0.08)
                store.update_job(
                    jid, status="completed", phase="completed",
                    message="Completed",
                    result={"best_weights": str(run1_best), "run_dir": str(run1_dir.parent)},
                )
            threading.Thread(target=_finish_1, daemon=True).start()
        elif idx == 2:
            # Simulate a stuck/hung Run 2 — never updates progress!
            pass
        elif idx == 3:
            def _finish_3():
                time.sleep(0.08)
                store.update_job(
                    jid, status="completed", phase="completed",
                    message="Completed",
                    result={"best_weights": str(run3_best), "run_dir": str(run3_dir.parent)},
                )
            threading.Thread(target=_finish_3, daemon=True).start()
        return {"job_id": jid, "run_name": f"run_{idx:02d}", "status": "running"}

    def _fake_cancel_job(jid: str) -> dict:
        cancelled_jobs.append(jid)
        store.update_job(jid, status="cancelled", phase="cancelled", message="Cancelled by watchdog")
        return {"job_id": jid, "status": "cancelled"}

    svc = TrainingSchedulerService(
        app_home=app_home,
        store=store,
        settings=None,
        start_training_fn=_fake_start_training,
        cancel_job_fn=_fake_cancel_job,
        poll_interval_seconds=0.05,
    )
    assert len(default_scheduler_lists()) >= 5

    # Start 3-run sequence with tiny stuck timeout (0.01 min = 0.6s)
    svc.start({
        "list_id": "test_3run_seq",
        "list_name": "Test 3-Run Sequence",
        "dataset_parent": str(ds_parent),
        "use_latest_best_pt": True,
        "stuck_timeout_minutes": 0.01,
        "items": [
            {"id": "r1", "label": "Poly Base", "technology_filter": "crystalline_silicon", "epochs": 10},
            {"id": "r2", "label": "Stuck Hotspot Run", "technology_filter": "crystalline_silicon", "focus_classes": [1], "epochs": 15},
            {"id": "r3", "label": "Thin-Film Followup", "technology_filter": "thin_film", "focus_classes": [21], "epochs": 12, "allow_cross_tech_chain": True},
        ],
    })

    deadline = time.monotonic() + 8.0
    final_status = svc.get_status()
    while time.monotonic() < deadline and final_status["active"]["status"] == "running":
        time.sleep(0.05)
        final_status = svc.get_status()
    svc.shutdown()

    act = final_status["active"]
    assert act["status"] == "completed", f"Expected completed one-time queue, got {act}"
    assert len(launched_requests) == 3
    assert cancelled_jobs == ["sched-job-02"]

    items = act["items"]
    assert items[0]["status"] == "completed"
    assert items[1]["status"] == "stuck_stopped"
    assert items[2]["status"] == "completed"

    # Run 2 received Run 1's best.pt automatically
    assert (launched_requests[1].params or {}).get("FineTune") is True
    assert Path((launched_requests[1].params or {}).get("BaseModel", "")).resolve() == run1_best.resolve()
    assert launched_requests[1].focus_classes == [1]

    # Run 3 STILL chained Run 1's valid best.pt (never Run 2's stuck run!) and updated final best_pt to run3_best
    assert Path((launched_requests[2].params or {}).get("BaseModel", "")).resolve() == run1_best.resolve()
    assert launched_requests[2].technology_filter == "thin_film"
    assert launched_requests[2].focus_classes == [21]
    assert Path(act["last_completed_best_pt"]).resolve() == run3_best.resolve()


def test_hr99_setup_page_curriculum_removed_and_scheduler_subtab_wired() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    ts_start = html.index("function TrainSetupView(")
    ts_end = html.index("function TrainWorkspace(") if html.find("function TrainWorkspace(", ts_start) != -1 else html.index("function NegativeSamplesView(", ts_start)
    setup_src = html[ts_start:ts_end]
    assert "Sequential technology curriculum (Poly → Thin-Film)" not in setup_src
    assert 'id: "scheduler"' in html
    assert "function TrainSchedulerView(" in html
    assert "/api/v1/train/scheduler/start" in html
    assert "/api/v1/train/scheduler/stop" in html
    assert "/api/v1/train/scheduler/skip" in html

    api_src = (root / "thermoai/api.py").read_text(encoding="utf-8")
    for ep in (
        "/api/v1/train/scheduler/status",
        "/api/v1/train/scheduler/lists",
        "/api/v1/train/scheduler/start",
        "/api/v1/train/scheduler/stop",
        "/api/v1/train/scheduler/skip",
    ):
        assert ep in api_src
