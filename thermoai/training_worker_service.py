"""API-independent training worker context and terminal-state handling.

The model execution handler is injected by a framework-independent training
runtime. This module owns the process-facing contract so validation, failure
handling, cleanup and terminal-state checks do not import the API package.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from .filesystem import (open_regular_file_verified, reject_linked_path_components,
                         is_regular_nonsymlink_file, is_link_or_reparse_point,
                         is_real_directory)
from .training_models import TrainRequest

_MAX_WORKER_CONTEXT_BYTES = 32 * 1024 * 1024


class TrainingWorkerContext(BaseModel):
    """Validated durable job context written by the API before process launch."""

    model_config = ConfigDict(extra="forbid")

    database_path: str = Field(min_length=1, max_length=4096)
    app_home: str = Field(min_length=1, max_length=4096)
    project_id: str = Field(min_length=1, max_length=128)
    run_id: str = Field(min_length=1, max_length=128)
    job_id: str = Field(min_length=1, max_length=128, pattern="^[A-Za-z0-9_-]+$")
    cancel_file: str = Field(min_length=1, max_length=4096)
    pause_file: str | None = Field(default=None, max_length=4096)
    dispatch_owner: str | None = Field(default=None, max_length=128)
    request: dict[str, Any]

    @classmethod
    def read_file(cls, path: str | Path) -> "TrainingWorkerContext":
        """Read a bounded, regular context file and bind cleanup paths to this job."""
        context_path = Path(path).expanduser().absolute()
        if not is_regular_nonsymlink_file(context_path):
            raise ValueError("Training worker context must be an existing regular, non-linked file.")
        try:
            with open_regular_file_verified(context_path) as stream:
                raw = stream.read(_MAX_WORKER_CONTEXT_BYTES + 1)
            if len(raw) > _MAX_WORKER_CONTEXT_BYTES:
                raise ValueError("Training worker context exceeds the 32 MiB size limit.")
            value = json.loads(raw.decode("utf-8"))
            context = cls.model_validate(value)
        except ValueError:
            raise
        except OSError as exc:
            raise ValueError("Training worker context is unreadable or invalid JSON.") from exc

        # The worker service later removes its context, cancel, and pause files.
        # Accept only the exact per-job paths created by the API, never arbitrary
        # paths supplied by a modified JSON context.
        app_home = Path(context.app_home).expanduser().absolute()
        worker_directory = app_home / "cache" / "training_workers"
        expected_context = worker_directory / f"{context.job_id}.json"
        expected_cancel = worker_directory / f"{context.job_id}.cancel"
        expected_pause = worker_directory / f"{context.job_id}.pause"
        if context_path != expected_context:
            raise ValueError("Training worker context path does not match the application/job identity.")
        if Path(context.cancel_file).expanduser().absolute() != expected_cancel:
            raise ValueError("Training worker cancellation path does not match the job identity.")
        if context.pause_file and Path(context.pause_file).expanduser().absolute() != expected_pause:
            raise ValueError("Training worker pause path does not match the job identity.")
        if is_link_or_reparse_point(app_home) or not is_real_directory(app_home):
            raise ValueError("Training worker application home must be a real directory, not a link or reparse point.")
        database_path = Path(context.database_path).expanduser().absolute()
        try:
            database_path.parent.absolute().relative_to(app_home.absolute())
        except ValueError as exc:
            raise ValueError("Training worker database must remain inside the application directory.") from exc
        if is_link_or_reparse_point(database_path):
            raise ValueError("Training worker database cannot be a symbolic link or reparse point.")
        if database_path.exists() and not is_regular_nonsymlink_file(database_path):
            raise ValueError("Training worker database must be a regular, non-linked file.")
        try:
            reject_linked_path_components(app_home, worker_directory, label="Training worker context directory")
            reject_linked_path_components(app_home, context_path, label="Training worker context file")
            reject_linked_path_components(app_home, database_path.parent, label="Training worker database directory")
        except (OSError, ValueError) as exc:
            raise ValueError("Training worker context or database path contains an unsafe component.") from exc
        if not worker_directory.is_dir() or not is_regular_nonsymlink_file(context_path):
            raise ValueError("Training worker context path is missing or unsafe.")
        return context


class TrainingWorkerService:
    """Execute one parsed request through an injected domain handler and store."""

    def __init__(
        self,
        *,
        context: TrainingWorkerContext,
        context_path: str | Path,
        store: Any,
        executor: Callable[[TrainRequest], Any],
    ) -> None:
        self.context = context
        self.context_path = Path(context_path)
        self.store = store
        self.executor = executor

    def _cleanup_owned_file(self, value: str | Path | None, *, label: str) -> None:
        """Best-effort unlink of a regular file confined beneath this app home.

        Cleanup is deliberately non-fatal: an unexpected filesystem problem must
        not mask the executor's failure or change a terminal job result.
        """
        if not value:
            return
        app_home = Path(self.context.app_home).expanduser().absolute()
        candidate = Path(value).expanduser()
        try:
            safe_path = reject_linked_path_components(app_home, candidate, label=label)
            if is_regular_nonsymlink_file(safe_path):
                safe_path.unlink(missing_ok=True)
            elif safe_path.exists():
                logging.warning("Retaining non-regular %s worker artifact; cleanup refused.", label)
        except (OSError, RuntimeError, ValueError) as exc:
            logging.warning("Could not safely clean %s worker artifact; leaving it in place (%s).",
                            label, type(exc).__name__)

    def run(self) -> int:
        """Run once, persist uncaught errors, enforce terminal DB status, and clean worker files."""
        timeout_timer: threading.Timer | None = None
        timeout_triggered = threading.Event()
        raw_timeout = os.environ.get("SOLARPV_TRAINING_JOB_TIMEOUT_SECONDS", "").strip()
        try:
            timeout_seconds = float(raw_timeout) if raw_timeout else 0.0
        except ValueError:
            timeout_seconds = 0.0
        if timeout_seconds > 0:
            def _on_timeout() -> None:
                timeout_triggered.set()
                try:
                    app_home = Path(self.context.app_home).expanduser().absolute()
                    cancel_target = reject_linked_path_components(
                        app_home, Path(self.context.cancel_file).expanduser(),
                        label="training cancellation marker",
                    )
                    if not is_link_or_reparse_point(cancel_target) and not cancel_target.exists():
                        flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                                 | getattr(os, "O_NOFOLLOW", 0))
                        fd = os.open(str(cancel_target), flags, 0o600)
                        try:
                            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                                fd = -1
                                stream.write(datetime.now(timezone.utc).isoformat(timespec="seconds"))
                        finally:
                            if fd >= 0:
                                os.close(fd)
                except Exception:
                    logging.warning("Could not write training timeout cancel marker for %s", self.context.job_id, exc_info=True)
            timeout_timer = threading.Timer(timeout_seconds, _on_timeout)
            timeout_timer.daemon = True
            timeout_timer.start()
        try:
            if not callable(self.executor):
                raise RuntimeError("Training worker execution handler is unavailable")
            request = TrainRequest.model_validate(self.context.request)
            self.executor(request)
            latest = self.store.get_job_status(self.context.job_id) if hasattr(self.store, "get_job_status") else self.store.get_job(self.context.job_id)
            if latest and latest.get("status") in {"queued", "running"}:
                cancelling = str(latest.get("phase") or "").casefold() == "cancelling" or timeout_triggered.is_set()
                self.store.update_job(
                    self.context.job_id,
                    status="cancelled" if cancelling else "failed",
                    phase="timeout" if timeout_triggered.is_set() else ("cancelled" if cancelling else "worker_incomplete"),
                    message=(
                        f"Training job exceeded the {timeout_seconds:g}s timeout and was cancelled safely."
                        if timeout_triggered.is_set()
                        else ("Training worker stopped after a cancellation request." if cancelling else "Training handler returned without recording a terminal job state.")
                    ),
                    error=(
                        {"type": "JobTimeout", "timeout_seconds": timeout_seconds}
                        if timeout_triggered.is_set()
                        else (None if cancelling else {"type": "WorkerIncomplete"})
                    ),
                )
        except BaseException as exc:
            from .training_control import TrainingCancelled
            cancel_p = Path(self.context.cancel_file).expanduser()
            cancelled_by_marker = isinstance(exc, TrainingCancelled) or (
                isinstance(exc, KeyboardInterrupt) and is_regular_nonsymlink_file(cancel_p)
            )
            try:
                self.store.update_job(
                    self.context.job_id,
                    status="cancelled" if cancelled_by_marker else "failed",
                    phase="cancelled" if cancelled_by_marker else "worker_exception",
                    message="Training worker stopped after a cancellation request." if cancelled_by_marker else "The isolated training process failed.",
                    error=None if cancelled_by_marker else {
                        "type": type(exc).__name__,
                        "message": str(exc),
                        "traceback": traceback.format_exc()[-12000:],
                    },
                )
            except Exception:
                traceback.print_exc()
            if cancelled_by_marker:
                print("Training worker stopped cleanly after cancellation.", flush=True)
                return 0
            print(f"TRAINING WORKER FAILED: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            return 1
        finally:
            if timeout_timer is not None:
                timeout_timer.cancel()
            self._cleanup_owned_file(self.context.cancel_file, label="training cancellation marker")
            self._cleanup_owned_file(self.context.pause_file, label="training pause marker")
            self._cleanup_owned_file(self.context_path, label="training context")

        job = self.store.get_job(self.context.job_id)
        if not job or job.get("status") not in {"completed", "cancelled"}:
            print("Training handler returned without a terminal persistent job record.", file=sys.stderr, flush=True)
            return 2
        print(f"Training worker finished with status: {job['status']}.", flush=True)
        return 0
