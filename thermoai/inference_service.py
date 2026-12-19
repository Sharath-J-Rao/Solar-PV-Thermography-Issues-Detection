"""Framework-independent dispatch boundary for persisted inference jobs.

This module owns the database-to-pipeline handoff only. It deliberately does not
import FastAPI, create routes, or create the model adapter; those dependencies are
injected by the desktop service while the extraction proceeds incrementally.
"""
from __future__ import annotations

from typing import Any, Callable


class InferenceExecutionService:
    """Validate persisted job records and dispatch them to the inference pipeline."""

    def __init__(
        self,
        *,
        store: Any,
        request_model: Any,
        mode_type: Any,
        raw_image_paths: Callable[[str], list[str]],
        run_detection_job: Callable[..., None],
    ) -> None:
        self.store = store
        self.request_model = request_model
        self.mode_type = mode_type
        self.raw_image_paths = raw_image_paths
        self.run_detection_job = run_detection_job

    def execute(self, job_id: str, dispatch_owner: str | None = None) -> None:
        """Reload and validate a persisted inference request before running it."""
        item = self.store.get_job(job_id)
        if item is None or item.get("kind") != "inference":
            raise RuntimeError(f"Inference job {job_id} was not found in the database.")
        # A claimed job may run only when the caller presents its exact persisted owner.
        persisted_owner = str((item.get("progress") or {}).get("dispatch_owner") or "")
        if persisted_owner and (not dispatch_owner or dispatch_owner != persisted_owner):
            raise RuntimeError(f"Inference job {job_id} is reserved by another worker.")
        if dispatch_owner and dispatch_owner != persisted_owner:
            raise RuntimeError(f"Inference job {job_id} is not owned by this worker.")
        request = self.request_model.model_validate(item.get("request") or {})
        mode = self.mode_type(request.mode)
        raw_paths = self.raw_image_paths(request.raw_folder_path) if request.raw_folder_path else []
        if dispatch_owner is None:
            self.run_detection_job(job_id, request, mode, raw_paths)
        else:
            self.run_detection_job(job_id, request, mode, raw_paths, dispatch_owner=dispatch_owner)
