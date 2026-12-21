"""Cooperative training pause/resume checks at safe trainer boundaries."""
from __future__ import annotations
import logging

import stat
import time
from pathlib import Path
from typing import Any, Callable

from .filesystem import is_link_or_reparse_stat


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

    def signal_present(path: Path | None, name: str) -> bool:
        # One metadata read avoids races when a legitimate resume removes the marker.
        if path is None:
            return False
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        if is_link_or_reparse_stat(info) or not stat.S_ISREG(info.st_mode):
            raise RuntimeError(f"Training {name} signal must be a regular, non-linked file.")
        return True

    def publish(state: str) -> None:
        if on_state_change is not None:
            try:
                on_state_change(state)
            except Exception:
                # Observability must never break the training loop.
                logging.getLogger(__name__).debug("Non-fatal fallback at line 48", exc_info=True)

    paused = False
    while True:
        # Cancellation takes priority even if the pause marker is invalid.
        if signal_present(cancel_path, "cancellation"):
            trainer.stop = True
            publish("cancelling")
            return "cancelled"
        if not signal_present(pause_path, "pause"):
            if paused:
                publish("running")
            return "running"
        if not paused:
            publish("paused")
            paused = True
        time.sleep(interval)
