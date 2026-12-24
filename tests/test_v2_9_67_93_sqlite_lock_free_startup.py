"""Regression guards for v2.9.67.93 (cp0059):
Reproduces an external process holding an active SQLite BEGIN IMMEDIATE write lock on app.sqlite3
and verifies that:
1. SQLiteStore(db_path) initializes immediately without blocking or raising 'database is locked'.
2. recover_interrupted_jobs() returns 0 immediately with ZERO write lock when no abandoned jobs exist.
3. recover_interrupted_jobs(timeout_ms=150) fails fast (not 60s) when an abandoned job DOES exist under an active lock,
   and succeeds cleanly once the external lock is released.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from thermoai import store as store_module
from thermoai.store import SQLiteStore


def test_initialize_and_idle_recovery_succeed_immediately_under_active_writer_lock(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "app.sqlite3"
    s1 = SQLiteStore(db_path)
    proj = s1.ensure_default_project()
    s1.create_job("live-train-1", proj["id"], None, "training", {"run_name": "Run_A-4-1"})
    s1.attach_worker_process("live-train-1", "training_process", 12345, "win-identity-live")

    # Simulate another process holding an open SQLite write lock (BEGIN IMMEDIATE).
    locker = sqlite3.connect(db_path, timeout=1.0, isolation_level=None)
    try:
        locker.execute("BEGIN IMMEDIATE")
        t0 = time.perf_counter()
        s2 = SQLiteStore(db_path, busy_timeout_ms=5000)
        monkeypatch.setattr(store_module, "process_identity_for_pid", lambda _pid: "win-identity-live")
        recovered = s2.recover_interrupted_jobs(timeout_ms=500)
        elapsed = time.perf_counter() - t0
        assert recovered == 0
        assert elapsed < 1.5, f"Startup blocked on SQLite writer lock for {elapsed:.2f}s"
    finally:
        locker.execute("ROLLBACK")
        locker.close()


def test_abandoned_job_recovery_fails_fast_when_locked_then_recovers_after_release(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "app.sqlite3"
    s1 = SQLiteStore(db_path)
    proj = s1.ensure_default_project()
    s1.create_job("dead-job-1", proj["id"], None, "training", {"run_name": "Run_Dead"})
    s1.attach_worker_process("dead-job-1", "training_process", 99999, "stale-identity")
    monkeypatch.setattr(store_module, "process_identity_for_pid", lambda _pid: None)

    locker = sqlite3.connect(db_path, timeout=1.0, isolation_level=None)
    try:
        locker.execute("BEGIN IMMEDIATE")
        t0 = time.perf_counter()
        raised_locked = False
        try:
            s1.recover_interrupted_jobs(timeout_ms=200)
        except sqlite3.OperationalError as exc:
            raised_locked = "locked" in str(exc).lower() or "busy" in str(exc).lower()
        elapsed = time.perf_counter() - t0
        assert raised_locked, "Expected bounded OperationalError while external writer holds lock"
        assert elapsed < 2.0, f"Bounded timeout_ms took too long: {elapsed:.2f}s"
    finally:
        locker.execute("ROLLBACK")
        locker.close()

    assert s1.recover_interrupted_jobs(timeout_ms=1000) == 1
    assert s1.get_job("dead-job-1")["status"] == "interrupted"
