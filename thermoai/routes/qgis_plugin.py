"""Unified QGIS / GIS plugin integration router for sending & receiving orthomosaics, images, and detections."""
from __future__ import annotations

import os
import re
import uuid
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from .. import __version__ as APP_VERSION
from ..filesystem import PathBoundaryError, reject_linked_path_components, resolve_within_root
from ..schemas import DetectRequest
from ..store import SQLiteStore, StoreError

_PLUGIN_API_VERSION = "1.0"
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_ORTHO_EXTENSIONS = {".tif", ".tiff", ".geotiff"}
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
_ARCHIVE_EXTENSIONS = {".zip"}
_ALLOWED_EXTENSIONS = _ORTHO_EXTENSIONS | _IMAGE_EXTENSIONS | _ARCHIVE_EXTENSIONS
_CHUNK_BYTES = 1024 * 1024
_DEFAULT_MAX_UPLOAD_BYTES = 16 * 1024 * 1024 * 1024  # 16 GiB


class PluginReviewRequest(BaseModel):
    """Review, exclude, or undo action submitted from a QGIS plugin."""

    action: str = Field(..., description="One of: approve, reject, needs_review, exclude, undo")
    notes: str | None = Field(default=None, max_length=2000)


def _sanitize_filename(name: str | None) -> str:
    base = Path(str(name or "upload.bin")).name.strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    return cleaned or "upload.bin"


def _classify_upload(ext: str, requested_kind: str) -> str:
    kind = str(requested_kind or "auto").strip().lower()
    if kind in {"orthomosaic", "image", "zip"}:
        return kind
    if ext in _ARCHIVE_EXTENSIONS:
        return "zip"
    if ext in _ORTHO_EXTENSIONS:
        return "orthomosaic"
    return "image"


def build_qgis_plugin_router(
    *,
    store: SQLiteStore,
    app_home: Path,
    upload_root: Path,
    hosted_data_root: Path | None,
    run_detection_fn: Callable[[DetectRequest], dict[str, Any]],
) -> APIRouter:
    """Register unified `/api/v1/plugin/*` endpoints for QGIS and external GIS plugins."""
    router = APIRouter(prefix="/api/v1/plugin", tags=["qgis-plugin"])
    plugin_upload_root = (upload_root / "plugin").resolve()
    plugin_upload_root.mkdir(parents=True, exist_ok=True)
    max_upload_bytes = max(
        1024 * 1024,
        int(os.getenv("SOLARPV_PLUGIN_MAX_UPLOAD_BYTES", str(_DEFAULT_MAX_UPLOAD_BYTES))),
    )

    @router.get("/manifest")
    def plugin_manifest() -> dict[str, Any]:
        """Return server capabilities, 41-class taxonomy, and unified plugin endpoints."""
        from ..config import canonical_class_entries, load_class_map

        class_map = load_class_map()
        return {
            "plugin_api_version": _PLUGIN_API_VERSION,
            "app_version": APP_VERSION,
            "taxonomy_profile": class_map.profile,
            "class_count": len(class_map.classes),
            "classes": canonical_class_entries(),
            "supported_extensions": sorted(_ALLOWED_EXTENSIONS),
            "endpoints": {
                "manifest": "/api/v1/plugin/manifest",
                "upload": "/api/v1/plugin/upload",
                "detect": "/api/v1/plugin/detect",
                "job_status": "/api/v1/plugin/jobs/{job_id}",
                "job_geojson": "/api/v1/plugin/jobs/{job_id}/geojson",
                "job_image_zip": "/api/v1/plugin/jobs/{job_id}/image-zip",
                "asset_image": "/api/v1/plugin/jobs/{job_id}/assets/{asset_index}/image",
                "detection_crop": "/api/v1/detect/{job_id}/detections/{detection_id}/crop",
                "detection_review": "/api/v1/plugin/detections/{detection_id}/review",
            },
        }

    @router.post("/upload", status_code=201)
    async def plugin_upload_item(
        file: UploadFile = File(...),
        kind: str = Form(default="auto"),
    ) -> dict[str, Any]:
        """Receive an orthomosaic, thermal image, or ZIP bundle from QGIS."""
        safe_name = _sanitize_filename(file.filename)
        ext = Path(safe_name).suffix.lower()
        if ext not in _ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported file extension '{ext}'. Allowed: {', '.join(sorted(_ALLOWED_EXTENSIONS))}",
            )

        upload_id = uuid.uuid4().hex
        target_dir = resolve_within_root(
            plugin_upload_root,
            plugin_upload_root / upload_id,
            label="Plugin upload directory",
            must_exist=False,
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        dest = resolve_within_root(
            target_dir,
            target_dir / safe_name,
            label="Plugin upload target",
            must_exist=False,
        )
        reject_linked_path_components(plugin_upload_root, dest, label="Plugin upload target")

        total_bytes = 0
        try:
            with dest.open("wb") as out:
                while chunk := await file.read(_CHUNK_BYTES):
                    total_bytes += len(chunk)
                    if total_bytes > max_upload_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"Plugin upload exceeds limit ({max_upload_bytes} bytes).",
                        )
                    out.write(chunk)
        except HTTPException:
            dest.unlink(missing_ok=True)
            raise
        except OSError as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail=f"Failed to store plugin upload: {exc}") from exc
        finally:
            await file.close()

        return {
            "upload_id": upload_id,
            "filename": safe_name,
            "kind": _classify_upload(ext, kind),
            "path": str(dest),
            "size_bytes": total_bytes,
        }

    @router.post("/detect", status_code=202)
    def plugin_start_detect(request: DetectRequest) -> dict[str, Any]:
        """Start an inference job on an uploaded or accessible orthomosaic / image set."""
        return run_detection_fn(request)

    @router.get("/jobs/{job_id}")
    def plugin_job_status(job_id: str) -> dict[str, Any]:
        """Return job progress and direct download URLs for QGIS when completed."""
        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        result = job.get("result") if isinstance(job.get("result"), dict) else {}
        assets_summary: list[dict[str, Any]] = []
        if job.get("status") == "completed":
            for idx, asset in enumerate(result.get("assets") or []):
                assets_summary.append({
                    "asset_index": idx,
                    "asset_id": asset.get("asset_id"),
                    "asset_name": asset.get("asset_name"),
                    "coordinate_space": asset.get("coordinate_space"),
                    "detection_count": len(asset.get("detections") or []),
                    "image_url": f"/api/v1/plugin/jobs/{job_id}/assets/{idx}/image",
                })
        return {
            "job_id": job_id,
            "run_id": job.get("run_id"),
            "status": job.get("status"),
            "phase": job.get("phase"),
            "message": job.get("message"),
            "progress": job.get("progress") or {},
            "error": job.get("error"),
            "geojson_url": f"/api/v1/plugin/jobs/{job_id}/geojson" if job.get("status") == "completed" else None,
            "image_zip_url": f"/api/v1/plugin/jobs/{job_id}/image-zip" if job.get("status") == "completed" else None,
            "assets": assets_summary,
        }

    @router.get("/jobs/{job_id}/geojson")
    def plugin_export_geojson(
        job_id: str,
        review_status: str = Query(default="all", description="Filter: all, approved, confirmed, needs_review, rejected"),
    ) -> JSONResponse:
        """Send georeferenced OBB detections as a GeoJSON FeatureCollection to QGIS."""
        from ..config import load_class_map
        from ..export import ExportError, build_inference_geojson

        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        if job.get("status") != "completed" or not isinstance(job.get("result"), dict):
            raise HTTPException(status_code=409, detail="GeoJSON export is available after inference completes.")

        status_filter = str(review_status or "all").strip().lower()
        export_assets: list[dict[str, Any]] = []
        for asset in job["result"].get("assets") or []:
            if asset.get("detail_only") or asset.get("coordinate_space") != "georeferenced":
                continue
            filtered_dets = []
            for det in asset.get("detections") or []:
                if det.get("excluded"):
                    continue
                det_status = str(det.get("review_status") or "needs_review").lower()
                if status_filter != "all" and det_status != status_filter:
                    continue
                filtered_dets.append(det)
            asset_copy = dict(asset)
            asset_copy["detections"] = filtered_dets
            export_assets.append(asset_copy)

        if not export_assets:
            return JSONResponse(content={"type": "FeatureCollection", "features": []})
        try:
            geojson = build_inference_geojson(export_assets, class_map=load_class_map())
        except ExportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return JSONResponse(content=geojson)

    @router.get("/jobs/{job_id}/image-zip")
    def plugin_send_image_zip(job_id: str) -> FileResponse:
        """Send the annotated image-detection ZIP archive for a completed job to QGIS."""
        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        if job.get("status") != "completed":
            raise HTTPException(status_code=409, detail="Image-detection ZIP is available after inference completes.")
        descriptor = ((job.get("result") or {}).get("image_detection_zip") or {})
        storage_name = str(descriptor.get("storage_name") or "")
        if not storage_name or Path(storage_name).name != storage_name:
            raise HTTPException(status_code=404, detail="This inference job has no image-detection ZIP export.")
        exports_root = app_home / "projects" / str(job["project_id"]) / "exports"
        try:
            export_path = resolve_within_root(
                exports_root, storage_name, label="Image-detection ZIP", must_exist=True
            )
        except PathBoundaryError as exc:
            raise HTTPException(status_code=404, detail="The registered image-detection ZIP is unavailable.") from exc
        if not export_path.is_file() or export_path.suffix.lower() != ".zip":
            raise HTTPException(status_code=404, detail="The registered image-detection ZIP is unavailable.")
        return FileResponse(
            export_path,
            media_type="application/zip",
            filename=str(descriptor.get("file_name") or f"{job_id[:8]}_images.zip"),
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    @router.get("/jobs/{job_id}/assets/{asset_index}/image")
    def plugin_send_asset_image(job_id: str, asset_index: int) -> FileResponse:
        """Send a source orthomosaic or thermal image from a completed job back to QGIS."""
        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        result = job.get("result") if isinstance(job.get("result"), dict) else {}
        assets = list(result.get("assets") or [])
        if asset_index < 0 or asset_index >= len(assets):
            raise HTTPException(status_code=404, detail="Asset index not found for this job.")
        raw_path = str(assets[asset_index].get("asset_path") or "").strip()
        if not raw_path:
            raise HTTPException(status_code=404, detail="Asset file path is unavailable.")

        candidate = Path(raw_path).expanduser()
        allowed_roots = [plugin_upload_root, upload_root, app_home]
        if hosted_data_root is not None:
            allowed_roots.insert(0, hosted_data_root)
        resolved: Path | None = None
        for root in allowed_roots:
            try:
                reject_linked_path_components(root, candidate, label="Plugin asset image")
                resolved = resolve_within_root(root, candidate, label="Plugin asset image", must_exist=True)
                break
            except (PathBoundaryError, OSError, ValueError):
                continue
        if resolved is None:
            if hosted_data_root is not None:
                raise HTTPException(status_code=403, detail="Asset image is outside permitted hosted directories.")
            if not candidate.is_file():
                raise HTTPException(status_code=404, detail="Asset file not found on disk.")
            resolved = candidate.resolve(strict=True)
        return FileResponse(path=resolved, filename=resolved.name)

    @router.post("/detections/{detection_id}/review")
    def plugin_review_detection(detection_id: str, request: PluginReviewRequest) -> dict[str, Any]:
        """Receive approval, rejection, exclusion, or undo actions from QGIS."""
        action = str(request.action or "").strip().lower()
        try:
            if action in {"approve", "approved"}:
                return store.review_detection(detection_id, "approved", request.notes)
            if action in {"reject", "rejected"}:
                return store.review_detection(detection_id, "rejected", request.notes)
            if action == "needs_review":
                return store.review_detection(detection_id, "needs_review", request.notes)
            if action == "exclude":
                return store.exclude_detection(detection_id, request.notes)
            if action == "undo":
                return store.undo_detection_action(detection_id)
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported plugin review action '{action}'. Use approve, reject, needs_review, exclude, or undo.",
        )

    return router
