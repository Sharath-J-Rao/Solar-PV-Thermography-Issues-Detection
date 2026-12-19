"""Headless inference runtime composition without importing API route composition."""
from __future__ import annotations

import os
import threading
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
from .inference_adapter_cache import InferenceAdapterCache
from .inference_job_runner import InferenceJobRunner
from .inference_paths import discover_raw_image_paths
from .inference_service import InferenceExecutionService
from .settings import SettingsStore
from .store import SQLiteStore
from .worker_host import HeadlessWorkerHost


def _resolve_worker_paths(database_path: str | Path) -> tuple[Path, Path]:
    database_input = Path(database_path).expanduser().absolute()
    app_home_input = Path(os.environ.get("SOLARPV_HOME") or database_input.parent).expanduser().absolute()

    if is_link_or_reparse_point(app_home_input):
        raise RuntimeError("The application data directory cannot be a symbolic link or Windows reparse point.")
    app_home_input.mkdir(parents=True, exist_ok=True)
    if not is_real_directory(app_home_input):
        raise RuntimeError("The application data path must be a real directory.")
    app_home = app_home_input.resolve(strict=True)

    if is_link_or_reparse_point(database_input):
        raise RuntimeError("The application database cannot be a symbolic link or Windows reparse point.")
    if database_input.exists() and not is_regular_nonsymlink_file(database_input):
        raise RuntimeError("The application database must be a regular file.")
    try:
        relative_database = database_input.relative_to(app_home_input)
    except ValueError as exc:
        raise RuntimeError("The application database must remain inside the selected application data directory.") from exc
    database_input = app_home / relative_database
    try:
        reject_linked_path_components(app_home, database_input.parent, label="Application database directory")
        database_input.parent.mkdir(parents=True, exist_ok=True)
        reject_linked_path_components(app_home, database_input, label="Application database")
        if database_input.exists() and not is_regular_nonsymlink_file(database_input):
            raise RuntimeError("The application database must be a regular file.")
    except PathBoundaryError as exc:
        raise RuntimeError(str(exc)) from exc
    return app_home, database_input.resolve(strict=False)


def create_inference_runtime(database_path: str | Path) -> Any:
    """Create worker services directly; do not import ``thermoai.api``.

    The persistent child owns its SQLite connection wrapper, settings reader,
    model adapter cache, detector lock and framework-independent job runner.
    API startup is no longer responsible for composing the detection pipeline.
    """
    from .inference import InferenceMode
    from .schemas import DetectRequest

    app_home, resolved_database = _resolve_worker_paths(database_path)
    configure_app_logging(app_home)
    store = SQLiteStore(resolved_database)
    settings = SettingsStore(app_home / "user_settings.json")
    adapter_cache = InferenceAdapterCache()
    detection_lock = threading.Lock()
    runner = InferenceJobRunner(
        store=store,
        settings=settings,
        app_home=app_home,
        adapter_cache=adapter_cache,
        detection_run_lock=detection_lock,
    )
    execution_service = InferenceExecutionService(
        store=store,
        request_model=DetectRequest,
        mode_type=InferenceMode,
        raw_image_paths=discover_raw_image_paths,
        run_detection_job=runner.run_detection_job,
    )

    host = HeadlessWorkerHost(__version__)
    host.state.store = store
    host.state.settings = settings
    host.state.home_dir = app_home
    host.state.database_path = resolved_database
    host.state.inference_adapter_cache = adapter_cache
    host.state.detection_run_lock = detection_lock
    host.state.inference_job_runner = runner
    host.state.inference_service = execution_service
    host.state.execute_persisted_inference_job = execution_service.execute
    host.state.worker_reaper_stop = threading.Event()
    return host
