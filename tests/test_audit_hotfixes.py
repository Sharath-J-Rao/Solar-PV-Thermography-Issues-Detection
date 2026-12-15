"""Regression tests for v2.9.4 audit hotfixes (CI, S3, email test, worker poll, RBAC, SE reload)."""
from __future__ import annotations

import sys
import threading
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import create_autospec

from fastapi.testclient import TestClient


def test_object_storage_s3_uses_endpoint_url(monkeypatch):
    from thermoai.object_storage import S3ObjectStorage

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
