from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

from thermoai.training_control import wait_if_training_paused


class _Trainer:
    stop = False


def test_pause_waits_without_stopping_training_then_resumes(tmp_path: Path):
    pause_file = tmp_path / "job.pause"
    cancel_file = tmp_path / "job.cancel"
    pause_file.write_text("pause", encoding="utf-8")
    trainer = _Trainer()
    states: list[str] = []
    result: list[str] = []

    worker = threading.Thread(target=lambda: result.append(wait_if_training_paused(
        trainer, pause_file=pause_file, cancel_file=cancel_file,
        on_state_change=states.append, poll_interval=0.05,
    )))
    worker.start()
    time.sleep(0.15)
    assert worker.is_alive()
    assert trainer.stop is False
    assert states == ["paused"]

    pause_file.unlink()
    worker.join(timeout=2)
    assert not worker.is_alive()
    assert result == ["running"]
    assert states == ["paused", "running"]
    assert trainer.stop is False


def test_cancel_interrupts_a_pause_without_waiting_for_resume(tmp_path: Path):
    pause_file = tmp_path / "job.pause"
    cancel_file = tmp_path / "job.cancel"
    pause_file.write_text("pause", encoding="utf-8")
    trainer = _Trainer()
    states: list[str] = []
    result: list[str] = []

    worker = threading.Thread(target=lambda: result.append(wait_if_training_paused(
        trainer, pause_file=pause_file, cancel_file=cancel_file,
        on_state_change=states.append, poll_interval=0.05,
    )))
    worker.start()
    time.sleep(0.1)
    cancel_file.write_text("cancel", encoding="utf-8")
    worker.join(timeout=2)

    assert not worker.is_alive()
    assert result == ["cancelled"]
    assert trainer.stop is True
    assert states == ["paused", "cancelling"]


def test_no_pause_signal_returns_immediately(tmp_path: Path):
    trainer = _Trainer()
    assert wait_if_training_paused(
        trainer, pause_file=tmp_path / "missing.pause", cancel_file=tmp_path / "missing.cancel"
    ) == "running"
    assert trainer.stop is False


def test_linked_pause_signal_fails_closed(tmp_path: Path):
    target = tmp_path / "target"
    target.write_text("pause", encoding="utf-8")
    pause_file = tmp_path / "job.pause"
    try:
        pause_file.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is not available for this test account")
    with pytest.raises(RuntimeError, match="pause signal"):
        wait_if_training_paused(_Trainer(), pause_file=pause_file, cancel_file=None)
