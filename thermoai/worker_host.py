"""Small framework-free host for services executed inside worker processes."""
from __future__ import annotations

from types import SimpleNamespace


class HeadlessWorkerHost:
    """Hold worker service state without constructing an HTTP application."""

    def __init__(self, version: str) -> None:
        self.state = SimpleNamespace()
        self.version = version
