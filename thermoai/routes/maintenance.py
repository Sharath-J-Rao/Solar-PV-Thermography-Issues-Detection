"""Backup, restore and support-bundle HTTP endpoints."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import logging
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from ..backup import BackupError, MAX_ARCHIVE_BYTES, create_backup_file, restore_backup_file
from ..diagnostics import build_support_bundle
from ..store import SQLiteStore, StoreError


def build_router(*, store: SQLiteStore, app_home: Path, backup_lock: Any, version: str) -> APIRouter:
    """Register maintenance endpoints using the application's existing locks."""
    router = APIRouter()

    @router.get("/api/v1/backup")
    def download_application_backup() -> FileResponse:
        """Create a portable database/settings backup and return it as a ZIP download."""
        backup_dir = app_home / "backups"
        filename = f"application-backup-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.zip"
        destination = backup_dir / filename
        try:
            with backup_lock:
                created = create_backup_file(store, app_home, destination)
            return FileResponse(created, media_type="application/zip", filename=filename,
                                headers={"Cache-Control": "no-store"},
                                background=BackgroundTask(lambda: Path(created).unlink(missing_ok=True)))
        except BackupError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, StoreError) as exc:
            raise HTTPException(status_code=500, detail=f"Could not create backup: {exc}") from exc

    @router.post("/api/v1/backup/restore")
    async def restore_application_backup(request: Request) -> dict[str, Any]:
        """Restore a raw ZIP request body after checksum/schema/job-state validation."""
        # A restore while workers are active could replace their durable job database.
        with closing(store.connect()) as connection, connection:
            active_jobs = connection.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','preparing','running','paused','cancelling') "
                "OR lower(COALESCE(phase, '')) IN ('cancelling','pause_requested','paused','preparing') "
                "OR CASE WHEN json_valid(progress_json) THEN json_extract(progress_json, '$.phase') = 'cancelling' ELSE 0 END"
            ).fetchone()[0]
            active_runs = connection.execute(
                "SELECT COUNT(*) FROM runs WHERE status IN ('queued','preparing','running','paused')"
            ).fetchone()[0]

        if active_jobs or active_runs:
            raise HTTPException(status_code=409, detail="Stop or wait for all active jobs before restoring a backup.")

        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > MAX_ARCHIVE_BYTES:
                    raise HTTPException(status_code=413, detail="Backup archive exceeds the upload size limit.")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="Invalid Content-Length header.") from exc

        upload_path = app_home / f".restore-upload-{uuid.uuid4().hex}.zip"
        total = 0
        try:
            with upload_path.open("xb") as upload:
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > MAX_ARCHIVE_BYTES:
                        raise HTTPException(status_code=413, detail="Backup archive exceeds the upload size limit.")
                    upload.write(chunk)
            if total == 0:
                raise HTTPException(status_code=400, detail="Upload a Solar PV Thermography backup ZIP.")
            with backup_lock, store.maintenance_lock:
                # Hold the same lock used by all in-process database transactions from the
                # final active-job check until restore finishes; this closes the queue/restore race.
                with closing(store.connect()) as connection, connection:
                    active_jobs = connection.execute(
                        "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','preparing','running','paused','cancelling') "
                        "OR lower(COALESCE(phase, '')) IN ('cancelling','pause_requested','paused','preparing') "
                        "OR CASE WHEN json_valid(progress_json) THEN json_extract(progress_json, '$.phase') = 'cancelling' ELSE 0 END"
                    ).fetchone()[0]
                    active_runs = connection.execute(
                        "SELECT COUNT(*) FROM runs WHERE status IN ('queued','preparing','running','paused')"
                    ).fetchone()[0]

                if active_jobs or active_runs:
                    raise HTTPException(status_code=409, detail="An application job started during upload; restore was not applied.")
                return restore_backup_file(store, app_home, upload_path)
        except BackupError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, StoreError) as exc:
            raise HTTPException(status_code=500, detail=f"Could not restore backup: {exc}") from exc
        finally:
            upload_path.unlink(missing_ok=True)

    @router.get("/api/v1/support/bundle")
    def download_support_bundle() -> FileResponse:
        """Download privacy-filtered app diagnostics without copying project data."""
        try:
            bundle_path = build_support_bundle(app_home, store.path, version)
            return FileResponse(
                bundle_path, media_type="application/zip", filename=bundle_path.name,
                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
                background=BackgroundTask(lambda: bundle_path.unlink(missing_ok=True)),
            )
        except (OSError, RuntimeError, StoreError) as exc:
            logging.exception("Could not generate support bundle")
            raise HTTPException(status_code=500, detail=f"Could not generate support bundle: {type(exc).__name__}") from exc

    return router
