"""Headless training runtime composition without API or ASGI construction."""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import __version__
from .diagnostics import configure_app_logging
from .filesystem import (
    PathBoundaryError,
    is_link_or_reparse_point,
    is_real_directory,
    is_regular_nonsymlink_file,
    reject_linked_path_components,
)
from .settings import SettingsError, SettingsStore
from .store import SQLiteStore, process_identity_for_pid
from .training_job_runner import execute_training_job
from .training_models import TrainRequest
from .training_worker_service import TrainingWorkerContext
from .worker_host import HeadlessWorkerHost


class TrainingExecutionError(RuntimeError):
    """HTTP-independent exception carrying an API-compatible status and detail."""

    def __init__(self, status_code: int = 500, detail: Any = None, **_kwargs: Any) -> None:
        super().__init__(str(detail if detail is not None else status_code))
        self.status_code = int(status_code)
        self.detail = detail


@dataclass(frozen=True)
class TrainingWorkerRuntime:
    """Services owned by one isolated training process."""

    host: HeadlessWorkerHost
    store: SQLiteStore
    settings: SettingsStore
    executor: Any
    app_home: Path
    database_path: Path


def _resolve_worker_paths(context: TrainingWorkerContext) -> tuple[Path, Path]:
    """Constrain the database and all mutable runtime state to the application home."""
    app_home_input = Path(context.app_home).expanduser().absolute()
    database_input = Path(context.database_path).expanduser().absolute()

    if is_link_or_reparse_point(app_home_input):
        raise RuntimeError("The application data directory cannot be a symbolic link or Windows reparse point.")
    if not app_home_input.exists():
        raise RuntimeError("The application data directory no longer exists.")
    if not is_real_directory(app_home_input):
        raise RuntimeError("The application data path must be a real directory.")
    app_home = app_home_input.resolve(strict=True)

    try:
        database_input.parent.absolute().relative_to(app_home_input)
    except ValueError as exc:
        raise RuntimeError("The training worker database must remain inside the selected application data directory.") from exc
    if is_link_or_reparse_point(database_input):
        raise RuntimeError("The training worker database cannot be a symbolic link or Windows reparse point.")
    if database_input.exists() and not is_regular_nonsymlink_file(database_input):
        raise RuntimeError("The training worker database must be a regular file.")
    try:
        reject_linked_path_components(app_home, database_input.parent, label="Training worker database directory")
        database_input.parent.mkdir(parents=True, exist_ok=True)
        # Recheck after directory creation and immediately before SQLite opens the DB.
        reject_linked_path_components(app_home, database_input.parent, label="Training worker database directory")
        if is_link_or_reparse_point(database_input):
            raise RuntimeError("The training worker database cannot be a symbolic link or Windows reparse point.")
        if database_input.exists() and not is_regular_nonsymlink_file(database_input):
            raise RuntimeError("The training worker database must be a regular file.")
    except PathBoundaryError as exc:
        raise RuntimeError(str(exc)) from exc
    return app_home, database_input.resolve(strict=False)


def create_training_runtime(context: TrainingWorkerContext) -> TrainingWorkerRuntime:
    """Create training dependencies directly; never import ``thermoai.api``.

    The worker process needs SQLite, settings, the training executor and durable
    progress updates. It does not need route registration, middleware, UI state,
    integrations or a FastAPI application.
    """
    app_home, database_path = _resolve_worker_paths(context)
    configure_app_logging(app_home)
    store = SQLiteStore(database_path)
    settings = SettingsStore(app_home / "user_settings.json")

    host = HeadlessWorkerHost(__version__)
    host.state.home_dir = app_home
    host.state.database_path = database_path
    host.state.store = store
    host.state.settings = settings
    host.state.training_worker_context = context.model_dump()
    host.state.active_training_job_id = context.job_id
    host.state.training_run_lock = threading.Lock()
    host.state.training_snapshot_lock = threading.RLock()
    host.state.training_snapshot = {
        "status": "idle", "run_name": None, "run_dir": None, "metrics": None,
        "started_utc": None, "ended_utc": None, "error": None,
    }

    def update_training_snapshot(**values: Any) -> None:
        with host.state.training_snapshot_lock:
            host.state.training_snapshot.update(values)
            snapshot = dict(host.state.training_snapshot)
        job_id = host.state.active_training_job_id
        if not job_id:
            return
        status_value = str(values.get("status", snapshot.get("status", "running")))
        status_map = {
            "preparing": "running", "running": "running", "completed": "completed",
            "failed": "failed", "cancelled": "cancelled",
        }
        mapped_status = status_map.get(status_value)
        if not mapped_status:
            return
        progress = {key: value for key, value in snapshot.items()
                    if key not in {"status", "error", "metrics"}}
        try:
            existing = store.get_job_status(job_id)
            if existing:
                progress = {**(existing.get("progress") or {}), **progress}
            progress.update({
                "worker_type": "training_process",
                "worker_pid": os.getpid(),
                "worker_identity": process_identity_for_pid(os.getpid()),
                "worker_run_id": context.run_id,
            })
            store.update_job(
                job_id, status=mapped_status, phase=status_value,
                message=str(values.get("message") or f"Training {status_value}…"),
                progress=progress,
                error=values.get("error") if mapped_status == "failed" else None,
            )
        except Exception:
            logging.exception("Could not persist training job %s", job_id)

    def normalize_legacy_virtual_dataset_request(request: TrainRequest) -> TrainRequest:
        """Convert legacy temporary cache YAML references into durable source parents."""
        if request.dataset_parent or not request.data_yaml:
            return request
        candidate = Path(request.data_yaml).expanduser().resolve()
        cache_root = (app_home / "cache" / "datasets").resolve()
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
            context.job_id, candidate, source_parent,
        )
        return request.model_copy(update={"dataset_parent": str(source_parent), "data_yaml": None})

    def resolve_configured_runs_dir(value: str | Path | None) -> Path:
        from .filesystem import resolve_within_root
        try:
            return resolve_within_root(app_home, Path(value or "runs/obb").expanduser(),
                                      label="RunsDir", must_exist=False)
        except PathBoundaryError as exc:
            raise SettingsError("RunsDir must remain inside the selected installation folder") from exc

    def negative_sample_store():
        from .negative_samples import NegativeSampleStore
        return NegativeSampleStore(app_home / "negative_samples" / "negative_samples.json")

    def executor(request: TrainRequest) -> dict[str, Any]:
        return execute_training_job(
            request,
            host=host,
            app_home=app_home,
            settings=settings,
            store=store,
            negative_sample_store=negative_sample_store,
            normalize_legacy_virtual_dataset_request=normalize_legacy_virtual_dataset_request,
            resolve_configured_runs_dir=resolve_configured_runs_dir,
            update_training_snapshot=update_training_snapshot,
            http_exception_cls=TrainingExecutionError,
        )

    host.state.update_training_snapshot = update_training_snapshot
    host.state.start_training_handler = executor
    return TrainingWorkerRuntime(
        host=host, store=store, settings=settings, executor=executor,
        app_home=app_home, database_path=database_path,
    )
