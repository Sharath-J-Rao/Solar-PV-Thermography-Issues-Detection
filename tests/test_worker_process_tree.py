from __future__ import annotations

import os
import signal
import subprocess
import sys

import pytest

from thermoai.process_tree import terminate_process_tree
from thermoai.store import process_identity_for_pid


pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX process-group assertions require POSIX signals")


def _pid_is_live(pid: int) -> bool:
    """Treat a zombie as stopped; it cannot execute or hold resources."""
    proc_stat = f"/proc/{pid}/stat"
    try:
        with open(proc_stat, "r", encoding="utf-8") as stream:
            fields = stream.read().split()
        if len(fields) > 2 and fields[2] == "Z":
            return False
    except OSError:
        pass
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def test_terminate_process_tree_kills_worker_and_sigterm_ignoring_child():
    child_code = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
    parent_code = (
        "import subprocess,sys,signal,time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        f"child=subprocess.Popen([sys.executable, '-c', {child_code!r}]); "
        "print(child.pid, flush=True); time.sleep(60)"
    )
    parent = subprocess.Popen(
        [sys.executable, "-u", "-c", parent_code],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, start_new_session=True,
    )
    assert parent.stdout is not None
    child_pid = int(parent.stdout.readline().strip())
    identity = process_identity_for_pid(parent.pid)
    try:
        result = terminate_process_tree(
            parent, expected_identity=identity, grace_seconds=0.15, kill_grace_seconds=1.0,
        )
        assert result["verified"] is True
        assert result["force_signal_sent"] is True
        assert result["terminated"] is True
        assert parent.wait(timeout=2.0) is not None
        assert not _pid_is_live(child_pid)
    finally:
        if parent.poll() is None:
            try:
                os.killpg(parent.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            parent.wait(timeout=2.0)
        parent.stdout.close()


def test_process_tree_refuses_pid_when_creation_identity_does_not_match():
    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        result = terminate_process_tree(
            process, expected_identity="not-the-current-process-identity",
            grace_seconds=0.0, kill_grace_seconds=0.0,
        )
        assert result["verified"] is False
        assert result["terminated"] is False
        assert result["reason"] == "identity_mismatch"
        assert process.poll() is None
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=2.0)


def test_process_tree_rejects_invalid_and_self_pid():
    assert terminate_process_tree("invalid")["reason"] == "invalid_pid"
    assert terminate_process_tree(os.getpid())["reason"] == "unsafe_pid"
