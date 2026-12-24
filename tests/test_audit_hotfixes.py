"""Regression tests for v2.9.4 and v2.9.5 audit hotfixes."""
from __future__ import annotations

import io
import sys
import threading
import types
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import create_autospec

import numpy as np
import pytest
from fastapi.testclient import TestClient


def test_object_storage_s3_uses_endpoint_url(monkeypatch):
    from thermoai.object_storage import S3ObjectStorage

    S3ObjectStorage._client_cache.clear()
    captured = {}

    def fake_client(service, **kwargs):
        captured["service"] = service
        captured["kwargs"] = kwargs
        return SimpleNamespace()

    monkeypatch.setenv("S3_ENDPOINT_URL", "http://127.0.0.1:9000")
    monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(client=fake_client))
    storage = S3ObjectStorage()
    storage._s3()
    assert captured == {"service": "s3", "kwargs": {"endpoint_url": "http://127.0.0.1:9000"}}
    S3ObjectStorage._client_cache.clear()


def test_email_test_endpoint_calls_send_with_keyword_home(tmp_path, monkeypatch):
    from thermoai import email_delivery
    from thermoai.api import create_app

    calls = []

    def fake_send(payload, job_id, key, *, home=None):
        calls.append((payload, job_id, key, home))

    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path))
    monkeypatch.setenv("SOLARPV_EMAIL_ENABLED", "1")
    monkeypatch.setattr(email_delivery, "send", create_autospec(email_delivery.send, spec_set=True, side_effect=fake_send))
    app = create_app(tmp_path / "app.sqlite3")
    with TestClient(app) as client:
        resp = client.post("/api/v1/system/email/test")
    assert resp.status_code == 200
    assert resp.json() == {"sent": True}
    assert len(calls) == 1
    assert calls[0][0] is None and calls[0][1] == "test" and calls[0][3] == tmp_path


def test_reviewer_rbac_allows_exclude_and_undo():
    from thermoai.auth import required_role_for_request

    assert required_role_for_request("POST", "/api/v1/detections/det-1/exclude") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/detections/det-1/undo") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/detections/det-1/review") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/plugin/detections/det-1/review") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/detections/det-1/delete-all") == "operator"


def test_health_endpoint_reports_v2_taxonomy_profile(tmp_path, monkeypatch):
    from thermoai.api import create_app
    from thermoai.config import load_class_map

    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path))
    app = create_app(tmp_path / "app.sqlite3")
    with TestClient(app) as client:
        resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["profile"] == load_class_map().profile


def test_poll_training_queue_hydrates_request_and_heartbeat_method(tmp_path, monkeypatch):
    import run_training_worker
    from thermoai import training_job_runner
    from thermoai.store import SQLiteStore

    db_path = tmp_path / "app.sqlite3"
    store = SQLiteStore(db_path)
    proj = store.create_project("Poll Test")
    job_id = "job_poll_1"
    run_id = store.create_run(proj["id"], "training", {})
    store.create_job(
        job_id,
        proj["id"],
        run_id,
        "training",
        {"dataset_parent": str(tmp_path), "epochs": 5},
    )

    stop_event = threading.Event()
    observed = {}

    def fake_execute(req, *, services, http_exception_cls):
        observed["epochs"] = req.epochs
        observed["run_id"] = services.context.run_id
        observed["cancel_file"] = services.context.cancel_file
        observed["pause_file"] = services.context.pause_file
        observed["heartbeat_ok"] = store.heartbeat_worker_claim(job_id, services.context.dispatch_owner)
        stop_event.set()
        return {"status": "completed"}

    monkeypatch.setattr(training_job_runner, "execute_training_job", fake_execute)
    rc = run_training_worker._poll_training_queue(str(db_path), str(tmp_path), 0.2, stop_event)
    assert rc == 0
    assert observed["epochs"] == 5
    assert observed["run_id"] == run_id
    assert observed["cancel_file"].endswith(f"{job_id}.cancel")
    assert observed["pause_file"].endswith(f"{job_id}.pause")
    assert observed["heartbeat_ok"] is True


def test_yolo26_build_model_reattaches_se_from_yaml_flag(tmp_path, monkeypatch):
    from thermoai import yolo26_obb
    from thermoai.config import load_class_map

    monkeypatch.setattr(yolo26_obb, "resolve_yolo26_obb_yaml", lambda variant: (tmp_path / "stub.yaml", "test"))  # Isolate optional runtime.
    ckpt = tmp_path / "dummy.pt"
    ckpt.write_bytes(b"pt")
    attached = []

    fake_inner = SimpleNamespace(
        names={i: info["name"] for i, info in load_class_map().model_by_index.items()},
        yaml={"scale": "m", "se_attention": True},
        model=[SimpleNamespace()],
    )
    fake_yolo = SimpleNamespace(model=fake_inner, ckpt={"train_args": {"imgsz": 640}})
    adapter = yolo26_obb.YOLO26OBBAdapter(yolo26_obb.YOLO26OBBConfig(se_attention=False), class_map=load_class_map())
    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=lambda *a, **kw: fake_yolo))
    monkeypatch.setattr(yolo26_obb, "attach_se_attention", lambda m, **kw: attached.append(m) or True)
    adapter.build_model(weights=ckpt)
    assert len(attached) == 1


def test_qgis_plugin_manifest_upload_and_review_lifecycle(tmp_path, monkeypatch):
    from thermoai.api import create_app

    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path))
    app = create_app(tmp_path / "app.sqlite3")
    store = app.state.store
    proj = store.ensure_default_project()
    run_id = store.create_run(proj["id"], "images_only_batch", {})
    img_file = tmp_path / "panel.jpg"
    img_file.write_bytes(b"jpegdata")
    asset_id = store.register_asset(proj["id"], {"path": str(img_file), "coordinate_space": "image_pixels"})
    store.link_run_asset(run_id, asset_id, "inference_input")
    with store.transaction() as conn:
        conn.execute(
            "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,measurement_json,notes,review_status,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            ("det-qgis-1", run_id, asset_id, 1, 102, 0.92, '{"polygon":[[0,0],[10,0],[10,10],[0,10]]}', "{}", "", "needs_review", "2026-12-16T00:00:00Z"),
        )

    with TestClient(app) as client:
        manifest = client.get("/api/v1/plugin/manifest")
        assert manifest.status_code == 200
        assert manifest.json()["class_count"] == 41

        boundary = "----SolarPVTestBoundary98765"
        body = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="kind"\r\n\r\n'
            "orthomosaic\r\n"
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="site_map.geotiff"\r\n'
            "Content-Type: image/tiff\r\n\r\n"
            "FAKE_TIFF_PAYLOAD_BYTES"
            f"\r\n--{boundary}--\r\n"
        ).encode("latin-1")
        up_mp = client.post(
            "/api/v1/plugin/upload",
            content=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        assert up_mp.status_code == 201
        mp_json = up_mp.json()
        assert mp_json["filename"] == "site_map.tiff"
        assert mp_json["kind"] == "orthomosaic"
        assert Path(mp_json["path"]).read_bytes() == b"FAKE_TIFF_PAYLOAD_BYTES"

        up_raw = client.post(
            "/api/v1/plugin/upload",
            content=b"RAW_JPEG_DATA",
            headers={"Content-Type": "application/octet-stream", "X-Filename": "frame01.jpg"},
        )
        assert up_raw.status_code == 201
        assert up_raw.json()["kind"] == "image"

        rev_approve = client.post(
            "/api/v1/plugin/detections/det-qgis-1/review",
            json={"action": "approve", "notes": "Verified in QGIS"},
        )
        assert rev_approve.status_code == 200

        rev_exclude = client.post(
            "/api/v1/plugin/detections/det-qgis-1/review",
            json={"action": "exclude"},
        )
        assert rev_exclude.status_code == 200
        assert rev_exclude.json()["excluded"] is True

        rev_undo = client.post(
            "/api/v1/plugin/detections/det-qgis-1/review",
            json={"action": "undo"},
        )
        assert rev_undo.status_code == 200
        assert rev_undo.json()["restored"]["excluded"] is False


def test_discover_raw_image_paths_extracts_zip_safely(tmp_path):
    from thermoai.inference_paths import discover_raw_image_paths

    bundle = tmp_path / "flight_frames.zip"
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr("sub/img_02.jpg", b"jpeg-2")
        zf.writestr("img_01.png", b"png-1")
        zf.writestr("../escape.jpg", b"blocked")
        zf.writestr("notes.txt", b"ignored")

    discovered = discover_raw_image_paths(bundle)
    assert [p.name for p in discovered] == ["img_01.png", "img_02.jpg"]
    assert not (tmp_path / "escape.jpg").exists()


def test_radiometry_scales_super_resolution_visual_polygons(tmp_path, monkeypatch):
    from PIL import Image
    from thermoai import radiometry

    img_path = tmp_path / "dji_superres.jpg"
    Image.new("RGB", (1280, 1024), color=(120, 120, 120)).save(img_path)

    celsius = np.full((512, 640), 32.0, dtype=np.float32)
    celsius[350:380, 450:480] = 62.0
    monkeypatch.setattr(radiometry, "extract_celsius_map", lambda *_a, **_kw: (celsius, "radiometric_calibrated"))

    det = SimpleNamespace(polygon=[(900.0, 700.0), (960.0, 700.0), (960.0, 760.0), (900.0, 760.0)])
    metrics = radiometry.measure_raw_frame_temperatures(img_path, [det])
    assert len(metrics) == 1
    assert metrics[0]["t_max_c"] == pytest.approx(62.0)
    assert metrics[0]["t_ref_c"] == pytest.approx(32.0)
    assert metrics[0]["delta_t_c"] == pytest.approx(30.0)


def test_email_enqueue_resolves_option3_image_detection_zip(tmp_path):
    from thermoai import email_delivery as mail

    proj_id = "proj-opt3"
    exports_dir = tmp_path / "projects" / proj_id / "exports"
    exports_dir.mkdir(parents=True)
    archive = exports_dir / "batch_12345678_image_detections.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("summary.json", "{}")
    archive.write_bytes(buf.getvalue())

    result = {
        "assets": [{"coordinate_space": "image_pixels", "detections": [{"id": "d1"}]}],
        "image_detection_zip": {"storage_name": archive.name, "file_name": "batch.zip"},
    }
    delivery_id = mail.enqueue(tmp_path, "job-opt3", result, project_id=proj_id)
    assert delivery_id == "auto-job-opt3"
    assert mail.history(tmp_path)[0]["state"] == "queued"


def test_backup_restore_rolls_back_existing_vlm_db_on_post_apply_failure(tmp_path, monkeypatch):
    from thermoai import backup
    from thermoai.store import SQLiteStore
    from thermoai.vlm_review import VLMReviewLedger

    src_home = tmp_path / "src_home"
    src_home.mkdir()
    src_store = SQLiteStore(src_home / "app.sqlite3")
    archive = backup.create_backup_file(src_store, src_home, tmp_path / "pre_vlm_backup.zip")

    dst_home = tmp_path / "dst_home"
    dst_home.mkdir()
    dst_store = SQLiteStore(dst_home / "app.sqlite3")
    import uuid
    vlm_path = dst_home / backup.VLM_DB_NAME
    ledger = VLMReviewLedger(vlm_path)
    conv_uuid = str(uuid.uuid4())
    sample_changes = [{"detection_id": "d-1", "class_index": 2, "expected_class_index": 1}]
    prop_id = ledger.create(conversation_id=conv_uuid, job_id="job-1", changes=sample_changes)
    assert prop_id is not None and vlm_path.is_file()

    real_check = backup._check_database
    calls = {"n": 0}

    def fail_final_check(path, *, allow_older_schema=False):
        calls["n"] += 1
        if calls["n"] >= 3 and Path(path) == dst_store.path:
            raise backup.BackupError("Simulated post-apply validation failure")
        return real_check(path, allow_older_schema=allow_older_schema)

    monkeypatch.setattr(backup, "_check_database", fail_final_check)
    with pytest.raises(backup.BackupError, match="Simulated post-apply validation failure"):
        backup.restore_backup_file(dst_store, dst_home, archive)

    assert vlm_path.is_file()
    restored_ledger = VLMReviewLedger(vlm_path)
    restored_ledger.validate(prop_id, conversation_id=conv_uuid, job_id="job-1", changes=sample_changes)
