"""Headless inference runtime composition without importing API route composition."""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

from . import __version__
from .diagnostics import configure_app_logging
from .inference_adapter_cache import InferenceAdapterCache
from .inference_job_runner import InferenceJobRunner
from .inference_paths import discover_raw_image_paths
from .inference_service import InferenceExecutionService
from .settings import SettingsStore
from .store import SQLiteStore
from .worker_host import HeadlessWorkerHost


def _resolve_worker_paths(database_path: str | Path) -> tuple[Path, Path]:
    from .filesystem import resolve_jailed_worker_database_paths
    database_input = Path(database_path).expanduser().absolute()
    app_home_input = Path(os.environ.get("SOLARPV_HOME") or database_input.parent).expanduser().absolute()
    return resolve_jailed_worker_database_paths(
        app_home_input, database_input, create_app_home=True, owner_label="application"
    )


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
    # Detached workers must load the same persisted VLM provider and encrypted credentials as the API.
    from .ai_provider import configure_fallback
    from .secret_store import SecretStore
    configure_fallback(settings, SecretStore(app_home), SecretStore(app_home, name="vlm_api_key"))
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
