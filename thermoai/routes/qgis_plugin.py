"""Optional, isolated external GIS client adapter router.

SolarPV operates as an independent standalone/hosted application. External GIS clients
(such as QGIS or third-party REST clients) consume this optional adapter boundary and
can be disabled cleanly via ``SOLARPV_ENABLE_EXTERNAL_CLIENT_API=0`` without affecting
any core SolarPV detection, review, training, or export workflow.
"""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty

import json
import logging
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote

from pydantic import BaseModel, Field

try:
    from fastapi import APIRouter, HTTPException, Query, Request
    from fastapi.responses import FileResponse, JSONResponse
    from starlette.requests import ClientDisconnect
except ImportError:  # pragma: no cover - headless test fallback
    from ._headless import HeadlessAPIRouter as APIRouter, HeadlessHTTPException as HTTPException, headless_param as Query  # type: ignore[assignment,misc]
    Request = Any  # type: ignore[misc,assignment]
    FileResponse = Any  # type: ignore[misc,assignment]

    class ClientDisconnect(Exception):  # type: ignore[no-redef]
        """Headless Starlette ClientDisconnect fallback."""

    class JSONResponse:  # type: ignore[no-redef]
        """Minimal JSONResponse fallback exposing ``body`` for headless quality-report callers."""

        def __init__(self, content: Any = None, status_code: int = 200, **_kw: Any) -> None:
            self.status_code = status_code
            self.body = json.dumps(content, ensure_ascii=False).encode("utf-8")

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

class PluginDetectRequest(DetectRequest):
    """QGIS / SenseHawk paired-resource detection contract extending ``DetectRequest`` backward-compatibly."""

    client: str | None = Field(default=None, max_length=64)
    client_version: str | None = Field(default=None, max_length=64)
    project_uid: str | None = Field(default=None, max_length=128)
    organization_uid: str | None = Field(default=None, max_length=128)
    scan_id: str | None = Field(default=None, max_length=128)
    site_id: str | None = Field(default=None, max_length=128)
    ortho: str | None = Field(default=None, max_length=4096)
    orthomosaic: str | None = Field(default=None, max_length=4096)
    compressedImages: str | None = Field(default=None, max_length=4096)
    images_zip: str | None = Field(default=None, max_length=4096)
    calibratedParameters: str | dict[str, Any] | None = None
    externalCalibratedParameters: str | dict[str, Any] | None = None
    idempotency_key: str | None = Field(default=None, max_length=256)
    require_paired_inputs: bool | None = None


def _plugin_remote_allowed_hosts() -> tuple[str, ...] | None:
    raw = str(os.getenv("HELIORISE_PLUGIN_REMOTE_ALLOWED_HOSTS") or "").strip()
    if not raw:
        return None
    hosts = tuple(part.strip().lower() for part in raw.split(",") if part.strip())
    return hosts or None


# Share redacted transfer metrics with the verified chunked upload route.
import time
from ..transfer_monitor import (
    transfer_events as _plugin_transfer_events,
    transfer_lock as _plugin_transfer_lock,
    record_transfer as _record_plugin_transfer,
)

def _download_plugin_remote_https_source(url: str, *, label: str, dest_root: Path) -> str:
    """Download a signed mission asset and expose redacted timing for operator diagnostics."""
    started = time.monotonic()
    transfer_id = uuid.uuid4().hex[:12]
    _record_plugin_transfer({"id": transfer_id, "source": label, "status": "received"})
    try:
        path, cached = _download_plugin_remote_https_source_impl(url, label=label, dest_root=dest_root)
        elapsed = max(0.001, time.monotonic() - started)
        size = Path(path).stat().st_size
        _record_plugin_transfer({"id": transfer_id, "source": label, "status": "completed", "cached": cached,
                                 "bytes": size, "seconds": round(elapsed, 3),
                                 "network_mib_per_second": None if cached else round(size / elapsed / 1048576, 2)})
        return path
    except Exception as exc:
        _record_plugin_transfer({"id": transfer_id, "source": label, "status": "failed",
                                 "seconds": round(time.monotonic() - started, 3),
                                 "error_type": type(exc).__name__, "http_status": getattr(exc, "status_code", None)})
        raise

def _download_plugin_remote_https_source_impl(url: str, *, label: str, dest_root: Path) -> tuple[str, bool]:
    """Safely download (or reuse cached) HTTPS presigned mission asset inside plugin_remote uploads."""
    import hashlib
    from urllib.parse import urlsplit
    from ..core.http_client import download_https_binary_atomic, validate_external_https_url

    clean_url = str(url or "").strip()
    # Validate even a cache hit so an invalid URL cannot bypass host/DNS policy.
    try:
        clean_url = validate_external_https_url(clean_url, allowed_hosts=_plugin_remote_allowed_hosts(), resolve_dns=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Rejected remote {label} URL: invalid or disallowed HTTPS source.") from exc
    parts = urlsplit(clean_url)
    redacted = f"{parts.scheme}://{parts.netloc}{parts.path}" if parts.netloc else "<invalid-url>"
    remote_dir = dest_root / "uploads" / "plugin_remote"
    try:
        reject_linked_path_components(dest_root, remote_dir, label=f"Plugin {label}")
    except PathBoundaryError as exc:
        raise HTTPException(status_code=403, detail=f"Unsafe remote {label} directory.") from exc
    remote_dir.mkdir(parents=True, exist_ok=True)

    raw_name = _sanitize_filename(Path(unquote(parts.path)).name if parts.path else "")
    default_ext = ".tif" if label == "orthomosaic" else ".zip"
    if Path(raw_name).suffix.lower() not in {".tif", ".tiff", ".btf", ".zip"}:
        raw_name = ("mission_ortho" if label == "orthomosaic" else "mission_images") + default_ext

    # Cache key strips transient presigned query strings so the same mission asset
    # is downloaded once and reused across repeat detections.
    canonical = f"{parts.scheme.lower()}://{parts.netloc.lower()}{parts.path}"
    cache_key = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]
    dest = remote_dir / f"{cache_key}_{raw_name}"

    def _valid_cached(path: Path) -> bool:
        try:
            if is_link_or_reparse_point(path) or not path.is_file() or path.stat().st_size <= 0:
                return False
            with path.open("rb") as fp:
                magic = fp.read(4)
            if label == "orthomosaic":
                return magic in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+") or magic[:2] == b"PK"
            return magic[:2] == b"PK"
        except OSError:
            return False

    for candidate in (dest, dest.with_suffix(".zip") if label == "orthomosaic" else dest):
        if _valid_cached(candidate):
            try:
                os.utime(candidate, None)
            except OSError:
                logging.getLogger(__name__).debug("Could not refresh cached file timestamp", exc_info=True)
            logging.getLogger(__name__).info("Reusing cached remote %s (%s)", label, candidate.name)
            return str(candidate), True

    try:
        max_bytes = max(1024 * 1024, int(os.getenv("HELIORISE_PLUGIN_REMOTE_MAX_BYTES", str(_DEFAULT_MAX_UPLOAD_BYTES))))
    except ValueError:
        max_bytes = _DEFAULT_MAX_UPLOAD_BYTES

    try:
        downloaded = download_https_binary_atomic(
            clean_url,
            dest,
            allowed_hosts=_plugin_remote_allowed_hosts(),
            timeout_seconds=600.0,
            max_bytes=max_bytes,
            resolve_dns=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Rejected remote {label} URL ({redacted}): {exc}") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=f"Unsafe remote {label} target.") from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not download remote {label} from {redacted}: {type(exc).__name__}",
        ) from exc

    if not downloaded.exists() or downloaded.stat().st_size == 0:
        downloaded.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"Downloaded remote {label} file is empty.")
    with downloaded.open("rb") as fp:
        magic = fp.read(4)
    if label == "orthomosaic":
        if magic not in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
            if magic[:2] == b"PK":
                renamed = downloaded.with_suffix(".zip")
                downloaded.rename(renamed)
                downloaded = renamed
            else:
                downloaded.unlink(missing_ok=True)
                raise HTTPException(status_code=422, detail="Remote orthomosaic is not a TIFF or ZIP.")
    elif magic[:2] != b"PK":
        downloaded.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="Remote images archive is not a ZIP.")
    return str(downloaded), False


def _resolve_and_validate_qgis_detect_request(
    request: PluginDetectRequest,
    *,
    app_home: Path,
    store: SQLiteStore,
    allowed_root: Path | None,
    principal: Any = None,
) -> tuple[DetectRequest, dict[str, Any], dict[str, Any] | None]:
    """Normalize paired SenseHawk/QGIS inputs, enforce strict pair presence when requested, and check idempotency."""
    import hashlib as _hashlib
    from ..core.filesystem import atomic_write_json

    used_paired_aliases = any(
        bool(getattr(request, k, None))
        for k in ("ortho", "orthomosaic", "compressedImages", "images_zip", "calibratedParameters", "externalCalibratedParameters")
    )
    eff_ortho = str(request.asset_path or request.ortho or request.orthomosaic or "").strip() or None
    eff_raw = str(request.raw_folder_path or request.compressedImages or request.images_zip or "").strip() or None

    must_pair = bool(request.require_paired_inputs) or (
        used_paired_aliases and "mode" not in getattr(request, "model_fields_set", set())
    )
    if must_pair and (not eff_ortho or not eff_raw):
        missing_parts = []
        if not eff_ortho:
            missing_parts.append("ortho (orthomosaic)")
        if not eff_raw:
            missing_parts.append("compressedImages (Images ZIP)")
        raise HTTPException(
            status_code=422,
            detail=(
                f"Paired QGIS/SenseHawk thermal detection is missing required resource(s): {', '.join(missing_parts)}. "
                "Refusing silent orthomosaic-only fallback."
            ),
        )

    # Paired HTTPS assets are independent: fetch concurrently instead of waiting
    # for the entire orthomosaic before starting the raw-image archive.
    sources = (("orthomosaic", eff_ortho), ("images_zip", eff_raw))
    remote_sources = [(label, url) for label, url in sources if url and url.lower().startswith("https://")]
    remote_results = {}
    if len(remote_sources) == 2:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {label: pool.submit(_download_plugin_remote_https_source, url, label=label,
                                          dest_root=(allowed_root or app_home)) for label, url in remote_sources}
            remote_results = {label: future.result() for label, future in futures.items()}
    elif remote_sources:
        label, url = remote_sources[0]
        remote_results[label] = _download_plugin_remote_https_source(url, label=label, dest_root=(allowed_root or app_home))
    for label_res, val_res in sources:
        if not val_res:
            continue
        if label_res in remote_results:
            if label_res == "orthomosaic":
                eff_ortho = remote_results[label_res]
            else:
                eff_raw = remote_results[label_res]
            continue
        from ..object_storage import ObjectStorageError, parse_object_uri
        from ..auth import tenant_allows_storage_uri
        try:
            location = parse_object_uri(val_res)
        except ObjectStorageError as exc:
            raise HTTPException(status_code=422, detail=f"Unsupported {label_res} source.") from exc
        permitted, reason = tenant_allows_storage_uri(principal, location, store=store)
        if not permitted:
            raise HTTPException(status_code=403, detail=reason or "Source access denied.")
        if location.is_remote:
            continue
        cand_p = Path(location.key).expanduser()
        if allowed_root is not None:
            try:
                reject_linked_path_components(allowed_root, cand_p, label=f"Plugin {label_res}")
                cand_p = resolve_within_root(allowed_root, cand_p, label=f"Plugin {label_res}", must_exist=False)
            except PathBoundaryError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        if must_pair:
            if is_link_or_reparse_point(cand_p) or not cand_p.exists():
                raise HTTPException(status_code=422, detail=f"Paired {label_res} resource does not exist or is unsafe: {cand_p.name}")
            if cand_p.is_file() and cand_p.stat().st_size == 0:
                raise HTTPException(status_code=422, detail=f"Paired {label_res} file is empty: {cand_p.name}")

    eff_cal_path = str(request.calibration_path or "").strip() or None
    cal_attached = bool(eff_cal_path)
    cal_inline_payload: dict[str, Any] = {}
    for cal_key in ("calibratedParameters", "externalCalibratedParameters"):
        cal_val = getattr(request, cal_key, None)
        if isinstance(cal_val, str) and cal_val.strip():
            cal_attached = True
            if not eff_cal_path:
                eff_cal_path = cal_val.strip()
        elif isinstance(cal_val, dict) and cal_val:
            cal_attached = True
            cal_inline_payload[cal_key] = cal_val

    if cal_inline_payload and not eff_cal_path:
        cal_dir = (allowed_root or app_home) / "uploads" / "plugin_calibration"
        cal_bytes = json.dumps(cal_inline_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(cal_bytes) > 16 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Inline calibration exceeds 16 MiB.")
        try:
            reject_linked_path_components(allowed_root or app_home, cal_dir, label="Plugin calibration")
        except PathBoundaryError as exc:
            raise HTTPException(status_code=403, detail="Unsafe calibration directory.") from exc
        cal_dir.mkdir(parents=True, exist_ok=True)
        cal_hash = _hashlib.sha256(cal_bytes).hexdigest()[:16]
        # Preserve actual Pix4D pose files under names the registration loader recognizes.
        text_payloads = {
            key: value["file_text"] for key, value in cal_inline_payload.items()
            if isinstance(value.get("file_text"), str) and value["file_text"].strip()
        }
        if text_payloads:
            from ..core.filesystem import atomic_write_text
            cal_folder = cal_dir / f"sensehawk_calibration_{cal_hash}"
            try:
                reject_linked_path_components(allowed_root or app_home, cal_folder, label="Plugin calibration")
            except PathBoundaryError as exc:
                raise HTTPException(status_code=403, detail="Unsafe calibration directory.") from exc
            cal_folder.mkdir(parents=True, exist_ok=True)
            names = {
                "calibratedParameters": "calibrated_camera_parameters.txt",
                "externalCalibratedParameters": "calibrated_external_camera_parameters.txt",
            }
            for key, contents in text_payloads.items():
                target = cal_folder / names[key]
                atomic_write_text(target, contents)
            atomic_write_json(cal_folder / "calibration_metadata.json", cal_inline_payload, indent=2, ensure_ascii=False)
            eff_cal_path = str(cal_folder)
        else:
            cal_file = cal_dir / f"sensehawk_calibration_{cal_hash}.json"
            if not cal_file.exists():
                atomic_write_json(cal_file, cal_inline_payload, indent=2, ensure_ascii=False)
            eff_cal_path = str(cal_file)

    if eff_cal_path:
        from ..object_storage import ObjectStorageError, parse_object_uri
        from ..auth import tenant_allows_storage_uri
        try:
            cal_location = parse_object_uri(eff_cal_path)
        except ObjectStorageError as exc:
            raise HTTPException(status_code=422, detail="Calibration must be an uploaded file or supported object-storage URI.") from exc
        ok, reason = tenant_allows_storage_uri(principal, cal_location, store=store)
        if not ok:
            raise HTTPException(status_code=403, detail=reason or "Calibration access denied.")
        if not cal_location.is_remote and allowed_root is not None:
            try:
                reject_linked_path_components(allowed_root, Path(cal_location.key), label="Plugin calibration")
                eff_cal_path = str(resolve_within_root(allowed_root, Path(cal_location.key), label="Plugin calibration", must_exist=True))
            except PathBoundaryError as exc:
                raise HTTPException(status_code=403, detail="Calibration is outside the permitted hosted directories.") from exc

    eff_mode = str(request.mode or "orthomosaic_only")
    if eff_ortho and eff_raw and (
        must_pair or ("mode" not in getattr(request, "model_fields_set", set()) and used_paired_aliases)
    ):
        if eff_mode == "orthomosaic_only":
            eff_mode = "orthomosaic_with_raw_fallback"

    idem_key = str(request.idempotency_key or "").strip() or None
    # Never return another authenticated operator's job; project/scan scope is part of reuse.
    owner_scope = None
    if principal is not None:
        scope_bytes = json.dumps([str(getattr(principal, "tenant_id", "")), str(getattr(principal, "subject", ""))]).encode()
        owner_scope = _hashlib.sha256(scope_bytes).hexdigest()
    def normalized(value):
        return str(value or "").strip() or None
    mission_scope = {key: normalized(getattr(request,key,None)) for key in
                     ("project_uid","organization_uid","scan_id","site_id")}
    if idem_key and hasattr(store, "list_jobs"):
        proj = store.ensure_default_project() or {}
        pid = str(proj.get("id") or "default")
        for existing in store.list_jobs(pid, limit=100):
            if str(existing.get("kind") or "") != "inference" or str(existing.get("status") or "") not in {"queued","running","completed"}:
                continue
            ex_full = store.get_job(str(existing["id"])) if "request" not in existing else existing
            ex_ctx = ((ex_full or {}).get("request") or {}).get("sensehawk_context")
            if (isinstance(ex_ctx, dict) and ex_ctx.get("idempotency_key") == idem_key
                    and ex_ctx.get("owner_scope") == owner_scope
                    and all(normalized(ex_ctx.get(key)) == value for key,value in mission_scope.items())):
                return request, ex_ctx, {"job_id":str(existing["id"]), "run_id":(ex_full or existing).get("run_id"),
                                         "status":str(existing.get("status")), "reused_idempotent":True}

    sh_ctx: dict[str, Any] = {
        "client": str(request.client or "qgis").strip()[:64],
        "client_version": str(request.client_version or "").strip()[:64] or None,
        "project_uid": str(request.project_uid or "").strip()[:128] or None,
        "organization_uid": str(request.organization_uid or "").strip()[:128] or None,
        "scan_id": str(request.scan_id or "").strip()[:128] or None,
        "site_id": str(request.site_id or "").strip()[:128] or None,
        "idempotency_key": idem_key,
        "owner_scope": owner_scope,
        "paired_inputs": bool(eff_ortho and eff_raw),
        "calibration_attached": cal_attached,
        "calibration_status": "attached" if cal_attached else "not_provided",
    }

    base_payload = {k: getattr(request, k) for k in DetectRequest.model_fields}
    base_payload["mode"] = eff_mode
    base_payload["asset_path"] = eff_ortho
    base_payload["raw_folder_path"] = eff_raw
    base_payload["calibration_path"] = eff_cal_path
    return DetectRequest(**base_payload), sh_ctx, None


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

class PluginBulkReviewRequest(BaseModel):
    """Batch review handback from QGIS to confirm, reject, or exclude multiple detections atomically."""

    detection_ids: list[str] = Field(..., min_length=1, max_length=10000)
    action: str = Field(..., min_length=1, max_length=32)
    notes: str = Field(default="", max_length=2000)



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

    @router.get("/transfer-status")
    def plugin_transfer_status() -> dict[str, Any]:
        """Redacted current-process telemetry for direct GIS mission downloads."""
        with _plugin_transfer_lock:
            events = list(_plugin_transfer_events)
        return {"events": events, "direct_https_sources": True,
                "target_seconds": 60, "note": "Network speed and source file size determine transfer time."}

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
                "chunked_upload": "/api/v1/uploads/chunked",
                "review_page": "/api/v1/runs/{run_id}/detections/page",
                "vlm_chat": "/api/v1/vlm/chat",
                "job_image_zip": "/api/v1/plugin/jobs/{job_id}/image-zip",
                "asset_image": "/api/v1/plugin/jobs/{job_id}/assets/{asset_index}/image",
                "detection_crop": "/api/v1/detect/{job_id}/detections/{detection_id}/crop",
                "detection_review": "/api/v1/plugin/detections/{detection_id}/review",
                "save_all": "/api/v1/detect/{job_id}/save-all",
                "clear_all": "/api/v1/detect/{job_id}/clear-all",
                "open_manual_workspace": "/api/v1/detect/open-manual-workspace",
                "reflectance_map": "/api/v1/detect/{job_id}/reflectance-map",
                "import_missed_geojson": "/api/v1/detect/{job_id}/import-missed-geojson",
                "job_kml": "/api/v1/plugin/jobs/{job_id}/kml",
                "job_quality_report": "/api/v1/plugin/jobs/{job_id}/quality-report",
                "job_review_batch": "/api/v1/plugin/jobs/{job_id}/review-batch",
                "issue_raw_image": "/api/v1/detect/{job_id}/detections/{detection_id}/issue-raw-image/{slot}",
                "reconcile_previous_scan": "/api/v1/detect/{job_id}/reconcile-previous-scan",
                "batch_feedback": "/api/v1/detect/batch-feedback",
                "export_yolo_dataset": "/api/v1/detect/{job_id}/export-yolo-dataset",
                "export_vlm_sft_rag": "/api/v1/vlm/export-sft-rag",
            },
            "capabilities": {
                "geojson_quality_engine": True,
                "option2_gps_nearest_markers": True,
                "max_raw_image_markers": 4,
                "geojson_formats": ["heliorise", "sensehawk"],
                "sensehawk_paired_handoff": True,
                "direct_https_sources": True,
                "idempotent_submission": True,
                "vlm_macro_scanner": True,
                "calibrated_confidence": True,
                "bulk_review_handback": True,
                "multiscan_reconciliation_modes": ["conservative_retain", "annotate_only", "verified_only_retain"],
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
    def plugin_start_detect(request: PluginDetectRequest, http_request: Request) -> dict[str, Any]:
        """Start an inference job from QGIS (supports standard DetectRequest and paired SenseHawk ortho + compressedImages)."""
        base_req, sh_ctx, reused = _resolve_and_validate_qgis_detect_request(
            request, app_home=app_home, store=store, allowed_root=hosted_data_root,
            principal=getattr(getattr(http_request, "state", None), "principal", None),
        )
        if reused is not None:
            return reused
        out = run_detection_fn(base_req)
        jid = str((out or {}).get("job_id") or "").strip()
        if jid and any(sh_ctx.get(k) for k in ("project_uid", "organization_uid", "scan_id", "site_id", "idempotency_key", "paired_inputs", "calibration_attached")):
            try:
                j_cur = store.get_job(jid)
                if isinstance(j_cur, dict):
                    req_doc = dict(j_cur.get("request") or {})
                    req_doc["sensehawk_context"] = sh_ctx
                    with store.transaction() as conn:
                        conn.execute("UPDATE jobs SET request_json=? WHERE id=?", (json.dumps(req_doc, ensure_ascii=False), jid))
            except Exception:
                logging.getLogger(__name__).debug("SenseHawk context stamp skipped for %s", jid, exc_info=True)
        return {**(out if isinstance(out, dict) else {}), "sensehawk_context": sh_ctx}

    @router.get("/jobs/{job_id}")
    def plugin_job_status(job_id: str) -> dict[str, Any]:
        """Return job progress and direct download URLs for QGIS when completed."""
        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        result = dict_or_empty(job.get("result"))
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
            "quality_report_url": f"/api/v1/plugin/jobs/{job_id}/quality-report" if job.get("status") == "completed" else None,
            "review_batch_url": f"/api/v1/plugin/jobs/{job_id}/review-batch" if job.get("status") == "completed" else None,
            "issue_raw_image_url_template": f"/api/v1/detect/{job_id}/detections/{{detection_id}}/issue-raw-image/{{slot}}" if job.get("status") == "completed" else None,
            "reconcile_previous_url": f"/api/v1/detect/{job_id}/reconcile-previous-scan" if job.get("status") == "completed" else None,
            "image_zip_url": f"/api/v1/plugin/jobs/{job_id}/image-zip" if job.get("status") == "completed" else None,
            "yolo_dataset_zip_url": f"/api/v1/detect/{job_id}/export-yolo-dataset" if job.get("status") == "completed" else None,
            "reflectance_map_url": f"/api/v1/detect/{job_id}/reflectance-map" if job.get("status") == "completed" else None,
            "clear_all_url": f"/api/v1/detect/{job_id}/clear-all" if job.get("status") == "completed" else None,
            "module_type": result.get("module_type") or (job.get("request") or {}).get("module_type"),
            "vlm_review_summary": result.get("vlm_review_summary"),
            "reconciliation_summary": result.get("previous_scan_reconciliation"),
            "assets": assets_summary,
        }

    @router.get("/jobs/{job_id}/geojson")
    def plugin_export_geojson(
        job_id: str,
        review_status: str = Query(default="all", description="Filter: all, approved, confirmed, needs_review, rejected"),
        format: str = Query(default="heliorise", description="Export schema: 'heliorise' (default) or 'sensehawk' (strict platform schema, no extra columns)"),
        group_uid: str = Query(default="", description="Optional SenseHawk groupUid for format=sensehawk"),
    ) -> JSONResponse:
        """Send georeferenced OBB detections as a GeoJSON FeatureCollection to QGIS."""
        from ..config import load_class_map
        from ..export import ExportError, build_inference_geojson, build_sensehawk_platform_geojson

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
                    p_geom = dict_or_empty(persisted.get("geometry"))
                    p_poly = p_geom.get("polygon") or persisted.get("polygon")
                    if isinstance(p_poly, list) and len(p_poly) >= 3:
                        det_copy["polygon"] = p_poly
                merged_dets.append(det_copy)
            for db_id, persisted in db_by_id.items():
                if db_id in seen_det_ids:
                    continue
                p_norm = _norm_plugin_asset_path(persisted.get("asset_path"))
                if (asset_path_norm and p_norm == asset_path_norm) or (len(geo_assets) == 1 and not p_norm):
                    p_geom = dict_or_empty(persisted.get("geometry"))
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
        sh_ctx = dict_or_empty((job.get("request") or {}).get("sensehawk_context"))
        try:
            from ..batch_feedback import load_calibration
            extra_meta: dict[str, Any] = {
                "job_id": job_id,
                "confidence_calibration": load_calibration(app_home, str(job.get("project_id") or "")),
            }
            for ctx_k in ("project_uid", "organization_uid", "scan_id", "site_id", "calibration_status"):
                if sh_ctx.get(ctx_k) is not None:
                    extra_meta[ctx_k] = sh_ctx[ctx_k]
            geojson = build_inference_geojson(
                export_assets,
                class_map=load_class_map(),
                metadata=extra_meta,
            )
            if any(sh_ctx.get(k) for k in ("project_uid", "organization_uid", "scan_id", "site_id")):
                for feat in geojson.get("features") or []:
                    props = feat.get("properties")
                    if isinstance(props, dict):
                        props.setdefault("job_id", job_id)
                        for ctx_k in ("project_uid", "organization_uid", "scan_id", "site_id"):
                            if sh_ctx.get(ctx_k) and not props.get(ctx_k):
                                props[ctx_k] = sh_ctx[ctx_k]
        except ExportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        fmt = format.strip().lower() if isinstance(format, str) else "heliorise"
        grp = group_uid.strip() if isinstance(group_uid, str) else ""
        if fmt == "sensehawk":
            geojson = build_sensehawk_platform_geojson(
                geojson,
                project_uid=str(sh_ctx.get("project_uid") or ""),
                group_uid=grp or str(sh_ctx.get("group_uid") or ""),
            )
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
        result = dict_or_empty(job.get("result"))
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
                    pg = dict_or_empty(p.get("geometry"))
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
                pg = dict_or_empty(p.get("geometry"))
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
        result = dict_or_empty(job.get("result"))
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

    @router.get("/jobs/{job_id}/quality-report")
    def plugin_job_quality_report(
        job_id: str,
        review_status: str = Query(default="all", description="Filter: all, approved, confirmed, needs_review, rejected"),
    ) -> dict[str, Any]:
        """Return GeoJSON Quality Engine QC summary and inspection status for QGIS without full geometry transfer."""
        import json as _json
        resp = plugin_export_geojson(job_id, review_status=review_status)
        body = _json.loads(bytes(resp.body).decode("utf-8"))
        meta = body.get("metadata") if isinstance(body.get("metadata"), dict) else {}
        qe = meta.get("quality_engine") if isinstance(meta.get("quality_engine"), dict) else {}
        return {
            "job_id": job_id,
            "feature_count": len(body.get("features") or []),
            "inspection_status": qe.get("inspection_status") or "ready_for_human_qc",
            "confidence_calibration_applied": bool(meta.get("confidence_calibration_applied", False)),
            "calibrated_class_count": int(meta.get("calibrated_class_count") or 0),
            "quality_report": qe,
        }

    @router.post("/jobs/{job_id}/review-batch")
    def plugin_bulk_review_job_detections(job_id: str, request: PluginBulkReviewRequest) -> dict[str, Any]:
        """Receive atomic bulk confirm/reject/exclude review handback from QGIS for a completed job."""
        job = store.get_job_summary(job_id) if hasattr(store, "get_job_summary") else store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        action = str(request.action or "").strip().lower()
        status_map = {
            "approve": ("confirmed", False),
            "approved": ("confirmed", False),
            "confirm": ("confirmed", False),
            "confirmed": ("confirmed", False),
            "reject": ("rejected", False),
            "rejected": ("rejected", False),
            "exclude": ("rejected", True),
            "needs_review": ("needs_review", False),
        }
        if action not in status_map:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported bulk review action '{action}'. Use approve, confirm, reject, exclude, or needs_review.",
            )
        target_status, target_excluded = status_map[action]
        clean_ids = [str(x or "").strip() for x in request.detection_ids if str(x or "").strip()]
        if not clean_ids:
            raise HTTPException(status_code=422, detail="Provide at least one non-empty detection_id.")
        try:
            res = store.bulk_review_detections(
                job_id,
                clean_ids,
                status=target_status,
                excluded=target_excluded,
                notes=str(request.notes or ""),
            )
        except StoreError as exc:
            status_code = 404 if str(exc).startswith("Unknown") else 422
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc
        updated_ids = list(res.get("updated_ids") or [])
        pid_s = str(job.get("project_id") or "")
        if updated_ids and pid_s:
            if target_excluded or target_status == "rejected":
                try:
                    from ..annotation import remove_confirmed_positive_feedback_bulk
                    remove_confirmed_positive_feedback_bulk(
                        app_home / "reviewed_confirmed_positives" / pid_s,
                        job_id=job_id,
                        detection_ids=updated_ids,
                    )
                except Exception:
                    logging.getLogger(__name__).debug("Plugin bulk TP removal skipped", exc_info=True)
            elif target_status == "confirmed" and not target_excluded and len(updated_ids) <= 250:
                try:
                    from ..annotation import sync_confirmed_positive_feedback_for_detection
                    for did in updated_ids:
                        sync_confirmed_positive_feedback_for_detection(
                            store=store, app_home=app_home, job_id=job_id, detection_id=did
                        )
                except Exception:
                    logging.getLogger(__name__).debug("Plugin bulk TP sync skipped", exc_info=True)
        return {
            **res,
            "job_id": job_id,
            "review_status": target_status,
            "excluded": target_excluded,
        }

    return router

