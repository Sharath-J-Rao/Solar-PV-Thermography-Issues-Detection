from __future__ import annotations

from io import StringIO
from types import SimpleNamespace

import pytest

from thermoai.inference import registration_worker_count
from thermoai import inference_worker
from thermoai.worker_runtime import create_inference_runtime
from thermoai.worker_host import HeadlessWorkerHost


def test_framework_free_worker_host_exposes_state_without_http_methods():
    host = HeadlessWorkerHost("test")
    host.state.example = "ok"

    assert host.version == "test"
    assert host.state.example == "ok"
    for name in ("get", "post", "put", "patch", "delete", "options", "head",
                 "middleware", "on_event", "include_router"):
        assert not hasattr(host, name)


def test_headless_worker_runtime_does_not_construct_fastapi_or_routes(tmp_path):
    runtime = create_inference_runtime(tmp_path / "headless.sqlite")

    assert isinstance(runtime, HeadlessWorkerHost)
    assert not hasattr(runtime, "router")
    assert callable(runtime.state.execute_persisted_inference_job)
    assert runtime.state.store.path == (tmp_path / "headless.sqlite").resolve()
    assert runtime.state.worker_reaper_stop.is_set() is False


def test_persistent_worker_command_loop_reuses_runtime_for_multiple_jobs(monkeypatch):
    runtime = object()
    calls = []
    monkeypatch.setattr(
        inference_worker,
        "execute_one_job",
        lambda current_runtime, job_id, dispatch_owner=None: calls.append((current_runtime, job_id, dispatch_owner)) or 0,
    )

    result = inference_worker.serve(runtime, StringIO("job-one\n\njob-two owner-2\n__stop__\njob-three\n"))

    assert result == 0
    assert calls == [(runtime, "job-one", None), (runtime, "job-two", "owner-2")]


def test_worker_rejects_invalid_job_id_without_touching_store():
    runtime = SimpleNamespace(state=SimpleNamespace(store=object()))

    assert inference_worker.execute_one_job(runtime, "../outside") == 2


def test_worker_marks_nonterminal_executor_return_as_failed(monkeypatch, tmp_path):
    class FakeStore:
        def __init__(self):
            self.updates = []

        def get_job(self, _job_id):
            return {"kind": "inference", "status": "running", "progress": {}}

        def get_job_status(self, _job_id):
            return {"status": "running", "phase": "inference"}

        def update_job(self, job_id, **updates):
            self.updates.append((job_id, updates))

    store = FakeStore()
    runtime = SimpleNamespace(state=SimpleNamespace(
        store=store,
        home_dir=tmp_path,
        execute_persisted_inference_job=lambda _job_id: None,
    ))
    cancel_path = tmp_path / "job.cancel"
    monkeypatch.setattr(inference_worker, "_get_cancel_path", lambda *_args: cancel_path)
    monkeypatch.setattr(inference_worker, "_cleanup_cancel_path", lambda _path: None)

    result = inference_worker.execute_one_job(runtime, "job-123")

    assert result == 1
    assert store.updates[0][0] == "job-123"
    assert store.updates[0][1]["status"] == "failed"
    assert store.updates[0][1]["phase"] == "worker_incomplete"


def test_persistent_worker_releases_adapter_resources_on_stop(monkeypatch):
    class Adapter:
        def __init__(self):
            self.closed = 0

        def close(self):
            self.closed += 1

    adapter = Adapter()
    runtime = SimpleNamespace(state=SimpleNamespace(
        inference_adapter_cache={"key": "cached", "adapter": adapter},
    ))
    monkeypatch.setattr(
        inference_worker, "execute_one_job", lambda *_args: 0,
    )
    # Avoid importing/initializing PyTorch in this lifecycle-only unit test.
    import sys
    monkeypatch.setitem(sys.modules, "torch", None)

    assert inference_worker.serve(runtime, StringIO("__stop__\n")) == 0
    assert adapter.closed == 1
    assert runtime.state.inference_adapter_cache == {}


def test_persistent_worker_releases_adapter_after_command_stream_error(monkeypatch):
    class Adapter:
        closed = False

        def close(self):
            self.closed = True

    class BrokenStream:
        def __iter__(self):
            raise OSError("pipe closed unexpectedly")

    adapter = Adapter()
    runtime = SimpleNamespace(state=SimpleNamespace(
        inference_adapter_cache={"adapter": adapter},
    ))
    import sys
    monkeypatch.setitem(sys.modules, "torch", None)

    assert inference_worker.serve(runtime, BrokenStream()) == 1
    assert adapter.closed is True
    assert runtime.state.inference_adapter_cache == {}

@pytest.mark.parametrize(
    ("image_count", "requested", "expected"),
    [
        (0, None, 0),
        (1, None, 1),
        (8, None, 2),
        (8, 1, 1),
        (8, 3, 3),
        (8, 20, 4),
        (8, 0, 1),
        (8, -5, 1),
        (8, True, 1),
    ],
)
def test_registration_worker_count_is_bounded(image_count, requested, expected):
    assert registration_worker_count(image_count, requested) == expected


def test_registration_worker_count_uses_safe_default_for_bad_environment(monkeypatch):
    monkeypatch.setenv("SOLARPV_REGISTRATION_WORKERS", "many")
    assert registration_worker_count(8) == 2


def test_cuda_profile_is_optional_and_does_not_install_tensorrt():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    installer = (root / "Install_ONNX_CUDA_Components.bat").read_text(encoding="utf-8")

    assert 'cuda = ["onnxruntime-gpu>=1.17"]' in pyproject
    assert "[cuda]" in installer
    assert "CUDAExecutionProvider" in installer
    assert "TensorRT is NOT installed" in installer
    cuda_extra = next(line for line in pyproject.splitlines() if line.startswith("cuda ="))
    assert "onnxruntime-gpu" in cuda_extra
    assert "tensorrt" not in cuda_extra.casefold()

def test_inference_job_identity_is_available_without_optional_raw_image_zip_export():
    from thermoai.inference_job_runner import _persisted_inference_job_identity

    # An orthomosaic-only job has a project/run association but no raw-image assets,
    # so the optional image ZIP block is never entered.
    job = {"kind": "inference", "project_id": "project-1", "run_id": "run-1"}
    project_id, run_id = _persisted_inference_job_identity(job)

    assert project_id == "project-1"
    assert run_id == "run-1"


@pytest.mark.parametrize(
    "job",
    [
        {},
        {"kind": "training", "project_id": "project-1", "run_id": "run-1"},
        {"kind": "inference", "run_id": "run-1"},
        {"kind": "inference", "project_id": "project-1"},
    ],
)
def test_inference_job_identity_fails_with_clear_validation_error(job):
    from thermoai.inference_job_runner import _persisted_inference_job_identity

    with pytest.raises(ValueError, match="inference job|project association|run association"):
        _persisted_inference_job_identity(job)

def test_inference_runner_resolves_project_before_optional_image_zip_export():
    import inspect

    from thermoai.inference_job_runner import InferenceJobRunner

    source = inspect.getsource(InferenceJobRunner.run_detection_job)
    identity_position = source.index("_persisted_inference_job_identity(existing_job)")
    optional_zip_position = source.index("if image_detection_assets and raw_source_root is not None:")
    compaction_position = source.index("compact_inference_result(")

    assert identity_position < optional_zip_position
    assert identity_position < compaction_position

def test_asset_result_payload_helper_is_callable_by_the_detection_worker():
    from thermoai.inference import AssetInferenceResult
    from thermoai.inference_job_runner import _asset_result_payload

    result = AssetInferenceResult(
        asset_path="ortho.tif",
        coordinate_space="georeferenced",
        status="clean",
        detections=(),
        tile_count=1,
    )
    payload = _asset_result_payload(1, result, [], "job-runtime-check")

    assert payload["asset_id"] == "asset-001"
    assert payload["asset_name"] == "ortho.tif"
    assert payload["detection_count"] == 0


def test_independent_worker_poll_claims_job_and_stops_without_api(monkeypatch):
    import threading

    stop = threading.Event()
    calls = []

    class QueueStore:
        def __init__(self):
            self.queued = ["queued-one"]

        def claim_queued_worker_job(self, kind, owner):
            assert kind == "inference" and len(owner) == 32
            return self.queued.pop(0) if self.queued else None

    runtime = SimpleNamespace(state=SimpleNamespace(store=QueueStore()))

    def execute(worker_runtime, job_id, dispatch_owner):
        calls.append((worker_runtime, job_id, dispatch_owner))
        stop.set()
        return 0

    monkeypatch.setattr(inference_worker, "execute_one_job", execute)
    monkeypatch.setattr(inference_worker, "_shutdown_runtime", lambda _runtime: None)
    assert inference_worker.poll_persisted_jobs(runtime, stop_event=stop, poll_seconds=0.2) == 0
    assert len(calls) == 1
    assert calls[0][0] is runtime and calls[0][1] == "queued-one"


def test_independent_worker_poll_rejects_busy_loop_interval():
    with pytest.raises(ValueError, match="polling interval"):
        inference_worker.poll_persisted_jobs(object(), poll_seconds=0)


def test_worker_healthcheck_verifies_db_and_fresh_heartbeat(tmp_path):
    from thermoai.store import SQLiteStore

    db_path = tmp_path / "app.sqlite3"
    SQLiteStore(db_path)
    report = inference_worker.check_worker_health(db_path)
    assert report["status"] == "healthy"
    assert report["heartbeat"] == "not_present"

    runtime = SimpleNamespace(state=SimpleNamespace(home_dir=tmp_path))
    inference_worker._write_heartbeat(runtime, mode="poll_queue", state="idle")
    live_report = inference_worker.check_worker_health(db_path)
    assert live_report["status"] == "healthy"
    assert live_report["heartbeat"]["mode"] == "poll_queue"
    inference_worker._clear_heartbeat(runtime)


def test_inference_worker_timeout_creates_cancel_marker_and_records_timeout(tmp_path, monkeypatch):
    import time

    from thermoai.store import SQLiteStore

    db_path = tmp_path / "app.sqlite3"
    store = SQLiteStore(db_path)
    project = store.ensure_default_project()
    store.create_job("job-timeout-1", project["id"], None, "inference", {"mode": "orthomosaic_only"})
    store.update_job("job-timeout-1", status="running", phase="running")

    monkeypatch.setenv("SOLARPV_INFERENCE_JOB_TIMEOUT_SECONDS", "0.1")
    seen_cancel = {"triggered": False}

    def slow_executor(job_id):
        cancel_file = tmp_path / "cache" / "inference_workers" / f"{job_id}.cancel"
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if cancel_file.exists():
                seen_cancel["triggered"] = True
                return
            time.sleep(0.02)

    runtime = SimpleNamespace(
        state=SimpleNamespace(
            home_dir=tmp_path,
            store=store,
            execute_persisted_inference_job=slow_executor,
        )
    )
    rc = inference_worker.execute_one_job(runtime, "job-timeout-1")
    assert rc == 0
    assert seen_cancel["triggered"] is True
    job = store.get_job_status("job-timeout-1")
    assert job["status"] == "cancelled"
    assert job["phase"] == "timeout"
