"""End-to-end verification for v2.9.68.10 (cp0118) — HR-118 Autonomous Copilot Sequence & Multi-Tech Orchestrator."""
from __future__ import annotations

from pathlib import Path
import time

from thermoai.copilot_sequence_supervisor import (
    CopilotSequenceSupervisor,
    validate_copilot_action,
    validate_hyperparameter_overrides,
)
from thermoai.store import SQLiteStore
from thermoai.training_scheduler import TrainingSchedulerService


def test_hr118_schema_bounds_zero_val_skip_quota_poll_rate_and_poly_to_thinfilm_lifecycle(tmp_path: Path) -> None:
    hp = validate_hyperparameter_overrides({"optimizer": "auto", "lr0": 0.05, "val_period": 0, "epochs": 999}, is_finetune=True)
    assert hp["optimizer"] in {"SGD", "AdamW"}
    assert hp["lr0"] == 0.002
    assert hp["val_period"] == 1
    assert hp["epochs"] == 300

    act, cfg = validate_copilot_action(
        "configure_next_run",
        {"run_mode": "sequential", "focus_classes": [1, 5, 7], "val_class_counts": {"1": 12, "5": 0, "7": 4}, "replay_fraction": 0.9},
    )
    assert act == "configure_next_run"
    assert cfg["focus_classes"] == [1, 7]
    assert cfg["skipped_zero_val_classes"] == [5]
    assert cfg["replay_fraction"] == 0.5

    clock_now = [100.0]
    sup = CopilotSequenceSupervisor(
        app_home=tmp_path,
        min_poll_interval_seconds=30.0,
        plateau_limit=2,
        llm_advisor_fn=lambda ctx: {"_invoked": True, "_total_tokens": 500},
        clock_fn=lambda: clock_now[0],
    )
    snap0 = sup.attach_session(list_id="seq-1", list_name="AFK Multi-Tech", initial_technology="poly", target_map50=0.85, target_map50_95=0.60)
    assert snap0["copilot_control_active"] is True
    assert snap0["active_technology"] == "poly"
    assert (tmp_path / "cache" / "training_scheduler" / "run_ledger.json").is_file()

    sup_reloaded = CopilotSequenceSupervisor(
        app_home=tmp_path,
        min_poll_interval_seconds=30.0,
        plateau_limit=2,
        llm_advisor_fn=lambda ctx: {"_invoked": True, "_total_tokens": 500},
        clock_fn=lambda: clock_now[0],
    )
    assert sup_reloaded.get_snapshot()["copilot_control_active"] is True
    assert sup_reloaded.get_snapshot()["session_id"] == snap0["session_id"]

    r1 = sup_reloaded.evaluate_live_metrics({"rows": [{"epoch": 1, "map50": 0.50, "map50_95": 0.30}]})
    assert r1["throttled"] is False and r1["should_abort"] is False
    clock_now[0] += 10.0
    r2 = sup_reloaded.evaluate_live_metrics({"rows": [{"epoch": 2, "map50": 0.45, "map50_95": 0.25}]})
    assert r2["throttled"] is True

    clock_now[0] += 25.0
    r3 = sup_reloaded.evaluate_live_metrics({
        "rows": [
            {"epoch": 1, "map50": 0.60, "map50_95": 0.40},
            {"epoch": 2, "map50": 0.55, "map50_95": 0.35},
            {"epoch": 3, "map50": 0.48, "map50_95": 0.30},
        ]
    })
    assert r3["throttled"] is False and r3["should_abort"] is True
    assert r3["action"] == "abort_current_run"

    out_poly = sup_reloaded.on_run_completed(
        technology="poly", candidate_best_pt="/models/poly_best.pt", map50=0.88, map50_95=0.64, run_name="poly_r1", job_id="j-poly"
    )
    assert out_poly["promoted"] is True
    assert out_poly["next_technology"] == "thin_film"
    assert out_poly["transition_decision"]["action"] == "transition_technology"
    assert out_poly["stop_pipeline"] is False

    out_tf = sup_reloaded.on_run_completed(
        technology="thin_film", candidate_best_pt="/models/tf_best.pt", map50=0.86, map50_95=0.62, run_name="tf_r1", job_id="j-tf"
    )
    assert out_tf["promoted"] is True
    assert out_tf["stop_pipeline"] is True
    assert out_tf["stop_decision"]["action"] == "stop_pipeline"

    post_human = sup_reloaded.intervene_human(reason="Manual review override")
    assert post_human["copilot_control_active"] is False
    assert post_human["status"] == "human_control"
    assert post_human["quota"]["gemini_helium_used"] >= 3


def test_hr118_sequence_tab_auto_takeover_and_human_intervention_api_ui_wiring(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    app_home.mkdir()
    ds_dir = tmp_path / "datasets"
    ds_dir.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    pt_poly = tmp_path / "poly_best.pt"
    pt_poly.write_bytes(b"PT_POLY")
    pt_tf = tmp_path / "tf_best.pt"
    pt_tf.write_bytes(b"PT_TF")
    launched_reqs = []

    def _fake_start(req):
        launched_reqs.append(req)
        idx_n = len(launched_reqs)
        jid = f"job-c118-{idx_n}"
        rid = store.create_run(pid, "training", {})
        store.create_job(jid, pid, rid, "training", {})
        out_pt = pt_poly if idx_n == 1 else pt_tf
        store.update_job(
            jid,
            status="completed",
            phase="completed",
            result={
                "model_path": str(out_pt.resolve()),
                "run_name": f"run_{idx_n}",
                "metrics": {"rows": [{"epoch": 1, "map50": 0.90, "map50_95": 0.65}]},
            },
        )
        return {"job_id": jid, "run_name": f"run_{idx_n}"}

    sched = TrainingSchedulerService(
        app_home=app_home,
        store=store,
        settings=None,
        start_training_fn=_fake_start,
        cancel_job_fn=lambda _j: {"status": "cancelled"},
        poll_interval_seconds=0.05,
    )
    try:
        st0 = sched.start({
            "dataset_parent": str(ds_dir),
            "items": [
                {"label": "Poly Stage", "technology_filter": "crystalline_silicon", "epochs": 5},
                {"label": "Thin-Film Stage", "technology_filter": "thin_film", "epochs": 5},
            ],
        })
        assert st0["copilot"]["copilot_control_active"] is True
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            cur = sched.get_status()
            if cur["active"]["status"] != "running":
                break
            time.sleep(0.05)
        final_s = sched.get_status()
        assert final_s["active"]["status"] in {"completed", "stopped"}
        assert len(launched_reqs) == 2
        assert all((r.params or {}).get("Optimizer") in {"SGD", "AdamW"} for r in launched_reqs)
        assert final_s["copilot"]["champions"]["poly"]["champion_best_pt"] == str(pt_poly.resolve())
        assert final_s["copilot"]["champions"]["thin_film"]["champion_best_pt"] == str(pt_tf.resolve())

        after_int = sched.intervene_copilot(reason="Operator takeover test")
        assert after_int["copilot"]["copilot_control_active"] is False
        after_res = sched.resume_copilot()
        assert after_res["copilot"]["copilot_control_active"] is True
    finally:
        sched.shutdown()

    repo = Path(__file__).resolve().parents[1]
    api_src = (repo / "thermoai" / "api.py").read_text(encoding="utf-8")
    assert '@app.get("/api/v1/train/scheduler/copilot/status")' in api_src
    assert '@app.post("/api/v1/train/scheduler/copilot/intervene")' in api_src
    assert '@app.post("/api/v1/train/scheduler/copilot/resume")' in api_src

    html = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "Copilot Autonomous Control Active" in html
    assert "Human Intervention — Take Manual Control" in html
    assert '"/api/v1/train/scheduler/copilot/intervene"' in html
