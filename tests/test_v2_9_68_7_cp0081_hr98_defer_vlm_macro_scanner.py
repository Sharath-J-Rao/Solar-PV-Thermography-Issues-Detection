"""Regression suite for HR-98 / HR-130: 5-Class String / Tracker / Combiner-Box Offline VLM Macro Scanner."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from thermoai import ai_provider
from thermoai.auth import required_role_for_request, role_allows
from thermoai.config import load_class_map
from thermoai.connectors.registry import build_default_connector_registry
from thermoai.export import build_inference_geojson
from thermoai.schemas import VLMMacroScanRequest
from thermoai.store import SQLiteStore
from thermoai.vlm_macro_scan import (
    MACRO_CLASS_NAMES,
    _resolve_target_asset_for_job,
    resolve_allowed_macro_classes,
    scan_job_for_macro_anomalies,
)
from thermoai.vlm_review import VLMReviewLedger
from thermoai.vlm_service import consume_vlm_pending_action, execute_vlm_approved_action


def test_hr98_macro_scanner_e2e_staging_approval_store_and_geojson(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    ledger = VLMReviewLedger(app_home / "vlm_review.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "site_macro.png"
    Image.new("RGB", (400, 300), (70, 90, 120)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 400, "height": 300, "crs": "EPSG:32643"})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-hr98-macro"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    tf = [0.1, 0.0, 500000.0, 0.0, -0.1, 1500000.0]
    asset_doc = {
        "asset_id": aid, "asset_path": str(ortho_p), "coordinate_space": "georeferenced",
        "crs": "EPSG:32643", "transform": tf, "width": 400, "height": 300, "detections": [],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    allowed = resolve_allowed_macro_classes(module_type="crystalline_silicon")
    assert set(allowed.keys()) == set(MACRO_CLASS_NAMES)
    assert allowed["string_failure"]["model_index"] == 5
    assert allowed["combiner_box_offline"]["model_index"] == 33

    # Verify run_assets JOIN assets fallback when result assets omit asset_id
    store.update_job(jid, result={"module_type": "crystalline_silicon", "assets": [{"asset_path": str(ortho_p), "coordinate_space": "georeferenced", "crs": "EPSG:32643", "transform": tf, "width": 400, "height": 300, "detections": []}]})
    resolved = _resolve_target_asset_for_job(store, jid)
    assert resolved["asset_id"] == aid and resolved["width"] == 400 and resolved["height"] == 300

    # Verify overlapping 2x2 macro window scan + cross-window dedup + low-conf filtering
    def fake_vlm(messages, **kwargs):
        return {
            "provider": "local",
            "model": "qwen2.5vl:7b",
            "content": json.dumps({
                "detections": [
                    {"class_name": "string_failure", "bbox_2d": [100, 100, 500, 200], "confidence": 0.89, "rationale": "Full heated PV string row"},
                    {"class_name": "string_failure", "bbox_2d": [105, 102, 498, 198], "confidence": 0.72, "rationale": "Duplicate same-class overlap"},
                    {"class_name": "combiner_box_offline", "bbox_2d": [600, 500, 900, 900], "confidence": 0.84, "rationale": "Entire combiner block uniformly elevated"},
                    {"class_name": "tracker_malfunction", "bbox_2d": [10, 10, 50, 50], "confidence": 0.20, "rationale": "Below threshold"},
                ]
            }),
        }

    conv_id = "11111111-1111-4111-8111-111111111198"
    scan_res = scan_job_for_macro_anomalies(
        store=store,
        vlm_review_ledger=ledger,
        conversation_id=conv_id,
        job_id=jid,
        min_confidence=0.55,
        instruction="Focus on elevated combiner blocks.",
        vlm_caller=fake_vlm,
    )
    assert scan_res["ok"] is True
    assert scan_res["proposal_count"] == 2
    assert scan_res["preview_data_url"].startswith("data:image/jpeg;base64,")
    assert len(scan_res["pending_actions"]) == 1
    pa = scan_res["pending_actions"][0]
    assert pa["tool"] == "add_vlm_macro_detections"
    assert pa["preview_data_url"].startswith("data:image/jpeg;base64,")

    # Nothing persisted before explicit operator approval
    assert store.list_detections(rid) == []

    # Approve via VLM pending action ledger -> store.record_vlm_macro_detections()
    pending = consume_vlm_pending_action(ledger.path, token=pa["token"], conversation_id=conv_id)
    assert pending is not None
    tool_name, args = pending
    exec_res = execute_vlm_approved_action(
        name=tool_name,
        arguments=args,
        conversation_id=conv_id,
        store=store,
        app_home=app_home,
        vlm_review_ledger=ledger,
    )
    assert exec_res["inserted_count"] == 2
    saved = store.list_detections(rid)
    assert len(saved) == 2
    assert {int(d["model_index"]) for d in saved} == {5, 33}

    # Re-scanning the same image must deduplicate existing active detections (0 duplicate proposals)
    rescan = scan_job_for_macro_anomalies(
        store=store,
        vlm_review_ledger=ledger,
        conversation_id=conv_id,
        job_id=jid,
        min_confidence=0.55,
        vlm_caller=fake_vlm,
    )
    assert rescan["proposal_count"] == 0 and rescan["pending_actions"] == []

    # Reject forged foreign asset_id
    try:
        store.record_vlm_macro_detections(job_id=jid, asset_id="foreign-asset", detections=args["detections"])
        raise AssertionError("Expected foreign asset_id rejection")
    except Exception as exc:
        assert "not linked" in str(exc)

    # Exported GeoJSON passes GeoJSON Quality Engine cleanly!
    fresh_job = store.get_job(jid)
    gj = build_inference_geojson(fresh_job["result"]["assets"], class_map=load_class_map())
    assert len(gj["features"]) == 2
    assert gj["metadata"]["quality_engine"]["passed_structural_validation"] is True


def test_hr98_ai_provider_json_mode_rbac_registry_and_ui_wiring(tmp_path: Path, monkeypatch) -> None:
    req = VLMMacroScanRequest(job_id="j1", grid_rows=2, grid_cols=2, min_confidence=0.6)
    assert req.grid_rows == 2 and req.min_confidence == 0.6

    role = required_role_for_request("POST", "/api/v1/vlm/scan-macro")
    assert role == "reviewer" and role_allows("viewer", role) is False and role_allows("reviewer", role) is True

    reg = build_default_connector_registry(app_home=tmp_path)
    assert reg.is_enabled("vlm_macro_scanner") is True
    reg.set_enabled("vlm_macro_scanner", False)
    assert reg.is_enabled("vlm_macro_scanner") is False

    captured_payloads = []
    fake_prov = ai_provider.Provider("ollama", "local-no-key-required", "qwen2.5vl:7b", "http://127.0.0.1:11434/v1")
    monkeypatch.setattr(ai_provider, "configured_providers", lambda target="copilot": [fake_prov])
    monkeypatch.setattr(ai_provider, "_wait_for_provider_slot", lambda name: None)

    def fake_req(prov, payload, timeout=90):
        captured_payloads.append(dict(payload))
        return {"choices": [{"message": {"content": '{"detections":[]}'}}], "model": prov.model}

    monkeypatch.setattr(ai_provider, "_request_json", fake_req)
    out = ai_provider.chat([{"role": "user", "content": "scan"}], target="vlm_strict", json_mode=True)
    assert out["content"] == '{"detections":[]}'
    assert captured_payloads[0]["response_format"] == {"type": "json_object"}

    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "/api/v1/vlm/scan-macro" in html
    assert "Scan Macro" in html
    assert "pa.preview_data_url" in html
