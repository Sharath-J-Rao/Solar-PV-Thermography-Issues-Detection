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

from .training_models import TrainRequest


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
        """Read and validate one JSON worker context file."""
        context_path = Path(path)
        try:
            value = json.loads(context_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Training worker context is unreadable or invalid JSON: {exc}") from exc
        return cls.model_validate(value)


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
