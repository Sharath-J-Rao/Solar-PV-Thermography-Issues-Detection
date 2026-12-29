"""Narrow dynamic JSON values at API and persisted-data boundaries."""
from typing import Any


def dict_or_empty(value: object) -> dict[Any, Any]:
    """Return the original dictionary or an empty one for a malformed value."""
    return value if isinstance(value, dict) else {}


def list_or_empty(value: object) -> list[Any]:
    """Return the original list or an empty one for a malformed value."""
    return value if isinstance(value, list) else []
