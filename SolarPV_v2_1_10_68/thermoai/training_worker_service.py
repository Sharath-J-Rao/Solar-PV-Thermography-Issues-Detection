"""API-independent training worker context and terminal-state handling.

The model execution handler is currently injected by API composition. This module
owns the process-facing contract so its validation, failure handling, cleanup and
terminal-state checks can run without importing the API package.
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from .filesystem import (open_regular_file_verified, reject_linked_path_components,
                         is_regular_nonsymlink_file, normalized_path_key)
from .training_models import TrainRequest

_MAX_WORKER_CONTEXT_BYTES = 1024 * 1024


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
                raise ValueError("Training worker context exceeds the 1 MiB size limit.")
            value = json.loads(raw.decode("utf-8"))
            context = cls.model_validate(value)
        except ValueError:
            raise
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Training worker context is unreadable or invalid JSON.") from exc

        # The worker service later removes its context, cancel, and pause files.
        # Accept only the exact per-job paths created by the API, never arbitrary
        # paths supplied by a modified JSON context.
        app_home = Path(context.app_home).expanduser().absolute()
        worker_directory = app_home / "cache" / "training_workers"
        expected_context = worker_directory / f"{context.job_id}.json"
        expected_cancel = worker_directory / f"{context.job_id}.cancel"
        expected_pause = worker_directory / f"{context.job_id}.pause"
        if normalized_path_key(context_path) != normalized_path_key(expected_context):
            raise ValueError("Training worker context path does not match the application/job identity.")
        if normalized_path_key(context.cancel_file) != normalized_path_key(expected_cancel):
            raise ValueError("Training worker cancellation path does not match the job identity.")
        if context.pause_file and normalized_path_key(context.pause_file) != normalized_path_key(expected_pause):
            raise ValueError("Training worker pause path does not match the job identity.")
        try:
            reject_linked_path_components(app_home, worker_directory, label="Training worker context directory")
            reject_linked_path_components(app_home, context_path, label="Training worker context file")
        except (OSError, ValueError) as exc:
            raise ValueError("Training worker context directory contains an unsafe path component.") from exc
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

    def run(self) -> int:
        """Run once, persist uncaught errors, clean worker files, and verify status."""
        if not callable(self.executor):
            raise RuntimeError("Training worker execution handler is unavailable")

        request = TrainRequest.model_validate(self.context.request)
        try:
            self.executor(request)
        except BaseException as exc:
            try:
                self.store.update_job(
                    self.context.job_id,
                    status="failed",
                    phase="worker_exception",
                    message="The isolated training process failed.",
                    error={
                        "type": type(exc).__name__,
                        "message": str(exc),
                        "traceback": traceback.format_exc()[-12000:],
                    },
                )
            except Exception:
                traceback.print_exc()
            print(f"TRAINING WORKER FAILED: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            return 1
        finally:
            cancel_file = Path(self.context.cancel_file)
            cancel_file.unlink(missing_ok=True)
            if self.context.pause_file:
                Path(self.context.pause_file).unlink(missing_ok=True)
            self.context_path.unlink(missing_ok=True)

        job = self.store.get_job(self.context.job_id)
        if not job or job.get("status") not in {"completed", "cancelled"}:
            print("Training handler returned without a terminal persistent job record.", file=sys.stderr, flush=True)
            return 2
        print(f"Training worker finished with status: {job['status']}.", flush=True)
        return 0
