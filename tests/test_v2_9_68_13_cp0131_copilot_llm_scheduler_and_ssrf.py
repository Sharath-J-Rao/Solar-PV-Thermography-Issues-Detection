"""Regression guards for v2.9.68.13 (cp0131) — AUD-01 Real Copilot LLM/Quotas, Scheduler Plumbing, RAD-03 & AUD-05 SSRF."""
from __future__ import annotations

import socket
import time
from pathlib import Path

from thermoai import ai_provider
from thermoai.copilot_sequence_supervisor import CopilotSequenceSupervisor
from thermoai.store import SQLiteStore
from thermoai.training_models import TrainRequest
from thermoai.training_scheduler import TrainingSchedulerService


def test_aud01_zero_quota_burn_without_llm_and_rolling_rpm_tpm_enforcement(tmp_path: Path) -> None:
    now = [100.0]
    sup_det = CopilotSequenceSupervisor(app_home=tmp_path / "det", min_poll_interval_seconds=0.0, clock_fn=lambda: now[0])
    sup_det.attach_session(list_id="s1", list_name="Det", initial_technology="poly")
    prep = sup_det.prepare_run_overrides({"label": "R1", "epochs": 10}, chained_pt="/models/p.pt")
    assert prep["applied"] is True
    snap_det = sup_det.get_snapshot()
    assert snap_det["latest_decision"]["model_used"] == "local-deterministic-policy"
    assert snap_det["quota"]["gemini_helium_used"] == 0
    assert snap_det["quota"]["gemini_flash_lite_used"] == 0
    assert snap_det["quota"]["gemini_helium_rpd_limit"] == 20
    assert snap_det["quota"]["gemini_helium_rpm_limit"] == 5
    assert snap_det["quota"]["gemini_flash_lite_rpm_limit"] == 15

    calls: list[dict] = []
    def _mock_advisor(ctx: dict) -> dict:
        calls.append(ctx)
        return {"hyperparameters": {"cls_pw": 1.45, "consolidation_epochs": 3}, "_total_tokens": 1200}

    sup_llm = CopilotSequenceSupervisor(
        app_home=tmp_path / "llm",
        min_poll_interval_seconds=0.0,
        llm_advisor_fn=_mock_advisor,
        clock_fn=lambda: now[0],
    )
    sup_llm.attach_session(list_id="s2", list_name="LLM", initial_technology="poly")
    out = sup_llm.prepare_run_overrides({"label": "R1", "epochs": 10}, chained_pt="/models/p.pt")
    assert out["hyperparameters"]["cls_pw"] == 1.45
    assert out["hyperparameters"]["consolidation_epochs"] == 3
    q = sup_llm.get_snapshot()["quota"]
    assert q["gemini_flash_lite_used"] == 1
    assert q["gemini_flash_lite_rpm_used"] == 1
    assert q["gemini_flash_lite_tpm_used"] == 1200

    now[0] += 61.0
    q_later = sup_llm.get_snapshot()["quota"]
    assert q_later["gemini_flash_lite_used"] == 1
    assert q_later["gemini_flash_lite_rpm_used"] == 0
    assert q_later["gemini_flash_lite_tpm_used"] == 0


def test_scheduler_val_class_counts_cls_pw_consolidation_rad03_and_copilot_aborted(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "jobs.sqlite3")
    pid = store.ensure_default_project()["id"]
    ds_dir = tmp_path / "ds"
    ds_dir.mkdir()
    warm_pt = tmp_path / "poly_warm_best.pt"
    warm_pt.write_bytes(b"WARM_WEIGHTS")

    launched: list[TrainRequest] = []
    cancelled: list[str] = []

    def _start(req: TrainRequest) -> dict:
        launched.append(req)
        jid = f"job-{len(launched)}"
        rid = store.create_run(pid, "training", {"i": len(launched)})
        store.create_job(jid, pid, rid, "training", req.model_dump())
        store.update_job(jid, status="running", phase="training")
        return {"job_id": jid, "run_name": f"run_{len(launched)}"}

    def _cancel(jid: str) -> dict:
        cancelled.append(jid)
        store.update_job(jid, status="cancelled", phase="cancelled", message="Cancelled by Copilot")
        return {"status": "cancelled"}

    degrading_metrics = {
        "rows": [
            {"epoch": 1, "map50": 0.65, "map50_95": 0.45},
            {"epoch": 2, "map50": 0.58, "map50_95": 0.39},
            {"epoch": 3, "map50": 0.49, "map50_95": 0.31},
        ]
    }
    svc = TrainingSchedulerService(
        app_home=app_home,
        store=store,
        settings=None,
        start_training_fn=_start,
        cancel_job_fn=_cancel,
        get_live_metrics_fn=lambda: degrading_metrics,
        llm_advisor_fn=lambda ctx: {"hyperparameters": {"cls_pw": 1.5, "consolidation_epochs": 4, "optimizer": "auto"}, "_total_tokens": 400},
        poll_interval_seconds=0.05,
    )
    try:
        svc.start({
            "dataset_parent": str(ds_dir),
            "val_class_counts": {"1": 15, "5": 0, "7": 9},
            "items": [{
                "label": "Poly Focus",
                "technology_filter": "crystalline_silicon",
                "base_model_override": str(warm_pt),
                "focus_classes": [1, 5, 7],
                "sequential_class_finetuning": True,
                "epochs": 10,
            }],
        })
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline and svc.get_status()["active"]["status"] == "running":
            time.sleep(0.05)
        st = svc.get_status()
    finally:
        svc.shutdown()

    assert len(launched) == 1
    req0 = launched[0]
    assert req0.focus_classes == [1, 7], f"0-val class 5 should have been skipped: {req0.focus_classes}"
    assert req0.sequential_consolidation_epochs == 4
    assert (req0.params or {}).get("Cls_PW") == 1.5
    assert (req0.params or {}).get("Optimizer") == "AdamW"
    assert cancelled == ["job-1"]
    assert st["active"]["items"][0]["status"] == "copilot_aborted"


def test_aud05_dns_rebinding_and_private_ip_ssrf_blocked() -> None:
    assert ai_provider._validated_provider_base_url("https://169.254.169.254.nip.io/v1") is None
    assert ai_provider._validated_provider_base_url("https://127.0.0.1.sslip.io/v1") is None
    assert ai_provider._validated_provider_base_url("https://metadata.google.internal/v1") is None
    assert ai_provider._validated_provider_base_url("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1"

    orig_gai = socket.getaddrinfo
    try:
        socket.getaddrinfo = lambda host, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))] if host == "evil.example" else orig_gai(host, *a, **k)
        assert ai_provider._validated_provider_base_url("https://evil.example/v1") is None
        raised = False
        try:
            ai_provider._validate_resolved_provider_host("evil.example", allow_loopback=False)
        except ai_provider.AIProviderError:
            raised = True
        assert raised is True

        socket.getaddrinfo = lambda host, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))] if host == "corp.example" else orig_gai(host, *a, **k)
        assert ai_provider._validated_provider_base_url("https://corp.example/v1") is None
    finally:
        socket.getaddrinfo = orig_gai
