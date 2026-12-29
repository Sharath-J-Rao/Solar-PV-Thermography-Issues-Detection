"""Canonical tuned SQLite connection helper for auxiliary ledgers and read-only probes.

Enforces a 30-second busy timeout (`PRAGMA busy_timeout=30000`), WAL journaling,
`PRAGMA synchronous=NORMAL`, and `PRAGMA temp_store=MEMORY` so sidecar SQLite stores
never stall with short 5-10s lock timeouts under concurrent training/inference load.
"""
from __future__ import annotations

import logging
from pathlib import Path
import sqlite3
from typing import Any
import urllib.parse

logger = logging.getLogger(__name__)

DEFAULT_SQLITE_BUSY_TIMEOUT_MS = 30000


def open_tuned_sqlite(
    path: str | Path,
    *,
    busy_timeout_ms: int = DEFAULT_SQLITE_BUSY_TIMEOUT_MS,
    wal: bool = True,
    foreign_keys: bool = False,
    read_only: bool = False,
    row_factory: Any = sqlite3.Row,
) -> sqlite3.Connection:
    """Open a SQLite connection with consistent lock-resilience and WAL pragmas."""
    timeout_ms = max(1000, int(busy_timeout_ms))
    timeout_sec = timeout_ms / 1000.0
    if read_only:
        src = Path(path).resolve()
        uri = f"file:{urllib.parse.quote(src.as_posix())}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=timeout_sec)
    else:
        conn = sqlite3.connect(path, timeout=timeout_sec)
    if row_factory is not None:
        conn.row_factory = row_factory
    conn.execute(f"PRAGMA busy_timeout={timeout_ms}")
    if not read_only:
        if wal:
            try:
                conn.execute("PRAGMA journal_mode=WAL")
            except sqlite3.OperationalError:
                logger.debug("SQLite WAL pragma skipped for %s", path, exc_info=True)
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
    if foreign_keys:
        conn.execute("PRAGMA foreign_keys=ON")
    return conn
