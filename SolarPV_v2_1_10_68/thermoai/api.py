"""Minimal local API foundation. This is not yet the full product GUI/API."""
from __future__ import annotations
from pathlib import Path
from typing import Any
import sys
import os
import re
import json
import shutil
import subprocess
import logging
import tempfile
import threading
import uuid
import time
import asyncio
import math
from contextlib import redirect_stdout, redirect_stderr, contextmanager
from datetime import datetime, timezone
from urllib.parse import urlsplit
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from . import __version__
from .store import SQLiteStore, StoreError, SCHEMA_VERSION, process_identity_for_pid
from .filesystem import (PathBoundaryError, is_link_or_reparse_point, is_real_directory,
                         copy_regular_file_verified, is_regular_nonsymlink_file, open_regular_file_verified,
                         reject_linked_path_components, resolve_within_root)
from .backup import BackupError, MAX_ARCHIVE_BYTES, create_backup_file, restore_backup_file
from .diagnostics import build_support_bundle, configure_app_logging
from .secret_store import SecretStore
from .settings import FIELDS, SettingsError, SettingsStore, training_overrides, resolve_training_workers
from .ui_state import UIStateStore
from .telemetry import PhaseTelemetry
from .worker_control import PersistentWorkerChannel
from .worker_host import HeadlessWorkerHost
from .training_models import TrainRequest


@contextmanager
def _borrow_raster(dataset):
    """Borrow a thread-local Rasterio handle without closing its cache entry."""
    yield dataset


from .schemas import (
    AICopilotActionRequest, AICopilotDeclineRequest, AITrainingChatRequest, AITrainingRecommendationRequest, AITrainingStartRequest,
    BrowseRequest, ChangeFolderRequest, CreateProjectRequest, CreateRunRequest,
    DetectRequest, DetectionEditRequest, ExportExcludedHardNegativesRequest,
    ExportONNXRequest, GeoJSONAssetInput, GeoJSONDetectionInput, GeoJSONExportRequest,
    MakeDatasetFolderRequest, MakeDatasetRequest, ModuleDimensionSet,
    ModuleFootprintsInspectRequest, NegativeSampleAddRequest, NegativeSampleClipRequest,
    NegativeSamplePreviewRequest, PrepareDatasetRequest, ReviewedMissedIssueRequest,
    ReviewDecisionRequest, SettingsPatch, SettingsReset, TrainRequest, UIStatePatch,
)
# Tk must own the process main thread, but FastAPI runs sync handlers in a worker thread
# ("main thread is not in main loop"). The dialog therefore runs in a short-lived child process.
_DIALOG_SCRIPT = r"""
import json, sys
kind, title, initial = sys.argv[1:4]
import tkinter as tk
from tkinter import filedialog
root = tk.Tk()
root.withdraw()
try:
    root.attributes("-topmost", True)
except Exception:
    pass
root.update()
opts = {"title": title}
if initial:
    opts["initialdir"] = initial
sel = filedialog.askdirectory(**opts) if kind == "dir" else filedialog.askopenfilename(**opts)
root.destroy()
sys.stdout.write("\n" + json.dumps({"path": sel or ""}) + "\n")
"""


class DialogUnavailable(RuntimeError):
    pass


def run_native_dialog(kind: str, title: str, initial_dir: str = "", timeout: float = 600.0) -> str:
    """Show a native file/folder chooser in a child process and return the chosen path ('' if cancelled)."""
    import json
    import subprocess
    import sys

    try:
        proc = subprocess.run([sys.executable, "-c", _DIALOG_SCRIPT, kind, title, initial_dir],
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise DialogUnavailable("dialog timed out") from exc
    except OSError as exc:
        raise DialogUnavailable(str(exc)) from exc
    if proc.returncode != 0:
        lines = [ln for ln in proc.stderr.strip().splitlines() if ln.strip()]
        raise DialogUnavailable(lines[-1] if lines else f"dialog process exited with code {proc.returncode}")
    for line in reversed(proc.stdout.strip().splitlines()):
        try:
            return str(json.loads(line)["path"])
        except (ValueError, KeyError, TypeError):
            continue
    raise DialogUnavailable("dialog returned no result")


def create_app(database_path: str | Path, *, recover_jobs: bool = True,
               worker_mode: bool = False) -> FastAPI | HeadlessWorkerHost:
    database_input = Path(database_path).expanduser().absolute()
    app_home_input = Path(os.environ.get("SOLARPV_HOME") or database_input.parent).expanduser().absolute()
    if is_link_or_reparse_point(app_home_input):
        raise RuntimeError("The application data directory cannot be a symbolic link or Windows reparse point.")
    app_home_input.mkdir(parents=True, exist_ok=True)
    if not is_real_directory(app_home_input):
        raise RuntimeError("The application data path must be a real directory.")
    app_home = app_home_input.resolve(strict=True)
    deploy_mode = str(os.environ.get("SOLARPV_DEPLOY_MODE", "desktop")).strip().casefold()
    if deploy_mode not in {"desktop", "hosted"}:
        raise RuntimeError("SOLARPV_DEPLOY_MODE must be 'desktop' or 'hosted'.")
    hosted_data_root = None
    hosted_token = ""
    hosted_allowed_hosts: set[str] = set()
    if deploy_mode == "hosted":
        configured_root = os.environ.get("SOLARPV_DATA_ROOT", "").strip()
        hosted_token = os.environ.get("SOLARPV_API_TOKEN", "").strip()
        hosted_allowed_hosts = {item.strip().casefold() for item in
                                os.environ.get("SOLARPV_ALLOWED_HOSTS", "").split(",") if item.strip()}
        if not configured_root or len(hosted_token) < 32 or not hosted_allowed_hosts:
            raise RuntimeError(
                "Hosted mode requires SOLARPV_DATA_ROOT, a SOLARPV_API_TOKEN of at least 32 characters, "
                "and comma-separated SOLARPV_ALLOWED_HOSTS."
            )
        hosted_data_input = Path(configured_root).expanduser().absolute()
        if is_link_or_reparse_point(hosted_data_input):
            raise RuntimeError("SOLARPV_DATA_ROOT cannot be a symbolic link or Windows reparse point.")
        hosted_data_input.mkdir(parents=True, exist_ok=True)
        if not is_real_directory(hosted_data_input):
            raise RuntimeError("SOLARPV_DATA_ROOT must be a real directory.")
        hosted_data_root = hosted_data_input.resolve(strict=True)
    if is_link_or_reparse_point(database_input) or (database_input.exists() and not is_regular_nonsymlink_file(database_input)):
        raise RuntimeError("The application database must be a regular file, not a symbolic link or Windows reparse point.")
    try:
        database_input.parent.absolute().relative_to(app_home_input)
    except ValueError as boundary_error:
        raise RuntimeError("The application database must remain inside the selected application data directory.") from boundary_error
    try:
        reject_linked_path_components(app_home, database_input.parent, label="Application database directory")
    except PathBoundaryError as boundary_error:
        raise RuntimeError(str(boundary_error)) from boundary_error
    database_path = database_input.resolve(strict=False)
    configure_app_logging(app_home)

    def resolve_configured_runs_dir(value: str | Path | None) -> Path:
        """Resolve configured model outputs without allowing symlink/path escapes."""
        configured = Path(value or "runs/obb").expanduser()
        try:
            return resolve_within_root(app_home, configured, label="RunsDir", must_exist=False)
        except PathBoundaryError as exc:
            raise SettingsError("RunsDir must remain inside the selected installation folder") from exc

    store = SQLiteStore(database_path)
    from .ai_copilot import PendingActionLedger
    ai_action_ledger = PendingActionLedger(app_home / "ai_pending_actions.sqlite3")
    # Cache validated footprint catalogs across inference and later reviewer edits.
    # File size/mtime fingerprints invalidate changed GeoJSON and Shapefile sidecars.
    module_catalog_cache: dict[tuple[Any, ...], Any] = {}
    module_catalog_cache_lock = threading.RLock()

    def get_module_catalog(source_path: str | Path, target_crs: str):
        from .module_association import load_module_catalog
        candidate = Path(source_path).expanduser()
        if candidate.is_symlink():
            raise ValueError("Module-footprint source cannot be a symbolic link.")
        resolved = candidate.resolve(strict=True)
        fingerprint_paths = [resolved]
        if resolved.suffix.lower() == ".shp":
            fingerprint_paths.extend(resolved.with_suffix(ext) for ext in (".shx", ".dbf", ".prj", ".cpg")
                                     if resolved.with_suffix(ext).exists())
        fingerprints = []
        for item in fingerprint_paths:
            if item.is_symlink() or not item.is_file():
                raise ValueError(f"Module-footprint source component is not a regular file: {item.name}")
            stat = item.stat()
            fingerprints.append((str(item), int(stat.st_size), int(stat.st_mtime_ns)))
        key = (str(resolved), str(target_crs), tuple(fingerprints))
        with module_catalog_cache_lock:
            cached = module_catalog_cache.get(key)
            if cached is not None:
                return cached
        catalog = load_module_catalog(resolved, target_crs)
        with module_catalog_cache_lock:
            module_catalog_cache[key] = catalog
            while len(module_catalog_cache) > 2:
                module_catalog_cache.pop(next(iter(module_catalog_cache)))
        return catalog

    # In-process daemon jobs cannot be resumed safely after a service restart.
    # Mark them interrupted durably; their completed results remain retrievable.
    recovered_jobs = store.recover_interrupted_jobs() if recover_jobs else 0
    # Temporary compatibility host while worker execution closures are being moved
    # into framework-independent application services. It does not build ASGI routes.
    app = (HeadlessWorkerHost(__version__) if worker_mode else
           FastAPI(title="Solar PV Thermography Detection App", version=__version__))
    app.state.http_metrics_lock = threading.RLock()
    app.state.http_requests_total = 0
    app.state.http_duration_seconds_sum = 0.0
    app.state.http_duration_seconds_count = 0
    app.state.http_responses_by_status = {}

    # Desktop remains a loopback-only convenience service. Hosted mode is opt-in,
    # authenticated, host-allowlisted, and path-jailed to SOLARPV_DATA_ROOT.
    @app.middleware("http")
    async def local_api_security(request, call_next):
        host_header = request.headers.get("host", "")
        try:
            request_host = urlsplit(f"//{host_header}").hostname
            request_port = urlsplit(f"//{host_header}").port
        except ValueError:
            request_host, request_port = None, None

        if deploy_mode == "desktop":
            allowed_hosts = {"127.0.0.1", "localhost", "::1", "testserver"}
            if request_host not in allowed_hosts:
                return Response(content='{"detail":"This application accepts local requests only."}',
                                status_code=400, media_type="application/json")
        elif request_host not in hosted_allowed_hosts:
            return Response(content='{"detail":"Host is not allowed by hosted deployment configuration."}',
                            status_code=400, media_type="application/json")

        path = request.url.path
        public_health = path in {"/api/v1/health", "/api/v1/healthz", "/api/v1/readyz"}
        if deploy_mode == "hosted" and path.startswith("/api/v1/") and not public_health:
            import hmac
            authorization = request.headers.get("authorization", "")
            scheme, _, supplied = authorization.partition(" ")
            if scheme.casefold() != "bearer" or not hmac.compare_digest(supplied.strip(), hosted_token):
                return Response(content='{"detail":"A valid bearer token is required."}',
                                status_code=401, media_type="application/json",
                                headers={"WWW-Authenticate": "Bearer"})

        if deploy_mode == "hosted" and path.startswith("/api/v1/") and not public_health:
            # Inspect only path-like request fields; replay the body so FastAPI can
            # parse it normally. Relative paths are resolved by their route-specific
            # roots, while every absolute client-supplied path must stay in DATA_ROOT.
            from pathlib import PureWindowsPath
            from urllib.parse import urlsplit as _urlsplit
            path_keys = {"path", "root", "asset", "asset_path", "source", "source_path",
                         "dataset", "dataset_path", "folder", "folder_path", "directory",
                         "directory_path", "orthomosaic", "orthomosaic_path", "module_footprints_path",
                         "image_path", "weights_path", "data_yaml", "data_yaml_path"}

            def _validate_user_path(key: str, value: Any) -> None:
                if not isinstance(value, str) or not value.strip():
                    return
                if key not in path_keys and not key.endswith(("_path", "_dir", "_folder")):
                    return
                raw = value.strip()
                parsed_url = _urlsplit(raw)
                if parsed_url.scheme and parsed_url.scheme.casefold() in {"http", "https", "s3", "gs"}:
                    return
                windows_path = PureWindowsPath(raw)
                candidate = Path(raw).expanduser()
                if windows_path.is_absolute() and not candidate.is_absolute():
                    raise ValueError("Windows drive/UNC paths are not accepted by hosted mode.")
                # Label Inspector treats `root` as a standalone filesystem root,
                # unlike child paths such as `image` that are resolved beneath it.
                # Reject relative roots in hosted mode so values like `../../etc`
                # cannot be resolved against the server process working directory.
                if key == "root" and not candidate.is_absolute():
                    raise ValueError("Hosted label/dataset roots must be absolute paths inside SOLARPV_DATA_ROOT.")
                if candidate.is_absolute():
                    resolved = candidate.resolve(strict=False)
                    try:
                        resolved.relative_to(hosted_data_root)
                    except ValueError as exc:
                        raise ValueError("Requested file path is outside SOLARPV_DATA_ROOT.") from exc

            def _walk_paths(value: Any, key: str = "") -> None:
                if isinstance(value, dict):
                    for child_key, child_value in value.items():
                        _walk_paths(child_value, str(child_key).casefold())
                elif isinstance(value, list):
                    for child_value in value:
                        _walk_paths(child_value, key)
                else:
                    _validate_user_path(key, value)

            try:
                for key, value in request.query_params.multi_items():
                    _validate_user_path(key.casefold(), value)
                if request.method.upper() in {"POST", "PUT", "PATCH"}:
                    body = await request.body()
                    if body:
                        try:
                            payload = json.loads(body.decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            payload = None
                        _walk_paths(payload)
                        async def _receive_body():
                            return {"type": "http.request", "body": body, "more_body": False}
                        request._receive = _receive_body
            except ValueError as exc:
                return Response(content=json.dumps({"detail": str(exc)}), status_code=403,
                                media_type="application/json")

        origin = request.headers.get("origin")
        if origin and request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            try:
                parsed_origin = urlsplit(origin)
                origin_port = parsed_origin.port or (443 if parsed_origin.scheme == "https" else 80)
            except ValueError:
                parsed_origin, origin_port = None, None
            origin_host = parsed_origin.hostname.casefold() if parsed_origin and parsed_origin.hostname else None
            expected_port = request_port or (443 if request.url.scheme == "https" else 80)
            allowed_origin_host = request_host in ({"127.0.0.1", "localhost", "::1", "testserver"}
                                                   if deploy_mode == "desktop" else hosted_allowed_hosts)
            if (parsed_origin is None or parsed_origin.scheme not in {"http", "https"}
                    or not allowed_origin_host or origin_host != request_host or origin_port != expected_port):
                return Response(content='{"detail":"Cross-origin requests are not permitted."}',
                                status_code=403, media_type="application/json")

        # Correlate API and worker-support logs without ever logging credentials,
        # request bodies, query values, or user filesystem paths.
        supplied_request_id = request.headers.get("X-Request-ID", "").strip()
        request_id = (supplied_request_id if re.fullmatch(r"[A-Za-z0-9._-]{1,96}", supplied_request_id)
                      else uuid.uuid4().hex)
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        response.headers.setdefault("X-Request-ID", request_id)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        with app.state.http_metrics_lock:
            app.state.http_requests_total += 1
            app.state.http_duration_seconds_sum += elapsed_ms / 1000.0
            app.state.http_duration_seconds_count += 1
            status_key = str(int(response.status_code))
            app.state.http_responses_by_status[status_key] = app.state.http_responses_by_status.get(status_key, 0) + 1
        logging.info("http_request", extra={
            "request_id": request_id, "http_method": request.method,
            "http_route": request.url.path, "http_status": int(response.status_code),
            "duration_ms": round(elapsed_ms, 2), "deploy_mode": deploy_mode,
        })
        return response

    app.state.store = store
    app.state.ai_action_ledger = ai_action_ledger
    app.state.recovered_jobs = recovered_jobs
    app.state.home_dir = app_home
    app.state.database_path = database_path
    app.state.deploy_mode = deploy_mode
    app.state.data_root = hosted_data_root
    app.state.backup_lock = threading.RLock()
    app.state.inference_processes = {}
    app.state.inference_processes_lock = threading.RLock()
    # One serial worker is shared by inference jobs. It owns the detector-adapter
    # cache, avoiding repeated model/session initialization between back-to-back jobs.
    app.state.inference_worker_process = None
    app.state.inference_worker_lock = threading.RLock()
    app.state.review_zip_tasks = {}
    app.state.review_zip_tasks_lock = threading.RLock()
    settings = SettingsStore(app_home / "user_settings.json")
    app.state.settings = settings
    # The AI Co-Pilot API key lives in its own encrypted file, never in user_settings.json
    # (see thermoai/secret_store.py). configure_fallback() lets ai_provider.chat() read the
    # Settings-UI provider/model/key when SOLARPV_AI_* environment variables aren't set.
    ai_secret = SecretStore(app_home)
    app.state.ai_secret = ai_secret
    from .ai_provider import configure_fallback as _configure_ai_fallback
    _configure_ai_fallback(settings, ai_secret)

    copilot_sweep_state = {"last_monotonic": 0.0}
    copilot_sweep_lock = threading.Lock()

    def sweep_copilot_attachments(*, force: bool = True) -> None:
        """Apply the attachment retention policy; never lets cleanup problems break the app."""
        from .ai_attachments import DEFAULT_MAX_TOTAL_MIB, DEFAULT_RETENTION_HOURS, sweep_attachments
        from .ai_copilot import pending_attachment_ids
        now_mono = time.monotonic()
        with copilot_sweep_lock:
            if not force and (now_mono - copilot_sweep_state["last_monotonic"]) < 300.0:
                return
            copilot_sweep_state["last_monotonic"] = now_mono
        try:
            section = settings.get().get("AI_COPILOT", {})
            hours = max(1, int(section.get("AttachmentRetentionHours", DEFAULT_RETENTION_HOURS)))
            cap_mib = max(64, int(section.get("AttachmentMaxTotalMiB", DEFAULT_MAX_TOTAL_MIB)))
            root = app_home / "cache" / "ai_attachments"
            if not root.is_dir() or is_link_or_reparse_point(app_home / "cache") or is_link_or_reparse_point(root):
                return
            result = sweep_attachments(root, max_age_seconds=hours * 3600.0, max_total_bytes=cap_mib * 1024 * 1024,
                                       protect=pending_attachment_ids(ledger=ai_action_ledger))
            if result.removed_attachments:
                logging.getLogger(__name__).info("Co-Pilot attachment cleanup removed %d item(s), %d bytes",
                                                 result.removed_attachments, result.removed_bytes)
        except Exception:  # noqa: BLE001 - housekeeping must never block startup or uploads
            logging.getLogger(__name__).warning("Co-Pilot attachment cleanup failed", exc_info=True)

    sweep_copilot_attachments(force=True)
    ui_state = UIStateStore(app_home / "ui_state.json")
    app.state.ui_state = ui_state
    app.state.training_snapshot = {"status": "idle", "run_name": None, "run_dir": None, "metrics": None,
                                   "started_utc": None, "ended_utc": None, "error": None}
    app.state.training_snapshot_lock = threading.RLock()
    app.state.active_training_job_id = None
    app.state.training_worker_context = None
    app.state.training_executor = None
    app.state.training_run_lock = threading.Lock()
    app.state.job_persist_clock = {}
    app.state.detection_run_lock = threading.Lock()
    app.state.inference_adapter_cache = {"key": None, "adapter": None}
    app.state.inference_adapter_lock = threading.RLock()
    app.state.onnx_export_lock = threading.Lock()
    active_training = store.get_latest_active_job_status("training")
    if active_training:
        app.state.active_training_job_id = active_training["job_id"]

    def update_training_snapshot(**values: Any) -> None:
        with app.state.training_snapshot_lock:
            app.state.training_snapshot.update(values)
            snapshot = dict(app.state.training_snapshot)
        # The database is authoritative. In a child worker, preserve its PID/type
        # in the progress document so the API can distinguish a live process from
        # an abandoned in-process thread after restart.
        job_id = getattr(app.state, "active_training_job_id", None)
        if job_id:
            status_value = str(values.get("status", snapshot.get("status", "running")))
            status_map = {"preparing": "running", "running": "running", "completed": "completed", "failed": "failed", "cancelled": "cancelled"}
            mapped_status = status_map.get(status_value)
            if mapped_status:
                progress = {key: value for key, value in snapshot.items()
                            if key not in {"status", "error", "metrics"}}
                try:
                    existing = store.get_job_status(job_id)
                    if existing:
                        progress = {**(existing.get("progress") or {}), **progress}
                    worker_context = getattr(app.state, "training_worker_context", None)
                    if worker_context:
                        progress.update({"worker_type": "training_process", "worker_pid": os.getpid(),
                                         "worker_identity": process_identity_for_pid(os.getpid()),
                                         "worker_run_id": worker_context.get("run_id")})
                    store.update_job(job_id, status=mapped_status, phase=status_value,
                                     message=str(values.get("message") or f"Training {status_value}…"),
                                     progress=progress,
                                     error=values.get("error") if mapped_status == "failed" else None)
                except Exception:
                    logging.exception("Could not persist training job %s", job_id)

    def get_training_snapshot() -> dict[str, Any]:
        with app.state.training_snapshot_lock:
            snapshot = dict(app.state.training_snapshot)
        job_id = getattr(app.state, "active_training_job_id", None)
        if not job_id:
            latest = store.get_latest_active_job_status("training")
            if latest:
                job_id = latest["job_id"]
                app.state.active_training_job_id = job_id
        if job_id:
            job = store.get_job_status(job_id)
            if job and job.get("kind") == "training":
                progress = job.get("progress") or {}
                visible_status = ("cancelling" if job.get("phase") == "cancelling" else
                                  "paused" if progress.get("pause_state") == "paused" else job.get("status"))
                snapshot = {**snapshot, **progress, "status": visible_status,
                            "job_id": job_id, "run_id": job.get("run_id"), "error": job.get("error")}
        return snapshot

    def installation_path_state_files() -> tuple[Path, Path]:
        """Return version-scoped and shared path records used by the Windows launcher."""
        version = os.environ.get("SOLARPV_VERSION", app.version)
        explicit = os.environ.get("SOLARPV_VERSION_STATE_FILE")
        if explicit:
            version_file = Path(explicit).expanduser()
            shared_file = Path(os.environ.get("SOLARPV_SHARED_STATE_DIR", version_file.parent.parent)).expanduser() / "last_installation_path.txt"
        else:
            base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local" / "share")) / "SolarPV_Thermography_AI"
            version_file = base / "versions" / version / "installation_path.txt"
            shared_file = base / "last_installation_path.txt"
        return version_file, shared_file

    def atomic_write_path(path: Path, value: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_name(path.name + f".{os.getpid()}.tmp")
        try:
            temp_path.write_text(value + "\n", encoding="utf-8")
            os.replace(temp_path, path)
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                logging.warning("Could not remove temporary installation-path file %s", temp_path, exc_info=True)
    def refresh_detection_module_association(job_id: str, detection_id: str) -> dict[str, Any] | None:
        """Recalculate a detection's module link after a reviewer changes its OBB."""
        job = store.get_job(job_id)
        if not job or job.get("kind") != "inference" or job.get("status") != "completed":
            return None
        request_record = job.get("request") or {}
        footprint_path = request_record.get("module_footprints_path")
        if not footprint_path:
            return None
        result = job.get("result") or {}
        target_asset = None
        target_detection = None
        for asset in result.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            detection = next((item for item in asset.get("detections") or []
                              if isinstance(item, dict) and str(item.get("id") or "") == detection_id), None)
            if detection is not None:
                target_asset, target_detection = asset, detection
                break
        if target_asset is None or target_detection is None:
            return None
        if target_asset.get("coordinate_space") != "georeferenced":
            # Raw-frame detections inherit the authoritative association from the
            # corresponding registered map detection. Their pixel OBB is not a map OBB.
            return target_detection.get("module_association")

        try:
            from .module_association import associate_detection
            catalog = get_module_catalog(footprint_path, str(target_asset.get("crs") or ""))
            association = associate_detection(target_detection, catalog, target_asset.get("transform"))
        except Exception as exc:
            association = {
                "state": "error", "reason": f"module_association_recalculation_failed: {type(exc).__name__}: {exc}",
                "module_id": None, "footprint_crs": str(target_asset.get("crs") or ""),
            }
        store.update_detection_module_association(job_id, detection_id, association)
        return association

    if not worker_mode:
        # Keep browser/UI and review routers out of the inference child.
        from .annotation import build_router as build_annotation_router
        from .labelinspector import build_router as build_label_router
        from .routes.detection_review import build_router as build_detection_review_router
        from .routes.job_events import build_router as build_job_events_router
        from .routes.chunked_uploads import build_router as build_chunked_upload_router
        from .routes.operations import build_router as build_operations_router
        from .routes.settings import build_router as build_settings_router
        from .routes.dataset_index import build_router as build_dataset_index_router
        app.include_router(build_settings_router(settings=settings, ui_state=ui_state, backup_lock=app.state.backup_lock,
                                                  secret_store=ai_secret))
        app.include_router(build_operations_router(
            state=app.state, store=store, version=app.version, deploy_mode=deploy_mode,
            schema_version=SCHEMA_VERSION, recovered_jobs=recovered_jobs,
        ))
        app.include_router(build_annotation_router())
        app.include_router(build_label_router(allowed_root=hosted_data_root if deploy_mode == "hosted" else None))
        app.include_router(build_detection_review_router(store))
        app.include_router(build_job_events_router(store))
        app.include_router(build_dataset_index_router(
            store=store, allowed_root=hosted_data_root if deploy_mode == "hosted" else None,
        ))
        # Upload staging is app-owned in desktop mode and data-root jailed in hosted mode.
        upload_root = (hosted_data_root or app_home) / "uploads"
        app.include_router(build_chunked_upload_router(upload_root))


    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        from .ui import render_ui_html
        return render_ui_html()

    @app.get("/api/v1/backup")
    def download_application_backup() -> FileResponse:
        """Create a portable database/settings backup and return it as a ZIP download."""
        backup_dir = app_home / "backups"
        filename = f"application-backup-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.zip"
        destination = backup_dir / filename
        try:
            with app.state.backup_lock:
                created = create_backup_file(store, app_home, destination)
            return FileResponse(created, media_type="application/zip", filename=filename,
                                headers={"Cache-Control": "no-store"})
        except BackupError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, StoreError) as exc:
            raise HTTPException(status_code=500, detail=f"Could not create backup: {exc}") from exc

    @app.post("/api/v1/backup/restore")
    async def restore_application_backup(request: Request) -> dict[str, Any]:
        """Restore a raw ZIP request body after checksum/schema/job-state validation."""
        # A restore while workers are active could replace their durable job database.
        with store.connect() as connection:
            active_jobs = connection.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')"
            ).fetchone()[0]
            active_runs = connection.execute(
                "SELECT COUNT(*) FROM runs WHERE status IN ('queued','running')"
            ).fetchone()[0]
        connection.close()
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
            with app.state.backup_lock, store.maintenance_lock:
                # Hold the same lock used by all in-process database transactions from the
                # final active-job check until restore finishes; this closes the queue/restore race.
                with store.connect() as connection:
                    active_jobs = connection.execute(
                        "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')"
                    ).fetchone()[0]
                    active_runs = connection.execute(
                        "SELECT COUNT(*) FROM runs WHERE status IN ('queued','running')"
                    ).fetchone()[0]
                connection.close()
                if active_jobs or active_runs:
                    raise HTTPException(status_code=409, detail="An application job started during upload; restore was not applied.")
                return restore_backup_file(store, app_home, upload_path)
        except BackupError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OSError, StoreError) as exc:
            raise HTTPException(status_code=500, detail=f"Could not restore backup: {exc}") from exc
        finally:
            upload_path.unlink(missing_ok=True)

    @app.get("/api/v1/support/bundle")
    def download_support_bundle() -> FileResponse:
        """Download privacy-filtered app diagnostics without copying project data."""
        try:
            bundle_path = build_support_bundle(app_home, store.path, app.version)
            return FileResponse(
                bundle_path, media_type="application/zip", filename=bundle_path.name,
                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
                background=BackgroundTask(lambda: bundle_path.unlink(missing_ok=True)),
            )
        except (OSError, RuntimeError, StoreError) as exc:
            logging.exception("Could not generate support bundle")
            raise HTTPException(status_code=500, detail=f"Could not generate support bundle: {type(exc).__name__}") from exc

    @app.get("/api/v1/system/onnx-providers")
    def onnx_provider_status() -> dict[str, Any]:
        """Report ONNX Runtime providers detected in this installation."""
        configured = str(settings.get().get("DETECTION", {}).get("Provider", "CPUExecutionProvider"))
        try:
            import onnxruntime as ort
            available = list(ort.get_available_providers())
            auto_order = [name for name in ("CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider")
                          if name in available]
            auto_candidate = auto_order[0] if auto_order else None
            configured_available = (configured == "auto" and bool(auto_order)) or configured in available
            return {
                "runtime_installed": True, "runtime_version": getattr(ort, "__version__", None),
                "available_providers": available, "configured_provider": configured,
                "configured_provider_available": configured_available,
                "auto_provider_order": auto_order, "auto_first_candidate": auto_candidate,
                "directml_available": "DmlExecutionProvider" in available,
                "cuda_available": "CUDAExecutionProvider" in available,
                "cpu_available": "CPUExecutionProvider" in available,
                "note": ("Auto tries CUDA, then DirectML, then CPU. Explicit CUDA/DirectML requests fall back only to CPU. "
                         "Availability does not prove that an accelerator initialized or achieved numerical parity; "
                         "the selected provider and fallback reason are recorded on each ONNX inference job."),
            }
        except ImportError:
            return {"runtime_installed": False, "runtime_version": None,
                    "available_providers": [], "configured_provider": configured,
                    "configured_provider_available": False, "directml_available": False,
                    "cpu_available": False, "cuda_available": False, "auto_provider_order": [],
                    "auto_first_candidate": None,
                    "note": "Install the ONNX inference runtime before selecting an ONNX provider."}

    @app.get("/api/v1/projects")
    def list_projects() -> list[dict[str, Any]]:
        return store.list_projects()

    @app.post("/api/v1/projects", status_code=201)
    def create_project(request: CreateProjectRequest) -> dict[str, Any]:
        try:
            return store.create_project(request.name, request.settings)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/v1/projects/{project_id}/datasets")
    def list_project_datasets(project_id: str) -> list[dict[str, Any]]:
        try:
            return store.list_project_records(project_id, "datasets")
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/projects/{project_id}/models")
    def list_project_models(project_id: str) -> list[dict[str, Any]]:
        try:
            return store.list_project_records(project_id, "models")
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/projects/{project_id}/runs")
    def list_project_runs(project_id: str) -> list[dict[str, Any]]:
        try:
            return store.list_project_records(project_id, "runs")
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/projects/{project_id}/jobs")
    def list_project_jobs(project_id: str) -> list[dict[str, Any]]:
        try:
            return store.list_project_records(project_id, "jobs")
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/projects/{project_id}/run-datasets")
    def list_project_run_datasets(project_id: str) -> list[dict[str, Any]]:
        try:
            return store.list_project_records(project_id, "run_datasets")
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/projects/{project_id}/exports")
    def list_project_exports(project_id: str) -> list[dict[str, Any]]:
        try:
            return store.list_project_records(project_id, "exports")
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/jobs/{job_id}")
    def get_persisted_job(job_id: str) -> dict[str, Any]:
        item = store.get_job(job_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        return item

    def _training_control_paths(job_id: str, item: dict[str, Any]) -> tuple[Path, Path]:
        """Validate the persistent training worker's pause/cancel signal paths."""
        if item.get("kind") != "training":
            raise HTTPException(status_code=409, detail="Only active training jobs support pause/resume.")
        progress = item.get("progress") or {}
        worker_root = app_home / "cache" / "training_workers"
        try:
            if is_link_or_reparse_point(app_home / "cache") or is_link_or_reparse_point(worker_root):
                raise PathBoundaryError("Training worker control directory is a link or reparse point.")
            worker_root.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(app_home, worker_root, label="Training worker control directory")
        except (OSError, PathBoundaryError) as exc:
            raise HTTPException(status_code=409, detail=f"Training worker control directory is unsafe: {exc}") from exc
        expected_pause = worker_root / f"{job_id}.pause"
        expected_cancel = worker_root / f"{job_id}.cancel"
        for field, expected in (("pause_file", expected_pause), ("cancel_file", expected_cancel)):
            saved = progress.get(field)
            if saved and os.path.normcase(str(Path(str(saved)).expanduser().absolute())) != os.path.normcase(str(expected.absolute())):
                raise HTTPException(status_code=422, detail=f"The saved {field} path is outside the training worker directory.")
        if is_link_or_reparse_point(expected_pause) or is_link_or_reparse_point(expected_cancel):
            raise HTTPException(status_code=409, detail="Training worker control signals cannot be links or reparse points.")
        return expected_pause, expected_cancel

    def _write_training_control_state(job_id: str, item: dict[str, Any], *, state: str,
                                      phase: str, message: str) -> dict[str, Any]:
        progress = dict(item.get("progress") or {})
        pause_path, _ = _training_control_paths(job_id, item)
        progress.update({"pause_file": str(pause_path), "pause_state": state,
                         "pause_requested": state in {"pause_requested", "paused"},
                         "pause_updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        store.update_job(job_id, phase=phase, message=message, progress=progress)
        return {"job_id": job_id, "status": state, "message": message}

    @app.post("/api/v1/jobs/{job_id}/pause")
    def pause_training_job(job_id: str) -> dict[str, Any]:
        item = store.get_job_status(job_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        if item.get("status") != "running" or item.get("phase") == "cancelling":
            raise HTTPException(status_code=409, detail=f"Training job cannot be paused while {item.get('status')}.")
        pause_path, cancel_path = _training_control_paths(job_id, item)
        if cancel_path.exists():
            raise HTTPException(status_code=409, detail="A cancellation is already in progress; resume is not available.")
        try:
            if not pause_path.exists():
                flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                         | getattr(os, "O_NOFOLLOW", 0))
                descriptor = os.open(str(pause_path), flags, 0o600)
                with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                    stream.write(datetime.now(timezone.utc).isoformat(timespec="seconds"))
                    stream.flush()
                    os.fsync(stream.fileno())
            elif not is_regular_nonsymlink_file(pause_path):
                raise OSError("Existing pause signal is not a regular file.")
        except OSError as exc:
            raise HTTPException(status_code=409, detail=f"Could not safely request training pause: {exc}") from exc
        return _write_training_control_state(
            job_id, item, state="pause_requested", phase="pause_requested",
            message="Pause requested; training will stop at the next safe batch boundary.",
        )

    @app.post("/api/v1/jobs/{job_id}/resume")
    def resume_training_job(job_id: str) -> dict[str, Any]:
        item = store.get_job_status(job_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        if item.get("status") != "running" or item.get("phase") == "cancelling":
            raise HTTPException(status_code=409, detail=f"Training job cannot be resumed while {item.get('status')}.")
        pause_path, cancel_path = _training_control_paths(job_id, item)
        if cancel_path.exists():
            raise HTTPException(status_code=409, detail="A cancellation is in progress; this training job cannot be resumed.")
        progress = dict(item.get("progress") or {})
        if progress.get("pause_state") not in {"pause_requested", "paused"} and not pause_path.exists():
            raise HTTPException(status_code=409, detail="Training job is not paused or awaiting pause.")
        try:
            if pause_path.exists():
                if not is_regular_nonsymlink_file(pause_path):
                    raise OSError("Pause signal is not a regular file.")
                pause_path.unlink()
        except OSError as exc:
            raise HTTPException(status_code=409, detail=f"Could not safely resume training: {exc}") from exc
        return _write_training_control_state(
            job_id, item, state="running", phase="training",
            message="Resume requested; training will continue at the next safe batch boundary.",
        )

    @app.post("/api/v1/jobs/{job_id}/cancel")
    def cancel_persisted_job(job_id: str) -> dict[str, Any]:
        item = store.get_job_status(job_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        kind = str(item.get("kind"))
        if kind not in {"training", "inference"}:
            raise HTTPException(status_code=409, detail="This job kind does not support cancellation.")
        if item.get("status") not in {"queued", "running"}:
            raise HTTPException(status_code=409, detail=f"This job is already {item.get('status')}.")
        progress = dict(item.get("progress") or {})
        worker_folder = "training_workers" if kind == "training" else "inference_workers"
        worker_root = app_home / "cache" / worker_folder
        try:
            if is_link_or_reparse_point(app_home / "cache") or is_link_or_reparse_point(worker_root):
                raise PathBoundaryError("Worker cancellation directory is a link or reparse point.")
            (app_home / "cache").mkdir(parents=True, exist_ok=True)
            worker_root.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(app_home, worker_root, label="Worker cancellation directory")
        except (OSError, PathBoundaryError) as exc:
            raise HTTPException(status_code=409, detail=f"Worker cancellation directory is unsafe: {exc}") from exc
        expected_cancel = worker_root / f"{job_id}.cancel"
        saved_cancel_value = progress.get("cancel_file")
        if saved_cancel_value:
            saved_cancel = Path(str(saved_cancel_value)).expanduser().absolute()
            if os.path.normcase(str(saved_cancel)) != os.path.normcase(str(expected_cancel.absolute())):
                raise HTTPException(status_code=422, detail="The saved cancellation path is outside the worker directory.")
        cancel_path = expected_cancel
        if is_link_or_reparse_point(cancel_path):
            raise HTTPException(status_code=409, detail="The worker cancellation file is a link or reparse point.")
        try:
            if cancel_path.exists():
                if not is_regular_nonsymlink_file(cancel_path):
                    raise OSError("Existing cancellation signal is not a regular, non-linked file.")
            else:
                # O_EXCL prevents opening a pre-existing link. O_NOFOLLOW is an
                # additional safeguard on platforms that implement it.
                flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                         | getattr(os, "O_NOFOLLOW", 0))
                descriptor = os.open(str(cancel_path), flags, 0o600)
                try:
                    opened = os.fstat(descriptor)
                    current = cancel_path.lstat()
                    if not os.path.samestat(current, opened) or is_link_or_reparse_point(cancel_path):
                        raise OSError("Cancellation file identity changed while opening.")
                    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                        descriptor = -1
                        stream.write(datetime.now(timezone.utc).isoformat(timespec="seconds"))
                finally:
                    if descriptor >= 0:
                        os.close(descriptor)
        except OSError as exc:
            raise HTTPException(status_code=409, detail=f"Could not safely create the cancellation signal: {exc}") from exc
        progress.update({"cancel_file": str(cancel_path), "cancel_requested": True,
                         "cancel_requested_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        message = ("Cancellation requested; waiting for a safe training batch/epoch boundary."
                   if kind == "training" else "Cancellation requested; waiting for a safe inference tile/image boundary.")
        store.update_job(job_id, phase="cancelling", message=message, progress=progress)
        return {"job_id": job_id, "status": "cancelling", "message": message}

    @app.post("/api/v1/projects/{project_id}/runs", status_code=202)
    def create_run(project_id: str, request: CreateRunRequest) -> dict[str, str]:
        try:
            run_id = store.create_run(project_id, request.mode, request.config, request.model_id)
            return {"run_id": run_id, "status": "queued"}
        except (ValueError, StoreError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/detections/{detection_id}/review")
    def review_detection(detection_id: str, request: ReviewDecisionRequest) -> dict[str, Any]:
        try:
            return store.review_detection(detection_id, request.model_dump())
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/v1/detections/{detection_id}/exclude")
    def exclude_detection(detection_id: str) -> dict[str, Any]:
        """Exclude a false detection from normal review exports without deleting its history."""
        try:
            return store.set_detection_excluded(detection_id, True)
        except StoreError as exc:
            raise HTTPException(status_code=404 if str(exc).startswith("Unknown detection") else 422, detail=str(exc)) from exc

    @app.post("/api/v1/detections/{detection_id}/undo")
    def undo_detection_action(detection_id: str) -> dict[str, Any]:
        """Restore the last review, exclusion, class or OBB action for one detection."""
        try:
            context = store.get_detection_inference_context(detection_id)
            result = store.undo_last_detection_action(detection_id)
            restored = result.get("restored") or {}
            if restored.get("class_index") is not None:
                from .config import load_class_map
                entry = load_class_map().model_by_index.get(int(restored["class_index"]))
                if entry:
                    restored["class_name"] = entry["name"]
                    restored["class_display_name"] = entry["display_name"]
                    result["restored"] = restored
            if context:
                association = refresh_detection_module_association(context["job_id"], detection_id)
                if association is not None:
                    result["module_id"] = association.get("module_id")
                    result["module_association"] = association
            return result
        except StoreError as exc:
            message = str(exc)
            raise HTTPException(status_code=404 if message.startswith("Unknown detection") else 422, detail=message) from exc

    @app.post("/api/v1/detect/{job_id}/detections/{detection_id}/edit")
    def edit_detection(job_id: str, detection_id: str, request: DetectionEditRequest) -> dict[str, Any]:
        """Persist class reclassification and OBB geometry edits for one source image."""
        from .config import load_class_map

        class_map = load_class_map()
        class_entry = class_map.model_by_index.get(int(request.class_index))
        if class_entry is None:
            raise HTTPException(status_code=422, detail="The selected class is not in the canonical 41-class taxonomy.")
        try:
            result = store.edit_detection_geometry_and_class(
                job_id=job_id,
                detection_id=detection_id,
                asset_path=request.asset_path,
                class_index=int(request.class_index),
                class_id=int(class_entry["class_id"]),
                class_name=str(class_entry["name"]),
                class_display_name=str(class_entry["display_name"]),
                polygon=request.polygon,
            )
            association = refresh_detection_module_association(job_id, detection_id)
            if association is not None:
                result["module_id"] = association.get("module_id")
                result["module_association"] = association
            return result
        except StoreError as exc:
            message = str(exc)
            status_code = 404 if message.startswith("Unknown detection") else 422
            raise HTTPException(status_code=status_code, detail=message) from exc

    @app.get("/api/v1/runs/{run_id}/lineage")
    def get_run_lineage(run_id: str) -> dict[str, Any]:
        lineage = store.get_run_lineage(run_id)
        if lineage is None:
            raise HTTPException(status_code=404, detail="Run not found.")
        return lineage

    @app.post("/api/v1/detect/{job_id}/reviewed-missed-issues")
    def add_reviewed_missed_issue(job_id: str, request: ReviewedMissedIssueRequest) -> dict[str, Any]:
        """Save an existing manually drawn OBB as a separate training-only sample."""
        from .config import canonical_class_entries, canonical_class_taxonomy
        from .annotation import AnnotationError as ReviewDatasetError, export_reviewed_missed_issue, list_review_dataset_yamls

        try:
            # Only IDs created by the existing Detect & Review Draw Box tool are accepted.
            if not request.annotation_id.startswith("man-"):
                raise ValueError("Select a manually drawn missed-issue box. Existing model detections are not duplicated into this dataset.")
            job = store.get_job(job_id)
            if job is None or job.get("kind") != "inference" or job.get("status") != "completed":
                raise ValueError("Run inference to completion before saving missed issues to the training dataset.")
            source = Path(request.asset_path).expanduser().resolve(strict=True)
            result = job.get("result") or {}
            source_asset = None
            for item in result.get("assets") or []:
                try:
                    if Path(str(item.get("asset_path", ""))).expanduser().resolve(strict=True) == source:
                        source_asset = item
                        break
                except (OSError, RuntimeError):
                    continue
            if source_asset is None:
                raise ValueError("The selected image does not belong to this inference result.")
            if source_asset.get("coordinate_space") not in {"image_pixels", "georeferenced"}:
                raise ValueError("The selected asset does not have a supported source-image coordinate space.")
            width, height = int(source_asset.get("width") or 0), int(source_asset.get("height") or 0)
            if width < 1 or height < 1:
                raise ValueError("The selected image dimensions are unavailable.")
            context = store.get_review_asset_context(job_id, source)
            entries = sorted(canonical_class_entries(), key=lambda item: int(item["model_index"]))
            class_item = next((item for item in entries if int(item["model_index"]) == request.class_index), None)
            if class_item is None:
                raise ValueError("The selected class is not part of the canonical 41-class taxonomy.")

            output_root = app_home / "reviewed_missed_issues" / context["project_id"]
            saved = export_reviewed_missed_issue(
                asset_path=source, polygon=request.polygon,
                class_id=int(class_item["class_id"]), class_index=request.class_index,
                output_root=output_root, annotation_id=request.annotation_id,
                project_id=context["project_id"], job_id=job_id, taxonomy=canonical_class_taxonomy(),
            )
            taxonomy = canonical_class_taxonomy()
            dataset_id = store.register_dataset(
                context["project_id"], "Reviewed Missed Issues", output_root,
                taxonomy_profile=taxonomy["name"],
                summary={"kind": "reviewed_missed_issues", "training_only": True,
                         "class_count": 41, "sample_count": saved["sample_count"],
                         "taxonomy_hash": taxonomy["hash"]},
            )
            record = store.record_reviewed_missed_issue(
                job_id=job_id, asset_id=context["asset_id"], dataset_id=dataset_id,
                annotation_id=request.annotation_id, model_index=request.class_index,
                class_id=int(class_item["class_id"]), class_name=str(class_item["name"]),
                class_display_name=str(class_item["display_name"]), polygon=request.polygon,
                coordinate_space=str(source_asset.get("coordinate_space")), width=width, height=height,
                sample_image_path=saved["image_path"], sample_label_path=saved["label_path"],
                notes=request.notes,
            )
            return {**saved, **record, "dataset_path": str(output_root),
                    "dataset_yaml": saved["dataset_yaml"], "sample_count": saved["sample_count"],
                    "active_class_indices": [request.class_index],
                    "training_only": True, "taxonomy_profile": taxonomy["name"]}
        except (ReviewDatasetError, StoreError, OSError, ValueError, StopIteration) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def negative_sample_store():
        from .negative_samples import NegativeSampleStore
        return NegativeSampleStore(app_home / "negative_samples" / "negative_samples.json")

    @app.post("/api/v1/train/negative-samples/export-excluded")
    def export_excluded_hard_negatives(request: ExportExcludedHardNegativesRequest) -> dict[str, Any]:
        """Create technology-separated crops from explicitly reviewer-excluded detections."""
        try:
            from .negative_samples import export_excluded_detection_crops
            from .module_types import module_type_folder_name
            selected_ids = list(dict.fromkeys(str(value).strip() for value in request.detection_ids if str(value).strip()))
            if len(selected_ids) != len(request.detection_ids):
                raise ValueError("Detection IDs must be non-empty and unique")
            detections = store.list_detections_by_ids(request.run_id, selected_ids)
            by_id = {str(item.get("id")): item for item in detections}
            missing = [value for value in selected_ids if value not in by_id]
            if missing:
                raise HTTPException(status_code=404, detail=f"Unknown detection IDs in this run: {', '.join(missing[:10])}")
            records = [by_id[value] for value in selected_ids]
            not_excluded = [str(item.get("id")) for item in records if not item.get("excluded")]
            if not_excluded:
                raise HTTPException(status_code=409, detail="Only detections explicitly excluded by a reviewer can be exported as hard negatives")
            technology_folder = module_type_folder_name(request.module_type)
            output_root = reject_linked_path_components(
                app_home, app_home / "negative_samples" / "hard_negatives" / technology_folder,
                label="Hard-negative output folder",
            )
            output_root.mkdir(parents=True, exist_ok=True)
            safe_run = re.sub(r"[^A-Za-z0-9_-]+", "_", request.run_id)[:64] or "run"
            output_dir = reject_linked_path_components(
                app_home, output_root / f"{safe_run}_{uuid.uuid4().hex[:8]}", label="Hard-negative batch folder"
            )
            result = export_excluded_detection_crops(
                records, output_dir, run_id=request.run_id, module_type=request.module_type
            )
            result["training_data_path"] = f"Training Data/Datasets/{technology_folder}"
            result["note"] = "Export is kept separate by PV technology and is not automatically added to another technology's training dataset."
            return result
        except HTTPException:
            raise
        except (StoreError, ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/v1/train/negative-samples")
    def list_negative_sample_sources() -> dict[str, Any]:
        try:
            sources = negative_sample_store().list_sources()
            return {"sources": sources, "image_count": sum(item["image_count"] for item in sources)}
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/v1/train/negative-samples/preview")
    def preview_negative_sample(request: NegativeSamplePreviewRequest) -> dict[str, Any]:
        try:
            from .negative_samples import preview_negative_source
            return preview_negative_source(request.path)
        except (ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/train/negative-samples/clip")
    def clip_negative_sample(request: NegativeSampleClipRequest) -> dict[str, Any]:
        try:
            result = negative_sample_store().clip_region(
                request.source_path, request.x, request.y, request.width, request.height,
                request.category, tile_orthomosaic=request.tile_orthomosaic,
                tile_width=request.tile_width, tile_height=request.tile_height, overlap=request.overlap,
            )
            sources = negative_sample_store().list_sources()
            result["sources"] = sources
            result["image_count"] = sum(item["image_count"] for item in sources)
            return result
        except (ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/train/negative-samples")
    def add_negative_sample_source(request: NegativeSampleAddRequest) -> dict[str, Any]:
        try:
            result = negative_sample_store().add_folder(request.path, request.category)
            return {"source": result, "sources": negative_sample_store().list_sources()}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.delete("/api/v1/train/negative-samples/{source_id}")
    def remove_negative_sample_source(source_id: str) -> dict[str, Any]:
        try:
            removed = negative_sample_store().remove(source_id)
            if not removed:
                raise HTTPException(status_code=404, detail="Negative-sample folder was not found")
            sources = negative_sample_store().list_sources()
            return {"removed": True, "sources": sources,
                    "image_count": sum(item["image_count"] for item in sources)}
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get("/api/v1/system/integrations")
    def integration_status(request: Request) -> dict[str, Any]:
        """Expose safe local setup information for the AI advisor and external MCP host."""
        import importlib.util

        from .ai_provider import configured_providers
        ai_providers = configured_providers()
        ai_configured = bool(ai_providers)
        try:
            ai_max_rpm = max(1, min(60, int(os.environ.get("SOLARPV_AI_MAX_RPM", "3") or 3)))
        except (TypeError, ValueError):
            ai_max_rpm = 3
        default_project = store.ensure_default_project()
        result: dict[str, Any] = {
            "ai_chat": {"configured": ai_configured,
                        "model": ai_providers[0].model if ai_configured else None,
                        "providers": [item.name for item in ai_providers],
                        "max_rpm": ai_max_rpm,
                        "default_project_id": default_project["id"]},
            "mcp": {"available": False, "external_client_required": True},
        }
        if deploy_mode == "desktop":
            try:
                sdk_installed = importlib.util.find_spec("mcp") is not None
            except (ImportError, ValueError):
                sdk_installed = False
            base_url = str(request.base_url).rstrip("/")
            package_root = Path(__file__).resolve().parents[1]
            mcp_installer = package_root / "Install_MCP_Components.bat"
            pip_cache_dir = app_home / "cache" / "pip"
            install_command = (
                f'cmd.exe /c ""{mcp_installer}""'
                if os.name == "nt" and mcp_installer.is_file()
                else f'"{sys.executable}" -m pip install -e "{package_root}[mcp]" --cache-dir "{pip_cache_dir}"'
            )
            result["mcp"] = {
                "available": sdk_installed,
                "external_client_required": True,
                "python": sys.executable,
                "app_home": str(app_home),
                "api_url": base_url,
                "pip_cache_dir": str(pip_cache_dir),
                "install_command": install_command,
            }
        else:
            result["mcp"]["reason"] = "MCP setup details are available only in local desktop mode."
        return result

    @app.get("/api/v1/system/mcp/status")
    def mcp_connection_status() -> dict[str, Any]:
        """Report live MCP stdio server processes launched by configured local MCP hosts."""
        if deploy_mode != "desktop":
            return {"available": False, "connected": False, "active_sessions": 0,
                    "message": "MCP host-session status is available in local desktop mode."}
        session_dir = app_home / "mcp_sessions"
        if not session_dir.exists():
            return {"available": True, "connected": False, "active_sessions": 0,
                    "message": "No MCP host session is currently detected."}
        try:
            reject_linked_path_components(app_home, session_dir, label="MCP session directory")
            if not is_real_directory(session_dir):
                raise PathBoundaryError("MCP session directory is not a real directory.")
            sessions: list[dict[str, str]] = []
            for marker in list(session_dir.iterdir())[:64]:
                if not re.fullmatch(r"[0-9]{1,10}-[0-9a-f]{32}\.json", marker.name):
                    continue
                try:
                    with open_regular_file_verified(marker) as stream:
                        record = json.loads(stream.read(4096).decode("utf-8"))
                    pid = int(record.get("pid", 0))
                    identity = str(record.get("process_identity", ""))
                    if pid > 0 and identity and process_identity_for_pid(pid) == identity:
                        sessions.append({"started_at": str(record.get("started_at", ""))[:40]})
                except (OSError, ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
                    continue
        except (OSError, PathBoundaryError) as exc:
            raise HTTPException(status_code=503, detail=f"MCP session status is unavailable: {exc}") from exc
        return {"available": True, "connected": bool(sessions), "active_sessions": len(sessions),
                "started_at": max((item["started_at"] for item in sessions), default=None),
                "message": ("MCP server process detected; protocol connection is managed by the external host."
                            if sessions else "No MCP host session is currently detected.")}

    @app.post("/api/v1/train/ai/attachments")
    async def upload_copilot_attachment(request: Request) -> dict[str, Any]:
        """Stream one image/raster into a private temporary folder for AI review and detection."""
        filename = __import__("urllib.parse", fromlist=["unquote"]).unquote(request.headers.get("x-filename", "")).strip()
        safe_name = Path(filename).name
        suffix = Path(safe_name).suffix.casefold()
        if not safe_name or safe_name != filename or suffix not in {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".btf"}:
            raise HTTPException(status_code=415, detail="Choose supported image files: JPG, PNG, BMP, WebP or GeoTIFF.")
        upload_root = app_home / "cache" / "ai_attachments"
        if is_link_or_reparse_point(app_home / "cache") or is_link_or_reparse_point(upload_root):
            raise HTTPException(status_code=409, detail="Co-Pilot attachment folder is unsafe.")
        upload_root.mkdir(parents=True, exist_ok=True)
        try:
            reject_linked_path_components(app_home, upload_root, label="Co-Pilot attachment folder")
        except PathBoundaryError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        sweep_copilot_attachments()
        attachment_id = uuid.uuid4().hex
        target = upload_root / f"{attachment_id}{suffix}"
        metadata = upload_root / f"{attachment_id}.json"
        total = 0
        maximum = 512 * 1024 * 1024
        try:
            with target.open("xb") as stream:
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > maximum:
                        raise HTTPException(status_code=413, detail="Each Co-Pilot attachment must be 512 MiB or smaller.")
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
            if total == 0:
                raise HTTPException(status_code=400, detail="The selected file is empty.")
            metadata.write_text(json.dumps({"id": attachment_id, "name": safe_name,
                                            "suffix": suffix, "size": total,
                                            "created_at": datetime.now(timezone.utc).isoformat()}), encoding="utf-8")
            return {"attachment_id": attachment_id, "name": safe_name, "size": total, "suffix": suffix}
        except HTTPException:
            target.unlink(missing_ok=True)
            raise
        except OSError as exc:
            target.unlink(missing_ok=True)
            metadata.unlink(missing_ok=True)
            raise HTTPException(status_code=507, detail=f"Could not save this Co-Pilot attachment: {exc}") from exc

    @app.delete("/api/v1/train/ai/attachments/{attachment_id}")
    def delete_copilot_attachment(attachment_id: str) -> dict[str, Any]:
        """Remove one chat attachment (used when the operator removes it from the chat)."""
        from .ai_attachments import delete_attachment
        if not re.fullmatch(r"[0-9a-f]{32}", attachment_id):
            raise HTTPException(status_code=422, detail="Invalid Co-Pilot attachment ID.")
        root = app_home / "cache" / "ai_attachments"
        if is_link_or_reparse_point(app_home / "cache") or is_link_or_reparse_point(root):
            raise HTTPException(status_code=409, detail="Co-Pilot attachment folder is unsafe.")
        return {"deleted_files": delete_attachment(root, attachment_id)}

    def build_effective_copilot_ui_context(raw_context: dict[str, str]) -> dict[str, str]:
        """Merge live browser UI selections on top of saved ui_state and settings defaults per key."""
        from .ai_copilot import sanitize_ui_context
        live = sanitize_ui_context(raw_context)
        det_settings = settings.get().get("DETECTION", {})
        try:
            saved = ui_state.get()
        except Exception:  # noqa: BLE001 - corrupt UI state must never break Co-Pilot chat
            saved = {}
        fallback: dict[str, str] = {
            "active_tab": saved.get("tab", ""),
            "weights_path": saved.get("p.weightsPath", ""),
            "module_type": saved.get("p.moduleType", ""),
            "mode": saved.get("p.inferMode", ""),
            "asset_path": saved.get("p.assetPath", ""),
            "raw_folder_path": saved.get("p.rawFolderPath", ""),
            "calibration_path": saved.get("p.calibrationPath", ""),
            "calibration_crs": saved.get("p.calibrationCrs", ""),
            "module_footprints_path": saved.get("p.moduleFootprintsPath", ""),
            "dataset_parent": saved.get("p.datasetParent", ""),
        }
        if "use_module_dimensions" not in live:
            raw_dims = saved.get("detect.moduleDimensions", "")
            if raw_dims:
                try:
                    parsed_dims = json.loads(raw_dims)
                    if isinstance(parsed_dims, dict) and parsed_dims.get("enabled") is True:
                        multiple = bool(parsed_dims.get("multiple"))
                        source_rows = (parsed_dims.get("rows") or [])[:20]
                        if not multiple:
                            source_rows = source_rows[:1]
                        rows = [
                            {"name": str(item.get("name") or f"Module set {idx + 1}").strip(),
                             "width_m": float(item["width_m"]),
                             "height_m": float(item["height_m"])}
                            for idx, item in enumerate(source_rows)
                            if isinstance(item, dict) and item.get("width_m") not in (None, "") and item.get("height_m") not in (None, "")
                        ]
                        if (multiple and len(rows) >= 2) or (not multiple and len(rows) == 1):
                            fallback["use_module_dimensions"] = "true"
                            fallback["multiple_module_dimensions"] = "true" if multiple else "false"
                            fallback["module_dimensions_json"] = json.dumps(rows)
                except (ValueError, TypeError, json.JSONDecodeError):
                    pass
        merged = sanitize_ui_context(fallback)
        merged.update(live)
        if "conf" not in merged and det_settings.get("Conf") is not None:
            merged["conf"] = str(det_settings["Conf"])
        if "iou" not in merged and det_settings.get("NMS_IOU") is not None:
            merged["iou"] = str(det_settings["NMS_IOU"])
        return sanitize_ui_context(merged)

    @app.get("/api/v1/train/ai/conversation/{conversation_id}")
    def get_ai_training_conversation(conversation_id: str) -> dict[str, Any]:
        """Restore a browser's bounded text-only Co-Pilot conversation."""
        try:
            normalized_id = str(uuid.UUID(conversation_id))
        except (TypeError, ValueError, AttributeError) as exc:
            raise HTTPException(status_code=422, detail="Invalid AI conversation identifier.") from exc
        return {"conversation_id": normalized_id, "messages": store.get_ai_chat_messages(normalized_id, limit=48),
                "retention": {"max_messages": 100, "max_age_days": 90}}

    @app.post("/api/v1/train/ai/chat")
    def ai_training_chat(request: AITrainingChatRequest) -> dict[str, Any]:
        """Use provider tool calls for read access; stage every mutation for UI approval."""
        from .ai_copilot import (TOOLS, READ_ONLY_TOOLS, apply_detection_context, apply_training_context,
                                 create_pending_action, describe_ui_context, resolve_setting_key,
                                 resolve_setting_section, tool_arguments, tool_name)
        from .ai_provider import AIProviderError, chat

        sweep_copilot_attachments(force=False)
        submitted_messages = [{"role": item.role, "content": item.content.strip()} for item in request.messages]
        if not submitted_messages or submitted_messages[-1]["role"] != "user":
            raise HTTPException(status_code=422, detail="The last chat message must be from the user.")
        conversation_id = None
        if request.conversation_id:
            try:
                conversation_id = str(uuid.UUID(request.conversation_id))
            except (TypeError, ValueError, AttributeError) as exc:
                raise HTTPException(status_code=422, detail="Invalid AI conversation identifier.") from exc
            # The database is authoritative for prior turns; the client submits only the new user turn.
            messages = store.get_ai_chat_messages(conversation_id, limit=47) + [submitted_messages[-1]]
        else:
            # Backward compatibility for older app UIs that still submit their complete short history.
            messages = submitted_messages
        if len(messages) > 48:
            messages = messages[-48:]
        ui_context = build_effective_copilot_ui_context(request.ui_context)
        # Only the operator's current message can override current Detect/Train UI selections.
        user_text = submitted_messages[-1]["content"]
        attachment_ids = list(dict.fromkeys(request.attachment_ids))
        if any(not re.fullmatch(r"[0-9a-f]{32}", item) for item in attachment_ids):
            raise HTTPException(status_code=422, detail="Invalid Co-Pilot attachment ID.")
        attachment_root = app_home / "cache" / "ai_attachments"
        attachment_parts: list[dict[str, Any]] = []
        attachment_descriptions: list[str] = []
        for attachment_id in attachment_ids:
            meta_path = attachment_root / f"{attachment_id}.json"
            try:
                with open_regular_file_verified(meta_path) as stream:
                    meta = json.loads(stream.read(8192).decode("utf-8"))
                extension = str(meta.get("suffix", ""))
                image_path = attachment_root / f"{attachment_id}{extension}"
                if extension not in {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".btf"}:
                    raise ValueError("Unsupported attachment type")
                reject_linked_path_components(app_home, image_path, label="Co-Pilot attachment")
                attachment_descriptions.append(f"{attachment_id}: {str(meta.get('name', 'image'))[:160]} ({int(meta.get('size', 0))} bytes)")
                if len(attachment_parts) < 4:
                    try:
                        import base64
                        from io import BytesIO
                        from PIL import Image
                        with open_regular_file_verified(image_path) as stream:
                            with Image.open(stream) as image:
                                image.thumbnail((1024, 1024))
                                buffer = BytesIO()
                                image.convert("RGB").save(buffer, format="JPEG", quality=80, optimize=True)
                        attachment_parts.append({"type": "image_url", "image_url": {
                            "url": "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")}})
                    except Exception:
                        # Large/unsupported raster formats remain usable for detection tools; omit vision preview.
                        pass
            except (OSError, ValueError, TypeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise HTTPException(status_code=404, detail=f"Co-Pilot attachment is missing or invalid: {exc}") from exc
        if attachment_ids:
            messages[-1]["content"] = [{"type": "text", "text": messages[-1]["content"] +
                                        "\n\nAttachments available to inspect and detect: " + "; ".join(attachment_descriptions)},
                                       *attachment_parts]
        if conversation_id:
            # Persist only the text the operator typed; attachment IDs and image bytes are not chat history.
            store.append_ai_chat_message(conversation_id, "user", user_text)
        try:
            system = {"role": "system", "content": (
                "You are SolarPV Co-Pilot. Use tools for real app state and actions; never claim an action happened "
                "unless its tool result confirms it. Read-only tools execute immediately. For every state-changing "
                "tool, SolarPV asks the operator to confirm before execution. Never invent IDs, paths, classes, "
                "or results. Valid settings sections are TRAINING, DETECTION, AI_COPILOT, GENERAL, PATHS, and UI; "
                "use list_settings or get_setting with section only (omit key) to inspect all settings in a section "
                "(e.g. TRAINING keys include Variant, BaseModel, RunName, Epochs, Batch, LR0, Patience, Optimizer, Device). "
                "For image changes, inspect detections first, identify the exact box and class, then propose a specific edit. "
                "Explain that adding a detection also records it as reviewed training feedback. "
                "Attached image previews are user-provided; local attachment IDs may be used by start_detection. "
                "Training jobs can be paused or resumed cooperatively at safe batch boundaries after explicit operator approval; you cannot edit application code. "
                + describe_ui_context(ui_context)
            )}
            response = chat([system, *messages], tools=TOOLS, max_tokens=1600, temperature=0.1)
        except AIProviderError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        results: list[dict[str, Any]] = []
        actions: list[dict[str, Any]] = []
        for call in (response.get("tool_calls") or [])[:5]:
            try:
                name = tool_name(call)
                arguments = tool_arguments(call)
                if name == "start_detection":
                    requested_ids = arguments.get("attachment_ids") or attachment_ids
                    if not isinstance(requested_ids, list) or any(value not in attachment_ids for value in requested_ids):
                        raise ValueError("Detection can only use attachments selected in the current chat turn.")
                    arguments["attachment_ids"] = requested_ids
                    arguments = apply_detection_context(arguments, ui_context, user_text,
                                                        has_attachments=bool(requested_ids))
                elif name == "start_training":
                    arguments = apply_training_context(arguments, ui_context, user_text)
                elif name == "change_setting":
                    sec = resolve_setting_section(arguments.get("section", ""))
                    key = resolve_setting_key(sec, arguments.get("key", ""), allow_secret=False)
                    arguments = {"section": sec, "key": key, "value": arguments.get("value")}
                if name in READ_ONLY_TOOLS:
                    value = execute_copilot_read(name, arguments)
                    results.append({"tool": name, "result": value})
                else:
                    inherited_fields = list(arguments.pop("_inherited", []) or [])
                    token = create_pending_action(name, arguments, ledger=ai_action_ledger)
                    actions.append({"token": token, "tool": name, "arguments": arguments,
                                    "inherited_fields": inherited_fields,
                                    "summary": copilot_action_summary(name, arguments, inherited_fields)})
            except (ValueError, StoreError, SettingsError, HTTPException) as exc:
                results.append({"tool": tool_name(call), "error": str(getattr(exc, "detail", exc))})
        reply_text = str(response.get("content") or "").strip()
        if not reply_text and results and not actions:
            reply_text = format_copilot_read_summary(results)
        if not reply_text and actions:
            reply_text = "Review the proposed action below before it runs."
        if conversation_id:
            if reply_text:
                store.append_ai_chat_message(conversation_id, "assistant", reply_text)
            if results and response.get("content"):
                summary = format_copilot_read_summary(results)
                if summary:
                    store.append_ai_chat_message(conversation_id, "assistant", "Read-only tool summary: " + summary)
            if actions:
                action_summary = "; ".join(str(item.get("summary") or item.get("tool")) for item in actions)
                store.append_ai_chat_message(conversation_id, "assistant", "Proposed action(s), awaiting approval: " + action_summary)
        return {"reply": reply_text, "tool_results": results,
                "pending_actions": actions, "provider": response.get("provider"),
                "fallback_used": bool(response.get("fallback")), "conversation_id": conversation_id}

    def format_copilot_read_summary(tool_results: list[dict[str, Any]]) -> str:
        """Build a readable assistant reply when a provider returns read-tool calls with empty content."""
        lines: list[str] = []
        for entry in tool_results:
            if entry.get("error"):
                lines.append(f"{entry.get('tool')}: {entry['error']}")
                continue
            tool = entry.get("tool")
            res = entry.get("result")
            if tool in {"get_setting", "list_settings"} and isinstance(res, dict):
                if "sections" in res and isinstance(res["sections"], dict):
                    for sec_id, sec_vals in res["sections"].items():
                        pairs = ", ".join(f"{k}={v}" for k, v in sec_vals.items())
                        lines.append(f"{sec_id}: {pairs}")
                elif "settings" in res and isinstance(res["settings"], dict):
                    pairs = ", ".join(f"{k}={v}" for k, v in res["settings"].items())
                    lines.append(f"{res.get('section')} settings: {pairs}")
                elif "key" in res:
                    lines.append(f"{res.get('section')}.{res.get('key')} = {res.get('value')}")
            elif tool == "list_jobs" and isinstance(res, list):
                lines.append(f"Found {len(res)} job(s)." if res else "No jobs recorded yet.")
            elif tool == "get_job" and isinstance(res, dict):
                lines.append(f"Job {res.get('job_id')} ({res.get('kind')}): {res.get('status')} — {res.get('message') or res.get('phase')}")
            elif tool == "list_detections" and isinstance(res, list):
                lines.append(f"Retrieved {len(res)} detection(s).")
        return "\n".join(lines) if lines else "Here is the requested SolarPV data."

    def execute_copilot_read(name: str, arguments: dict[str, Any]) -> Any:
        from .ai_copilot import resolve_setting_key, resolve_setting_section, sanitize_settings_section_values
        from .settings import FIELDS
        has_secret = bool(ai_secret is not None and ai_secret.has_value())
        if name == "list_settings":
            raw_sec = str(arguments.get("section") or "").strip()
            current = settings.get()
            if raw_sec and raw_sec not in {"*", "all", "ALL"}:
                section = resolve_setting_section(raw_sec)
                return {"section": section,
                        "settings": sanitize_settings_section_values(section, current.get(section, {}), has_secret_key=has_secret)}
            return {"sections": {
                sec_id: sanitize_settings_section_values(sec_id, current.get(sec_id, {}), has_secret_key=has_secret)
                for sec_id in FIELDS
            }}
        if name == "get_setting":
            raw_sec = str(arguments.get("section") or "").strip()
            raw_key = str(arguments.get("key") or "").strip()
            current = settings.get()
            if not raw_sec or raw_sec in {"*", "all", "ALL"}:
                return {"sections": {
                    sec_id: sanitize_settings_section_values(sec_id, current.get(sec_id, {}), has_secret_key=has_secret)
                    for sec_id in FIELDS
                }}
            section = resolve_setting_section(raw_sec)
            if not raw_key or raw_key in {"*", "all", "ALL"}:
                return {"section": section,
                        "settings": sanitize_settings_section_values(section, current.get(section, {}), has_secret_key=has_secret)}
            key = resolve_setting_key(section, raw_key, allow_secret=False)
            return {"section": section, "key": key, "value": current.get(section, {}).get(key)}
        if name == "list_jobs":
            jobs = []
            for project in store.list_projects():
                jobs.extend(store.list_project_records(project["id"], "jobs"))
            jobs.sort(key=lambda item: str(item.get("updated_at", "")), reverse=True)
            return [{"job_id": item.get("id"), "kind": item.get("kind"), "status": item.get("status"),
                     "phase": item.get("phase"), "message": item.get("message"),
                     "updated_at": item.get("updated_at")} for item in jobs[:30]]
        if name == "get_job":
            item = store.get_job_status(str(arguments.get("job_id", "")))
            if not item:
                raise ValueError("Job not found.")
            error = item.get("error") or {}
            if isinstance(error, dict):
                error = {key: str(value)[:2000] for key, value in error.items()
                         if key in {"type", "message", "exit_code"}}
                for key, value in list(error.items()):
                    error[key] = value.replace(str(app_home), "<APP_HOME>").replace(str(Path.home()), "<USER_HOME>")
            progress = item.get("progress") or {}
            return {"job_id": item.get("job_id"), "kind": item.get("kind"), "status": item.get("status"),
                    "phase": item.get("phase"), "message": item.get("message"), "progress": progress,
                    "error": error, "updated_at": item.get("updated_at")}
        if name == "list_detections":
            job = store.get_job(str(arguments.get("job_id", "")))
            if not job or job.get("kind") != "inference" or not job.get("run_id"):
                raise ValueError("Completed inference job not found.")
            limit = min(100, max(1, int(arguments.get("limit", 50))))
            return [{"id": item.get("id"), "asset_path": item.get("asset_path"),
                     "class_index": item.get("class_index"), "class_name": item.get("class_name"),
                     "confidence": item.get("confidence"), "polygon": item.get("polygon"),
                     "excluded": bool(item.get("excluded")), "review_status": item.get("review_status")}
                    for item in store.list_detections(job["run_id"], limit=limit, include_excluded=True)]
        raise ValueError("This read tool is not available.")

    def copilot_action_summary(name: str, arguments: dict[str, Any], inherited_fields: list[str] | None = None) -> str:
        labels = {"change_setting": "Change application setting", "start_training": "Start training",
                  "start_detection": "Start detection", "cancel_job": "Stop job", "reclassify_detection": "Reclassify detection",
                  "remove_detection": "Exclude detection", "add_detection": "Add detection and training sample",
                  }
        suffix = f" (inherited from UI: {', '.join(inherited_fields)})" if inherited_fields else ""
        return labels.get(name, "Approve SolarPV action") + suffix + ": " + json.dumps(arguments, ensure_ascii=False)[:1200]

    def execute_copilot_action(name: str, arguments: dict[str, Any]) -> Any:
        from .ai_copilot import resolve_setting_key, resolve_setting_section, sanitize_settings_section_values
        if name == "change_setting":
            section = resolve_setting_section(arguments.get("section", ""))
            key = resolve_setting_key(section, arguments.get("key", ""), allow_secret=False)
            updated = settings.update({section: {key: arguments.get("value")}})
            has_secret = bool(ai_secret is not None and ai_secret.has_value())
            return {"section": section, "key": key, "value": updated.get(section, {}).get(key),
                    "section_settings": sanitize_settings_section_values(section, updated.get(section, {}), has_secret_key=has_secret)}
        if name == "cancel_job":
            return cancel_persisted_job(str(arguments.get("job_id", "")))
        if name == "pause_job":
            return pause_training_job(str(arguments.get("job_id", "")))
        if name == "resume_job":
            return resume_training_job(str(arguments.get("job_id", "")))
        if name == "start_training":
            from .training_models import TrainRequest as CopilotTrainRequest
            request_value = CopilotTrainRequest(dataset_parent=str(arguments.get("dataset_parent", "")),
                                                epochs=arguments.get("epochs"), batch=arguments.get("batch"))
            return start_training(request_value)
        if name == "start_detection":
            from .inference import InferenceMode
            mode = str(arguments.get("mode") or ("standalone_thermal_batch" if arguments.get("raw_folder_path") else "orthomosaic_only"))
            asset_path, raw_folder_path = arguments.get("asset_path"), arguments.get("raw_folder_path")
            selected = arguments.get("attachment_ids") or []
            staged_root: Path | None = None
            try:
                if selected:
                    inputs_parent = app_home / "cache" / "ai_detection_inputs"
                    if is_link_or_reparse_point(app_home / "cache") or is_link_or_reparse_point(inputs_parent):
                        raise ValueError("Co-Pilot detection input folder is unsafe.")
                    candidate_root = inputs_parent / uuid.uuid4().hex
                    reject_linked_path_components(app_home, candidate_root, label="Co-Pilot detection input")
                    candidate_root.mkdir(parents=True, exist_ok=False)
                    staged_root = candidate_root
                    paths = []
                    for attachment_id in selected:
                        if not re.fullmatch(r"[0-9a-f]{32}", str(attachment_id)):
                            raise ValueError("Invalid attachment ID for detection.")
                        meta_path = app_home / "cache" / "ai_attachments" / f"{attachment_id}.json"
                        with open_regular_file_verified(meta_path) as stream:
                            metadata = json.loads(stream.read(8192).decode("utf-8"))
                        suffix = str(metadata.get("suffix", "")).casefold()
                        if suffix not in {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".btf"}:
                            raise ValueError("Unsupported image attachment for detection.")
                        source = app_home / "cache" / "ai_attachments" / f"{attachment_id}{suffix}"
                        target = staged_root / (str(attachment_id) + suffix)
                        copy_regular_file_verified(source, target, max_bytes=512 * 1024 * 1024)
                        paths.append(target)
                    if len(paths) == 1 and paths[0].suffix.casefold() in {".tif", ".tiff", ".btf"}:
                        mode, asset_path, raw_folder_path = "orthomosaic_only", str(paths[0]), None
                    else:
                        mode, asset_path, raw_folder_path = "standalone_thermal_batch", None, str(staged_root)
                extra: dict[str, Any] = {}
                try:
                    if arguments.get("conf") is not None:
                        extra["conf"] = float(arguments["conf"])
                except (TypeError, ValueError):
                    raise ValueError("Invalid confidence threshold.")
                try:
                    if arguments.get("iou") is not None:
                        extra["iou"] = float(arguments["iou"])
                except (TypeError, ValueError):
                    raise ValueError("Invalid NMS IoU threshold.")
                if arguments.get("use_module_dimensions"):
                    extra["use_module_dimensions"] = True
                    extra["multiple_module_dimensions"] = bool(arguments.get("multiple_module_dimensions"))
                    extra["module_dimensions"] = arguments.get("module_dimensions") or []
                if mode == "orthomosaic_with_raw_fallback":
                    extra["calibration_path"] = arguments.get("calibration_path") or None
                    extra["calibration_crs"] = arguments.get("calibration_crs") or None
                if mode != "standalone_thermal_batch":
                    extra["module_footprints_path"] = arguments.get("module_footprints_path") or None
                request_value = DetectRequest(mode=mode, module_type=str(arguments.get("module_type", "other")),
                                              asset_path=asset_path, raw_folder_path=raw_folder_path,
                                              weights_path=str(arguments.get("weights_path", "")), **extra)
                return run_detection(request_value)
            except Exception:
                if staged_root is not None:
                    shutil.rmtree(staged_root, ignore_errors=True)
                raise
        def _validate_obb_polygon(raw_poly: Any) -> list[list[float]]:
            if not isinstance(raw_poly, list) or len(raw_poly) != 4:
                raise ValueError("Detection polygon must contain exactly four [x, y] points.")
            clean_poly: list[list[float]] = []
            for pt in raw_poly:
                if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                    raise ValueError("Each polygon vertex must be a finite [x, y] coordinate pair.")
                x_val, y_val = float(pt[0]), float(pt[1])
                if not (math.isfinite(x_val) and math.isfinite(y_val)):
                    raise ValueError("Polygon coordinates must be finite numbers.")
                clean_poly.append([x_val, y_val])
            return clean_poly

        if name == "reclassify_detection":
            job_id, detection_id = str(arguments.get("job_id", "")), str(arguments.get("detection_id", ""))
            job = store.get_job(job_id)
            context = store.get_detection_inference_context(detection_id)
            if not job or job.get("kind") != "inference" or not context or context["job_id"] != job_id:
                raise ValueError("Detection does not belong to this inference job.")
            matches = store.list_detections_by_ids(job["run_id"], [detection_id])
            if not matches:
                raise ValueError("Detection is no longer available.")
            item = matches[0]
            poly = _validate_obb_polygon(item.get("polygon"))
            return edit_detection(job_id, detection_id, DetectionEditRequest(
                asset_path=str(item["asset_path"]), class_index=int(arguments["class_index"]),
                polygon=poly))
        if name == "remove_detection":
            job = store.get_job(str(arguments.get("job_id", "")))
            detection_id = str(arguments.get("detection_id", ""))
            context = store.get_detection_inference_context(detection_id)
            if not job or not context or context["job_id"] != job.get("job_id"):
                raise ValueError("Detection does not belong to this inference job.")
            return store.set_detection_excluded(detection_id, True)
        if name == "add_detection":
            job_id = str(arguments.get("job_id", ""))
            job = store.get_job(job_id)
            if not job or job.get("kind") != "inference":
                raise ValueError("Completed inference job not found.")
            raw_asset = str(arguments.get("asset_path") or "").strip()
            if not raw_asset:
                raise ValueError("asset_path is required to add a detection.")
            asset_candidate = Path(raw_asset).expanduser()
            if is_link_or_reparse_point(asset_candidate) or not asset_candidate.is_file():
                raise ValueError("asset_path must refer to a valid non-symlink image file.")
            poly = _validate_obb_polygon(arguments.get("polygon"))
            return add_reviewed_missed_issue(job_id, ReviewedMissedIssueRequest(
                asset_path=str(asset_candidate.resolve()), annotation_id="man-" + uuid.uuid4().hex,
                class_index=int(arguments["class_index"]), polygon=poly,
                notes=str(arguments.get("notes", "AI-assisted manual detection; user approved."))))
        if name == "propose_code_patch":
            raise ValueError("Code patch generation is not enabled in this build.")
        raise ValueError("This action is not available.")

    @app.post("/api/v1/train/ai/actions/execute")
    def execute_copilot_action_route(request: AICopilotActionRequest) -> dict[str, Any]:
        from .ai_copilot import consume_pending_action
        if request.confirmed is not True:
            raise HTTPException(status_code=400, detail="Explicit approval is required.")
        pending = consume_pending_action(request.action_token, ledger=ai_action_ledger)
        if pending is None:
            raise HTTPException(status_code=404, detail="Action expired or was already used. Ask the Co-Pilot again.")
        name, arguments = pending
        try:
            return {"tool": name, "result": execute_copilot_action(name, arguments)}
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Could not complete {name}: {exc}") from exc

    @app.post("/api/v1/train/ai/actions/decline")
    def decline_copilot_action_route(request: AICopilotDeclineRequest) -> dict[str, Any]:
        from .ai_copilot import discard_pending_action
        declined = discard_pending_action(request.action_token, ledger=ai_action_ledger)
        if declined:
            sweep_copilot_attachments(force=True)
        return {"declined": declined}

    @app.post("/api/v1/train/ai/recommendations", status_code=201)
    def request_ai_training_recommendation(request: AITrainingRecommendationRequest) -> dict[str, Any]:
        """Generate and persist a bounded recommendation; this endpoint never starts training."""
        from .ai_training import AITrainingError, create_training_recommendation

        default_project = store.ensure_default_project()
        if request.project_id != default_project["id"]:
            raise HTTPException(status_code=422, detail="AI training guidance currently supports the default training project only.")
        try:
            data_yaml = Path(request.data_yaml).expanduser().resolve(strict=True)
            summary, recommendation = create_training_recommendation(
                data_yaml, request.current_config, allowed_root=hosted_data_root,
            )
            recommendation_id = uuid.uuid4().hex
            record = store.create_ai_training_recommendation(
                recommendation_id, default_project["id"], summary["dataset_fingerprint"],
                "openai-compatible", os.environ.get("SOLARPV_AI_MODEL", ""),
                {"data_yaml": str(data_yaml), "configuration": recommendation, "dataset_summary": summary},
            )
        except AITrainingError as exc:
            status = 503 if "SOLARPV_AI_API_KEY" in str(exc) or "provider failed" in str(exc) else 422
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        except StoreError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"recommendation_id": recommendation_id, "status": record["status"],
                "dataset_summary": summary, "recommendation": recommendation,
                "requires_confirmation": True}

    @app.post("/api/v1/train/ai/start", status_code=202)
    def start_ai_recommended_training(request: AITrainingStartRequest) -> dict[str, Any]:
        """Start a saved AI recommendation only after an explicit confirmation."""
        from .ai_training import AITrainingError, summarize_dataset, validate_recommendation

        if request.confirmed is not True:
            raise HTTPException(status_code=400, detail="Explicit confirmation is required before AI-recommended training starts.")
        record = store.get_ai_training_recommendation(request.recommendation_id)
        if record is None or record.get("status") != "proposed":
            raise HTTPException(status_code=409, detail="Recommendation is missing, already used, or no longer available.")
        if record.get("project_id") != store.ensure_default_project()["id"]:
            raise HTTPException(status_code=403, detail="Recommendation belongs to a different training project.")
        saved = record.get("recommendation") or {}
        try:
            data_yaml = Path(str(saved["data_yaml"])).resolve(strict=True)
            summary = summarize_dataset(data_yaml, allowed_root=hosted_data_root)
            if summary["dataset_fingerprint"] != record.get("dataset_fingerprint"):
                raise HTTPException(status_code=409, detail="Dataset changed since the recommendation was created; request new guidance.")
            config = validate_recommendation(saved["configuration"])
        except (KeyError, TypeError, AITrainingError) as exc:
            raise HTTPException(status_code=422, detail=f"Saved AI recommendation is invalid: {exc}") from exc
        training_request = TrainRequest(data_yaml=str(data_yaml), **{
            key: config[key] for key in ("epochs", "batch", "imgsz_h", "imgsz_w")
        })
        start_handler = getattr(app.state, "start_training_handler", None)
        if not callable(start_handler):
            raise HTTPException(status_code=503, detail="Training handler is unavailable.")
        result = start_handler(training_request)
        job_id = str(result.get("job_id") or "")
        if not job_id:
            raise HTTPException(status_code=500, detail="Training handler returned no job id; recommendation was not marked started.")
        store.update_ai_training_recommendation(request.recommendation_id, status="started", job_id=job_id)
        return {**result, "recommendation_id": request.recommendation_id,
                "ai_recommendation_status": "started"}

    @app.post("/api/v1/train/prepare")
    def prepare_training_dataset(request: PrepareDatasetRequest) -> dict[str, Any]:
        from .training import TrainingDataError, prepare_virtual_dataset

        try:
            negative_images = negative_sample_store().collect_images()
            review_yamls = []
            if request.include_reviewed_missed_issues:
                from .annotation import list_review_dataset_yamls
                project = store.ensure_default_project()
                review_root = app_home / "reviewed_missed_issues" / project["id"]
                review_yamls = list_review_dataset_yamls(review_root)
                if not review_yamls:
                    raise TrainingDataError(
                        "Include Reviewed Missed Issues is enabled, but no reviewer-drawn missed issues have been saved yet. "
                        "Use Detect & Review → existing Draw Box tool → Add to Reviewed Missed Issues first."
                    )
            result = prepare_virtual_dataset(
                request.parent_dir,
                app_home / "cache" / "datasets",
                validation_fraction=request.validation_fraction,
                seed=request.seed,
                split_strategy=request.split_strategy,
                negative_samples=negative_images,
                training_only_yamls=review_yamls,
            )
            result["reviewed_missed_issues_included"] = bool(review_yamls)
            result["reviewed_missed_issue_dataset_yamls"] = [str(path) for path in review_yamls]
            return result
        except (TrainingDataError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/v1/train/live-metrics")
    def live_training_metrics() -> dict[str, Any]:
        """Return the current run state and latest results.csv rows while Ultralytics is training."""
        from .training import TrainingDataError, read_run_metrics

        snapshot = get_training_snapshot()
        run_dir = snapshot.get("run_dir")
        if not run_dir:
            return snapshot
        try:
            metrics = read_run_metrics(run_dir)
        except (TrainingDataError, OSError):
            metrics = {"run_name": snapshot.get("run_name"), "run_dir": run_dir,
                       "columns": [], "rows": [], "final": {}, "metadata": {}, "metrics_available": False}
        return {**snapshot, "metrics": metrics}

    @app.get("/api/v1/train/runs")
    def training_runs() -> list[dict[str, Any]]:
        from .training import list_training_runs

        saved = settings.get()["TRAINING"]
        try:
            runs_dir = resolve_configured_runs_dir(saved.get("RunsDir"))
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return list_training_runs(runs_dir)

    @app.get("/api/v1/train/metrics")
    def training_metrics(run_name: str = Query(..., min_length=1, max_length=160)) -> dict[str, Any]:
        from .training import TrainingDataError, read_run_metrics

        saved = settings.get()["TRAINING"]
        try:
            runs_dir = resolve_configured_runs_dir(saved.get("RunsDir"))
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        candidate = resolve_within_root(runs_dir, run_name, label="Training run path", must_exist=False)
        if candidate.parent != runs_dir or not candidate.is_dir():
            raise HTTPException(status_code=404, detail="Training run was not found")
        try:
            return read_run_metrics(candidate)
        except TrainingDataError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def normalize_legacy_virtual_dataset_request(request: TrainRequest) -> TrainRequest:
        """Replace legacy temporary virtual-merge YAML paths with their durable source parent.

        This runs both before a worker is launched and again inside the worker. It
        protects new requests, queued requests and jobs recovered after a restart
        from depending on a disposable cache folder.
        """
        if request.dataset_parent or not request.data_yaml:
            return request
        candidate = Path(request.data_yaml).expanduser().resolve()
        cache_root = (app_home / "cache" / "datasets").resolve()
        try:
            relative = candidate.relative_to(cache_root)
        except ValueError:
            return request
        if (candidate.name.casefold() != "data.yaml" or len(relative.parts) != 2
                or not relative.parts[0].casefold().startswith("virtual_merge_")):
            return request
        from .training import TrainingDataError, infer_dataset_parent_from_prepared_summary
        try:
            source_parent = infer_dataset_parent_from_prepared_summary(request.prepared_dataset_summary)
        except TrainingDataError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        logging.warning(
            "Normalizing legacy virtual dataset request for job: cache_yaml=%s source_parent=%s",
            candidate, source_parent,
        )
        return request.model_copy(update={"dataset_parent": str(source_parent), "data_yaml": None})

    def launch_training_worker(request: TrainRequest) -> dict[str, Any]:
        """Run the existing training handler in a dedicated child process."""
        import subprocess
        import sys

        # Convert legacy cache YAMLs to durable source parents before persisting
        # the worker context. A queued/restarted worker must never depend on a
        # disposable virtual_merge directory.
        request = normalize_legacy_virtual_dataset_request(request)
        if not app.state.training_run_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="A training run is already active. Wait for it to finish before starting another.")
        job_id = uuid.uuid4().hex
        run_id = None
        project = None
        context_path = None
        worker_log = None
        process = None
        supervisor_started = False
        try:
            project = store.ensure_default_project()
            try:
                run_id = store.create_training_run_job_if_idle(job_id, project["id"], request.model_dump())
            except StoreError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            app.state.active_training_job_id = job_id
            worker_dir = app_home / "cache" / "training_workers"
            if (is_link_or_reparse_point(app_home / "cache")
                    or is_link_or_reparse_point(worker_dir)):
                raise OSError("Training worker directory cannot be a symbolic link or Windows reparse point.")
            worker_dir.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(app_home, worker_dir, label="Training worker directory")
            context_path = worker_dir / f"{job_id}.json"
            cancel_file = worker_dir / f"{job_id}.cancel"
            pause_file = worker_dir / f"{job_id}.pause"
            temporary_context = context_path.with_suffix(".json.tmp")
            if any(is_link_or_reparse_point(item) for item in (context_path, temporary_context, cancel_file, pause_file)):
                raise OSError("Training worker context/cancellation path cannot be a link or reparse point.")
            context = {
                "database_path": str(database_path), "app_home": str(app_home),
                "project_id": project["id"], "run_id": run_id, "job_id": job_id,
                "cancel_file": str(cancel_file.resolve()),
                "pause_file": str(pause_file.resolve()),
                "request": request.model_dump(),
            }
            # Create the private worker context exclusively so a pre-existing path
            # cannot redirect this write through a link or reparse point.
            context_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            context_fd = os.open(str(temporary_context), context_flags, 0o600)
            with os.fdopen(context_fd, "w", encoding="utf-8") as context_stream:
                context_stream.write(json.dumps(context, ensure_ascii=False, indent=2))
                context_stream.flush()
                os.fsync(context_stream.fileno())
            os.replace(temporary_context, context_path)
            logs_dir = app_home / "logs"
            if is_link_or_reparse_point(logs_dir):
                raise OSError("Training worker log directory cannot be a link or Windows reparse point.")
            logs_dir.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(app_home, logs_dir, label="Training worker log directory")
            worker_log = logs_dir / f"training_worker_{job_id}.log"
            if is_link_or_reparse_point(worker_log):
                raise OSError("Training worker log file cannot be a link or Windows reparse point.")
            package_root = Path(__file__).resolve().parents[1]
            worker_script = package_root / "run_training_worker.py"
            if not worker_script.is_file():
                raise RuntimeError(f"Training worker launcher is missing: {worker_script}")
            environment = os.environ.copy()
            environment["SOLARPV_HOME"] = str(app_home)
            existing_pythonpath = environment.get("PYTHONPATH", "")
            environment["PYTHONPATH"] = str(package_root) + (os.pathsep + existing_pythonpath if existing_pythonpath else "")
            creationflags = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                if os.name == "nt" else 0
            )
            with worker_log.open("a", encoding="utf-8") as log_handle:
                process = subprocess.Popen(
                    [sys.executable, str(worker_script), "--context", str(context_path)],
                    cwd=str(package_root), env=environment, stdin=subprocess.DEVNULL,
                    stdout=log_handle, stderr=subprocess.STDOUT, creationflags=creationflags,
                    start_new_session=(os.name != "nt"), close_fds=True,
                )
                try:
                    store.attach_worker_process(
                        job_id, "training_process", process.pid, process_identity_for_pid(process.pid),
                        metadata={"worker_log": str(worker_log.resolve()),
                                  "request_file": str(context_path.resolve()),
                                  "cancel_file": str(cancel_file.resolve()),
                                  "pause_file": str(pause_file.resolve())},
                    )
                except Exception as attach_error:
                    # A worker whose PID/identity was not saved must not remain orphaned.
                    try:
                        process.terminate()
                        process.wait(timeout=10)
                    except Exception:
                        try:
                            process.kill()
                            process.wait(timeout=5)
                        except Exception:
                            logging.exception("Could not stop unattached training worker %s", process.pid)
                    try:
                        store.update_job(job_id, status="failed", phase="worker_attach_failed",
                                         message="Could not attach the training worker to its persistent job record.",
                                         error={"type": type(attach_error).__name__, "message": str(attach_error)})
                    except Exception:
                        logging.exception("Could not persist training worker attachment failure for %s", job_id)
                    raise RuntimeError("Could not attach the training worker to its persistent job record.") from attach_error

            # Do not keep the browser's POST request open for the duration of a
            # potentially multi-hour training run. The supervisor owns the child
            # lifecycle and the browser polls the durable job record separately.
            def supervise_training_worker() -> None:
                try:
                    exit_code = process.wait()
                    latest = store.get_job_status(job_id)
                    if latest is None:
                        logging.error("Training worker %s exited but its persistent job record is missing", job_id)
                        return
                    if latest.get("status") in {"queued", "running", "cancelling"}:
                        cancelling = latest.get("status") == "cancelling" or latest.get("phase") == "cancelling"
                        if cancelling:
                            store.update_job(
                                job_id, status="cancelled", phase="cancelled",
                                message="Training worker stopped after a cancellation request.",
                            )
                        else:
                            detail = f"Training worker exited with code {exit_code} before recording a terminal state."
                            store.update_job(
                                job_id, status="failed", phase="worker_failed", message=detail,
                                error={"type": "WorkerExit", "message": detail, "exit_code": exit_code},
                            )
                except Exception as supervise_error:
                    logging.exception("Could not supervise training worker %s", job_id)
                    try:
                        latest = store.get_job_status(job_id)
                        if latest and latest.get("status") in {"queued", "running", "cancelling"}:
                            store.update_job(
                                job_id, status="failed", phase="worker_supervision_failed",
                                message="Training worker supervision failed.",
                                error={"type": type(supervise_error).__name__, "message": str(supervise_error)},
                            )
                    except Exception:
                        logging.exception("Could not persist training supervision failure for %s", job_id)
                finally:
                    for cleanup_path in (context_path, Path(temporary_context), Path(cancel_file), Path(pause_file)):
                        try:
                            if cleanup_path is not None and not is_link_or_reparse_point(cleanup_path):
                                cleanup_path.unlink(missing_ok=True)
                        except OSError:
                            logging.warning("Could not clean training worker file %s", cleanup_path, exc_info=True)
                    if getattr(app.state, "active_training_job_id", None) == job_id:
                        app.state.active_training_job_id = None
                    try:
                        app.state.training_run_lock.release()
                    except RuntimeError:
                        pass

            threading.Thread(
                target=supervise_training_worker, daemon=True,
                name=f"training-supervisor-{job_id[:8]}",
            ).start()
            supervisor_started = True
            return {
                "job_id": job_id, "run_id": run_id, "project_id": project["id"],
                "worker_pid": process.pid, "status": "queued",
                "worker_log": str(worker_log.resolve()) if worker_log else None,
            }
        except HTTPException:
            raise
        except Exception as exc:
            if process is not None and process.poll() is None:
                try:
                    process.terminate()
                    process.wait(timeout=10)
                except Exception:
                    try:
                        process.kill()
                        process.wait(timeout=5)
                    except Exception:
                        logging.exception("Could not reap failed training worker %s", process.pid)
            if run_id:
                try:
                    store.update_job(job_id, status="failed", phase="worker_failed",
                                     message="Could not start or supervise the training worker.",
                                     error={"type": type(exc).__name__, "message": str(exc)})
                except Exception:
                    logging.exception("Could not persist failed training worker launch")
            raise HTTPException(status_code=500, detail=f"Could not start isolated training worker: {exc}") from exc
        finally:
            if not supervisor_started:
                for cleanup_path in (context_path, Path(temporary_context) if "temporary_context" in locals() else None,
                                     Path(cancel_file) if "cancel_file" in locals() else None,
                                     Path(pause_file) if "pause_file" in locals() else None):
                    try:
                        if cleanup_path is not None and not is_link_or_reparse_point(cleanup_path):
                            cleanup_path.unlink(missing_ok=True)
                    except OSError:
                        logging.warning("Could not clean failed training worker file %s", cleanup_path, exc_info=True)
                if getattr(app.state, "active_training_job_id", None) == job_id:
                    app.state.active_training_job_id = None
                    if app.state.training_run_lock.locked():
                        app.state.training_run_lock.release()

    @app.post("/api/v1/train", status_code=202)
    def start_training(request: TrainRequest) -> dict[str, Any]:
        # Validate a directly selected dataset YAML before creating a persistent job
        # or spawning a worker. Without this preflight, malformed class taxonomies
        # were accepted with HTTP 202 and only failed asynchronously in the child,
        # leaving the UI to report a queued/running job for an invalid request.
        # The worker repeats the full validation below; this is an early API guard,
        # not a replacement for the worker-side trust boundary.
        if getattr(app.state, "training_worker_context", None) is None:
            request = normalize_legacy_virtual_dataset_request(request)
            if not request.dataset_parent and request.data_yaml:
                from .training import TrainingDataError, _safe_yaml_load, _class_names
                from .config import ConfigError, validate_class_names

                dataset_yaml = Path(request.data_yaml).expanduser().resolve()
                if not dataset_yaml.is_file():
                    raise HTTPException(
                        status_code=422,
                        detail=f"Standalone dataset YAML does not exist: {dataset_yaml}",
                    )
                try:
                    dataset_config = _safe_yaml_load(dataset_yaml)
                    dataset_class_names = _class_names(dataset_config, dataset_yaml)
                    validate_class_names(dataset_class_names, source=f"dataset YAML {dataset_yaml}")
                except (TrainingDataError, ConfigError) as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
            return launch_training_worker(request)

        # Recovered jobs may contain a request serialized by an earlier release.
        # Normalize it again before any cache-path validation or trainer setup.
        request = normalize_legacy_virtual_dataset_request(request)
        from .yolo26_obb import YOLO26OBBAdapter, YOLO26OBBConfig, YOLO26OBBError
        from .training import (TrainingDataError, read_run_metrics, prepare_virtual_dataset,
                               infer_dataset_parent_from_prepared_summary, _safe_yaml_load, _class_names)
        from .config import class_map_from_names, validate_class_names

        if not app.state.training_run_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="A training run is already active. Wait for it to finish before starting another.")
        run_name = ""
        log_path: Path | None = None
        run_dir: Path | None = None
        virtual_dataset_dir: Path | None = None
        preview_dataset_dir: Path | None = None
        virtual_dataset_manifest: dict[str, Any] | None = None
        lineage_source_records: list[dict[str, Any]] = []
        auto_clear_dataset_cache = True
        cache_cleanup: dict[str, Any] = {"enabled": False, "cleared": False}
        try:
            worker_context = app.state.training_worker_context
            training_project = next(
                (item for item in store.list_projects() if item["id"] == worker_context.get("project_id")), None
            )
            if training_project is None:
                raise StoreError("The training worker project no longer exists")
            training_run_id = str(worker_context.get("run_id") or "")
            training_job_id = str(worker_context.get("job_id") or "")
            persistent_job = store.get_job(training_job_id)
            if not training_run_id or not persistent_job or persistent_job.get("run_id") != training_run_id:
                raise StoreError("The training worker context does not match its persistent run/job record")
            app.state.active_training_job_id = training_job_id
        except Exception as exc:
            app.state.training_run_lock.release()
            raise HTTPException(status_code=500, detail=f"Could not attach to persistent training record: {exc}") from exc

        def cleanup_virtual_dataset_cache() -> dict[str, Any]:
            """Remove only this request's preview and run-owned virtual datasets."""
            if not auto_clear_dataset_cache:
                return {"enabled": False, "cleared": False,
                        "reason": "Automatic dataset-cache cleanup is disabled in settings."}
            cache_root = app_home / "cache" / "datasets"
            cache_root.mkdir(parents=True, exist_ok=True)
            cache_root = cache_root.resolve(strict=True)
            targets = []
            if virtual_dataset_dir is not None:
                targets.append(("training", virtual_dataset_dir))
            if preview_dataset_dir is not None and preview_dataset_dir != virtual_dataset_dir:
                targets.append(("preview", preview_dataset_dir))
            if not targets:
                return {"enabled": True, "cleared": False,
                        "reason": "No generated virtual dataset cache was associated with this run."}
            cleared: list[str] = []
            missing: list[str] = []
            errors: list[str] = []
            preserved_for_other_jobs: list[str] = []
            # A preview cache can be referenced by an older queued, interrupted,
            # or restart-recovered request. Never remove a directory while another
            # retryable job record still points into it. New requests are normalized
            # to the original dataset parent, but this protects legacy records too.
            referenced_by_other_jobs: set[Path] = set()
            try:
                other_jobs = store.list_project_records(training_project["id"], "jobs")
            except Exception:
                other_jobs = []
                logging.exception("Could not inspect persisted jobs before dataset-cache cleanup; preserving caches")
                # Fail closed: cleanup is deferred if reference inspection fails.
                return {"enabled": True, "cleared": False,
                        "reason": "Cache cleanup deferred because other persisted job references could not be checked."}
            for other_job in other_jobs:
                if str(other_job.get("id") or other_job.get("job_id") or "") == training_job_id:
                    continue
                if str(other_job.get("status") or "").casefold() not in {"queued", "running", "cancelling", "interrupted"}:
                    continue
                request_data = other_job.get("request") if isinstance(other_job.get("request"), dict) else {}
                progress_data = other_job.get("progress") if isinstance(other_job.get("progress"), dict) else {}
                possible_refs = (
                    request_data.get("prepared_dataset_dir"),
                    request_data.get("data_yaml"),
                    progress_data.get("virtual_dataset_dir"),
                    progress_data.get("virtual_dataset_yaml"),
                )
                for raw_ref in possible_refs:
                    if not raw_ref:
                        continue
                    try:
                        reference = Path(str(raw_ref)).expanduser().resolve()
                    except (OSError, RuntimeError, ValueError):
                        continue
                    ref_dir = reference.parent if reference.name.casefold() == "data.yaml" else reference
                    if ref_dir.parent == cache_root and ref_dir.name.startswith("virtual_merge_"):
                        referenced_by_other_jobs.add(ref_dir)
            for label, raw_target in targets:
                try:
                    target = resolve_within_root(
                        cache_root, raw_target, label=f"{label.title()} virtual dataset", must_exist=False
                    )
                except PathBoundaryError as exc:
                    errors.append(f"{label}: {exc}")
                    continue
                if target.parent != cache_root or not target.name.startswith("virtual_merge_"):
                    errors.append(f"{label}: path is not a direct generated virtual-merge child")
                    continue
                if target in referenced_by_other_jobs:
                    preserved_for_other_jobs.append(str(target))
                    continue
                if not target.exists():
                    missing.append(str(target))
                    continue
                try:
                    shutil.rmtree(target)
                    cleared.append(str(target))
                except OSError as cleanup_error:
                    errors.append(f"{label}: {cleanup_error}")
            return {
                "enabled": True,
                "cleared": bool(cleared),
                "paths": cleared,
                "missing_paths": missing,
                "preserved_for_other_jobs": preserved_for_other_jobs,
                "reason": "; ".join(errors) if errors else None,
            }

        def persist_training_dataset_lineage() -> dict[str, Any]:
            """Link verified source folders, reviewed corrections and negative samples to this run."""
            linked_sources = 0
            linked_reviewed = 0
            linked_negatives = 0
            source_metadata: list[dict[str, Any]] = []
            review_root = (app_home / "reviewed_missed_issues" / training_project["id"]).resolve()
            for source_record in lineage_source_records:
                source_dir = Path(str(source_record.get("dataset") or "")).expanduser().resolve()
                source_yaml = Path(str(source_record.get("yaml") or "")).expanduser().resolve()
                if source_record.get("reviewed_missed_issues"):
                    # Reuse the existing project-level Reviewed Missed Issues record.
                    existing = next((item for item in store.list_project_records(training_project["id"], "datasets")
                                     if Path(str(item.get("path") or "")).resolve() == review_root), None)
                    review_dataset_id = (str(existing["id"]) if existing else store.register_dataset(
                        training_project["id"], "Reviewed Missed Issues", review_root,
                        taxonomy_profile=dataset_class_map.profile,
                        summary={"kind": "reviewed_missed_issues", "training_only": True},
                    ))
                    store.link_run_dataset(
                        training_run_id, review_dataset_id, role="reviewed_missed_issues",
                        metadata={"training_only": True, "source_dataset": str(source_dir),
                                  "source_yaml": str(source_yaml),
                                  "image_count": int(source_record.get("images", 0) or 0),
                                  "active_classes": list(source_record.get("active_classes") or [])},
                    )
                    linked_reviewed += 1
                else:
                    source_dataset_id = store.register_dataset(
                        training_project["id"], source_dir.name or "Training source dataset", source_dir,
                        taxonomy_profile=dataset_class_map.profile,
                        summary={"source_yaml": str(source_yaml),
                                 "training_only": bool(source_record.get("training_only", False)),
                                 "split": source_record.get("split"),
                                 "active_classes": list(source_record.get("active_classes") or []),
                                 "image_count": int(source_record.get("images", 0) or 0)},
                    )
                    store.link_run_dataset(
                        training_run_id, source_dataset_id, role="source",
                        metadata={"source_yaml": str(source_yaml), "split": source_record.get("split"),
                                  "active_classes": list(source_record.get("active_classes") or []),
                                  "image_count": int(source_record.get("images", 0) or 0)},
                    )
                    linked_sources += 1
                source_metadata.append({"dataset": str(source_dir), "yaml": str(source_yaml),
                                        "reviewed_missed_issues": bool(source_record.get("reviewed_missed_issues")),
                                        "split": source_record.get("split")})

            if virtual_dataset_manifest:
                for negative_source in virtual_dataset_manifest.get("negative_sources") or []:
                    if not isinstance(negative_source, dict) or not negative_source.get("folder"):
                        continue
                    negative_dir = Path(str(negative_source["folder"])).expanduser().resolve()
                    if not negative_dir.is_dir():
                        continue
                    negative_dataset_id = store.register_dataset(
                        training_project["id"], negative_dir.name or "Negative Samples", negative_dir,
                        taxonomy_profile=dataset_class_map.profile,
                        summary={"kind": "negative_samples", "category": negative_source.get("category"),
                                 "image_count": int(negative_source.get("images", 0) or 0)},
                    )
                    store.link_run_dataset(
                        training_run_id, negative_dataset_id, role="negative_samples",
                        metadata={"category": negative_source.get("category"),
                                  "image_count": int(negative_source.get("images", 0) or 0)},
                    )
                    linked_negatives += 1
            return {"source_datasets_linked": linked_sources,
                    "reviewed_missed_issue_sources_linked": linked_reviewed,
                    "negative_sample_sources_linked": linked_negatives,
                    "sources": source_metadata}

        update_training_snapshot(status="preparing", run_name=None, run_dir=None, metrics=None,
                                 started_utc=None, ended_utc=None, error=None, cache_cleanup=None)
        try:
            # New GUI clients submit the durable source parent, never a temporary
            # virtual_merge data.yaml. Older clients may still submit only the cached
            # YAML. If that cache has expired, reconstruct the parent from the source
            # records in the server-generated preparation summary and build a fresh merge.
            dataset_parent_value = str(request.dataset_parent or "").strip() or None
            data_yaml_value = str(request.data_yaml or "").strip() or None
            dataset_summary = request.prepared_dataset_summary or {}
            if dataset_parent_value and data_yaml_value:
                raise ValueError("Provide either the real dataset parent folder or a standalone data.yaml, not both")
            if not dataset_parent_value and not data_yaml_value:
                raise ValueError("Select the real source dataset parent folder and click Scan & prepare before training")
            if not dataset_parent_value and data_yaml_value:
                candidate_yaml = Path(data_yaml_value).expanduser().resolve()
                if not candidate_yaml.is_file():
                    raise TrainingDataError(
                        f"Dataset YAML does not exist: {candidate_yaml}. If this was a prepared virtual merge, "
                        "rescan the original Datasets parent folder; the app cannot safely infer an unrelated "
                        "standalone YAML path."
                    )

            all_saved_settings = settings.get()
            saved = all_saved_settings["TRAINING"]
            auto_clear_dataset_cache = bool(
                all_saved_settings.get("PATHS", {}).get("AutoClearDatasetCacheAfterRun", True)
            )
            if request.params:
                from .settings import coerce

                for key, value in request.params.items():
                    if key not in FIELDS["TRAINING"]:
                        raise SettingsError(f"Unknown training setting: {key}")
                    saved[key] = coerce(FIELDS["TRAINING"][key], value)

            if dataset_parent_value:
                selected_parent = Path(dataset_parent_value).expanduser().resolve()
                cache_parent = (app_home / "cache" / "datasets").resolve()
                is_cache_path = False
                try:
                    selected_parent.relative_to(cache_parent)
                    is_cache_path = True
                except ValueError:
                    pass
                if is_cache_path or selected_parent.name.casefold().startswith("virtual_merge_"):
                    raise TrainingDataError(
                        "A temporary virtual_merge cache folder was selected as the dataset source. "
                        "Select the original Datasets parent folder (for example, Training Data\\Datasets) instead; "
                        "the app will generate a fresh virtual merge for this run."
                    )
                dataset_parent_value = str(selected_parent)
                # The UI preview is disposable. Validate its path only for cleanup;
                # training always receives a fresh run-owned virtual dataset.
                if request.prepared_dataset_dir:
                    try:
                        cache_root = app_home / "cache" / "datasets"
                        cache_root.mkdir(parents=True, exist_ok=True)
                        cache_root = cache_root.resolve(strict=True)
                        preview_dataset_dir = resolve_within_root(
                            cache_root, request.prepared_dataset_dir, label="Prepared preview dataset", must_exist=False
                        )
                        if preview_dataset_dir.parent != cache_root or not preview_dataset_dir.name.startswith("virtual_merge_"):
                            raise TrainingDataError("Prepared preview dataset path is outside the generated dataset cache")
                        if not preview_dataset_dir.exists():
                            preview_dataset_dir = None
                    except PathBoundaryError as exc:
                        raise TrainingDataError("Prepared preview dataset path is invalid or outside the application cache") from exc
                include_reviewed = bool(
                    request.include_reviewed_missed_issues
                    or dataset_summary.get("reviewed_missed_issues_included", False)
                )
                review_yamls = []
                if include_reviewed:
                    from .annotation import list_review_dataset_yamls
                    review_root = app_home / "reviewed_missed_issues" / training_project["id"]
                    review_yamls = list_review_dataset_yamls(review_root)
                    if not review_yamls:
                        raise TrainingDataError(
                            "Include Reviewed Missed Issues is enabled, but no reviewed missed-issue datasets are available. "
                            "Save the reviewed corrections first, then scan the dataset again."
                        )
                prepared = prepare_virtual_dataset(
                    dataset_parent_value,
                    app_home / "cache" / "datasets",
                    validation_fraction=request.validation_fraction,
                    seed=request.split_seed,
                    split_strategy=request.split_strategy,
                    negative_samples=negative_sample_store().collect_images(),
                    training_only_yamls=review_yamls,
                )
                prepared["reviewed_missed_issues_included"] = bool(review_yamls)
                prepared["reviewed_missed_issue_dataset_yamls"] = [str(path) for path in review_yamls]
                data_yaml = Path(prepared["data_yaml"]).resolve()
                virtual_dataset_dir = Path(prepared["dataset_dir"]).resolve()
                dataset_summary = prepared
                # Persist the durable source parent and the job-owned cache path so
                # diagnostics/recovery never mistake the temporary YAML for source data.
                current_job = store.get_job(training_job_id) or {}
                job_progress = dict(current_job.get("progress") or {})
                job_progress.update({
                    "dataset_source_parent": str(dataset_parent_value),
                    "virtual_dataset_dir": str(virtual_dataset_dir),
                    "virtual_dataset_yaml": str(data_yaml),
                    "virtual_dataset_owner_job_id": training_job_id,
                })
                store.update_job(training_job_id, progress=job_progress,
                                 phase="dataset_prepared",
                                 message="Fresh virtual training dataset prepared from the selected source folder.")
            else:
                data_yaml = Path(str(data_yaml_value)).expanduser().resolve()
                if not data_yaml.is_file():
                    raise TrainingDataError(
                        f"Standalone dataset YAML does not exist: {data_yaml}. Browse to the original data.yaml or select its dataset parent folder."
                    )
                dataset_summary = dataset_summary or {"data_yaml": str(data_yaml), "virtual_merge": False}
                if request.prepared_dataset_dir:
                    # Legacy prepared cache path remains supported only while it exists.
                    try:
                        cache_root = resolve_within_root(
                            app_home, Path("cache") / "datasets", label="Dataset cache root", must_exist=True
                        )
                        candidate_dir = resolve_within_root(
                            cache_root, request.prepared_dataset_dir, label="Prepared dataset path", must_exist=True
                        )
                        data_yaml = resolve_within_root(
                            candidate_dir, data_yaml, label="Prepared dataset YAML", must_exist=True
                        )
                    except PathBoundaryError as exc:
                        raise TrainingDataError(
                            "Prepared virtual dataset cache has expired or is outside the application cache. "
                            "Select the real dataset parent folder and scan again."
                        ) from exc
                    if candidate_dir.parent != cache_root or not candidate_dir.name.startswith("virtual_merge_") or not candidate_dir.is_dir() or not data_yaml.is_file():
                        raise TrainingDataError("Prepared virtual dataset cache has expired or is invalid; select the real dataset parent and scan again")
                    virtual_dataset_dir = candidate_dir
                    dataset_summary.update({"virtual_merge": True, "dataset_dir": str(candidate_dir),
                                            "data_yaml": str(data_yaml), "positive_source_images_copied": False})
                else:
                    # Older callers sometimes sent only the temporary data.yaml, without
                    # the parent directory field. Recognize an extant app-owned cache so
                    # its manifest/lineage and run-scoped cleanup are still applied.
                    try:
                        cache_root = app_home / "cache" / "datasets"
                        cache_root.mkdir(parents=True, exist_ok=True)
                        cache_root = cache_root.resolve(strict=True)
                        cached_yaml = resolve_within_root(
                            cache_root, data_yaml, label="Legacy virtual dataset YAML", must_exist=True
                        )
                        if (cached_yaml.name.casefold() == "data.yaml"
                                and cached_yaml.parent.parent == cache_root
                                and cached_yaml.parent.name.startswith("virtual_merge_")):
                            virtual_dataset_dir = cached_yaml.parent
                            dataset_summary.update({"virtual_merge": True,
                                                     "dataset_dir": str(virtual_dataset_dir),
                                                     "data_yaml": str(cached_yaml),
                                                     "positive_source_images_copied": False})
                            data_yaml = cached_yaml
                    except PathBoundaryError:
                        # External standalone YAMLs are intentionally allowed outside the app cache.
                        pass

            # Record a real split only for application-prepared virtual datasets; an external YAML
            # may define its own split and must not be mislabeled as image-level or source-folder.
            split_strategy_used = (
                str(dataset_summary.get("split_strategy", request.split_strategy))
                if dataset_summary.get("virtual_merge") else "external_data_yaml"
            )

            # The virtual dataset manifest is server-generated and stored beside the
            # validated cached data.yaml. Use it as the source of truth for lineage;
            # never trust a source-folder list supplied by the browser.
            if virtual_dataset_dir is not None:
                manifest_path = resolve_within_root(
                    virtual_dataset_dir, "dataset_manifest.json",
                    label="Prepared dataset manifest", must_exist=True,
                )
                if manifest_path.is_symlink() or not manifest_path.is_file():
                    raise TrainingDataError("Prepared virtual dataset manifest is missing or unsafe; scan the dataset again.")
                try:
                    virtual_dataset_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise TrainingDataError(f"Prepared virtual dataset manifest is invalid: {exc}") from exc
                if not isinstance(virtual_dataset_manifest, dict) or not isinstance(virtual_dataset_manifest.get("sources"), list):
                    raise TrainingDataError("Prepared virtual dataset manifest has no valid source lineage list.")
                lineage_source_records = [item for item in virtual_dataset_manifest["sources"] if isinstance(item, dict)]
                review_root = (app_home / "reviewed_missed_issues" / training_project["id"]).resolve()
                for source_record in lineage_source_records:
                    source_dir = Path(str(source_record.get("dataset") or "")).expanduser().resolve()
                    source_yaml = Path(str(source_record.get("yaml") or "")).expanduser().resolve()
                    if not source_dir.is_dir() or not source_yaml.is_file():
                        raise TrainingDataError(
                            f"A source dataset referenced by the prepared manifest is missing: {source_record.get('dataset')}"
                        )
                    try:
                        source_yaml.relative_to(source_dir)
                    except ValueError as exc:
                        raise TrainingDataError("A source dataset YAML points outside its source dataset folder.") from exc
                    if source_record.get("reviewed_missed_issues"):
                        if not source_record.get("training_only"):
                            raise TrainingDataError("Reviewed Missed Issues must remain training-only and cannot enter validation.")
                        try:
                            source_dir.relative_to(review_root)
                        except ValueError as exc:
                            raise TrainingDataError("Reviewed Missed Issues source path is outside this project's reviewed dataset folder.") from exc
                dataset_summary = {
                    **dataset_summary,
                    "sources": lineage_source_records,
                    "reviewed_missed_issues_included": any(bool(item.get("reviewed_missed_issues")) for item in lineage_source_records),
                    "reviewed_missed_issues_images": int(virtual_dataset_manifest.get("reviewed_missed_issues_images", 0) or 0),
                    "negative_sources": list(virtual_dataset_manifest.get("negative_sources") or []),
                }

            # The model output width and class semantics must exactly match the dataset YAML.
            # Never silently train a 4-class model against the full 41-class QC taxonomy.
            dataset_config = _safe_yaml_load(data_yaml)
            if not dataset_summary.get("training_gsd"):
                from .gsd import load_dataset_gsd, summarize_training_gsd
                standalone_gsd = load_dataset_gsd(data_yaml, dataset_config)
                if standalone_gsd:
                    dataset_summary["training_gsd"] = summarize_training_gsd([
                        {"dataset_dir": data_yaml.parent, "yaml_path": data_yaml, "gsd": standalone_gsd}
                    ])
            dataset_class_names = _class_names(dataset_config, data_yaml)
            validate_class_names(dataset_class_names, source=f"dataset YAML {data_yaml}")
            dataset_class_map = class_map_from_names(dataset_class_names)

            over = training_overrides(saved)
            # Preserve the resolved device even when Resume replaces the ordinary
            # Ultralytics overrides with its checkpoint-resume argument.
            training_device = over.get("device", "cpu")
            effective_workers = resolve_training_workers(saved, training_device)
            variant = request.variant or saved["Variant"]
            from .yolo26_obb import SUPPORTED_VARIANTS
            if variant not in SUPPORTED_VARIANTS:
                raise YOLO26OBBError(
                    f"Unsupported model variant {variant!r}. Choose one of: {', '.join(SUPPORTED_VARIANTS)}."
                )
            epochs = request.epochs or int(over.get("epochs", saved["Epochs"]))
            batch = request.batch or int(over.get("batch", saved["Batch"]))
            over.pop("epochs", None)
            over.pop("batch", None)

            runs_dir = resolve_configured_runs_dir(saved["RunsDir"])
            runs_dir.mkdir(parents=True, exist_ok=True)
            base_name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(saved["RunName"] or "pv_yolo26m_obb"))
            if base_name == "pv_yolo26m_obb":
                base_name = f"pv_{variant.replace('-', '_')}"
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
            resume_dir: Path | None = None
            if saved["ResumeFromLast"]:
                candidates = [
                    item for item in runs_dir.iterdir()
                    if item.is_dir() and item.name.startswith(base_name)
                    and (item / "weights" / "last.pt").is_file()
                ]
                if not candidates:
                    raise YOLO26OBBError(
                        f"Cannot resume: no run beginning '{base_name}' with weights/last.pt was found in {runs_dir}"
                    )
                resume_dir = max(candidates, key=lambda item: item.stat().st_mtime)
                run_name = resume_dir.name
            else:
                run_name = f"{base_name}_{stamp}"
            run_dir = runs_dir / run_name
            log_dir = app_home / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / f"training_{run_name}_{stamp}.log"

            weights = None
            if resume_dir is not None:
                weights = resume_dir / "weights" / "last.pt"
                over = {"resume": True}
            elif saved["FineTune"]:
                if not saved["BaseModel"]:
                    raise YOLO26OBBError("Fine-tune is on but no Base model weights file is set")
                weights = saved["BaseModel"]

            cfg = YOLO26OBBConfig(
                variant=variant,
                imgsz=(request.imgsz_h, request.imgsz_w),
                rect=bool(saved["Rect"]),
                seed=int(over.get("seed", 42)),
            )
            adapter = YOLO26OBBAdapter(
                cfg,
                class_map=dataset_class_map,
                model_yaml_dir=app_home / "cache" / "model_yamls",
            )
            adapter.build_model(weights=weights)
            if weights is not None:
                checkpoint_names = adapter.class_names
                if checkpoint_names != dataset_class_names:
                    raise YOLO26OBBError(
                        "Selected checkpoint does not match the complete configured QC taxonomy in exact order. "
                        "Legacy four-class checkpoints and reordered/custom checkpoints are unsupported; "
                        "train a new model with the v2.1.1 dataset YAML."
                    )
            over.pop("rect", None)
            over.pop("seed", None)
            over.pop("amp", None)
            over.pop("workers", None)

            root_logger = logging.getLogger()
            file_handler = logging.FileHandler(log_path, encoding="utf-8")
            file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
            root_logger.addHandler(file_handler)
            started_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
            hardware_metadata: dict[str, Any] = {}
            try:
                import torch
                hardware_metadata["torch_version"] = str(torch.__version__)
                hardware_metadata["cuda_runtime_version"] = str(torch.version.cuda or "")
                hardware_metadata["cuda_available"] = bool(torch.cuda.is_available())
                if torch.cuda.is_available() and training_device != "cpu":
                    device_index = int(training_device) if isinstance(training_device, (int, str)) and str(training_device).isdigit() else torch.cuda.current_device()
                    properties = torch.cuda.get_device_properties(device_index)
                    hardware_metadata.update({
                        "gpu_name": str(properties.name),
                        "gpu_total_memory_bytes": int(properties.total_memory),
                        "gpu_compute_capability": f"{properties.major}.{properties.minor}",
                    })
            except Exception as hardware_exc:
                hardware_metadata["hardware_probe_error"] = str(hardware_exc)[:400]

            initial_metadata = {
                **hardware_metadata,
                "run_name": run_name, "variant": variant, "started_utc": started_utc,
                "data_yaml": str(data_yaml.resolve()), "dataset_parent": str(dataset_parent_value or ""),
                "dataset": dataset_summary,
                "training_gsd": dataset_summary.get("training_gsd"),
                "epochs_requested": epochs, "batch": batch,
                "optimizer_requested": str(over.get("optimizer", saved.get("Optimizer", "auto"))),
                "training_device": str(training_device),
                "amp_enabled": bool(saved.get("AMP", False)),
                "workers_effective": int(effective_workers),
                "workers_auto": bool(saved.get("AutoWorkers", True)),
                "workers_manual_setting": int(saved.get("Workers", 0) or 0),
                "deterministic": bool(saved.get("Deterministic", True)),
                "cache_setting": str(saved.get("Cache", "False")),
                "split_strategy": split_strategy_used,
                "image_size_hw": [request.imgsz_h, request.imgsz_w],
                "class_map_hash": dataset_class_map.hash,
                "class_map_schema_version": dataset_class_map.schema_version,
                "class_map_profile": dataset_class_map.profile,
                "num_classes": len(dataset_class_map.model_by_index),
                "run_dir": str(run_dir.resolve()),
                "install_folder": str(app_home), "status": "running",
            }
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "run_metadata.json").write_text(
                __import__("json").dumps(initial_metadata, indent=2), encoding="utf-8"
            )
            update_training_snapshot(
                status="running", run_name=run_name, run_dir=str(run_dir.resolve()),
                started_utc=started_utc, ended_utc=None, error=None,
                epochs_requested=epochs, variant=variant,
                auto_clear_dataset_cache=auto_clear_dataset_cache, cache_cleanup=None,
            )
            def publish_training_pause_state(state: str) -> None:
                """Persist cooperative pause acknowledgement from the worker process."""
                try:
                    current_job = store.get_job_status(training_job_id)
                    if not current_job or current_job.get("status") not in {"queued", "running"}:
                        return
                    progress = dict(current_job.get("progress") or {})
                    progress.update({
                        "pause_state": state,
                        "pause_updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    })
                    if state == "paused":
                        phase, message = "paused", "Training is paused safely between batches."
                    elif state == "running":
                        phase, message = "training", "Training resumed after the pause request."
                    elif state == "cancelling":
                        phase, message = "cancelling", "Cancellation requested while training was paused."
                    else:
                        phase, message = "training_control_error", "A training control signal became unsafe; stopping this run."
                    store.update_job(training_job_id, phase=phase, message=message, progress=progress)
                    update_training_snapshot(status=("paused" if state == "paused" else "running"),
                                             pause_state=state)
                except Exception:
                    logging.exception("Could not persist training pause state %s for %s", state, training_job_id)

            try:
                with log_path.open("a", encoding="utf-8") as log_handle, redirect_stdout(log_handle), redirect_stderr(log_handle):
                    adapter.train(
                        data_yaml,
                        epochs=epochs,
                        batch=batch,
                        project=str(runs_dir),
                        name=run_name,
                        # run_name contains microseconds and run_dir is pre-created for live metadata.
                        # exist_ok=True keeps Ultralytics writing to the exact directory polled by the API.
                        exist_ok=True,
                        **over,
                        amp=bool(saved.get("AMP", False)),
                        workers=effective_workers,
                        cancel_file=(app.state.training_worker_context or {}).get("cancel_file"),
                        pause_file=(app.state.training_worker_context or {}).get("pause_file"),
                        on_pause_state=publish_training_pause_state,
                    )
            finally:
                root_logger.removeHandler(file_handler)
                file_handler.close()

            run_dir.mkdir(parents=True, exist_ok=True)
            if log_path.is_file():
                shutil.copy2(log_path, run_dir / "training.log")
            cancel_file_value = (app.state.training_worker_context or {}).get("cancel_file")
            cancellation_requested = bool(cancel_file_value and Path(cancel_file_value).is_file())
            if cancellation_requested:
                ended_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
                try:
                    partial_metrics = read_run_metrics(run_dir)
                except Exception:
                    partial_metrics = None
                cache_cleanup = cleanup_virtual_dataset_cache()
                cancelled_metadata = {**initial_metadata, "ended_utc": ended_utc, "status": "cancelled",
                                      "cancellation_requested": True, "partial_metrics_available": bool(partial_metrics)}
                (run_dir / "run_metadata.json").write_text(
                    __import__("json").dumps(cancelled_metadata, indent=2), encoding="utf-8"
                )
                dataset_record_path = request.dataset_parent or str(data_yaml)
                dataset_id = store.register_dataset(
                    training_project["id"], Path(dataset_record_path).name or "Training dataset",
                    dataset_record_path, taxonomy_profile=dataset_class_map.profile,
                    summary={**dataset_summary, "class_count": len(dataset_class_map.model_by_index),
                             "class_map_hash": dataset_class_map.hash, "split_strategy": split_strategy_used},
                )
                store.link_run_dataset(training_run_id, dataset_id, role="training",
                                       metadata={"split_strategy": split_strategy_used,
                                                 "cancelled": True, "data_yaml": str(data_yaml)})
                dataset_lineage = persist_training_dataset_lineage()
                cancelled_result = {"status": "cancelled", "run_name": run_name,
                                    "run_dir": str(run_dir.resolve()), "dataset_id": dataset_id,
                                    "partial_metrics": partial_metrics, "cache_cleanup": cache_cleanup,
                                    "dataset_lineage": dataset_lineage,
                                    "cancellation_requested": True}
                store.update_job(training_job_id, status="cancelled", phase="cancelled",
                                 message="Training stopped at a safe batch/epoch boundary.", result=cancelled_result)
                update_training_snapshot(status="cancelled", run_name=run_name, run_dir=str(run_dir.resolve()),
                                         ended_utc=ended_utc, metrics=partial_metrics,
                                         cache_cleanup=cache_cleanup, error=None)
                return {**cancelled_result, "job_id": training_job_id, "run_id": training_run_id,
                        "project_id": training_project["id"], "started_utc": started_utc,
                        "ended_utc": ended_utc}
            trainer = getattr(adapter.model, "trainer", None)
            optimizer_object = getattr(trainer, "optimizer", None)
            # Ultralytics keeps args.optimizer as the requested value (often "auto").
            # Record the actual instantiated optimizer class instead, including Auto resolution.
            actual_optimizer = (
                type(optimizer_object).__name__
                if optimizer_object is not None
                else str(over.get("optimizer", saved.get("Optimizer", "auto")))
            )
            best_weights = run_dir / "weights" / "best.pt"
            model_copy = None
            if best_weights.is_file():
                models_dir = app_home / "models"
                models_dir.mkdir(parents=True, exist_ok=True)
                model_target = models_dir / f"{run_name}_best.pt"
                shutil.copy2(best_weights, model_target)
                model_copy = str(model_target.resolve())
            metadata = {
                "run_name": run_name,
                "variant": variant,
                "started_utc": started_utc,
                "ended_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "status": "completed",
                "data_yaml": str(data_yaml.resolve()),
                "dataset_parent": str(dataset_parent_value or ""),
                "model_config_yaml": str(adapter.generated_yaml_path) if adapter.generated_yaml_path else None,
                "dataset": dataset_summary,
                "epochs_requested": epochs,
                "batch": batch,
                "optimizer_requested": str(over.get("optimizer", saved.get("Optimizer", "auto"))),
                "optimizer_resolved": actual_optimizer,
                "split_strategy": split_strategy_used,
                "image_size_hw": [request.imgsz_h, request.imgsz_w],
                "num_classes": len(dataset_class_map.model_by_index),
                "class_map_schema_version": dataset_class_map.schema_version,
                "class_map_profile": dataset_class_map.profile,
                "class_map_hash": dataset_class_map.hash,
                "run_dir": str(run_dir.resolve()),
                "model_copy": model_copy,
                "install_folder": str(app_home),
            }
            (run_dir / "run_metadata.json").write_text(__import__("json").dumps(metadata, indent=2), encoding="utf-8")
            metrics = read_run_metrics(run_dir)
            cache_cleanup = cleanup_virtual_dataset_cache()
            ended_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
            dataset_record_path = request.dataset_parent or str(data_yaml)
            dataset_id = store.register_dataset(
                training_project["id"], Path(dataset_record_path).name or "Training dataset",
                dataset_record_path, taxonomy_profile=dataset_class_map.profile,
                summary={**dataset_summary, "class_count": len(dataset_class_map.model_by_index),
                         "class_map_hash": dataset_class_map.hash,
                         "split_strategy": split_strategy_used},
            )
            store.link_run_dataset(
                training_run_id, dataset_id, role="training",
                metadata={"split_strategy": split_strategy_used,
                          "class_map_hash": dataset_class_map.hash,
                          "data_yaml": str(Path(data_yaml).resolve())},
            )
            dataset_lineage = persist_training_dataset_lineage()
            model_artifact = Path(model_copy) if model_copy else (best_weights if best_weights.is_file() else run_dir / "weights" / "last.pt")
            model_id = None
            if model_artifact.is_file():
                model_id = store.register_model_version(
                    training_project["id"], model_artifact.stem, model_artifact,
                    framework="ultralytics-yolo26-obb", variant=variant, dataset_id=dataset_id,
                    taxonomy_profile=dataset_class_map.profile, class_map_sha256=dataset_class_map.hash,
                    metadata={"training_run_id": training_run_id, "training_job_id": training_job_id,
                              "optimizer_requested": str(over.get("optimizer", saved.get("Optimizer", "auto"))),
                              "optimizer_resolved": actual_optimizer, "split_strategy": split_strategy_used,
                              "num_classes": len(dataset_class_map.model_by_index),
                              "training_gsd": dataset_summary.get("training_gsd"),
                              "run_metadata_path": str((run_dir / "run_metadata.json").resolve())},
                )
                store.link_run_model(training_run_id, model_id, output_path=run_dir)
            training_result = {"run_name": run_name, "run_dir": str(run_dir.resolve()),
                               "model_id": model_id, "dataset_id": dataset_id,
                               "model_path": model_copy, "metrics": metrics,
                               "variant": variant, "optimizer_requested": str(over.get("optimizer", saved.get("Optimizer", "auto"))),
                               "optimizer_resolved": actual_optimizer, "split_strategy": split_strategy_used,
                               "dataset_lineage": dataset_lineage}
            store.update_job(training_job_id, status="completed", phase="completed",
                             message="Training completed.", result=training_result)
            update_training_snapshot(
                status="completed", run_name=run_name, run_dir=str(run_dir.resolve()),
                ended_utc=ended_utc, metrics=metrics, cache_cleanup=cache_cleanup, error=None,
            )
            return {
                "status": "completed",
                "run_id": training_run_id,
                "job_id": training_job_id,
                "project_id": training_project["id"],
                "dataset_id": dataset_id,
                "model_id": model_id,
                "variant": variant,
                "optimizer_requested": str(over.get("optimizer", saved.get("Optimizer", "auto"))),
                "optimizer_resolved": actual_optimizer,
                "split_strategy": split_strategy_used,
                "epochs": epochs,
                "run_name": run_name,
                "run": str(run_dir.resolve()),
                "model_path": model_copy,
                "model_config_yaml": str(adapter.generated_yaml_path) if adapter.generated_yaml_path else None,
                "log_path": str((run_dir / "training.log").resolve()) if (run_dir / "training.log").is_file() else str(log_path.resolve()),
                "metrics": metrics,
                "cache_cleanup": cache_cleanup,
                "started_utc": started_utc,
                "ended_utc": ended_utc,
            }
        except Exception as exc:
            cache_cleanup = cleanup_virtual_dataset_cache()
            update_training_snapshot(
                status="failed", run_name=run_name or None,
                run_dir=str(run_dir.resolve()) if run_dir is not None else None,
                ended_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                error=f"{type(exc).__name__}: {exc}", cache_cleanup=cache_cleanup,
            )
            if log_path is not None:
                try:
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    with log_path.open("a", encoding="utf-8") as handle:
                        handle.write(f"\nTRAINING ERROR: {type(exc).__name__}: {exc}\n")
                except OSError:
                    logging.warning("Could not append the training failure to log %s", log_path, exc_info=True)
            try:
                store.update_job(training_job_id, status="failed", phase="failed",
                                 message="Training failed.", error={"type": type(exc).__name__, "message": str(exc)})
            except Exception:
                logging.exception("Could not persist failed training job %s", training_job_id)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        finally:
            if getattr(app.state, "active_training_job_id", None) == training_job_id:
                app.state.active_training_job_id = None
            if app.state.training_run_lock.locked():
                app.state.training_run_lock.release()

    app.state.start_training_handler = start_training

    @app.post("/api/v1/dataset/make")
    def make_dataset(request: MakeDatasetRequest) -> dict[str, Any]:
        from .dataset_builder import DatasetBuildError, build_dataset_from_geojson

        try:
            from .module_types import module_type_folder_name
            technology_folder = module_type_folder_name(request.module_type)
            technology_output = Path(request.out_dir).expanduser() / technology_folder
            return build_dataset_from_geojson(
                request.tif_path,
                request.geojson_path,
                technology_output,
                tile_width=request.tile_width,
                tile_height=request.tile_height,
                overlap=request.overlap,
                min_area_px=request.min_area_px,
                geojson_crs=request.geojson_crs,
                include_background_tiles=request.include_background_tiles,
                map_selected_classes_to_hotspot=request.map_selected_classes_to_hotspot,
                module_type=request.module_type,
                grayscale_mirror_parent=Path(request.out_dir).expanduser() / "gray scale" / technology_folder,
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/dataset/make-folder")
    def make_dataset_from_folder(request: MakeDatasetFolderRequest) -> dict[str, Any]:
        """Build one independently validated training dataset per paired subfolder."""
        from .dataset_builder import DatasetBuildError, build_datasets_from_folder

        try:
            return build_datasets_from_folder(
                request.source_root, request.out_dir,
                tile_width=request.tile_width, tile_height=request.tile_height,
                overlap=request.overlap, min_area_px=request.min_area_px,
                geojson_crs=request.geojson_crs,
                map_selected_classes_to_hotspot=request.map_selected_classes_to_hotspot,
                module_type=request.module_type,
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/browse")
    def browse_path(request: BrowseRequest) -> dict[str, str]:
        start = request.initial_dir if request.initial_dir and Path(request.initial_dir).is_dir() else ""
        try:
            return {"path": run_native_dialog(request.kind, request.title, start)}
        except DialogUnavailable as exc:
            raise HTTPException(status_code=500, detail=f"Browse dialog failed: {exc}") from exc

    @app.post("/api/v1/system/module-footprints/inspect")
    def inspect_module_footprints(request: ModuleFootprintsInspectRequest) -> dict[str, Any]:
        """Validate an individual-PV-module polygon layer before starting inference."""
        try:
            from .module_association import inspect_module_footprint_file
            return inspect_module_footprint_file(request.path)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Module-footprint layer is invalid: {exc}") from exc

    @app.get("/api/v1/system/folder-path")
    def get_application_folder_path() -> dict[str, Any]:
        return {"path": str(app_home), "restart_required": False}

    @app.post("/api/v1/system/folder-path")
    def change_application_folder_path(request: ChangeFolderRequest) -> dict[str, Any]:
        """Save a manually entered data/environment path for the next launch."""
        selected = request.path.strip()
        if not selected:
            raise HTTPException(status_code=422, detail="Enter an application folder path")
        target = Path(selected).expanduser()
        if not target.is_absolute():
            raise HTTPException(status_code=422, detail="The application folder must be an absolute path")
        try:
            target.mkdir(parents=True, exist_ok=True)
            # Verify that the chosen folder can store app data and a private Python environment.
            with tempfile.NamedTemporaryFile(prefix=".solarpv-write-check-", dir=target, delete=True):
                pass
            version_file, shared_file = installation_path_state_files()
            atomic_write_path(version_file, str(target.resolve()))
            atomic_write_path(shared_file, str(target.resolve()))
        except OSError as exc:
            raise HTTPException(status_code=422, detail=f"The application folder is not writable: {exc}") from exc
        return {
            "path": str(target.resolve()),
            "restart_required": True,
            "current_path": str(app_home),
            "data_moved": False,
            "message": "The folder path is saved for the next launch. Existing data was not moved; keep the previous folder until you have copied anything you still need.",
        }

    @app.get("/api/v1/detection/classes")
    def detection_classes(weights_path: str | None = Query(default=None, max_length=2048)) -> dict[str, Any]:
        """Return canonical class metadata without loading model weights."""
        from .config import load_class_map

        if weights_path:
            weights = Path(weights_path).expanduser()
            if not weights.is_file():
                raise HTTPException(status_code=404, detail=f"Model weights were not found: {weights}")
        cmap = load_class_map()
        return {"classes": [{"index": i, "name": c["name"],
                             "display_name": c["display_name"],
                             "class_id": c["class_id"], "group": c.get("group", "issues"),
                             "color": c.get("color", "#f97316")}
                            for i, c in sorted(cmap.model_by_index.items())]}

    @app.get("/api/v1/defect-guidance")
    def defect_guidance_endpoint(
        module_type: str = Query(..., min_length=1, max_length=40),
        class_name: str = Query(..., min_length=1, max_length=80),
    ) -> dict[str, Any]:
        """Return PDF-derived advisory guidance; never changes detector output or labels."""
        from .config import load_class_map
        from .defect_reference import get_defect_guidance
        from .module_types import normalize_module_type
        try:
            normalized_type = normalize_module_type(module_type)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        canonical_name = str(class_name).strip().casefold()
        class_map = load_class_map()
        if canonical_name not in class_map.model_index_by_name:
            raise HTTPException(status_code=422, detail=f"Unknown canonical detector class: {class_name}")
        guidance = get_defect_guidance(normalized_type, canonical_name)
        return guidance or {
            "available": False, "module_type": normalized_type,
            "class_name": canonical_name,
            "message": "No technology-specific field guidance is defined for this class.",
        }

    @app.get("/api/v1/image")
    def preview_image(path: str = Query(..., min_length=1), max_edge: int = Query(default=4096, ge=256, le=8192)) -> Response:
        """Return a full-extent thumbnail and source dimensions in response headers."""
        from io import BytesIO
        import numpy as np
        from PIL import Image
        from .ingest import inspect_asset
        from .inference import raster_window_to_rgb, get_raster_display_profile

        try:
            asset = Path(path).expanduser()
            info = inspect_asset(asset, calculate_hash=False)
            scale = min(1.0, float(max_edge) / max(info.width, info.height))
            out_w = max(1, int(round(info.width * scale)))
            out_h = max(1, int(round(info.height * scale)))
            if info.kind == "raster":
                import rasterio
                from rasterio.enums import Resampling
                indexes, value_range, palette_values = get_raster_display_profile(asset)
                with rasterio.open(asset) as ds:
                    data = ds.read(indexes=list(indexes), out_shape=(len(indexes), out_h, out_w),
                                   resampling=Resampling.bilinear, masked=True)
                    dataset_valid = ds.dataset_mask(out_shape=(out_h, out_w), resampling=Resampling.nearest) > 0
                    valid = ~np.ma.getmaskarray(data)
                    valid &= dataset_valid[None, :, :]
                    rgb = raster_window_to_rgb(
                        np.asarray(data.data), valid, value_range, palette_values, channel_first=True
                    )
                preview = Image.fromarray(rgb)
            else:
                with Image.open(asset) as source:
                    source.load()
                    preview = source.copy()
                preview.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                preview = preview.convert("RGB")
            buf = BytesIO()
            preview.save(buf, format="JPEG", quality=88, optimize=True)
            headers = {
                "X-Source-Width": str(info.width),
                "X-Source-Height": str(info.height),
                "X-Preview-Width": str(preview.width),
                "X-Preview-Height": str(preview.height),
                "Cache-Control": "no-store",
            }
            return Response(content=buf.getvalue(), media_type="image/jpeg", headers=headers)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/v1/runs/{run_id}/tiles/info")
    def get_native_tile_info(run_id: str, asset_path: str = Query(..., min_length=1, max_length=4096)) -> dict[str, Any]:
        """Return a native-pixel XYZ tile pyramid descriptor for a run-linked raster."""
        import math
        try:
            import rasterio
        except ImportError as exc:
            raise HTTPException(
                status_code=503,
                detail="Native-resolution raster viewing requires the optional raster dependencies. Install the app's raster extra first.",
            ) from exc

        asset_record = store.get_run_asset_by_path(run_id, asset_path)
        if asset_record is None:
            raise HTTPException(status_code=404, detail="The requested raster is not linked to this inference run.")
        source = Path(asset_record["asset_path"]).expanduser()
        if is_link_or_reparse_point(source) or not source.is_file():
            raise HTTPException(status_code=404, detail="The linked raster is no longer available as a regular file.")
        try:
            with rasterio.open(source) as dataset:
                if not dataset.count or dataset.width < 1 or dataset.height < 1:
                    raise ValueError("The raster has no readable image bands.")
                max_zoom = max(0, int(math.ceil(math.log2(max(dataset.width, dataset.height) / 256.0))))
                return {
                    "run_id": run_id, "asset_id": asset_record["asset_id"],
                    "asset_path": asset_record["asset_path"], "width": int(dataset.width),
                    "height": int(dataset.height), "band_count": int(dataset.count),
                    "crs": str(dataset.crs) if dataset.crs else None,
                    "transform": list(dataset.transform)[:6], "max_zoom": max_zoom,
                    "tile_size": 256, "scheme": "native-pixel-xyz",
                    "description": "XYZ tiles are cut from native raster pixels; no reprojection or resampling of source geometry is performed.",
                }
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Could not inspect raster for tiled viewing: {exc}") from exc

    @app.get("/api/v1/runs/{run_id}/tiles/{asset_id}/{z}/{x}/{y}.png")
    def get_native_raster_tile(run_id: str, asset_id: str, z: int, x: int, y: int) -> Response:
        """Render one bounded 256px tile from the run-linked raster at native-pixel XYZ coordinates."""
        from io import BytesIO
        try:
            import numpy as np
            import rasterio
            from rasterio.enums import Resampling
            from rasterio.windows import Window
            from PIL import Image
            from .inference import raster_window_to_rgb, get_raster_display_profile
        except ImportError as exc:
            raise HTTPException(
                status_code=503,
                detail="Native-resolution raster tiles require the optional raster and image dependencies. Install the app's raster and image extras first.",
            ) from exc

        if not 0 <= z <= 24:
            raise HTTPException(status_code=404, detail="Tile zoom is outside the supported range.")
        tile_count = 1 << z
        if x < 0 or y < 0 or x >= tile_count or y >= tile_count:
            raise HTTPException(status_code=404, detail="Tile coordinates are outside the XYZ matrix.")
        asset_record = store.get_run_asset(run_id, asset_id)
        if asset_record is None:
            raise HTTPException(status_code=404, detail="The requested raster is not linked to this inference run.")
        source = Path(asset_record["asset_path"]).expanduser()
        if is_link_or_reparse_point(source) or not source.is_file():
            raise HTTPException(status_code=404, detail="The linked raster is no longer available as a regular file.")
        try:
            from .raster_cache import get_thread_raster
            indexes, value_range, palette_values = get_raster_display_profile(source)
            dataset = get_thread_raster(source)
            if dataset.closed:
                raise RuntimeError("Cached raster handle was closed unexpectedly.")
            if not dataset.count or dataset.width < 1 or dataset.height < 1:
                raise ValueError("The linked raster has no readable image bands.")
            # The thread-local cache owns this handle; do not close it after each tile.
            with _borrow_raster(dataset) as dataset:
                max_zoom = max(0, int(math.ceil(math.log2(max(dataset.width, dataset.height) / 256.0))))
                if z > max_zoom:
                    raise HTTPException(status_code=404, detail="Tile zoom exceeds this raster's native pyramid.")
                tile_span = 256 * (1 << (max_zoom - z))
                col_off, row_off = x * tile_span, y * tile_span
                if col_off >= dataset.width or row_off >= dataset.height:
                    raise HTTPException(status_code=404, detail="Tile does not intersect the source raster.")
                window = Window(col_off, row_off, tile_span, tile_span)
                data = dataset.read(
                    indexes=list(indexes), window=window,
                    out_shape=(len(indexes), 256, 256),
                    boundless=True, masked=True, resampling=Resampling.bilinear,
                )
                dataset_valid = dataset.dataset_mask(
                    window=window, out_shape=(256, 256), boundless=True,
                    resampling=Resampling.nearest,
                ) > 0
                valid = ~np.ma.getmaskarray(data)
                valid &= dataset_valid[None, :, :]
                rgb = raster_window_to_rgb(
                    np.asarray(data.data), valid, value_range, palette_values, channel_first=True
                )
                alpha = dataset_valid.astype(np.uint8) * 255
                rgba = np.dstack((rgb, alpha))
                image = Image.fromarray(rgba, mode="RGBA")
                output = BytesIO()
                image.save(output, format="PNG", optimize=True)
                headers = {
                    "X-Source-Width": str(dataset.width), "X-Source-Height": str(dataset.height),
                    "X-Tile-Source-X": str(col_off), "X-Tile-Source-Y": str(row_off),
                    "X-Tile-Source-Span": str(tile_span),
                    "Cache-Control": "private, max-age=3600",
                }
                return Response(content=output.getvalue(), media_type="image/png", headers=headers)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Could not render raster tile: {exc}") from exc

    def _raw_image_paths(folder_value: str | None) -> list[Path]:
        if not folder_value:
            raise HTTPException(status_code=422, detail="Select a folder containing raw thermal images.")
        folder = Path(folder_value).expanduser()
        if folder.is_symlink() or not folder.is_dir():
            raise HTTPException(status_code=422, detail=f"Raw-image folder does not exist or is a symbolic link: {folder}")
        if folder.name.casefold() == "images detected with anomaly":
            raise HTTPException(status_code=422, detail="Select the original raw-image folder, not the generated anomaly-output folder.")
        folder = folder.resolve(strict=True)
        supported = {".tif", ".tiff", ".btf", ".jpg", ".jpeg", ".png", ".bmp", ".webp"}
        files: list[Path] = []
        # Do not follow symlink directories/files: the user selected this folder,
        # not arbitrary paths elsewhere on the machine.
        for current, directories, filenames in os.walk(folder, topdown=True, followlinks=False):
            current_path = Path(current)
            directories[:] = [
                name for name in directories
                if name.casefold() != "images detected with anomaly"
                and not (current_path / name).is_symlink()
            ]
            for filename in filenames:
                candidate = current_path / filename
                if candidate.is_symlink() or candidate.suffix.lower() not in supported:
                    continue
                try:
                    resolved = candidate.resolve(strict=True)
                    resolved.relative_to(folder)
                except (OSError, RuntimeError, ValueError):
                    continue
                if resolved.is_file():
                    files.append(resolved)
        files.sort(key=lambda item: str(item).casefold())
        if not files:
            raise HTTPException(status_code=422, detail=f"No supported thermal images were found in: {folder}")
        return files

    def _job_update(job_id: str, **updates: Any) -> None:
        now = time.time()
        # Progress events can arrive for every tile. Persist at most once per
        # second unless a lifecycle transition/result/error needs immediate save.
        terminal_or_transition = any(k in updates for k in ("status", "result", "error"))
        last_saved = app.state.job_persist_clock.get(job_id, 0.0)
        if terminal_or_transition or now - last_saved >= 1.0:
            persistent = {k: v for k, v in updates.items() if k in {"status", "phase", "message", "progress", "result", "error"}}
            if persistent:
                try:
                    store.update_job(job_id, **persistent)
                    if updates.get("status") in {"completed", "failed", "cancelled", "interrupted"}:
                        app.state.job_persist_clock.pop(job_id, None)
                    else:
                        app.state.job_persist_clock[job_id] = now
                except Exception:
                    logging.exception("Could not persist inference job %s", job_id)

    def _asset_result_payload(asset_number: int, result: Any, class_entries: list[dict[str, Any]], job_id: str) -> dict[str, Any]:
        detections = []
        for det_number, detection in enumerate(result.detections, start=1):
            index = int(detection.class_index)
            if index < 0 or index >= len(class_entries):
                raise ValueError(f"Model emitted class index outside the canonical taxonomy: {index}")
            entry = class_entries[index]
            source_detection_id = getattr(detection, "source_detection_id", None)
            detection_id = (
                f"det-{job_id[:12]}-src-{source_detection_id}"
                if source_detection_id else f"det-{job_id[:12]}-{asset_number:03d}-{det_number:05d}"
            )
            detections.append({
                "id": detection_id,
                "source_detection_id": source_detection_id,
                "source_detection_aliases": list(getattr(detection, "source_detection_aliases", ()) or ()),
                "source_frame_id": getattr(detection, "source_frame_id", None),
                "source_frame_aliases": list(getattr(detection, "source_frame_aliases", ()) or ()),
                "logical_defect_id": getattr(detection, "logical_defect_id", None),
                "stitched_fragment_count": int(getattr(detection, "stitched_fragment_count", 1)),
                "stitched_source_ids": list(getattr(detection, "stitched_source_ids", ()) or ()),
                "stitch_method": getattr(detection, "stitch_method", None),
                "consensus_frame_count": int(getattr(detection, "consensus_frame_count", 0)),
                "consensus_promoted": bool(getattr(detection, "consensus_promoted", False)),
                "class_index": index,
                "class_name": entry["name"],
                "class_display_name": entry["display_name"],
                "class_id": int(entry["class_id"]),
                "confidence": round(float(detection.confidence), 4),
                "polygon": [[float(x), float(y)] for x, y in detection.polygon],
                "review_status": "needs_review",
                "notes": "",
                "source_id": getattr(detection, "source_id", None),
                "detection_source": (
                    "raw_image" if str(getattr(detection, "source_id", "") or "").startswith("raw:")
                    else "orthomosaic_gap_fill" if getattr(detection, "source_id", None) == "orthomosaic_gap_fill"
                    else ("raw_image" if str(result.source_type).startswith("raw_image") else "orthomosaic")
                ),
                "source_image": (str(getattr(detection, "source_id", "")).split("raw:", 1)[1]
                                 if str(getattr(detection, "source_id", "") or "").startswith("raw:")
                                 else (Path(result.asset_path).name if str(result.source_type).startswith("raw_image") else None)),
            })
        return {
            "asset_id": f"asset-{asset_number:03d}",
            "asset_path": result.asset_path,
            "asset_name": Path(result.asset_path).name,
            "label": result.display_name or Path(result.asset_path).name,
            "source_type": result.source_type,
            "detail_only": bool(result.detail_only),
            "registration_status": result.registration_status,
            "registration_method": result.registration_method,
            "registration_inliers": int(result.registration_inliers),
            "registration_matches": int(result.registration_matches),
            "registration_inlier_ratio": result.registration_inlier_ratio,
            "registration_error": result.registration_error,
            "registration_message": result.registration_message,
            "mapped_detection_count": int(result.mapped_detection_count),
            "thermal_contrast_profile": __import__("thermoai.thermal_contrast", fromlist=["active_profile_name"]).active_profile_name(),
            "coordinate_space": result.coordinate_space,
            "status": result.status,
            "tile_count": int(result.tile_count),
            "processed_tile_count": int(result.processed_tile_count),
            "failed_tile_count": int(result.failed_tile_count),
            "skipped_nodata_tile_count": int(result.skipped_nodata_tile_count),
            "processing_unit": result.processing_unit,
            "anomaly_copy_path": result.anomaly_copy_path,
            "anomaly_copy_error": result.anomaly_copy_error,
            "width": result.width,
            "height": result.height,
            "crs": result.crs,
            "transform": list(result.transform) if result.transform else None,
            "sha256": result.sha256,
            "error": result.error,
            "detection_count": len(detections),
            "detections": detections,
        }

    def _run_detection_job(job_id: str, request: DetectRequest, mode: Any, raw_paths: list[Path]) -> None:
        # Only one GPU inference run at a time; avoids simultaneous model loads and VRAM spikes.
        with app.state.detection_run_lock:
            try:
                from .inference import InferenceCancelled
                existing_job = store.get_job(job_id) or {}
                worker_progress = dict(existing_job.get("progress") or {})
                worker_progress.update({"worker_type": "inference_process", "worker_pid": os.getpid(),
                                        "worker_identity": process_identity_for_pid(os.getpid()),
                                        "worker_started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                        "module_type": request.module_type})
                if request.module_type == "mixed":
                    worker_progress["module_type_warning"] = (
                        "Mixed site selected: detections may vary by module technology; review all findings."
                    )
                _job_update(job_id, status="running", phase="validating_input", message="Inference child process started; validating inputs…", progress=worker_progress)
                from .config import load_class_map
                from .inference import InferenceConfig, InferenceMode, InferencePipeline
                from .settings import resolve_device
                from .yolo26_obb import YOLO26OBBAdapter, YOLO26OBBConfig

                orthomosaic_info = None
                orthomosaic_error = None
                if mode != InferenceMode.STANDALONE_THERMAL_BATCH:
                    _job_update(job_id, phase="inspecting_orthomosaic", message="Inspecting orthomosaic metadata…")
                    from .ingest import inspect_asset
                    try:
                        # Hashing multi-gigabyte rasters is not required for inference.
                        orthomosaic_info = inspect_asset(request.asset_path, calculate_hash=False)
                        if orthomosaic_info.kind != "raster":
                            raise ValueError("The selected orthomosaic is not a readable GeoTIFF raster.")
                        if not orthomosaic_info.crs or not orthomosaic_info.transform:
                            raise ValueError("The selected GeoTIFF has no valid CRS/affine transform.")
                    except Exception as exc:
                        if mode == InferenceMode.ORTHOMOSAIC_ONLY:
                            raise ValueError(f"Orthomosaic validation failed: {exc}") from exc
                        orthomosaic_error = f"Orthomosaic could not be used; raw-folder fallback will run: {exc}"
                        # Keep any readable raster dimensions for the result preview.
                        # No CRS is claimed when this validation failed.

                _job_update(job_id, phase="loading_model", message="Loading selected model on configured device…")
                general = settings.get().get("GENERAL", {})
                detection_settings = settings.get().get("DETECTION", {})
                profile = str(general.get("TileProfile", "1024x1024"))
                try:
                    tile_width, tile_height = (int(value) for value in profile.split("x", 1))
                except (TypeError, ValueError):
                    raise ValueError(f"Invalid saved tile profile: {profile!r}")
                if tile_width < 64 or tile_height < 64:
                    raise ValueError(f"Invalid inference tile dimensions: {tile_width}×{tile_height}")
                overlap = float(general.get("TileOverlapPct", 20)) / 100.0
                device = resolve_device(str(detection_settings.get("Device", "auto")))
                max_det = int(detection_settings.get("MaxDetections", 1000))
                raw_batch_size = int(detection_settings.get("RawBatchSize", 8))
                raw_workers = int(detection_settings.get("RawLoadWorkers", 4))
                tile_batch_size = int(detection_settings.get("TileBatchSize", 8))
                onnx_provider = str(detection_settings.get("Provider", "CPUExecutionProvider"))
                if max_det < 1:
                    raise ValueError("Maximum detections per tile must be at least 1")
                if not 1 <= raw_batch_size <= 32:
                    raise ValueError("Raw-image GPU batch size must be between 1 and 32")
                if not 1 <= raw_workers <= 16:
                    raise ValueError("Raw-image loading workers must be between 1 and 16")
                if not 1 <= tile_batch_size <= 32:
                    raise ValueError("Orthomosaic tile batch size must be between 1 and 32")
                cmap = load_class_map()
                adapter_key = (
                    str(Path(request.weights_path).expanduser().resolve()) if request.weights_path else "<default-model>",
                    (Path(request.weights_path).expanduser().stat().st_mtime_ns,
                     Path(request.weights_path).expanduser().stat().st_size) if request.weights_path else None,
                    str(device), tile_height, tile_width, max_det, onnx_provider,
                )
                provider_report = None
                with app.state.inference_adapter_lock:
                    cache = app.state.inference_adapter_cache
                    adapter = cache.get("adapter") if cache.get("key") == adapter_key else None
                    if adapter is None:
                        model_suffix = Path(request.weights_path).suffix.lower() if request.weights_path else ".pt"
                        if model_suffix == ".onnx":
                            from .onnx_detector import ONNXRuntimeOBBAdapter
                            adapter = ONNXRuntimeOBBAdapter(
                                request.weights_path, class_map=cmap,
                                prefer_cuda=str(device).lower() not in {"cpu", "mps"},
                                execution_provider=onnx_provider,
                                max_det=max_det,
                            )
                            provider_selection = adapter.load()
                            backend_label = f"ONNX Runtime / {provider_selection.provider}"
                        elif model_suffix == ".pt":
                            adapter = YOLO26OBBAdapter(
                                YOLO26OBBConfig(device=device, max_det=max_det),
                                class_map=cmap,
                                model_yaml_dir=app_home / "cache" / "model_yamls",
                            )
                            adapter.build_model(weights=request.weights_path)
                            backend_label = f"PyTorch / Ultralytics ({device})"
                        else:
                            raise ValueError("Unsupported model file. Select a YOLO26-OBB .pt checkpoint or a validated 41-class .onnx export.")
                        app.state.inference_adapter_cache = {"key": adapter_key, "adapter": adapter,
                                                              "backend": backend_label}
                    else:
                        backend_label = cache.get("backend", f"PyTorch / Ultralytics ({device})")
                    if str(Path(request.weights_path).suffix.lower() if request.weights_path else ".pt") == ".onnx":
                        selection = getattr(adapter, "provider_selection", None)
                        if selection is not None:
                            provider_report = {
                                "requested_provider": selection.requested_provider,
                                "selected_provider": selection.provider,
                                "available_providers": list(selection.available),
                                "session_providers": list(selection.session_providers),
                                "fallback_reason": selection.fallback_reason,
                            }

                worker_progress: dict[str, Any] = {}
                phase_telemetry = PhaseTelemetry()
                if provider_report is not None:
                    worker_progress["onnx_provider"] = provider_report
                _job_update(
                    job_id,
                    progress=dict(worker_progress),
                    phase="model_ready",
                    message=(
                        f"Model ready via {backend_label}; orthomosaic tiles {tile_width}×{tile_height}; "
                        f"model input {adapter.predict_imgsz[1]}×{adapter.predict_imgsz[0]}; "
                        f"orthomosaic tile batches {tile_batch_size}; raw-image batches {raw_batch_size} with {raw_workers} CPU loading workers; "
                        f"module technology {module_type}."
                        + (f" {module_warning}" if module_warning else "")
                    ),
                )

                cancel_path = (app_home / "cache" / "inference_workers" / f"{job_id}.cancel").resolve()

                def cancellation_requested() -> bool:
                    return cancel_path.is_file()

                def report_progress(event: dict[str, Any]) -> None:
                    worker_progress.update(event)
                    worker_progress["stage_telemetry"] = phase_telemetry.observe(event.get("phase"))
                    worker_progress.update({"worker_type": "inference_process", "worker_pid": os.getpid(),
                                            "worker_identity": process_identity_for_pid(os.getpid()),
                                            "cancel_file": str(cancel_path)})
                    _job_update(job_id, phase=event.get("phase", "processing"),
                                message=event.get("message", "Processing…"), progress=dict(worker_progress))

                from .inference import filter_detections_for_module_type

                def predict_for_module(tile):
                    return filter_detections_for_module_type(
                        adapter.predict(tile, conf=request.conf, iou=request.iou), cmap, module_type
                    )

                def predict_batch_for_module(images):
                    return [
                        filter_detections_for_module_type(detections, cmap, module_type)
                        for detections in adapter.predict_batch(images, conf=request.conf, iou=request.iou)
                    ]

                def predict_raw_batch_for_module(images, confidence):
                    return [
                        filter_detections_for_module_type(detections, cmap, module_type)
                        for detections in adapter.predict_batch(images, conf=confidence, iou=request.iou)
                    ]

                pipeline = InferencePipeline(
                    predict_for_module,
                    InferenceConfig(mode=mode, tile_width=tile_width, tile_height=tile_height,
                                    overlap_fraction=overlap, conf_thresh=request.conf,
                                    iou_thresh=request.iou, raw_batch_size=raw_batch_size,
                                    raw_workers=raw_workers, tile_batch_size=tile_batch_size),
                    progress_callback=report_progress,
                    batch_detector_fn=predict_batch_for_module,
                    cancel_check=cancellation_requested,
                    raw_batch_detector_fn=predict_raw_batch_for_module,
                )
                results = []
                image_source_results = []
                raw_source_root = Path(request.raw_folder_path).expanduser().resolve() if request.raw_folder_path else None
                anomaly_output_folder = (raw_source_root.parent / "images detected with anomaly") if raw_source_root else None
                raw_manifest = None
                if mode == InferenceMode.ORTHOMOSAIC_ONLY:
                    # Preflight above has already confirmed raster, CRS and affine transform.
                    results = [pipeline.run_orthomosaic(request.asset_path, inspection=orthomosaic_info)]
                elif mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK:
                    fallback = pipeline.run_orthomosaic_with_raw_fallback(
                        request.asset_path, raw_paths, batch_id=uuid.uuid4().hex[:12],
                        orthomosaic_inspection=orthomosaic_info,
                        orthomosaic_error=orthomosaic_error,
                        raw_source_root=raw_source_root,
                        anomaly_output_folder=anomaly_output_folder,
                        calibration_path=request.calibration_path,
                        calibration_crs=request.calibration_crs,
                    )
                    results = ([fallback["primary_map"]] if fallback.get("primary_map") is not None
                               else [fallback["orthomosaic"]])
                    if fallback.get("raw_batch"):
                        results.extend(fallback["raw_batch"]["results"])
                        # The image_results collection retains original full-frame
                        # pixel polygons even where registered map copies are the
                        # authoritative editable layer in Option 2.
                        image_source_results = list(fallback["raw_batch"].get("image_results") or [])
                        raw_manifest = fallback["raw_batch"]["manifest"]
                elif mode == InferenceMode.STANDALONE_THERMAL_BATCH:
                    report_progress({"phase": "processing_images", "message": f"Processing {len(raw_paths)} raw images…", "asset_current": 0, "asset_total": len(raw_paths)})
                    results, raw_manifest = pipeline.run_standalone_batch(
                        raw_paths, batch_id=uuid.uuid4().hex[:12],
                        source_root=raw_source_root,
                        anomaly_output_folder=anomaly_output_folder,
                    )
                    image_source_results = list(results)
                else:
                    raise ValueError(f"Unsupported inference mode: {mode}")

                stage_telemetry = phase_telemetry.finish()
                worker_progress["stage_telemetry"] = stage_telemetry
                _job_update(job_id, progress=dict(worker_progress))

                class_entries = [cmap.model_by_index[i] for i in sorted(cmap.model_by_index)]
                assets = [_asset_result_payload(i, result, class_entries, job_id) for i, result in enumerate(results, start=1)]
                # Keep the source-image coordinate records separately from the
                # fused orthomosaic review layer so the ZIP contains the original
                # pixel-space polygons even after successful geographic mapping.
                image_detection_assets = [
                    _asset_result_payload(100000 + index, result, class_entries, job_id)
                    for index, result in enumerate(image_source_results, start=1)
                    if result.detections
                ]
                # Map every raw-frame observation identity (including detections
                # absorbed during cross-frame deduplication) to the canonical
                # persisted review detection ID. This keeps image ZIP and map
                # review records traceable to one detection decision.
                detection_id_by_source_observation: dict[str, str] = {}
                for map_asset in assets:
                    for map_detection in map_asset.get("detections") or []:
                        canonical_id = str(map_detection.get("id") or "")
                        if not canonical_id:
                            continue
                        for observation_id in [map_detection.get("source_detection_id"),
                                                *(map_detection.get("source_detection_aliases") or [])]:
                            if observation_id:
                                detection_id_by_source_observation.setdefault(str(observation_id), canonical_id)
                for image_asset in image_detection_assets:
                    for image_detection in image_asset.get("detections") or []:
                        observation_id = str(image_detection.get("source_detection_id") or "")
                        canonical_id = detection_id_by_source_observation.get(observation_id)
                        if canonical_id:
                            image_detection["id"] = canonical_id
                            image_detection["canonical_review_detection_id"] = canonical_id
                        else:
                            image_detection["canonical_review_detection_id"] = image_detection.get("id")

                # Associate detections only against real module polygons supplied by
                # the operator. Physical dimensions are never used to fabricate a
                # footprint or stretch a detector polygon. Raw-frame records inherit
                # the matched module ID from their canonical map detection.
                module_association_summaries = []
                if request.module_footprints_path:
                    from .module_association import associate_asset_detections
                    catalog_cache = {}
                    canonical_module_associations = {}
                    for map_asset in assets:
                        if map_asset.get("coordinate_space") != "georeferenced":
                            continue
                        target_crs = str(map_asset.get("crs") or "")
                        if not target_crs:
                            association_summary = {
                                "status": "skipped", "reason": "georeferenced_asset_has_no_crs",
                                "matched": 0, "unmatched": 0, "ambiguous": 0,
                                "errors": len(map_asset.get("detections") or []),
                            }
                            for map_detection in map_asset.get("detections") or []:
                                map_detection["module_association"] = {
                                    "state": "error", "reason": "georeferenced_asset_has_no_crs",
                                    "module_id": None,
                                }
                                map_detection["module_id"] = None
                        else:
                            try:
                                if target_crs not in catalog_cache:
                                    catalog_cache[target_crs] = get_module_catalog(request.module_footprints_path, target_crs)
                                association_summary = associate_asset_detections(map_asset, catalog_cache[target_crs])
                            except Exception as association_exc:
                                # Association is optional and must never discard valid detector results.
                                reason = f"module_footprint_association_failed: {type(association_exc).__name__}: {association_exc}"
                                association_summary = {
                                    "status": "error", "reason": reason,
                                    "matched": 0, "unmatched": 0, "ambiguous": 0,
                                    "errors": len(map_asset.get("detections") or []),
                                    "footprint_source": Path(request.module_footprints_path).name,
                                    "analysis_crs": target_crs,
                                }
                                for map_detection in map_asset.get("detections") or []:
                                    map_detection["module_association"] = {
                                        "state": "error", "reason": reason, "module_id": None,
                                        "footprint_crs": target_crs,
                                    }
                                    map_detection["module_id"] = None
                        association_summary["asset_id"] = map_asset.get("asset_id")
                        map_asset["module_association"] = association_summary
                        module_association_summaries.append(association_summary)
                        for map_detection in map_asset.get("detections") or []:
                            detection_id = str(map_detection.get("id") or "")
                            if detection_id:
                                canonical_module_associations[detection_id] = map_detection.get("module_association")
                    for image_asset in image_detection_assets:
                        for image_detection in image_asset.get("detections") or []:
                            canonical_id = str(image_detection.get("canonical_review_detection_id") or "")
                            association = canonical_module_associations.get(canonical_id)
                            if association is not None:
                                image_detection["module_association"] = dict(association)
                                image_detection["module_id"] = association.get("module_id")
                            else:
                                # An unregistered/raw-only frame has no defensible map-space
                                # polygon, so explicitly leave its module identity unmatched.
                                image_detection["module_association"] = {
                                    "state": "unmatched",
                                    "reason": "raw_image_has_no_registered_map_detection",
                                    "module_id": None,
                                }
                                image_detection["module_id"] = None
                    if not module_association_summaries:
                        module_association_summaries.append({
                            "status": "skipped", "reason": "no_georeferenced_detection_assets"
                        })
                module_dimensions_enabled = bool(request.use_module_dimensions)
                module_dimension_payload = ([item.normalized_dimensions() for item in request.module_dimensions]
                                             if module_dimensions_enabled else [])
                for asset_result in assets:
                    asset_result["module_dimensions_enabled"] = module_dimensions_enabled
                    asset_result["module_dimensions"] = module_dimension_payload
                total_detections = sum(item["detection_count"] for item in assets if not item.get("detail_only"))
                if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals():
                    # The fused map layer already contains all successfully mapped image detections.
                    # Count only image detections that could not be mapped in addition to that layer.
                    primary_map_result = fallback.get("primary_map")
                    total_detections = (
                        len(primary_map_result.detections) if primary_map_result is not None else 0
                    ) + int(fallback.get("unmapped_raw_detection_count", 0))
                total_tiles = sum(item["tile_count"] for item in assets)
                errors = [f"{item['asset_name']}: {item['error']}" for item in assets if item.get("error")]
                coordinate_spaces = sorted({item["coordinate_space"] for item in assets})
                classes = [{"index": i, "name": entry["name"], "display_name": entry["display_name"],
                            "class_id": entry["class_id"], "group": entry.get("group", "issues"),
                            "color": entry.get("color", "#f97316")}
                           for i, entry in enumerate(class_entries)]
                completed_result = {"mode": mode.value, "assets": assets, "classes": classes,
                                    "module_dimensions_enabled": module_dimensions_enabled,
                                    "multiple_module_dimensions": bool(request.multiple_module_dimensions),
                                    "module_dimensions": module_dimension_payload,
                                    "module_footprints_path": request.module_footprints_path,
                                    "module_association": module_association_summaries,
                                    "asset_count": len(assets), "tile_count": total_tiles,
                                    "detection_count": total_detections,
                                    "coordinate_space": coordinate_spaces[0] if len(coordinate_spaces) == 1 else "mixed",
                                    "anomaly_output_folder": raw_manifest.get("anomaly_output_folder") if raw_manifest else None,
                                    "anomaly_image_count": int(raw_manifest.get("anomaly_image_count", 0)) if raw_manifest else 0,
                                    "anomaly_copy_errors": int(raw_manifest.get("anomaly_copy_errors", 0)) if raw_manifest else 0,
                                    "raw_image_count": int(raw_manifest.get("raw_image_count", 0)) if raw_manifest else 0,
                                    "registration": fallback.get("registration") if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals() else None,
                                    "mapped_raw_detection_count": int(fallback.get("mapped_raw_detection_count", 0)) if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals() else 0,
                                    "orthomosaic_gap_fill_count": int(fallback.get("orthomosaic_gap_fill_count", 0)) if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals() else 0,
                                    "orthomosaic_duplicates_suppressed": int(fallback.get("orthomosaic_duplicates_suppressed", 0)) if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals() else 0,
                                    "unmapped_raw_detection_count": int(fallback.get("unmapped_raw_detection_count", 0)) if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals() else 0,
                                    "stage_telemetry": stage_telemetry,
                                    "error": "; ".join(errors) if errors else None}
                image_zip_descriptor = None
                image_zip_error = None
                image_zip_metadata = {}
                if image_detection_assets and raw_source_root is not None:
                    try:
                        from .export import create_image_detection_zip
                        from .config import load_class_map

                        requested_base = (Path(request.asset_path).stem if request.asset_path
                                          else Path(request.raw_folder_path or "thermal_images").name)
                        safe_base = re.sub(r"[^A-Za-z0-9._ -]+", "_", str(requested_base)).strip(" ._-")[:100]
                        if not safe_base:
                            safe_base = "image_detections"
                        if safe_base.upper() in {"CON", "PRN", "AUX", "NUL",
                                                  *(f"COM{i}" for i in range(1, 10)),
                                                  *(f"LPT{i}" for i in range(1, 10))}:
                            safe_base = "_" + safe_base
                        job_record = store.get_job(job_id) or {}
                        project_id = str(job_record.get("project_id") or "")
                        run_id = str(job_record.get("run_id") or "")
                        if not run_id:
                            raise ValueError("The inference job has no persistent run association.")
                        if not project_id:
                            raise ValueError("The inference job has no persistent project association.")
                        export_dir = app_home / "projects" / project_id / "exports"
                        export_dir.mkdir(parents=True, exist_ok=True)
                        storage_name = f"{safe_base}_{job_id[:8]}_image_detections.zip"
                        archive_path = export_dir / storage_name
                        image_zip_metadata = {
                            "job_id": job_id, "run_id": run_id, "project_id": project_id,
                            "archive_root_name": safe_base,
                            "inference_mode": mode.value,
                            "source_orthomosaic": Path(request.asset_path).name if request.asset_path else None,
                            "source_images_folder": raw_source_root.name,
                            "module_dimensions_enabled": module_dimensions_enabled,
                            "module_dimensions": module_dimension_payload,
                            "module_dimension_unit": "m",
                            "module_footprints_source": Path(request.module_footprints_path).name if request.module_footprints_path else None,
                            "module_association_enabled": bool(request.module_footprints_path),
                            "option2_policy": ("raw_image_pixel_detections_preserved; mapped detections also represented in primary map; orthomosaic is gap-fill only"
                                               if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK else "standalone raw-image batch"),
                        }
                        image_zip_result = create_image_detection_zip(
                            image_detection_assets, source_root=raw_source_root,
                            anomaly_output_folder=(raw_manifest or {}).get("anomaly_output_folder"),
                            output_path=archive_path, archive_root_name=safe_base,
                            metadata=image_zip_metadata, class_map=load_class_map(),
                        )
                        export_id = store.register_export(
                            project_id, "image_detection_zip", archive_path, run_id=run_id,
                            job_id=job_id, sha256=image_zip_result["sha256"],
                            metadata={"file_name": f"{safe_base}.zip",
                                      "image_count": image_zip_result["image_count"],
                                      "annotated_image_count": image_zip_result.get("annotated_image_count", 0),
                                      "metadata_inventory_count": image_zip_result.get("metadata_inventory_count", 0),
                                      "detection_count": image_zip_result["detection_count"],
                                      "omitted_image_count": image_zip_result["omitted_image_count"],
                                      "coordinate_space": "image_pixels", **image_zip_metadata},
                        )
                        image_zip_descriptor = {
                            "export_id": export_id, "file_name": f"{safe_base}.zip",
                            "storage_name": storage_name,
                            "download_url": f"/api/v1/detect/{job_id}/export-image-zip",
                            "image_count": image_zip_result["image_count"],
                            "annotated_image_count": image_zip_result.get("annotated_image_count", 0),
                            "metadata_inventory_count": image_zip_result.get("metadata_inventory_count", 0),
                            "detection_count": image_zip_result["detection_count"],
                            "omitted_image_count": image_zip_result["omitted_image_count"],
                            "sha256": image_zip_result["sha256"],
                            "file_size_bytes": image_zip_result["file_size_bytes"],
                        }
                    except Exception as archive_exc:
                        image_zip_error = f"Image-detection ZIP could not be prepared: {type(archive_exc).__name__}: {archive_exc}"
                        logging.exception("Could not create image-detection ZIP for inference job %s", job_id)
                if image_detection_assets and raw_source_root is not None:
                    # Keep pixel-space evidence and the source root so review edits can
                    # rebuild the annotated JPEG ZIP instead of leaving a stale first-run archive.
                    completed_result["image_detection_assets"] = image_detection_assets
                    completed_result["image_zip_source_root"] = str(raw_source_root)
                    completed_result["image_zip_metadata"] = image_zip_metadata
                if image_zip_descriptor is not None:
                    completed_result["image_detection_zip"] = image_zip_descriptor
                if image_zip_error:
                    completed_result["image_detection_zip_error"] = image_zip_error
                # Save normalized detections before exposing the run as completed.
                # If persistence fails, the job is marked failed rather than reporting
                # a completed but unrecorded inference run.
                persisted_count = store.persist_inference_result(job_id, completed_result)
                completed_result["persisted_detection_count"] = persisted_count

                # Compact only after successful SQLite persistence. Map-space geometry
                # remains queryable from indexed detection rows; raw-frame polygons move
                # to an atomic sidecar with an inline fallback on write failure.
                from .inference_evidence import compact_inference_result
                completed_result = compact_inference_result(
                    completed_result, app_home, str(project_id), job_id
                )
                _job_update(job_id, status="completed", phase="completed", message="Inference completed.", result=completed_result)
                cancel_path.unlink(missing_ok=True)
            except InferenceCancelled as exc:
                cancel_file = app_home / "cache" / "inference_workers" / f"{job_id}.cancel"
                cancel_file.unlink(missing_ok=True)
                _job_update(job_id, status="cancelled", phase="cancelled", message=str(exc),
                            error={"type": "cancelled", "message": str(exc)})
            except Exception as exc:
                _job_update(job_id, status="failed", phase="failed", message="Inference failed.",
                            error={"type": type(exc).__name__, "message": str(exc)})

    @app.post("/api/v1/model/export-onnx")
    def export_model_onnx(request: ExportONNXRequest) -> dict[str, Any]:
        """Export a trained .pt checkpoint to a user-selected ONNX folder."""
        import json
        import shutil
        import tempfile
        from dataclasses import asdict
        from datetime import datetime, timezone

        source_raw = Path(request.weights_path).expanduser()
        output_raw = Path(request.output_dir).expanduser()
        if source_raw.is_symlink():
            raise HTTPException(status_code=422, detail="The source checkpoint cannot be a symbolic link.")
        if not source_raw.is_file() or source_raw.suffix.lower() != ".pt":
            raise HTTPException(status_code=422, detail="Select an existing trained .pt checkpoint.")
        if output_raw.is_symlink() or not output_raw.is_dir():
            raise HTTPException(status_code=422, detail="Select an existing output folder that is not a symbolic link.")
        source = source_raw.resolve(strict=True)
        output_dir = output_raw.resolve(strict=True)
        target = output_dir / f"{source.stem}.onnx"
        metadata_path = output_dir / f"{source.stem}.onnx.metadata.json"
        if target.exists() or target.is_symlink() or metadata_path.exists() or metadata_path.is_symlink():
            raise HTTPException(
                status_code=409,
                detail=f"Export would overwrite an existing ONNX file or metadata sidecar: {target}. Choose another output folder or rename the existing files.",
            )
        training_state = get_training_snapshot()
        if training_state.get("status") in {"preparing", "running"}:
            raise HTTPException(status_code=409, detail="Wait for training to finish before exporting a checkpoint.")
        active_training = store.get_latest_active_job("training")
        active_inference = store.get_latest_active_job("inference")
        if active_training or active_inference:
            active = active_training or active_inference
            raise HTTPException(status_code=409, detail=f"Wait for active {active.get('kind')} job {active.get('job_id')} before exporting a checkpoint.")
        if not app.state.onnx_export_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="Another ONNX export is already running.")
        # Hold the same lock used by inference for the whole export. This prevents
        # model export and GPU inference from competing for VRAM simultaneously.
        if not app.state.detection_run_lock.acquire(blocking=False):
            app.state.onnx_export_lock.release()
            raise HTTPException(status_code=409, detail="Wait for active inference to finish before exporting ONNX.")

        created_target = False
        metadata_created = False
        try:
            from .config import load_class_map
            from .settings import resolve_device
            from .yolo26_obb import YOLO26OBBAdapter, YOLO26OBBConfig, sha256_file

            saved = settings.get()
            training = saved.get("TRAINING", {})
            detection = saved.get("DETECTION", {})
            variant = str(training.get("Variant", "yolo26m-obb"))
            device = resolve_device(str(training.get("Device", detection.get("Device", "auto"))))
            max_det = int(detection.get("MaxDetections", 1000))
            if max_det < 1:
                raise ValueError("Maximum detections setting must be at least 1.")

            # Export from a staged copy so Ultralytics writes its intermediate .onnx
            # inside a temporary subfolder, never beside or over the user's .pt file.
            with tempfile.TemporaryDirectory(prefix=".onnx_export_", dir=str(output_dir)) as stage_name:
                stage_dir = Path(stage_name)
                staged_weights = stage_dir / source.name
                shutil.copy2(source, staged_weights)
                adapter = YOLO26OBBAdapter(
                    YOLO26OBBConfig(variant=variant, device=device, max_det=max_det),
                    class_map=load_class_map(),
                    model_yaml_dir=app_home / "cache" / "model_yamls",
                )
                adapter.build_model(weights=staged_weights)
                release = adapter.export_onnx(output_path=target, opset=request.opset, dynamic=request.dynamic)
                created_target = target.is_file()
            try:
                project = store.ensure_default_project()
                cmap = __import__("thermoai.config", fromlist=["load_class_map"]).load_class_map()
                onnx_model_id = store.register_model_version(
                    project["id"], target.stem, target, framework="onnx-export",
                    variant=variant, taxonomy_profile=cmap.profile, class_map_sha256=cmap.hash,
                    metadata={"source_checkpoint": str(source_raw.resolve()), "opset": request.opset,
                              "dynamic": request.dynamic, "inference_enabled": True, "inference_backend": "onnxruntime-obb",
                              "note": "ONNX Runtime OBB backend is enabled; validate output parity on representative site imagery before production rollout."},
                )
            except Exception:
                logging.exception("ONNX export succeeded but model registry update failed")
                onnx_model_id = None

            class_map = load_class_map()
            payload = asdict(release)
            payload.update({
                "source_checkpoint": str(source),
                "source_checkpoint_sha256": sha256_file(source),
                "onnx_path": str(target),
                "onnx_sha256": sha256_file(target),
                "opset": request.opset,
                "dynamic": bool(request.dynamic),
                "task": "obb",
                "class_count": len(class_map.model_by_index),
                "input_size_hw": list(adapter.predict_imgsz),
                "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "class_map": [
                    {"index": index, "class_id": entry["class_id"], "name": entry["name"],
                     "display_name": entry["display_name"]}
                    for index, entry in sorted(class_map.model_by_index.items())
                ],
            })
            # Exclusive creation means an unexpected sidecar that appeared during
            # export is never silently overwritten.
            with metadata_path.open("x", encoding="utf-8", newline="\n") as metadata_stream:
                metadata_created = True
                json.dump(payload, metadata_stream, indent=2, ensure_ascii=False)
                metadata_stream.write("\n")
            return {"status": "completed", "onnx_path": str(target),
                    "metadata_path": str(metadata_path), "onnx_sha256": payload["onnx_sha256"],
                    "class_count": len(payload["class_map"]), "input_size_hw": payload["input_size_hw"],
                    "opset": request.opset, "dynamic": bool(request.dynamic),
                    "provider_note": "The ONNX Runtime OBB inference backend is available. CUDAExecutionProvider is used when installed and selected; CPUExecutionProvider is the fallback. Validate output parity on representative site imagery before production rollout.",
                    "model_id": onnx_model_id}
        except HTTPException:
            if metadata_created:
                metadata_path.unlink(missing_ok=True)
            if created_target:
                target.unlink(missing_ok=True)
            raise
        except Exception as exc:
            if metadata_created:
                metadata_path.unlink(missing_ok=True)
            if created_target:
                target.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail=f"ONNX export failed: {type(exc).__name__}: {exc}") from exc
        finally:
            app.state.detection_run_lock.release()
            app.state.onnx_export_lock.release()

    @app.post("/api/v1/detect", status_code=202)
    def run_detection(request: DetectRequest) -> dict[str, Any]:
        from .inference import InferenceMode
        try:
            mode = InferenceMode(request.mode)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"Unknown inference mode: {request.mode}") from exc

        from .module_types import module_type_warning, normalize_module_type
        try:
            module_type = normalize_module_type(request.module_type)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="Select the PV module technology before inference: poly / crystalline silicon, thin-film, mixed, or other / unknown.",
            ) from exc
        request.module_type = module_type
        module_warning = module_type_warning(module_type)

        # Module dimensions are optional in this release; enabled profiles use canonical metres
        # and are normalized before creating a persistent inference run.
        dimension_sets = request.module_dimensions
        if request.use_module_dimensions:
            expected_minimum = 2 if request.multiple_module_dimensions else 1
            expected_maximum = 20 if request.multiple_module_dimensions else 1
            if not expected_minimum <= len(dimension_sets) <= expected_maximum:
                message = ("Add at least two valid module dimension sets when multiple sets are enabled."
                           if request.multiple_module_dimensions else
                           "Enter exactly one module length and height, or enable multiple dimension sets.")
                raise HTTPException(status_code=422, detail=message)
            try:
                module_dimension_payload = [item.normalized_dimensions() for item in dimension_sets]
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            names = [item["name"].casefold() for item in module_dimension_payload]
            if any(not name for name in names) or len(names) != len(set(names)):
                raise HTTPException(status_code=422, detail="Module dimension set names must be non-empty and unique.")
        elif request.multiple_module_dimensions or dimension_sets:
            raise HTTPException(status_code=422, detail="Module dimensions were supplied while the module-dimensions toggle is disabled.")

        if request.module_footprints_path:
            if mode == InferenceMode.STANDALONE_THERMAL_BATCH:
                raise HTTPException(status_code=422, detail="Module-footprint association requires a georeferenced orthomosaic workflow.")
            try:
                from .module_association import inspect_module_footprint_file, ModuleAssociationError
                module_source_info = inspect_module_footprint_file(request.module_footprints_path)
                request.module_footprints_path = module_source_info["source_path"]
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"Module-footprint layer is invalid: {exc}") from exc

        raw_paths: list[Path] = []
        if mode == InferenceMode.ORTHOMOSAIC_ONLY:
            if not request.asset_path:
                raise HTTPException(status_code=422, detail="Select one orthomosaic GeoTIFF file.")
            ortho = Path(request.asset_path).expanduser()
            if not ortho.is_file():
                raise HTTPException(status_code=422, detail=f"Orthomosaic file not found: {ortho}")
        elif mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK:
            if not request.asset_path:
                raise HTTPException(status_code=422, detail="Select one orthomosaic GeoTIFF file.")
            ortho = Path(request.asset_path).expanduser()
            if not ortho.is_file():
                raise HTTPException(status_code=422, detail=f"Orthomosaic file not found: {ortho}")
            raw_paths = _raw_image_paths(request.raw_folder_path)
            if request.calibration_path:
                calibration_input = Path(request.calibration_path).expanduser()
                if calibration_input.is_symlink() or not calibration_input.exists() or not (calibration_input.is_file() or calibration_input.is_dir()):
                    raise HTTPException(status_code=422, detail=f"Calibration/POS export path is invalid: {calibration_input}")
            if request.calibration_crs:
                try:
                    from pyproj import CRS
                    CRS.from_user_input(request.calibration_crs)
                except Exception as exc:
                    raise HTTPException(status_code=422, detail=f"The supplied calibration coordinate system is invalid: {request.calibration_crs}") from exc
        else:
            if request.asset_path:
                raise HTTPException(status_code=422, detail="Standalone thermal batch uses a folder of raw images, not an orthomosaic file.")
            raw_paths = _raw_image_paths(request.raw_folder_path)
        if not request.weights_path:
            raise HTTPException(status_code=422, detail="Select a trained YOLO26-OBB .pt checkpoint or validated .onnx export. The untrained default architecture must not be used for defect detection.")
        weights = Path(request.weights_path).expanduser()
        model_format = weights.suffix.lower()
        if not weights.is_file() or model_format not in {".pt", ".onnx"}:
            raise HTTPException(status_code=422, detail=f"Select an existing YOLO26-OBB .pt or .onnx model file: {weights}")
        job_id = uuid.uuid4().hex
        try:
            project = store.ensure_default_project()
            db_mode = {
                InferenceMode.ORTHOMOSAIC_ONLY: "ortho_only",
                InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK: "hybrid_ortho_frames",
                InferenceMode.STANDALONE_THERMAL_BATCH: "images_only_batch",
            }[mode]
            from .config import load_class_map
            inference_class_map = load_class_map()
            model_metadata = {
                "role": "inference_checkpoint", "format": model_format.lstrip("."),
                "class_count": len(inference_class_map.model_by_index),
                "taxonomy_profile": inference_class_map.profile,
                "class_map_sha256": inference_class_map.hash,
            }
            if model_format == ".pt":
                model_metadata["variant_note"] = "Variant not inferred from filename; checkpoint remains authoritative."
            else:
                model_metadata["inference_backend"] = "onnxruntime-obb"
                model_metadata["note"] = "ONNX metadata and 41-class model contract are validated when the inference worker loads the session."
            model_id = store.register_model_version(
                project["id"], weights.stem, weights,
                framework=("onnxruntime-yolo26-obb" if model_format == ".onnx" else "ultralytics-yolo26-obb"),
                variant=None, taxonomy_profile=inference_class_map.profile,
                class_map_sha256=inference_class_map.hash, metadata=model_metadata,
            )
            from .gsd import compare_gsd, estimate_raster_gsd
            stored_model = store.get_model_version(model_id) or {}
            stored_metadata = stored_model.get("metadata") if isinstance(stored_model.get("metadata"), dict) else {}
            training_gsd = stored_metadata.get("training_gsd")
            input_gsd = (estimate_raster_gsd(request.asset_path)
                         if request.asset_path and mode != InferenceMode.STANDALONE_THERMAL_BATCH else None)
            try:
                gsd_threshold = float(os.environ.get("SOLARPV_GSD_SCALE_WARNING_FACTOR", "2.0"))
            except (TypeError, ValueError):
                gsd_threshold = 2.0
            gsd_comparison = compare_gsd(input_gsd, training_gsd, threshold_factor=gsd_threshold)
            run_config = {**request.model_dump(), "model_format": model_format.lstrip("."),
                          "module_type_warning": module_warning,
                          "gsd_comparison": gsd_comparison,
                          "taxonomy_profile": inference_class_map.profile,
                          "class_map_sha256": inference_class_map.hash,
                          "class_count": len(inference_class_map.model_by_index),
                          "detection_priority": "raw_image_primary_orthomosaic_gap_fill" if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK else "single_source"}
            run_id = store.create_inference_run_job_if_idle(
                job_id, project["id"], db_mode, model_id, run_config
            )
        except StoreError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not create persistent inference record: {exc}") from exc
        import subprocess
        import sys
        worker_log_dir = app_home / "logs" / "inference_workers"
        try:
            if is_link_or_reparse_point(app_home / "logs") or is_link_or_reparse_point(worker_log_dir):
                raise OSError("Inference worker log directory cannot be a link or Windows reparse point.")
            (app_home / "logs").mkdir(parents=True, exist_ok=True)
            worker_log_dir.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(app_home, worker_log_dir, label="Inference worker log directory")
        except (OSError, PathBoundaryError) as exc:
            store.update_job(job_id, status="failed", phase="worker_log_path_failed",
                             message="Could not create a safe inference worker log directory.",
                             error={"type": type(exc).__name__, "message": str(exc)})
            raise HTTPException(status_code=500, detail=f"Could not create inference worker log directory: {exc}") from exc

        # The worker is persistent for the lifetime of this API process. Reusing the
        # child also reuses app.state.inference_adapter_cache, so ONNX/PyTorch model
        # initialization is paid only for the first job after worker startup.
        worker_log_path = worker_log_dir / "persistent_worker.log"
        if is_link_or_reparse_point(worker_log_path):
            store.update_job(job_id, status="failed", phase="worker_log_path_failed",
                             message="Inference worker log path is unsafe.", error={"type": "unsafe_log_path"})
            raise HTTPException(status_code=500, detail="Inference worker log path is a link or Windows reparse point.")
        worker_env = os.environ.copy()
        package_root = str(Path(__file__).resolve().parent.parent)
        existing_pythonpath = worker_env.get("PYTHONPATH", "")
        worker_env["PYTHONPATH"] = package_root + (os.pathsep + existing_pythonpath if existing_pythonpath else "")
        creationflags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            if os.name == "nt" else 0
        )

        def start_persistent_inference_worker():
            """Start a headless serial worker whose stdin accepts persisted job ids."""
            with worker_log_path.open("ab") as worker_log:
                child = subprocess.Popen(
                    [sys.executable, "-m", "thermoai.inference_worker",
                     "--database", str(database_path), "--serve"],
                    cwd=package_root, env=worker_env, stdin=subprocess.PIPE,
                    stdout=worker_log, stderr=subprocess.STDOUT, close_fds=True,
                    creationflags=creationflags, start_new_session=(os.name != "nt"),
                    text=True, encoding="utf-8", bufsize=1,
                )
            return child

        channel = getattr(app.state, "inference_worker_channel", None)
        if channel is None:
            channel = PersistentWorkerChannel(start_persistent_inference_worker,
                                              lock=app.state.inference_worker_lock)
            app.state.inference_worker_channel = channel

        try:
            process = channel.dispatch(job_id)
            app.state.inference_worker_process = process
        except (OSError, BrokenPipeError) as exc:
            # A broken warm process is discarded. The active job is not silently
            # retried: the supervisor will persist a clear start/dispatch failure.
            failed_worker = channel.process
            if failed_worker is not None:
                channel.discard(failed_worker)
            app.state.inference_worker_process = None
            store.update_job(job_id, status="failed", phase="worker_start_failed",
                             message="Could not dispatch the job to the persistent inference worker.",
                             error={"type": type(exc).__name__, "message": str(exc)})
            raise HTTPException(status_code=500, detail=f"Could not start/dispatch inference worker: {exc}") from exc

        try:
            store.attach_worker_process(
                job_id, "inference_process", process.pid, process_identity_for_pid(process.pid),
                metadata={"worker_log": str(worker_log_path), "worker_mode": "persistent_headless",
                          "cancel_file": str(app_home / "cache" / "inference_workers" / f"{job_id}.cancel")},
            )
        except Exception as exc:
            # Do not leave a command running when its persistent process cannot be
            # durably identified in SQLite; terminate and let the next request start
            # a fresh worker after this job is marked failed.
            channel.discard(process)
            app.state.inference_worker_process = None
            try:
                store.update_job(job_id, status="failed", phase="worker_attach_failed",
                                 message="Could not attach the inference worker to its persistent job record.",
                                 error={"type": type(exc).__name__, "message": str(exc)})
            except Exception:
                logging.exception("Could not persist inference worker attachment failure for %s", job_id)
            raise HTTPException(status_code=500, detail="Could not attach the inference worker to its job record.") from exc
        with app.state.inference_processes_lock:
            app.state.inference_processes[job_id] = process

        def supervise_inference_worker() -> None:
            try:
                while True:
                    latest = store.get_job_status(job_id)
                    if latest is None or latest.get("status") not in {"queued", "running"}:
                        break
                    exit_code = process.poll()
                    if exit_code is not None:
                        cancelling = latest.get("phase") == "cancelling"
                        store.update_job(
                            job_id, status="cancelled" if cancelling else "failed",
                            phase="cancelled" if cancelling else "worker_exit",
                            message=("Inference worker exited after a cancellation request." if cancelling else
                                     f"Persistent inference worker exited unexpectedly with code {exit_code}."),
                            error=None if cancelling else {"type": "worker_exit", "exit_code": exit_code,
                                                             "log_path": str(worker_log_path)},
                        )
                        break
                    time.sleep(0.25)
            except Exception:
                logging.exception("Could not supervise persistent inference worker job %s", job_id)
                try:
                    latest = store.get_job_status(job_id)
                    if latest and latest.get("status") in {"queued", "running"}:
                        store.update_job(job_id, status="failed", phase="worker_supervision_failed",
                                         message="Inference worker supervision failed.",
                                         error={"type": "worker_supervision_failed",
                                                "log_path": str(worker_log_path)})
                except Exception:
                    logging.exception("Could not persist inference worker supervision failure for %s", job_id)
            finally:
                cancel_file = app_home / "cache" / "inference_workers" / f"{job_id}.cancel"
                try:
                    if not is_link_or_reparse_point(cancel_file) and is_regular_nonsymlink_file(cancel_file):
                        cancel_file.unlink(missing_ok=True)
                except OSError:
                    logging.warning("Could not remove inference cancellation marker for %s", job_id, exc_info=True)
                with app.state.inference_processes_lock:
                    app.state.inference_processes.pop(job_id, None)
                # A dead process must not remain cached; a live one stays warm for
                # the next job and is closed by the app shutdown hook.
                if process.poll() is not None:
                    channel.clear_if_exited(process)
                    if app.state.inference_worker_process is process:
                        app.state.inference_worker_process = None

        threading.Thread(target=supervise_inference_worker, daemon=True,
                         name=f"inference-supervisor-{job_id[:8]}").start()
        return {"job_id": job_id, "run_id": run_id, "project_id": project["id"], "model_id": model_id,
                "worker_pid": process.pid, "status": "queued", "worker_mode": "persistent_headless",
                "gsd_comparison": gsd_comparison}

    @app.get("/api/v1/detect/{job_id}/summary")
    def get_detection_job_summary(job_id: str) -> dict[str, Any]:
        """Return a compact review bootstrap payload without detection polygons."""
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        return persisted

    @app.get("/api/v1/detect/{job_id}")
    def get_detection_job(job_id: str) -> dict[str, Any]:
        persisted = store.get_job(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        result = persisted.get("result")
        if isinstance(result, dict) and result.get("image_detection_evidence_ref") and not result.get("image_detection_assets"):
            try:
                from .inference_evidence import read_image_detection_evidence
                result["image_detection_assets"] = read_image_detection_evidence(
                    app_home, str(persisted.get("project_id") or ""), job_id,
                    str(result["image_detection_evidence_ref"]),
                )
            except Exception as evidence_exc:
                raise HTTPException(status_code=409, detail=f"Source-image evidence could not be restored: {evidence_exc}") from evidence_exc
        return persisted

    @app.get("/api/v1/detect/{job_id}/status")
    def get_detection_job_status(job_id: str) -> dict[str, Any]:
        """Return progress without parsing the potentially large result payload."""
        persisted = store.get_job_status(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        return persisted

    def _persist_review_zip_task(job_id: str, task_id: str, status: str, *,
                                 descriptor: dict[str, Any] | None = None,
                                 error: str | None = None) -> dict[str, Any]:
        """Persist reviewed-ZIP lifecycle without changing the inference job's terminal status."""
        current = store.get_job_summary(job_id)
        if current is None or current.get("kind") != "inference":
            raise StoreError("Inference job disappeared while refreshing its reviewed image ZIP.")
        result = dict(current.get("result") or {})
        task = {"task_id": task_id, "status": status, "updated_at": datetime.now(timezone.utc).isoformat()}
        if descriptor is not None:
            result["image_detection_zip"] = descriptor
            task["descriptor"] = descriptor
        if error:
            task["error"] = str(error)
        result["review_image_zip_task"] = task
        progress = dict(current.get("progress") or {})
        progress["review_image_zip"] = task
        store.update_job(job_id, result=result, progress=progress,
                         message=("Reviewed image ZIP refreshed." if status == "completed" else
                                  f"Reviewed image ZIP {status}."))
        return task

    def _build_reviewed_image_detection_zip(job_id: str, task_id: str) -> dict[str, Any]:
        """Build an updated annotated-image ZIP away from the HTTP request thread."""
        from .config import load_class_map
        from .export import ExportError, create_image_detection_zip

        job = store.get_job_summary(job_id)
        if job is None or job.get("kind") != "inference":
            raise StoreError("Inference job not found.")
        if job.get("status") != "completed" or not isinstance(job.get("result"), dict):
            raise StoreError("The reviewed image ZIP is available after inference completes.")
        result = dict(job["result"])
        image_assets = result.get("image_detection_assets")
        source_root_value = result.get("image_zip_source_root")
        metadata = dict(result.get("image_zip_metadata") or {})
        if not isinstance(image_assets, list) or not image_assets:
            evidence_ref = result.get("image_detection_evidence_ref")
            if evidence_ref:
                try:
                    from .inference_evidence import read_image_detection_evidence
                    image_assets = read_image_detection_evidence(
                        app_home, str(job.get("project_id") or ""), job_id, str(evidence_ref)
                    )
                except Exception as evidence_exc:
                    raise StoreError(f"Persisted source-image evidence is unavailable: {evidence_exc}") from evidence_exc
        if not isinstance(image_assets, list) or not image_assets or not source_root_value:
            raise StoreError("This inference run has no persisted source-image evidence for ZIP regeneration.")
        detections = {item["id"]: item for item in store.list_detections(
            str(job.get("run_id") or ""), include_retired=False, include_excluded=True
        )}
        class_map = load_class_map()
        regenerated_assets = []
        excluded_count = 0
        for asset in image_assets:
            if not isinstance(asset, dict):
                continue
            cloned = dict(asset)
            rows = []
            for detection in asset.get("detections") or []:
                if not isinstance(detection, dict):
                    continue
                canonical_id = str(detection.get("canonical_review_detection_id") or detection.get("id") or "")
                persisted = detections.get(canonical_id)
                if persisted and persisted.get("excluded"):
                    excluded_count += 1
                    continue
                item = dict(detection)
                if persisted:
                    index = int(persisted["model_index"])
                    class_info = class_map.model_by_index.get(index)
                    item.update({
                        "class_index": index, "class_id": int(persisted["class_id"]),
                        "review_status": persisted["review_status"], "notes": persisted.get("notes") or "",
                        "excluded": False,
                        "module_id": persisted.get("module_id"),
                        "module_association": persisted.get("module_association"),
                    })
                    if class_info:
                        item["class_name"] = class_info["name"]
                        item["class_display_name"] = class_info["display_name"]
                rows.append(item)
            cloned["detections"] = rows
            if rows:
                regenerated_assets.append(cloned)
        if not regenerated_assets:
            raise StoreError("All source-image detections are excluded; there is nothing left to annotate in the ZIP.")

        export_dir = app_home / "projects" / str(job["project_id"]) / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        previous = dict(result.get("image_detection_zip") or {})
        previous_name = Path(str(previous.get("storage_name") or f"{job_id[:12]}_image_detections.zip")).stem
        storage_name = f"{previous_name}_reviewed_{uuid.uuid4().hex[:8]}.zip"
        archive_path = export_dir / storage_name
        archive_result = create_image_detection_zip(
            regenerated_assets, source_root=source_root_value,
            anomaly_output_folder=(result.get("anomaly_output_folder") or None),
            output_path=archive_path, archive_root_name=str(metadata.get("archive_root_name") or previous_name),
            metadata={**metadata, "reviewed_export": True,
                      "excluded_detection_count": excluded_count,
                      "reviewed_from_job": job_id},
            class_map=class_map,
        )
        export_id = store.register_export(
            str(job["project_id"]), "image_detection_zip", archive_path,
            run_id=job.get("run_id"), job_id=job_id, sha256=archive_result["sha256"],
            metadata={"file_name": archive_result["file_name"],
                      "image_count": archive_result["image_count"],
                      "annotated_image_count": archive_result["annotated_image_count"],
                      "detection_count": archive_result["detection_count"],
                      "excluded_detection_count": excluded_count, "reviewed": True},
        )
        descriptor = {
            "export_id": export_id, "file_name": archive_result["file_name"],
            "storage_name": storage_name,
            "download_url": f"/api/v1/detect/{job_id}/export-image-zip",
            "image_count": archive_result["image_count"],
            "annotated_image_count": archive_result["annotated_image_count"],
            "metadata_inventory_count": archive_result["metadata_inventory_count"],
            "detection_count": archive_result["detection_count"],
            "omitted_image_count": archive_result["omitted_image_count"],
            "sha256": archive_result["sha256"],
            "file_size_bytes": archive_result["file_size_bytes"],
            "reviewed": True, "excluded_detection_count": excluded_count,
        }
        latest = store.get_job_summary(job_id)
        if latest is None:
            raise StoreError("Inference job disappeared before reviewed ZIP completion could be recorded.")
        latest_result = dict(latest.get("result") or {})
        latest_result["image_detection_zip"] = descriptor
        completed_task = {"task_id": task_id, "status": "completed",
                          "descriptor": descriptor,
                          "updated_at": datetime.now(timezone.utc).isoformat()}
        latest_result["review_image_zip_task"] = completed_task
        latest_progress = dict(latest.get("progress") or {})
        latest_progress["review_image_zip"] = completed_task
        store.update_job(job_id, result=latest_result, progress=latest_progress,
                         message="Inference completed; reviewed image ZIP refreshed.")
        return descriptor

    def _run_reviewed_image_zip_task(job_id: str, task_id: str) -> None:
        try:
            _persist_review_zip_task(job_id, task_id, "running")
            descriptor = _build_reviewed_image_detection_zip(job_id, task_id)
            logging.info("Reviewed image ZIP task %s completed for inference job %s", task_id, job_id)
        except Exception as exc:
            logging.exception("Reviewed image ZIP task %s failed for inference job %s", task_id, job_id)
            try:
                _persist_review_zip_task(job_id, task_id, "failed", error=f"{type(exc).__name__}: {exc}")
            except Exception:
                logging.exception("Could not persist reviewed image ZIP failure for job %s", job_id)
        finally:
            with app.state.review_zip_tasks_lock:
                app.state.review_zip_tasks.pop(job_id, None)

    @app.post("/api/v1/detect/{job_id}/refresh-image-zip", status_code=202)
    def refresh_reviewed_image_detection_zip(job_id: str) -> dict[str, Any]:
        """Queue an updated reviewed-image ZIP and return immediately."""
        job = store.get_job_summary(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        if job.get("status") != "completed" or not isinstance(job.get("result"), dict):
            raise HTTPException(status_code=409, detail="The reviewed image ZIP is available after inference completes.")
        image_assets = job["result"].get("image_detection_assets")
        evidence_ref = job["result"].get("image_detection_evidence_ref")
        source_root_value = job["result"].get("image_zip_source_root")
        if (not isinstance(image_assets, list) or not image_assets) and not evidence_ref:
            raise HTTPException(status_code=409, detail="This inference run has no persisted source-image evidence for ZIP regeneration.")
        if not source_root_value:
            raise HTTPException(status_code=409, detail="This inference run has no source folder for ZIP regeneration.")
        with app.state.review_zip_tasks_lock:
            active = app.state.review_zip_tasks.get(job_id)
            if active:
                return {"job_id": job_id, "task_id": active["task_id"], "status": active["status"],
                        "status_url": f"/api/v1/detect/{job_id}/refresh-image-zip/status"}
            task_id = uuid.uuid4().hex
            task = {"task_id": task_id, "status": "queued"}
            app.state.review_zip_tasks[job_id] = task
        try:
            _persist_review_zip_task(job_id, task_id, "queued")
            thread = threading.Thread(target=_run_reviewed_image_zip_task, args=(job_id, task_id),
                                      daemon=True, name=f"reviewed-image-zip-{job_id[:8]}")
            thread.start()
            with app.state.review_zip_tasks_lock:
                if app.state.review_zip_tasks.get(job_id, {}).get("task_id") == task_id:
                    app.state.review_zip_tasks[job_id]["status"] = "running"
            return {"job_id": job_id, "task_id": task_id, "status": "queued",
                    "status_url": f"/api/v1/detect/{job_id}/refresh-image-zip/status"}
        except Exception as exc:
            with app.state.review_zip_tasks_lock:
                app.state.review_zip_tasks.pop(job_id, None)
            try:
                _persist_review_zip_task(job_id, task_id, "failed", error=f"{type(exc).__name__}: {exc}")
            except Exception:
                logging.exception("Could not persist reviewed image ZIP queue failure for %s", job_id)
            raise HTTPException(status_code=500, detail=f"Could not queue reviewed image ZIP: {exc}") from exc

    @app.get("/api/v1/detect/{job_id}/refresh-image-zip/status")
    def get_reviewed_image_zip_status(job_id: str) -> dict[str, Any]:
        """Poll only the small reviewed-ZIP task record, never the inference detections."""
        persisted = store.get_job_status(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        task = (persisted.get("progress") or {}).get("review_image_zip") or {}
        if not task:
            raise HTTPException(status_code=404, detail="No reviewed image ZIP task exists for this job.")
        if task.get("status") in {"queued", "running"}:
            with app.state.review_zip_tasks_lock:
                active = app.state.review_zip_tasks.get(job_id)
            if not active or active.get("task_id") != task.get("task_id"):
                # A process restart or unexpected worker loss interrupted the task.
                try:
                    _persist_review_zip_task(job_id, str(task.get("task_id") or "unknown"), "failed",
                                             error="Reviewed ZIP worker is no longer attached; request a new refresh.")
                except Exception:
                    logging.exception("Could not persist interrupted reviewed ZIP task for %s", job_id)
                return {"job_id": job_id, **task, "status": "failed",
                        "error": "Reviewed ZIP worker is no longer attached; request a new refresh."}
        return {"job_id": job_id, **task}

    @app.get("/api/v1/detect/{job_id}/export-image-zip")
    def download_image_detection_zip(job_id: str):
        """Download the immutable per-image detection package created by this inference job."""
        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        if job.get("status") != "completed":
            raise HTTPException(status_code=409, detail="Image-detection ZIP is available after inference has completed.")
        descriptor = ((job.get("result") or {}).get("image_detection_zip") or {})
        storage_name = str(descriptor.get("storage_name") or "")
        if not storage_name or Path(storage_name).name != storage_name:
            raise HTTPException(status_code=404, detail="This inference job has no image-detection ZIP export.")
        exports_root = app_home / "projects" / str(job["project_id"]) / "exports"
        try:
            export_path = resolve_within_root(exports_root, storage_name,
                                              label="Image-detection ZIP", must_exist=True)
        except PathBoundaryError as exc:
            raise HTTPException(status_code=404, detail="The registered image-detection ZIP is unavailable.") from exc
        if not export_path.is_file() or export_path.suffix.lower() != ".zip":
            raise HTTPException(status_code=404, detail="The registered image-detection ZIP is unavailable.")
        return FileResponse(export_path, media_type="application/zip",
                            filename=str(descriptor.get("file_name") or f"{job_id[:8]}_images.zip"),
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @app.post("/api/v1/detect/{job_id}/export-geojson")
    def export_detection_geojson(job_id: str, request: GeoJSONExportRequest) -> dict[str, Any]:
        """Export reviewed orthomosaic detections as a compact WGS84 FeatureCollection."""
        from .config import load_class_map
        from .export import ExportError, build_inference_geojson

        job = store.get_job(job_id)
        if job is None or job.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        if job.get("status") != "completed" or not isinstance(job.get("result"), dict):
            raise HTTPException(status_code=409, detail="GeoJSON export is available after inference has completed.")
        stored_assets = list(job["result"].get("assets") or [])

        stored_by_id = {str(asset.get("asset_id")): asset for asset in stored_assets}
        export_assets: list[dict[str, Any]] = []
        seen_asset_ids: set[str] = set()
        for submitted in request.assets:
            asset_id = submitted.asset_id
            if asset_id in seen_asset_ids:
                raise HTTPException(status_code=422, detail=f"Duplicate asset submitted for GeoJSON export: {asset_id}")
            seen_asset_ids.add(asset_id)
            stored = stored_by_id.get(asset_id)
            if stored is None:
                raise HTTPException(status_code=404, detail=f"Asset does not belong to this inference job: {asset_id}")
            if stored.get("coordinate_space") != "georeferenced":
                raise HTTPException(status_code=422, detail="Raw-image pixel detections cannot be exported as geographic GeoJSON.")
            stored_detections = {str(item.get("id")): item for item in (stored.get("detections") or [])}
            submitted_detections = []
            for item in submitted.detections:
                original = stored_detections.get(item.id)
                if original is None:
                    raise HTTPException(status_code=422, detail=f"Detection does not belong to the selected inference asset: {item.id}")
                detection_payload = item.model_dump()
                # Preserve source provenance from the server-side inference record.
                detection_payload["detection_source"] = original.get("detection_source")
                detection_payload["source_image"] = original.get("source_image")
                detection_payload["review_status"] = original.get("review_status", "needs_review")
                detection_payload["notes"] = original.get("notes", "")
                detection_payload["excluded"] = bool(original.get("excluded", False))
                detection_payload["module_id"] = original.get("module_id")
                detection_payload["module_association"] = original.get("module_association")
                if not detection_payload["excluded"]:
                    submitted_detections.append(detection_payload)
            export_assets.append({
                "asset_id": asset_id,
                "asset_path": stored.get("asset_path"),
                "asset_name": stored.get("asset_name"),
                "coordinate_space": stored.get("coordinate_space"),
                "crs": stored.get("crs"),
                "transform": stored.get("transform"),
                "width": stored.get("width"),
                "height": stored.get("height"),
                "detections": submitted_detections,
            })

        try:
            request_record = job.get("request") or {}
            module_dimension_metadata = {
                "module_dimensions_enabled": bool(request_record.get("use_module_dimensions", False)),
                "multiple_module_dimensions": bool(request_record.get("multiple_module_dimensions", False)),
                "module_dimensions": request_record.get("module_dimensions", []) or [],
                "module_dimension_unit": "m",
                "module_type": request_record.get("module_type", "other"),
                "module_type_warning": request_record.get("module_type_warning"),
                "module_association_enabled": bool(request_record.get("module_footprints_path")),
                "module_footprints_source": (Path(request_record["module_footprints_path"]).name
                                             if request_record.get("module_footprints_path") else None),
            }
            payload = build_inference_geojson(
                export_assets, class_map=load_class_map(), metadata=module_dimension_metadata
            )
            # Preserve the exact RFC 7946 payload returned to the browser and also
            # save an immutable copy linked to project/run/job for future adapters.
            export_dir = app_home / "projects" / job["project_id"] / "exports"
            export_dir.mkdir(parents=True, exist_ok=True)
            export_path = export_dir / f"{job_id}_{uuid.uuid4().hex[:8]}_reviewed.geojson"
            temp_path = export_path.with_suffix(export_path.suffix + ".tmp")
            export_bytes = (json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
            temp_path.write_bytes(export_bytes)
            os.replace(temp_path, export_path)
            export_sha256 = __import__("hashlib").sha256(export_bytes).hexdigest()
            export_id = store.register_export(
                job["project_id"], "geojson", export_path, run_id=job.get("run_id"),
                job_id=job_id, sha256=export_sha256,
                metadata={"feature_count": len(payload.get("features", [])),
                          "coordinate_reference_system": "EPSG:4326",
                          "reviewed": True, "source_job_id": job_id,
                          **module_dimension_metadata},
            )
        except ExportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not save/register GeoJSON export: {exc}") from exc
        return payload


    from .inference import InferenceMode
    from .inference_service import InferenceExecutionService

    inference_execution_service = InferenceExecutionService(
        store=store,
        request_model=DetectRequest,
        mode_type=InferenceMode,
        raw_image_paths=_raw_image_paths,
        run_detection_job=_run_detection_job,
    )
    app.state.inference_service = inference_execution_service
    app.state.execute_persisted_inference_job = inference_execution_service.execute
    app.state.training_executor = start_training

    # Jobs retained across an API restart no longer have their original
    # supervisor thread. Reap stale child identities periodically so a worker
    # that crashes later cannot reserve the accelerator forever.
    app.state.worker_reaper_stop = threading.Event()
    if recover_jobs:
        def reap_retained_workers() -> None:
            while not app.state.worker_reaper_stop.wait(3.0):
                try:
                    active_workers = store.list_active_worker_jobs()
                    for worker in active_workers:
                        pid = worker.get("worker_pid")
                        expected_identity = worker.get("worker_identity")
                        if not isinstance(expected_identity, str) or not expected_identity:
                            continue
                        current_identity = process_identity_for_pid(pid)
                        if current_identity == expected_identity:
                            continue
                        latest = store.get_job_status(worker["job_id"])
                        if latest is None or latest.get("status") not in {"queued", "running"}:
                            continue
                        cancelled = (str(latest.get("phase", "")).casefold() == "cancelling"
                                     or bool(worker.get("cancel_file") and Path(str(worker["cancel_file"])).exists()))
                        message = ("Retained worker exited after a cancellation request."
                                   if cancelled else
                                   "Retained worker exited without recording a terminal job state.")
                        try:
                            store.update_job(
                                worker["job_id"], status="cancelled" if cancelled else "failed",
                                phase="cancelled" if cancelled else "worker_liveness_lost",
                                message=message,
                                error=None if cancelled else {
                                    "type": "WorkerLivenessLost", "pid": pid,
                                    "expected_identity": expected_identity,
                                    "current_identity": current_identity,
                                },
                            )
                            logging.warning("Reaped retained %s worker for job %s (pid=%s)",
                                            worker.get("kind"), worker["job_id"], pid)
                        except Exception:
                            logging.exception("Could not persist retained worker loss for job %s", worker["job_id"])
                except Exception:
                    logging.exception("Retained worker reaper iteration failed")

        app.state.worker_reaper_thread = threading.Thread(
            target=reap_retained_workers, daemon=True, name="solar-pv-worker-reaper"
        )
        app.state.worker_reaper_thread.start()

    # A startup-only sweep avoids racing active exporters/trainers while keeping
    # abandoned generated artifacts from accumulating after process crashes.
    if not worker_mode and recover_jobs:
        try:
            from .retention import cleanup_managed_artifacts

            virtual_days = int(os.environ.get("SOLARPV_VIRTUAL_MERGE_RETENTION_DAYS", "14"))
            reviewed_days = int(os.environ.get("SOLARPV_REVIEWED_ZIP_RETENTION_DAYS", "30"))
            copilot_days = max(1, int(os.environ.get(
                "SOLARPV_COPILOT_INPUT_RETENTION_DAYS",
                str(settings.get().get("AI_COPILOT", {}).get("DetectionInputRetentionDays", 14)),
            )))
            app.state.managed_retention_report = cleanup_managed_artifacts(
                app_home, store, virtual_merge_retention_days=virtual_days,
                reviewed_zip_retention_days=reviewed_days,
                copilot_input_retention_days=copilot_days,
            )
            logging.info("Managed artifact retention completed: %s", app.state.managed_retention_report)
        except Exception:
            # Retention is maintenance only: malformed configuration or a database
            # read failure must never prevent the local inspection app from starting.
            app.state.managed_retention_report = {"aborted": True, "removed_count": 0}
            logging.exception("Managed artifact retention failed; existing artifacts were preserved")

    @app.on_event("shutdown")
    def stop_background_supervisors() -> None:
        app.state.worker_reaper_stop.set()
        # Closing stdin sends EOF to the persistent child. If a job is active,
        # it finishes normally before the child reads EOF and exits; do not hard-kill
        # a long production inference merely because the API is shutting down.
        channel = getattr(app.state, "inference_worker_channel", None)
        if channel is not None:
            channel.stop(grace_seconds=2.0)
        app.state.inference_worker_process = None

    return app
