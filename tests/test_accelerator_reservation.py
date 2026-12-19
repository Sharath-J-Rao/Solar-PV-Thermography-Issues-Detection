"""Regression tests for serialized accelerator start/export reservations."""
from __future__ import annotations

from fastapi.testclient import TestClient

from thermoai.api import create_app


def test_training_start_is_rejected_while_onnx_export_holds_accelerator_lock(tmp_path):
    app = create_app(tmp_path / "training-reservation.sqlite3")
    client = TestClient(app)
    assert app.state.detection_run_lock.acquire(blocking=False)
    try:
        response = client.post("/api/v1/train", json={})
    finally:
        app.state.detection_run_lock.release()

    assert response.status_code == 409
    assert app.state.store.get_latest_active_job("training") is None
    assert app.state.store.get_latest_active_job("inference") is None
    assert not app.state.training_run_lock.locked()


def test_inference_start_is_rejected_while_onnx_export_holds_accelerator_lock(tmp_path):
    app = create_app(tmp_path / "inference-reservation.sqlite3")
    client = TestClient(app)
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "frame.jpg").write_bytes(b"thermal-frame")
    weights = tmp_path / "model.pt"
    weights.write_bytes(b"test-checkpoint")

    assert app.state.detection_run_lock.acquire(blocking=False)
    try:
        response = client.post(
            "/api/v1/detect",
            json={
                "mode": "standalone_thermal_batch",
                "raw_folder_path": str(raw_dir),
                "weights_path": str(weights),
                "module_type": "other",
            },
        )
    finally:
        app.state.detection_run_lock.release()

    assert response.status_code == 409, response.text
    assert app.state.store.get_latest_active_job("training") is None
    assert app.state.store.get_latest_active_job("inference") is None


def test_onnx_export_rechecks_active_job_after_acquiring_reservation_locks(tmp_path, monkeypatch):
    app = create_app(tmp_path / "export-reservation.sqlite3")
    client = TestClient(app)
    weights = tmp_path / "model.pt"
    weights.write_bytes(b"test-checkpoint")
    output = tmp_path / "exports"
    output.mkdir()

    original = app.state.store.get_latest_active_job
    calls = {"training": 0, "inference": 0}

    def job_appears_after_initial_check(kind: str):
        calls[kind] += 1
        # The export route's first read sees idle; its second read occurs after
        # both reservation locks are held and must observe the newly reserved job.
        if calls[kind] >= 2 and kind == "training":
            return {"job_id": "racing-training-job", "kind": "training"}
        return None

    monkeypatch.setattr(app.state.store, "get_latest_active_job", job_appears_after_initial_check)
    response = client.post(
        "/api/v1/model/export-onnx",
        json={"weights_path": str(weights), "output_dir": str(output)},
    )

    assert response.status_code == 409, response.text
    assert not (output / "model.onnx").exists()
    assert not app.state.detection_run_lock.locked()
    assert not app.state.onnx_export_lock.locked()
    monkeypatch.setattr(app.state.store, "get_latest_active_job", original)
