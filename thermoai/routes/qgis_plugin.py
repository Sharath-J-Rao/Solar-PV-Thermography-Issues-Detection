"""Optional, isolated external GIS client adapter router.

SolarPV operates as an independent standalone/hosted application. External GIS clients
(such as QGIS or third-party REST clients) consume this optional adapter boundary and
can be disabled cleanly via ``SOLARPV_ENABLE_EXTERNAL_CLIENT_API=0`` without affecting
any core SolarPV detection, review, training, or export workflow.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.requests import ClientDisconnect

from .. import __version__ as APP_VERSION
from ..filesystem import (
    PathBoundaryError,
    is_link_or_reparse_point,
    is_regular_nonsymlink_file,
    reject_linked_path_components,
    resolve_within_root,
)
from ..schemas import DetectRequest
from ..store import SQLiteStore, StoreError

_PLUGIN_API_VERSION = "1.1"
_PLUGIN_OWNERSHIP_MARKER = b"SolarPV plugin upload v1\n"
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_ORTHO_EXTENSIONS = {".tif", ".tiff", ".btf", ".geotiff"}
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".btf"}
_ARCHIVE_EXTENSIONS = {".zip"}
_ALLOWED_EXTENSIONS = _ORTHO_EXTENSIONS | _IMAGE_EXTENSIONS | _ARCHIVE_EXTENSIONS
_CHUNK_BYTES = 1024 * 1024
_MAX_PART_HEADER_BYTES = 32 * 1024
_MAX_FIELD_BYTES = 16 * 1024
_DEFAULT_MAX_UPLOAD_BYTES = 16 * 1024 * 1024 * 1024  # 16 GiB


class PluginReviewRequest(BaseModel):
    """Review, exclude, or undo action submitted from a QGIS plugin."""

    action: str = Field(..., description="One of: approve, confirmed, reject, needs_review, exclude, undo")
    notes: str | None = Field(default=None, max_length=2000)


def _sanitize_filename(name: str | None) -> str:
    base = Path(unquote(str(name or "upload.bin"))).name.strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._") or "upload.bin"
    if cleaned.lower().endswith(".geotiff"):
        cleaned = cleaned[:-8] + ".tiff"
    return cleaned


def _classify_upload(ext: str, requested_kind: str) -> str:
    kind = str(requested_kind or "auto").strip().lower()
    if kind in {"orthomosaic", "reflectance_map", "image", "zip"}:
        return kind
    if ext in _ARCHIVE_EXTENSIONS:
        return "zip"
    if ext in _ORTHO_EXTENSIONS:
        return "orthomosaic"
    return "image"


def _extract_boundary(content_type: str) -> bytes:
    match = re.search(r'boundary=(?:"([^"]+)"|([^\s;]+))', content_type, flags=re.IGNORECASE)
    boundary = (match.group(1) or match.group(2) if match else "").strip()
    if not boundary or len(boundary) > 200:
        raise HTTPException(status_code=400, detail="Invalid or missing multipart/form-data boundary.")
    try:
        return boundary.encode("latin-1")
    except UnicodeEncodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid multipart boundary encoding.") from exc


def _parse_part_headers(raw_header_bytes: bytes) -> tuple[str, str | None]:
    header_text = raw_header_bytes.decode("utf-8", errors="replace")
    field_name = ""
    part_filename: str | None = None
    for line in header_text.split("\r\n"):
        if ":" not in line:
            continue
        h_name, h_val = line.split(":", 1)
        if h_name.strip().casefold() != "content-disposition":
            continue
        name_match = re.search(r'\bname=(?:"([^"]*)"|([^\s;]+))', h_val, flags=re.IGNORECASE)
        if name_match:
            field_name = (name_match.group(1) if name_match.group(1) is not None else name_match.group(2) or "").strip()
        fn_star = re.search(r"\bfilename\*=UTF-8''([^\s;]+)", h_val, flags=re.IGNORECASE)
        if fn_star:
            part_filename = unquote(fn_star.group(1))
        else:
            fn_match = re.search(r'\bfilename=(?:"([^"]*)"|([^\s;]+))', h_val, flags=re.IGNORECASE)
            if fn_match:
                part_filename = fn_match.group(1) if fn_match.group(1) is not None else fn_match.group(2)
    return field_name, part_filename


def build_qgis_plugin_router(
    *,
    store: SQLiteStore,
    app_home: Path,
    upload_root: Path,
    hosted_data_root: Path | None,
    run_detection_fn: Callable[[DetectRequest], dict[str, Any]],
    refresh_detection_module_association: Callable[[str, str], Any] | None = None,
) -> APIRouter:
    """Register unified `/api/v1/plugin/*` endpoints for QGIS and external GIS plugins."""
    router = APIRouter(prefix="/api/v1/plugin", tags=["qgis-plugin"])
    plugin_upload_root = (upload_root / "plugin").resolve()
    plugin_upload_root.mkdir(parents=True, exist_ok=True)
    max_upload_bytes = max(
        1024 * 1024,
        int(os.getenv("SOLARPV_PLUGIN_MAX_UPLOAD_BYTES", str(_DEFAULT_MAX_UPLOAD_BYTES))),
    )

    def _prepare_target(raw_filename: str | None) -> tuple[str, str, str, Path, Path]:
        raw_ext = Path(unquote(str(raw_filename or ""))).suffix.lower()
        safe_name = _sanitize_filename(raw_filename)
        ext = Path(safe_name).suffix.lower()
        if raw_ext not in _ALLOWED_EXTENSIONS or ext not in _ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported file extension '{raw_ext or ext}'. Allowed: {', '.join(sorted(_ALLOWED_EXTENSIONS))}",
            )
        upload_id = uuid.uuid4().hex
        target_dir = resolve_within_root(
            plugin_upload_root,
            plugin_upload_root / upload_id,
            label="Plugin upload directory",
            must_exist=False,
        )
        target_dir.mkdir(parents=True, exist_ok=False)
        dest = resolve_within_root(
            target_dir,
            target_dir / safe_name,
            label="Plugin upload target",
            must_exist=False,
        )
        reject_linked_path_components(plugin_upload_root, dest, label="Plugin upload target")
        return upload_id, safe_name, ext, target_dir, dest

    def _write_ownership_marker(target_dir: Path) -> None:
        marker = target_dir / ".solarpv-plugin-upload"
        if is_link_or_reparse_point(marker):
            raise OSError("Plugin upload ownership marker is unsafe.")
        with marker.open("xb") as m_stream:
            m_stream.write(_PLUGIN_OWNERSHIP_MARKER)
            m_stream.flush()
            os.fsync(m_stream.fileno())

    @router.get("/manifest")
    def plugin_manifest() -> dict[str, Any]:
        """Return server capabilities, 41-class taxonomy, and unified plugin endpoints."""
        from ..config import canonical_class_entries, load_class_map

        class_map = load_class_map()
        return {
            "plugin_api_version": _PLUGIN_API_VERSION,
            "app_version": APP_VERSION,
            "client_adapter_isolated": True,
            "toggle_env": "SOLARPV_ENABLE_EXTERNAL_CLIENT_API",
            "taxonomy_profile": class_map.profile,
            "class_count": len(class_map.model_by_index),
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
                "save_all": "/api/v1/detect/{job_id}/save-all",
                "clear_all": "/api/v1/detect/{job_id}/clear-all",
                "open_manual_workspace": "/api/v1/detect/open-manual-workspace",
                "reflectance_map": "/api/v1/detect/{job_id}/reflectance-map",
                "import_missed_geojson": "/api/v1/detect/{job_id}/import-missed-geojson",
                "export_yolo_dataset": "/api/v1/detect/{job_id}/export-yolo-dataset",
                "export_vlm_sft_rag": "/api/v1/vlm/export-sft-rag",
            },
        }

    @router.post("/upload", status_code=201)
    async def plugin_upload_item(
        request: Request,
        filename: str | None = Query(default=None, max_length=512),
        kind: str = Query(default="auto", max_length=32),
    ) -> dict[str, Any]:
        """Stream an orthomosaic, thermal image, or ZIP bundle from QGIS without buffering in RAM."""
        raw_content_type = request.headers.get("content-type", "")
        media_type = raw_content_type.split(";", 1)[0].strip().casefold()
        requested_kind = kind
        upload_id = ""
        safe_name = ""
        ext = ""
        target_dir: Path | None = None
        dest: Path | None = None
        total_bytes = 0
        completed = False

        try:
            if media_type == "multipart/form-data":
                boundary = _extract_boundary(raw_content_type)
                dash_boundary = b"--" + boundary
                next_marker = b"\r\n" + dash_boundary
                keep_tail = len(next_marker) + 8
                buf = bytearray()
                stream_iter = request.stream().__aiter__()
                stream_eof = False

                async def _fill(min_bytes: int) -> None:
                    nonlocal stream_eof
                    while len(buf) < min_bytes and not stream_eof:
                        try:
                            chunk = await stream_iter.__anext__()
                        except StopAsyncIteration:
                            stream_eof = True
                            break
                        if chunk:
                            buf.extend(chunk)

                await _fill(len(dash_boundary) + 4)
                start_idx = buf.find(dash_boundary)
                if start_idx < 0 or start_idx > 1024:
                    raise HTTPException(status_code=400, detail="Malformed multipart/form-data preamble.")
                del buf[: start_idx + len(dash_boundary)]
                await _fill(2)
                if buf.startswith(b"--"):
                    raise HTTPException(status_code=400, detail="Multipart upload contains no file parts.")
                if buf.startswith(b"\r\n"):
                    del buf[:2]
                elif buf.startswith(b"\n"):
                    del buf[:1]

                while True:
                    while b"\r\n\r\n" not in buf and not stream_eof:
                        if len(buf) > _MAX_PART_HEADER_BYTES:
                            raise HTTPException(status_code=400, detail="Multipart header exceeds maximum size.")
                        await _fill(len(buf) + 4096)
                    hdr_end = buf.find(b"\r\n\r\n")
                    if hdr_end < 0:
                        raise HTTPException(status_code=400, detail="Truncated multipart part headers.")
                    field_name, part_filename = _parse_part_headers(bytes(buf[:hdr_end]))
                    del buf[: hdr_end + 4]

                    if part_filename is not None:
                        if dest is not None:
                            raise HTTPException(status_code=422, detail="Upload one file or ZIP archive per request.")
                        upload_id, safe_name, ext, target_dir, dest = _prepare_target(part_filename)
                        with dest.open("xb") as out:
                            while True:
                                marker_idx = buf.find(next_marker)
                                if marker_idx >= 0:
                                    total_bytes += marker_idx
                                    if total_bytes > max_upload_bytes:
                                        raise HTTPException(
                                            status_code=413,
                                            detail=f"Plugin upload exceeds limit ({max_upload_bytes} bytes).",
                                        )
                                    if marker_idx:
                                        out.write(buf[:marker_idx])
                                    del buf[: marker_idx + len(next_marker)]
                                    break
                                if stream_eof:
                                    raise HTTPException(status_code=400, detail="Truncated multipart file stream.")
                                if len(buf) > keep_tail:
                                    flush_len = len(buf) - keep_tail
                                    total_bytes += flush_len
                                    if total_bytes > max_upload_bytes:
                                        raise HTTPException(
                                            status_code=413,
                                            detail=f"Plugin upload exceeds limit ({max_upload_bytes} bytes).",
                                        )
                                    out.write(buf[:flush_len])
                                    del buf[:flush_len]
                                await _fill(len(buf) + _CHUNK_BYTES)
                            out.flush()
                            os.fsync(out.fileno())
                    else:
                        field_buf = bytearray()
                        while True:
                            marker_idx = buf.find(next_marker)
                            if marker_idx >= 0:
                                if len(field_buf) + marker_idx > _MAX_FIELD_BYTES:
                                    raise HTTPException(status_code=413, detail="Multipart form field is too large.")
                                field_buf.extend(buf[:marker_idx])
                                del buf[: marker_idx + len(next_marker)]
                                break
                            if stream_eof:
                                raise HTTPException(status_code=400, detail="Truncated multipart form field.")
                            if len(buf) > keep_tail:
                                flush_len = len(buf) - keep_tail
                                if len(field_buf) + flush_len > _MAX_FIELD_BYTES:
                                    raise HTTPException(status_code=413, detail="Multipart form field is too large.")
                                field_buf.extend(buf[:flush_len])
                                del buf[:flush_len]
                            await _fill(len(buf) + 4096)
                        if field_name == "kind":
                            val = field_buf.decode("utf-8", errors="replace").strip()
                            if val:
                                requested_kind = val

                    await _fill(2)
                    if buf.startswith(b"--"):
                        break
                    if buf.startswith(b"\r\n"):
                        del buf[:2]
                    elif buf.startswith(b"\n"):
                        del buf[:1]
                    else:
                        raise HTTPException(status_code=400, detail="Malformed multipart boundary trailer.")

                if dest is None or target_dir is None:
                    raise HTTPException(status_code=422, detail="Multipart upload did not include a file part.")
            else:
                supplied_name = (request.headers.get("x-filename") or filename or "").strip()
                if not supplied_name:
                    raise HTTPException(
                        status_code=422,
                        detail="Provide a multipart file part or set the X-Filename header / filename query parameter.",
                    )
                upload_id, safe_name, ext, target_dir, dest = _prepare_target(supplied_name)
                with dest.open("xb") as out:
                    async for chunk in request.stream():
                        if not chunk:
                            continue
                        total_bytes += len(chunk)
                        if total_bytes > max_upload_bytes:
                            raise HTTPException(
                                status_code=413,
                                detail=f"Plugin upload exceeds limit ({max_upload_bytes} bytes).",
                            )
                        out.write(chunk)
                    out.flush()
                    os.fsync(out.fileno())

            if total_bytes == 0:
                raise HTTPException(status_code=400, detail="Uploaded plugin file is empty.")
            _write_ownership_marker(target_dir)
            completed = True
            return {
                "upload_id": upload_id,
                "filename": safe_name,
                "kind": _classify_upload(ext, requested_kind),
                "path": str(dest),
                "size_bytes": total_bytes,
            }
        except ClientDisconnect as exc:
            raise HTTPException(status_code=400, detail="Plugin upload disconnected before completion.") from exc
        except HTTPException:
            raise
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Failed to store plugin upload: {exc}") from exc
        finally:
            if not completed and target_dir is not None:
                shutil.rmtree(target_dir, ignore_errors=True)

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
                if not isinstance(asset, dict) or asset.get("detail_only"):
                    continue
                det_cnt = asset.get("detection_count")
                if det_cnt is None:
                    det_cnt = len(asset.get("detections") or [])
                assets_summary.append({
                    "asset_index": idx,
                    "asset_id": asset.get("asset_id"),
                    "asset_name": asset.get("asset_name"),
                    "coordinate_space": asset.get("coordinate_space"),
                    "detection_count": int(det_cnt or 0),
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
            "reflectance_map_path": result.get("reflectance_map_path") or (job.get("request") or {}).get("reflectance_map_path"),
            "geojson_url": f"/api/v1/plugin/jobs/{job_id}/geojson" if job.get("status") == "completed" else None,
            "kml_url": f"/api/v1/plugin/jobs/{job_id}/kml" if job.get("status") == "completed" else None,
            "image_zip_url": f"/api/v1/plugin/jobs/{job_id}/image-zip" if job.get("status") == "completed" else None,
            "yolo_dataset_zip_url": f"/api/v1/detect/{job_id}/export-yolo-dataset" if job.get("status") == "completed" else None,
            "reflectance_map_url": f"/api/v1/detect/{job_id}/reflectance-map" if job.get("status") == "completed" else None,
            "clear_all_url": f"/api/v1/detect/{job_id}/clear-all" if job.get("status") == "completed" else None,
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
        accepted_statuses = {"confirmed", "approved"} if status_filter in {"confirmed", "approved"} else {status_filter}
        run_id_str = str(job.get("run_id") or "")
        db_rows = (
            store.list_detections(run_id_str, include_retired=False, include_excluded=True)
            if run_id_str else []
        )
        db_by_id = {str(item.get("id")): item for item in db_rows if item.get("id")}
        def _norm_plugin_asset_path(raw_val: Any) -> str:
            txt = str(raw_val or "").strip()
            if not txt:
                return ""
            try:
                return os.path.normcase(str(Path(txt).expanduser().resolve(strict=False)))
            except (OSError, RuntimeError, ValueError):
                return os.path.normcase(os.path.abspath(txt))

        geo_assets = [
            a for a in (job["result"].get("assets") or [])
            if isinstance(a, dict) and not a.get("detail_only") and a.get("coordinate_space") == "georeferenced"
        ]
        export_assets: list[dict[str, Any]] = []
        for asset in geo_assets:
            asset_path_norm = _norm_plugin_asset_path(asset.get("asset_path"))
            seen_det_ids: set[str] = set()
            merged_dets: list[dict[str, Any]] = []
            for det in asset.get("detections") or []:
                det_copy = dict(det)
                det_id = str(det_copy.get("id") or "")
                if det_id:
                    seen_det_ids.add(det_id)
                persisted = db_by_id.get(det_id)
                if persisted:
                    det_copy["excluded"] = bool(persisted.get("excluded", False))
                    det_copy["review_status"] = persisted.get("review_status") or det_copy.get("review_status") or "needs_review"
                    det_copy["notes"] = persisted.get("notes") or det_copy.get("notes") or ""
                    if persisted.get("model_index") is not None:
                        det_copy["class_index"] = int(persisted["model_index"])
                    p_geom = persisted.get("geometry") if isinstance(persisted.get("geometry"), dict) else {}
                    p_poly = p_geom.get("polygon") or persisted.get("polygon")
                    if isinstance(p_poly, list) and len(p_poly) >= 3:
                        det_copy["polygon"] = p_poly
                merged_dets.append(det_copy)
            for db_id, persisted in db_by_id.items():
                if db_id in seen_det_ids:
                    continue
                p_norm = _norm_plugin_asset_path(persisted.get("asset_path"))
                if (asset_path_norm and p_norm == asset_path_norm) or (len(geo_assets) == 1 and not p_norm):
                    p_geom = persisted.get("geometry") if isinstance(persisted.get("geometry"), dict) else {}
                    p_poly = p_geom.get("polygon") or persisted.get("polygon")
                    if isinstance(p_poly, list) and len(p_poly) >= 3:
                        merged_dets.append({
                            **persisted,
                            "class_index": int(persisted.get("model_index", persisted.get("class_index", 0))),
                            "polygon": p_poly,
                        })
            filtered_dets = []
            for det in merged_dets:
                if det.get("excluded"):
                    continue
                det_status = str(det.get("review_status") or "needs_review").lower()
                if status_filter != "all" and det_status not in accepted_statuses:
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

    @router.get("/jobs/{job_id}/kml")
    def plugin_export_kml(
        job_id: str,
        review_status: str = Query(default="all", description="Filter: all, approved, confirmed, needs_review, rejected"),
    ) -> Any:
        """Send georeferenced OBB detections as an OGC KML 2.2 document in WGS84 (`EPSG:4326`)."""
        from fastapi.responses import Response
        from ..config import load_class_map
        from ..export import ExportError, build_inference_kml

        geo_resp = plugin_export_geojson(job_id, review_status=review_status)
        fc_data = json.loads(geo_resp.body.decode("utf-8")) if hasattr(geo_resp, "body") else geo_resp
        job = store.get_job(job_id) or {}
        result = job.get("result") if isinstance(job.get("result"), dict) else {}
        geo_assets = [
            a for a in (result.get("assets") or [])
            if isinstance(a, dict) and not a.get("detail_only") and a.get("coordinate_space") == "georeferenced"
        ]
        if not geo_assets or not (fc_data.get("features") if isinstance(fc_data, dict) else None):
            empty_kml = '<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>Empty</name></Document></kml>\n'
            return Response(content=empty_kml, media_type="application/vnd.google-earth.kml+xml")
        run_id_str = str(job.get("run_id") or "")
        db_by_id = {
            str(item.get("id")): item
            for item in (store.list_detections(run_id_str, include_retired=False, include_excluded=True) if run_id_str else [])
            if item.get("id")
        }
        status_filter = str(review_status or "all").strip().lower()
        accepted = {"confirmed", "approved"} if status_filter in {"confirmed", "approved"} else {status_filter}
        export_assets = []
        for asset in geo_assets:
            dets = []
            seen: set[str] = set()
            for det in (asset.get("detections") or []):
                dc = dict(det)
                did = str(dc.get("id") or "")
                if did:
                    seen.add(did)
                p = db_by_id.get(did)
                if p:
                    dc["excluded"] = bool(p.get("excluded", False))
                    dc["review_status"] = p.get("review_status") or dc.get("review_status") or "needs_review"
                    if p.get("model_index") is not None:
                        dc["class_index"] = int(p["model_index"])
                    pg = p.get("geometry") if isinstance(p.get("geometry"), dict) else {}
                    pp = pg.get("polygon") or p.get("polygon")
                    if isinstance(pp, list) and len(pp) >= 3:
                        dc["polygon"] = pp
                if not dc.get("excluded") and (status_filter == "all" or str(dc.get("review_status") or "needs_review").lower() in accepted):
                    dets.append(dc)
            for did, p in db_by_id.items():
                if did in seen or p.get("excluded"):
                    continue
                st = str(p.get("review_status") or "needs_review").lower()
                if status_filter != "all" and st not in accepted:
                    continue
                pg = p.get("geometry") if isinstance(p.get("geometry"), dict) else {}
                pp = pg.get("polygon") or p.get("polygon")
                if isinstance(pp, list) and len(pp) >= 3:
                    dets.append({**p, "class_index": int(p.get("model_index", p.get("class_index", 0))), "polygon": pp})
            export_assets.append({**asset, "detections": dets})
        try:
            kml_xml = build_inference_kml(export_assets, class_map=load_class_map(), document_name=f"SolarPV {job_id[:12]}")
        except ExportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return Response(content=kml_xml, media_type="application/vnd.google-earth.kml+xml")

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
        if not is_regular_nonsymlink_file(export_path) or export_path.suffix.lower() != ".zip":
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
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/qgis_plugin.py:629", exc_info=True)
                continue
        if resolved is None:
            if hosted_data_root is not None:
                raise HTTPException(status_code=403, detail="Asset image is outside permitted hosted directories.")
            if is_link_or_reparse_point(candidate) or not is_regular_nonsymlink_file(candidate):
                raise HTTPException(status_code=404, detail="Asset file not found on disk.")
            resolved = candidate.resolve(strict=True)
        if resolved.suffix.lower() not in {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp", ".webp"}:
            raise HTTPException(status_code=403, detail="Only supported raster/image asset files may be downloaded.")
        return FileResponse(
            path=resolved,
            filename=resolved.name,
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    @router.post("/detections/{detection_id}/review")
    def plugin_review_detection(detection_id: str, request: PluginReviewRequest) -> dict[str, Any]:
        """Receive approval, rejection, exclusion, or undo actions from QGIS."""
        action = str(request.action or "").strip().lower()
        notes = str(request.notes or "")
        def _sync_plugin_feedback(ctx_doc: dict[str, Any] | None, *, target_status: str | None, is_excluded: bool) -> None:
            if not ctx_doc or not ctx_doc.get("project_id") or not ctx_doc.get("job_id"):
                return
            jid_s = str(ctx_doc["job_id"])
            pid_s = str(ctx_doc["project_id"])
            tp_dir = app_home / "reviewed_confirmed_positives" / pid_s
            if is_excluded or target_status == "rejected":
                try:
                    from ..annotation import remove_confirmed_positive_feedback_for_detection
                    remove_confirmed_positive_feedback_for_detection(
                        tp_dir, job_id=jid_s, detection_id=detection_id, asset_path=ctx_doc.get("asset_path"),
                    )
                except Exception:
                    logging.getLogger(__name__).debug("Plugin TP feedback cleanup skipped", exc_info=True)
                try:
                    from ..negative_samples import sync_reviewer_hard_negative_crop
                    sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=jid_s, detection_id=detection_id)
                except Exception:
                    logging.getLogger(__name__).debug("Plugin hard-negative sync skipped", exc_info=True)
            else:
                try:
                    from ..negative_samples import remove_reviewer_hard_negative_crop
                    remove_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=jid_s, detection_id=detection_id)
                except Exception:
                    logging.getLogger(__name__).debug("Plugin hard-negative cleanup skipped", exc_info=True)
                if target_status == "confirmed":
                    try:
                        from ..annotation import sync_confirmed_positive_feedback_for_detection
                        sync_confirmed_positive_feedback_for_detection(
                            store=store, app_home=app_home, job_id=jid_s, detection_id=detection_id,
                        )
                    except Exception:
                        logging.getLogger(__name__).debug("Plugin TP feedback export skipped", exc_info=True)
                else:
                    try:
                        from ..annotation import remove_confirmed_positive_feedback_for_detection
                        remove_confirmed_positive_feedback_for_detection(
                            tp_dir, job_id=jid_s, detection_id=detection_id, asset_path=ctx_doc.get("asset_path"),
                        )
                    except Exception:
                        logging.getLogger(__name__).debug("Plugin TP feedback clear skipped", exc_info=True)

        try:
            if action in {"approve", "approved", "confirm", "confirmed"}:
                ctx = store.get_detection_inference_context(detection_id)
                res = store.review_detection(detection_id, {"status": "confirmed", "notes": notes})
                _sync_plugin_feedback(ctx, target_status="confirmed", is_excluded=bool(res.get("excluded")))
                return res
            if action in {"reject", "rejected"}:
                ctx = store.get_detection_inference_context(detection_id)
                res = store.review_detection(detection_id, {"status": "rejected", "notes": notes})
                _sync_plugin_feedback(ctx, target_status="rejected", is_excluded=bool(res.get("excluded")))
                return res
            if action in {"needs_review", "unclassified"}:
                ctx = store.get_detection_inference_context(detection_id)
                res = store.review_detection(detection_id, {"status": action, "notes": notes})
                _sync_plugin_feedback(ctx, target_status=action, is_excluded=bool(res.get("excluded")))
                return res
            if action == "exclude":
                ctx = store.get_detection_inference_context(detection_id)
                res = store.set_detection_excluded(detection_id, True)
                _sync_plugin_feedback(ctx, target_status=str(res.get("review_status") or ""), is_excluded=True)
                return res
            if action == "undo":
                context = store.get_detection_inference_context(detection_id)
                result = store.undo_last_detection_action(detection_id)
                restored = result.get("restored") or {}
                if restored.get("class_index") is not None:
                    from ..config import inference_display_name, load_class_map

                    entry = load_class_map().model_by_index.get(int(restored["class_index"]))
                    if entry:
                        restored["class_name"] = entry["name"]
                        restored["class_display_name"] = inference_display_name(entry)
                        result["restored"] = restored
                _sync_plugin_feedback(
                    context,
                    target_status=str(restored.get("review_status") or ""),
                    is_excluded=bool(restored.get("excluded")),
                )
                if context and callable(refresh_detection_module_association):
                    association = refresh_detection_module_association(context["job_id"], detection_id)
                    if association is not None:
                        result["module_id"] = association.get("module_id")
                        result["module_association"] = association
                return result
        except StoreError as exc:
            status_code = 404 if str(exc).startswith("Unknown detection") else 422
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported plugin review action '{action}'. Use approve, confirmed, reject, needs_review, exclude, or undo.",
        )

    return router
