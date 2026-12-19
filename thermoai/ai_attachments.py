"""Retention policy for Co-Pilot chat attachments and staged detection input folders."""
from __future__ import annotations

import logging
import os
import re
import shutil
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .filesystem import is_link_or_reparse_point, is_real_directory

log = logging.getLogger(__name__)

_NAME = re.compile(r"^([0-9a-f]{32})(\.[a-z0-9]{1,8})$")
_HEX32_DIR = re.compile(r"^[0-9a-f]{32}$")
GRACE_SECONDS = 600.0          # never remove anything touched in the last 10 minutes
ORPHAN_SECONDS = 3600.0        # half-written pairs (missing .json or file) are removed after 1 hour
DEFAULT_RETENTION_HOURS = 24
DEFAULT_MAX_TOTAL_MIB = 4096
DEFAULT_DETECTION_INPUT_RETENTION_DAYS = 14


@dataclass(frozen=True)
class SweepResult:
    removed_attachments: int = 0
    removed_bytes: int = 0
    kept_attachments: int = 0
    kept_bytes: int = 0


def _scan(root: Path) -> dict[str, dict[str, tuple[Path, int, float]]]:
    """Group regular files by attachment ID: {id: {suffix: (path, size, mtime)}}."""
    groups: dict[str, dict[str, tuple[Path, int, float]]] = {}
    try:
        entries = list(os.scandir(root))
    except FileNotFoundError:
        return groups
    for entry in entries:
        match = _NAME.match(entry.name)
        if not match:
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if not stat.S_ISREG(info.st_mode):
            continue
        groups.setdefault(match.group(1), {})[match.group(2)] = (Path(entry.path), info.st_size, info.st_mtime)
    return groups


def _remove(group: dict[str, tuple[Path, int, float]]) -> bool:
    ok = True
    for path, _size, _mtime in group.values():
        try:
            path.unlink(missing_ok=True)
        except OSError:
            log.warning("Could not remove Co-Pilot attachment file %s", path, exc_info=True)
            ok = False
    return ok


def sweep_attachments(root: str | Path, *, max_age_seconds: float, max_total_bytes: int,
                      protect: Iterable[str] = (), now: float | None = None) -> SweepResult:
    """Delete expired/orphaned attachments, then evict oldest-first while over the size cap."""
    root = Path(root)
    now = time.time() if now is None else now
    protected = {str(item) for item in protect}
    groups = _scan(root)
    removed = removed_bytes = 0
    gone: set[str] = set()
    survivors: list[tuple[float, str, int]] = []

    def stats(group: dict[str, tuple[Path, int, float]]) -> tuple[float, int]:
        return max(item[2] for item in group.values()), sum(item[1] for item in group.values())

    for attachment_id, group in groups.items():
        mtime, size = stats(group)
        age = now - mtime
        if attachment_id in protected or age < GRACE_SECONDS:
            survivors.append((mtime, attachment_id, size))
            continue
        complete = ".json" in group and len(group) >= 2
        if age >= max_age_seconds or (not complete and age >= ORPHAN_SECONDS):
            if _remove(group):
                removed += 1
                removed_bytes += size
                gone.add(attachment_id)
                continue
        survivors.append((mtime, attachment_id, size))

    total = sum(item[2] for item in survivors)
    if total > max_total_bytes:
        for mtime, attachment_id, size in sorted(survivors):
            if total <= max_total_bytes:
                break
            if attachment_id in protected or now - mtime < GRACE_SECONDS:
                continue
            if _remove(groups[attachment_id]):
                removed += 1
                removed_bytes += size
                total -= size
                gone.add(attachment_id)
    kept = [item for item in survivors if item[1] not in gone]
    return SweepResult(removed, removed_bytes, len(kept), sum(item[2] for item in kept))


def delete_attachment(root: str | Path, attachment_id: str) -> int:
    """Remove one attachment's files. Returns the number of files deleted (0 if unknown)."""
    if not re.fullmatch(r"[0-9a-f]{32}", str(attachment_id)):
        raise ValueError("Invalid Co-Pilot attachment ID.")
    group = _scan(Path(root)).get(str(attachment_id), {})
    count = 0
    for path, _size, _mtime in group.values():
        try:
            path.unlink()
            count += 1
        except OSError:
            log.warning("Could not remove Co-Pilot attachment file %s", path, exc_info=True)
    return count


def inspect_detection_input_dir(candidate: Path) -> tuple[float, int, bool]:
    """Return ``(newest_mtime, total_bytes, unsafe)`` for one ``<32-hex>`` staging directory."""
    try:
        dir_stat = candidate.stat(follow_symlinks=False)
    except OSError:
        return 0.0, 0, True
    if not stat.S_ISDIR(dir_stat.st_mode) or is_link_or_reparse_point(candidate):
        return 0.0, 0, True
    newest = dir_stat.st_mtime
    total_bytes = 0
    try:
        for entry in os.scandir(candidate):
            info = entry.stat(follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or is_link_or_reparse_point(Path(entry.path)):
                return newest, total_bytes, True
            newest = max(newest, info.st_mtime)
            total_bytes += info.st_size
    except OSError:
        return newest, total_bytes, True
    return newest, total_bytes, False


def sweep_unreferenced_detection_inputs(
    root: str | Path,
    *,
    referenced_dirs: Iterable[Path],
    max_age_seconds: float,
    now: float | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """Remove expired ``<32-hex>`` folders under ``cache/ai_detection_inputs`` not referenced by jobs/runs."""
    root_path = Path(root)
    if not root_path.exists():
        return [], [], []
    if is_link_or_reparse_point(root_path) or not is_real_directory(root_path):
        return [], [], [f"Co-Pilot detection input root is not a real directory; cleanup skipped: {root_path}"]

    now = time.time() if now is None else now
    protected = {p.resolve(strict=False) for p in referenced_dirs}
    removed: list[str] = []
    preserved: list[str] = []
    errors: list[str] = []
    try:
        resolved_root = root_path.resolve(strict=True)
        entries = list(resolved_root.iterdir())
    except OSError as exc:
        return [], [], [f"Co-Pilot detection input scan failed: {exc}"]

    for candidate in entries:
        if not _HEX32_DIR.fullmatch(candidate.name):
            continue
        if is_link_or_reparse_point(candidate) or not is_real_directory(candidate):
            continue
        newest_mtime, _size, unsafe = inspect_detection_input_dir(candidate)
        if unsafe:
            continue
        try:
            resolved = candidate.resolve(strict=True)
        except OSError as exc:
            errors.append(f"{candidate.name}: {exc}")
            continue
        if resolved.parent != resolved_root:
            continue
        age = now - newest_mtime
        if resolved in protected:
            preserved.append(str(resolved))
            continue
        if age < GRACE_SECONDS or age < max_age_seconds:
            continue
        try:
            shutil.rmtree(resolved)
            removed.append(str(resolved))
        except OSError as exc:
            errors.append(f"{candidate.name}: {exc}")
    return removed, preserved, errors
