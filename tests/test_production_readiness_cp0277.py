"""Production-readiness regression guards for v2.13.0.17 (cp0277): DECISION-03, REM-01a, REV33-CANVAS-01, security headers, RBAC & Dockerfile."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from thermoai.auth import required_role_for_request
from thermoai.store import SQLiteStore
from thermoai.vlm_trainer import VLMTrainingManager


def test_decision03_vlm_prepare_workspace_defaults_to_positive_only(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]
    img_p = tmp_path / "panel.png"
    Image.new("RGB", (200, 200), (110, 110, 110)).save(img_p)
    aid = store.register_asset(pid, {"path": str(img_p), "kind": "image", "width": 200, "height": 200})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-d03"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    asset_doc = {
        "asset_id": aid, "asset_path": str(img_p), "coordinate_space": "image_pixels", "width": 200, "height": 200,
        "detections": [
            {"id": "pos-1", "class_index": 1, "class_id": 101, "confidence": 0.91, "review_status": "needs_review", "polygon": [[10, 10], [50, 10], [50, 50], [10, 50]]},
            {"id": "neg-1", "class_index": 1, "class_id": 101, "confidence": 0.45, "review_status": "rejected", "excluded": True, "notes": "False reflection", "polygon": [[100, 100], [140, 100], [140, 140], [100, 140]]},
        ],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.review_detection("pos-1", {"status": "confirmed", "notes": "Verified thermal hotspot"})

    mgr = VLMTrainingManager(store=store, app_home=app_home)
    staged_def = mgr.prepare_workspace({"project_id": pid})
    ws_def = Path(staged_def["workspace_dir"])
    assert staged_def["sample_count"] == 1
    lines_def = [ln for ln in (ws_def / "qwen3_vl_sharegpt_sft.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines_def) == 1 and "False reflection" not in lines_def[0]

    staged_all = mgr.prepare_workspace({"project_id": pid, "positive_only": False})
    assert staged_all["sample_count"] == 2


def test_security_headers_rbac_dockerfile_canvas_60fps_and_zero_webapp_open_ids() -> None:
    root = Path(__file__).resolve().parents[1]
    assert required_role_for_request("POST", "/api/v1/detect/score-exported-geojson") == "reviewer"

    api_src = (root / "thermoai" / "api.py").read_text(encoding="utf-8")
    assert '"Permissions-Policy"' in api_src
    assert '"Strict-Transport-Security"' in api_src

    df_src = (root / "Dockerfile").read_text(encoding="utf-8")
    assert "cpu|cu126|cu128|cu130|cu132" in df_src

    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "panRafRef" in html and 'willChange: "transform"' in html

    ps = json.loads((root / "PROJECT_STATE.json").read_text(encoding="utf-8"))
    for closed_id in (
        "DECISION-03-AUD01-POSITIVE-ONLY-VS-FROZEN-TEST",
        "REM-01A-THIN-BAT-WRAPPERS",
        "REV33-CANVAS-01-60FPS-AND-SPLIT-BUNDLE",
        "PEND-09-CLEAN-AUDIT-SWEEP-1",
        "PEND-09-CLEAN-AUDIT-SWEEP-2",
        "HR-98-DEFER-VLM-MACRO-SCANNER",
    ):
        assert closed_id not in (ps.get("open_ids") or []), f"{closed_id} should be closed"
        assert closed_id in (ps.get("completed_ids") or []), f"{closed_id} missing from completed_ids"
