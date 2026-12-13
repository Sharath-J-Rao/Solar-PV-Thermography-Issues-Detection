"""Cooperative training pause/resume checks at safe trainer boundaries."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file


def wait_if_training_paused(
    trainer: Any,
    *,
    pause_file: str | Path | None,
    cancel_file: str | Path | None,
    on_state_change: Callable[[str], None] | None = None,
    poll_interval: float = 0.25,
) -> str:
    """Block between batches while a pause signal exists; cancellation always wins.

    The trainer process is never suspended by the operating system. It waits at a
    callback boundary, where no batch is executing and GPU tensors are not being
    modified. A cancellation signal interrupts the wait and sets ``trainer.stop``.
    """
    pause_path = Path(pause_file) if pause_file else None
    cancel_path = Path(cancel_file) if cancel_file else None
    interval = max(0.05, min(float(poll_interval), 2.0))

    def cancelled() -> bool:
        if cancel_path is None:
            return False
        if is_link_or_reparse_point(cancel_path):
            raise RuntimeError("Training cancellation signal became a link or reparse point.")
        if cancel_path.exists() and not is_regular_nonsymlink_file(cancel_path):
            raise RuntimeError("Training cancellation signal must be a regular file.")
        return is_regular_nonsymlink_file(cancel_path)

    def publish(state: str) -> None:
        if on_state_change is not None:
            try:
                on_state_change(state)
            except Exception:
                # Observability must never break the training loop.
                pass

    if cancelled():
        trainer.stop = True
        publish("cancelling")
        return "cancelled"
    if pause_path is None:
        return "running"
    if is_link_or_reparse_point(pause_path):
        raise RuntimeError("Training pause signal became a link or reparse point.")
    if not pause_path.exists():
        return "running"

    publish("paused")
    while True:
        if is_link_or_reparse_point(pause_path):
            raise RuntimeError("Training pause signal became a link or reparse point.")
        if not pause_path.exists():
            break
        if not is_regular_nonsymlink_file(pause_path):
            raise RuntimeError("Training pause signal must be a regular file.")
        if cancelled():
            trainer.stop = True
            publish("cancelling")
            return "cancelled"
        time.sleep(interval)

    if cancelled():
        trainer.stop = True
        publish("cancelling")
        return "cancelled"
    publish("running")
    return "running"
