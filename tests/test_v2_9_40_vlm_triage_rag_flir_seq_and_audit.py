"""Regression tests for v2.9.40: VLM needs_review scoping, project-scoped Site SOP RAG + Delta-T prompt telemetry, multi-turn VLM read-tool orchestration, project-wide VLM SFT+RAG export without open job_id, winter sub-zero FLIR temperature parsing, standalone .fff / multi-frame .seq visual & VLM crop decoding, retention markers on extracted .zip uploads, and hosted RBAC for RAG rules."""
from __future__ import annotations

import io
import os
import json
import struct
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
import numpy as np
from PIL import Image


def _make_fff_frame_bytes(temp_c: float = 44.0) -> bytes:
    r1, b, f, o, r2 = 16528.178, 1427.5, 1.0, -1307, 0.012258549
    tk = temp_c + 273.15
    adu = int(round(r1 / (r2 * (np.exp(b / tk) - f)) - o))
    raw_u16 = np.full((32, 40), adu, dtype=np.uint16)
    raw_u16[10:20, 12:24] = int(round(r1 / (r2 * (np.exp(b / (temp_c + 18.0 + 273.15)) - f)) - o))

    cam = bytearray(0x0340)
    struct.pack_into("<H", cam, 0x0000, 2)
    struct.pack_into("<f", cam, 0x0020, 1.0)
    struct.pack_into("<f", cam, 0x0024, 1.0)
    struct.pack_into("<f", cam, 0x0028, 293.15)
    struct.pack_into("<f", cam, 0x002C, 293.15)
    struct.pack_into("<f", cam, 0x0030, 293.15)
    struct.pack_into("<f", cam, 0x0034, 1.0)
    struct.pack_into("<f", cam, 0x003C, 0.50)
    struct.pack_into("<f", cam, 0x0058, r1)
    struct.pack_into("<f", cam, 0x005C, b)
    struct.pack_into("<f", cam, 0x0060, f)
    struct.pack_into("<i", cam, 0x0308, o)
    struct.pack_into("<f", cam, 0x030C, r2)

    raw_hdr = bytearray(32)
    struct.pack_into("<HHH", raw_hdr, 0, 2, 40, 32)
    raw_rec = bytes(raw_hdr) + raw_u16.astype("<u2").tobytes()

    fff_hdr = bytearray(64)
    fff_hdr[0:4] = b"FFF\x00"
    struct.pack_into("<II", fff_hdr, 24, 64, 2)
    idx_table = bytearray(64)
    struct.pack_into("<HHIIII", idx_table, 0, 0x0020, 0, 100, 1, 128, len(cam))
    struct.pack_into("<HHIIII", idx_table, 32, 0x0001, 0, 100, 2, 128 + len(cam), len(raw_rec))
    return bytes(fff_hdr) + bytes(idx_table) + bytes(cam) + raw_rec


def test_vlm_prompt_receives_custom_project_rag_rules_and_calibrated_delta_t_telemetry(tmp_path: Path) -> None:
    from thermoai.hybrid_pipeline import HybridRAGStore
    from thermoai.vlm_review import analyze_detection_patterns

    app_home = tmp_path / "app_home"
    app_home.mkdir(parents=True)
    rag = HybridRAGStore(app_home)
    rag.upsert_rule(
        "proj-custom-77",
        title="Bengaluru Site Glare & Substring Rule",
        guidance="Confirm diode_failure when Delta_T >= 8.0C across >=2 triangulated frames.",
        classes=["diode_failure", "hotspot"],
    )

    img_p = tmp_path / "crop_src.png"
    Image.new("RGB", (240, 200), (110, 80, 90)).save(img_p)

    captured_prompt_texts: list[str] = []

    def fake_vlm_provider(messages, **_kwargs):
        for part in messages[1]["content"]:
            if part.get("type") == "text":
                captured_prompt_texts.append(part["text"])
        return {
            "content": json.dumps({
                "items": [{
                    "detection_id": "det-rag-1",
                    "matches_pattern": True,
                    "pattern": "1/3 module heating",
                    "suggested_class": "Bypass Diode Active",
                    "confidence": 0.94,
                    "uncertain": False,
                    "explanation": "Matches custom rule.",
                }]
            })
        }

    tax = [
        {"model_index": 1, "class_id": 101, "name": "hotspot", "display_name": "Hotspot"},
        {"model_index": 2, "class_id": 102, "name": "diode_failure", "display_name": "Bypass Diode Active"},
    ]
    res = analyze_detection_patterns(
        job_id="job-rag-77",
        detections=[{
            "id": "det-rag-1",
            "asset_path": str(img_p),
            "class_index": 1,
            "class_name": "hotspot",
            "confidence": 0.64,
            "review_status": "needs_review",
            "t_max_c": 61.4,
            "t_min_c": 48.2,
            "delta_t_c": 13.2,
            "consensus_frame_count": 2,
            "notes": "[Flagged in 2 frames — verify]",
            "geometry": {"polygon": [[60, 60], [140, 60], [140, 130], [60, 130]]},
        }],
        instruction="Audit needs_review detections against site rules.",
        class_taxonomy=tax,
        provider=fake_vlm_provider,
        app_home=app_home,
        project_id="proj-custom-77",
        module_type="crystalline_silicon",
    )
    assert res["analysed_count"] == 1
    assert res["suggested_change_count"] == 1
    joined_text = "\n".join(captured_prompt_texts)
    assert "Bengaluru Site Glare & Substring Rule" in joined_text
    assert "Site PV module technology: crystalline_silicon" in joined_text
    assert "T_max: 61.4C" in joined_text
    assert "T_peer_min: 48.2C" in joined_text
    assert "Delta_T: 13.2C" in joined_text
    assert "triangulated_frames: 2" in joined_text


def test_project_wide_vlm_sft_export_without_job_id_and_winter_flir_and_seq_ingest(tmp_path: Path) -> None:
    from thermoai.auth import required_role_for_request
    from thermoai.flir_radiometry import _parse_temp_string
    from thermoai.hybrid_pipeline import export_vlm_sft_and_rag_package
    from thermoai.inference_paths import discover_raw_image_paths
    from thermoai.ingest import inspect_asset, read_asset_window
    from thermoai.retention import cleanup_managed_artifacts
    from thermoai.store import SQLiteStore
    from thermoai.vlm_review import encode_crop_jpeg_bytes

    # 1. Winter sub-zero & 0.0°C FLIR ExifTool temperature parsing
    assert _parse_temp_string(-14.5) == -14.5
    assert _parse_temp_string(0.0) == 0.0
    assert abs(_parse_temp_string(293.15) - 20.0) < 1e-6
    assert abs(_parse_temp_string("263.15 K") - (-10.0)) < 1e-6

    # 2. Standalone .fff and multi-frame .seq discovery, ingest, window read, and VLM crop encoding
    seq_dir = tmp_path / "seq_batch"
    seq_dir.mkdir()
    two_frame_seq = seq_dir / "capture.seq"
    two_frame_seq.write_bytes(_make_fff_frame_bytes(36.0) + _make_fff_frame_bytes(42.0))
    discovered = discover_raw_image_paths(seq_dir)
    assert len(discovered) == 2
    info = inspect_asset(discovered[0], calculate_hash=False)
    assert info.kind == "image" and info.width == 40 and info.height == 32
    win_px, win_valid = read_asset_window(discovered[0], 0, 0, 20, 16, kind=info.kind)
    assert win_px.shape == (16, 20) and bool(win_valid.all())
    crop_jpg, bounds = encode_crop_jpeg_bytes(discovered[0], {"polygon": [[8, 8], [24, 8], [24, 22], [8, 22]]})
    assert len(crop_jpg) > 64 and bounds.width > 0

    # 3. Project-wide export_vlm_sft_and_rag_package(job_id=None) works via store.list_jobs()
    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    proj = store.ensure_default_project()
    pid = proj["id"]
    aid = store.register_asset(pid, {"path": str(discovered[0]), "kind": "image", "width": 40, "height": 32})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-projwide-01"
    store.create_job(jid, pid, rid, "inference", {"mode": "standalone_thermal_batch", "module_type": "crystalline_silicon"})
    store.persist_inference_result(jid, {
        "assets": [{
            "asset_id": aid, "asset_path": str(discovered[0]), "coordinate_space": "image_pixels", "width": 40, "height": 32,
            "detections": [{"id": "det-fff-1", "class_index": 1, "class_id": 101, "confidence": 0.91, "review_status": "confirmed", "polygon": [[8, 8], [24, 8], [24, 22], [8, 22]]}],
        }]
    })
    store.update_job(jid, status="completed", phase="completed")
    store.review_detection("det-fff-1", {"status": "confirmed", "notes": "Confirmed on FFF frame"})

    sft_zip = export_vlm_sft_and_rag_package(store=store, app_home=app_home, project_id=pid, job_id=None)
    assert sft_zip.is_file()
    with zipfile.ZipFile(sft_zip, "r") as zf:
        assert "images/sample_00001.jpg" in set(zf.namelist())

    # 4. Managed retention cleans old unreferenced uploads/complete/*_extracted directories created from .zip uploads
    uploads_complete = app_home / "uploads" / "complete"
    uploads_complete.mkdir(parents=True)
    uploaded_zip = uploads_complete / ("a" * 32 + "_flight.zip")
    img_buf = io.BytesIO()
    Image.new("RGB", (32, 32), (90, 90, 90)).save(img_buf, format="JPEG")
    with zipfile.ZipFile(uploaded_zip, "w") as zf:
        zf.writestr("frame1.jpg", img_buf.getvalue())
    extracted_paths = discover_raw_image_paths(uploaded_zip)
    extracted_folder = extracted_paths[0].parent
    assert (extracted_folder / ".solarpv-completed-upload").is_file()
    old_ts = (datetime.now(timezone.utc) - timedelta(days=120)).timestamp()
    for p in [uploaded_zip, extracted_folder, *extracted_folder.rglob("*")]:
        os.utime(p, (old_ts, old_ts))
    rep = cleanup_managed_artifacts(app_home, store, completed_upload_retention_days=90)
    assert not uploaded_zip.exists()
    assert not extracted_folder.exists()
    assert str(extracted_folder) in rep["completed_uploads_removed"]

    # 5. Hosted RBAC allows reviewers to manage RAG rules
    assert required_role_for_request("POST", "/api/v1/vlm/rag/rules") == "reviewer"
    assert required_role_for_request("DELETE", "/api/v1/vlm/rag/rules/site-123") == "reviewer"


def test_vlm_needs_review_only_filtering_and_multiturn_read_loop(tmp_path: Path) -> None:
    try:
        from fastapi.testclient import TestClient
    except Exception:
        return
    import uuid
    import thermoai.ai_provider
    from thermoai.api import create_app

    app_home = tmp_path / "vlm_api_home"
    app_home.mkdir()
    app = create_app(app_home / "app.sqlite3")
    store = app.state.store
    proj = store.ensure_default_project()
    img_path = app_home / "panel.png"
    Image.new("RGB", (200, 200), (100, 100, 100)).save(img_path)
    aid = store.register_asset(proj["id"], {"path": str(img_path), "kind": "image", "width": 200, "height": 200})
    rid = store.create_run(proj["id"], "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-vlm-filter-01"
    store.create_job(jid, proj["id"], rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    store.persist_inference_result(jid, {
        "assets": [{
            "asset_id": aid, "asset_path": str(img_path), "coordinate_space": "image_pixels", "width": 200, "height": 200,
            "detections": [
                {"id": "det-confirmed-1", "class_index": 1, "class_id": 101, "confidence": 0.96, "review_status": "confirmed", "polygon": [[10, 10], [50, 10], [50, 50], [10, 50]]},
                {"id": "det-needs-2", "class_index": 1, "class_id": 101, "confidence": 0.52, "review_status": "needs_review", "delta_t_c": 7.4, "polygon": [[80, 80], [130, 80], [130, 130], [80, 130]]},
            ],
        }]
    })
    store.review_detection("det-confirmed-1", {"status": "confirmed", "notes": "Already 3-frame confirmed"})
    store.update_job(jid, status="completed", phase="completed")

    # Simulate a 3-step VLM turn in ONE HTTP request:
    # Round 1: VLM calls list_detections(job_id) -> receives ONLY det-needs-2 (review_status='needs_review' default!)
    # Round 2: VLM passes BOTH ["det-confirmed-1", "det-needs-2"] to analyze_detection_patterns -> backend skips det-confirmed-1 and only sends det-needs-2 crop!
    # Round 3: VLM stages batch_review_detections for det-needs-2!
    call_step = {"n": 0}
    orig_chat = thermoai.ai_provider.chat

    def fake_multiturn_chat(messages, *, tools=None, **kwargs):
        # Direct VLM crop analyzer call has tools=None
        if not tools:
            user_blocks = messages[1]["content"]
            crop_imgs = [b for b in user_blocks if b.get("type") == "image_url"]
            assert len(crop_imgs) == 1, f"Expected ONLY 1 needs_review crop sent to VLM, got {len(crop_imgs)}"
            return {"content": json.dumps({"items": [{"detection_id": "det-needs-2", "matches_pattern": True, "pattern": "Real hotspot", "suggested_class": "Hotspot", "confidence": 0.91, "uncertain": False, "explanation": "Delta-T 7.4C hotspot"}]})}
        call_step["n"] += 1
        if call_step["n"] == 1:
            return {"content": "", "provider": "mock-vlm", "tool_calls": [{"function": {"name": "list_detections", "arguments": json.dumps({"job_id": jid})}}]}
        if call_step["n"] == 2:
            # Verify Round 1 observation only listed det-needs-2!
            assert '"det-needs-2"' in messages[-1]["content"]
            assert '"det-confirmed-1"' not in messages[-1]["content"]
            return {"content": "", "provider": "mock-vlm", "tool_calls": [{"function": {"name": "analyze_detection_patterns", "arguments": json.dumps({"job_id": jid, "detection_ids": ["det-confirmed-1", "det-needs-2"], "instruction": "Verify needs_review hotspot"})}}]}
        return {
            "content": "Triaged 1 needs_review detection (skipped 1 already-confirmed item) and staged confirmation.",
            "provider": "mock-vlm",
            "tool_calls": [{"function": {"name": "batch_review_detections", "arguments": json.dumps({"job_id": jid, "decisions": [{"detection_id": "det-needs-2", "status": "confirmed", "notes": "VLM + RAG verified"}]})}}],
        }

    thermoai.ai_provider.chat = fake_multiturn_chat
    try:
        client = TestClient(app)
        resp = client.post("/api/v1/train/ai/chat", json={
            "conversation_id": str(uuid.uuid4()),
            "messages": [{"role": "user", "content": "Triage the needs_review detections in this job."}],
            "attachment_ids": [],
            "ui_context": {"active_tab": "detection", "subtab": "vlm", "vlm_sidebar": "true"},
        })
        assert resp.status_code == 200
        data = resp.json()
        assert call_step["n"] == 3
        assert len(data["pending_actions"]) == 1
        assert data["pending_actions"][0]["tool"] == "batch_review_detections"
        an_res = [r["result"] for r in data["tool_results"] if r["tool"] == "analyze_detection_patterns"][0]
        assert an_res["analysed_count"] == 1
        assert an_res["skipped_already_reviewed_count"] == 1
    finally:
        thermoai.ai_provider.chat = orig_chat
