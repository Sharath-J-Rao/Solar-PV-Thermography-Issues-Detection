"""Authenticated-by-parent chunked GeoTIFF upload endpoints for hosted deployments."""
from __future__ import annotations
import logging

import asyncio
import hashlib
import json
import math
import os
import re
import shutil
import stat
import tempfile
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from ..auth import tenant_allows_upload_manifest
from ..filesystem import (
    is_link_or_reparse_point,
    is_real_directory,
    is_regular_nonsymlink_file,
    is_link_or_reparse_stat,
    validate_private_directory,
    open_regular_file_verified,
    reject_linked_path_components,
)


_UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")
_CHUNK_NAME = re.compile(r"^chunk-(\d{8})\.part$")
_ASSEMBLY_PARTIAL_NAME = re.compile(r"^\.([0-9a-f]{32})\.[0-9a-f]{32}\.partial$")
_TIFF_RASTER_SUFFIXES = {".tif", ".tiff", ".btf"}
_RASTER_SUFFIXES = _TIFF_RASTER_SUFFIXES | {".mbtiles"}
_CALIBRATION_SUFFIXES = {".csv", ".txt", ".xml", ".xmp", ".pos"}
_ALLOWED_SUFFIXES = _RASTER_SUFFIXES | {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".fff", ".seq", ".zip", ".geojson", ".json", ".gpkg", ".onnx", ".pt", ".yaml", ".yml", ".pgw", ".prj", ".tfw", ".jgw", ".wld"} | _CALIBRATION_SUFFIXES
_MAX_CALIBRATION_SIDECAR_BYTES = 64 * 1024 * 1024
_DEFAULT_CHUNK_SIZE = 8 * 1024 * 1024
_MAX_CHUNK_SIZE = 16 * 1024 * 1024
_MAX_UPLOAD_BYTES = 100 * 1024 * 1024 * 1024
_DEFAULT_MAX_ACTIVE_UPLOADS = 8
_DEFAULT_MAX_STAGING_BYTES = 200 * 1024 * 1024 * 1024
_DEFAULT_MAX_CONCURRENT_CHUNK_STREAMS = 4
_MAX_CHUNK_STREAM_WAIT_SECONDS = 30.0
_ASSEMBLY_SAFETY_MIN_BYTES = 256 * 1024 * 1024
_UPLOAD_TTL = timedelta(hours=24)
_LOCKS: dict[str, tuple[threading.RLock, int]] = {}
_LOCKS_GUARD = threading.Lock()
_QUOTA_THREAD_LOCK = threading.RLock()


class StartUploadRequest(BaseModel):
    """Validated request/response schema for start upload request."""
    filename: str = Field(min_length=1, max_length=180)
    total_size: int = Field(gt=0, le=_MAX_UPLOAD_BYTES)
    sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    chunk_size: int = Field(default=_DEFAULT_CHUNK_SIZE, ge=256 * 1024, le=_MAX_CHUNK_SIZE)
    convert_to_cog: bool = False
    relative_path: str = Field(default="", max_length=1024)


@contextmanager
def _lock(upload_id: str):
    """Retain a session lock only while holders or waiters reference it."""
    with _LOCKS_GUARD:
        lock, users = _LOCKS.get(upload_id, (threading.RLock(), 0))
        _LOCKS[upload_id] = (lock, users + 1)
    try:
        with lock:
            yield
    finally:
        with _LOCKS_GUARD:
            current, users = _LOCKS[upload_id]
            if users == 1:
                del _LOCKS[upload_id]
            else:
                _LOCKS[upload_id] = (current, users - 1)


@contextmanager
def _session_lock(session: Path, upload_id: str):
    """Serialize mutations for one upload across threads and API processes.

    The in-memory lock handles threads in this process; the private lock file
    coordinates other processes sharing the same local upload volume. This is
    intentionally a single-host/shared-filesystem primitive, not a distributed
    lock for multi-node object storage.
    """
    if not _UPLOAD_ID.fullmatch(str(upload_id)):
        raise HTTPException(status_code=404, detail="Upload session not found.")
    with _lock(upload_id):
        try:
            if is_link_or_reparse_point(session) or not is_real_directory(session):
                raise HTTPException(status_code=404, detail="Upload session is missing or invalid.")
            reject_linked_path_components(session.parent, session, label="Upload session lock directory")
            lock_directory = session.parent / ".locks"
            if is_link_or_reparse_point(lock_directory):
                raise HTTPException(status_code=409, detail="Upload session lock directory is unsafe.")
            lock_directory.mkdir(mode=0o700, exist_ok=True)
            reject_linked_path_components(session.parent, lock_directory, label="Upload session lock directory")
            lock_path = lock_directory / f"{upload_id}.lock"
            if is_link_or_reparse_point(lock_path):
                raise HTTPException(status_code=409, detail="Upload session lock path is unsafe.")
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(str(lock_path), flags, 0o600)
        except HTTPException:
            raise
        except OSError as exc:
            raise HTTPException(status_code=503, detail=f"Could not open upload session lock: {exc}") from exc

        lock_kind = None
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or is_link_or_reparse_point(lock_path):
                raise HTTPException(status_code=409, detail="Upload session lock must be a regular, non-linked file.")
            try:
                current = lock_path.stat()
                if not os.path.samestat(opened, current):
                    raise HTTPException(status_code=409, detail="Upload session lock changed while opening.")
            except OSError as exc:
                raise HTTPException(status_code=503, detail="Could not verify upload session lock.") from exc

            if os.name == "nt":
                import msvcrt
                if opened.st_size == 0:
                    os.write(descriptor, b"\0")
                os.lseek(descriptor, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
                except OSError as exc:
                    raise HTTPException(
                        status_code=503, detail="Upload session is busy; retry the request shortly."
                    ) from exc
                lock_kind = "windows"
            else:
                import fcntl
                fcntl.flock(descriptor, fcntl.LOCK_EX)
                lock_kind = "posix"
            yield
        finally:
            if lock_kind == "windows":
                try:
                    import msvcrt
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                except OSError:
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 151")
            elif lock_kind == "posix":
                try:
                    import fcntl
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
                except OSError:
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 157")
            os.close(descriptor)
            # Locks live outside the session directory so Windows can remove an
            # expired/completed session while this descriptor is open. Once the
            # session is gone, remove the lock pathname after release; any waiter
            # already holding the old descriptor will revalidate and receive 404.
            try:
                if not session.exists() and not is_link_or_reparse_point(session):
                    lock_path.unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 167")


def _quota_limits() -> tuple[int, int]:
    """Read bounded local upload quotas (session count, reserved staging bytes)."""
    def read_int(name: str, default: int, minimum: int, maximum: int) -> int:
        raw = os.environ.get(name)
        if raw is None or not raw.strip():
            return default
        try:
            value = int(raw.strip())
        except ValueError as exc:
            raise RuntimeError(f"{name} must be an integer between {minimum} and {maximum}.") from exc
        if not minimum <= value <= maximum:
            raise RuntimeError(f"{name} must be an integer between {minimum} and {maximum}.")
        return value

    max_sessions = read_int("SOLARPV_UPLOAD_MAX_ACTIVE_SESSIONS", _DEFAULT_MAX_ACTIVE_UPLOADS, 1, 128)
    max_staging_gib = read_int("SOLARPV_UPLOAD_MAX_STAGING_GIB", 200, 1, 4096)
    return max_sessions, max_staging_gib * 1024 * 1024 * 1024


@contextmanager
def _quota_lock(root: Path):
    """Serialize upload reservations across threads and processes for one upload root."""
    lock_path = root / ".upload-quota.lock"
    with _QUOTA_THREAD_LOCK:
        if is_link_or_reparse_point(lock_path):
            raise RuntimeError("Upload quota lock cannot be a link or reparse point.")
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(str(lock_path), flags, 0o600)
        lock_kind = None
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or is_link_or_reparse_point(lock_path):
                raise RuntimeError("Upload quota lock must be a regular, non-linked file.")
            try:
                current = lock_path.stat()
                if not os.path.samestat(opened, current):
                    raise RuntimeError("Upload quota lock changed while opening.")
            except OSError as exc:
                raise RuntimeError("Upload quota lock could not be verified.") from exc
            if os.name == "nt":
                import msvcrt
                if opened.st_size == 0:
                    os.write(descriptor, b"\0")
                os.lseek(descriptor, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
                except OSError as exc:
                    raise HTTPException(
                        status_code=503, detail="Upload quota is busy; retry the request shortly."
                    ) from exc
                lock_kind = "windows"
            else:
                import fcntl
                fcntl.flock(descriptor, fcntl.LOCK_EX)
                lock_kind = "posix"
            yield
        finally:
            if lock_kind == "windows":
                try:
                    import msvcrt
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                except OSError:
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 233")
            elif lock_kind == "posix":
                try:
                    import fcntl
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
                except OSError:
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 239")
            os.close(descriptor)


def _staging_quota_usage(staging: Path) -> tuple[int, int]:
    """Return (active sessions, reserved bytes), counting malformed sessions conservatively."""
    active_sessions = 0
    reserved_bytes = 0
    root = staging.resolve(strict=True)
    for session in root.iterdir():
        try:
            if (not _UPLOAD_ID.fullmatch(session.name) or is_link_or_reparse_point(session)
                    or not is_real_directory(session)):
                continue
            resolved = reject_linked_path_components(root, session, label="Upload staging session")
            actual_bytes = 0
            for item in resolved.iterdir():
                try:
                    if is_link_or_reparse_point(item):
                        continue
                    info = item.lstat()
                    if stat.S_ISREG(info.st_mode):
                        actual_bytes += int(info.st_size)
                except OSError:
                    # Uninspectable files are not trusted or followed.
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/chunked_uploads.py:265", exc_info=True)
                    continue
            manifest_path = resolved / "manifest.json"
            manifest = None
            if is_regular_nonsymlink_file(manifest_path):
                try:
                    with open_regular_file_verified(manifest_path) as stream:
                        manifest = json.load(stream)
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    manifest = None
            if isinstance(manifest, dict) and manifest.get("upload_id") == session.name:
                if manifest.get("completed") is True:
                    continue
                declared = manifest.get("total_size")
                if isinstance(declared, int) and not isinstance(declared, bool) and 0 < declared <= _MAX_UPLOAD_BYTES:
                    reservation = max(int(declared), actual_bytes)
                else:
                    # A malformed manifest must not let an attacker evade quotas.
                    reservation = max(_MAX_UPLOAD_BYTES, actual_bytes)
            elif manifest is None:
                # Crash-abandoned directories consume a session slot and any actual bytes.
                reservation = actual_bytes
            else:
                reservation = max(_MAX_UPLOAD_BYTES, actual_bytes)
            active_sessions += 1
            reserved_bytes += reservation
        except (OSError, RuntimeError, ValueError):
            # A session that cannot be inspected is conservatively treated as a full reservation.
            active_sessions += 1
            reserved_bytes += _MAX_UPLOAD_BYTES
    return active_sessions, reserved_bytes


def _write_manifest_atomic(session: Path, manifest: dict[str, Any]) -> None:
    """Replace the manifest atomically; never overwrite a linked target."""
    manifest_path = session / "manifest.json"
    temporary = session / f".manifest.{uuid.uuid4().hex}.tmp"
    if is_link_or_reparse_point(manifest_path):
        raise RuntimeError("Upload manifest cannot be a link or reparse point.")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(manifest, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        if is_link_or_reparse_point(manifest_path):
            raise RuntimeError("Upload manifest changed to a link before publication.")
        from ..core.filesystem import atomic_replace_with_retry
        atomic_replace_with_retry(temporary, manifest_path)
    finally:
        temporary.unlink(missing_ok=True)


def _safe_filename(value: str) -> str:
    name = Path(str(value)).name
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if (
        name != value or name in {"", ".", ".."} or name.startswith(".")
        or any(ch in name for ch in ("/", "\\", "\x00", ":"))
        or name.endswith((" ", ".")) or name.upper().split(".", 1)[0] in reserved
    ):
        raise HTTPException(status_code=422, detail="Upload filename must be a safe plain filename without a leading dot, path, or reserved filesystem name.")
    if Path(name).suffix.casefold() not in _ALLOWED_SUFFIXES:
        raise HTTPException(status_code=415, detail="Unsupported upload type. Select ZIP (.zip), TIFF, JPEG, PNG, BMP, WebP, FLIR FFF/SEQ, GeoJSON/JSON, GeoPackage (.gpkg), ONNX/PT or a calibration sidecar (CSV, TXT, XML, XMP or POS).")
    return name


def _safe_relative_path(value: str, filename: str) -> str:
    """Validate browser folder-relative paths without trusting client path syntax."""
    raw = str(value or "")
    if not raw:
        return ""
    if len(raw) > 1024 or "\\" in raw or "\x00" in raw or ":" in raw:
        raise HTTPException(status_code=422, detail="Folder upload path contains an unsupported path character.")
    path = PurePosixPath(raw)
    parts = path.parts
    if path.is_absolute() or not parts or any(part in {"", ".", ".."} for part in parts):
        raise HTTPException(status_code=422, detail="Folder upload path must be a normalized relative path.")
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if any(
        len(part) > 255 or part.startswith(".") or part.endswith((" ", ".")) or part.upper().split(".", 1)[0] in reserved
        for part in parts
    ):
        raise HTTPException(status_code=422, detail="Folder upload path contains an invalid or reserved filesystem name.")
    if parts[-1] != filename:
        raise HTTPException(status_code=422, detail="Folder upload path must end with the uploaded filename.")
    return "/".join(parts)


def _required_upload_admission_bytes(
    reserved_bytes: int, requested_bytes: int, *, convert_to_cog: bool = False
) -> int:
    """Reserve worst-case local staging plus simultaneous assembly capacity.

    Each active session reserves its declared staged payload and may be assembling
    one full output at the same time. COG requests reserve one additional source-size
    estimate up front; the exact COG output estimate is checked again after the TIFF
    header is available during completion.
    """
    combined_staging = max(0, int(reserved_bytes)) + max(0, int(requested_bytes))
    cog_reserve = max(0, int(requested_bytes)) if convert_to_cog else 0
    safety = max(_ASSEMBLY_SAFETY_MIN_BYTES, int(combined_staging * 0.05))
    return (combined_staging * 2) + cog_reserve + safety


def _required_assembly_free_bytes(total_size: int) -> int:
    """Free space needed after chunks are staged to assemble one complete TIFF."""
    size = max(0, int(total_size))
    return size + max(_ASSEMBLY_SAFETY_MIN_BYTES, int(size * 0.05))


def _estimate_cog_output_bytes(dataset: Any, source_size: int) -> int:
    """Estimate COG output from uncompressed raster dimensions, not compressed input.

    Highly compressed GeoTIFFs can expand dramatically when rewritten. The 1.5x
    uncompressed-pixel estimate covers a raw DEFLATE-sized base image plus overview
    pyramids and structural overhead; completion performs a fresh free-space check
    before creating the conversion temporary.
    """
    try:
        import numpy as np

        bytes_per_pixel = sum(int(np.dtype(dtype).itemsize) for dtype in dataset.dtypes)
    except Exception:
        # Be conservative if a custom raster dtype cannot be interpreted.
        bytes_per_pixel = max(1, int(dataset.count)) * 8
    raw_size = max(1, int(dataset.width)) * max(1, int(dataset.height)) * max(1, bytes_per_pixel)
    return max(int(source_size), int(math.ceil(raw_size * 1.5)))


def _sha256_regular_file(path: Path) -> str:
    """Hash a validated regular file with bounded memory."""
    digest = hashlib.sha256()
    with open_regular_file_verified(path) as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


async def _receive_chunk_to_spool(request: Request, expected_size: int, spool: Any) -> tuple[int, str]:
    """Stream an ASGI body into a disk-backed spool while hashing and enforcing size.

    This avoids retaining a complete 8–16 MiB chunk in a Python bytearray for every
    concurrent request. Writes run in Starlette's bounded worker pool so the event
    loop is not blocked by staging-disk latency.
    """
    digest = hashlib.sha256()
    received = 0
    pending = bytearray()
    async for part in request.stream():
        if not part:
            continue
        received += len(part)
        if received > expected_size:
            raise HTTPException(status_code=413, detail="Chunk exceeds its declared size.")
        digest.update(part)
        pending.extend(part)
        if len(pending) >= 1024 * 1024:
            await run_in_threadpool(spool.write, pending)
            pending.clear()
    if pending:
        await run_in_threadpool(spool.write, pending)
    if received != expected_size:
        raise HTTPException(status_code=400, detail=f"Chunk must contain exactly {expected_size} bytes.")
    return received, digest.hexdigest()


def _concurrent_chunk_stream_limit() -> int:
    raw = os.environ.get("SOLARPV_UPLOAD_MAX_CONCURRENT_CHUNKS", "").strip()
    if not raw:
        return _DEFAULT_MAX_CONCURRENT_CHUNK_STREAMS
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError("SOLARPV_UPLOAD_MAX_CONCURRENT_CHUNKS must be an integer between 1 and 16.") from exc
    if not 1 <= value <= 16:
        raise RuntimeError("SOLARPV_UPLOAD_MAX_CONCURRENT_CHUNKS must be an integer between 1 and 16.")
    return value


def _cleanup_upload_storage(staging: Path, complete: Path, *, now: datetime | None = None) -> None:
    """Remove expired upload sessions and abandoned assembly files safely.

    Expiry is rechecked while holding the same per-session cross-process lock
    used by chunk/complete handlers. This prevents a cleanup pass in one API
    process from deleting a session while another process commits a chunk or
    completes assembly. Linked/reparse entries and anything uninspectable remain.
    """
    current = now or datetime.now(timezone.utc)
    expiry = current - _UPLOAD_TTL
    try:
        # Reject redirected managed roots before resolving or enumerating them.
        reject_linked_path_components(staging.parent, staging, label="Upload staging cleanup root")
        reject_linked_path_components(complete.parent, complete, label="Upload completion cleanup root")
        staging_root = staging.resolve(strict=True)
        complete_root = complete.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return

    for candidate in staging_root.iterdir():
        if not _UPLOAD_ID.fullmatch(candidate.name):
            continue
        try:
            with _session_lock(candidate, candidate.name):
                if (is_link_or_reparse_point(candidate) or not is_real_directory(candidate)):
                    continue
                resolved = reject_linked_path_components(staging_root, candidate, label="Upload staging session")
                manifest_path = resolved / "manifest.json"
                if is_regular_nonsymlink_file(manifest_path):
                    try:
                        with open_regular_file_verified(manifest_path) as stream:
                            manifest = json.load(stream)
                        if not isinstance(manifest, dict):
                            raise ValueError("manifest is not an object")
                        stamp = manifest.get("last_activity_utc") or manifest["created_utc"]
                        activity = datetime.fromisoformat(str(stamp))
                        if activity.tzinfo is None:
                            activity = activity.replace(tzinfo=timezone.utc)
                    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
                        activity = datetime.fromtimestamp(resolved.stat().st_mtime, timezone.utc)
                else:
                    activity = datetime.fromtimestamp(resolved.stat().st_mtime, timezone.utc)
                if activity < expiry:
                    shutil.rmtree(resolved)
        except Exception:
            # A locked, repointed, or otherwise invalid session is retained for
            # inspection; cleanup must never compromise a live upload request.
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/chunked_uploads.py:489", exc_info=True)
            continue

    # A crash during final assembly can leave an orphaned hidden partial.
    # Only delete our exact UUID-named artifacts after the associated session
    # is gone; a live completion may legitimately hold a partial for a long time.
    for candidate in complete_root.iterdir():
        try:
            match = _ASSEMBLY_PARTIAL_NAME.fullmatch(candidate.name)
            if match is None or (staging_root / match.group(1)).exists():
                continue
            if is_link_or_reparse_point(candidate):
                continue
            info = candidate.lstat()
            if (stat.S_ISREG(info.st_mode)
                    and datetime.fromtimestamp(info.st_mtime, timezone.utc) < expiry):
                candidate.unlink()
        except (OSError, RuntimeError, OverflowError):
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/chunked_uploads.py:506", exc_info=True)
            continue


def _windows_process_absent(pid: int) -> bool:
    """Return true only when Windows confirms that the PID does not exist."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_process = kernel.OpenProcess
    open_process.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    open_process.restype = wintypes.HANDLE
    close_handle = kernel.CloseHandle
    close_handle.argtypes = (wintypes.HANDLE,)
    close_handle.restype = wintypes.BOOL
    if not 0 < pid <= 0xFFFFFFFF:
        return False
    handle = open_process(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if handle:
        close_handle(handle)
        return False
    # ERROR_INVALID_PARAMETER means no such process; access denied is inconclusive.
    return ctypes.get_last_error() == 87


def _cleanup_orphan_spools(spool_root: Path) -> None:
    """Reclaim expired spool files only when their creating process is gone."""
    expiry = datetime.now(timezone.utc) - _UPLOAD_TTL
    for candidate in spool_root.iterdir():
        try:
            parts = candidate.name.split("-", 2)
            if len(parts) != 3 or parts[0] != "chunk" or not parts[1].isdigit():
                continue
            pid = int(parts[1])
            if pid <= 0 or not is_regular_nonsymlink_file(candidate):
                continue
            if datetime.fromtimestamp(candidate.stat().st_mtime, timezone.utc) >= expiry:
                continue
            # Windows os.kill(pid, 0) is not a safe liveness probe.
            if os.name == "nt":
                if _windows_process_absent(pid):
                    candidate.unlink(missing_ok=True)
                continue
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                candidate.unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/chunked_uploads.py:554", exc_info=True)
                continue
        except (OSError, ValueError, OverflowError):
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/chunked_uploads.py:556", exc_info=True)
            continue


def build_router(upload_root: str | Path) -> APIRouter:
    """Create a bounded upload router; parent app middleware supplies hosted auth/host checks."""
    root = Path(upload_root).expanduser().absolute()
    if is_link_or_reparse_point(root):
        raise RuntimeError("Upload storage cannot be a link or reparse point.")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    validate_private_directory(root)
    reject_linked_path_components(root, root, label="Upload storage")
    if not is_real_directory(root):
        raise RuntimeError("Upload storage must be a real directory.")
    root = root.resolve(strict=True)
    staging = root / "staging"
    complete = root / "complete"
    spool_root = root / ".spool"
    for directory in (staging, complete, spool_root):
        if is_link_or_reparse_point(directory):
            raise RuntimeError("Upload staging and complete folders cannot be links or reparse points.")
        directory.mkdir(mode=0o700, exist_ok=True)
        validate_private_directory(directory)
        reject_linked_path_components(root, directory, label="GeoTIFF upload storage")
        if not is_real_directory(directory):
            raise RuntimeError("Upload staging and complete folders must be real directories.")
    # Atomic spool promotion and completed-file publication require one filesystem.
    # Fail at startup instead of accepting uploads that cannot be finalized.
    storage_devices = {directory.stat().st_dev for directory in (root, staging, complete, spool_root)}
    if len(storage_devices) != 1:
        raise RuntimeError("Upload staging, complete and spool folders must share one filesystem.")
    max_active_uploads, max_staging_bytes = _quota_limits()
    chunk_stream_slots = asyncio.Semaphore(_concurrent_chunk_stream_limit())
    router = APIRouter(prefix="/api/v1/uploads", tags=["uploads"])

    def _background_startup_upload_cleanup() -> None:
        try:
            _cleanup_upload_storage(staging, complete)
            _cleanup_orphan_spools(spool_root)
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 593", exc_info=True)

    if any(staging.iterdir()) or any(spool_root.iterdir()):
        threading.Thread(
            target=_background_startup_upload_cleanup,
            name="upload-startup-cleanup",
            daemon=True,
        ).start()

    @router.post("/chunked")
    def start_upload(req: StartUploadRequest, request: Request) -> dict[str, Any]:
        # Reservations are serialized across API processes sharing this storage root.
        # TTL cleanup and quota calculation run inside the same lock as session creation.
        filename = _safe_filename(req.filename)
        relative_path = _safe_relative_path(req.relative_path, filename)
        if Path(filename).suffix.casefold() in _CALIBRATION_SUFFIXES and int(req.total_size) > _MAX_CALIBRATION_SIDECAR_BYTES:
            raise HTTPException(status_code=413, detail="Calibration/POS sidecars must not exceed 64 MiB.")
        if req.convert_to_cog and Path(filename).suffix.casefold() not in _TIFF_RASTER_SUFFIXES:
            raise HTTPException(status_code=400, detail="COG conversion requires a TIFF input.")
        try:
            with _quota_lock(root):
                _cleanup_upload_storage(staging, complete)
                active_sessions, reserved_bytes = _staging_quota_usage(staging)
                if active_sessions >= max_active_uploads:
                    raise HTTPException(
                        status_code=429,
                        detail=f"The upload service already has {active_sessions} active sessions (limit {max_active_uploads}). Complete or remove an existing upload before starting another.",
                    )
                if reserved_bytes + int(req.total_size) > max_staging_bytes:
                    available_gib = max(0, (max_staging_bytes - reserved_bytes) / (1024 ** 3))
                    raise HTTPException(
                        status_code=507,
                        detail=f"The upload staging quota would be exceeded. Approximately {available_gib:.1f} GiB remains reserved for new uploads.",
                    )
                required_space = _required_upload_admission_bytes(
                    reserved_bytes, int(req.total_size), convert_to_cog=bool(req.convert_to_cog)
                )
                if shutil.disk_usage(root).free < required_space:
                    required_gib = required_space / (1024 ** 3)
                    raise HTTPException(
                        status_code=507,
                        detail=(
                            "Insufficient free storage for the declared upload reservation, "
                            f"concurrent assembly capacity and safety margin (about {required_gib:.1f} GiB required)."
                        ),
                    )
                upload_id = uuid.uuid4().hex
                session = staging / upload_id
                session.mkdir(mode=0o700)
                now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                _req_principal = getattr(getattr(request, "state", None), "principal", None)
                _owner_tenant = str(getattr(_req_principal, "tenant_id", "default") or "default").strip() or "default"
                manifest = {
                    "upload_id": upload_id,
                    "tenant_id": _owner_tenant,
                    "filename": filename,
                    "relative_path": relative_path,
                    "total_size": int(req.total_size),
                    "expected_sha256": req.sha256.lower(),
                    "chunk_size": int(req.chunk_size),
                    "chunk_count": int(math.ceil(req.total_size / req.chunk_size)),
                    "convert_to_cog": bool(req.convert_to_cog),
                    "created_utc": now,
                    "last_activity_utc": now,
                    "completed": False,
                }
                try:
                    _write_manifest_atomic(session, manifest)
                except Exception:
                    shutil.rmtree(session, ignore_errors=True)
                    raise
        except HTTPException:
            raise
        except (OSError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail=f"Could not reserve upload storage safely: {exc}") from exc
        from ..transfer_monitor import record_transfer
        record_transfer({"id": upload_id[:12], "source": "chunked_upload", "status": "received", "bytes": int(req.total_size)})
        return {"upload_id": upload_id, "chunk_size": manifest["chunk_size"],
                "chunk_count": manifest["chunk_count"], "expires_after_hours": 24,
                "quota": {"max_active_sessions": max_active_uploads,
                          "max_staging_bytes": max_staging_bytes,
                          "active_sessions": active_sessions + 1,
                          "reserved_bytes": reserved_bytes + int(req.total_size)}}

    def get_manifest(upload_id: str, request: Request | None = None) -> tuple[Path, dict[str, Any]]:
        if not _UPLOAD_ID.fullmatch(upload_id):
            raise HTTPException(status_code=404, detail="Upload session not found.")
        session = staging / upload_id
        manifest_path = session / "manifest.json"
        try:
            if is_link_or_reparse_point(session) or not is_real_directory(session):
                raise ValueError("upload session is not a real directory")
            session_resolved = reject_linked_path_components(staging, session, label="Upload session")
            if not is_regular_nonsymlink_file(manifest_path):
                raise ValueError("upload manifest is not a regular file")
            with open_regular_file_verified(manifest_path) as stream:
                data = json.load(stream)
            if not isinstance(data, dict) or data.get("upload_id") != upload_id or data.get("completed"):
                raise ValueError("invalid or completed upload session")

            # Session manifests are persisted state, not trusted request input. Validate
            # every field used to construct a path, allocate a loop, or size a chunk.
            filename = data.get("filename")
            total_size = data.get("total_size")
            chunk_size = data.get("chunk_size")
            chunk_count = data.get("chunk_count")
            expected_sha256 = data.get("expected_sha256")
            if not isinstance(filename, str):
                raise ValueError("upload filename is invalid")
            _safe_filename(filename)
            relative_path = data.get("relative_path", "")
            if not isinstance(relative_path, str) or _safe_relative_path(relative_path, filename) != relative_path:
                raise ValueError("upload relative path is invalid")
            if (isinstance(total_size, bool) or not isinstance(total_size, int)
                    or not 0 < total_size <= _MAX_UPLOAD_BYTES):
                raise ValueError("upload size is invalid")
            if (isinstance(chunk_size, bool) or not isinstance(chunk_size, int)
                    or not 256 * 1024 <= chunk_size <= _MAX_CHUNK_SIZE):
                raise ValueError("upload chunk size is invalid")
            required_chunks = int(math.ceil(total_size / chunk_size))
            if (isinstance(chunk_count, bool) or not isinstance(chunk_count, int)
                    or chunk_count != required_chunks):
                raise ValueError("upload chunk count is invalid")
            if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
                raise ValueError("upload checksum declaration is invalid")
            if not isinstance(data.get("convert_to_cog"), bool):
                raise ValueError("upload conversion setting is invalid")
            raw_tenant = data.get("tenant_id")
            if raw_tenant is not None and (not isinstance(raw_tenant, str) or len(raw_tenant.strip()) > 128):
                raise ValueError("upload tenant metadata is invalid")
            if request is not None:
                _req_principal = getattr(getattr(request, "state", None), "principal", None)
                _t_ok, _t_err = tenant_allows_upload_manifest(_req_principal, data)
                if not _t_ok:
                    raise HTTPException(status_code=403, detail=_t_err or "Upload session belongs to a different tenant.")
            return session_resolved, data
        except HTTPException:
            raise
        except (OSError, RuntimeError, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=404, detail="Upload session is missing or invalid.") from exc

    @router.get("/chunked/{upload_id}/status")
    def upload_status(
        upload_id: str,
        request: Request,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=1000, ge=1, le=5000),
    ) -> dict[str, Any]:
        """Return a bounded, resumable view of the chunks already persisted for a session.

        Chunk files are inspected with non-following metadata calls only. A chunk is
        reported as received only when it is a regular, non-linked file of the exact
        expected length. The client can request successive pages using ``next_offset``.
        """
        # Snapshot the persisted manifest and chunk inventory under the same
        # cross-process lock used by chunk commits, completion and TTL cleanup.
        # Without this, concurrent completion could remove the session mid-scan.
        with _session_lock(staging / upload_id, upload_id):
            session, manifest = get_manifest(upload_id, request)
            chunk_count = int(manifest["chunk_count"])
            if offset >= chunk_count and offset != 0:
                raise HTTPException(status_code=416, detail="Status offset is outside the upload range.")
            page_end = min(chunk_count, offset + limit)
            received: dict[int, int] = {}
            invalid: set[int] = set()
            try:
                with os.scandir(session) as entries:
                    for entry in entries:
                        match = _CHUNK_NAME.fullmatch(entry.name)
                        if not match:
                            continue
                        index = int(match.group(1))
                        if index >= chunk_count:
                            continue
                        try:
                            info = entry.stat(follow_symlinks=False)
                            if is_link_or_reparse_stat(info) or not stat.S_ISREG(info.st_mode):
                                invalid.add(index)
                                continue
                            expected_size = min(
                                int(manifest["chunk_size"]),
                                int(manifest["total_size"]) - index * int(manifest["chunk_size"]),
                            )
                            if int(info.st_size) != expected_size:
                                invalid.add(index)
                                continue
                            received[index] = int(info.st_size)
                        except OSError:
                            invalid.add(index)
            except OSError as exc:
                raise HTTPException(status_code=503, detail=f"Could not inspect upload chunks safely: {exc}") from exc

            page_received = sorted(index for index in received if offset <= index < page_end)
            page_invalid = sorted(index for index in invalid if offset <= index < page_end)
            page_missing = [index for index in range(offset, page_end)
                            if index not in received and index not in invalid]
            received_bytes = sum(received.values())
            next_offset = page_end if page_end < chunk_count else None
            return {
                "upload_id": upload_id,
                "filename": manifest["filename"],
                "relative_path": str(manifest.get("relative_path") or manifest["filename"]),
                "total_size": int(manifest["total_size"]),
                "chunk_size": int(manifest["chunk_size"]),
                "chunk_count": chunk_count,
                "received_chunk_count": len(received),
                "invalid_chunk_count": len(invalid),
                "received_bytes": received_bytes,
                "progress_percent": round((received_bytes / max(1, int(manifest["total_size"]))) * 100.0, 3),
                "offset": offset,
                "limit": limit,
                "received_chunks": page_received,
                "missing_chunks": page_missing,
                "invalid_chunks": page_invalid,
                "next_offset": next_offset,
                "expires_after_hours": 24,
            }

    @router.put("/chunked/{upload_id}/{chunk_index}")
    async def upload_chunk(upload_id: str, chunk_index: int, request: Request) -> dict[str, Any]:
        session, manifest = get_manifest(upload_id, request)
        if chunk_index < 0 or chunk_index >= int(manifest["chunk_count"]):
            raise HTTPException(status_code=416, detail="Chunk index is outside the upload range.")
        expected = min(
            int(manifest["chunk_size"]),
            int(manifest["total_size"]) - chunk_index * int(manifest["chunk_size"]),
        )
        content_length = request.headers.get("content-length")
        if content_length and (not content_length.isdigit() or int(content_length) != expected):
            raise HTTPException(status_code=400, detail=f"Chunk must contain exactly {expected} bytes.")

        try:
            await asyncio.wait_for(chunk_stream_slots.acquire(), timeout=_MAX_CHUNK_STREAM_WAIT_SECONDS)
        except asyncio.TimeoutError as exc:
            raise HTTPException(
                status_code=429, detail="Upload chunk capacity is busy; retry this chunk shortly.",
                headers={"Retry-After": "5"},
            ) from exc

        try:
            # TemporaryFile uses the validated upload-volume spool directory rather than
            # opening a path inside the mutable upload session before acquiring its
            # cross-process lock. It is disk-backed and removed when the request ends.
            reject_linked_path_components(root, spool_root, label="Upload spool directory")
            if not is_real_directory(spool_root):
                raise HTTPException(status_code=507, detail="Upload spool directory is unavailable.")
            temp_root = spool_root
            if shutil.disk_usage(temp_root).free < expected + 1024 * 1024:
                raise HTTPException(
                    status_code=507,
                    detail="Insufficient free storage in the upload spool directory to receive this chunk.",
                )
            spool_path = None
            try:
                with tempfile.NamedTemporaryFile(mode="w+b", dir=temp_root, prefix=f"chunk-{os.getpid()}-", delete=False) as spool:
                    spool_path = Path(spool.name)
                    received, digest = await _receive_chunk_to_spool(request, expected, spool)
                    await run_in_threadpool(spool.flush)
                    await run_in_threadpool(os.fsync, spool.fileno())
                target = session / f"chunk-{chunk_index:08d}.part"
                with _session_lock(session, upload_id):
                    session, manifest = get_manifest(upload_id, request)
                    expected_after_lock = min(
                        int(manifest["chunk_size"]),
                        int(manifest["total_size"]) - chunk_index * int(manifest["chunk_size"]),
                    )
                    if received != expected_after_lock:
                        raise HTTPException(
                            status_code=409,
                            detail="Upload session changed while the chunk was being received.",
                        )
                    target = session / f"chunk-{chunk_index:08d}.part"
                    reject_linked_path_components(staging, session, label="Upload chunk directory")
                    if is_link_or_reparse_point(target):
                        raise HTTPException(status_code=409, detail="Upload chunk target is a link or reparse point.")
                    if target.exists():
                        if not is_regular_nonsymlink_file(target):
                            raise HTTPException(status_code=409, detail="Existing upload chunk is not a regular file.")
                        existing_digest = await run_in_threadpool(_sha256_regular_file, target)
                        if existing_digest == digest:
                            manifest["last_activity_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                            _write_manifest_atomic(session, manifest)
                            return {
                                "upload_id": upload_id, "chunk_index": chunk_index,
                                "received": True, "duplicate": True,
                            }
                        raise HTTPException(
                            status_code=409,
                            detail="A different payload already exists for this chunk index.",
                        )

                    reject_linked_path_components(root, spool_path, label="Upload spool file")
                    if not is_regular_nonsymlink_file(spool_path):
                        raise HTTPException(status_code=409, detail="Upload spool file is unsafe.")
                    from ..core.filesystem import atomic_replace_with_retry
                    atomic_replace_with_retry(spool_path, target)
                    manifest["last_activity_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    _write_manifest_atomic(session, manifest)
            finally:
                if spool_path is not None:
                    try:
                        spool_path.unlink(missing_ok=True)
                    except OSError:
                        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 880")
            return {
                "upload_id": upload_id, "chunk_index": chunk_index,
                "received": True, "chunk_sha256": digest,
            }
        except OSError as exc:
            raise HTTPException(status_code=507, detail=f"Could not stage upload chunk safely: {exc}") from exc
        finally:
            chunk_stream_slots.release()

    @router.post("/chunked/{upload_id}/complete")
    def complete_upload(upload_id: str, request: Request) -> dict[str, Any]:
        session, manifest = get_manifest(upload_id, request)
        with _session_lock(session, upload_id):
            session, manifest = get_manifest(upload_id, request)
            reject_linked_path_components(staging, session, label="Upload completion session")
            reject_linked_path_components(root, complete, label="Upload completion directory")
            filename = _safe_filename(str(manifest["filename"]))
            relative_value = str(manifest.get("relative_path") or "")
            relative_parts = PurePosixPath(relative_value).parts if relative_value else ()
            parent_parts = relative_parts[:-1]
            destination_parent = complete
            for part in parent_parts:
                destination_parent = destination_parent / part
                if is_link_or_reparse_point(destination_parent):
                    raise HTTPException(status_code=409, detail="Folder upload destination contains a linked directory.")
                if destination_parent.exists() and not is_real_directory(destination_parent):
                    raise HTTPException(status_code=409, detail="Folder upload destination collides with a non-directory entry.")
            # Preserve original relative names for folder uploads so image/POS/calibration
            # basename matching still works. Single-file uploads retain collision-proof IDs.
            final_name = relative_parts[-1] if relative_parts else f"{upload_id}_{filename}"
            destination = destination_parent / final_name
            if is_link_or_reparse_point(destination):
                raise HTTPException(status_code=409, detail="Folder upload destination cannot be a link or reparse point.")
            temporary = complete / f".{upload_id}.{uuid.uuid4().hex}.partial"
            digest = hashlib.sha256()
            total = 0
            assembly_required = _required_assembly_free_bytes(int(manifest["total_size"]))
            if shutil.disk_usage(root).free < assembly_required:
                required_gib = assembly_required / (1024 ** 3)
                raise HTTPException(
                    status_code=507,
                    detail=(
                        "Insufficient free storage to assemble the staged GeoTIFF safely "
                        f"(about {required_gib:.1f} GiB required). The upload remains resumable."
                    ),
                )
            try:
                with temporary.open("xb") as output:
                    for index in range(int(manifest["chunk_count"])):
                        part = session / f"chunk-{index:08d}.part"
                        if not is_regular_nonsymlink_file(part):
                            raise HTTPException(status_code=409, detail=f"Chunk {index} is missing or is not a regular file.")
                        expected_part_size = min(int(manifest["chunk_size"]),
                                                 int(manifest["total_size"]) - index * int(manifest["chunk_size"]))
                        part_size = 0
                        with open_regular_file_verified(part) as source:
                            if os.fstat(source.fileno()).st_size != expected_part_size:
                                raise HTTPException(status_code=409, detail=f"Chunk {index} has an invalid size.")
                            # Larger sequential blocks reduce assembly overhead without
                            # compromising size checks or the final SHA-256 verification.
                            while block := source.read(4 * 1024 * 1024):
                                part_size += len(block)
                                if part_size > expected_part_size:
                                    raise HTTPException(status_code=409, detail=f"Chunk {index} changed during assembly.")
                                total += len(block)
                                digest.update(block)
                                output.write(block)
                            if part_size != expected_part_size:
                                raise HTTPException(status_code=409, detail=f"Chunk {index} is incomplete.")
                    output.flush()
                    os.fsync(output.fileno())
                if total != int(manifest["total_size"]):
                    raise HTTPException(status_code=409, detail="Uploaded byte count does not match the declared size.")
                if digest.hexdigest() != str(manifest["expected_sha256"]).casefold():
                    raise HTTPException(status_code=422, detail="Final SHA-256 does not match the upload declaration.")
                cog_required = 0
                suffix = Path(filename).suffix.casefold()
                if suffix in _RASTER_SUFFIXES:
                    try:
                        if suffix == ".mbtiles":
                            from ..ingest import validate_raster_mbtiles
                            validate_raster_mbtiles(temporary)
                        import rasterio
                        from ..inference import _fast_gdal_env, _safe_rasterio_open
                        with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, temporary) as raster:
                            if raster.width <= 0 or raster.height <= 0 or raster.count <= 0:
                                raise ValueError("invalid raster dimensions or band count")
                            expected_driver = "MBTiles" if suffix == ".mbtiles" else "GTiff"
                            if raster.driver != expected_driver:
                                raise ValueError(f"Uploaded raster must use the {expected_driver} driver")
                            if not all(math.isfinite(value) for value in tuple(raster.transform)[:6]):
                                raise ValueError("Raster affine transform contains non-finite values")
                            if raster.crs and raster.transform.is_degenerate:
                                raise ValueError("Georeferenced raster has a non-invertible transform")
                            if raster.crs:
                                raster.crs.to_wkt()
                            cog_required = (
                                _estimate_cog_output_bytes(raster, total)
                                + max(_ASSEMBLY_SAFETY_MIN_BYTES, int(total * 0.05))
                                if manifest.get("convert_to_cog") else 0
                            )
                    except Exception as exc:
                        raise HTTPException(status_code=415, detail=f"Uploaded file is not a readable GeoTIFF: {exc}") from exc
                else:
                    try:
                        if suffix in {".jpg", ".jpeg", ".png", ".bmp", ".webp"}:
                            from PIL import Image
                            with Image.open(temporary) as image:
                                if image.format not in {"JPEG", "PNG", "BMP", "WEBP"}:
                                    raise ValueError("Unexpected image format")
                                image.verify()
                        elif suffix in {".geojson", ".json"}:
                            import json
                            with temporary.open("r", encoding="utf-8-sig") as source:
                                vector = json.load(source)
                            if not isinstance(vector, dict):
                                raise ValueError("Expected a JSON object or GeoJSON FeatureCollection")
                            if suffix == ".geojson" and vector.get("type") not in {"FeatureCollection", "Feature"}:
                                raise ValueError("Expected GeoJSON features")
                        elif suffix == ".gpkg":
                            with temporary.open("rb") as source:
                                header = source.read(16)
                            if header != b"SQLite format 3\x00":
                                raise ValueError("Uploaded .gpkg file is not a valid SQLite GeoPackage.")
                        elif suffix == ".zip":
                            import zipfile
                            from ..inference_paths import (
                                MAX_ORTHO_MEMBER_BYTES,
                                MAX_RAW_ARCHIVE_MEMBERS,
                                SUPPORTED_CALIBRATION_SIDECAR_SUFFIXES,
                                SUPPORTED_RAW_IMAGE_SUFFIXES,
                                _clean_archive_member_relpath,
                            )
                            valid_zip_member_exts = (
                                SUPPORTED_RAW_IMAGE_SUFFIXES
                                | SUPPORTED_CALIBRATION_SIDECAR_SUFFIXES
                                | {".geojson", ".json", ".yaml", ".yml", ".tfw", ".wld", ".prj", ".aux", ".ovr"}
                            )
                            usable_entries = 0
                            declared_uncompressed = 0
                            seen_member_keys: set[str] = set()
                            with zipfile.ZipFile(temporary, "r") as zchk:
                                infos = zchk.infolist()
                                if len(infos) > MAX_RAW_ARCHIVE_MEMBERS + 500:
                                    raise ValueError(f"ZIP archive contains too many entries ({len(infos)}).")
                                for zinfo in infos:
                                    if ((int(zinfo.external_attr) >> 16) & 0o170000) == 0o120000:
                                        raise ValueError(f"ZIP archive contains a symbolic link entry: {zinfo.filename!r}")
                                    if zinfo.is_dir():
                                        continue
                                    if zinfo.flag_bits & 0x1:
                                        raise ValueError("Encrypted ZIP archives are not supported.")
                                    norm_m = str(zinfo.filename or "").replace("\\", "/").strip("/")
                                    if not norm_m or "\x00" in norm_m or str(zinfo.filename or "").startswith(("/", "\\")) or ".." in norm_m.split("/"):
                                        raise ValueError(f"ZIP archive contains an unsafe member path: {zinfo.filename!r}")
                                    fold_key = norm_m.casefold()
                                    if fold_key in seen_member_keys:
                                        raise ValueError(f"ZIP archive contains duplicate or case-colliding member paths: {zinfo.filename!r}")
                                    seen_member_keys.add(fold_key)
                                    declared_uncompressed += int(zinfo.file_size)
                                    if declared_uncompressed > MAX_ORTHO_MEMBER_BYTES:
                                        raise ValueError("ZIP archive uncompressed payload exceeds the 32 GiB safety limit.")
                                    cleaned_rel = _clean_archive_member_relpath(zinfo.filename)
                                    if cleaned_rel is not None and cleaned_rel.suffix.lower() in valid_zip_member_exts:
                                        usable_entries += 1
                            if usable_entries == 0:
                                raise ValueError("ZIP archive contains no supported thermal images, GeoTIFFs, or calibration files.")
                        elif suffix == ".pt":
                            import zipfile as _pt_zf
                            if not _pt_zf.is_zipfile(temporary):
                                raise ValueError("Uploaded .pt file is not a valid PyTorch ZIP checkpoint container.")
                            with _pt_zf.ZipFile(temporary, "r") as pt_arc:
                                pt_names = [i.filename for i in pt_arc.infolist() if not i.is_dir()]
                                if not any(n.endswith("data.pkl") for n in pt_names):
                                    raise ValueError("Uploaded .pt archive is missing PyTorch checkpoint tensor metadata (data.pkl).")
                        elif suffix == ".onnx":
                            import onnx
                            onnx.checker.check_model(str(temporary), full_check=False)
                        elif suffix in _CALIBRATION_SUFFIXES:
                            # Calibration/POS exports are small text sidecars, not
                            # arbitrary binary payloads. Validate before publication;
                            # their format-specific parser still performs semantic checks.
                            if total > _MAX_CALIBRATION_SIDECAR_BYTES:
                                raise ValueError("Calibration sidecars must not exceed 64 MiB.")
                            with temporary.open("rb") as source:
                                payload = source.read(_MAX_CALIBRATION_SIDECAR_BYTES + 1)
                            if not payload or len(payload) > _MAX_CALIBRATION_SIDECAR_BYTES:
                                raise ValueError("Calibration sidecar is empty or exceeds 64 MiB.")
                            text_payload = payload.decode("utf-8-sig")
                            if not text_payload.strip() or "\x00" in text_payload:
                                raise ValueError("Calibration sidecar must contain non-empty UTF-8 text.")
                    except Exception as exc:
                        raise HTTPException(status_code=415, detail=f"Invalid uploaded asset: {exc}") from exc
                if cog_required and shutil.disk_usage(root).free < cog_required:
                    required_gib = cog_required / (1024 ** 3)
                    raise HTTPException(
                        status_code=507,
                        detail=(
                            "Insufficient free storage for the estimated COG output and safety margin "
                            f"(about {required_gib:.1f} GiB required). The upload remains resumable."
                        ),
                    )
                # Hard-link promotion is atomic and refuses to overwrite an existing
                # folder file. On Windows, if hard-link creation is denied by policy/FS,
                # os.rename() is atomic and also refuses to overwrite an existing target.
                # A same-content retry is idempotent; conflicting bytes fail.
                if parent_parts:
                    check_parent = complete
                    for part in parent_parts:
                        check_parent = check_parent / part
                        if is_link_or_reparse_point(check_parent):
                            raise HTTPException(status_code=409, detail="Folder upload destination contains a linked directory.")
                        if check_parent.exists() and not is_real_directory(check_parent):
                            raise HTTPException(status_code=409, detail="Folder upload destination collides with a non-directory entry.")
                        check_parent.mkdir(exist_ok=True)
                        reject_linked_path_components(complete, check_parent, label="Folder upload destination")
                try:
                    try:
                        os.link(temporary, destination)
                        temporary.unlink()
                    except PermissionError:
                        if os.name != "nt":
                            raise
                        os.rename(temporary, destination)
                except FileExistsError:
                    if (is_link_or_reparse_point(destination)
                            or not is_regular_nonsymlink_file(destination)
                            or _sha256_regular_file(destination) != digest.hexdigest()):
                        raise HTTPException(
                            status_code=409,
                            detail="A different file already exists at this folder-relative path; no file was overwritten.",
                        )
                    temporary.unlink(missing_ok=True)
                except OSError as exc:
                    raise HTTPException(
                        status_code=507,
                        detail=f"Filesystem cannot atomically publish this folder upload without overwriting: {exc}",
                    ) from exc
                result_path = destination
                cog_path = None
                if manifest.get("convert_to_cog"):
                    from ..cog import create_cloud_optimized_geotiff
                    cog_destination = destination_parent / f"{upload_id}_{Path(filename).stem}.cog.tif"
                    if is_link_or_reparse_point(cog_destination):
                        raise HTTPException(status_code=409, detail="Existing COG output is a link or reparse point.")
                    if cog_destination.exists():
                        # A process may stop after atomic COG publication but before
                        # the upload manifest is marked complete. Reuse only a valid
                        # same-dimension/band/CRS/transform result from this upload ID.
                        if not is_regular_nonsymlink_file(cog_destination):
                            raise HTTPException(status_code=409, detail="Existing COG output is not a regular file.")
                        try:
                            from ..inference import _fast_gdal_env, _safe_rasterio_open
                            with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, destination) as original, _safe_rasterio_open(rasterio, cog_destination) as existing_cog:
                                matches = (
                                    existing_cog.width == original.width
                                    and existing_cog.height == original.height
                                    and existing_cog.count == original.count
                                    and existing_cog.crs == original.crs
                                    and existing_cog.transform == original.transform
                                    and existing_cog.driver == "GTiff"
                                )
                        except Exception as exc:
                            raise HTTPException(status_code=409, detail=f"Existing COG output cannot be verified: {exc}") from exc
                        if not matches:
                            raise HTTPException(status_code=409, detail="Existing COG output does not match its staged source.")
                        cog_path = cog_destination
                    else:
                        cog_path = create_cloud_optimized_geotiff(destination, cog_destination)
                    result_path = cog_path
                manifest["completed"] = True
                manifest["completed_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                manifest["content_sha256"] = digest.hexdigest()
                manifest["completed_path"] = str(result_path.resolve())
                relative_value = str(manifest.get("relative_path") or filename)
                folder_root = complete / PurePosixPath(relative_value).parts[0] if "/" in relative_value else None
                if folder_root is not None:
                    # Mark only folders created by the managed browser-folder upload.
                    # Retention must never infer ownership from a directory's age/name.
                    marker = folder_root / ".solarpv-completed-upload"
                    if is_link_or_reparse_point(marker):
                        raise HTTPException(status_code=409, detail="Completed upload ownership marker is unsafe.")
                    if not marker.exists():
                        try:
                            with marker.open("xb") as marker_stream:
                                marker_stream.write(b"SolarPV completed browser-folder upload v1\n")
                                marker_stream.flush()
                                os.fsync(marker_stream.fileno())
                        except FileExistsError:
                            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 1147")
                    try:
                        with open_regular_file_verified(marker) as marker_stream:
                            marker_valid = marker_stream.read(80) == b"SolarPV completed browser-folder upload v1\n"
                    except OSError as exc:
                        raise HTTPException(status_code=409, detail="Could not verify completed folder ownership.") from exc
                    if not marker_valid:
                        raise HTTPException(status_code=409, detail="Completed folder ownership marker is invalid.")
                response = {"upload_id": upload_id, "path": str(result_path.resolve()),
                            "original_path": str(destination.resolve()),
                            "relative_path": relative_value,
                            "folder_path": str(folder_root.resolve()) if folder_root is not None else None,
                            "size_bytes": total,
                            "sha256": digest.hexdigest(), "converted_to_cog": bool(cog_path)}
                shutil.rmtree(session, ignore_errors=True)
                from ..transfer_monitor import record_transfer
                try:
                    elapsed = max(0.001, (datetime.now(timezone.utc) - datetime.fromisoformat(manifest["created_utc"])).total_seconds())
                    response["transfer_seconds"] = round(elapsed, 3)
                    response["transfer_mib_per_second"] = round(total / elapsed / 1048576, 2)
                    record_transfer({"id": upload_id[:12], "source": "chunked_upload", "status": "completed",
                                     "bytes": total, "seconds": response["transfer_seconds"],
                                     "effective_mib_per_second": response["transfer_mib_per_second"]})
                except (KeyError, ValueError, TypeError):
                    # Timing is diagnostic only; never fail an already-verified upload.
                    logging.getLogger(__name__).debug("Upload timing unavailable.")
                return response
            finally:
                temporary.unlink(missing_ok=True)

    return router
