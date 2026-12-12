"""Authenticated-by-parent chunked GeoTIFF upload endpoints for hosted deployments."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..filesystem import is_link_or_reparse_point


_UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")
_ALLOWED_SUFFIXES = {".tif", ".tiff", ".btf"}
_DEFAULT_CHUNK_SIZE = 8 * 1024 * 1024
_MAX_CHUNK_SIZE = 16 * 1024 * 1024
_MAX_UPLOAD_BYTES = 100 * 1024 * 1024 * 1024
_UPLOAD_TTL = timedelta(hours=24)
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


class StartUploadRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=180)
    total_size: int = Field(gt=0, le=_MAX_UPLOAD_BYTES)
    sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    chunk_size: int = Field(default=_DEFAULT_CHUNK_SIZE, ge=256 * 1024, le=_MAX_CHUNK_SIZE)
    convert_to_cog: bool = False


def _lock(upload_id: str) -> threading.RLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(upload_id, threading.RLock())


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
    root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink():
        raise RuntimeError("Upload storage cannot be a symbolic link.")
    root = root.resolve(strict=True)
    staging = root / "staging"
    complete = root / "complete"
    staging.mkdir(exist_ok=True)
    complete.mkdir(exist_ok=True)
    router = APIRouter(prefix="/api/v1/uploads", tags=["uploads"])

    _cleanup_upload_storage(staging, complete)

    @router.post("/chunked")
    def start_upload(req: StartUploadRequest) -> dict[str, Any]:
        # Also run during a long-lived API process; cleanup must not depend on
        # an application restart to reclaim abandoned multi-gigabyte sessions.
        _cleanup_upload_storage(staging, complete)
        filename = _safe_filename(req.filename)
        upload_id = uuid.uuid4().hex
        session = staging / upload_id
        session.mkdir(mode=0o700)
        manifest = {
            "upload_id": upload_id,
            "filename": filename,
            "total_size": int(req.total_size),
            "expected_sha256": req.sha256.lower(),
            "chunk_size": int(req.chunk_size),
            "chunk_count": int(math.ceil(req.total_size / req.chunk_size)),
            "convert_to_cog": bool(req.convert_to_cog),
            "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "last_activity_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "completed": False,
        }
        required_space = int(req.total_size) + max(256 * 1024 * 1024, int(req.total_size * 0.05))
        if shutil.disk_usage(root).free < required_space:
            session.rmdir()
            raise HTTPException(status_code=507, detail="Insufficient free storage for this GeoTIFF upload and its temporary assembly.")
        (session / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return {"upload_id": upload_id, "chunk_size": manifest["chunk_size"],
                "chunk_count": manifest["chunk_count"], "expires_after_hours": 24}

    def get_manifest(upload_id: str) -> tuple[Path, dict[str, Any]]:
        if not _UPLOAD_ID.fullmatch(upload_id):
            raise HTTPException(status_code=404, detail="Upload session not found.")
        session = staging / upload_id
        manifest_path = session / "manifest.json"
        try:
            session_resolved = session.resolve(strict=True)
            session_resolved.relative_to(staging)
            if manifest_path.is_symlink() or not manifest_path.is_file():
                raise ValueError("upload manifest is not a regular file")
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            if data.get("upload_id") != upload_id or data.get("completed"):
                raise ValueError("invalid or completed upload session")
            return session_resolved, data
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=404, detail="Upload session is missing or invalid.") from exc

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
            if target.exists():
                if hashlib.sha256(target.read_bytes()).hexdigest() == digest:
                    return {"upload_id": upload_id, "chunk_index": chunk_index, "received": True, "duplicate": True}
                raise HTTPException(status_code=409, detail="A different payload already exists for this chunk index.")
            temporary = target.with_suffix(".part.tmp")
            try:
                with temporary.open("xb") as handle:
                    handle.write(body)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, target)
                manifest_path = session / "manifest.json"
                manifest["last_activity_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                temp_manifest = session / ".manifest.tmp"
                temp_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
                os.replace(temp_manifest, manifest_path)
            finally:
                temporary.unlink(missing_ok=True)
        return {"upload_id": upload_id, "chunk_index": chunk_index, "received": True,
                "chunk_sha256": digest}

    @router.post("/chunked/{upload_id}/complete")
    def complete_upload(upload_id: str) -> dict[str, Any]:
        session, manifest = get_manifest(upload_id)
        with _lock(upload_id):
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
                        if not part.is_file() or part.is_symlink():
                            raise HTTPException(status_code=409, detail=f"Chunk {index} has not been uploaded.")
                        with part.open("rb") as source:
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
