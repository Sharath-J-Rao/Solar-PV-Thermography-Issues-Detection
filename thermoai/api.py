"""Minimal local API foundation. This is not yet the full product GUI/API."""
from __future__ import annotations
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastapi import FastAPI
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
from contextlib import asynccontextmanager, redirect_stdout, redirect_stderr, contextmanager
from datetime import datetime, timezone
from urllib.parse import urlsplit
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
from .worker_control import PersistentWorkerChannel, WorkerDispatchError
from .worker_host import HeadlessWorkerHost
from .training_models import TrainRequest


@contextmanager
def _borrow_raster(dataset):
    """Borrow a thread-local Rasterio handle without closing its cache entry."""
    yield dataset


from .schemas import (
    AICopilotActionRequest, AICopilotDeclineRequest, AITrainingChatRequest, AITrainingExperimentCompareRequest, AITrainingExperimentPlanRequest, AITrainingRecommendationRequest, AITrainingStartRequest,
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


def _execute_copilot_job_lifecycle_action(
    store: Any, app_home: str | Path, name: str, arguments: dict[str, Any],
) -> dict[str, Any]:
    """Dispatch an approved Co-Pilot job-control action through the shared lifecycle service."""
    from .job_lifecycle import JobLifecycleService

    job_id = str(arguments.get("job_id") or "")
    service = JobLifecycleService(store=store, app_home=app_home)
    if name == "cancel_job":
        return service.cancel(job_id)
    if name == "pause_job":
        return service.pause(job_id)
    if name == "resume_job":
        return service.resume(job_id)
    raise ValueError(f"Unsupported Co-Pilot job lifecycle action: {name}")


def create_app(database_path: str | Path, *, recover_jobs: bool = True,
               worker_mode: bool = False) -> FastAPI | HeadlessWorkerHost:
    # The isolated inference worker composes execution handlers from this module,
    # but it never serves HTTP. Avoid importing FastAPI/Starlette in that process;
    # the lightweight stand-ins below exist only so unused route declarations can
    # be evaluated while the headless host's decorators discard them.
    if worker_mode:
        FastAPI = None  # noqa: N806 - mirrors the API factory's conditional dependency
        Request = Any  # noqa: N806

        class HTTPException(RuntimeError):  # noqa: N818 - headless placeholder only
            def __init__(self, status_code: int = 500, detail: Any = None, **_kwargs: Any) -> None:
                super().__init__(str(detail if detail is not None else status_code))
                self.status_code = status_code
                self.detail = detail

        def Query(default: Any = None, **_kwargs: Any) -> Any:  # noqa: N802
            return default

        class _UnusedResponse:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                raise RuntimeError("HTTP response objects are unavailable in the headless worker.")

        FileResponse = HTMLResponse = Response = StreamingResponse = _UnusedResponse  # noqa: N806

        class BackgroundTask:  # noqa: N818 - headless placeholder only
            def __init__(self, *_args: Any, **_kwargs: Any) -> None:
                raise RuntimeError("Background response tasks are unavailable in the headless worker.")
    else:
        from fastapi import FastAPI, HTTPException, Query, Request
        from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
        from starlette.background import BackgroundTask

    def _bind_fastapi_request_type(handler):
        """Resolve Request from this factory's local FastAPI import before route registration.

        `from __future__ import annotations` stores local annotation names as strings.
        FastAPI evaluates those strings against the endpoint module globals, where the
        lazily imported Request symbol intentionally does not exist (headless workers
        must not import Starlette). Bind the concrete type on the function first.
        """
        handler.__annotations__["request"] = Request
        return handler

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
    from .vlm_review import VLMReviewLedger
    vlm_review_ledger = VLMReviewLedger(app_home / "vlm_review_proposals.sqlite3")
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
    @asynccontextmanager
    async def app_lifespan(live_app):
        """Own application-level background worker cleanup using FastAPI lifespan."""
        try:
            yield
        finally:
            stop_event = getattr(live_app.state, "worker_reaper_stop", None)
            if stop_event is not None:
                stop_event.set()
            # Do not let the daemon reaper outlive the application/SQLite store.
            # Its wait is event-driven; a bounded join also covers an iteration
            # already inside a DB query without making shutdown unbounded.
            reaper_thread = getattr(live_app.state, "worker_reaper_thread", None)
            if isinstance(reaper_thread, threading.Thread) and reaper_thread.is_alive():
                reaper_thread.join(timeout=4.0)
                if reaper_thread.is_alive():
                    logging.getLogger(__name__).warning(
                        "Worker reaper did not stop within the 4-second shutdown grace period"
                    )
            # EOF lets an active persistent inference job finish normally before
            # the child exits. Cleanup errors must not prevent the ASGI app from
            # completing shutdown or leave a stale process reference behind.
            channel = getattr(live_app.state, "inference_worker_channel", None)
            try:
                if channel is not None:
                    channel.stop(grace_seconds=2.0)
            except Exception:
                logging.getLogger(__name__).warning(
                    "Could not stop persistent inference worker cleanly during app shutdown", exc_info=True
                )
            finally:
                live_app.state.inference_worker_process = None

    app = (HeadlessWorkerHost(__version__) if worker_mode else
           FastAPI(title="Solar PV Thermography Detection App", version=__version__, lifespan=app_lifespan))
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
        elif request_host not in hosted_allowed_hosts and request_host not in {"127.0.0.1", "localhost", "::1"}:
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
                content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
                # FastAPI also parses JSON when Content-Type is absent. Preserve
                # headerless streaming only for the explicitly raw-body endpoints.
                route_path = request.url.path.rstrip("/")
                raw_body_route = (
                    route_path in {"/api/v1/backup/restore", "/api/v1/train/ai/attachments"}
                    or (request.method.upper() == "PUT"
                        and route_path.startswith("/api/v1/uploads/chunked/")
                        and len(route_path.split("/")) == 7)
                )
                is_json_body = (
                    content_type == "application/json" or content_type.endswith("+json")
                    or (not content_type and not raw_body_route)
                )
                # Only buffer JSON bodies for hosted path validation. Binary uploads
                # (GeoTIFF chunks, raw image attachments, etc.) must flow through
                # Request.stream() to their bounded disk spool; reading them here
                # would silently reintroduce whole-chunk RAM buffering in hosted mode.
                if request.method.upper() in {"POST", "PUT", "PATCH"} and is_json_body:
                    # Bound both declared and streamed sizes, including chunked HTTP bodies.
                    max_json_bytes = 16 * 1024 * 1024
                    declared = request.headers.get("content-length")
                    if declared is not None:
                        if not declared.isascii() or not declared.isdecimal() or len(declared) > 20:
                            return Response(content='{"detail":"Invalid Content-Length."}',
                                            status_code=400, media_type="application/json")
                        if int(declared) > max_json_bytes:
                            return Response(content='{"detail":"JSON request exceeds 16 MiB."}',
                                            status_code=413, media_type="application/json")
                    buffered = bytearray()
                    async for chunk in request.stream():
                        if len(buffered) + len(chunk) > max_json_bytes:
                            return Response(content='{"detail":"JSON request exceeds 16 MiB."}',
                                            status_code=413, media_type="application/json")
                        buffered.extend(chunk)
                    body = bytes(buffered)
                    del buffered
                    # Starlette's cached request must replay the consumed stream.
                    request._body = body
                    if body:
                        try:
                            payload = json.loads(body.decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
                            return Response(content='{"detail":"Invalid JSON request."}',
                                            status_code=400, media_type="application/json")
                        try:
                            _walk_paths(payload)
                        except RecursionError:
                            return Response(content='{"detail":"JSON nesting is too deep."}',
                                            status_code=400, media_type="application/json")
                    # BaseHTTPMiddleware replays the cached body once and then
                    # delegates disconnect handling to the original ASGI receive.
                    # Replacing receive with an endless body replay breaks that contract.
            except ValueError as exc:
                return Response(content=json.dumps({"detail": str(exc)}), status_code=403,
                                media_type="application/json")

        origin = request.headers.get("origin")
        if origin and request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            try:
                parsed_origin = urlsplit(origin)
                origin_scheme = parsed_origin.scheme.casefold()
                origin_port = parsed_origin.port or (443 if origin_scheme == "https" else 80)
            except ValueError:
                parsed_origin, origin_scheme, origin_port = None, "", None
            origin_host = parsed_origin.hostname.casefold() if parsed_origin and parsed_origin.hostname else None
            request_scheme = str(request.url.scheme or "").casefold()
            expected_port = request_port or (443 if request_scheme == "https" else 80)
            allowed_origin_host = request_host in ({"127.0.0.1", "localhost", "::1", "testserver"}
                                                   if deploy_mode == "desktop" else hosted_allowed_hosts)
            # An origin is the (scheme, host, port) tuple. Checking only host/port
            # would permit a forged cross-scheme Origin when an explicit port makes
            # the numeric ports match (for example http://host:443 -> https://host).
            # Browser Origin values contain no credentials, query, or fragment.
            origin_shape_valid = bool(
                parsed_origin is not None
                and parsed_origin.username is None and parsed_origin.password is None
                and parsed_origin.path in {"", "/"}
                and not parsed_origin.query and not parsed_origin.fragment
            )
            if (not origin_shape_valid or origin_scheme not in {"http", "https"}
                    or origin_scheme != request_scheme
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
    try:
        configured_cancel_grace = float(os.environ.get("SOLARPV_WORKER_CANCEL_GRACE_SECONDS", "120"))
    except (TypeError, ValueError):
        configured_cancel_grace = 120.0
    # Keep the deadline finite and bounded; a minimum of one second still allows
    # an explicitly configured short grace period in automated recovery checks.
    app.state.worker_cancel_grace_seconds = max(1.0, min(3600.0, configured_cancel_grace))
    # Coordinates API-side accelerator reservations with ONNX export. The durable
    # jobs table remains the cross-process authority once a training/inference job
    # has been inserted; this lock closes the small check-then-reserve race.
    app.state.detection_run_lock = threading.Lock()
    app.state.onnx_export_lock = threading.Lock()

    @contextmanager
    def accelerator_dispatch_guard():
        if not app.state.detection_run_lock.acquire(blocking=False):
            raise HTTPException(409, "The accelerator is reserved by another start/export operation. Try again shortly.")
        try:
            yield
        finally:
            app.state.detection_run_lock.release()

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
        from .routes.projects import build_router as build_projects_router
        from .routes.job_lifecycle import build_router as build_job_lifecycle_router
        from .job_lifecycle import JobLifecycleService
        app.include_router(build_settings_router(settings=settings, ui_state=ui_state, backup_lock=app.state.backup_lock,
                                                  secret_store=ai_secret))
        app.include_router(build_projects_router(store))
        app.include_router(build_job_lifecycle_router(JobLifecycleService(store=store, app_home=app_home)))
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
    @_bind_fastapi_request_type
    async def restore_application_backup(request: Request) -> dict[str, Any]:
        """Restore a raw ZIP request body after checksum/schema/job-state validation."""
        # A restore while workers are active could replace their durable job database.
        with store.connect() as connection:
            active_jobs = connection.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running','cancelling') OR CASE WHEN json_valid(progress_json) THEN json_extract(progress_json, '$.phase') = 'cancelling' ELSE 0 END"
            ).fetchone()[0]
            active_runs = connection.execute(
                "SELECT COUNT(*) FROM runs WHERE status IN ('queued','running')"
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
            with app.state.backup_lock, store.maintenance_lock:
                # Hold the same lock used by all in-process database transactions from the
                # final active-job check until restore finishes; this closes the queue/restore race.
                with store.connect() as connection:
                    active_jobs = connection.execute(
                        "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running','cancelling') OR CASE WHEN json_valid(progress_json) THEN json_extract(progress_json, '$.phase') = 'cancelling' ELSE 0 END"
                    ).fetchone()[0]
                    active_runs = connection.execute(
                        "SELECT COUNT(*) FROM runs WHERE status IN ('queued','running')"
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
    @_bind_fastapi_request_type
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
    @_bind_fastapi_request_type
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
                "For image changes, inspect detections first, identify exact boxes and classes, then propose specific edits. For visual pattern work, first call list_visual_patterns for the current job to retrieve saved, operator-approved patterns belonging to the same project/site. These persist across orthomosaics in that project; never use another project's pattern memory. Use list_detections with its next_cursor to page through relevant detection candidates, then call analyze_detection_patterns on at most 100 exact IDs per request. Crops are processed in sequential batches of at most 16. It sends only 20%-padded crops; never send a full orthomosaic or whole tile. When comparing a saved pattern, pass its exact pattern_id. Save a new pattern with save_visual_pattern only when the operator explicitly asks to remember it; the action requires explicit approval. Only use high-confidence, non-uncertain VLM suggested_changes to stage batch_reclassify_detections, carrying forward the exact proposal_id, source class and target class from the tool result. Never infer that every detection of a source class shares the same visual pattern. Never invent detection IDs or proposal IDs. Do not automatically start pattern analysis or save memory without the operator's instruction. "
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
                    if name == "analyze_detection_patterns" and conversation_id:
                        proposal_id = vlm_review_ledger.create(
                            conversation_id=conversation_id, job_id=str(arguments.get("job_id") or ""),
                            changes=value.get("suggested_changes") or [],
                        )
                        value["proposal_id"] = proposal_id
                        # Persist the actual VLM result so a later conversational approval can
                        # reference the exact detection IDs and proposal, without relying on UI state.
                        compact_findings = [
                            {
                                "detection_id": item.get("detection_id"),
                                "current_class_index": item.get("current_class_index"),
                                "current_class_name": item.get("current_class_name"),
                                "suggested_class": item.get("suggested_class"),
                                "confidence": item.get("confidence"),
                                "uncertain": item.get("uncertain"),
                                "pattern": str(item.get("pattern") or "")[:120],
                                "explanation": str(item.get("explanation") or "")[:160],
                            }
                            for item in (value.get("findings") or [])
                            if isinstance(item, dict)
                        ]
                        compact_context = {
                            "job_id": value.get("job_id"), "proposal_id": proposal_id,
                            "analysed_count": value.get("analysed_count"),
                            "matches_count": value.get("matches_count"),
                            "uncertain_count": value.get("uncertain_count"),
                            "suggested_changes": value.get("suggested_changes") or [],
                            "findings": compact_findings[:80],
                        }
                        store.append_ai_chat_message(
                            conversation_id, "assistant",
                            "VLM_PATTERN_ANALYSIS_RESULT: " + json.dumps(compact_context, ensure_ascii=False),
                        )
                    results.append({"tool": name, "result": value})
                else:
                    if conversation_id is None:
                        raise ValueError("State-changing actions require a saved Co-Pilot conversation. Start a conversation and retry.")
                    if name == "batch_reclassify_detections":
                        from .vlm_review import VLMReviewError
                        try:
                            vlm_review_ledger.validate(
                                str(arguments.get("proposal_id") or ""),
                                conversation_id=conversation_id,
                                job_id=str(arguments.get("job_id") or ""),
                                changes=arguments.get("changes") or [],
                            )
                        except VLMReviewError as exc:
                            raise ValueError(str(exc)) from exc
                    inherited_fields = list(arguments.pop("_inherited", []) or [])
                    token = create_pending_action(name, arguments, ledger=ai_action_ledger,
                                                  conversation_id=conversation_id)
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
            elif tool == "list_detections" and isinstance(res, dict):
                items = res.get("items") if isinstance(res.get("items"), list) else []
                lines.append(
                    f"Retrieved {len(items)} detection candidate(s) from {int(res.get('total_count') or len(items))} total."
                    + (" More pages remain." if res.get("has_more") else "")
                )
            elif tool == "list_visual_patterns" and isinstance(res, dict):
                patterns = res.get("patterns") if isinstance(res.get("patterns"), list) else []
                lines.append(f"Found {len(patterns)} saved project pattern(s).")
            elif tool == "analyze_detection_patterns" and isinstance(res, dict):
                lines.append(
                    f"VLM compared {int(res.get('analysed_count') or 0)} crops, found "
                    f"{int(res.get('matches_count') or 0)} high-confidence matches and "
                    f"{int(res.get('uncertain_count') or 0)} uncertain cases."
                )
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
            limit = min(100, max(1, int(arguments.get("limit", 100))))
            cursor = arguments.get("cursor")
            if cursor is not None and not isinstance(cursor, str):
                raise ValueError("Detection pagination cursor must be text.")
            model_index = arguments.get("model_index")
            if model_index is not None and (
                isinstance(model_index, bool) or not isinstance(model_index, int) or not 0 <= model_index <= 40
            ):
                raise ValueError("Detection model index must be between 0 and 40.")
            page = store.list_detections_page(
                job["run_id"], limit=limit, cursor=cursor, include_excluded=False,
                model_index=model_index,
            )
            return {
                "job_id": str(arguments.get("job_id") or ""),
                "total_count": int(page.get("total_count") or 0),
                "items": [
                    {"id": item.get("id"), "class_index": item.get("class_index"),
                     "class_name": item.get("class_name"), "confidence": item.get("confidence"),
                     "polygon": (item.get("geometry") or {}).get("polygon"),
                     "review_status": item.get("review_status")}
                    for item in page.get("items") or []
                ],
                "next_cursor": page.get("next_cursor"), "has_more": bool(page.get("has_more")),
            }
        if name == "list_visual_patterns":
            from .vlm_review import VLMReviewError
            job_id = str(arguments.get("job_id") or "").strip()
            job = store.get_job(job_id)
            if not job or job.get("kind") != "inference" or job.get("status") != "completed":
                raise ValueError("Project pattern memory requires a completed inference job.")
            try:
                return {"job_id": job_id, "project_id": job.get("project_id"),
                        "patterns": vlm_review_ledger.list_patterns(
                            str(job.get("project_id") or ""), limit=arguments.get("limit", 50))}
            except VLMReviewError as exc:
                raise ValueError(str(exc)) from exc
        if name == "analyze_detection_patterns":
            from .vlm_review import VLMReviewError, analyze_detection_patterns
            from .config import canonical_class_entries

            job_id = str(arguments.get("job_id") or "").strip()
            job = store.get_job(job_id)
            if not job or job.get("kind") != "inference" or job.get("status") != "completed" or not job.get("run_id"):
                raise ValueError("VLM pattern analysis requires a completed inference job.")
            detection_ids = arguments.get("detection_ids")
            instruction = str(arguments.get("instruction") or "").strip()
            pattern_id = str(arguments.get("pattern_id") or "").strip() or None
            if (not isinstance(detection_ids, list) or not 1 <= len(detection_ids) <= 100
                    or any(not isinstance(value, str) or not value.strip() for value in detection_ids)
                    or len(set(detection_ids)) != len(detection_ids)):
                raise ValueError("Select 1–100 unique detection IDs from the completed inference run; provider image requests are chunked to 16 crops.")
            selected = store.list_detections_by_ids(job["run_id"], detection_ids)
            if len(selected) != len(detection_ids):
                raise ValueError("One or more selected detections are not active in this inference run.")
            if any(item.get("excluded") for item in selected):
                raise ValueError("Excluded detections cannot be sent for VLM pattern analysis.")
            taxonomy = [
                {"model_index": int(item["model_index"]), "class_id": int(item["class_id"]),
                 "name": str(item["name"]), "display_name": str(item["display_name"])}
                for item in canonical_class_entries()
            ]
            pattern_memory = None
            if pattern_id:
                pattern_memory = vlm_review_ledger.get_pattern(str(job.get("project_id") or ""), pattern_id)
                if pattern_memory is None:
                    raise ValueError("Saved visual pattern was not found in this project. Patterns cannot be borrowed across projects.")
            try:
                return analyze_detection_patterns(
                    job_id=job_id, detections=selected, instruction=instruction,
                    class_taxonomy=taxonomy, pattern_memory=pattern_memory,
                )
            except VLMReviewError as exc:
                raise ValueError(str(exc)) from exc
        raise ValueError("This read tool is not available.")

    def copilot_action_summary(name: str, arguments: dict[str, Any], inherited_fields: list[str] | None = None) -> str:
        labels = {"change_setting": "Change application setting", "start_training": "Start training",
                  "start_detection": "Start detection", "cancel_job": "Stop job", "reclassify_detection": "Reclassify detection",
                  "batch_reclassify_detections": "Batch reclassify matching detections",
                  "save_visual_pattern": "Save visual pattern to this project's memory",
                  "remove_detection": "Exclude detection", "add_detection": "Add detection and training sample",
                  }
        if name == "batch_reclassify_detections":
            changes = arguments.get("changes") or []
            class_counts: dict[int, int] = {}
            for change in changes:
                try:
                    class_index = int(change.get("class_index"))
                except (TypeError, ValueError):
                    continue
                class_counts[class_index] = class_counts.get(class_index, 0) + 1
            targets = ", ".join(f"class {key}: {count}" for key, count in sorted(class_counts.items()))
            return f"Batch reclassify {len(changes)} matching detection(s) in this run; {targets}. Source-class checks and approval required."
        if name == "save_visual_pattern":
            pattern_name = str(arguments.get("name") or "Unnamed visual pattern")[:100]
            example_count = len(arguments.get("detection_ids") or [])
            return (f"Save visual pattern '{pattern_name}' with {example_count} reference crop(s) "
                    f"to the project memory for job {str(arguments.get('job_id') or '')[:128]}. Approval required.")
        suffix = f" (inherited from UI: {', '.join(inherited_fields)})" if inherited_fields else ""
        return labels.get(name, "Approve SolarPV action") + suffix + ": " + json.dumps(arguments, ensure_ascii=False)[:1200]

    def execute_copilot_action(name: str, arguments: dict[str, Any], *, conversation_id: str | None = None) -> Any:
        from .ai_copilot import resolve_setting_key, resolve_setting_section, sanitize_settings_section_values
        if name == "change_setting":
            section = resolve_setting_section(arguments.get("section", ""))
            key = resolve_setting_key(section, arguments.get("key", ""), allow_secret=False)
            updated = settings.update({section: {key: arguments.get("value")}})
            has_secret = bool(ai_secret is not None and ai_secret.has_value())
            return {"section": section, "key": key, "value": updated.get(section, {}).get(key),
                    "section_settings": sanitize_settings_section_values(section, updated.get(section, {}), has_secret_key=has_secret)}
        if name in {"cancel_job", "pause_job", "resume_job"}:
            return _execute_copilot_job_lifecycle_action(store, app_home, name, arguments)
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
        if name == "save_visual_pattern":
            from .config import load_class_map
            from .vlm_review import VLMReviewError

            job_id = str(arguments.get("job_id") or "").strip()
            job = store.get_job(job_id)
            if not job or job.get("kind") != "inference" or job.get("status") != "completed" or not job.get("run_id"):
                raise ValueError("Saving a visual pattern requires a completed inference job.")
            raw_ids = arguments.get("detection_ids")
            if not isinstance(raw_ids, list) or not 1 <= len(raw_ids) <= 8:
                raise ValueError("Select 1–8 representative detections to save as a visual pattern.")
            if any(not isinstance(value, str) or not value.strip() for value in raw_ids) or len(set(raw_ids)) != len(raw_ids):
                raise ValueError("Pattern reference detection IDs must be unique and non-empty.")
            selected = store.list_detections_by_ids(job["run_id"], raw_ids)
            if len(selected) != len(raw_ids) or any(item.get("excluded") for item in selected):
                raise ValueError("Every reference detection must be active in this inference run.")
            raw_target = arguments.get("target_class_index")
            target_entry = None
            if raw_target is not None:
                try:
                    target_entry = load_class_map().model_by_index[int(raw_target)]
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError("Pattern target class is outside the canonical taxonomy.") from exc
            try:
                return vlm_review_ledger.save_pattern(
                    project_id=str(job.get("project_id") or ""), job_id=job_id,
                    name=str(arguments.get("name") or ""),
                    description=str(arguments.get("description") or ""),
                    target_class_index=int(target_entry["model_index"]) if target_entry else None,
                    target_class_name=str(target_entry["display_name"]) if target_entry else None,
                    detections=selected,
                )
            except VLMReviewError as exc:
                raise ValueError(str(exc)) from exc
        if name == "batch_reclassify_detections":
            from .config import load_class_map
            from .vlm_review import VLMReviewError

            job_id = str(arguments.get("job_id") or "").strip()
            job = store.get_job(job_id)
            if not job or job.get("kind") != "inference" or job.get("status") != "completed" or not job.get("run_id"):
                raise ValueError("Batch reclassification requires a completed inference job.")
            if not conversation_id:
                raise ValueError("The approved batch action is not bound to a saved conversation.")
            changes = arguments.get("changes")
            if not isinstance(changes, list) or not 1 <= len(changes) <= 250:
                raise ValueError("Batch reclassification must contain 1–250 changes.")
            try:
                vlm_review_ledger.validate(
                    str(arguments.get("proposal_id") or ""), conversation_id=conversation_id,
                    job_id=job_id, changes=changes, consume=True,
                )
            except VLMReviewError as exc:
                raise ValueError(str(exc)) from exc
            class_map = load_class_map()
            normalized = []
            for raw in changes:
                try:
                    detection_id = str(raw["detection_id"])
                    class_index = int(raw["class_index"])
                    expected_class_index = int(raw["expected_class_index"])
                    class_entry = class_map.model_by_index[class_index]
                    if not 0 <= expected_class_index <= 40:
                        raise ValueError("The expected source class is outside the canonical taxonomy.")
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError("A batch entry contains an invalid detection or canonical class.") from exc
                normalized.append({
                    "detection_id": detection_id, "class_index": class_index,
                    "expected_class_index": expected_class_index,
                    "class_id": int(class_entry["class_id"]), "class_name": str(class_entry["name"]),
                    "class_display_name": str(class_entry["display_name"]),
                })
            return store.batch_reclassify_detections(
                job_id, normalized, rationale=str(arguments.get("rationale") or
                    "Operator-approved VLM pattern reclassification"),
            )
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
        pending = consume_pending_action(request.action_token, ledger=ai_action_ledger,
                                         conversation_id=request.conversation_id)
        if pending is None:
            raise HTTPException(status_code=404, detail="Action expired or was already used. Ask the Co-Pilot again.")
        name, arguments = pending
        try:
            result = execute_copilot_action(name, arguments, conversation_id=request.conversation_id)
            store.append_ai_chat_message(request.conversation_id, "assistant",
                "Approved action result: " + name + " — " + json.dumps(result, ensure_ascii=False)[:6000])
            return {"tool": name, "result": result}
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Could not complete {name}: {exc}") from exc

    @app.post("/api/v1/train/ai/actions/decline")
    def decline_copilot_action_route(request: AICopilotDeclineRequest) -> dict[str, Any]:
        from .ai_copilot import discard_pending_action
        declined = discard_pending_action(request.action_token, ledger=ai_action_ledger,
                                          conversation_id=request.conversation_id)
        if declined:
            sweep_copilot_attachments(force=True)
        return {"declined": declined}

    @app.post("/api/v1/train/ai/experiments/plan", status_code=201)
    def request_ai_training_experiment_plan(request: AITrainingExperimentPlanRequest) -> dict[str, Any]:
        """Persist a bounded plan for the stable source dataset; no training starts here."""
        from .ai_training import AITrainingError, request_experiment_plan, summarize_dataset, summarize_training_sources

        default_project = store.ensure_default_project()
        if request.project_id != default_project["id"]:
            raise HTTPException(status_code=422, detail="AI experiment planning currently supports the default training project only.")
        if bool(request.data_yaml) == bool(request.dataset_parent):
            raise HTTPException(status_code=422, detail="Provide exactly one source data.yaml or dataset parent folder.")
        if request.include_reviewed_missed_issues:
            raise HTTPException(
                status_code=422,
                detail="AI experiment planning does not yet fingerprint the separate Reviewed Missed Issues supplement. Disable that option for the experiment plan.",
            )
        try:
            saved_source: dict[str, Any]
            if request.dataset_parent:
                parent = Path(request.dataset_parent).expanduser().resolve(strict=True)
                negative_samples = negative_sample_store().collect_images()
                summary = summarize_training_sources(
                    parent, allowed_root=hosted_data_root,
                    validation_fraction=request.validation_fraction,
                    split_strategy=request.split_strategy, split_seed=request.split_seed,
                    negative_samples=negative_samples,
                )
                saved_source = {
                    "dataset_parent": str(parent),
                    "validation_fraction": request.validation_fraction,
                    "split_seed": request.split_seed,
                    "split_strategy": request.split_strategy,
                    "include_reviewed_missed_issues": False,
                }
            else:
                data_yaml = Path(str(request.data_yaml)).expanduser().resolve(strict=True)
                summary = summarize_dataset(data_yaml, allowed_root=hosted_data_root)
                saved_source = {"data_yaml": str(data_yaml)}
            prior = request.previous_comparison if isinstance(request.previous_comparison, dict) else None
            previous_comparison = None
            if prior:
                raw_ranking = prior.get("ranking") if isinstance(prior.get("ranking"), list) else []
                previous_comparison = {
                    "ranking": [
                        {
                            "job_id": str(item.get("job_id") or "")[:128],
                            "metrics": {
                                key: item.get("metrics", {}).get(key)
                                for key in ("map50_95", "map50", "precision", "recall")
                                if isinstance(item.get("metrics"), dict)
                            },
                        }
                        for item in raw_ranking[:12] if isinstance(item, dict)
                    ],
                    "selection_policy": str(prior.get("selection_policy") or "")[:500],
                }
            plan = request_experiment_plan(
                summary, request.current_config, previous_comparison=previous_comparison,
            )
            group_id = uuid.uuid4().hex
            candidates = []
            for candidate in plan["experiments"]:
                configuration = dict(candidate["configuration"])
                recommendation = {
                    **saved_source, "configuration": configuration, "dataset_summary": summary,
                    "experiment_group_id": group_id, "experiment_name": candidate["name"],
                    "experiment_index": candidate["index"],
                    "experiment_rationale": candidate["rationale"], "plan_rationale": plan["rationale"],
                }
                record = store.create_ai_training_recommendation(
                    uuid.uuid4().hex, default_project["id"], summary["dataset_fingerprint"],
                    "openai-compatible", os.environ.get("SOLARPV_AI_MODEL", ""), recommendation,
                )
                candidates.append({
                    "recommendation_id": record["id"], "status": record["status"],
                    "name": candidate["name"], "index": candidate["index"],
                    "configuration": configuration, "rationale": candidate["rationale"],
                })
        except AITrainingError as exc:
            status = 503 if "provider failed" in str(exc) else 422
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        except StoreError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "experiment_group_id": group_id, "dataset_fingerprint": summary["dataset_fingerprint"],
            "dataset_summary": summary, "rationale": plan["rationale"],
            "experiments": candidates, "requires_confirmation_per_experiment": True,
        }

    @app.post("/api/v1/train/ai/experiments/compare", status_code=200)
    def compare_ai_training_experiments(request: AITrainingExperimentCompareRequest) -> dict[str, Any]:
        """Compare planned runs on the same training-time fingerprint, validation set and verified weights."""
        import hashlib
        from .ai_training import AITrainingError, compare_validation_runs, summarize_dataset, summarize_training_sources
        from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file

        candidates = []
        comparison_fingerprint: str | None = None
        comparison_project_id: str | None = None
        if len(set(request.job_ids)) != len(request.job_ids):
            raise HTTPException(status_code=422, detail="Experiment comparison job IDs must be unique.")
        try:
            for job_id in request.job_ids:
                if not job_id or len(job_id) > 128:
                    raise HTTPException(status_code=422, detail="An experiment job ID is invalid.")
                job = store.get_job(job_id)
                if not job or job.get("kind") != "training" or job.get("status") != "completed":
                    raise HTTPException(status_code=422, detail=f"Training job {job_id} is missing or not completed.")
                # Only jobs launched from a saved AI plan carry a server-created context
                # bound to the single-use recommendation and its training-time fingerprint.
                job_request = job.get("request") if isinstance(job.get("request"), dict) else {}
                prepared = job_request.get("prepared_dataset_summary") if isinstance(job_request.get("prepared_dataset_summary"), dict) else {}
                context = prepared.get("ai_experiment_context") if isinstance(prepared.get("ai_experiment_context"), dict) else {}
                recommendation_id = str(context.get("recommendation_id") or "")
                recommendation = store.get_ai_training_recommendation(recommendation_id) if recommendation_id else None
                if (not recommendation or recommendation.get("status") != "started"
                        or str(recommendation.get("job_id") or "") != str(job_id)
                        or recommendation.get("project_id") != job.get("project_id")
                        or str(recommendation.get("dataset_fingerprint") or "") != str(context.get("dataset_fingerprint") or "")):
                    raise HTTPException(status_code=409, detail=f"Training job {job_id} is not linked to a valid AI experiment recommendation.")
                expected_fingerprint = str(context.get("dataset_fingerprint") or "")
                saved = recommendation.get("recommendation") if isinstance(recommendation.get("recommendation"), dict) else {}
                if context.get("source_kind") == "dataset_parent":
                    parent = Path(str(saved.get("dataset_parent") or "")).expanduser().resolve(strict=True)
                    negative_samples = negative_sample_store().collect_images()
                    validated_dataset = summarize_training_sources(
                        parent, allowed_root=hosted_data_root,
                        validation_fraction=float(saved.get("validation_fraction", 0.2)),
                        split_strategy=str(saved.get("split_strategy", "image")),
                        split_seed=int(saved.get("split_seed", 42)),
                        negative_samples=negative_samples,
                    )
                    expected_parent = str(saved.get("dataset_parent") or "")
                    actual_parent = str(context.get("dataset_parent") or "")
                    if not expected_parent or Path(actual_parent).expanduser().resolve(strict=True) != Path(expected_parent).expanduser().resolve(strict=True):
                        raise HTTPException(status_code=409, detail="Training job dataset parent does not match its approved experiment plan.")
                elif context.get("source_kind") == "data_yaml":
                    data_yaml = Path(str(saved.get("data_yaml") or "")).expanduser().resolve(strict=True)
                    validated_dataset = summarize_dataset(data_yaml, allowed_root=hosted_data_root)
                else:
                    raise HTTPException(status_code=422, detail=f"Training job {job_id} has no supported experiment source.")
                current_fingerprint = str(validated_dataset.get("dataset_fingerprint") or "")
                if not current_fingerprint or current_fingerprint != expected_fingerprint:
                    raise HTTPException(status_code=409, detail=f"Dataset for training job {job_id} changed after it was started; it cannot be compared.")
                if comparison_fingerprint is None:
                    comparison_fingerprint = current_fingerprint
                    comparison_project_id = str(job.get("project_id") or "")
                elif current_fingerprint != comparison_fingerprint:
                    raise HTTPException(status_code=409, detail="Experiment runs use different dataset fingerprints; compare only runs trained on the same unchanged dataset.")
                elif str(job.get("project_id") or "") != comparison_project_id:
                    raise HTTPException(status_code=403, detail="Experiment runs belong to different projects.")

                result = job.get("result") if isinstance(job.get("result"), dict) else {}
                metrics = result.get("metrics")
                model_id = str(result.get("model_id") or "")
                model = store.get_model_version(model_id) if model_id else None
                if not model or model.get("project_id") != job.get("project_id"):
                    raise HTTPException(status_code=422, detail=f"Training job {job_id} has no registered model artifact.")
                model_path = Path(str(model.get("weights_path") or "")).expanduser()
                if is_link_or_reparse_point(model_path) or not is_regular_nonsymlink_file(model_path):
                    raise HTTPException(status_code=422, detail=f"Model artifact for job {job_id} is missing or unsafe.")
                digest = hashlib.sha256()
                with model_path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                actual_sha = digest.hexdigest()
                if not model.get("sha256") or actual_sha != str(model["sha256"]).lower():
                    raise HTTPException(status_code=409, detail=f"Model artifact checksum for job {job_id} does not match the registry.")
                if not isinstance(metrics, dict) or not isinstance(metrics.get("metadata"), dict):
                    raise HTTPException(status_code=422, detail=f"Training job {job_id} has no recorded validation metadata.")
                metric_meta = metrics.get("metadata") or {}
                dataset_meta = metric_meta.get("dataset") if isinstance(metric_meta.get("dataset"), dict) else {}
                validation_count = int(dataset_meta.get("validation_image_count", dataset_meta.get("val_images", 0)) or 0)
                if validation_count < 1:
                    raise HTTPException(status_code=422, detail=f"Training job {job_id} did not record a held-out validation set.")
                metrics = dict(metrics)
                metric_meta = dict(metric_meta)
                dataset_meta = dict(dataset_meta)
                dataset_meta["validation_image_count"] = validation_count
                metric_meta["dataset"] = dataset_meta
                metrics["metadata"] = metric_meta
                candidates.append({
                    "job_id": job_id, "run_id": job.get("run_id"),
                    "status": job.get("status"), "model_id": model_id,
                    "model_path": str(model_path.resolve()), "model_sha256": actual_sha,
                    "dataset_fingerprint": current_fingerprint,
                    "metrics": metrics,
                })
            comparison = compare_validation_runs(candidates)
        except HTTPException:
            raise
        except (AITrainingError, OSError, ValueError, TypeError) as exc:
            raise HTTPException(status_code=422, detail=f"Experiment comparison could not be validated: {exc}") from exc
        comparison_id = uuid.uuid4().hex
        fingerprint = hashlib.sha256("|".join(sorted(request.job_ids)).encode("utf-8")).hexdigest()
        store.create_ai_training_recommendation(
            comparison_id, store.ensure_default_project()["id"], fingerprint,
            "internal-validation-comparator", "validation-only",
            {"comparison": comparison, "job_ids": request.job_ids},
        )
        return {"comparison_id": comparison_id, **comparison}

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
            config = validate_recommendation(saved["configuration"])
            train_fields = {key: config[key] for key in ("epochs", "batch", "imgsz_h", "imgsz_w")}
            if saved.get("dataset_parent"):
                from .ai_training import summarize_training_sources
                parent = Path(str(saved["dataset_parent"])).expanduser().resolve(strict=True)
                negative_samples = negative_sample_store().collect_images()
                summary = summarize_training_sources(
                    parent, allowed_root=hosted_data_root,
                    validation_fraction=float(saved.get("validation_fraction", 0.2)),
                    split_strategy=str(saved.get("split_strategy", "image")),
                    split_seed=int(saved.get("split_seed", 42)),
                    negative_samples=negative_samples,
                )
                if summary["dataset_fingerprint"] != record.get("dataset_fingerprint"):
                    raise HTTPException(status_code=409, detail="Source dataset changed since the experiment plan was created; scan and plan again.")
                training_request = TrainRequest(
                    dataset_parent=str(parent),
                    validation_fraction=float(saved.get("validation_fraction", 0.2)),
                    split_seed=int(saved.get("split_seed", 42)),
                    split_strategy=str(saved.get("split_strategy", "image")),
                    include_reviewed_missed_issues=False,
                    **train_fields,
                )
            elif saved.get("data_yaml"):
                data_yaml = Path(str(saved["data_yaml"])).expanduser().resolve(strict=True)
                summary = summarize_dataset(data_yaml, allowed_root=hosted_data_root)
                if summary["dataset_fingerprint"] != record.get("dataset_fingerprint"):
                    raise HTTPException(status_code=409, detail="Dataset changed since the recommendation was created; request new guidance.")
                training_request = TrainRequest(
                    data_yaml=str(data_yaml),
                    prepared_dataset_summary={"ai_experiment_context": {
                        "recommendation_id": request.recommendation_id,
                        "experiment_group_id": saved.get("experiment_group_id"),
                        "dataset_fingerprint": str(record["dataset_fingerprint"]),
                        "source_kind": "data_yaml",
                        "data_yaml": str(data_yaml),
                    }},
                    **train_fields,
                )
            else:
                raise AITrainingError("Saved AI recommendation has no supported source dataset.")
            source_context = {
                "recommendation_id": request.recommendation_id,
                "experiment_group_id": saved.get("experiment_group_id"),
                "dataset_fingerprint": str(record["dataset_fingerprint"]),
                "source_kind": "dataset_parent" if saved.get("dataset_parent") else "data_yaml",
                "dataset_parent": saved.get("dataset_parent"),
                "data_yaml": saved.get("data_yaml"),
                "validation_fraction": saved.get("validation_fraction", 0.2),
            }
            existing_summary = dict(training_request.prepared_dataset_summary or {})
            existing_summary["ai_experiment_context"] = source_context
            training_request = training_request.model_copy(update={"prepared_dataset_summary": existing_summary})
        except HTTPException:
            raise
        except (KeyError, TypeError, ValueError, OSError, AITrainingError) as exc:
            raise HTTPException(status_code=422, detail=f"Saved AI recommendation is invalid: {exc}") from exc
        if not store.claim_ai_training_recommendation(
                request.recommendation_id, str(record["project_id"]), str(record["dataset_fingerprint"])):
            raise HTTPException(status_code=409, detail="This AI recommendation has already been claimed or started.")
        start_handler = getattr(app.state, "start_training_handler", None)
        if not callable(start_handler):
            store.fail_ai_training_recommendation_claim(request.recommendation_id)
            raise HTTPException(status_code=503, detail="Training handler is unavailable.")
        try:
            result = start_handler(training_request)
            job_id = str(result.get("job_id") or "") if isinstance(result, dict) else ""
            if not job_id:
                store.fail_ai_training_recommendation_claim(request.recommendation_id)
                raise HTTPException(status_code=500, detail="Training handler returned no job id; recommendation was marked failed.")
        except HTTPException:
            # The claim state lives in the claims table, not the constrained
            # recommendation.status column. This is safe to call even when an
            # inner failure path already marked the claim failed.
            store.fail_ai_training_recommendation_claim(request.recommendation_id)
            raise
        except Exception as exc:
            store.fail_ai_training_recommendation_claim(request.recommendation_id)
            raise HTTPException(status_code=503, detail=f"Could not start AI-recommended training: {type(exc).__name__}: {exc}") from exc
        if not store.complete_ai_training_recommendation_claim(request.recommendation_id, job_id):
            raise HTTPException(status_code=409, detail="AI training recommendation claim was lost before finalization.")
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
                with accelerator_dispatch_guard():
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
                        from .process_tree import terminate_process_tree
                        terminate_process_tree(
                            process, expected_identity=process_identity_for_pid(process.pid),
                            grace_seconds=2.0, kill_grace_seconds=2.0,
                        )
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
                    from .process_tree import terminate_process_tree
                    terminate_process_tree(
                        process, expected_identity=process_identity_for_pid(process.pid),
                        grace_seconds=2.0, kill_grace_seconds=2.0,
                    )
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
                # The reservation lock was acquired by this launch attempt even if
                # it failed before the durable job row existed. Always release it.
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

        # The worker execution body is framework-independent. The API retains only
        # route dispatch and preflight validation; the same runner is composed
        # directly by run_training_worker.py without constructing this app.
        from .training_job_runner import execute_training_job

        from .training_worker_service import TrainingWorkerContext
        from .training_worker_services import TrainingWorkerServices

        worker_context = TrainingWorkerContext.model_validate(app.state.training_worker_context or {})
        worker_services = TrainingWorkerServices(
            context=worker_context, app_home=app_home, store=store, settings=settings,
        )
        # Preserve the worker-mode lock and current snapshot identity while routing
        # through the same explicit service contract used by run_training_worker.py.
        worker_services.training_run_lock = app.state.training_run_lock
        worker_services.active_training_job_id = app.state.active_training_job_id
        return execute_training_job(
            request,
            services=worker_services,
            http_exception_cls=HTTPException,
        )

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
                grayscale_mirror_parent=(Path(request.out_dir).expanduser() / "gray scale" / technology_folder
                                         if request.create_grayscale_mirror else None),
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
                create_grayscale_mirror=request.create_grayscale_mirror,
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/v1/hosted/files")
    def hosted_files(path: str = ""):
        """List only real entries within the configured hosted data root."""
        if deploy_mode != "hosted":
            raise HTTPException(status_code=404, detail="Hosted picker is unavailable.")
        try:
            root = hosted_data_root
            directory = Path(path) if path else root
            directory = directory.resolve(strict=True)
            directory.relative_to(root)
            if not directory.is_dir():
                raise ValueError("Not a directory")
            entries = []
            for child in directory.iterdir():
                if child.is_symlink():
                    continue
                try:
                    child.resolve(strict=True).relative_to(root)
                    if child.is_dir() or child.is_file():
                        entries.append({"name": child.name, "path": str(child), "directory": child.is_dir()})
                except (OSError, ValueError):
                    continue
                if len(entries) >= 2000:
                    break
            return {"path": str(directory), "parent": str(directory.parent) if directory != root else None,
                    "entries": sorted(entries, key=lambda entry: (not entry["directory"], entry["name"].casefold()))}
        except (OSError, ValueError):
            raise HTTPException(status_code=400, detail="Directory is unavailable within the hosted data root.")

    @app.post("/api/v1/browse")
    def browse_path(request: BrowseRequest) -> dict[str, str]:
        if deploy_mode == "hosted":
            raise HTTPException(status_code=403, detail="Native file dialogs are disabled in hosted mode.")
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
        if deploy_mode == "hosted":
            raise HTTPException(status_code=403, detail="Application folder changes are disabled in hosted mode.")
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
        from .inference import raster_window_to_rgb, get_raster_display_profile, _apply_raster_display_scaling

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
                                   resampling=Resampling.nearest if palette_values is not None else Resampling.bilinear, masked=True)
                    dataset_valid = ds.dataset_mask(out_shape=(out_h, out_w), resampling=Resampling.nearest) > 0
                    valid = ~np.ma.getmaskarray(data)
                    valid &= dataset_valid[None, :, :]
                    values = np.asarray(data.data)
                    if palette_values is None:
                        values = _apply_raster_display_scaling(values, indexes, ds.scales, ds.offsets)
                        valid &= np.isfinite(values)
                    rgb = raster_window_to_rgb(
                        values, valid, value_range, palette_values, channel_first=True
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
            from .inference import raster_window_to_rgb, get_raster_display_profile, _apply_raster_display_scaling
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
                # Palette rasters store categorical color-table indices, not
                # continuous measurements. Interpolating index values can create
                # synthetic palette entries/colors, so always use nearest-neighbor
                # for palette data and bilinear only for continuous raster bands.
                tile_resampling = Resampling.nearest if palette_values is not None else Resampling.bilinear
                data = dataset.read(
                    indexes=list(indexes), window=window,
                    out_shape=(len(indexes), 256, 256),
                    boundless=True, masked=True, resampling=tile_resampling,
                )
                dataset_valid = dataset.dataset_mask(
                    window=window, out_shape=(256, 256), boundless=True,
                    resampling=Resampling.nearest,
                ) > 0
                valid = ~np.ma.getmaskarray(data)
                valid &= dataset_valid[None, :, :]
                values = np.asarray(data.data)
                if palette_values is None:
                    values = _apply_raster_display_scaling(values, indexes, dataset.scales, dataset.offsets)
                    valid &= np.isfinite(values)
                rgb = raster_window_to_rgb(
                    values, valid, value_range, palette_values, channel_first=True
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
            active_training = store.get_latest_active_job("training")
            active_inference = store.get_latest_active_job("inference")
            if active_training or active_inference:
                active = active_training or active_inference
                raise HTTPException(409, detail=(
                    f"Wait for active {active.get('kind')} job {active.get('job_id')} before exporting ONNX."
                ))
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
            from .config import DEFAULT_CLASSES_PATH
            class_map = load_class_map()
            if release.class_map_hash != class_map.hash:
                class_map = load_class_map(DEFAULT_CLASSES_PATH.with_name("classes_v1.json"))
                if release.class_map_hash != class_map.hash:
                    raise ValueError("Exported checkpoint taxonomy is not recognized.")
            try:
                project = store.ensure_default_project()
                cmap = class_map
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
                "taxonomy_validation": "pending_worker_validation",
            }
            if model_format == ".pt":
                model_metadata["variant_note"] = "Variant not inferred from filename; checkpoint remains authoritative."
            else:
                model_metadata["inference_backend"] = "onnxruntime-obb"
                model_metadata["note"] = "ONNX metadata and 41-class model contract are validated when the inference worker loads the session."
            model_id = store.register_model_version(
                project["id"], weights.stem, weights,
                framework=("onnxruntime-yolo26-obb" if model_format == ".onnx" else "ultralytics-yolo26-obb"),
                variant=None, taxonomy_profile="unverified",
                class_map_sha256=None, metadata=model_metadata,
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
            with accelerator_dispatch_guard():
                run_id = store.create_inference_run_job_if_idle(
                    job_id, project["id"], db_mode, model_id, run_config
                )
        except HTTPException:
            raise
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

        # The worker is persistent for the lifetime of this API process. Its own
        # framework-independent runtime owns the adapter cache, so ONNX/PyTorch model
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

        dispatch_owner = uuid.uuid4().hex
        try:
            if not store.claim_worker_job(job_id, dispatch_owner, kind="inference"):
                raise HTTPException(status_code=409, detail="Could not atomically claim this inference job; another accelerator job may be active.")
            def attach_before_dispatch(worker_process: Any) -> None:
                # Persist the PID and creation identity before the command reaches
                # the warm worker, closing the API-crash window between dispatch and attach.
                worker_identity = process_identity_for_pid(worker_process.pid)
                if not worker_identity:
                    raise RuntimeError("Could not verify the inference worker process identity before dispatch.")
                store.attach_worker_process(
                    job_id, "inference_process", worker_process.pid, worker_identity,
                    metadata={"worker_log": str(worker_log_path), "worker_mode": "persistent_headless",
                              "cancel_file": str(app_home / "cache" / "inference_workers" / f"{job_id}.cancel")},
                    dispatch_owner=dispatch_owner,
                )

            process = channel.dispatch(job_id, dispatch_owner=dispatch_owner,
                                       before_send=attach_before_dispatch)
            app.state.inference_worker_process = process
        except (OSError, BrokenPipeError, WorkerDispatchError) as exc:
            # A broken warm process is discarded. The active job is not silently
            # retried: the supervisor will persist a clear start/dispatch failure.
            failed_worker = channel.process
            if failed_worker is not None:
                channel.discard(failed_worker)
            app.state.inference_worker_process = None
            store.update_job(job_id, dispatch_owner=dispatch_owner, status="failed", phase="worker_start_failed",
                             message="Could not dispatch the job to the persistent inference worker.",
                             error={"type": type(exc).__name__, "message": str(exc)})
            raise HTTPException(status_code=500, detail=f"Could not start/dispatch inference worker: {exc}") from exc

        with app.state.inference_processes_lock:
            app.state.inference_processes[job_id] = process

        def supervise_inference_worker() -> None:
            try:
                last_heartbeat = time.monotonic()
                while True:
                    if time.monotonic() - last_heartbeat >= 3.0:
                        if not store.heartbeat_worker_claim(job_id, dispatch_owner):
                            logging.warning("Inference worker claim was lost for job %s; supervisor stopped writing.", job_id)
                            break
                        last_heartbeat = time.monotonic()
                    latest = store.get_job_status(job_id)
                    if latest is None or latest.get("status") not in {"queued", "running"}:
                        break
                    exit_code = process.poll()
                    if exit_code is not None:
                        cancelling = latest.get("phase") == "cancelling"
                        store.update_job(
                            job_id, dispatch_owner=dispatch_owner,
                            status="cancelled" if cancelling else "failed",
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
                        store.update_job(job_id, dispatch_owner=dispatch_owner,
                                         status="failed", phase="worker_supervision_failed",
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
        # The worker may claim, start, or even finish before this HTTP response
        # is assembled; report the durable state rather than a stale queued default.
        latest_job = store.get_job_status(job_id) or {}
        return {"job_id": job_id, "run_id": run_id, "project_id": project["id"], "model_id": model_id,
                "worker_pid": process.pid, "status": latest_job.get("status", "running"),
                "phase": latest_job.get("phase"), "worker_mode": "persistent_headless",
                "gsd_comparison": gsd_comparison}

    @app.get("/api/v1/detect/{job_id}/summary")
    def get_detection_job_summary(job_id: str) -> dict[str, Any]:
        """Return a compact review bootstrap payload without detection polygons."""
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        return persisted

    @app.get("/api/v1/detect/{job_id}/vlm-patterns")
    def list_project_vlm_patterns(job_id: str) -> dict[str, Any]:
        """Return saved visual reference patterns for this run's project/site."""
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference" or persisted.get("status") != "completed":
            raise HTTPException(status_code=404, detail="Completed inference job not found.")
        try:
            patterns = vlm_review_ledger.list_patterns(str(persisted.get("project_id") or ""), limit=100)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Project visual pattern memory is unavailable: {exc}") from exc
        return {"job_id": job_id, "project_id": persisted.get("project_id"),
                "pattern_count": len(patterns), "patterns": patterns}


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
        current = store.get_raw_job_result(job_id)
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

        job = store.get_raw_job_result(job_id)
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
        latest = store.get_raw_job_result(job_id)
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
        job = store.get_raw_job_result(job_id)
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
                "run_id": job.get("run_id") or stored.get("run_id"),
                "measurement_state": stored.get("measurement_state"),
                "source_type": stored.get("source_type"),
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
                "runtime_provider": (job.get("progress") or {}).get("runtime_provider", "unknown"),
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
                        # Claimed inference commands are not sent until PID identity
                        # has been durably attached; no PID therefore means a safe
                        # pre-dispatch claim abandoned by an API restart.
                        if worker.get("kind") == "inference" and worker.get("dispatch_owner") and not pid:
                            if store.interrupt_worker_claim(worker["job_id"], str(worker["dispatch_owner"])):
                                logging.warning("Retired inference claim abandoned before command dispatch: job=%s",
                                                worker["job_id"])
                            continue
                        if not isinstance(expected_identity, str) or not expected_identity:
                            continue
                        current_identity = process_identity_for_pid(pid)
                        latest = store.get_job_status(worker["job_id"])
                        if latest is None or latest.get("status") not in {"queued", "running"}:
                            continue

                        # Cancellation must remain cooperative by default: let the
                        # worker reach its next safe batch/epoch boundary. If the API
                        # restarted, this same persisted deadline is enforced by the
                        # reaper even though the original supervisor thread is gone.
                        if (worker.get("kind") in {"training", "inference"}
                                and str(latest.get("phase", "")).casefold() == "cancelling"
                                and current_identity == expected_identity):
                            cancel_requested = worker.get("cancel_requested_utc")
                            try:
                                requested_at = datetime.fromisoformat(
                                    str(cancel_requested).replace("Z", "+00:00")
                                ) if cancel_requested else None
                                if requested_at is not None and requested_at.tzinfo is None:
                                    requested_at = requested_at.replace(tzinfo=timezone.utc)
                            except (TypeError, ValueError):
                                requested_at = None
                            grace = float(app.state.worker_cancel_grace_seconds)
                            elapsed = ((datetime.now(timezone.utc) - requested_at).total_seconds()
                                       if requested_at is not None else 0.0)
                            if requested_at is not None and elapsed >= grace:
                                try:
                                    from .process_tree import terminate_process_tree
                                    termination = terminate_process_tree(
                                        pid, expected_identity=expected_identity,
                                        grace_seconds=1.0, kill_grace_seconds=2.0,
                                    )
                                    if termination.get("verified") and termination.get("terminated"):
                                        latest_after_stop = store.get_job_status(worker["job_id"])
                                        if (latest_after_stop is not None
                                                and latest_after_stop.get("status") in {"queued", "running"}
                                                and str(latest_after_stop.get("phase", "")).casefold() == "cancelling"):
                                            progress = dict(latest_after_stop.get("progress") or {})
                                            progress.update({
                                                "cancel_timeout_enforced": True,
                                                "cancel_timeout_seconds": grace,
                                                "worker_termination": termination,
                                            })
                                            dispatch_owner = str((latest_after_stop.get("progress") or {}).get("dispatch_owner") or "")
                                            store.update_job(
                                                worker["job_id"],
                                                **({"dispatch_owner": dispatch_owner} if worker.get("kind") == "inference" and dispatch_owner else {}),
                                                status="cancelled", phase="cancelled_timeout",
                                                message=f"{str(worker.get('kind')).capitalize()} worker exceeded its cancellation grace period; its process tree was terminated.",
                                                progress=progress, error=None,
                                            )
                                            logging.warning(
                                                "Terminated retained training worker after cancellation timeout: job=%s pid=%s",
                                                worker["job_id"], pid,
                                            )
                                        continue
                                    if not termination.get("verified"):
                                        logging.warning(
                                            "Skipped cancellation timeout termination for job %s: %s",
                                            worker["job_id"], termination.get("reason", "identity check failed"),
                                        )
                                except Exception:
                                    logging.exception("Could not enforce training cancellation timeout for job %s", worker["job_id"])

                        if current_identity == expected_identity:
                            continue

                        # A claimed inference job is retired only after its recorded
                        # process identity is no longer present; never recover by lease age.
                        dispatch_owner = str((latest.get("progress") or {}).get("dispatch_owner") or "")
                        if worker.get("kind") == "inference" and dispatch_owner:
                            if store.interrupt_worker_claim(worker["job_id"], dispatch_owner):
                                logging.warning(
                                    "Retired abandoned inference claim after process identity loss: job=%s pid=%s",
                                    worker["job_id"], pid,
                                )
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

    return app
