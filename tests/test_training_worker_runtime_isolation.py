from __future__ import annotations

import builtins
import json
import subprocess
import sys
from pathlib import Path

import pytest

from thermoai.store import SQLiteStore
from thermoai.training_worker_service import TrainingWorkerContext
from thermoai.training_worker_runtime import create_training_runtime


def _persisted_context(app_home: Path, *, database_path: Path | None = None) -> TrainingWorkerContext:
    app_home.mkdir(parents=True, exist_ok=True)
    store = SQLiteStore(database_path or app_home / "solarpv.sqlite3")
    project = store.ensure_default_project()
    job_id = "worker-training-001"
    run_id = store.create_training_run_job_if_idle(job_id, project["id"], {"dataset_parent": "D:/datasets"})
    worker_dir = app_home / "cache" / "training_workers"
    worker_dir.mkdir(parents=True, exist_ok=True)
    context = TrainingWorkerContext.model_validate({
        "database_path": str(store.path),
        "app_home": str(app_home),
        "project_id": project["id"],
        "run_id": run_id,
        "job_id": job_id,
        "cancel_file": str(worker_dir / f"{job_id}.cancel"),
        "pause_file": str(worker_dir / f"{job_id}.pause"),
        "request": {"dataset_parent": "D:/datasets"},
    })
    return context


def test_training_worker_runtime_does_not_import_api_or_asgi_frameworks(tmp_path, monkeypatch):
    original_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        root = name.split(".", 1)[0]
        if name == "thermoai.api" or root in {"fastapi", "starlette"}:
            raise AssertionError(f"training worker runtime attempted forbidden import: {name}")
        return original_import(name, globals, locals, fromlist, level)

    api_was_loaded = "thermoai.api" in sys.modules
    monkeypatch.setattr(builtins, "__import__", guarded_import)
    context = _persisted_context(tmp_path / "app-home")
    runtime = create_training_runtime(context)

    assert runtime.store.path == (tmp_path / "app-home" / "solarpv.sqlite3").resolve()
    assert runtime.app_home == (tmp_path / "app-home").resolve()
    assert callable(runtime.executor)
    assert runtime.services.context.job_id == context.job_id
    assert runtime.services.health()["worker_type"] == "training_process"
    assert "host" not in runtime.__dataclass_fields__
    assert ("thermoai.api" in sys.modules) == api_was_loaded


def test_training_worker_runtime_rejects_database_outside_app_home(tmp_path):
    app_home = tmp_path / "app-home"
    context = _persisted_context(app_home)
    outside = tmp_path / "outside.sqlite3"
    context = context.model_copy(update={"database_path": str(outside)})

    with pytest.raises(RuntimeError, match="inside"):
        create_training_runtime(context)


def test_training_worker_context_rejects_database_outside_app_home(tmp_path):
    app_home = tmp_path / "app-home"
    worker_dir = app_home / "cache" / "training_workers"
    worker_dir.mkdir(parents=True)
    job_id = "worker-training-002"
    payload = {
        "database_path": str(tmp_path / "outside.sqlite3"),
        "app_home": str(app_home),
        "project_id": "project-1",
        "run_id": "run-1",
        "job_id": job_id,
        "cancel_file": str(worker_dir / f"{job_id}.cancel"),
        "pause_file": str(worker_dir / f"{job_id}.pause"),
        "request": {"dataset_parent": "D:/datasets"},
    }
    context_path = worker_dir / f"{job_id}.json"
    context_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="inside the application directory"):
        TrainingWorkerContext.read_file(context_path)
