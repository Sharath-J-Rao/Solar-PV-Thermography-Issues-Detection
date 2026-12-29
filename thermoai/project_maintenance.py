"""Authenticated, project-root-only file maintenance shared by REST and MCP."""
from __future__ import annotations
import logging

import ast
import base64
import hashlib
import os
import shutil
import tempfile
import threading
import uuid
from pathlib import Path, PureWindowsPath
from typing import Any

from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file, open_regular_file_verified, reject_linked_path_components, resolve_within_root

_LOCK = threading.RLock()  # Serialize maintenance writes from different agents.
_BLOCKED = {".git", ".env", "venv", ".venv", "__pycache__", ".project_maintenance_backups", "local_tunnel_config.json", "user_settings.json", "ui_state.json"}
_PRIVATE_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".pem", ".key", ".pfx", ".p12", ".enc"}
_MAX_READ = 256 * 1024
_MAX_WRITE = 8 * 1024 * 1024


def _sha(path: Path) -> str:
    """Hash a verified regular file without loading a large model into RAM."""
    digest = hashlib.sha256()
    with open_regular_file_verified(path) as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _path(root: Path, relative: str, *, existing: bool = True) -> Path:
    """Reject traversal, alternate streams, private runtime files, links and junctions."""
    raw = str(relative or "").replace("\\", "/")
    if not raw or raw == ".":
        return root
    parts = raw.split("/")
    if PureWindowsPath(raw).drive or any(not p or p in {".", ".."} or ":" in p or p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved() for p in parts):
        raise PermissionError("Use a project-relative path without traversal or drive letters.")
    for p in parts:
        low = p.casefold()
        if low in _BLOCKED or low.startswith((".env.", "email_credentials", ".ai_api_key", ".vlm_api_key")) or low.endswith((".sqlite3-wal", ".sqlite3-shm", ".db-wal", ".db-shm", ".sqlite-wal", ".sqlite-shm")) or (Path(low).suffix not in {".py", ".js", ".ts", ".md"} and any(x in low for x in ("credential", "password", "secret", "token"))) or Path(low).suffix in _PRIVATE_SUFFIXES:
            raise PermissionError("Credential, security configuration and runtime database files are protected.")
    candidate = root.joinpath(*parts)
    reject_linked_path_components(root, candidate, label="Project maintenance")
    target = resolve_within_root(root, candidate, label="Project maintenance", must_exist=existing)
    if target.is_file() and (not is_regular_nonsymlink_file(target) or target.stat().st_nlink != 1):
        raise PermissionError("Linked or non-regular files are not accessible.")
    return target


def _assert_expected(target: Path, expected: Any) -> None:
    """Prevent one agent overwriting another agent's newer edit."""
    actual = _sha(target) if target.is_file() else "missing"
    if not isinstance(expected, str) or expected.casefold() != actual:
        raise FileExistsError("File changed or expected_sha256 is missing; inspect the file and retry with its current SHA-256 (or 'missing' for a new file).")


def resolve_project_checkpoint(root: Path, relative: str) -> Path:
    """Select existing nonempty project weights without rewriting the file."""
    root = Path(root).expanduser()
    if not root.is_absolute() or not root.is_dir() or is_link_or_reparse_point(root):
        raise PermissionError("Configure a real DataParentFolder locally before selecting checkpoints.")
    candidate = _path(root.resolve(), relative)
    if not candidate.is_file() or candidate.suffix.casefold() != ".pt" or candidate.stat().st_size <= 0:
        raise ValueError("Select an existing, nonempty .pt checkpoint inside DataParentFolder.")
    return candidate


def _backup(root: Path, target: Path) -> str | None:
    """Preserve the original bytes of every replaced file, including best.pt."""
    if not target.exists():
        return None
    backup_root = root / ".project_maintenance_backups"
    reject_linked_path_components(root, backup_root, label="Maintenance backup")
    backup_root.mkdir(exist_ok=True)
    backup = backup_root / f"{uuid.uuid4().hex}_{target.name}"
    with open_regular_file_verified(target) as source, backup.open("xb") as destination:
        shutil.copyfileobj(source, destination, length=1024 * 1024)
        destination.flush()
        os.fsync(destination.fileno())
    return backup.relative_to(root).as_posix()


def project_file_operation(root: Path, doc: dict[str, Any], *, busy: Any = lambda: False, immutable: Any = lambda _path: False) -> dict[str, Any]:
    """Operate on source or data with compare-and-swap writes and retained originals."""
    root = Path(root).expanduser()
    if not root.is_absolute() or not root.is_dir() or is_link_or_reparse_point(root):
        raise PermissionError("Configure a real DataParentFolder locally before using maintenance.")
    root = root.resolve()
    action = str(doc.get("operation") or "list").casefold()
    rel = str(doc.get("relative_path") or ".")
    with _LOCK:
        target = _path(root, rel, existing=action not in {"write", "copy", "mkdir"})
        if action == "list":
            if not target.is_dir():
                raise ValueError("List requires a directory.")
            offset = max(0, int(doc.get("offset", 0)))
            limit = min(500, max(1, int(doc.get("limit", 100))))
            entries = []
            for item in sorted(target.iterdir(), key=lambda p: p.name.casefold()):
                try:
                    item = _path(root, item.relative_to(root).as_posix())
                    entries.append({"path": item.relative_to(root).as_posix(), "directory": item.is_dir(), "bytes": None if item.is_dir() else item.stat().st_size})
                except (OSError, PermissionError, ValueError):
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/project_maintenance.py:107", exc_info=True)
                    continue
            return {"entries": entries[offset:offset + limit], "total": len(entries), "offset": offset}
        if action == "stat":
            if not target.is_file():
                return {"path": rel, "directory": target.is_dir()}
            return {"path": rel, "bytes": target.stat().st_size, "sha256": _sha(target)}
        if action == "read":
            offset = max(0, int(doc.get("offset", 0)))
            size = min(_MAX_READ, max(1, int(doc.get("length", _MAX_READ))))
            with open_regular_file_verified(target) as stream:
                stream.seek(offset)
                raw = stream.read(size)
            response = {"path": rel, "offset": offset, "length": len(raw), "total_bytes": target.stat().st_size}
            if doc.get("format") == "text":
                response["content"] = raw.decode("utf-8", errors="replace")
            else:
                response["base64"] = base64.b64encode(raw).decode("ascii")
            return response
        if action not in {"write", "copy", "patch", "mkdir"}:
            raise ValueError("Supported operations: list, stat, read, write, patch, copy, mkdir.")
        if busy():
            raise BlockingIOError("Stop or finish active training/inference jobs and the scheduler before changing project files.")
        if target == root:
            raise PermissionError("The project root itself cannot be modified.")
        if action == "mkdir":
            target.mkdir(parents=False, exist_ok=False)
            return {"path": rel, "created": True}
        if target.exists() and not target.is_file():
            raise ValueError("Only regular files can be replaced.")
        if target.is_file() and immutable(target):
            raise FileExistsError("Registered model weights are immutable. Copy to a new checkpoint filename, register it, and select it for the next run.")
        if not target.parent.is_dir():
            raise ValueError("Create the destination directory first.")
        _assert_expected(target, doc.get("expected_sha256"))
        if action == "copy":
            source = _path(root, str(doc.get("source_relative_path") or ""))
            if source == target or not source.is_file():
                raise ValueError("Copy requires a different existing source file.")
            raw = None
        elif action == "patch":
            if target.stat().st_size > _MAX_WRITE:
                raise ValueError("Text patch exceeds the maintenance size limit.")
            with open_regular_file_verified(target) as stream:
                text = stream.read(_MAX_WRITE + 1).decode("utf-8")
            needle = doc.get("search_text")
            replacement = doc.get("replace_text")
            if not isinstance(needle, str) or not needle or not isinstance(replacement, str) or text.count(needle) != 1:
                raise ValueError("Provide a unique search_text and string replace_text.")
            raw = text.replace(needle, replacement, 1).encode("utf-8")
        else:
            if isinstance(doc.get("text"), str):
                raw = doc["text"].encode("utf-8")
            elif isinstance(doc.get("base64"), str):
                if len(doc["base64"]) > (_MAX_WRITE * 4 // 3 + 4):
                    raise ValueError("File is too large for one write; copy an existing checkpoint instead.")
                raw = base64.b64decode(doc["base64"], validate=True)
            else:
                raise ValueError("Provide text or base64 content.")
        if raw is not None and len(raw) > _MAX_WRITE:
            raise ValueError("File is too large for one write; use server-side copy for large checkpoints.")
        if target.suffix.casefold() == ".py":
            if raw is None:
                with open_regular_file_verified(source) as stream:
                    raw = stream.read(_MAX_WRITE + 1)
                if len(raw) > _MAX_WRITE:
                    raise ValueError("Python source exceeds the maintenance size limit.")
            ast.parse(raw, filename=target.name)
        fd, temp_name = tempfile.mkstemp(prefix=".maintenance-", suffix=".tmp", dir=target.parent)
        temp = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as output:
                if raw is None:
                    with open_regular_file_verified(source) as stream:
                        shutil.copyfileobj(stream, output, length=1024 * 1024)
                else:
                    output.write(raw)
                output.flush()
                os.fsync(output.fileno())
            # Re-check the original immediately before publication.
            _path(root, rel, existing=False)
            _assert_expected(target, doc.get("expected_sha256"))
            backup = _backup(root, target)
            _assert_expected(target, doc.get("expected_sha256"))
            from .core.filesystem import atomic_replace_with_retry
            atomic_replace_with_retry(temp, target)
            return {"path": rel, "bytes": target.stat().st_size, "sha256": _sha(target), "backup": backup, "restart_required": target.suffix.casefold() in {".py", ".js", ".html", ".css"}}
        finally:
            temp.unlink(missing_ok=True)
