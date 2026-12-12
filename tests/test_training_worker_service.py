from __future__ import annotations

import subprocess
import sys

import pytest

from thermoai.training_worker_service import TrainingWorkerContext, TrainingWorkerService


def _context(tmp_path, **overrides):
    values = {
        "database_path": str(tmp_path / "app.sqlite3"),
        "app_home": str(tmp_path),
        "project_id": "project-1",
        "run_id": "run-1",
        "job_id": "job-1",
        "cancel_file": str(tmp_path / "job-1.cancel"),
        "request": {"data_yaml": "data.yaml"},
    }
    values.update(overrides)
    return TrainingWorkerContext.model_validate(values)


class _Store:
    def __init__(self, job=None):
        self.job = job
        self.updates = []

    def get_job(self, _job_id):
        return self.job

    def update_job(self, job_id, **values):
        self.updates.append((job_id, values))


def test_worker_entrypoint_import_does_not_import_api_module():
    code = (
        "import builtins, sys\n"
        "original = builtins.__import__\n"
        "def guarded(name, *args, **kwargs):\n"
        "    if name == 'thermoai.api':\n"
        "        raise AssertionError('API imported while loading worker entrypoint')\n"
        "    return original(name, *args, **kwargs)\n"
        "builtins.__import__ = guarded\n"
        "import run_training_worker\n"
        "assert 'thermoai.api' not in sys.modules\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


def test_worker_context_rejects_missing_fields_and_unsupported_job_id(tmp_path):
    with pytest.raises(ValueError):
        TrainingWorkerContext.read_file(tmp_path / "missing.json")

    with pytest.raises(ValueError):
        _context(tmp_path, job_id="../outside")


def test_training_service_executes_request_and_checks_terminal_job(tmp_path):
    context = _context(tmp_path)
    context_path = tmp_path / "worker.json"
    cancel_file = tmp_path / "job-1.cancel"
    context_path.write_text("{}", encoding="utf-8")
    cancel_file.write_text("cancel", encoding="utf-8")
    store = _Store({"status": "completed"})
    received = []

    result = TrainingWorkerService(
        context=context,
        context_path=context_path,
        store=store,
        executor=lambda request: received.append(request),
    ).run()

    assert result == 0
    assert received[0].data_yaml == "data.yaml"
    assert not context_path.exists()
    assert not cancel_file.exists()


def test_training_service_persists_unhandled_executor_exception(tmp_path):
    context = _context(tmp_path)
    context_path = tmp_path / "worker.json"
    cancel_file = tmp_path / "job-1.cancel"
    context_path.write_text("{}", encoding="utf-8")
    cancel_file.write_text("cancel", encoding="utf-8")
    store = _Store()

    def fail(_request):
        raise RuntimeError("trainer failed")

    result = TrainingWorkerService(
        context=context,
        context_path=context_path,
        store=store,
        executor=fail,
    ).run()

    assert result == 1
    assert store.updates[0][0] == context.job_id
    assert store.updates[0][1]["phase"] == "worker_exception"
    assert "trainer failed" in store.updates[0][1]["error"]["message"]
    assert not context_path.exists()
    assert not cancel_file.exists()


def test_training_service_rejects_nonterminal_return(tmp_path):
    context = _context(tmp_path)
    result = TrainingWorkerService(
        context=context,
        context_path=tmp_path / "worker.json",
        store=_Store({"status": "running"}),
        executor=lambda _request: None,
    ).run()

    assert result == 2
