"""Headless runtime construction for isolated inference worker processes."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def create_inference_runtime(database_path: str | Path) -> Any:
    """Create the shared inference execution services without constructing FastAPI.

    The public API and worker deliberately share the same validated execution
    closures and persistence operations. Worker mode uses a small state/decorator
    host and skips router construction, middleware and ASGI application setup.
    """
    from .api import create_app

    return create_app(database_path, recover_jobs=False, worker_mode=True)
