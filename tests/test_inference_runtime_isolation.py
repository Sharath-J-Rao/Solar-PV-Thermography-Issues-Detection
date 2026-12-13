from __future__ import annotations

import builtins
from pathlib import Path

import pytest

from thermoai.inference_job_runner import InferenceJobRunner, _asset_result_payload
from thermoai.inference_paths import discover_raw_image_paths
from thermoai.worker_runtime import create_inference_runtime


def test_inference_worker_runtime_does_not_import_api_or_asgi_frameworks(tmp_path, monkeypatch):
    original_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        root = name.split(".", 1)[0]
        if name == "thermoai.api" or root in {"fastapi", "starlette"}:
            raise AssertionError(f"worker runtime attempted forbidden import: {name}")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    runtime = create_inference_runtime(tmp_path / "runtime.sqlite")

    assert isinstance(runtime.state.inference_job_runner, InferenceJobRunner)
    assert runtime.state.inference_service is not None
    assert callable(runtime.state.execute_persisted_inference_job)
    assert runtime.state.store.path == (tmp_path / "runtime.sqlite").resolve()


def test_worker_runtime_executor_is_composed_from_injected_services(tmp_path):
    runtime = create_inference_runtime(tmp_path / "runtime.sqlite")

    runner = runtime.state.inference_job_runner
    service = runtime.state.inference_service

    assert service.run_detection_job == runner.run_detection_job
    assert runner.store is runtime.state.store
    assert runner.settings is runtime.state.settings
    assert runner.app_home == tmp_path.resolve()
    assert runner.adapter_cache is runtime.state.inference_adapter_cache
    assert runner.detection_run_lock is runtime.state.detection_run_lock


def test_worker_database_path_must_remain_inside_application_home(tmp_path, monkeypatch):
    app_home = tmp_path / "app-home"
    outside_db = tmp_path / "outside.sqlite"
    monkeypatch.setenv("SOLARPV_HOME", str(app_home))

    with pytest.raises(RuntimeError, match="remain inside"):
        create_inference_runtime(outside_db)


def test_raw_image_discovery_excludes_links_and_generated_anomaly_folder(tmp_path):
    root = tmp_path / "raw"
    root.mkdir()
    (root / "frame_02.tif").write_bytes(b"tif")
    (root / "frame_01.jpg").write_bytes(b"jpg")
    generated = root / "images detected with anomaly"
    generated.mkdir()
    (generated / "generated.jpg").write_bytes(b"jpg")

    try:
        (root / "linked.jpg").symlink_to(root / "frame_01.jpg")
    except (OSError, NotImplementedError):
        pass

    paths = discover_raw_image_paths(root)

    assert [path.name for path in paths] == ["frame_01.jpg", "frame_02.tif"]


def test_raw_image_discovery_rejects_missing_folder_and_empty_content(tmp_path):
    with pytest.raises(ValueError, match="Select a folder"):
        discover_raw_image_paths(None)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="No supported thermal images"):
        discover_raw_image_paths(empty)


def test_inference_job_runner_does_not_shadow_asset_result_payload_helper():
    # The payload builder is a module-level helper used for mapped and
    # source-image detections. A stale alias to its former name caused every
    # inference job to fail with NameError before result persistence.
    assert callable(_asset_result_payload)
    assert "_asset_result_payload" not in InferenceJobRunner.run_detection_job.__code__.co_varnames
