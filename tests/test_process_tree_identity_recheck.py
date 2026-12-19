from __future__ import annotations

from types import SimpleNamespace

from thermoai import process_tree


class _FakeProcess:
    def __init__(self, pid: int = 48123) -> None:
        self.pid = pid
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = -15

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


def test_missing_creation_identity_never_authorizes_pid_tree_signals(monkeypatch):
    fake_os = SimpleNamespace(name="nt", getpid=lambda: 10)
    monkeypatch.setattr(process_tree, "os", fake_os)
    process = _FakeProcess()
    taskkill_calls = []
    monkeypatch.setattr(
        process_tree, "_windows_taskkill",
        lambda *args, **kwargs: taskkill_calls.append((args, kwargs)) or True,
    )
    monkeypatch.setattr(process_tree, "_wait_process_and_grace", lambda *_args: None)

    result = process_tree.terminate_process_tree(process, expected_identity=None)

    assert result["verified"] is False
    assert result["terminated"] is False  # A root handle stop is not proof the tree stopped.
    assert result["root_process_stopped"] is True
    assert taskkill_calls == []


def test_windows_force_escalation_rechecks_creation_identity(monkeypatch):
    fake_os = SimpleNamespace(name="nt", getpid=lambda: 10)
    monkeypatch.setattr(process_tree, "os", fake_os)
    process = _FakeProcess()
    identity_checks = iter([True, False])
    monkeypatch.setattr(process_tree, "_process_identity_matches", lambda *_args: next(identity_checks))
    monkeypatch.setattr(process_tree, "_windows_root_running", lambda *_args: True)
    def exit_root_after_graceful(_process, _seconds):
        process.returncode = -15
    monkeypatch.setattr(process_tree, "_wait_process_and_grace", exit_root_after_graceful)
    taskkill_calls = []
    monkeypatch.setattr(
        process_tree, "_windows_taskkill",
        lambda pid, *, force, timeout: taskkill_calls.append((pid, force)) or True,
    )

    result = process_tree.terminate_process_tree(
        process, expected_identity="windows-filetime:original", grace_seconds=0, kill_grace_seconds=0,
    )

    assert taskkill_calls == [(process.pid, False)]
    assert result["force_signal_sent"] is False
    assert result["identity_changed_during_termination"] is True
    assert result["reason"] == "identity_changed_before_force_escalation"
    assert result["terminated"] is False  # Root exit is not proof descendants exited.


def test_raw_pid_without_identity_is_refused_without_tree_signal(monkeypatch):
    fake_os = SimpleNamespace(name="nt", getpid=lambda: 10)
    monkeypatch.setattr(process_tree, "os", fake_os)
    taskkill_calls = []
    monkeypatch.setattr(
        process_tree, "_windows_taskkill",
        lambda *args, **kwargs: taskkill_calls.append((args, kwargs)) or True,
    )

    result = process_tree.terminate_process_tree(48123, expected_identity=None)

    assert result["verified"] is False
    assert result["terminated"] is False
    assert result["reason"] == "identity_unavailable_tree_not_signalled"
    assert taskkill_calls == []


def test_posix_force_escalation_rechecks_creation_identity(monkeypatch):
    calls = []
    fake_os = SimpleNamespace(
        name="posix", getpid=lambda: 10,
        killpg=lambda pid, sig: calls.append((pid, sig)),
    )
    monkeypatch.setattr(process_tree, "os", fake_os)
    process = _FakeProcess()
    identity_checks = iter([True, False])
    monkeypatch.setattr(process_tree, "_process_identity_matches", lambda *_args: next(identity_checks))
    monkeypatch.setattr(process_tree, "_posix_group_exists", lambda _pid: True)
    def exit_root_after_graceful(_process, _seconds):
        process.returncode = -15
    monkeypatch.setattr(process_tree, "_wait_process_and_grace", exit_root_after_graceful)

    result = process_tree.terminate_process_tree(
        process, expected_identity="linux-proc:boot:original", grace_seconds=0, kill_grace_seconds=0,
    )

    assert calls == [(process.pid, process_tree.signal.SIGTERM)]
    assert result["force_signal_sent"] is False
    assert result["identity_changed_during_termination"] is True
    assert result["reason"] == "identity_changed_before_force_escalation"
    assert result["terminated"] is False
