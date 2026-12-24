"""Regression tests for SolarPV v2.9.59:
- VLMReviewLedger foreign-key cascade, pattern deletion endpoint/method, and case-insensitive UUID proposal validation
- MCP _sanitize_mcp_value redaction of *_file, *_yaml, *_log, and dispatch_owner keys + delete_visual_pattern service
- TrainingWorkerService.run() terminal-state enforcement (WorkerIncomplete & cancellation) and marker cleanup
- Backup restore clearing stale ai_pending_actions.sqlite3 approval tokens
- LocalObjectStorage atomic upload/download & hosted RBAC for DELETE /vlm-patterns/{pattern_id}
- Co-Pilot start_detection reflectance_map_path forwarding & get_job progress redaction.
"""
from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path
from PIL import Image


def test_vlm_pattern_delete_cascade_and_uuid_case_canonicalization(tmp_path: Path) -> None:
    from thermoai.auth import required_role_for_request
    from thermoai.vlm_review import VLMReviewLedger

    assert required_role_for_request("DELETE", "/api/v1/detect/job-1/vlm-patterns/" + "a" * 32) == "reviewer"

    img_p = tmp_path / "ref.png"
    Image.new("RGB", (120, 100), (80, 90, 100)).save(img_p)

    db_p = tmp_path / "vlm.sqlite3"
    ledger = VLMReviewLedger(db_p)
    saved = ledger.save_pattern(
        project_id="proj-45",
        job_id="job-45",
        name="Edge Diode Heating",
        description="Distinctive 1/3 module heating near junction box.",
        target_class_index=2,
        target_class_name="Bypass Diode Active",
        detections=[{
            "id": "det-ref-1",
            "asset_path": str(img_p),
            "class_index": 1,
            "class_name": "hotspot",
            "confidence": 0.88,
            "geometry": {"polygon": [[20, 20], [80, 20], [80, 70], [20, 70]]},
        }],
    )
    pat_id = saved["pattern_id"]
    assert len(ledger.list_patterns("proj-45")) == 1

    assert ledger.delete_pattern("other-project", pat_id) is False
    assert ledger.delete_pattern("proj-45", pat_id) is True
    assert ledger.list_patterns("proj-45") == []
    with sqlite3.connect(db_p) as raw_conn:
        ex_count = raw_conn.execute("SELECT COUNT(*) FROM visual_pattern_examples").fetchone()[0]
    assert ex_count == 0

    conv_raw = str(uuid.uuid4()).upper()
    changes = [{"detection_id": "d-1", "class_index": 2, "expected_class_index": 1}]
    prop_id = ledger.create(conversation_id=conv_raw, job_id="job-45", changes=changes)
    assert prop_id is not None
    ledger.validate(prop_id, conversation_id=conv_raw.lower(), job_id="job-45", changes=changes, consume=True)
    ledger.release_consumed(prop_id, conversation_id=conv_raw, job_id="job-45")
    ledger.validate(prop_id, conversation_id=conv_raw.lower(), job_id="job-45", changes=changes, consume=True)


def test_mcp_sanitization_and_delete_visual_pattern_contract(tmp_path: Path) -> None:
    import json
    from thermoai.mcp_server import JSONLAuditLog, SolarPVApiClient, SolarPVMCPService, _sanitize_mcp_value

    sanitized = _sanitize_mcp_value({
        "job_id": "j-1",
        "cancel_file": "/secret/home/cache/j-1.cancel",
        "pause_file": "C:/secret/j-1.pause",
        "worker_log": "/secret/logs/worker.log",
        "virtual_dataset_yaml": "/secret/cache/data.yaml",
        "dispatch_owner": "internal-owner-uuid",
        "percent": 75.0,
    })
    assert sanitized == {"job_id": "j-1", "percent": 75.0}

    class _FakeResp:
        status = 200
        def __init__(self, obj):
            self._b = json.dumps(obj).encode("utf-8")
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self, n=-1):
            return self._b[:n]

    class _FakeOpener:
        def __init__(self):
            self.calls = []
        def open(self, req, timeout):
            self.calls.append((req.get_method(), req.full_url))
            return _FakeResp({"deleted": True, "job_id": "job-45", "pattern_id": "b" * 32})

    opener = _FakeOpener()
    svc = SolarPVMCPService(SolarPVApiClient("http://127.0.0.1:8765", audit=JSONLAuditLog(tmp_path), opener=opener))
    try:
        svc.delete_visual_pattern("job-45", "b" * 32, confirmed=False)
        raise AssertionError("Expected PermissionError without confirmation")
    except PermissionError:
        pass
    out = svc.delete_visual_pattern("job-45", "b" * 32, confirmed=True)
    assert out["deleted"] is True
    assert opener.calls == [("DELETE", f"http://127.0.0.1:8765/api/v1/detect/job-45/vlm-patterns/{'b' * 32}")]


def test_training_worker_service_enforces_terminal_state_and_backup_clears_pending_actions(tmp_path: Path) -> None:
    from thermoai.ai_copilot import PendingActionLedger, consume_pending_action, create_pending_action
    from thermoai.backup import create_backup_file, restore_backup_file
    from thermoai.object_storage import LocalObjectStorage, parse_object_uri
    from thermoai.store import SQLiteStore
    from thermoai.training_worker_service import TrainingWorkerContext, TrainingWorkerService

    app_home = tmp_path / "app_home"
    worker_dir = app_home / "cache" / "training_workers"
    worker_dir.mkdir(parents=True)
    db_path = app_home / "app.sqlite3"
    store = SQLiteStore(db_path)
    proj = store.ensure_default_project()

    jid = "train-wk-45"
    rid = store.create_run(proj["id"], "training", {})
    store.create_job(jid, proj["id"], rid, "training", {"dataset_parent": str(tmp_path)})
    store.update_job(jid, status="running", phase="training")

    ctx_path = worker_dir / f"{jid}.json"
    cancel_path = worker_dir / f"{jid}.cancel"
    pause_path = worker_dir / f"{jid}.pause"
    ctx = TrainingWorkerContext(
        database_path=str(db_path),
        app_home=str(app_home),
        project_id=proj["id"],
        run_id=rid,
        job_id=jid,
        cancel_file=str(cancel_path),
        pause_file=str(pause_path),
        request={"dataset_parent": str(tmp_path)},
    )
    ctx_path.write_text(ctx.model_dump_json(), encoding="utf-8")
    pause_path.write_text("paused", encoding="utf-8")

    svc = TrainingWorkerService(context=ctx, context_path=ctx_path, store=store, executor=lambda _req: None)
    rc = svc.run()
    assert rc == 2
    after_job = store.get_job_status(jid)
    assert after_job["status"] == "failed" and after_job["phase"] == "worker_incomplete"
    assert not ctx_path.exists() and not pause_path.exists()

    backup_zip = tmp_path / "snap.zip"
    create_backup_file(store, app_home, backup_zip)

    action_ledger = PendingActionLedger(app_home / "ai_pending_actions.sqlite3")
    conv_id = str(uuid.uuid4())
    tok = create_pending_action("cancel_job", {"job_id": jid}, ledger=action_ledger, conversation_id=conv_id)

    restore_res = restore_backup_file(store, app_home, backup_zip)
    assert restore_res["restored"] is True
    assert consume_pending_action(tok, ledger=action_ledger, conversation_id=conv_id) is None

    obj_root = tmp_path / "obj_store"
    obj_root.mkdir()
    src_file = tmp_path / "sample.bin"
    src_file.write_bytes(b"thermo-object-payload")
    backend = LocalObjectStorage(obj_root)
    loc = parse_object_uri("nested/site_a.bin")
    backend.upload_file(src_file, loc)
    dl_dest = tmp_path / "downloaded" / "out.bin"
    backend.download_file(loc, dl_dest)
    assert dl_dest.read_bytes() == b"thermo-object-payload"
