"""Regression suite for v2.13.0.19 (cp0279) audit resolutions."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from thermoai.auth import AuthenticatedPrincipal, enforce_hosted_tenant_object_access
from thermoai.connectors.contracts import ExportSinkConnector, VerifierConnector
from thermoai.connectors.registry import build_default_connector_registry
from thermoai.routes._headless import HeadlessAPIRouter
from thermoai.store import SQLiteStore
from thermoai.vlm_macro_scan import (
    VLMMacroScannerConnector,
    scan_job_for_macro_anomalies,
    score_macro_window_thermal_activity,
)
from thermoai.vlm_review import VLMReviewLedger


def test_hr98_two_level_thermal_prescreening_fast_deep_budget_and_partial_status(tmp_path: Path) -> None:
    black_crop = Image.fromarray(np.zeros((128, 128, 3), dtype=np.uint8), mode="RGB")
    act_black = score_macro_window_thermal_activity(black_crop)
    assert act_black["valid_ratio"] == 0.0 and act_black["proposal_score"] == 0.0

    active_arr = np.full((128, 128, 3), 80, dtype=np.uint8)
    active_arr[40:56, 10:118, :] = 245
    act_hot = score_macro_window_thermal_activity(Image.fromarray(active_arr, mode="RGB"))
    uniform_arr = np.full((128, 128, 3), 90, dtype=np.uint8)
    act_uni = score_macro_window_thermal_activity(Image.fromarray(uniform_arr, mode="RGB"))
    assert act_hot["proposal_score"] > act_uni["proposal_score"]

    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    ledger = VLMReviewLedger(app_home / "vlm_review.sqlite3")
    pid = store.ensure_default_project()["id"]

    half_arr = np.zeros((300, 400, 3), dtype=np.uint8)
    half_arr[:, :200, :] = 100
    half_arr[60:90, 20:180, :] = 240
    ortho_p = tmp_path / "site_budget.png"
    Image.fromarray(half_arr, mode="RGB").save(ortho_p)

    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 400, "height": 300})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-budget-279"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    asset_doc = {"asset_id": aid, "asset_path": str(ortho_p), "coordinate_space": "image_pixels", "width": 400, "height": 300, "detections": []}
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    tick = [0.0]
    def advancing_clock() -> float:
        return tick[0]

    def slow_vlm(_msgs, **_kw):
        tick[0] += 12.0
        return {
            "provider": "local",
            "model": "qwen2.5vl:7b",
            "content": json.dumps({
                "detections": [{"class_name": "string_failure", "bbox_2d": [100, 200, 450, 300], "confidence": 0.88, "rationale": "Hot string"}]
            }),
        }

    res_partial = scan_job_for_macro_anomalies(
        store=store,
        vlm_review_ledger=ledger,
        conversation_id="22222222-2222-4222-8222-222222222279",
        job_id=jid,
        mode="deep",
        budget_seconds=10.0,
        vlm_caller=slow_vlm,
        clock_fn=advancing_clock,
    )
    assert res_partial["status"] == "partial"
    assert res_partial["partial"] is True
    assert res_partial["windows_scanned"] == 1
    assert res_partial["windows_skipped_nodata"] >= 1
    assert 0.0 < res_partial["coverage_pct"] < 100.0
    assert res_partial["proposal_count"] == 1
    assert res_partial["proposals"][0]["proposal_score"] > 0.0


def test_connector_protocol_conformance_healthchecks_tenant_guard_and_headless_router(tmp_path: Path, monkeypatch) -> None:
    for env_k in ("SOLARPV_VLM_PROVIDER", "SOLARPV_VLM_API_KEY", "SOLARPV_VLM_MODEL", "SOLARPV_COMPANY_PORTAL_URL"):
        monkeypatch.delenv(env_k, raising=False)

    reg = build_default_connector_registry(app_home=tmp_path)
    inst_macro = reg.load_instance("vlm_macro_scanner")
    assert isinstance(inst_macro, VLMMacroScannerConnector)
    assert isinstance(inst_macro, VerifierConnector)

    reg.set_enabled("company_website_sink", True)
    inst_cws = reg.load_instance("company_website_sink")
    assert isinstance(inst_cws, ExportSinkConnector)
    hc_cws = reg.healthcheck_module("company_website_sink")
    assert hc_cws["ok"] is True and hc_cws["status"] == "not_configured"

    store = SQLiteStore(tmp_path / "tenant.sqlite3")
    proj_a = store.create_project({"name": "Alpha", "metadata": {"tenant_id": "tenant-a"}})
    rid_a = store.create_run(proj_a["id"], "ortho_only", {})
    store.create_job("job-tenant-a", proj_a["id"], rid_a, "inference", {})
    caller_b = AuthenticatedPrincipal(subject="user-b", tenant_id="tenant-b", role="operator")
    ok_b, err_b = enforce_hosted_tenant_object_access(
        store=store,
        principal=caller_b,
        path="/api/v1/vlm/actions/execute",
        body_json={"job_id": "job-tenant-a", "detections": []},
    )
    assert ok_b is False and err_b and "different tenant" in err_b

    h_router = HeadlessAPIRouter(prefix="/api/v1/demo")
    @h_router.post("/ping")
    def _ping():
        return {"pong": True}
    assert len(h_router.routes) == 1 and h_router.routes[0].path == "/api/v1/demo/ping"
    assert h_router.routes[0].endpoint() == {"pong": True}

    api_src = (Path(__file__).resolve().parents[1] / "thermoai" / "api.py").read_text(encoding="utf-8")
    assert "Cross-tenant VLM action execution denied." in api_src
    assert "Cross-tenant AI action execution denied." in api_src
