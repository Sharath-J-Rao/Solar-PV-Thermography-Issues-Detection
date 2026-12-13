"""Authenticated-by-parent chunked GeoTIFF upload endpoints for hosted deployments."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import stat
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..filesystem import (
    is_link_or_reparse_point,
    is_real_directory,
    is_regular_nonsymlink_file,
    is_link_or_reparse_stat,
    open_regular_file_verified,
    reject_linked_path_components,
)


_UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")
_CHUNK_NAME = re.compile(r"^chunk-(\d{8})\.part$")
_ALLOWED_SUFFIXES = {".tif", ".tiff", ".btf"}
_DEFAULT_CHUNK_SIZE = 8 * 1024 * 1024
_MAX_CHUNK_SIZE = 16 * 1024 * 1024
_MAX_UPLOAD_BYTES = 100 * 1024 * 1024 * 1024
_DEFAULT_MAX_ACTIVE_UPLOADS = 8
_DEFAULT_MAX_STAGING_BYTES = 200 * 1024 * 1024 * 1024
_UPLOAD_TTL = timedelta(hours=24)
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_QUOTA_THREAD_LOCK = threading.RLock()


class StartUploadRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=180)
    total_size: int = Field(gt=0, le=_MAX_UPLOAD_BYTES)
    sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    chunk_size: int = Field(default=_DEFAULT_CHUNK_SIZE, ge=256 * 1024, le=_MAX_CHUNK_SIZE)
    convert_to_cog: bool = False


def _lock(upload_id: str) -> threading.RLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(upload_id, threading.RLock())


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
                msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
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
                    pass
            elif lock_kind == "posix":
                try:
                    import fcntl
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
                except OSError:
                    pass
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
    temporary = session / ".manifest.tmp"
    if is_link_or_reparse_point(manifest_path) or is_link_or_reparse_point(temporary):
        raise RuntimeError("Upload manifest cannot be a link or reparse point.")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(manifest, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, manifest_path)


def _safe_filename(value: str) -> str:
    name = Path(str(value)).name
    if name != value or name in {"", ".", ".."} or any(ch in name for ch in ("/", "\\", "\x00")):
        raise HTTPException(status_code=422, detail="Upload filename must be a plain filename without a path.")
    if Path(name).suffix.casefold() not in _ALLOWED_SUFFIXES:
        raise HTTPException(status_code=415, detail="Only GeoTIFF (.tif, .tiff, .btf) uploads are supported.")
    return name


def _cleanup_upload_storage(staging: Path, complete: Path, *, now: datetime | None = None) -> None:
    """Remove expired upload sessions and abandoned assembly files safely.

    Valid sessions expire 24 hours after their last recorded activity, matching
    the API response. If a process died before writing a manifest, the session
    directory timestamp is used so abandoned allocations do not live forever.
    Linked/reparse entries and anything that cannot be inspected are left alone.
    """
    current = now or datetime.now(timezone.utc)
    expiry = current - _UPLOAD_TTL
    try:
        staging_root = staging.resolve(strict=True)
        complete_root = complete.resolve(strict=True)
    except (OSError, RuntimeError):
        return

    for candidate in staging_root.iterdir():
        try:
            if (not _UPLOAD_ID.fullmatch(candidate.name) or is_link_or_reparse_point(candidate)
                    or not candidate.is_dir()):
                continue
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(staging_root)
            manifest_path = resolved / "manifest.json"
            activity: datetime
            if (not is_link_or_reparse_point(manifest_path)
                    and manifest_path.is_file()):
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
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
        except (OSError, ValueError, RuntimeError):
            # Invalid/repointed records are not followed or deleted automatically.
            continue

    # A crash during final assembly can leave a large hidden partial beside the
    # published files. Remove only old regular files directly in the complete
    # directory; never follow a symlink or recurse.
    for candidate in complete_root.iterdir():
        try:
            if (candidate.name.startswith(".") and candidate.name.endswith(".partial")
                    and not is_link_or_reparse_point(candidate) and candidate.is_file()
                    and datetime.fromtimestamp(candidate.stat().st_mtime, timezone.utc) < expiry):
                candidate.unlink()
        except (OSError, RuntimeError):
            continue


def build_router(upload_root: str | Path) -> APIRouter:
    """Create a bounded upload router; parent app middleware supplies hosted auth/host checks."""
    root = Path(upload_root).expanduser().absolute()
    if is_link_or_reparse_point(root):
        raise RuntimeError("Upload storage cannot be a link or reparse point.")
    root.mkdir(parents=True, exist_ok=True)
    if not is_real_directory(root):
        raise RuntimeError("Upload storage must be a real directory.")
    root = root.resolve(strict=True)
    staging = root / "staging"
    complete = root / "complete"
    for directory in (staging, complete):
        if is_link_or_reparse_point(directory):
            raise RuntimeError("Upload staging and complete folders cannot be links or reparse points.")
        directory.mkdir(exist_ok=True)
        reject_linked_path_components(root, directory, label="GeoTIFF upload storage")
        if not is_real_directory(directory):
            raise RuntimeError("Upload staging and complete folders must be real directories.")
    max_active_uploads, max_staging_bytes = _quota_limits()
    router = APIRouter(prefix="/api/v1/uploads", tags=["uploads"])

    _cleanup_upload_storage(staging, complete)

    @router.post("/chunked")
    def start_upload(req: StartUploadRequest) -> dict[str, Any]:
        # Reservations are serialized across API processes sharing this storage root.
        # TTL cleanup and quota calculation run inside the same lock as session creation.
        filename = _safe_filename(req.filename)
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
                required_space = int(req.total_size) + max(256 * 1024 * 1024, int(req.total_size * 0.05))
                if shutil.disk_usage(root).free < required_space:
                    raise HTTPException(status_code=507, detail="Insufficient free storage for this GeoTIFF upload and its temporary assembly.")
                upload_id = uuid.uuid4().hex
                session = staging / upload_id
                session.mkdir(mode=0o700)
                now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                manifest = {
                    "upload_id": upload_id,
                    "filename": filename,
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
        return {"upload_id": upload_id, "chunk_size": manifest["chunk_size"],
                "chunk_count": manifest["chunk_count"], "expires_after_hours": 24,
                "quota": {"max_active_sessions": max_active_uploads,
                          "max_staging_bytes": max_staging_bytes,
                          "active_sessions": active_sessions + 1,
                          "reserved_bytes": reserved_bytes + int(req.total_size)}}

    def get_manifest(upload_id: str) -> tuple[Path, dict[str, Any]]:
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
            return session_resolved, data
        except (OSError, RuntimeError, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=404, detail="Upload session is missing or invalid.") from exc

    @router.get("/chunked/{upload_id}/status")
    def upload_status(
        upload_id: str,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=1000, ge=1, le=5000),
    ) -> dict[str, Any]:
        """Return a bounded, resumable view of the chunks already persisted for a session.

        Chunk files are inspected with non-following metadata calls only. A chunk is
        reported as received only when it is a regular, non-linked file of the exact
        expected length. The client can request successive pages using ``next_offset``.
        """
        session, manifest = get_manifest(upload_id)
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
        session, manifest = get_manifest(upload_id)
        if chunk_index < 0 or chunk_index >= int(manifest["chunk_count"]):
            raise HTTPException(status_code=416, detail="Chunk index is outside the upload range.")
        expected = min(int(manifest["chunk_size"]), int(manifest["total_size"]) - chunk_index * int(manifest["chunk_size"]))
        content_length = request.headers.get("content-length")
        if content_length and (not content_length.isdigit() or int(content_length) != expected):
            raise HTTPException(status_code=400, detail=f"Chunk must contain exactly {expected} bytes.")
        body = bytearray()
        async for part in request.stream():
            body.extend(part)
            if len(body) > expected:
                raise HTTPException(status_code=413, detail="Chunk exceeds its declared size.")
        if len(body) != expected:
            raise HTTPException(status_code=400, detail=f"Chunk must contain exactly {expected} bytes.")
        digest = hashlib.sha256(body).hexdigest()
        target = session / f"chunk-{chunk_index:08d}.part"
        with _lock(upload_id):
            reject_linked_path_components(staging, session, label="Upload chunk directory")
            if is_link_or_reparse_point(target):
                raise HTTPException(status_code=409, detail="Upload chunk target is a link or reparse point.")
            if target.exists():
                if not is_regular_nonsymlink_file(target):
                    raise HTTPException(status_code=409, detail="Existing upload chunk is not a regular file.")
                with open_regular_file_verified(target) as stream:
                    existing_digest = hashlib.sha256(stream.read()).hexdigest()
                if existing_digest == digest:
                    manifest["last_activity_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    _write_manifest_atomic(session, manifest)
                    return {"upload_id": upload_id, "chunk_index": chunk_index, "received": True, "duplicate": True}
                raise HTTPException(status_code=409, detail="A different payload already exists for this chunk index.")
            temporary = target.with_suffix(".part.tmp")
            try:
                if is_link_or_reparse_point(temporary):
                    raise HTTPException(status_code=409, detail="Upload chunk temporary file is a link or reparse point.")
                with temporary.open("xb") as handle:
                    handle.write(body)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, target)
                manifest["last_activity_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                _write_manifest_atomic(session, manifest)
            finally:
                temporary.unlink(missing_ok=True)
        return {"upload_id": upload_id, "chunk_index": chunk_index, "received": True,
                "chunk_sha256": digest}

    @router.post("/chunked/{upload_id}/complete")
    def complete_upload(upload_id: str) -> dict[str, Any]:
        session, manifest = get_manifest(upload_id)
        with _lock(upload_id):
            reject_linked_path_components(staging, session, label="Upload completion session")
            reject_linked_path_components(root, complete, label="Upload completion directory")
            filename = _safe_filename(str(manifest["filename"]))
            final_name = f"{upload_id}_{filename}"
            destination = complete / final_name
            temporary = complete / f".{upload_id}.{uuid.uuid4().hex}.partial"
            digest = hashlib.sha256()
            total = 0
            try:
                with temporary.open("xb") as output:
                    for index in range(int(manifest["chunk_count"])):
                        part = session / f"chunk-{index:08d}.part"
                        if not is_regular_nonsymlink_file(part):
                            raise HTTPException(status_code=409, detail=f"Chunk {index} is missing or is not a regular file.")
                        with open_regular_file_verified(part) as source:
                            while block := source.read(1024 * 1024):
                                total += len(block)
                                digest.update(block)
                                output.write(block)
                    output.flush()
                    os.fsync(output.fileno())
                if total != int(manifest["total_size"]):
                    raise HTTPException(status_code=409, detail="Uploaded byte count does not match the declared size.")
                if digest.hexdigest() != str(manifest["expected_sha256"]).casefold():
                    raise HTTPException(status_code=422, detail="Final SHA-256 does not match the upload declaration.")
                try:
                    import rasterio
                    with rasterio.open(temporary) as raster:
                        if raster.width <= 0 or raster.height <= 0 or raster.count <= 0:
                            raise ValueError("invalid raster dimensions or band count")
                except Exception as exc:
                    raise HTTPException(status_code=415, detail=f"Uploaded file is not a readable GeoTIFF: {exc}") from exc
                os.replace(temporary, destination)
                result_path = destination
                cog_path = None
                if manifest.get("convert_to_cog"):
                    from ..cog import create_cloud_optimized_geotiff
                    cog_path = create_cloud_optimized_geotiff(
                        destination, complete / f"{upload_id}_{Path(filename).stem}.cog.tif"
                    )
                    result_path = cog_path
                manifest["completed"] = True
                manifest["completed_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                manifest["content_sha256"] = digest.hexdigest()
                manifest["completed_path"] = str(result_path.resolve())
                response = {"upload_id": upload_id, "path": str(result_path.resolve()),
                            "original_path": str(destination.resolve()), "size_bytes": total,
                            "sha256": digest.hexdigest(), "converted_to_cog": bool(cog_path)}
                shutil.rmtree(session, ignore_errors=True)
                return response
            finally:
                temporary.unlink(missing_ok=True)

    return router
