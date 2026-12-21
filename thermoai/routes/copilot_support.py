"""AI Advisor attachment upload and deletion routes."""
import logging
from pathlib import Path
import json
import os
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import unquote
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from starlette.requests import ClientDisconnect

from ..filesystem import PathBoundaryError, is_link_or_reparse_point, reject_linked_path_components


def build_router(*, app_home: Path,
                 sweep_copilot_attachments: Callable[..., Any]) -> APIRouter:
    """Use the app's attachment retention policy for upload and deletion."""
    router = APIRouter()

    async def _save_streamed_chat_attachment(request: Request, *, label: str = "AI Advisor") -> dict[str, Any]:
        """Stream one image/raster into a private temporary folder for AI review and detection."""
        filename = unquote(request.headers.get("x-filename", "")).strip()
        safe_name = Path(filename).name
        suffix = Path(safe_name).suffix.casefold()
        if not safe_name or safe_name != filename or suffix not in {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".btf", ".mbtiles"}:
            raise HTTPException(status_code=415, detail="Choose supported image files: JPG, PNG, BMP, WebP, GeoTIFF, or raster MBTiles.")
        upload_root = app_home / "cache" / "ai_attachments"
        if is_link_or_reparse_point(app_home / "cache") or is_link_or_reparse_point(upload_root):
            raise HTTPException(status_code=409, detail="AI Advisor attachment folder is unsafe.")
        upload_root.mkdir(parents=True, exist_ok=True)
        try:
            reject_linked_path_components(app_home, upload_root, label="AI Advisor attachment folder")
        except PathBoundaryError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        sweep_copilot_attachments()
        attachment_id = uuid.uuid4().hex
        target = upload_root / f"{attachment_id}{suffix}"
        metadata = upload_root / f"{attachment_id}.json"
        total = 0
        maximum = 512 * 1024 * 1024
        completed = False
        owned = False
        try:
            with target.open("xb") as stream:
                owned = True
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > maximum:
                        raise HTTPException(status_code=413, detail="Each AI Advisor attachment must be 512 MiB or smaller.")
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
            if total == 0:
                raise HTTPException(status_code=400, detail="The selected file is empty.")
            metadata.write_text(json.dumps({"id": attachment_id, "name": safe_name,
                                            "suffix": suffix, "size": total,
                                            "created_at": datetime.now(timezone.utc).isoformat()}), encoding="utf-8")
            completed = True
            return {"attachment_id": attachment_id, "name": safe_name, "size": total, "suffix": suffix}
        except ClientDisconnect as exc:
            raise HTTPException(status_code=400, detail="Attachment upload disconnected.") from exc
        except OSError as exc:
            raise HTTPException(status_code=507, detail="Could not save this AI Advisor attachment.") from exc
        finally:
            if owned and not completed:
                for partial in (target, metadata):
                    try:
                        partial.unlink(missing_ok=True)
                    except OSError:
                        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 72")

    def _remove_chat_attachment(attachment_id: str, *, label: str = "AI Advisor") -> dict[str, Any]:
        from ..ai_attachments import delete_attachment
        if not re.fullmatch(r"[0-9a-f]{32}", attachment_id):
            raise HTTPException(status_code=422, detail=f"Invalid {label} attachment ID.")
        root = app_home / "cache" / "ai_attachments"
        if is_link_or_reparse_point(app_home / "cache") or is_link_or_reparse_point(root):
            raise HTTPException(status_code=409, detail=f"{label} attachment folder is unsafe.")
        return {"deleted_files": delete_attachment(root, attachment_id)}

    @router.post("/api/v1/train/ai/attachments")
    async def upload_copilot_attachment(request: Request) -> dict[str, Any]:
        """Stream one image/raster into a private temporary folder for AI AI Advisor."""
        return await _save_streamed_chat_attachment(request, label="AI Advisor")

    @router.delete("/api/v1/train/ai/attachments/{attachment_id}")
    def delete_copilot_attachment(attachment_id: str) -> dict[str, Any]:
        """Remove one AI Advisor chat attachment."""
        return _remove_chat_attachment(attachment_id, label="AI Advisor")

    @router.post("/api/v1/vlm/attachments")
    async def upload_vlm_attachment(request: Request) -> dict[str, Any]:
        """Stream one thermal image/GeoTIFF into private staging for standalone VLM Review (independent of AI Advisor)."""
        return await _save_streamed_chat_attachment(request, label="VLM")

    @router.delete("/api/v1/vlm/attachments/{attachment_id}")
    def delete_vlm_attachment(attachment_id: str) -> dict[str, Any]:
        """Remove one standalone VLM Review image attachment."""
        return _remove_chat_attachment(attachment_id, label="VLM")

    return router
