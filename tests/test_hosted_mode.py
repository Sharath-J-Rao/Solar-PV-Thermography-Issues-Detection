from __future__ import annotations

from fastapi.testclient import TestClient

from thermoai.api import create_app


def _hosted_app(tmp_path, monkeypatch):
    data_root = tmp_path / "hosted-data"
    data_root.mkdir()
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "hosted")
    monkeypatch.setenv("SOLARPV_DATA_ROOT", str(data_root))
    monkeypatch.setenv("SOLARPV_API_TOKEN", "t" * 48)
    monkeypatch.setenv("SOLARPV_ALLOWED_HOSTS", "testserver")
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app-home"))
    app = create_app(tmp_path / "app-home" / "solar.sqlite3")
    return app, data_root


def test_hosted_mode_requires_bearer_auth_for_api_but_keeps_health_public(tmp_path, monkeypatch):
    app, _data_root = _hosted_app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        assert client.get("/api/v1/healthz").status_code == 200
        assert client.get("/api/v1/projects").status_code == 401
        response = client.get("/api/v1/projects", headers={"Authorization": "Bearer " + "t" * 48})
        assert response.status_code == 200, response.text


def test_hosted_mode_rejects_absolute_paths_outside_data_root(tmp_path, monkeypatch):
    app, _data_root = _hosted_app(tmp_path, monkeypatch)
    headers = {"Authorization": "Bearer " + "t" * 48}
    with TestClient(app) as client:
        response = client.put("/api/v1/labels/label", json={
            "root": str(tmp_path / "outside"), "image": "sample.png", "text": "",
        }, headers=headers)
    assert response.status_code == 403
    assert "outside SOLARPV_DATA_ROOT" in response.json()["detail"]


def test_hosted_mode_allows_paths_inside_data_root(tmp_path, monkeypatch):
    app, data_root = _hosted_app(tmp_path, monkeypatch)
    allowed = data_root / "project"
    allowed.mkdir()
    headers = {"Authorization": "Bearer " + "t" * 48}
    with TestClient(app) as client:
        response = client.post("/api/v1/labels/open", json={"root": str(allowed)}, headers=headers)
    assert response.status_code == 200, response.text


def test_hosted_mode_requires_all_security_environment_values(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "hosted")
    monkeypatch.delenv("SOLARPV_DATA_ROOT", raising=False)
    monkeypatch.delenv("SOLARPV_API_TOKEN", raising=False)
    monkeypatch.delenv("SOLARPV_ALLOWED_HOSTS", raising=False)
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app"))
    import pytest
    with pytest.raises(RuntimeError, match="Hosted mode requires"):
        create_app(tmp_path / "app" / "solar.sqlite3")

def test_hosted_ai_copilot_is_disabled_by_default_without_affecting_training(tmp_path, monkeypatch):
    app, _data_root = _hosted_app(tmp_path, monkeypatch)
    headers = {"Authorization": "Bearer " + "t" * 48}
    with TestClient(app) as client:
        assert client.post("/api/v1/train/ai/chat", json={}, headers=headers).status_code == 404
        assert client.post("/api/v1/train/ai/attachments", headers=headers).status_code == 404
        assert client.get("/", headers=headers).status_code == 200
        html = client.get("/").text
        assert '"aiCopilotEnabled": false' in html
        assert 'AI_COPILOT_ENABLED ? ["ai"] : []' in html
        assert 'AI_COPILOT_ENABLED || sec.id !== "AI_COPILOT"' in html


def test_hosted_ai_copilot_flag_enables_routes_and_existing_ui(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_ENABLE_AI_COPILOT", "true")
    app, _data_root = _hosted_app(tmp_path, monkeypatch)
    headers = {"Authorization": "Bearer " + "t" * 48}
    with TestClient(app) as client:
        assert client.post("/api/v1/train/ai/chat", json={}, headers=headers).status_code == 422
        assert client.post("/api/v1/train/ai/attachments", headers=headers).status_code == 415
        html = client.get("/").text
        assert 'data-tab="ai" title="AI Co-Pilot and MCP connector" hidden' not in html


def test_invalid_ai_feature_flag_fails_closed(tmp_path, monkeypatch):
    import pytest

    monkeypatch.setenv("SOLARPV_ENABLE_AI_COPILOT", "ambiguous")
    with pytest.raises(RuntimeError, match="SOLARPV_ENABLE_AI_COPILOT"):
        _hosted_app(tmp_path, monkeypatch)


def test_external_inference_dispatch_keeps_queued_job_for_independent_worker(tmp_path, monkeypatch):
    """Hosted API creates a durable queue item without starting a local GPU process."""
    from PIL import Image
    import subprocess

    monkeypatch.setenv("SOLARPV_INFERENCE_DISPATCH_MODE", "external")
    app, data_root = _hosted_app(tmp_path, monkeypatch)
    raw_folder = data_root / "thermal"
    raw_folder.mkdir()
    Image.new("RGB", (64, 64)).save(raw_folder / "frame.png")
    weights = data_root / "model.pt"
    weights.write_bytes(b"unvalidated model - worker will validate")

    def refuse_local_worker(*_args, **_kwargs):
        raise AssertionError("External inference must not spawn a local worker")

    monkeypatch.setattr(subprocess, "Popen", refuse_local_worker)
    headers = {"Authorization": "Bearer " + "t" * 48}
    with TestClient(app) as client:
        response = client.post("/api/v1/detect", json={
            "mode": "standalone_thermal_batch", "module_type": "other",
            "raw_folder_path": str(raw_folder), "weights_path": str(weights),
        }, headers=headers)
        assert response.status_code == 202, response.text
        payload = response.json()
        assert payload["status"] == "queued"
        assert payload["worker_pid"] is None
        assert payload["worker_mode"] == "external_polling"
        latest = client.get(f"/api/v1/detect/{payload['job_id']}/status", headers=headers)
        assert latest.status_code == 200
        assert latest.json()["status"] == "queued"
    claimed = app.state.store.claim_queued_worker_job("inference", "independent-worker")
    assert claimed == payload["job_id"]
    assert app.state.store.claim_queued_worker_job("inference", "competing-worker") is None


def test_external_dispatch_rejected_in_desktop_and_unknown_modes(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setenv("SOLARPV_INFERENCE_DISPATCH_MODE", "external")
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    with pytest.raises(RuntimeError, match="requires hosted"):
        create_app(tmp_path / "desktop" / "app.sqlite3")
    monkeypatch.setenv("SOLARPV_INFERENCE_DISPATCH_MODE", "insecure")
    with pytest.raises(RuntimeError, match="DISPATCH_MODE"):
        create_app(tmp_path / "desktop" / "app.sqlite3")


def test_external_queued_inference_survives_api_restart_and_can_be_cancelled(tmp_path):
    """Queue restart/claim/cancel use durable state; not a local process identity."""
    from thermoai.job_lifecycle import JobLifecycleService
    from thermoai.store import SQLiteStore

    store = SQLiteStore(tmp_path / "app.sqlite3")
    project = store.ensure_default_project()
    store.create_job("waiting-job", project["id"], None, "inference", {})
    assert store.recover_interrupted_jobs(preserve_queued_inference=True) == 0
    assert store.get_job_status("waiting-job")["status"] == "queued"
    result = JobLifecycleService(store=store, app_home=tmp_path).cancel("waiting-job")
    assert result["status"] == "cancelled"
    assert store.get_job_status("waiting-job")["status"] == "cancelled"
    assert store.claim_queued_worker_job("inference", "different-process") is None
    assert not (tmp_path / "cache" / "inference_workers" / "waiting-job.cancel").exists()


def test_hosted_raster_preview_stays_in_data_root(tmp_path, monkeypatch):
    """Authenticated image previews must not bypass hosted file confinement."""
    from PIL import Image

    app, root = _hosted_app(tmp_path, monkeypatch)
    within = root / "allowed.png"
    outside = tmp_path / "outside.png"
    Image.new("RGB", (32, 32), (50, 100, 150)).save(within)
    Image.new("RGB", (32, 32), (50, 100, 150)).save(outside)
    headers = {"Authorization": "Bearer " + "t" * 48}

    with TestClient(app) as client:
        assert client.get("/api/v1/image", params={"path": str(within)}).status_code == 401
        good = client.get("/api/v1/image", params={"path": str(within)}, headers=headers)
        assert good.status_code == 200, good.text[:400] if good.status_code != 200 else ""
        assert good.headers["content-type"].startswith("image/jpeg")
        escaped = client.get("/api/v1/image", params={"path": str(outside)}, headers=headers)
        assert escaped.status_code == 403, escaped.text


def test_hosted_queue_endpoint_dedup_and_cancel(tmp_path, monkeypatch):
    """Multiple browser submissions queue once, report positions and cancel safely."""
    from PIL import Image
    import subprocess

    monkeypatch.setenv("SOLARPV_INFERENCE_DISPATCH_MODE", "external")
    app, data_root = _hosted_app(tmp_path, monkeypatch)
    raw = data_root / "frames"
    raw.mkdir()
    Image.new("RGB", (64, 64)).save(raw / "frame.png")
    weights = data_root / "model.pt"
    weights.write_bytes(b"validated by independent worker")

    def no_process(*_args, **_kwargs):
        raise AssertionError("External API must not start the local inference worker")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    token = {"Authorization": "Bearer " + "t" * 48}
    submission = {
        "mode": "standalone_thermal_batch", "module_type": "other",
        "raw_folder_path": str(raw), "weights_path": str(weights),
    }
    with TestClient(app) as client:
        assert client.get("/api/v1/queue/accelerator").status_code == 401
        first = client.post("/api/v1/detect", json=submission, headers=token)
        assert first.status_code == 202, first.text
        first_job = first.json()["job_id"]
        assert first.json()["duplicate"] is False

        retry = client.post("/api/v1/detect", json=submission, headers=token)
        assert retry.status_code == 202, retry.text
        assert retry.json()["job_id"] == first_job
        assert retry.json()["run_id"] == first.json()["run_id"]
        assert retry.json()["duplicate"] is True

        different = client.post(
            "/api/v1/detect", json={**submission, "conf": 0.6}, headers=token
        )
        assert different.status_code == 202, different.text
        assert different.json()["job_id"] != first_job

        # A new checkpoint at the same path is NOT the same inference request,
        # even if all visible input settings are identical.
        weights.write_bytes(b"new validated model version from a subsequent run")
        new_model = client.post("/api/v1/detect", json=submission, headers=token)
        assert new_model.status_code == 202, new_model.text
        assert new_model.json()["duplicate"] is False
        assert new_model.json()["job_id"] not in {first_job, different.json()["job_id"]}

        response = client.get("/api/v1/queue/accelerator", headers=token)
        assert response.status_code == 200, response.text
        queue = response.json()
        assert queue["queued_count"] == 3
        assert queue["running_count"] == 0
        assert [row["queue_position"] for row in queue["jobs"]] == [1, 2, 3]
        assert [row["job_id"] for row in queue["jobs"]] == [
            first_job, different.json()["job_id"], new_model.json()["job_id"]
        ]
        assert "request" not in queue["jobs"][0]
        assert "weights_path" not in str(queue)

        cancelled = client.post(
            "/api/v1/jobs/" + first_job + "/cancel", json={}, headers=token
        )
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["status"] == "cancelled"
        after = client.get("/api/v1/queue/accelerator", headers=token).json()
        assert after["queued_count"] == 2
        assert after["jobs"][0]["job_id"] == different.json()["job_id"]
        assert after["jobs"][0]["queue_position"] == 1


def test_hosted_inference_waits_for_concurrent_admission(tmp_path, monkeypatch):
    """A temporarily busy API admission guard must queue instead of rejecting."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, Lock
    from PIL import Image

    monkeypatch.setenv("SOLARPV_INFERENCE_DISPATCH_MODE", "external")
    app, root = _hosted_app(tmp_path, monkeypatch)
    frames = root / "thermal"
    frames.mkdir()
    Image.new("RGB", (64, 64)).save(frames / "frame.png")
    weights = root / "model.pt"
    weights.write_bytes(b"worker validates this checkpoint")

    class TracedLock:
        def __init__(self):
            self.lock = Lock()
            self.waiting = Event()

        def acquire(self, *args, **kwargs):
            self.waiting.set()
            return self.lock.acquire(*args, **kwargs)

        def release(self):
            self.lock.release()

        def locked(self):
            return self.lock.locked()

    lock = TracedLock()
    app.state.detection_run_lock = lock
    lock.lock.acquire()
    try:
        with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                client.post, "/api/v1/detect",
                json={"mode": "standalone_thermal_batch", "module_type": "other",
                      "raw_folder_path": str(frames), "weights_path": str(weights)},
                headers={"Authorization": "Bearer " + "t" * 48},
            )
            assert lock.waiting.wait(10), "Inference request did not reach the admission guard"
            assert not future.done(), "A concurrent hosted request must wait, not fail immediately"
            lock.lock.release()
            result = future.result(timeout=20)
            assert result.status_code == 202, result.text
            assert result.json()["status"] == "queued"
    finally:
        if lock.lock.locked():
            lock.lock.release()
