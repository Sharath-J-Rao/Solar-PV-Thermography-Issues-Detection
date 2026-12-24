"""Cooperative training pause/resume/cancel controls and bounded worker supervision."""
from __future__ import annotations

import logging
import os
import stat
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from .filesystem import is_link_or_reparse_stat


class TrainingCancelled(BaseException):
    """Raised at a safe training/setup boundary to abort Ultralytics immediately.

    Inherits from BaseException (like InferenceCancelled) so Ultralytics' internal
    ``except Exception:`` handlers cannot swallow cancellation and run the rest of
    the epoch, validation, or final_eval().
    """


def is_training_cancel_requested(cancel_file: str | Path | None) -> bool:
    """Return True when a valid regular non-linked cancellation marker exists on disk."""
    if not cancel_file:
        return False
    path = Path(cancel_file)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return False
    if is_link_or_reparse_stat(info) or not stat.S_ISREG(info.st_mode):
        raise RuntimeError("Training cancellation signal must be a regular, non-linked file.")
    return True


def wait_if_training_paused(
    trainer: Any,
    *,
    pause_file: str | Path | None,
    cancel_file: str | Path | None,
    on_state_change: Callable[[str], None] | None = None,
    poll_interval: float = 0.25,
    raise_on_cancel: bool = False,
) -> str:
    """Block between batches while a pause signal exists; cancellation always wins.

    The trainer process is never suspended by the operating system. It waits at a
    callback boundary, where no batch is executing and GPU tensors are not being
    modified. A cancellation signal interrupts the wait, sets ``trainer.stop``,
    and when ``raise_on_cancel=True`` raises ``TrainingCancelled`` immediately so
    Ultralytics does not continue remaining batches in the epoch or run validation.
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
            if raise_on_cancel:
                raise TrainingCancelled("Training cancelled at safe batch boundary.")
            return "cancelled"
        if not signal_present(pause_path, "pause"):
            if paused:
                publish("running")
            return "running"
        if not paused:
            publish("paused")
            paused = True
        time.sleep(interval)


def resolve_training_cancel_grace_seconds(override: float | None = None) -> float:
    """Return bounded cooperative grace window before forcefully terminating a stuck cancelled worker."""
    if override is not None:
        return max(0.2, min(120.0, float(override)))
    raw = os.environ.get("SOLARPV_TRAINING_CANCEL_GRACE_SECONDS", "").strip()
    if raw:
        try:
            return max(0.2, min(120.0, float(raw)))
        except ValueError:
            logging.getLogger(__name__).debug("Invalid SOLARPV_TRAINING_CANCEL_GRACE_SECONDS value; using default 5.0s")
    return 5.0


def supervise_training_process_until_exit(
    process: Any,
    *,
    worker_identity: str | None,
    cancel_file: str | Path | None,
    job_id: str,
    store: Any | None = None,
    cancel_grace_seconds: float | None = None,
    poll_interval: float = 0.25,
) -> dict[str, Any]:
    """Wait for an isolated training worker while enforcing a bounded cancellation watchdog.

    HR-90-TRAINING-CANCEL-UNSTUCK:
    Previously, ``supervise_training_worker()`` blocked indefinitely on ``process.wait()``.
    If a cancelled worker hung inside dataset prep, CUDA kernels, Ultralytics teardown, or
    Windows DataLoader IPC, the supervisor never woke up and held ``training_run_lock`` forever.
    This loop polls cleanly and escalates to ``terminate_process_tree()`` once the cooperative
    grace window expires after cancellation is requested.
    """
    grace_s = resolve_training_cancel_grace_seconds(cancel_grace_seconds)
    tick_s = max(0.05, min(1.0, float(poll_interval)))
    cancel_seen_at: float | None = None
    terminal_seen_at: float | None = None
    terminal_db_status: str | None = None
    post_terminal_grace_s = min(5.0, max(0.3, grace_s))
    forced_termination = False
    termination_report: dict[str, Any] | None = None
    db_probe_counter = 0

    def _probe_control_state() -> tuple[bool, str | None]:
        nonlocal db_probe_counter
        cancel_hit = False
        term_st: str | None = None
        try:
            if is_training_cancel_requested(cancel_file):
                cancel_hit = True
        except RuntimeError:
            cancel_hit = True
        db_probe_counter += 1
        if store is not None and (db_probe_counter == 1 or db_probe_counter % 4 == 0):
            try:
                latest = store.get_job_status(job_id)
                if latest:
                    st_low = str(latest.get("status") or "").casefold()
                    ph_low = str(latest.get("phase") or "").casefold()
                    if st_low in {"cancelling", "cancelled"} or ph_low == "cancelling":
                        cancel_hit = True
                    if st_low in {"completed", "failed", "cancelled"}:
                        term_st = st_low
            except Exception:
                logging.getLogger(__name__).debug("Supervisor DB status probe skipped", exc_info=True)
        return cancel_hit, term_st

    while True:
        try:
            exit_code = process.wait(timeout=tick_s)
            return {
                "exit_code": exit_code,
                "cancel_detected": cancel_seen_at is not None,
                "forced_termination": forced_termination,
                "post_terminal_cleanup": terminal_seen_at is not None and forced_termination,
                "termination_report": termination_report,
            }
        except subprocess.TimeoutExpired:
            logging.getLogger(__name__).debug("Training worker still running during cancel poll tick")

        cancel_now, term_now = _probe_control_state()
        if term_now is not None and terminal_seen_at is None:
            terminal_seen_at = time.monotonic()
            terminal_db_status = term_now
            logging.getLogger(__name__).info(
                "HR-108: Training job %s already recorded terminal status=%r in SQLite while worker pid=%s is exiting; allowing %.1fs shutdown grace.",
                job_id,
                term_now,
                getattr(process, "pid", None),
                post_terminal_grace_s,
            )

        if cancel_seen_at is None and cancel_now:
            cancel_seen_at = time.monotonic()
            logging.getLogger(__name__).info(
                "HR-90-TRAINING-CANCEL-UNSTUCK: Cancellation detected for training job %s "
                "(pid=%s); allowing %.1fs cooperative grace window.",
                job_id,
                getattr(process, "pid", None),
                grace_s,
            )

        now_mono = time.monotonic()
        cancel_expired = cancel_seen_at is not None and (now_mono - cancel_seen_at) >= grace_s
        terminal_expired = terminal_seen_at is not None and (now_mono - terminal_seen_at) >= post_terminal_grace_s
        if cancel_expired or terminal_expired:
            if terminal_expired and not cancel_expired:
                logging.getLogger(__name__).warning(
                    "HR-108: Training worker pid=%s for job %s lingered %.1fs after terminal status=%r (PyTorch/CUDA exit hang); terminating worker tree.",
                    getattr(process, "pid", None),
                    job_id,
                    post_terminal_grace_s,
                    terminal_db_status,
                )
            logging.getLogger(__name__).warning(
                "HR-90-TRAINING-CANCEL-UNSTUCK: Training worker pid=%s for job %s did not exit "
                "within %.1fs after cancellation; terminating worker process tree.",
                getattr(process, "pid", None),
                job_id,
                grace_s,
            )
            forced_termination = True
            try:
                from .process_tree import terminate_process_tree
                termination_report = terminate_process_tree(
                    process,
                    expected_identity=worker_identity,
                    grace_seconds=1.2,
                    kill_grace_seconds=1.5,
                )
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "Process-tree termination failed for training worker %s; falling back to kill(): %s",
                    getattr(process, "pid", None),
                    exc,
                    exc_info=True,
                )
                try:
                    process.kill()
                except Exception:
                    logging.getLogger(__name__).debug("Direct process.kill() fallback skipped", exc_info=True)
            try:
                exit_code = process.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                    exit_code = process.wait(timeout=1.5)
                except Exception:
                    exit_code = -9
            return {
                "exit_code": exit_code,
                "cancel_detected": cancel_seen_at is not None,
                "forced_termination": forced_termination,
                "post_terminal_cleanup": terminal_seen_at is not None,
                "termination_report": termination_report,
            }
