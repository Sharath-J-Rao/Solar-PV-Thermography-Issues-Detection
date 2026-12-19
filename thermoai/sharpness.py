"""Backward-compatible import shim for optional raw-frame sharpness helpers."""
from __future__ import annotations

from importlib import import_module
from typing import Any

_implementation = import_module("thermoai.plugins.sharpness")


def __getattr__(name: str) -> Any:
    return getattr(_implementation, name)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(dir(_implementation)))
