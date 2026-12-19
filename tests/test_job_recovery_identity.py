from pathlib import Path

from thermoai import store as store_module
from thermoai.store import SQLiteStore


def test_recovery_keeps_only_worker_with_matching_creation_identity(tmp_path, monkeypatch):
    database = SQLiteStore(tmp_path / "jobs.sqlite3")
    project = database.ensure_default_project()
    database.create_job("matching", project["id"], None, "inference", {})
    database.attach_worker_process("matching", "inference_process", 43210, "os-create-1")
    monkeypatch.setattr(database, "_pid_is_running", lambda _pid: True)
    monkeypatch.setattr(store_module, "process_identity_for_pid", lambda _pid: "os-create-1")
    assert database.recover_interrupted_jobs() == 0
    assert database.get_job("matching")["status"] == "running"


def test_recovery_interrupts_pid_only_and_recycled_identity_workers(tmp_path, monkeypatch):
    database = SQLiteStore(tmp_path / "jobs.sqlite3")
    project = database.ensure_default_project()
    database.create_job("legacy", project["id"], None, "inference", {})
    database.attach_worker_process("legacy", "inference_process", 43210, None)
    database.create_job("recycled", project["id"], None, "training", {})
    database.attach_worker_process("recycled", "training_process", 43211, "old-create")
    monkeypatch.setattr(database, "_pid_is_running", lambda _pid: True)
    monkeypatch.setattr(store_module, "process_identity_for_pid", lambda _pid: "new-create")

    assert database.recover_interrupted_jobs() == 2
    assert database.get_job("legacy")["status"] == "interrupted"
    assert database.get_job("recycled")["status"] == "interrupted"
