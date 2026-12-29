"""Explicit API-independent dependency container for one training worker."""
from __future__ import annotations

import logging
import os
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .filesystem import PathBoundaryError, resolve_within_root
from .settings import SettingsError
from .store import process_identity_for_pid


class TrainingExecutionError(RuntimeError):
    """Worker-side domain error carrying an API-compatible status/detail pair."""

    def __init__(self, status_code: int = 500, detail: Any = None, **_kwargs: Any) -> None:
        super().__init__(str(detail if detail is not None else status_code))
        self.status_code = int(status_code)
        self.detail = detail


class TrainingWorkerServices:
    """Own concrete dependencies used by training-job execution."""

    def __init__(self, *, context: Any, app_home: Path, store: Any, settings: Any) -> None:
        self.context = context
        self.app_home = Path(app_home)
        self.store = store
        self.settings = settings
        self.active_training_job_id: str | None = context.job_id
        self.training_run_lock = threading.Lock()
        self._snapshot_lock = threading.RLock()
        self._snapshot: dict[str, Any] = {
            "status": "idle", "run_name": None, "run_dir": None, "metrics": None,
            "started_utc": None, "ended_utc": None, "error": None,
        }
        self.worker_started_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def health(self) -> dict[str, Any]:
        """Return a local dependency-light readiness snapshot."""
        return {
            "status": "ready", "worker_type": "training_process",
            "job_id": self.context.job_id, "pid": os.getpid(),
            "process_identity": process_identity_for_pid(os.getpid()),
            "started_utc": self.worker_started_utc,
            "api_imported": "thermoai.api" in sys.modules,
        }

    def update_training_snapshot(self, **values: Any) -> None:
        """Execute update training snapshot on ``TrainingWorkerServices``."""
        with self._snapshot_lock:
            self._snapshot.update(values)
            snapshot = dict(self._snapshot)
        job_id = self.active_training_job_id
        if not job_id:
            return
        status_value = str(values.get("status", snapshot.get("status", "running")))
        status_map = {
            "preparing": "running", "running": "running", "paused": "running",
            "completed": "completed", "failed": "failed", "cancelled": "cancelled",
        }
        mapped_status = status_map.get(status_value)
        if not mapped_status:
            return
        progress = {key: value for key, value in snapshot.items() if key not in {"status", "error", "metrics"}}
        try:
            existing = self.store.get_job_status(job_id)
            if existing:
                progress = {**(existing.get("progress") or {}), **progress}
            progress.update({
                "worker_type": "training_process",
                "worker_pid": os.getpid(),
                "worker_identity": process_identity_for_pid(os.getpid()),
                "worker_run_id": self.context.run_id,
                "worker_started_utc": self.worker_started_utc,
                "worker_heartbeat_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "worker_health": "ready",
            })
            raw_err = values.get("error")
            if mapped_status == "failed":
                if isinstance(raw_err, dict):
                    norm_err: dict[str, Any] | None = raw_err
                elif existing and isinstance(existing.get("error"), dict):
                    norm_err = existing.get("error")
                elif raw_err is not None:
                    norm_err = {"type": "TrainingError", "message": str(raw_err)}
                else:
                    norm_err = None
            else:
                norm_err = None
            default_msg = (
                "Training completed." if status_value == "completed"
                else ("Training stopped at a safe batch/epoch boundary." if status_value == "cancelled"
                      else ("Training failed." if status_value == "failed" else f"Training {status_value}…"))
            )
            self.store.update_job(
                job_id, status=mapped_status, phase=status_value,
                message=str(values.get("message") or default_msg),
                progress=progress,
                error=norm_err,
            )
        except Exception:
            logging.exception("Could not persist training job %s", job_id)

    def normalize_legacy_virtual_dataset_request(self, request: Any) -> Any:
        """Normalize expired virtual-merge YAML inputs to their durable source."""
        if getattr(request, "feedback_only_training", False) or request.dataset_parent or not request.data_yaml:
            return request
        candidate = Path(request.data_yaml).expanduser().resolve()
        cache_root = (self.app_home / "cache" / "datasets").resolve()
        try:
            relative = candidate.relative_to(cache_root)
        except ValueError:
            return request
        if (candidate.name.casefold() != "data.yaml" or len(relative.parts) != 2
                or not relative.parts[0].casefold().startswith("virtual_merge_")):
            return request
        from .training import TrainingDataError, infer_dataset_parent_from_prepared_summary
        try:
            source_parent = infer_dataset_parent_from_prepared_summary(request.prepared_dataset_summary)
        except TrainingDataError as exc:
            raise TrainingExecutionError(422, str(exc)) from exc
        logging.warning(
            "Normalizing legacy virtual dataset request for training job %s: cache_yaml=%s source_parent=%s",
            self.context.job_id, candidate, source_parent,
        )
        return request.model_copy(update={"dataset_parent": str(source_parent), "data_yaml": None})

    def resolve_configured_runs_dir(self, value: str | Path | None) -> Path:
        """Execute resolve configured runs dir on ``TrainingWorkerServices``."""
        try:
            return resolve_within_root(
                self.app_home, Path(value or "runs/obb").expanduser(),
                label="RunsDir", must_exist=False,
            )
        except PathBoundaryError as exc:
            raise SettingsError("RunsDir must remain inside the selected installation folder") from exc

    def negative_sample_store(self) -> Any:
        """Execute negative sample store on ``TrainingWorkerServices``."""
        from .negative_samples import NegativeSampleStore
        return NegativeSampleStore(self.app_home / "negative_samples" / "negative_samples.json")

    def execute(self, request: Any) -> dict[str, Any]:
        """Execute execute on ``TrainingWorkerServices``."""
        from .training_job_runner import execute_training_job
        return execute_training_job(request, services=self, http_exception_cls=TrainingExecutionError)
