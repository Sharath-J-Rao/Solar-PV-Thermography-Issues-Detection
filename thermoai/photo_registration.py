"""Backward-compatible import shim for the optional raw-frame registration plugin.

The implementation lives under :mod:`thermoai.plugins` and is imported only when
raw-frame/Option 2 registration is requested. Private helpers remain accessible
for historical integrations and existing diagnostic tooling.
"""
from __future__ import annotations

from importlib import import_module
from typing import Any

_implementation = import_module("thermoai.plugins.raw_frame_registration")


def __getattr__(name: str) -> Any:
    return getattr(_implementation, name)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(dir(_implementation)))
