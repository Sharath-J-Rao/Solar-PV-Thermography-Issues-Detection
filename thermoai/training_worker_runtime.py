"""Headless training runtime composition without API or ASGI construction."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .diagnostics import configure_app_logging
from .filesystem import (
    PathBoundaryError,
    is_link_or_reparse_point,
    is_real_directory,
    is_regular_nonsymlink_file,
    reject_linked_path_components,
)
from .settings import SettingsStore
from .store import SQLiteStore
from .training_worker_service import TrainingWorkerContext
from .training_worker_services import TrainingWorkerServices


@dataclass(frozen=True)
class TrainingWorkerRuntime:
    """Concrete dependencies owned by one isolated training process."""

    store: SQLiteStore
    settings: SettingsStore
    services: TrainingWorkerServices
    executor: Any
    app_home: Path
    database_path: Path


def _resolve_worker_paths(context: TrainingWorkerContext) -> tuple[Path, Path]:
    """Constrain the database and mutable runtime state to the application home."""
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
        relative_database = database_input.relative_to(app_home_input)
    except ValueError as exc:
        raise RuntimeError("The training worker database must remain inside the selected application data directory.") from exc
    if is_link_or_reparse_point(database_input):
        raise RuntimeError("The training worker database cannot be a symbolic link or Windows reparse point.")
    if database_input.exists() and not is_regular_nonsymlink_file(database_input):
        raise RuntimeError("The training worker database must be a regular file.")
    database_input = app_home / relative_database
    try:
        reject_linked_path_components(app_home, database_input.parent, label="Training worker database directory")
        database_input.parent.mkdir(parents=True, exist_ok=True)
        reject_linked_path_components(app_home, database_input, label="Training worker database")
        if is_link_or_reparse_point(database_input):
            raise RuntimeError("The training worker database cannot be a symbolic link or Windows reparse point.")
        if database_input.exists() and not is_regular_nonsymlink_file(database_input):
            raise RuntimeError("The training worker database must be a regular file.")
    except PathBoundaryError as exc:
        raise RuntimeError(str(exc)) from exc
    return app_home, database_input.resolve(strict=False)


def create_training_runtime(context: TrainingWorkerContext) -> TrainingWorkerRuntime:
    """Create concrete training dependencies directly; never construct an API host."""
    app_home, database_path = _resolve_worker_paths(context)
    configure_app_logging(app_home)
    store = SQLiteStore(database_path)
    settings = SettingsStore(app_home / "user_settings.json")
    services = TrainingWorkerServices(context=context, app_home=app_home, store=store, settings=settings)
    return TrainingWorkerRuntime(
        store=store, settings=settings, services=services, executor=services.execute,
        app_home=app_home, database_path=database_path,
    )
