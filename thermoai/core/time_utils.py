"""Canonical UTC timestamp formatting helpers."""
from __future__ import annotations

from datetime import datetime, timezone


def utc_now_iso(*, timespec: str = "seconds") -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat(timespec=timespec)


def utc_today_iso() -> str:
    """Return the current UTC calendar date (YYYY-MM-DD)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")
