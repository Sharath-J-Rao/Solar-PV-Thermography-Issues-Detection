from __future__ import annotations

import io
import subprocess

import pytest

from thermoai.worker_control import PersistentWorkerChannel, WorkerDispatchError


class _FakeProcess:
    def __init__(self, *, fail_write: bool = False):
        self.pid = 1234
        self.stdin = io.StringIO()
        self.returncode = None
        self.fail_write = fail_write
        self.terminated = False
        self.killed = False
        self.wait_calls = []

        if fail_write:
            self.stdin.write = self._broken_write

    @staticmethod
    def _broken_write(_text):
        raise BrokenPipeError("pipe was lost")

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        if self.returncode is None:
            raise subprocess.TimeoutExpired("worker", timeout)
        return self.returncode


def test_dispatch_reuses_warm_process_for_multiple_jobs():
    processes = []

    def start():
        process = _FakeProcess()
        processes.append(process)
        return process

    channel = PersistentWorkerChannel(start)
    first = channel.dispatch("job-one")
    second = channel.dispatch("job-two")

    assert first is second
    assert len(processes) == 1
    assert first.stdin.getvalue() == "job-one\njob-two\n"


def test_dispatch_restarts_worker_after_unexpected_exit():
    processes = []

    def start():
        process = _FakeProcess()
        processes.append(process)
        return process

    channel = PersistentWorkerChannel(start)
    first = channel.dispatch("job-one")
    first.returncode = 9
    second = channel.dispatch("job-two")

    assert second is not first
    assert len(processes) == 2
    assert second.stdin.getvalue() == "job-two\n"


def test_dispatch_discards_worker_when_command_pipe_breaks():
    process = _FakeProcess(fail_write=True)
    channel = PersistentWorkerChannel(lambda: process)

    with pytest.raises(WorkerDispatchError, match="Could not dispatch"):
        channel.dispatch("job-one")

    assert channel.process is None
    assert process.terminated or process.killed


def test_dispatch_rejects_untrusted_job_identifier_before_starting_process():
    started = []
    channel = PersistentWorkerChannel(lambda: started.append(True))

    with pytest.raises(WorkerDispatchError, match="unsupported characters"):
        channel.dispatch("../bad")

    assert started == []


def test_shutdown_sends_eof_and_does_not_kill_active_worker():
    process = _FakeProcess()
    channel = PersistentWorkerChannel(lambda: process)
    channel.dispatch("job-one")

    assert channel.stop(grace_seconds=0.01) is False
    assert process.stdin.closed
    assert not process.terminated
    assert not process.killed
    assert channel.process is None


def test_dead_worker_pipe_is_closed_before_replacement():
    processes = []

    def start():
        process = _FakeProcess()
        processes.append(process)
        return process

    channel = PersistentWorkerChannel(start)
    first = channel.dispatch("job-one")
    first.returncode = 17
    second = channel.dispatch("job-two")

    assert first.stdin.closed
    assert second is not first
    assert second.stdin.getvalue() == "job-two\n"


def test_clear_if_exited_closes_only_the_current_dead_worker_pipe():
    process = _FakeProcess()
    channel = PersistentWorkerChannel(lambda: process)
    channel.dispatch("job-one")
    process.returncode = 2

    assert channel.clear_if_exited(process) is True
    assert channel.process is None
    assert process.stdin.closed

    replacement = _FakeProcess()
    channel.process = replacement
    assert channel.clear_if_exited(process) is False
    assert channel.process is replacement


def test_dispatch_refuses_same_job_id_twice_on_same_warm_worker():
    process = _FakeProcess()
    channel = PersistentWorkerChannel(lambda: process)
    channel.dispatch("same-job")

    with pytest.raises(WorkerDispatchError, match="already been dispatched"):
        channel.dispatch("same-job")

    assert process.stdin.getvalue() == "same-job\n"
    assert channel.process is process


def test_duplicate_job_id_can_be_dispatched_after_worker_restart():
    processes = []

    def start():
        process = _FakeProcess()
        processes.append(process)
        return process

    channel = PersistentWorkerChannel(start)
    first = channel.dispatch("retry-job")
    first.returncode = 1
    second = channel.dispatch("retry-job")

    assert len(processes) == 2
    assert second is not first
    assert second.stdin.getvalue() == "retry-job\n"


def test_dispatch_rejects_owner_with_newline_before_start():
    channel = PersistentWorkerChannel(lambda: pytest.fail("worker started"))
    with pytest.raises(WorkerDispatchError, match="owner"):
        channel.dispatch("job-one", "owner\njob-two")


def test_shutdown_closes_exited_worker_pipe():
    process = _FakeProcess()
    channel = PersistentWorkerChannel(lambda: process)
    channel.dispatch("job-one")
    process.returncode = 0
    assert channel.stop()
    assert process.stdin.closed
