from __future__ import annotations

import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient

from thermoai.api import create_app


def _seed_completed_inference_job(app_home: Path) -> tuple[str, str, str, str]:
    app = create_app(app_home / "app.sqlite3")
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "ortho_only", {})
    asset_path = app_home / "ortho.tif"
    asset_path.write_bytes(b"fake-tiff")
    asset_id = store.register_asset(project["id"], {"path": str(asset_path), "coordinate_space": "georeferenced"})
    store.link_run_asset(run_id, asset_id, "source")
    with store.transaction() as conn:
        for det_id, conf, poly in [
            ("det-vlm-1", 0.91, [[10, 10], [50, 10], [50, 50], [10, 50]]),
            ("det-vlm-2", 0.42, [[100, 100], [140, 100], [140, 140], [100, 140]]),
        ]:
            conn.execute(
                "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,measurement_json,notes,review_status,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (det_id, run_id, asset_id, 0, "cell_hot", conf, json.dumps({"polygon": poly}), "{}", "", "needs_review", "2026-12-15T00:00:00Z"),
            )
    job_id = "job-vlm-audit-1"
    store.create_job(job_id, project["id"], run_id, "inference", {"mode": "orthomosaic_only"})
    store.update_job(job_id, status="completed", phase="completed", message="Done", result={"summary": {"detection_count": 2}})
    return job_id, run_id, "det-vlm-1", "det-vlm-2"


def test_vlm_auditor_tools_review_and_batch_review(tmp_path: Path, monkeypatch) -> None:
    job_id, run_id, det1, det2 = _seed_completed_inference_job(tmp_path)
    app = create_app(tmp_path / "app.sqlite3")

    # Mock AI provider chat to return a batch_review_detections tool call when VLM sidebar is active.
    def fake_chat(messages, *, tools=None, max_tokens=1600, temperature=0.1, target="copilot"):
        assert target == "vlm"
        assert "VLM Detection Auditor & Reviewer" in messages[0]["content"]
        return {
            "content": "Audited detections and staged your review instructions.",
            "provider": "mock-vlm",
            "tool_calls": [
                {
                    "function": {
                        "name": "batch_review_detections",
                        "arguments": json.dumps(
                            {
                                "job_id": job_id,
                                "decisions": [
                                    {"detection_id": det1, "status": "confirmed", "notes": "Real hotspot"},
                                    {"detection_id": det2, "status": "rejected", "notes": "Glare false positive", "exclude": True},
                                ],
                                "rationale": "Operator instructed audit",
                            }
                        ),
                    }
                }
            ],
        }

    monkeypatch.setattr("thermoai.ai_provider.chat", fake_chat)

    import uuid
    conv_id = str(uuid.uuid4())
    client = TestClient(app)

    chat_res = client.post(
        "/api/v1/train/ai/chat",
        json={
            "conversation_id": conv_id,
            "messages": [{"role": "user", "content": "Confirm det1 and reject/exclude det2."}],
            "attachment_ids": [],
            "ui_context": {"active_tab": "detection", "subtab": "vlm", "vlm_sidebar": "true"},
        },
    )
    assert chat_res.status_code == 200
    body = chat_res.json()
    assert len(body["pending_actions"]) == 1
    action = body["pending_actions"][0]
    assert action["tool"] == "batch_review_detections"

    exec_res = client.post(
        "/api/v1/train/ai/actions/execute",
        json={"action_token": action["token"], "conversation_id": conv_id, "confirmed": True},
    )
    assert exec_res.status_code == 200
    result = exec_res.json()["result"]
    assert result["updated_count"] == 2
    assert result["confirmed"] == 1
    assert result["rejected"] == 1
    assert result["excluded"] == 1

    # Confirm det1 is confirmed and det2 is excluded in the run.
    active_dets = client.get(f"/api/v1/runs/{run_id}/detections").json()
    assert [d["id"] for d in active_dets] == [det1]
    assert active_dets[0]["review_status"] == "confirmed"
    assert active_dets[0]["notes"] == "Real hotspot"

    all_dets = client.get(f"/api/v1/runs/{run_id}/detections?include_excluded=true").json()
    by_id = {d["id"]: d for d in all_dets}
    assert by_id[det2]["review_status"] == "rejected"
    assert by_id[det2]["excluded"] is True


def test_model_upload_registration_and_active_model_selection(tmp_path: Path) -> None:
    app = create_app(tmp_path / "app.sqlite3")
    client = TestClient(app)

    # Disallow arbitrary bytes masquerading as a checkpoint; registration requires a ZIP container.
    invalid = b"fake-pt-weights-payload"
    bad = client.post("/api/v1/uploads/chunked", json={"filename":"invalid.pt", "total_size":len(invalid), "sha256":hashlib.sha256(invalid).hexdigest(), "chunk_size":256*1024, "convert_to_cog":False})
    assert bad.status_code in (200, 201)
    invalid_id = bad.json()["upload_id"]
    assert client.put(f"/api/v1/uploads/chunked/{invalid_id}/0", content=invalid).status_code == 200
    assert client.post(f"/api/v1/uploads/chunked/{invalid_id}/complete", json={}).status_code == 415
    # Container fixture tests the upload/registration contract without loading Torch or executing pickle.
    import io
    import zipfile
    import pickle
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("archive/data.pkl", pickle.dumps({}))
        z.writestr("archive/version", "3\n")
    model_bytes = buf.getvalue()
    digest = hashlib.sha256(model_bytes).hexdigest()
    start = client.post(
        "/api/v1/uploads/chunked",
        json={
            "filename": "site_best.pt",
            "total_size": len(model_bytes),
            "sha256": digest,
            "chunk_size": 256 * 1024,
            "convert_to_cog": False,
        },
    )
    assert start.status_code in (200, 201)
    upload_id = start.json()["upload_id"]
    put = client.put(f"/api/v1/uploads/chunked/{upload_id}/0", content=model_bytes)
    assert put.status_code == 200
    done = client.post(f"/api/v1/uploads/chunked/{upload_id}/complete", json={})
    assert done.status_code == 200
    uploaded_path = done.json()["path"]

    # 2. Register uploaded model and set as active default.
    reg = client.post(
        "/api/v1/models/register-uploaded",
        json={"weights_path": uploaded_path, "name": "Site Best", "set_default": True},
    )
    assert reg.status_code == 201
    reg_body = reg.json()
    assert reg_body["format"] == "pt"
    assert reg_body["set_default"] is True
    assert Path(reg_body["weights_path"]).is_file()

    # 3. GET /api/v1/models lists it and marks active_weights_path.
    listing = client.get("/api/v1/models").json()
    assert listing["active_weights_path"] == reg_body["weights_path"]
    assert any(m["weights_path"] == reg_body["weights_path"] and m["exists"] for m in listing["models"])
