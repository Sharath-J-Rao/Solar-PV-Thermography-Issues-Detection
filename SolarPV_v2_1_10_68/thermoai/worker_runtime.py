"""Headless runtime construction for isolated inference worker processes."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def create_inference_runtime(database_path: str | Path) -> Any:
    """Create a headless host for the current shared inference execution handlers.

    This avoids constructing FastAPI or registering routes, but the execution
    closures are still initialized by the API composition module. The factory is
    retained as the worker-facing seam until those closures are extracted.
    """
    from .api import create_app

    return create_app(database_path, recover_jobs=False, worker_mode=True)
