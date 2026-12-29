"""Canonical atomic file writers with O_NOFOLLOW, fsync, and Windows lock-retry backoff."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import time
from typing import Any
import uuid

from ..filesystem import is_link_or_reparse_point

logger = logging.getLogger(__name__)


def atomic_replace_with_retry(
    src: str | Path,
    dest: str | Path,
    *,
    max_retries: int = 6,
    retry_delay_seconds: float = 0.025,
) -> Path:
    """Atomically replace `dest` with `src`, retrying transient Windows PermissionError locks."""
    src_p = Path(src)
    dest_p = Path(dest)
    if is_link_or_reparse_point(dest_p):
        raise PermissionError(f"Refusing atomic replace over symlink or reparse point: {dest_p}")
    attempts = max(1, int(max_retries))
    for attempt in range(attempts):
        try:
            os.replace(str(src_p), str(dest_p))
            return dest_p
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(float(retry_delay_seconds) * (2 ** attempt))
    return dest_p


def atomic_write_bytes(
    target: str | Path,
    payload: bytes,
    *,
    mode: int = 0o600,
    fsync: bool = True,
    max_retries: int = 6,
    retry_delay_seconds: float = 0.025,
) -> Path:
    """Atomically write bytes to `target` using a same-directory O_NOFOLLOW temp file + fsync + replace retry."""
    dest = Path(target)
    if is_link_or_reparse_point(dest.parent) or is_link_or_reparse_point(dest):
        raise PermissionError(f"Refusing atomic write through symlink or reparse point: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f".{dest.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(str(tmp), flags, mode)
        try:
            view = memoryview(payload)
            total = 0
            while total < len(view):
                written = os.write(fd, view[total:])
                if written <= 0:
                    raise OSError("Short write during atomic_write_bytes")
                total += written
            if fsync:
                os.fsync(fd)
        finally:
            os.close(fd)
        return atomic_replace_with_retry(
            tmp,
            dest,
            max_retries=max_retries,
            retry_delay_seconds=retry_delay_seconds,
        )
    finally:
        if tmp.exists():
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                logger.debug("Temporary atomic file cleanup skipped for %s", tmp)


def atomic_write_text(
    target: str | Path,
    text: str,
    *,
    encoding: str = "utf-8",
    mode: int = 0o600,
    fsync: bool = True,
    max_retries: int = 6,
    retry_delay_seconds: float = 0.025,
) -> Path:
    """Atomically write UTF-8 text to `target` with fsync and Windows lock-retry backoff."""
    return atomic_write_bytes(
        target,
        text.encode(encoding),
        mode=mode,
        fsync=fsync,
        max_retries=max_retries,
        retry_delay_seconds=retry_delay_seconds,
    )


def atomic_write_json(
    target: str | Path,
    document: Any,
    *,
    indent: int | None = 2,
    ensure_ascii: bool = False,
    allow_nan: bool = True,
    separators: tuple[str, str] | None = None,
    trailing_newline: bool = True,
    mode: int = 0o600,
    fsync: bool = True,
    max_retries: int = 6,
    retry_delay_seconds: float = 0.025,
) -> Path:
    """Serialize `document` as UTF-8 JSON and write atomically via `atomic_write_bytes`."""
    dumped = json.dumps(
        document,
        indent=indent,
        ensure_ascii=ensure_ascii,
        allow_nan=allow_nan,
        separators=separators,
    )
    if trailing_newline:
        dumped += "\n"
    return atomic_write_bytes(
        target,
        dumped.encode("utf-8"),
        mode=mode,
        fsync=fsync,
        max_retries=max_retries,
        retry_delay_seconds=retry_delay_seconds,
    )
