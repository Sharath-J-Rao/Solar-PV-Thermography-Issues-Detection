"""Operational logging and privacy-filtered support bundle generation.

Support bundles contain environment metadata, SQLite health checks, recent job
summaries and bounded/redacted application logs. They deliberately exclude the
application database, user settings, imagery, datasets and model weights.
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import platform
import re
import sqlite3
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any

from .filesystem import (is_link_or_reparse_point, is_link_or_reparse_stat, is_real_directory, is_regular_nonsymlink_file,
                         open_regular_file_verified, reject_linked_path_components, resolve_within_root)

LOG_MAX_BYTES = 4 * 1024 * 1024
LOG_BACKUP_COUNT = 4
SUPPORT_LOG_LIMIT = 512 * 1024
SUPPORT_MAX_LOGS = 5
SUPPORT_MAX_BUNDLE_BYTES = 8 * 1024 * 1024

_SECRET_PATTERNS = (
    re.compile(r"(/shared-metrics/)[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])"),
    re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[A-Za-z0-9._~+/-]+=*"),
    re.compile(r"(?i)((?:password|passwd|secret|token|api[_-]?key)\s*[:=]\s*)([^\s,;]+)"),
)


class _JsonLogFormatter(logging.Formatter):
    """Emit one compact JSON object per log record for predictable support logs."""

    def format(self, record: logging.LogRecord) -> str:
        try:
            message = record.getMessage()
        except Exception:
            message = "Log message formatting failed"
        for pattern in _SECRET_PATTERNS:
            message = pattern.sub(r"\1[REDACTED]", message)
        payload: dict[str, Any] = {
            "timestamp_utc": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": message,
            "process_id": record.process,
            "thread": record.threadName,
        }
        if record.exc_info:
            exception_text = self.formatException(record.exc_info)
            for pattern in _SECRET_PATTERNS:
                exception_text = pattern.sub(r"\1[REDACTED]", exception_text)
            payload["exception"] = exception_text[-12000:]
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_app_logging(app_home: str | Path) -> Path:
    """Install one rotating log per process without duplicating handlers."""
    home_input = Path(app_home).expanduser().absolute()
    if is_link_or_reparse_point(home_input) or not is_real_directory(home_input):
        raise RuntimeError("The application home must be a real directory, not a link or reparse point.")
    home = home_input.resolve(strict=True)
    log_dir = home / "logs"
    if is_link_or_reparse_point(log_dir):
        raise RuntimeError("The application logs directory must not be a link or Windows reparse point.")
    log_dir.mkdir(parents=True, exist_ok=True)
    reject_linked_path_components(home, log_dir, label="Application logs directory")
    log_dir = resolve_within_root(home, log_dir, label="Application logs directory")
    log_path = log_dir / f"application-{os.getpid()}.jsonl"
    if is_link_or_reparse_point(log_path):
        raise RuntimeError("The application log file must not be a link or Windows reparse point.")
    root_logger = logging.getLogger()
    target = str(log_path)
    already_attached = False
    for existing in list(root_logger.handlers):
        existing_target = getattr(existing, "_solarpv_log_path", None)
        if existing_target is None:
            continue
        if existing_target == target and Path(existing_target).parent.is_dir():
            already_attached = True
        else:
            root_logger.removeHandler(existing)
            try:
                existing.close()
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 95", exc_info=True)
    if already_attached:
        return log_path
    handler = logging.handlers.RotatingFileHandler(
        log_path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8", delay=True,
    )
    handler.setFormatter(_JsonLogFormatter())
    handler._solarpv_log_path = target  # type: ignore[attr-defined]
    root_logger.addHandler(handler)
    if root_logger.level > logging.INFO:
        root_logger.setLevel(logging.INFO)
    return log_path


def _redact_text(value: str, app_home: Path) -> str:
    text = value
    replacements = {str(app_home): "<APP_HOME>", str(Path.home()): "<USER_HOME>"}
    for original, replacement in sorted(replacements.items(), key=lambda item: len(item[0]), reverse=True):
        if original:
            text = re.sub(re.escape(original), replacement, text, flags=re.IGNORECASE)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(r"\1[REDACTED]", text)
    return text


def _database_diagnostics(database_path: Path) -> dict[str, Any]:
    safe_database_file = is_regular_nonsymlink_file(database_path)
    try:
        database_size = database_path.lstat().st_size if safe_database_file else 0
    except OSError:
        database_size = 0
        safe_database_file = False
    result: dict[str, Any] = {
        "exists": safe_database_file,
        "size_bytes": database_size,
        "integrity": "not_checked",
        "foreign_key_violations": None,
        "schema_version": None,
    }
    if not safe_database_file:
        if database_path.is_symlink():
            result["integrity"] = "unsafe_symlink"
        return result
    try:
        # Check the file descriptor identity before SQLite opens by path, then
        # re-check after the read-only connection closes to detect a path swap.
        with open_regular_file_verified(database_path) as identity_stream:
            opened_identity = os.fstat(identity_stream.fileno())
        from .core.sqlite import open_tuned_sqlite
        connection = open_tuned_sqlite(database_path, busy_timeout_ms=30000, wal=False, read_only=True, row_factory=None)
        try:
            result["integrity"] = connection.execute("PRAGMA integrity_check").fetchone()[0]
            result["foreign_key_violations"] = len(connection.execute("PRAGMA foreign_key_check").fetchall())
            try:
                row = connection.execute("SELECT MAX(id) FROM schema_migrations").fetchone()
                result["schema_version"] = int(row[0] or 0)
            except sqlite3.Error:
                result["schema_version"] = "unavailable"
            try:
                rows = connection.execute(
                    "SELECT kind,status,phase,created_at,updated_at FROM jobs "
                    "ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
                result["recent_jobs"] = [
                    {"kind": row[0], "status": row[1], "phase": row[2],
                     "created_at": row[3], "updated_at": row[4]}
                    for row in rows
                ]
            except sqlite3.Error:
                result["recent_jobs"] = "unavailable"
        finally:
            connection.close()
        current_identity = database_path.lstat()
        if is_link_or_reparse_point(database_path) or not os.path.samestat(opened_identity, current_identity):
            result["integrity"] = "unsafe_path_changed_during_read"
            result["exists"] = False
    except (OSError, sqlite3.Error) as exc:
        result["integrity"] = "error"
        result["error_type"] = type(exc).__name__
    return result


def _dependency_versions() -> dict[str, str | None]:
    packages = (
        "numpy", "shapely", "pyproj", "fastapi", "pydantic", "uvicorn",
        "rasterio", "Pillow", "opencv-python-headless", "onnxruntime",
        "torch", "ultralytics", "pycolmap",
    )
    versions: dict[str, str | None] = {}
    for package in packages:
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    return versions


def _read_log_tail(path: Path, app_home: Path) -> bytes:
    """Read a bounded log tail without following a replaced or linked file."""
    descriptor = None
    try:
        before = path.lstat()
        if is_link_or_reparse_point(path) or not stat.S_ISREG(before.st_mode):
            return b"[log omitted: not a regular, non-linked file]\n"
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        opened = os.fstat(descriptor)
        opened_reparse = is_link_or_reparse_stat(opened)
        if (not stat.S_ISREG(opened.st_mode) or opened_reparse
                or not os.path.samestat(before, opened)):
            return b"[log omitted: file changed during collection]\n"
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = None  # The context manager now owns and closes the descriptor.
            stream.seek(0, os.SEEK_END)
            length = stream.tell()
            stream.seek(max(0, length - SUPPORT_LOG_LIMIT), os.SEEK_SET)
            content = stream.read(SUPPORT_LOG_LIMIT).decode("utf-8", errors="replace")
        if length > SUPPORT_LOG_LIMIT:
            # Discard a potentially truncated first record, including partial secrets.
            content = content.partition("\n")[2]
        return _redact_text(content, app_home).encode("utf-8")
    except OSError:
        return b"[log could not be read]\n"
    finally:
        if descriptor is not None:
            os.close(descriptor)


def build_support_bundle(app_home: str | Path, database_path: str | Path, app_version: str) -> Path:
    """Create a temporary, bounded support ZIP without copying private project data."""
    home_input = Path(app_home).expanduser().absolute()
    if is_link_or_reparse_point(home_input) or not is_real_directory(home_input):
        raise RuntimeError("The support-bundle application home must be a real directory, not a link or reparse point.")
    home = home_input.resolve(strict=True)
    db_path = Path(database_path).expanduser()
    log_dir = home / "logs"
    log_warning = None
    logs = []
    if is_link_or_reparse_point(log_dir):
        log_warning = "Log collection skipped because the application logs directory is a link or Windows reparse point."
    elif is_real_directory(log_dir):
        logs = sorted(
            (path for path in log_dir.glob("application-*.jsonl*") if is_regular_nonsymlink_file(path)),
            key=lambda path: path.lstat().st_mtime,
            reverse=True,
        )[:SUPPORT_MAX_LOGS]
        for extra_rel in (
            Path("missed_detections_diagnostics.log"),
            Path("inference_workers") / "persistent_worker.log",
        ):
            extra_log = log_dir / extra_rel
            if (
                not is_link_or_reparse_point(extra_log.parent)
                and not is_link_or_reparse_point(extra_log)
                and is_regular_nonsymlink_file(extra_log)
            ):
                logs.append(extra_log)
    diagnostics = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "app_version": str(app_version),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "architecture": platform.architecture()[0],
        "dependencies": _dependency_versions(),
        "database": _database_diagnostics(db_path),
        "included_log_files": [path.name for path in logs],
        "log_collection_warning": log_warning,
        "privacy_notice": (
            "The bundle excludes the SQLite database, user settings, UI state, source imagery, "
            "datasets, model weights and exported deliverables. Log secrets and common home paths are redacted."
        ),
    }
    cache_dir = home / "cache"
    output_dir = cache_dir / "support_bundles"
    if is_link_or_reparse_point(cache_dir) or is_link_or_reparse_point(output_dir):
        raise RuntimeError("The support-bundle cache path must not contain links or Windows reparse points.")
    cache_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    reject_linked_path_components(home, output_dir, label="Support-bundle output directory")
    output_dir = resolve_within_root(home, output_dir, label="Support-bundle output directory")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output_path = output_dir / f"solarpv-support-{stamp}.zip"
    if is_link_or_reparse_point(output_path):
        raise RuntimeError("Support-bundle output cannot be a link or Windows reparse point.")
    with tempfile.NamedTemporaryFile(prefix="solarpv-support-", suffix=".json", delete=False) as temp:
        manifest_path = Path(temp.name)
        temp.write(json.dumps(diagnostics, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8"))
    try:
        temporary_zip = output_path.with_name(output_path.name + ".tmp")
        try:
            with zipfile.ZipFile(temporary_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                archive.write(manifest_path, "diagnostics.json")
                for index, path in enumerate(logs, start=1):
                    archive.writestr(f"logs/{index:02d}-{path.name}.tail", _read_log_tail(path, home))
            if temporary_zip.stat().st_size > SUPPORT_MAX_BUNDLE_BYTES:
                raise RuntimeError("Generated support bundle exceeds the 8 MiB safety limit.")
            from .core.filesystem import atomic_replace_with_retry
            atomic_replace_with_retry(temporary_zip, output_path)
        finally:
            temporary_zip.unlink(missing_ok=True)
    finally:
        manifest_path.unlink(missing_ok=True)
    return output_path
