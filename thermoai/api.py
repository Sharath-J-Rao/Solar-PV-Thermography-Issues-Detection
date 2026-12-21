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
import threading
import uuid
import time
import asyncio
import math
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from urllib.parse import urlsplit
from . import __version__
from .store import SQLiteStore, StoreError, SCHEMA_VERSION, process_identity_for_pid
from .filesystem import (PathBoundaryError, is_link_or_reparse_point, is_real_directory,
                         copy_regular_file_verified, is_regular_nonsymlink_file, open_regular_file_verified,
                         reject_linked_path_components, resolve_within_root)
from .diagnostics import configure_app_logging
from .secret_store import SecretStore
from .settings import FIELDS, SettingsError, SettingsStore
from .ui_state import UIStateStore
from .worker_control import PersistentWorkerChannel, WorkerDispatchError
from .worker_host import HeadlessWorkerHost
from .training_models import TrainRequest


from .schemas import (
    StandaloneVLMChatRequest,
    VLMCompareModelsRequest,
    AICopilotActionRequest, AICopilotDeclineRequest, AITrainingChatRequest, AITrainingExperimentCompareRequest, AITrainingExperimentPlanRequest, AITrainingRecommendationRequest, AITrainingStartRequest,
    DetectRequest,
    MakeDatasetRequest, MakeDatasetFolderRequest,
    PrepareDatasetRequest, ReviewedMissedIssueRequest,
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
if kind == "zip":
    opts["filetypes"] = [("ZIP archives", "*.zip"), ("All files", "*.*")]
sel = filedialog.askdirectory(**opts) if kind == "dir" else filedialog.askopenfilename(**opts)
root.destroy()
sys.stdout.write("\n" + json.dumps({"path": sel or ""}) + "\n")
"""


class DialogUnavailable(RuntimeError):
    pass


def run_native_dialog(kind: str, title: str, initial_dir: str = "", timeout: float = 600.0) -> str:
    """Show a native file/folder chooser in a child process and return the chosen path ('' if cancelled)."""
    from .bundle_paths import is_frozen_exe, windows_no_window_flags

    cmd = (
        [sys.executable, "--internal-dialog", kind, title, initial_dir]
        if is_frozen_exe()
        else [sys.executable, "-c", _DIALOG_SCRIPT, kind, title, initial_dir]
    )
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              creationflags=windows_no_window_flags())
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
    # Legacy callers use the same framework-free runtime as persistent workers.
    if worker_mode:
        from .worker_runtime import create_inference_runtime
        return create_inference_runtime(database_path)

    from fastapi import Body, FastAPI, HTTPException, Query, Request
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
    globals().setdefault("Request", Request)
    globals().setdefault("Response", Response)
    globals().setdefault("FileResponse", FileResponse)
    globals().setdefault("JSONResponse", JSONResponse)
    globals().setdefault("Query", Query)
    globals().setdefault("Body", Body)
    from starlette.requests import ClientDisconnect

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
    # Hosted deployments can optionally hand persisted inference jobs to a separate worker.
    inference_only_mode = os.environ.get("SOLARPV_INFERENCE_ONLY", "0").strip().lower() in {"1", "true", "yes", "on"}
    inference_dispatch_mode = os.environ.get("SOLARPV_INFERENCE_DISPATCH_MODE", "local").strip().casefold()
    if inference_dispatch_mode not in {"local", "external"}:
        raise RuntimeError("SOLARPV_INFERENCE_DISPATCH_MODE must be 'local' or 'external'.")
    if inference_dispatch_mode == "external" and deploy_mode != "hosted":
        raise RuntimeError("External inference dispatch requires hosted deployment mode.")
    # Desktop retains its existing Co-Pilot behavior; hosted defaults to opt-in.
    ai_flag = os.environ.get("SOLARPV_ENABLE_AI_COPILOT", "1" if deploy_mode == "desktop" else "0").strip().lower()
    if ai_flag not in {"0", "1", "true", "false", "yes", "no", "on", "off"}:
        raise RuntimeError("SOLARPV_ENABLE_AI_COPILOT must be a boolean (0/1/true/false).")
    ai_copilot_enabled = ai_flag in {"1", "true", "yes", "on"}
    ext_client_flag = os.environ.get("SOLARPV_ENABLE_EXTERNAL_CLIENT_API", "1").strip().lower()
    if ext_client_flag not in {"0", "1", "true", "false", "yes", "no", "on", "off"}:
        raise RuntimeError("SOLARPV_ENABLE_EXTERNAL_CLIENT_API must be a boolean (0/1/true/false).")
    external_client_api_enabled = ext_client_flag in {"1", "true", "yes", "on"}
    hosted_data_root = None
    hosted_token = ""
    hosted_allowed_hosts: set[str] = set()
    if deploy_mode == "hosted":
        configured_root = os.environ.get("SOLARPV_DATA_ROOT", "").strip()
        hosted_token = os.environ.get("SOLARPV_API_TOKEN", "").strip()
        jwt_configured = bool(
            os.environ.get("SOLARPV_JWT_SECRET", "").strip()
            or os.environ.get("SOLARPV_JWT_PUBLIC_KEY", "").strip()
            or os.environ.get("SOLARPV_JWT_JWKS_URL", "").strip()
        )
        hosted_allowed_hosts = {item.strip().casefold() for item in
                                os.environ.get("SOLARPV_ALLOWED_HOSTS", "").split(",") if item.strip()}
        if not configured_root or (len(hosted_token) < 32 and not jwt_configured) or not hosted_allowed_hosts:
            raise RuntimeError(
                "Hosted mode requires SOLARPV_DATA_ROOT, a SOLARPV_API_TOKEN of at least 32 characters "
                "(or JWT configuration), and comma-separated SOLARPV_ALLOWED_HOSTS."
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
    recovered_jobs = store.recover_interrupted_jobs(
        preserve_queued_inference=(inference_dispatch_mode == "external")
    ) if recover_jobs else 0
    # Temporary compatibility host while worker execution closures are being moved
    # into framework-independent application services. It does not build ASGI routes.
    from .raster_cache import RasterCacheLifecycle
    raster_cache = RasterCacheLifecycle()

    @asynccontextmanager
    async def app_lifespan(live_app):
        """Own application-level background worker cleanup using FastAPI lifespan."""
        email_stop = threading.Event()
        def email_loop():
            from .email_delivery import process_one
            while not email_stop.wait(5):
                try:
                    process_one(app_home)
                except Exception:
                    logging.exception("Email outbox processing failed")
        email_thread = threading.Thread(target=email_loop, daemon=True, name="email-outbox")
        email_thread.start()
        retention_stop = threading.Event()
        retention_thread: threading.Thread | None = None
        retention_interval = max(0, int(os.environ.get("SOLARPV_RETENTION_INTERVAL_SECONDS", "21600")))
        if recover_jobs:
            def retention_loop():
                # Defer initial housekeeping 5s past Uvicorn startup so GUI boot gets 100% I/O priority.
                if retention_stop.wait(5.0):
                    return
                try:
                    run_retention_sweep()
                except Exception:
                    logging.exception("Initial background managed artifact retention failed")
                if retention_interval <= 0:
                    return
                while not retention_stop.wait(retention_interval):
                    try:
                        run_retention_sweep()
                    except Exception:
                        logging.exception("Periodic managed artifact retention failed")
            retention_thread = threading.Thread(target=retention_loop, daemon=True, name="retention-sweep")
            retention_thread.start()
        try:
            yield
        finally:
            import asyncio
            retention_stop.set()
            if retention_thread is not None and retention_thread.is_alive():
                await asyncio.to_thread(retention_thread.join, 2)
            email_stop.set()
            await asyncio.to_thread(email_thread.join, 2)
            await asyncio.to_thread(raster_cache.close)
            dataset_service = getattr(live_app.state, "dataset_job_service", None)
            if dataset_service is not None:
                dataset_service.shutdown()
            stop_event = getattr(live_app.state, "worker_reaper_stop", None)
            if stop_event is not None:
                stop_event.set()
            # Do not let the daemon reaper outlive the application/SQLite store.
            # Its wait is event-driven; a bounded join also covers an iteration
            # already inside a DB query without making shutdown unbounded.
            reaper_thread = getattr(live_app.state, "worker_reaper_thread", None)
            if isinstance(reaper_thread, threading.Thread) and reaper_thread.is_alive():
                await asyncio.to_thread(reaper_thread.join, timeout=4.0)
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
                    await asyncio.to_thread(channel.stop, grace_seconds=2.0)
            except Exception:
                logging.getLogger(__name__).warning(
                    "Could not stop persistent inference worker cleanly during app shutdown", exc_info=True
                )
            finally:
                live_app.state.inference_worker_process = None

    app = FastAPI(title="HelioRise — Solar PV Thermography Workstation", version=__version__, lifespan=app_lifespan)
    try:
        from starlette.middleware.gzip import GZipMiddleware
        app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=4)
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal fallback at line 346", exc_info=True)
    from .auth import (
        AuthError,
        SlidingWindowRateLimiter,
        authenticate_bearer_token,
        record_auth_event,
        required_role_for_request,
        role_allows,
    )
    try:
        rate_limit_rpm = int(os.environ.get("SOLARPV_RATE_LIMIT_RPM", "0") or 0)
    except ValueError:
        rate_limit_rpm = 0
    app.state.rate_limiter = SlidingWindowRateLimiter(max_requests=rate_limit_rpm, window_seconds=60.0)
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
        public_health = (
            path in {"/api/v1/health", "/api/v1/healthz", "/api/v1/readyz"}
            or (request.method.upper() == "GET" and path == "/api/v1/system/email/gmail/callback")
        )
        if deploy_mode == "hosted" and path.startswith("/api/v1/") and not public_health:
            client_ip = request.client.host if request.client else None
            authorization = request.headers.get("authorization", "")
            scheme, _, supplied = authorization.partition(" ")
            if scheme.casefold() != "bearer":
                record_auth_event("auth_failed", path=path, method=request.method, client_ip=client_ip,
                                  status_code=401, reason="missing_bearer_scheme")
                return Response(content='{"detail":"A valid bearer token is required."}',
                                status_code=401, media_type="application/json",
                                headers={"WWW-Authenticate": "Bearer"})
            try:
                principal = authenticate_bearer_token(supplied, static_token=hosted_token or None)
            except AuthError as exc:
                record_auth_event("auth_failed", path=path, method=request.method, client_ip=client_ip,
                                  status_code=exc.status_code, reason=exc.detail)
                return Response(content=json.dumps({"detail": exc.detail}),
                                status_code=exc.status_code, media_type="application/json",
                                headers={"WWW-Authenticate": "Bearer"})
            allowed, retry_after = app.state.rate_limiter.allow(f"{client_ip or 'unknown'}:{principal.subject}")
            if not allowed:
                record_auth_event("rate_limited", path=path, method=request.method, client_ip=client_ip,
                                  subject=principal.subject, role=principal.role, tenant_id=principal.tenant_id,
                                  status_code=429, reason="rate_limit_exceeded")
                return Response(content='{"detail":"Rate limit exceeded. Retry later."}',
                                status_code=429, media_type="application/json",
                                headers={"Retry-After": str(retry_after)})
            needed_role = required_role_for_request(request.method, path)
            if not role_allows(principal.role, needed_role):
                record_auth_event("rbac_denied", path=path, method=request.method, client_ip=client_ip,
                                  subject=principal.subject, role=principal.role, tenant_id=principal.tenant_id,
                                  status_code=403, reason=f"requires_{needed_role}")
                return Response(content=json.dumps({"detail": f"Insufficient role ({principal.role}); requires {needed_role}."}),
                                status_code=403, media_type="application/json")
            request.state.principal = principal

        # Authorize hosted callers before reporting disabled feature availability.
        # This prevents a disabled endpoint from bypassing the usual API auth check.
        if not ai_copilot_enabled and path.startswith("/api/v1/train/ai/"):
            return Response(content='{"detail":"AI Advisor is disabled for this deployment."}',
                            status_code=404, media_type="application/json")
        if not external_client_api_enabled and path.startswith("/api/v1/plugin/"):
            return Response(content='{"detail":"External client integration API is disabled for this deployment."}',
                            status_code=404, media_type="application/json")

        if deploy_mode == "hosted" and path.startswith("/api/v1/") and not public_health:
            # Inspect only path-like request fields; replay the body so FastAPI can
            # parse it normally. Relative paths are resolved by their route-specific
            # roots, while every absolute client-supplied path must stay in DATA_ROOT.
            from pathlib import PureWindowsPath
            from urllib.parse import urlsplit as _urlsplit
            path_keys = {"path", "root", "asset", "asset_path", "source", "source_path", "source_root",
                         "dataset", "dataset_path", "folder", "folder_path", "directory",
                         "directory_path", "orthomosaic", "orthomosaic_path", "module_footprints_path",
                         "image_path", "weights_path", "data_yaml", "data_yaml_path", "out_dir"}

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
                    route_path in {"/api/v1/backup/restore", "/api/v1/train/ai/attachments", "/api/v1/vlm/attachments", "/api/v1/plugin/upload"}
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
                    # BaseHTTPMiddleware creates a downstream Request around the
                    # original receive callable; setting only request._body does not
                    # replay bytes to that new Request. Replay the buffered JSON once,
                    # then delegate to the original receive for disconnect handling.
                    original_receive = request._receive
                    body_replayed = False

                    async def replay_json_body_once():
                        nonlocal body_replayed
                        if not body_replayed:
                            body_replayed = True
                            return {"type": "http.request", "body": body, "more_body": False}
                        return await original_receive()

                    request._body = body
                    request._receive = replay_json_body_once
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
            except ClientDisconnect:
                return Response(content='{"detail":"Client disconnected while sending the request body."}',
                                status_code=400, media_type="application/json")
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
            "http_route": ("/shared-metrics/[redacted]" if request.url.path.startswith("/shared-metrics/") else request.url.path),
            "http_status": int(response.status_code),
            "duration_ms": round(elapsed_ms, 2), "deploy_mode": deploy_mode,
        })
        return response

    app.state.store = store
    app.state.ai_action_ledger = ai_action_ledger
    app.state.recovered_jobs = recovered_jobs
    app.state.home_dir = app_home
    app.state.database_path = database_path
    app.state.deploy_mode = deploy_mode
    app.state.inference_only_mode = inference_only_mode
    if inference_only_mode:
        @app.middleware("http")
        async def enforce_inference_only_boundary(request: Request, call_next):
            p = request.url.path.rstrip("/")
            if (any(p == pref or p.startswith(pref + "/") or p.startswith("/api/v1/annotation/export") for pref in ("/api/v1/train", "/api/v1/dataset", "/api/v1/labels", "/api/v1/model/export-onnx", "/api/v1/vlm/export-sft-rag", "/api/v1/vlm/sft-packages")) or p == "/api/v1/model/export-onnx-zip") and not (p.startswith("/api/v1/train/jobs/") and p.endswith("/detect")):
                return JSONResponse(status_code=403, content={"detail": "Training and dataset-authoring endpoints are disabled in standalone inference-only deployment (SOLARPV_INFERENCE_ONLY=1)."})
            if (p == "/api/v1/system/logs" or p.startswith("/api/v1/system/logs/")) and os.environ.get("SOLARPV_ALLOW_INFERENCE_ONLY_LOGS", "0").strip() != "1":
                return JSONResponse(status_code=403, content={"detail": "System log endpoints are disabled in standalone inference-only deployment unless SOLARPV_ALLOW_INFERENCE_ONLY_LOGS=1."})
            return await call_next(request)
    app.state.inference_dispatch_mode = inference_dispatch_mode
    app.state.ai_copilot_enabled = ai_copilot_enabled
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
    vlm_secret = SecretStore(app_home, name="vlm_api_key")
    app.state.ai_secret = ai_secret
    app.state.vlm_secret = vlm_secret
    from .ai_provider import configure_fallback as _configure_ai_fallback
    _configure_ai_fallback(settings, ai_secret, vlm_secret)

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
    def accelerator_dispatch_guard(*, wait_seconds: float = 0.0):
        # Hosted queue submissions must wait briefly for concurrent API admission
        # instead of returning 409 merely because another browser submitted at
        # the same instant. Desktop and export retain nonblocking semantics.
        if not app.state.detection_run_lock.acquire(timeout=wait_seconds):
            raise HTTPException(409, "The accelerator admission lock is busy. Retry the request.")
        try:
            yield
        finally:
            app.state.detection_run_lock.release()

    active_training = store.get_latest_active_job_status("training")
    if active_training:
        app.state.active_training_job_id = active_training["job_id"]

    def get_training_snapshot() -> dict[str, Any]:
        with app.state.training_snapshot_lock:
            snapshot = dict(app.state.training_snapshot)
        job_id = getattr(app.state, "active_training_job_id", None)
        job = store.get_job_status(job_id) if job_id else None
        terminal_transition = False
        if job is None or job.get("kind") != "training" or job.get("status") not in {"queued", "running", "cancelling"}:
            latest = store.get_latest_active_job_status("training")
            if latest:
                job_id = latest["job_id"]
                app.state.active_training_job_id = job_id
                job = store.get_job_status(job_id)
            elif job_id and job is not None and job.get("status") in {"completed", "failed", "cancelled", "interrupted"}:
                app.state.active_training_job_id = None
                terminal_transition = True
        if job and job.get("kind") == "training":
            progress = job.get("progress") or {}
            raw_phase = str(job.get("phase") or "")
            if raw_phase == "cancelling":
                visible_status = "cancelling"
            elif progress.get("pause_state") == "paused":
                visible_status = "paused"
            elif job.get("status") == "running" and raw_phase in {"worker_starting", "preparing", "dataset_prepared"} and not progress.get("run_dir"):
                visible_status = "preparing"
            else:
                visible_status = job.get("status")
            snapshot = {
                **snapshot,
                **progress,
                "status": visible_status,
                "phase": job.get("phase"),
                "message": job.get("message"),
                "updated_utc": job.get("updated_at"),
                "job_id": job_id,
                "run_id": job.get("run_id"),
                "error": job.get("error"),
            }
            if terminal_transition:
                with app.state.training_snapshot_lock:
                    app.state.training_snapshot.update(snapshot)
        elif str(snapshot.get("status") or "").strip().lower() in {"queued", "preparing", "running", "paused", "cancelling"}:
            # HR-77-04: Never return a stale active in-memory snapshot when SQLite reports no active training job.
            snapshot["status"] = "idle"
            snapshot["phase"] = None
            snapshot["job_id"] = None
            with app.state.training_snapshot_lock:
                app.state.training_snapshot["status"] = "idle"
                app.state.training_snapshot["phase"] = None
                app.state.training_snapshot["job_id"] = None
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
        """Recalculate a detection's module link in O(1) via SQLite without hydrating all detections."""
        job = store.get_job_summary(job_id)
        if not job or job.get("kind") != "inference" or job.get("status") != "completed" or not job.get("run_id"):
            return None
        request_record = job.get("request") or {}
        footprint_path = request_record.get("module_footprints_path")
        if not footprint_path:
            return None
        rows = store.list_detections_by_ids(str(job["run_id"]), [str(detection_id)])
        if not rows:
            return None
        det_row = rows[0]
        geom = det_row.get("geometry") if isinstance(det_row.get("geometry"), dict) else {}
        poly = geom.get("polygon") or det_row.get("polygon") or []
        if len(poly) < 3:
            return None
        det_asset_path = str(det_row.get("asset_path") or "").strip()
        try:
            norm_det_path = os.path.normcase(str(Path(det_asset_path).expanduser().resolve(strict=False))) if det_asset_path else ""
        except (OSError, RuntimeError, ValueError):
            norm_det_path = os.path.normcase(det_asset_path)
        result = job.get("result") or {}
        target_asset = None
        geo_assets = [a for a in (result.get("assets") or []) if isinstance(a, dict) and not a.get("detail_only")]
        for asset in (result.get("assets") or []):
            if not isinstance(asset, dict):
                continue
            ap = str(asset.get("asset_path") or asset.get("path") or "").strip()
            try:
                norm_ap = os.path.normcase(str(Path(ap).expanduser().resolve(strict=False))) if ap else ""
            except (OSError, RuntimeError, ValueError):
                norm_ap = os.path.normcase(ap)
            if norm_det_path and norm_ap == norm_det_path:
                target_asset = asset
                break
        if target_asset is None and len(geo_assets) == 1:
            target_asset = geo_assets[0]
        if target_asset is None:
            return None
        if target_asset.get("coordinate_space") != "georeferenced":
            return det_row.get("module_association")

        crs_val = str(target_asset.get("crs_wkt") or target_asset.get("crs") or geom.get("crs_wkt") or geom.get("crs") or "")
        transform_val = target_asset.get("transform") or geom.get("transform")
        try:
            from .module_association import associate_detection
            catalog = get_module_catalog(footprint_path, crs_val)
            association = associate_detection({"id": str(detection_id), "polygon": poly}, catalog, transform_val)
        except Exception as exc:
            association = {
                "state": "error", "reason": f"module_association_recalculation_failed: {type(exc).__name__}: {exc}",
                "module_id": None, "footprint_crs": str(target_asset.get("crs") or ""),
            }
        store.update_detection_module_association(job_id, detection_id, association)
        return association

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
                                              secret_store=ai_secret, vlm_secret_store=vlm_secret))
    from .routes.vlm_training import build_vlm_training_router
    from .vlm_trainer import VLMTrainingManager
    vlm_training_manager = VLMTrainingManager(
        store=store,
        app_home=app_home,
        settings_store=settings,
        hosted_mode=(deploy_mode == "hosted"),
        hosted_data_root=hosted_data_root,
    )
    app.state.vlm_training_manager = vlm_training_manager
    from .routes.feedback import build_feedback_router
    app.include_router(build_vlm_training_router(vlm_training_manager))
    app.include_router(build_feedback_router(store=store, app_home=app_home))
    app.include_router(build_projects_router(store))
    app.include_router(build_job_lifecycle_router(JobLifecycleService(store=store, app_home=app_home)))
    app.include_router(build_operations_router(
        state=app.state, store=store, version=app.version, deploy_mode=deploy_mode,
        schema_version=SCHEMA_VERSION, recovered_jobs=recovered_jobs,
    ))
    app.include_router(build_annotation_router(allowed_root=hosted_data_root if deploy_mode == "hosted" else None))
    app.include_router(build_label_router(allowed_root=hosted_data_root if deploy_mode == "hosted" else None))
    app.include_router(build_detection_review_router(store))
    from .routes.detection_status import build_router as build_detection_status_router
    app.include_router(build_detection_status_router(store=store, app_home=app_home,
                                                    vlm_review_ledger=vlm_review_ledger))
    app.include_router(build_job_events_router(store))
    app.include_router(build_dataset_index_router(
        store=store, allowed_root=hosted_data_root if deploy_mode == "hosted" else None,
    ))
    # Upload staging is app-owned in desktop mode and data-root jailed in hosted mode.
    upload_root = (hosted_data_root or app_home) / "uploads"
    app.include_router(build_chunked_upload_router(upload_root))


    from .routes.ui_root import build_router as build_ui_root_router
    app.include_router(build_ui_root_router(ai_copilot_enabled=ai_copilot_enabled))

    from .routes.maintenance import build_router as build_maintenance_router
    app.include_router(build_maintenance_router(
        store=store, app_home=app_home, backup_lock=app.state.backup_lock, version=app.version,
    ))

    from .routes.system_integrations import build_router as build_system_integrations_router
    app.include_router(build_system_integrations_router(
        settings=settings, store=store, app_home=app_home, deploy_mode=deploy_mode,
    ))

    from .routes.detection_actions import build_actions_router
    app.include_router(build_actions_router(
        store=store, app_home=app_home,
        refresh_detection_module_association=refresh_detection_module_association,
        hosted_data_root=hosted_data_root if deploy_mode == "hosted" else None,
        upload_root=upload_root,
        settings=settings,
        ui_state=ui_state,
        inference_dispatch_mode=inference_dispatch_mode,
        pump_inference_queue=lambda: getattr(app.state, "pump_local_inference_queue", lambda: None)(),
    ))

    def negative_sample_store():
        from .negative_samples import NegativeSampleStore
        return NegativeSampleStore(app_home / "negative_samples" / "negative_samples.json")

    from .routes.negative_samples import build_router as build_negative_samples_router
    app.include_router(build_negative_samples_router(negative_sample_store=negative_sample_store, store=store, app_home=app_home, allowed_root=hosted_data_root if deploy_mode == "hosted" else None))

    if ai_copilot_enabled:
        from .routes.copilot_support import build_router as build_copilot_support_router
        app.include_router(build_copilot_support_router(
            app_home=app_home, sweep_copilot_attachments=sweep_copilot_attachments,
        ))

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
            "weights_path": saved.get("p.weightsPath") or saved.get("weightsPath", ""),
            "module_type": saved.get("p.moduleType", ""),
            "mode": saved.get("p.inferMode", ""),
            "asset_path": saved.get("p.assetPath", ""),
            "reflectance_map_path": saved.get("p.reflectanceMapPath", ""),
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
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 968")
        merged = sanitize_ui_context(fallback)
        merged.update(live)
        if "conf" not in merged and det_settings.get("Conf") is not None:
            merged["conf"] = str(det_settings["Conf"])
        if "iou" not in merged and det_settings.get("NMS_IOU") is not None:
            merged["iou"] = str(det_settings["NMS_IOU"])
        return sanitize_ui_context(merged)

    @app.post("/api/v1/train/ai/test")
    def test_vlm_connection(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Test AI Co-Pilot (default) or VLM provider connection with strict target separation."""
        from .ai_provider import AIProviderError, test_connection
        raw_t = str((payload or {}).get("target") or "copilot").strip().casefold()
        target = "vlm_strict" if raw_t in {"vlm", "vlm_strict"} else "copilot"
        try:
            return test_connection(target=target)
        except AIProviderError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/v1/vlm/test")
    def test_dedicated_vlm_connection() -> dict[str, Any]:
        """Test ONLY the dedicated VLM provider configured under Settings -> Vision-Language Model (VLM)."""
        from .ai_provider import AIProviderError, test_connection
        try:
            return test_connection(target="vlm_strict")
        except AIProviderError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/train/ai/conversation/{conversation_id}")
    def get_ai_training_conversation(conversation_id: str) -> dict[str, Any]:
        """Restore a browser's bounded text-only Co-Pilot conversation."""
        try:
            normalized_id = str(uuid.UUID(conversation_id))
        except (TypeError, ValueError, AttributeError) as exc:
            raise HTTPException(status_code=422, detail="Invalid AI conversation identifier.") from exc
        return {"conversation_id": normalized_id, "messages": store.get_ai_chat_messages(normalized_id, limit=48),
                "retention": {"max_messages": 100, "max_age_days": 90}}

    @app.post("/api/v1/train/ai/conversation/{conversation_id}/clear")
    def clear_ai_training_conversation(conversation_id: str) -> dict[str, Any]:
        """Clear persisted AI Advisor conversation messages and any pending actions for that session."""
        from .ai_copilot import clear_pending_actions_for_conversation
        try:
            normalized_id = str(uuid.UUID(conversation_id))
        except (TypeError, ValueError, AttributeError) as exc:
            raise HTTPException(status_code=422, detail="Invalid AI conversation identifier.") from exc
        deleted_messages = store.clear_ai_chat_messages(normalized_id)
        discarded_actions = clear_pending_actions_for_conversation(normalized_id, ledger=ai_action_ledger)
        sweep_copilot_attachments(force=True)
        return {
            "cleared": True,
            "conversation_id": normalized_id,
            "deleted_messages": deleted_messages,
            "discarded_actions": discarded_actions,
        }


    @app.get("/api/v1/vlm/status")
    def get_standalone_vlm_status() -> dict[str, Any]:
        """Report dedicated VLM Review provider configuration and persistent VLM storage locations."""
        from .ai_provider import configured_vlm_only_providers

        vlm_list = configured_vlm_only_providers()
        proj = store.ensure_default_project()
        pid = str(proj.get("id") or "default")
        return {
            "configured": bool(vlm_list),
            "separate_from_copilot": True,
            "provider": vlm_list[0].name if vlm_list else None,
            "model": vlm_list[0].model if vlm_list else None,
            "base_url": vlm_list[0].base_url if vlm_list else None,
            "sft_packages_dir": str((app_home / "vlm_sft_packages" / pid).resolve(strict=False)),
            "pattern_memory_db": str(vlm_review_ledger.path),
            "rag_rules_file": str((app_home / "vlm_rag" / f"{pid}_rules.json").resolve(strict=False)),
        }

    @app.get("/api/v1/vlm/conversation/{conversation_id}")
    def get_standalone_vlm_conversation(conversation_id: str) -> dict[str, Any]:
        """Return VLM-only conversation turns stored separately from AI Co-Pilot."""
        from .vlm_review import VLMReviewError
        from .vlm_service import get_vlm_conversation_messages

        try:
            msgs = get_vlm_conversation_messages(vlm_review_ledger.path, conversation_id, limit=48)
            return {"conversation_id": str(uuid.UUID(conversation_id)), "messages": msgs}
        except (ValueError, VLMReviewError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/vlm/conversation/{conversation_id}/clear")
    def clear_standalone_vlm_conversation(conversation_id: str) -> dict[str, Any]:
        """Clear VLM-only conversation turns and pending VLM actions."""
        from .vlm_review import VLMReviewError
        from .vlm_service import clear_vlm_conversation

        try:
            return clear_vlm_conversation(vlm_review_ledger.path, conversation_id)
        except (ValueError, VLMReviewError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/vlm/chat")
    def standalone_vlm_review_chat(request: StandaloneVLMChatRequest) -> dict[str, Any]:
        """Dedicated vision-first VLM Detection Auditor endpoint (separate from AI Co-Pilot)."""
        from .ai_provider import AIProviderError
        from .vlm_review import VLMReviewError
        from .vlm_service import handle_standalone_vlm_chat

        try:
            return handle_standalone_vlm_chat(
                store=store,
                app_home=app_home,
                vlm_review_ledger=vlm_review_ledger,
                conversation_id=request.conversation_id,
                message=request.message,
                job_id=request.job_id,
                focused_detection_id=request.focused_detection_id,
                mode=request.mode,
                image_data_urls=request.image_data_urls,
                attachment_ids=request.attachment_ids,
            )
        except VLMReviewError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except AIProviderError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc


    @app.post("/api/v1/vlm/compare")
    def compare_vlm_models_route(request: VLMCompareModelsRequest) -> dict[str, Any]:
        from .ai_provider import AIProviderError
        from .vlm_review import VLMReviewError
        from .vlm_service import compare_vlm_models_on_target
        try:
            return compare_vlm_models_on_target(
                store=store, app_home=app_home, model_a=request.model_a, model_b=request.model_b,
                job_id=request.job_id, focused_detection_id=request.focused_detection_id,
                sample_limit=request.sample_limit, instruction=request.instruction,
            )
        except VLMReviewError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except AIProviderError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.get("/api/v1/jobs/{job_id}/log", response_model=None)
    def download_any_job_log(job_id: str):
        """Download complete persisted event timeline, status, and worker log tail for any Detect/Batch/Dataset/Training job."""
        safe_jid = str(job_id or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", safe_jid):
            raise HTTPException(status_code=422, detail="Invalid job identifier.")
        job_doc = store.get_job_status(safe_jid)
        if job_doc is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        events = []
        try:
            events = store.get_job_events(safe_jid, limit=2500)
        except Exception:
            events = []
        lines = [
            f"=== HelioRise Job Execution Log ({safe_jid}) ===",
            f"Kind: {job_doc.get('kind')} | Status: {job_doc.get('status')} | Phase: {job_doc.get('phase')}",
            f"Message: {job_doc.get('message')}",
        ]
        if job_doc.get("error"):
            lines.append(f"Error: {json.dumps(job_doc.get('error'), ensure_ascii=False)}")
        if job_doc.get("progress"):
            lines.append(f"Progress: {json.dumps(job_doc.get('progress'), ensure_ascii=False)}")
        lines.append("\n--- Persisted Event Timeline ---")
        for ev in events:
            lines.append(f"[{ev.get('created_at') or ''}] {ev.get('event_type') or ev.get('status') or 'event'}: {json.dumps(ev.get('payload') or ev, ensure_ascii=False)}")
        w_log = app_home / "logs" / f"training_worker_{safe_jid}.log"
        if is_regular_nonsymlink_file(w_log):
            lines.append("\n--- Worker Subprocess Log ---")
            lines.append(w_log.read_text(encoding="utf-8", errors="replace")[-512000:])
        if str(job_doc.get("kind") or "") == "inference":
            inf_log = app_home / "logs" / "inference_workers" / "persistent_worker.log"
            if is_regular_nonsymlink_file(inf_log):
                lines.append("\n--- Persistent Inference Worker Log (Tail) ---")
                lines.append(inf_log.read_text(encoding="utf-8", errors="replace")[-128000:])
            missed_jsonl = app_home / "logs" / "missed_detections_diagnostics.jsonl"
            if is_regular_nonsymlink_file(missed_jsonl):
                m_entries = []
                for raw_ln in missed_jsonl.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not raw_ln.strip():
                        continue
                    try:
                        rec = json.loads(raw_ln)
                        if isinstance(rec, dict) and str(rec.get("job_id") or "") == safe_jid:
                            m_entries.append(rec)
                    except Exception:
                        continue
                lines.append(f"\n--- Added / Imported Missed-Issue Diagnostics ({len(m_entries)}) ---")
                for rec in m_entries:
                    lines.append(
                        f"[{rec.get('recorded_utc') or rec.get('diagnosed_at_utc') or ''}] {rec.get('detection_id')} | "
                        f"class={rec.get('class_name')} | origin={rec.get('origin')} | "
                        f"reason={rec.get('reason_code')}: {rec.get('reason_summary') or rec.get('summary') or rec.get('reason_label') or ''}"
                    )
        body_bytes = ("\n".join(lines) + "\n").encode("utf-8")
        fname = f"{job_doc.get('kind') or 'job'}_{safe_jid[:12]}.log"
        return Response(
            content=body_bytes,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{fname}"'},
        )

    @app.get("/api/v1/system/logs")
    def list_downloadable_system_logs() -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        logs_root = app_home / "logs"
        if logs_root.is_dir() and not is_link_or_reparse_point(logs_root):
            for p in sorted(logs_root.iterdir(), key=lambda x: x.stat().st_mtime if x.exists() else 0.0, reverse=True):
                if is_regular_nonsymlink_file(p) and p.suffix.lower() in {".log", ".txt"}:
                    st_p = p.stat()
                    items.append({"name": p.name, "scope": "logs", "size_bytes": int(st_p.st_size), "download_url": f"/api/v1/system/logs/download?name={p.name}"})
        return {"logs": items[:100]}

    @app.get("/api/v1/system/logs/download", response_model=None)
    def download_system_log_file(name: str = Query(..., min_length=1, max_length=200)):
        if Path(name).name != name or Path(name).suffix.lower() not in {".log", ".txt"}:
            raise HTTPException(status_code=422, detail="Invalid log file name.")
        logs_root = (app_home / "logs").resolve()
        try:
            target = resolve_within_root(logs_root, name, label="System log file", must_exist=True)
        except (PathBoundaryError, FileNotFoundError, OSError):
            raise HTTPException(status_code=404, detail="Log file not found.")
        if not is_regular_nonsymlink_file(target):
            raise HTTPException(status_code=404, detail="Log file not found.")
        return FileResponse(target, media_type="text/plain; charset=utf-8", filename=target.name, headers={"Cache-Control": "no-store"})

    @app.post("/api/v1/vlm/actions/execute")
    def execute_standalone_vlm_action_route(request: AICopilotActionRequest) -> dict[str, Any]:
        """Execute an operator-approved VLM Review action from the dedicated VLM ledger."""
        from .vlm_review import VLMReviewError
        from .vlm_service import append_vlm_conversation_message, consume_vlm_pending_action, execute_vlm_approved_action

        if request.confirmed is not True:
            raise HTTPException(status_code=400, detail="Explicit approval is required.")
        pending = consume_vlm_pending_action(
            vlm_review_ledger.path, token=request.action_token, conversation_id=request.conversation_id
        )
        if pending is None:
            raise HTTPException(status_code=404, detail="VLM action expired or was already applied.")
        tool_name_vlm, arguments_vlm = pending
        try:
            result = execute_vlm_approved_action(
                name=tool_name_vlm,
                arguments=arguments_vlm,
                conversation_id=request.conversation_id,
                store=store,
                app_home=app_home,
                vlm_review_ledger=vlm_review_ledger,
                refresh_detection_module_association=refresh_detection_module_association,
            )
            append_vlm_conversation_message(
                vlm_review_ledger.path,
                request.conversation_id,
                "assistant",
                f"Applied VLM action: {tool_name_vlm}",
            )
            return {"tool": tool_name_vlm, "result": result}
        except (ValueError, VLMReviewError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/vlm/actions/decline")
    def decline_standalone_vlm_action_route(request: AICopilotDeclineRequest) -> dict[str, Any]:
        from .vlm_service import decline_vlm_pending_action

        declined = decline_vlm_pending_action(
            vlm_review_ledger.path, token=request.action_token, conversation_id=request.conversation_id
        )
        return {"declined": declined}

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
            raise HTTPException(status_code=422, detail="Invalid AI Advisor attachment ID.")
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
                if extension not in {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".btf", ".mbtiles"}:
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
                        logging.getLogger(__name__).debug("Non-fatal fallback at line 1280", exc_info=True)
            except (OSError, ValueError, TypeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise HTTPException(status_code=404, detail=f"AI Advisor attachment is missing or invalid: {exc}") from exc
        if attachment_ids:
            messages[-1]["content"] = [{"type": "text", "text": messages[-1]["content"] +
                                        "\n\nAttachments available to inspect and detect: " + "; ".join(attachment_descriptions)},
                                       *attachment_parts]
        if conversation_id:
            # Persist only the text the operator typed; attachment IDs and image bytes are not chat history.
            store.append_ai_chat_message(conversation_id, "user", user_text)
        try:
            chat_target = "vlm" if (ui_context.get("subtab") == "vlm" or ui_context.get("vlm_sidebar") == "true") else "copilot"
            if chat_target == "vlm":
                system = {"role": "system", "content": (
                    "You are the HelioRise VLM Detection Auditor & Reviewer working directly with the operator to audit YOLO26-OBB detections. "
                    "Your role is to inspect detections needing review visually via 20%-padded thermal crops + calibrated Delta-T and IEC TS 62446-3 / Site RAG rules, verify whether each detection is an accurate defect, misclassified defect, or false positive, and stage the operator's audit decisions. "
                    "By default, ONLY audit detections with review_status='needs_review' (pass review_status='needs_review' to list_detections, and do not re-audit already confirmed or rejected detections unless the operator explicitly names a single detection ID or asks to re-check all statuses). "
                    "Always inspect real run state first: use list_detections (paginated via next_cursor) and analyze_detection_patterns (1–100 exact detection IDs, processed in batches of at most 16 padded crops; never request full orthomosaics or whole tiles). "
                    "Check saved project/site patterns with list_visual_patterns when auditing recurring issues. "
                    "When the operator instructs you to confirm, reject, mark needs_review, exclude, reclassify, or add detections: "
                    "use review_detection or batch_review_detections (for confirming/rejecting/excluding/noting detections), "
                    "reclassify_detection or batch_reclassify_detections (for fixing classes using a saved VLM proposal_id from analyze_detection_patterns), "
                    "remove_detection (to exclude a single false positive), add_detection (to record a missed box), or save_visual_pattern (only when asked to remember a pattern). "
                    "Every state-changing tool stages a clean approval card so the operator can confirm and apply it immediately to the active run. Never invent IDs, classes, or results. "
                    + describe_ui_context(ui_context)
                )}
            else:
                system = {"role": "system", "content": (
                    "You are HelioRise AI Advisor. Use tools for real app state, standard and sequential training metrics (list_training_runs, get_training_metrics, get_live_training_metrics), concrete 24GB-VRAM run-settings recommendations (recommend_training_settings), and actions; never claim an action happened "
                    "unless its tool result confirms it. Read-only tools execute immediately. For every state-changing "
                    "tool, HelioRise asks the operator to confirm before execution. Never invent IDs, paths, classes, "
                    "or results. Valid settings sections are TRAINING, DETECTION, AI_COPILOT, VLM, GENERAL, PATHS, and UI; "
                    "use list_settings or get_setting with section only (omit key) to inspect all settings in a section "
                    "(e.g. TRAINING keys include Variant, BaseModel, RunName, Epochs, Batch, LR0, Patience, Optimizer, Device). "
                    "For image changes, inspect detections first, identify exact boxes and classes, then propose specific edits. For visual pattern work, first call list_visual_patterns for the current job to retrieve saved, operator-approved patterns belonging to the same project/site. These persist across orthomosaics in that project; never use another project's pattern memory. Use list_detections with its next_cursor to page through relevant detection candidates, then call analyze_detection_patterns on at most 100 exact IDs per request. Crops are processed in sequential batches of at most 16. It sends only 20%-padded crops; never send a full orthomosaic or whole tile. When comparing a saved pattern, pass its exact pattern_id. Save a new pattern with save_visual_pattern only when the operator explicitly asks to remember it; the action requires explicit approval. Only use high-confidence, non-uncertain VLM suggested_changes to stage batch_reclassify_detections, carrying forward the exact proposal_id, source class and target class from the tool result. Never infer that every detection of a source class shares the same visual pattern. Never invent detection IDs or proposal IDs. Do not automatically start pattern analysis or save memory without the operator's instruction. "
                    "Explain that adding a detection also records it as reviewed training feedback. "
                    "Attached image previews are user-provided; local attachment IDs may be used by start_detection. "
                    "Training jobs can be paused or resumed cooperatively at safe batch boundaries after explicit operator approval; you cannot edit application code. "
                    + describe_ui_context(ui_context)
                )}
            working_messages = [system, *messages]
            results: list[dict[str, Any]] = []
            actions: list[dict[str, Any]] = []
            response: dict[str, Any] = {}
            max_tool_rounds = 3
            for _round_idx in range(max_tool_rounds):
                response = chat(working_messages, tools=TOOLS, max_tokens=1600, temperature=0.1, target=chat_target)
                round_calls = list((response.get("tool_calls") or [])[:5])
                if not round_calls:
                    break
                round_read_outputs: list[dict[str, Any]] = []
                round_had_error = False
                for call in round_calls:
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
                            value = execute_copilot_read(name, arguments, default_vlm_needs_review=(chat_target == "vlm"))
                            if name == "analyze_detection_patterns" and conversation_id:
                                proposal_id = vlm_review_ledger.create(
                                    conversation_id=conversation_id, job_id=str(arguments.get("job_id") or ""),
                                    changes=value.get("suggested_changes") or [],
                                )
                                value["proposal_id"] = proposal_id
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
                                    "skipped_already_reviewed_count": value.get("skipped_already_reviewed_count", 0),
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
                            round_read_outputs.append({"tool": name, "result": value})
                        else:
                            if conversation_id is None:
                                raise ValueError("State-changing actions require a saved AI Advisor conversation. Start a conversation and retry.")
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
                        round_had_error = True
                        results.append({"tool": tool_name(call), "error": str(getattr(exc, "detail", exc))})
                # Continue into next follow-up round ONLY when read tools succeeded and no mutation is staged yet
                if actions or round_had_error or not round_read_outputs or (_round_idx + 1) >= max_tool_rounds:
                    break
                obs_blob = json.dumps(round_read_outputs, ensure_ascii=False)[:24000]
                working_messages.append({"role": "assistant", "content": str(response.get("content") or f"Executed read tool(s): {', '.join(r['tool'] for r in round_read_outputs)}.")})
                working_messages.append({"role": "user", "content": "TOOL_OBSERVATIONS (use these exact IDs/results to continue fulfilling the operator\'s request; stage approval actions if requested, or summarize clearly without re-running identical read calls):\n" + obs_blob})
        except AIProviderError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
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
        return "\n".join(lines) if lines else "Here is the requested HelioRise data."

    def validate_vlm_evidence_sources(detections: list[dict[str, Any]]) -> None:
        """Check persisted evidence paths before crop reads or provider transmission."""
        for item in detections:
            raw = Path(str(item.get("asset_path") or "")).expanduser()
            try:
                if hosted_data_root is not None:
                    # Chat attachments may be staged in this dedicated server-owned cache.
                    staged = app_home / "cache" / "ai_detection_inputs"
                    root = staged if raw.is_absolute() and raw.is_relative_to(staged) else hosted_data_root
                    reject_linked_path_components(app_home if root == staged else root, raw, label="VLM evidence")
                    resolve_within_root(root, raw, label="VLM evidence", must_exist=True)
                if not is_regular_nonsymlink_file(raw):
                    raise ValueError("Evidence is not a regular file.")
            except (OSError, RuntimeError, ValueError) as exc:
                raise ValueError("Selected VLM evidence is unavailable within the permitted source directories.") from exc

    def execute_copilot_read(name: str, arguments: dict[str, Any], *, default_vlm_needs_review: bool = False) -> Any:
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
            raw_progress = item.get("progress") if isinstance(item.get("progress"), dict) else {}
            safe_progress: dict[str, Any] = {}
            for p_key, p_val in raw_progress.items():
                norm_pk = str(p_key).casefold()
                if (
                    norm_pk in {"dispatch_owner", "worker_identity", "worker_pid"}
                    or norm_pk.endswith(("_path", "_dir", "_file", "_yaml", "_log", "_token"))
                ):
                    continue
                if isinstance(p_val, str):
                    safe_progress[p_key] = (
                        p_val.replace(str(app_home), "<APP_HOME>").replace(str(Path.home()), "<USER_HOME>")[:500]
                    )
                elif isinstance(p_val, (bool, int, float)) or p_val is None:
                    safe_progress[p_key] = p_val
            return {"job_id": item.get("job_id"), "kind": item.get("kind"), "status": item.get("status"),
                    "phase": item.get("phase"), "message": item.get("message"), "progress": safe_progress,
                    "error": error, "updated_at": item.get("updated_at")}
        if name == "list_detections":
            job = store.get_job_status(str(arguments.get("job_id", "")))
            if not job or job.get("kind") != "inference" or job.get("status") != "completed" or not job.get("run_id"):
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
            raw_rs = arguments.get("review_status")
            if raw_rs is None and default_vlm_needs_review:
                eff_review_status: str | None = "needs_review"
            elif raw_rs is None or str(raw_rs).strip().casefold() in {"", "all", "*"}:
                eff_review_status = None
            else:
                eff_review_status = str(raw_rs).strip().casefold()
            page = store.list_detections_page(
                job["run_id"], limit=limit, cursor=cursor, include_excluded=False,
                model_index=model_index, review_status=eff_review_status,
            )
            return {
                "job_id": str(arguments.get("job_id") or ""),
                "review_status_filter": eff_review_status or "all",
                "total_count": int(page.get("total_count") or 0),
                "items": [
                    {"id": item.get("id"), "class_index": item.get("class_index"),
                     "class_name": item.get("class_name"), "confidence": item.get("confidence"),
                     "delta_t_c": item.get("delta_t_c"), "t_max_c": item.get("t_max_c"),
                     "consensus_frame_count": item.get("consensus_frame_count"),
                     "polygon": (item.get("geometry") or {}).get("polygon"),
                     "review_status": item.get("review_status")}
                    for item in page.get("items") or []
                ],
                "next_cursor": page.get("next_cursor"), "has_more": bool(page.get("has_more")),
            }
        if name == "audit_folder_labels_for_ground":
            from .labelinspector import audit_dataset_labels_for_ground
            return audit_dataset_labels_for_ground(
                str(arguments.get("root") or ""),
                max_images=int(arguments.get("max_images") or 30),
                use_vlm=True,
                allowed_root=hosted_data_root if deploy_mode == "hosted" else None,
            )
        if name == "list_visual_patterns":
            from .vlm_review import VLMReviewError
            job_id = str(arguments.get("job_id") or "").strip()
            job = store.get_job_status(job_id)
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
            job = store.get_job_status(job_id)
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
            include_already_reviewed = bool(arguments.get("include_already_reviewed", False))
            skipped_already_reviewed = 0
            if not include_already_reviewed and len(selected) > 1:
                unreviewed = [
                    item for item in selected
                    if str(item.get("review_status") or "needs_review") not in {"confirmed", "rejected"}
                ]
                skipped_already_reviewed = len(selected) - len(unreviewed)
                selected = unreviewed
                if not selected:
                    return {
                        "job_id": job_id,
                        "instruction": instruction,
                        "analysed_count": 0,
                        "skipped_already_reviewed_count": skipped_already_reviewed,
                        "matches_count": 0,
                        "uncertain_count": 0,
                        "suggested_change_count": 0,
                        "provider_batch_count": 0,
                        "findings": [],
                        "suggested_changes": [],
                        "read_only": True,
                        "message": "All selected detections are already confirmed or rejected; only needs_review detections are sent to VLM by default.",
                    }
            validate_vlm_evidence_sources(selected)
            full_job_rec = store.get_job(job_id) or {}
            job_mod_type = str(
                (full_job_rec.get("request") or {}).get("module_type")
                or (full_job_rec.get("result") or {}).get("module_type")
                or ""
            ).strip() or None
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
                vlm_out = analyze_detection_patterns(
                    job_id=job_id, detections=selected, instruction=instruction,
                    class_taxonomy=taxonomy, pattern_memory=pattern_memory,
                    app_home=app_home, project_id=str(job.get("project_id") or "default"),
                    module_type=job_mod_type,
                )
                vlm_out["skipped_already_reviewed_count"] = skipped_already_reviewed
                return vlm_out
            except VLMReviewError as exc:
                raise ValueError(str(exc)) from exc
        if name == "list_training_runs":
            from .training import list_training_runs
            mode_f = str(arguments.get("mode") or "all").strip().casefold()
            lim = max(1, min(60, int(arguments.get("limit") or 25)))
            runs_dir = resolve_configured_runs_dir((settings.get().get("TRAINING") or {}).get("RunsDir"))
            snap = get_training_snapshot() or {}
            act_st = str(snap.get("status") or "").strip().lower()
            act_name = str(snap.get("run_name") or "").strip() or None if act_st in {"queued", "preparing", "running", "paused", "cancelling"} else None
            all_runs = list_training_runs(runs_dir, limit=lim, active_run_name=act_name, active_status=act_st if act_name else None)
            if mode_f == "sequential":
                all_runs = [r for r in all_runs if bool(r.get("is_sequential"))]
            elif mode_f == "standard":
                all_runs = [r for r in all_runs if not bool(r.get("is_sequential"))]
            return {"mode": mode_f, "count": len(all_runs), "runs": all_runs}
        if name == "get_live_training_metrics":
            from .training import TrainingDataError, read_run_metrics
            snap = get_training_snapshot() or {}
            rdir = snap.get("run_dir")
            if not rdir:
                return snap
            try:
                m_doc = read_run_metrics(rdir)
            except (TrainingDataError, OSError):
                m_doc = {"run_name": snap.get("run_name"), "metrics_available": False}
            return {**snap, "metrics": m_doc}
        if name == "get_training_metrics":
            from .training import TrainingDataError, read_run_metrics
            rname = str(arguments.get("run_name") or "").strip()
            if not rname or Path(rname).name != rname:
                raise ValueError("Provide a valid run_name from list_training_runs.")
            runs_root = Path(resolve_configured_runs_dir((settings.get().get("TRAINING") or {}).get("RunsDir"))).resolve(strict=True)
            cand_dir = resolve_within_root(runs_root, rname, label="Training run", must_exist=False)
            if cand_dir.parent != runs_root or not cand_dir.is_dir():
                raise ValueError(f"Training run {rname!r} was not found.")
            max_ep = max(1, min(100, int(arguments.get("max_epochs") or 60)))
            st_filter = arguments.get("stage_index")
            m_doc = read_run_metrics(cand_dir)
            if isinstance(m_doc.get("rows"), list) and len(m_doc["rows"]) > max_ep:
                m_doc["rows"] = m_doc["rows"][-max_ep:]
            if st_filter is not None and isinstance(m_doc.get("stages"), list):
                st_int = int(st_filter)
                m_doc["stages"] = [
                    s for pos_i, s in enumerate(m_doc["stages"], start=1)
                    if int(s.get("index") or pos_i) == st_int or pos_i == st_int
                ]
            if isinstance(m_doc.get("classwise"), dict) and isinstance(m_doc["classwise"].get("classes"), list):
                m_doc["classwise"]["active_classes_only"] = [
                    c for c in m_doc["classwise"]["classes"]
                    if int(c.get("instances") or 0) > 0 and not c.get("consolidated_into")
                ]
            return m_doc
        if name == "recommend_training_settings":
            from .ai_training import summarize_dataset, summarize_training_sources
            saved_tr = dict((settings.get() or {}).get("TRAINING") or {})
            saved_paths = dict((settings.get() or {}).get("PATHS") or {})
            goal = str(arguments.get("run_goal") or ("fine_tune" if saved_tr.get("FineTune") else "fresh_model")).strip()
            saved_ui_vals = (ui_state.get() or {}) if ui_state is not None else {}
            raw_yaml = str(arguments.get("data_yaml") or saved_ui_vals.get("dataYaml") or "").strip()
            raw_parent = str(arguments.get("dataset_parent") or saved_ui_vals.get("datasetParent") or saved_paths.get("TrainingInputFolder") or "").strip()
            ds_summary: dict[str, Any] = {}
            source_desc = "unscanned"
            if raw_yaml:
                yp = Path(raw_yaml).expanduser()
                if hosted_data_root is not None:
                    yp = resolve_within_root(hosted_data_root, yp, label="data_yaml", must_exist=True)
                ds_summary = summarize_dataset(yp, allowed_root=hosted_data_root)
                source_desc = yp.parent.name
            elif raw_parent:
                pp = Path(raw_parent).expanduser()
                if hosted_data_root is not None:
                    pp = resolve_within_root(hosted_data_root, pp, label="dataset_parent", must_exist=True)
                if pp.is_dir():
                    neg_imgs = negative_sample_store().collect_images()
                    ds_summary = summarize_training_sources(
                        pp, allowed_root=hosted_data_root,
                        split_strategy="image", validation_fraction=0.2, negative_samples=neg_imgs,
                    )
                    source_desc = pp.name
            vram_gib = 0.0
            gpu_name = "CPU / undetected"
            try:
                import torch
                if torch.cuda.is_available():
                    props = torch.cuda.get_device_properties(0)
                    vram_gib = round(float(props.total_memory) / (1024 ** 3), 1)
                    gpu_name = str(props.name)
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 1778", exc_info=True)
            train_imgs = int(ds_summary.get("train_image_count") or 0)
            val_imgs = int(ds_summary.get("validation_image_count") or 0)
            total_imgs = train_imgs + val_imgs
            cls_counts = ds_summary.get("class_instance_counts") if isinstance(ds_summary.get("class_instance_counts"), list) else []
            nonzero_cls = [int(c) for c in cls_counts if int(c or 0) > 0]
            imbalance_ratio = round(max(nonzero_cls) / max(1, min(nonzero_cls)), 1) if len(nonzero_cls) >= 2 else 1.0
            rec_imgsz = 1024
            rec_variant = "yolo26m-obb.pt" if vram_gib >= 15.0 or vram_gib == 0.0 else "yolo26s-obb.pt"
            if vram_gib >= 20.0:
                rec_batch = 16 if rec_imgsz >= 1024 else 24
            elif vram_gib >= 11.0:
                rec_batch = 8
            else:
                rec_batch = 8 if vram_gib == 0.0 else 4
            if goal == "fine_tune":
                rec_epochs, rec_lr0, rec_patience, rec_mosaic, rec_close = 30, 0.0005, 10, 0.25, 5
            else:
                rec_epochs = 150 if total_imgs < 1500 else (120 if total_imgs < 5000 else 100)
                rec_lr0, rec_patience, rec_mosaic, rec_close = 0.002, 30, 0.5, 15
            use_seq = bool(goal == "sequential_rare_classes" or (imbalance_ratio >= 25.0 and len(nonzero_cls) >= 3))
            warnings_out: list[str] = []
            if total_imgs and total_imgs < 80:
                warnings_out.append(f"Small positive tile count ({total_imgs} tiles); consider harvesting additional Missed/TP tiles or keeping Patience={rec_patience}.")
            if imbalance_ratio >= 20.0:
                warnings_out.append(f"High class imbalance ({imbalance_ratio}:1 across {len(nonzero_cls)} active classes); Sequential Class Fine-Tuning or 2.0x missed-issue harvesting can help rare classes.")
            return {
                "source": source_desc,
                "gpu_detected": gpu_name,
                "vram_gib": vram_gib or "24.0 (target profile)",
                "dataset_summary": {
                    "total_positive_tiles": total_imgs,
                    "active_class_count": len(nonzero_cls),
                    "total_instances": sum(nonzero_cls),
                    "imbalance_ratio": imbalance_ratio,
                },
                "recommended_settings": {
                    "Variant": rec_variant,
                    "FineTune": goal == "fine_tune",
                    "Epochs": rec_epochs,
                    "Patience": rec_patience,
                    "Batch": rec_batch,
                    "ImgSz_W": rec_imgsz,
                    "ImgSz_H": rec_imgsz,
                    "Optimizer": "AdamW",
                    "LR0": rec_lr0,
                    "Cos_LR": True,
                    "AMP": True,
                    "Mosaic": rec_mosaic,
                    "Close_Mosaic": rec_close,
                    "Degrees": 0.0,
                    "HSV_H": 0.0,
                    "HSV_S": 0.0,
                    "HSV_V": 0.2,
                    "SplitStrategy": "testing_dataset",
                    "Sequential_Class_Finetuning": use_seq,
                },
                "current_training_settings": {k: saved_tr.get(k) for k in ("Variant", "FineTune", "Epochs", "Batch", "Optimizer", "LR0", "Patience", "Mosaic")},
                "warnings": warnings_out,
            }
        raise ValueError("This read tool is not available.")

    def copilot_action_summary(name: str, arguments: dict[str, Any], inherited_fields: list[str] | None = None) -> str:
        labels = {"change_setting": "Change application setting", "start_training": "Start training",
                  "start_make_data": "Create one training dataset",
                  "start_batch_make_data": "Create training datasets from paired source folders",
                  "train_from_make_data_job": "Start training on completed Make Data job",
                  "start_detection": "Start detection", "cancel_job": "Stop job",
                  "pause_job": "Pause training job", "resume_job": "Resume training job",
                  "reclassify_detection": "Reclassify detection",
                  "batch_reclassify_detections": "Batch reclassify matching detections",
                  "review_detection": "Audit review detection",
                  "batch_review_detections": "Batch audit review detections",
                  "save_visual_pattern": "Save visual pattern to this project's memory",
                  "remove_detection": "Exclude detection", "add_detection": "Add detection and training sample",
                  }
        if name == "batch_review_detections":
            decisions = arguments.get("decisions") or []
            status_counts: dict[str, int] = {}
            excluded_count = 0
            for item in decisions:
                st = str(item.get("status") or "needs_review")
                status_counts[st] = status_counts.get(st, 0) + 1
                if item.get("exclude"):
                    excluded_count += 1
            parts = ", ".join(f"{k}: {v}" for k, v in sorted(status_counts.items()))
            extra = f", exclude: {excluded_count}" if excluded_count else ""
            return f"Apply VLM audit decisions to {len(decisions)} detection(s) ({parts}{extra}). Approval required."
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
        return labels.get(name, "Approve HelioRise action") + suffix + ": " + json.dumps(arguments, ensure_ascii=False)[:1200]

    def execute_copilot_action(name: str, arguments: dict[str, Any], *, conversation_id: str | None = None) -> Any:
        if inference_only_mode and name in {"start_training", "train_from_make_data_job", "start_make_data", "start_batch_make_data", "start_make_data_folder"}:
            raise ValueError("Training disabled in inference-only deployment.")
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
        if name == "detect_from_training_job":
            job_id = str(arguments.get("job_id") or "")
            detection_request = DetectRequest.model_validate({key: value for key, value in arguments.items() if key != "job_id"})
            return detect_from_training_job(job_id, detection_request)
        if name == "train_from_make_data_job":
            job_id = str(arguments.get("job_id") or "")
            training_request = TrainRequest(epochs=arguments.get("epochs"), batch=arguments.get("batch"))
            return train_from_make_data_job(job_id, training_request)
        if name == "start_make_data":
            return app.state.dataset_job_service.start(MakeDatasetRequest.model_validate(arguments), folder=False)
        if name == "start_batch_make_data":
            return app.state.dataset_job_service.start(MakeDatasetFolderRequest.model_validate(arguments), folder=True)
        if name == "start_training":
            train_kw: dict[str, Any] = {
                "dataset_parent": str(arguments.get("dataset_parent", "")),
                "epochs": arguments.get("epochs"),
                "batch": arguments.get("batch"),
            }
            if "include_reviewed_missed_issues" in arguments and arguments["include_reviewed_missed_issues"] is not None:
                train_kw["include_reviewed_missed_issues"] = bool(arguments["include_reviewed_missed_issues"])
            if arguments.get("technology_filter") in {"all", "crystalline_silicon", "thin_film"}:
                train_kw["technology_filter"] = str(arguments["technology_filter"])
            request_value = TrainRequest(**train_kw)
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
                        raise ValueError("AI Advisor detection input folder is unsafe.")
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
                        if suffix not in {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".btf", ".mbtiles"}:
                            raise ValueError("Unsupported image attachment for detection.")
                        source = app_home / "cache" / "ai_attachments" / f"{attachment_id}{suffix}"
                        target = staged_root / (str(attachment_id) + suffix)
                        copy_regular_file_verified(source, target, max_bytes=512 * 1024 * 1024)
                        paths.append(target)
                    if len(paths) == 1 and paths[0].suffix.casefold() in {".tif", ".tiff", ".btf", ".mbtiles"}:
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
                if "hybrid_missed_defect_pipeline" in arguments and arguments["hybrid_missed_defect_pipeline"] is not None:
                    extra["hybrid_missed_defect_pipeline"] = bool(arguments["hybrid_missed_defect_pipeline"])
                if arguments.get("pass2_conf_floor") is not None:
                    extra["pass2_conf_floor"] = float(arguments["pass2_conf_floor"])
                if arguments.get("pass2_min_delta_t_c") is not None:
                    extra["pass2_min_delta_t_c"] = float(arguments["pass2_min_delta_t_c"])
                if mode != "standalone_thermal_batch":
                    extra["module_footprints_path"] = arguments.get("module_footprints_path") or None
                    extra["reflectance_map_path"] = arguments.get("reflectance_map_path") or None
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
            job = store.get_job_status(job_id)
            context = store.get_detection_inference_context(detection_id)
            if not job or job.get("kind") != "inference" or job.get("status") != "completed" or not context or context["job_id"] != job_id:
                raise ValueError("Detection does not belong to this inference job.")
            matches = store.list_detections_by_ids(job["run_id"], [detection_id])
            if not matches:
                raise ValueError("Detection is no longer available.")
            item = matches[0]
            raw_polygon = (item.get("geometry") or {}).get("polygon") or item.get("polygon")
            poly = _validate_obb_polygon(raw_polygon)
            from .routes.detection_actions import edit_detection_action
            from .schemas import DetectionEditRequest
            return edit_detection_action(
                store, job_id, detection_id,
                DetectionEditRequest(
                    asset_path=str(item["asset_path"]),
                    class_index=int(arguments["class_index"]),
                    polygon=poly,
                ),
                refresh_detection_module_association,
            )
        if name == "save_visual_pattern":
            from .config import load_class_map
            from .vlm_review import VLMReviewError

            job_id = str(arguments.get("job_id") or "").strip()
            job = store.get_job_status(job_id)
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
            validate_vlm_evidence_sources(selected)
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
            from .config import inference_display_name, load_class_map
            from .vlm_review import VLMReviewError

            job_id = str(arguments.get("job_id") or "").strip()
            job = store.get_job_status(job_id)
            if not job or job.get("kind") != "inference" or job.get("status") != "completed" or not job.get("run_id"):
                raise ValueError("Batch reclassification requires a completed inference job.")
            if not conversation_id:
                raise ValueError("The approved batch action is not bound to a saved conversation.")
            changes = arguments.get("changes")
            if not isinstance(changes, list) or not 1 <= len(changes) <= 250:
                raise ValueError("Batch reclassification must contain 1–250 changes.")
            class_map = load_class_map()
            normalized = []
            for raw in changes:
                try:
                    detection_id = str(raw["detection_id"])
                    class_index = raw["class_index"]
                    expected_class_index = raw["expected_class_index"]
                    if type(class_index) is not int or type(expected_class_index) is not int:
                        raise ValueError("Class indices must be integers.")
                    class_entry = class_map.model_by_index[class_index]
                    if not 0 <= expected_class_index <= 40:
                        raise ValueError("The expected source class is outside the canonical taxonomy.")
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError("A batch entry contains an invalid detection or canonical class.") from exc
                normalized.append({
                    "detection_id": detection_id, "class_index": class_index,
                    "expected_class_index": expected_class_index,
                    "class_id": int(class_entry["class_id"]), "class_name": str(class_entry["name"]),
                    "class_display_name": inference_display_name(class_entry),
                })
            proposal_id_str = str(arguments.get("proposal_id") or "")
            try:
                vlm_review_ledger.validate(
                    proposal_id_str, conversation_id=conversation_id,
                    job_id=job_id, changes=changes, consume=True,
                )
            except VLMReviewError as exc:
                raise ValueError(str(exc)) from exc
            try:
                return store.batch_reclassify_detections(
                    job_id, normalized, batch_id=proposal_id_str,
                    rationale=str(arguments.get("rationale") or
                        "Operator-approved VLM pattern reclassification"),
                )
            except Exception:
                try:
                    vlm_review_ledger.release_consumed(
                        proposal_id_str, conversation_id=conversation_id, job_id=job_id
                    )
                except Exception:
                    logging.warning("Could not roll back VLM proposal claim %s after store error", proposal_id_str, exc_info=True)
                raise
        def _purge_tp_for_job_det(j_rec: dict[str, Any], det_id_val: str) -> None:
            proj_val = str(j_rec.get("project_id") or "")
            jid_val = str(j_rec.get("id") or j_rec.get("job_id") or "")
            if proj_val and jid_val and det_id_val:
                try:
                    from .annotation import remove_confirmed_positive_feedback_for_detection
                    remove_confirmed_positive_feedback_for_detection(
                        app_home / "reviewed_confirmed_positives" / proj_val,
                        job_id=jid_val,
                        detection_id=det_id_val,
                    )
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback at line 2128", exc_info=True)

        if name == "remove_detection":
            job_id_rm = str(arguments.get("job_id", ""))
            job = store.get_job_status(job_id_rm)
            detection_id = str(arguments.get("detection_id", ""))
            context = store.get_detection_inference_context(detection_id)
            if not job or job.get("kind") != "inference" or job.get("status") != "completed" or not context or context["job_id"] != job_id_rm:
                raise ValueError("Detection does not belong to this inference job.")
            res_rm = store.set_detection_excluded(detection_id, True)
            _purge_tp_for_job_det({**job, "job_id": job_id_rm}, detection_id)
            return res_rm
        if name == "review_detection":
            job_id = str(arguments.get("job_id") or "").strip()
            detection_id = str(arguments.get("detection_id") or "").strip()
            status_val = str(arguments.get("status") or "").strip()
            if status_val not in {"confirmed", "rejected", "needs_review"}:
                raise ValueError("Review status must be confirmed, rejected, or needs_review.")
            job = store.get_job_status(job_id)
            context = store.get_detection_inference_context(detection_id)
            if not job or job.get("kind") != "inference" or job.get("status") != "completed" or not context or context["job_id"] != job_id:
                raise ValueError("Detection does not belong to this inference job.")
            notes_val = str(arguments.get("notes") or "")[:1000]
            reviewed = store.review_detection(detection_id, {"status": status_val, "notes": notes_val})
            if arguments.get("exclude"):
                excl = store.set_detection_excluded(detection_id, True)
                reviewed["excluded"] = bool(excl.get("excluded", True))
            if status_val == "rejected" or arguments.get("exclude"):
                _purge_tp_for_job_det({**job, "job_id": job_id}, detection_id)
            return reviewed
        if name == "batch_review_detections":
            job_id = str(arguments.get("job_id") or "").strip()
            job = store.get_job_status(job_id)
            if not job or job.get("kind") != "inference" or job.get("status") != "completed" or not job.get("run_id"):
                raise ValueError("Batch audit review requires a completed inference job.")
            decisions = arguments.get("decisions")
            if not isinstance(decisions, list) or not 1 <= len(decisions) <= 250:
                raise ValueError("Batch audit review must contain 1–250 decisions.")
            seen_ids: set[str] = set()
            normalized_decisions: list[dict[str, Any]] = []
            for raw in decisions:
                if not isinstance(raw, dict):
                    raise ValueError("Each batch review decision must be an object.")
                det_id = str(raw.get("detection_id") or "").strip()
                st = str(raw.get("status") or "").strip()
                if not det_id or det_id in seen_ids:
                    raise ValueError("Batch review detection IDs must be unique and non-empty.")
                if st not in {"confirmed", "rejected", "needs_review"}:
                    raise ValueError(f"Invalid review status for {det_id}: {st}")
                seen_ids.add(det_id)
                normalized_decisions.append({
                    "detection_id": det_id,
                    "status": st,
                    "notes": str(raw.get("notes") or "")[:1000],
                    "exclude": bool(raw.get("exclude", False)),
                })
            active_rows = store.list_detections_by_ids(job["run_id"], [d["detection_id"] for d in normalized_decisions])
            active_ids = {str(r["id"]) for r in active_rows}
            missing = [d["detection_id"] for d in normalized_decisions if d["detection_id"] not in active_ids]
            if missing:
                raise ValueError(f"Detection(s) do not belong to this inference run: {', '.join(missing[:5])}")
            counts = {"confirmed": 0, "rejected": 0, "needs_review": 0, "excluded": 0}
            for item in normalized_decisions:
                store.review_detection(item["detection_id"], {"status": item["status"], "notes": item["notes"]})
                counts[item["status"]] += 1
                if item["exclude"]:
                    excl = store.set_detection_excluded(item["detection_id"], True)
                    if excl.get("excluded"):
                        counts["excluded"] += 1
                if item["status"] == "rejected" or item["exclude"]:
                    _purge_tp_for_job_det({**job, "job_id": job_id}, item["detection_id"])
            return {"job_id": job_id, "run_id": job["run_id"], "updated_count": len(normalized_decisions), **counts}
        if name == "add_detection":
            job_id = str(arguments.get("job_id", ""))
            job = store.get_job_status(job_id)
            if not job or job.get("kind") != "inference" or job.get("status") != "completed":
                raise ValueError("Completed inference job not found.")
            raw_asset = str(arguments.get("asset_path") or "").strip()
            if not raw_asset:
                raise ValueError("asset_path is required to add a detection.")
            asset_candidate = Path(raw_asset).expanduser()
            if hosted_data_root is not None:
                reject_linked_path_components(hosted_data_root, asset_candidate, label="Review asset")
                asset_candidate = resolve_within_root(hosted_data_root, asset_candidate, label="Review asset", must_exist=True)
            if is_link_or_reparse_point(asset_candidate) or not asset_candidate.is_file():
                raise ValueError("asset_path must refer to a valid non-symlink image file.")
            poly = _validate_obb_polygon(arguments.get("polygon"))
            from .routes.detection_actions import save_reviewed_missed_issue
            return save_reviewed_missed_issue(store, app_home, job_id, ReviewedMissedIssueRequest(
                asset_path=str(asset_candidate.resolve()), annotation_id="man-" + uuid.uuid4().hex,
                class_index=int(arguments["class_index"]), polygon=poly,
                notes=str(arguments.get("notes", "AI-assisted manual detection; user approved."))))
        if name == "propose_code_patch":
            raise ValueError("Code patch generation is not enabled in this build.")
        raise ValueError("This action is not available.")

    @app.post("/api/v1/train/ai/review/batch")
    def batch_review_detections(request: dict[str, Any]) -> dict[str, Any]:
        """Apply only approved corrections bound to an existing VLM proposal."""
        if request.get("confirmed") is not True:
            raise HTTPException(status_code=400, detail="Explicit batch review approval is required.")
        if set(request) - {"confirmed", "job_id", "conversation_id", "proposal_id", "changes"}:
            raise HTTPException(status_code=422, detail="Unsupported batch review argument.")
        for key in ("job_id", "conversation_id", "proposal_id"):
            if not isinstance(request.get(key), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", request[key]):
                raise HTTPException(status_code=422, detail=f"Invalid {key}.")
        changes = request.get("changes")
        if not isinstance(changes, list) or not 1 <= len(changes) <= 250:
            raise HTTPException(status_code=422, detail="Select 1–250 proposed changes.")
        seen = set()
        for item in changes:
            if not isinstance(item, dict) or set(item) != {"detection_id", "class_index", "expected_class_index"}:
                raise HTTPException(status_code=422, detail="Invalid batch change.")
            identifier = item["detection_id"]
            if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", identifier) or identifier in seen:
                raise HTTPException(status_code=422, detail="Invalid or duplicate detection ID.")
            seen.add(identifier)
            if any(type(item[key]) is not int or not 0 <= item[key] <= 40
                   for key in ("class_index", "expected_class_index")):
                raise HTTPException(status_code=422, detail="Invalid canonical class index.")
        try:
            result = execute_copilot_action(
                "batch_reclassify_detections",
                {key: request[key] for key in ("job_id", "proposal_id", "changes")},
                conversation_id=request["conversation_id"],
            )
            return {"tool": "batch_reclassify_detections", "result": result}
        except (ValueError, StoreError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/train/ai/review/pattern")
    def save_review_pattern(request: dict[str, Any]) -> dict[str, Any]:
        """Save approved visual references through the existing project pattern ledger."""
        if request.get("confirmed") is not True:
            raise HTTPException(status_code=400, detail="Explicit pattern approval is required.")
        if set(request) - {"confirmed", "job_id", "detection_ids", "name", "description", "target_class_index"}:
            raise HTTPException(status_code=422, detail="Unsupported pattern argument.")
        for key, maximum in (("job_id", 128), ("name", 120), ("description", 2000)):
            value = request.get(key)
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
                raise HTTPException(status_code=422, detail=f"Invalid {key}.")
        index = request.get("target_class_index")
        if index is not None and (type(index) is not int or not 0 <= index <= 40):
            raise HTTPException(status_code=422, detail="Invalid target class.")
        try:
            return {"tool": "save_visual_pattern", "result": execute_copilot_action("save_visual_pattern", request)}
        except (ValueError, StoreError, OSError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/train/ai/review/add")
    def add_review_detection(request: dict[str, Any]) -> dict[str, Any]:
        """Save an approved missed issue through the existing training feedback service."""
        if request.get("confirmed") is not True:
            raise HTTPException(status_code=400, detail="Explicit missed-issue approval is required.")
        if set(request) - {"confirmed", "job_id", "asset_path", "class_index", "polygon", "notes"}:
            raise HTTPException(status_code=422, detail="Unsupported missed-issue argument.")
        index = request.get("class_index")
        if type(index) is not int or not 0 <= index <= 40:
            raise HTTPException(status_code=422, detail="Invalid canonical class index.")
        for key, maximum in (("job_id", 128), ("asset_path", 4096)):
            value = request.get(key)
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
                raise HTTPException(status_code=422, detail=f"Invalid {key}.")
        notes = request.get("notes", "")
        if not isinstance(notes, str) or len(notes) > 2000:
            raise HTTPException(status_code=422, detail="Invalid review notes.")
        try:
            result = execute_copilot_action("add_detection", request)
            return {"tool": "add_detection", "result": result}
        except (ValueError, StoreError, OSError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/train/ai/review/mutate")
    def mutate_review_detection(request: dict[str, Any]) -> dict[str, Any]:
        """Apply an explicitly approved single-detection edit through the shared review service."""
        if request.get("confirmed") is not True:
            raise HTTPException(status_code=400, detail="Explicit review approval is required.")
        name = request.get("action")
        if name not in ("reclassify_detection", "remove_detection"):
            raise HTTPException(status_code=422, detail="Unsupported review action.")
        allowed = {"confirmed", "action", "job_id", "detection_id"}
        if name == "reclassify_detection":
            allowed.add("class_index")
            index = request.get("class_index")
            if type(index) is not int or not 0 <= index <= 40:
                raise HTTPException(status_code=422, detail="Invalid class index.")
        if set(request) - allowed:
            raise HTTPException(status_code=422, detail="Unsupported review argument.")
        for key in ("job_id", "detection_id"):
            value = request.get(key)
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= 128:
                raise HTTPException(status_code=422, detail=f"Invalid {key}.")
        try:
            result = execute_copilot_action(name, {k: v for k, v in request.items()
                                                  if k not in {"confirmed", "action"}}, conversation_id=None)
            return {"tool": name, "result": result}
        except (ValueError, StoreError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/train/ai/review/analyze")
    def analyze_review_crops(request: dict[str, Any]) -> dict[str, Any]:
        """Reuse the existing VLM review service for explicitly approved MCP requests."""
        if request.get("confirmed") is not True:
            raise HTTPException(status_code=400, detail="Explicit crop-sharing approval is required.")
        if set(request) - {"confirmed", "job_id", "detection_ids", "instruction", "pattern_id", "conversation_id", "include_already_reviewed"}:
            raise HTTPException(status_code=422, detail="Unsupported VLM review argument.")
        instruction = request.get("instruction")
        if not isinstance(instruction, str) or not 1 <= len(instruction.strip()) <= 2000:
            raise HTTPException(status_code=422, detail="Provide a review instruction of 1–2000 characters.")
        try:
            conversation_id = request.get("conversation_id")
            if conversation_id is not None and (
                not isinstance(conversation_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", conversation_id)
            ):
                raise ValueError("Invalid review conversation ID.")
            result = execute_copilot_read("analyze_detection_patterns", request)
            if conversation_id:
                result["proposal_id"] = vlm_review_ledger.create(
                    conversation_id=conversation_id, job_id=str(request.get("job_id") or ""),
                    changes=result.get("suggested_changes") or [],
                )
                result["conversation_id"] = conversation_id
            return result
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/train/ai/actions/execute")
    def execute_copilot_action_route(request: AICopilotActionRequest) -> dict[str, Any]:
        from .ai_copilot import consume_pending_action
        if request.confirmed is not True:
            raise HTTPException(status_code=400, detail="Explicit approval is required.")
        pending = consume_pending_action(request.action_token, ledger=ai_action_ledger,
                                         conversation_id=request.conversation_id)
        if pending is None:
            raise HTTPException(status_code=404, detail="Action expired or was already used. Ask AI Advisor again.")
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
        if request.project_id and request.project_id != default_project["id"]:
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
                    validation_dataset_dir=request.validation_dataset_dir,
                    negative_samples=negative_samples,
                )
                saved_source = {
                    "dataset_parent": str(parent),
                    "validation_fraction": request.validation_fraction,
                    "split_seed": request.split_seed,
                    "split_strategy": request.split_strategy,
                    "technology_filter": request.technology_filter,
                    "validation_dataset_dir": request.validation_dataset_dir,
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
                from .ai_provider import configured_providers
                providers = configured_providers()
                active_model = os.environ.get("SOLARPV_AI_MODEL", "").strip() or (providers[0].model if providers else "")
                record = store.create_ai_training_recommendation(
                    uuid.uuid4().hex, default_project["id"], summary["dataset_fingerprint"],
                    "openai-compatible", active_model, recommendation,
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
                        validation_dataset_dir=saved.get("validation_dataset_dir"),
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
        if request.project_id and request.project_id != default_project["id"]:
            raise HTTPException(status_code=422, detail="AI training guidance currently supports the default training project only.")
        try:
            saved_rec_source: dict[str, Any]
            if request.data_yaml and str(request.data_yaml).strip():
                data_yaml = Path(str(request.data_yaml)).expanduser().resolve(strict=True)
                summary, recommendation = create_training_recommendation(
                    data_yaml, request.current_config, allowed_root=hosted_data_root,
                )
                saved_rec_source = {"data_yaml": str(data_yaml)}
            elif request.dataset_parent and str(request.dataset_parent).strip():
                from .ai_training import request_recommendation, summarize_training_sources, validate_recommendation
                parent_dir = Path(str(request.dataset_parent)).expanduser().resolve(strict=True)
                neg_samples = negative_sample_store().collect_images()
                summary = summarize_training_sources(
                    parent_dir, allowed_root=hosted_data_root,
                    validation_fraction=0.2, split_strategy="image", split_seed=42,
                    negative_samples=neg_samples,
                )
                recommendation = validate_recommendation(request_recommendation(summary, request.current_config))
                saved_rec_source = {
                    "dataset_parent": str(parent_dir),
                    "validation_fraction": 0.2,
                    "split_seed": 42,
                    "split_strategy": "image",
                }
            else:
                raise AITrainingError("Provide either data_yaml or dataset_parent.")
            from .ai_provider import configured_providers
            providers = configured_providers()
            active_model = os.environ.get("SOLARPV_AI_MODEL", "").strip() or (providers[0].model if providers else "")
            recommendation_id = uuid.uuid4().hex
            record = store.create_ai_training_recommendation(
                recommendation_id, default_project["id"], summary["dataset_fingerprint"],
                "openai-compatible", active_model,
                {**saved_rec_source, "configuration": recommendation, "dataset_summary": summary},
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
                    validation_dataset_dir=saved.get("validation_dataset_dir"),
                    negative_samples=negative_samples,
                )
                if summary["dataset_fingerprint"] != record.get("dataset_fingerprint"):
                    raise HTTPException(status_code=409, detail="Source dataset changed since the experiment plan was created; scan and plan again.")
                training_request = TrainRequest(
                    dataset_parent=str(parent),
                    validation_fraction=float(saved.get("validation_fraction", 0.2)),
                    split_seed=int(saved.get("split_seed", 42)),
                    split_strategy=str(saved.get("split_strategy", "image")),
                    validation_dataset_dir=saved.get("validation_dataset_dir"),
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

    @app.post("/api/v1/train/split-three-parts")
    def split_training_dataset_three_parts(payload: dict[str, Any]) -> dict[str, Any]:
        from .training import TrainingDataError, split_datasets_three_parts

        body = payload or {}
        raw_src = str(body.get("source_dir") or "").strip()
        raw_out = str(body.get("output_dir") or "").strip()
        if not raw_src:
            raise HTTPException(status_code=422, detail="Select the Parent folder containing dataset folders first.")
        src_path = Path(raw_src).expanduser()
        out_path = Path(raw_out).expanduser() if raw_out else (src_path.resolve().parent / f"{src_path.resolve().name}_Split_3Parts")
        if hosted_data_root is not None:
            try:
                reject_linked_path_components(hosted_data_root, src_path, label="source_dir")
                src_path = resolve_within_root(hosted_data_root, src_path, label="source_dir", must_exist=True)
                reject_linked_path_components(hosted_data_root, out_path, label="output_dir")
                out_path = resolve_within_root(hosted_data_root, out_path, label="output_dir", must_exist=False)
            except (OSError, RuntimeError, ValueError) as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        raw_ratios = body.get("ratios") if isinstance(body.get("ratios"), list) and len(body.get("ratios")) == 3 else [0.4, 0.4, 0.2]
        mode = str(body.get("mode") or "link").strip().lower()
        if mode not in {"link", "copy", "move"}:
            raise HTTPException(status_code=422, detail="Split mode must be link, copy, or move.")
        try:
            return split_datasets_three_parts(
                src_path,
                out_path,
                ratios=(float(raw_ratios[0]), float(raw_ratios[1]), float(raw_ratios[2])),
                seed=int(body.get("seed", 42)),
                mode=mode,
            )
        except (TrainingDataError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/train/preflight")
    def preflight_production_training(request: TrainRequest) -> dict[str, Any]:
        from .training_preflight import run_production_training_preflight
        saved_tr = (settings.get() or {}).get("TRAINING") or {}
        ds_parent, d_yaml, val_dir = request.dataset_parent, request.data_yaml, request.validation_dataset_dir
        if hosted_data_root is not None:
            try:
                if ds_parent:
                    reject_linked_path_components(hosted_data_root, Path(ds_parent).expanduser(), label="Preflight dataset")
                    ds_parent = str(resolve_within_root(hosted_data_root, Path(ds_parent).expanduser(), label="Preflight dataset", must_exist=True))
                if d_yaml:
                    reject_linked_path_components(hosted_data_root, Path(d_yaml).expanduser(), label="Preflight yaml")
                    d_yaml = str(resolve_within_root(hosted_data_root, Path(d_yaml).expanduser(), label="Preflight yaml", must_exist=True))
                if val_dir:
                    reject_linked_path_components(hosted_data_root, Path(val_dir).expanduser(), label="Preflight val")
                    val_dir = str(resolve_within_root(hosted_data_root, Path(val_dir).expanduser(), label="Preflight val", must_exist=True))
            except (PathBoundaryError, OSError, RuntimeError, ValueError) as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        pf_neg_samples = None
        pf_review_yamls: list[Path] | None = None
        try:
            pf_neg_samples = negative_sample_store().collect_images()
            if getattr(request, "include_reviewed_missed_issues", False):
                from .annotation import list_review_dataset_yamls
                proj = store.ensure_default_project()
                pf_review_yamls = (
                    list_review_dataset_yamls(app_home / "reviewed_missed_issues" / proj["id"])
                    + list_review_dataset_yamls(app_home / "reviewed_confirmed_positives" / proj["id"])
                )
        except Exception:
            logging.getLogger(__name__).debug("Preflight optional feedback/negatives probe warning", exc_info=True)
        eff_preflight_dev = str(saved_tr.get("TrainDevice") or "").strip()
        if not eff_preflight_dev or eff_preflight_dev.lower() == "auto":
            eff_preflight_dev = str(saved_tr.get("Device") or "auto")
        return run_production_training_preflight(app_home=app_home, dataset_parent=ds_parent, data_yaml=d_yaml, variant=str(request.variant or saved_tr.get("Variant") or "yolo26m-obb"), requested_device=eff_preflight_dev, split_strategy=str(request.split_strategy or "image"), validation_fraction=float(request.validation_fraction or 0.2), technology_filter=str(request.technology_filter or "all"), validation_dataset_dir=val_dir, base_weights=(str(saved_tr.get("BaseModel") or "").strip() if saved_tr.get("FineTune") else None), finetune_mode=bool(saved_tr.get("FineTune")), negative_samples=pf_neg_samples, training_only_yamls=pf_review_yamls, include_grayscale_mirrors=bool(getattr(request, "include_grayscale_mirrors", False)))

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
                tp_root = app_home / "reviewed_confirmed_positives" / project["id"]
                review_yamls = list_review_dataset_yamls(review_root) + list_review_dataset_yamls(tp_root)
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
                technology_filter=request.technology_filter,
                validation_dataset_dir=request.validation_dataset_dir,
                negative_samples=negative_images,
                training_only_yamls=review_yamls,
                include_grayscale_mirrors=bool(request.include_grayscale_mirrors),
            )
            result["reviewed_missed_issues_included"] = bool(review_yamls)
            result["reviewed_missed_issue_dataset_yamls"] = [str(path) for path in review_yamls]
            return result
        except (TrainingDataError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    from .routes.training_metrics import build_router as build_training_metrics_router
    app.include_router(build_training_metrics_router(
        settings=settings, get_training_snapshot=get_training_snapshot,
        resolve_configured_runs_dir=resolve_configured_runs_dir,
        app_home=app_home,
    ))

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
        if request.dataset_parent and isinstance(request.prepared_dataset_summary, dict):
            slim_summary = {
                k: v for k, v in request.prepared_dataset_summary.items()
                if k in {"source_parent", "reviewed_missed_issues_included", "ai_experiment_context", "split_strategy"}
            }
            request = request.model_copy(update={"prepared_dataset_summary": slim_summary})
        training_dispatch_mode = os.environ.get("SOLARPV_TRAINING_DISPATCH_MODE", "local").strip().casefold()
        if training_dispatch_mode == "external":
            ext_job_id = uuid.uuid4().hex
            ext_proj = store.ensure_default_project()
            try:
                with accelerator_dispatch_guard():
                    ext_run_id = store.create_training_run_job_if_idle(ext_job_id, ext_proj["id"], request.model_dump())
            except StoreError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            app.state.active_training_job_id = ext_job_id
            with app.state.training_snapshot_lock:
                app.state.training_snapshot.update({
                    "status": "queued", "job_id": ext_job_id, "run_id": ext_run_id,
                    "message": "Queued for external training-worker service.",
                })
            return {
                "status": "queued",
                "job_id": ext_job_id,
                "run_id": ext_run_id,
                "project_id": ext_proj["id"],
                "dispatch_mode": "external",
                "message": "Training job queued for external training-worker container.",
            }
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
            # HR-82-DETECTOR-VRAM-RELEASE: Free idle local inference worker VRAM before spawning training.
            # Hosted external workers are never touched; next Detect request auto-respawns the local worker cleanly.
            if inference_dispatch_mode != "external":
                _inf_ch = getattr(app.state, "inference_worker_channel", None)
                _inf_proc = getattr(_inf_ch, "process", None) if _inf_ch is not None else None
                if _inf_ch is not None and _inf_proc is not None and _inf_proc.poll() is None:
                    try:
                        _active_inf = store.get_latest_active_job_status("inference") if hasattr(store, "get_latest_active_job_status") else None
                        if _active_inf is None:
                            _inf_ch.stop(grace_seconds=3.0)
                            app.state.inference_worker_process = None
                            logging.getLogger(__name__).info(
                                "Stopped idle local inference worker before training to reclaim GPU VRAM."
                            )
                    except Exception:
                        logging.getLogger(__name__).debug(
                            "Could not stop idle local inference worker before training", exc_info=True
                        )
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
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", str(job_id)):
                raise ValueError("Invalid training job identifier.")
            logs_dir.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(app_home, logs_dir, label="Training worker log directory")
            worker_log = resolve_within_root(logs_dir.resolve(strict=True), f"training_worker_{job_id}.log", label="Training worker log file", must_exist=False)
            if is_link_or_reparse_point(worker_log):
                raise OSError("Training worker log file cannot be a link or Windows reparse point.")
            from .bundle_paths import executable_dir, is_frozen_exe

            environment = os.environ.copy()
            environment["SOLARPV_HOME"] = str(app_home)
            if is_frozen_exe():
                worker_cwd = executable_dir()
                worker_cmd = [sys.executable, "--internal-training-worker", "--context", str(context_path)]
            else:
                worker_cwd = Path(__file__).resolve().parents[1]
                worker_script = worker_cwd / "run_training_worker.py"
                if not worker_script.is_file():
                    raise RuntimeError(f"Training worker launcher is missing: {worker_script}")
                existing_pythonpath = environment.get("PYTHONPATH", "")
                environment["PYTHONPATH"] = str(worker_cwd) + (os.pathsep + existing_pythonpath if existing_pythonpath else "")
                worker_cmd = [sys.executable, str(worker_script), "--context", str(context_path)]
            creationflags = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                if os.name == "nt" else 0
            )
            with worker_log.open("a", encoding="utf-8") as log_handle:
                process = subprocess.Popen(
                    worker_cmd,
                    cwd=str(worker_cwd), env=environment, stdin=subprocess.DEVNULL,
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
                        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 3077")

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
            if hosted_data_root is not None:
                try:
                    for field in ("dataset_parent", "data_yaml", "validation_dataset_dir", "replay_source_dir"):
                        value = getattr(request, field)
                        if value:
                            raw = Path(value).expanduser()
                            reject_linked_path_components(hosted_data_root, raw, label=field)
                            setattr(request, field, str(resolve_within_root(hosted_data_root, raw, label=field, must_exist=True)))
                except (OSError, RuntimeError, ValueError) as exc:
                    raise HTTPException(status_code=422, detail="Training dataset is unavailable within the hosted data root.") from exc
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

    from .dataset_jobs import DatasetJobService
    from .routes.dataset_build import build_router as build_dataset_router
    app.state.dataset_job_service = DatasetJobService(
        store, app_home, allowed_root=hosted_data_root if deploy_mode == "hosted" else None,
    )
    app.include_router(build_dataset_router(app.state.dataset_job_service))

    @app.post("/api/v1/dataset/jobs/{job_id}/train", status_code=202)
    def train_from_make_data_job(job_id: str, request: TrainRequest) -> dict[str, Any]:
        """Start existing training on a verified completed Make Data job, without path handoff."""
        if any((request.data_yaml, request.dataset_parent, request.prepared_dataset_dir,
                request.prepared_dataset_summary, request.params, request.expected_dataset_yamls)):
            raise HTTPException(status_code=422, detail="Dataset source is fixed by the completed Make Data job.")
        source = store.get_raw_job_result(job_id)
        if source is None or source.get("kind") != "dataset":
            raise HTTPException(status_code=404, detail="Make Data job was not found.")
        if source.get("status") != "completed":
            raise HTTPException(status_code=409, detail="Make Data must complete before training.")
        result = source.get("result") or {}
        if not isinstance(result, dict) or result.get("status") in {"partial", "failed"}:
            raise HTTPException(status_code=409, detail="Review incomplete Make Data outputs before training.")
        def verified_source(value: Any, *, directory: bool = False) -> Path:
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Make Data output path is missing.")
            raw = Path(value).expanduser()
            if hosted_data_root is not None:
                reject_linked_path_components(hosted_data_root, raw, label="Make Data training source")
                raw = resolve_within_root(hosted_data_root, raw, label="Make Data training source", must_exist=True)
            if is_link_or_reparse_point(raw):
                raise ValueError("Linked Make Data output is not permitted.")
            resolved = raw.resolve(strict=True)
            if directory:
                if not resolved.is_dir():
                    raise ValueError("Make Data output directory is missing.")
            elif resolved.name != "data.yaml" or not resolved.is_file():
                raise ValueError("Completed Make Data YAML is missing.")
            return resolved

        try:
            if isinstance(result.get("datasets"), list):
                from .training import discover_dataset_yamls
                datasets = result["datasets"]
                if not datasets or any(not isinstance(item, dict) or item.get("status") != "completed" for item in datasets):
                    raise ValueError("Make Data batch has incomplete datasets.")
                parent = verified_source(result.get("out_dir"), directory=True)
                expected = {verified_source(item.get("data_yaml")) for item in datasets}
                if any(not path.is_relative_to(parent) for path in expected):
                    raise ValueError("A batch dataset is outside its output directory.")
                if set(discover_dataset_yamls(parent)) != expected:
                    raise ValueError("Batch output contains additional or missing datasets; select an isolated output folder.")
                dataset_parent, data_yaml = str(parent), None
            else:
                single_yaml = verified_source(result.get("data_yaml"))
                expected = {single_yaml}
                dataset_parent, data_yaml = str(single_yaml.parent), None
        except (OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        selected = request.model_copy(update={"dataset_parent": dataset_parent, "data_yaml": data_yaml,
                                              "expected_dataset_yamls": sorted(map(str, expected)) if dataset_parent else None})
        started = start_training(selected)
        return {**started, "source_dataset_job_id": job_id}


    from .routes.workspace import build_router as build_workspace_router
    app.include_router(build_workspace_router(
        app_home=app_home,
        deploy_mode=deploy_mode,
        hosted_data_root=hosted_data_root,
        run_native_dialog=run_native_dialog,
        dialog_unavailable_cls=DialogUnavailable,
        installation_path_state_files=installation_path_state_files,
        atomic_write_path=atomic_write_path,
    ))

    from .routes.detection_metadata import build_router as build_detection_metadata_router
    app.include_router(build_detection_metadata_router())

    from .routes.raster_preview import build_router as build_raster_preview_router
    app.include_router(build_raster_preview_router(store=store, raster_cache=raster_cache, allowed_root=hosted_data_root))

    def _raw_image_paths(folder_value: str | None) -> list[Path]:
        from .inference_paths import discover_raw_image_paths

        try:
            return discover_raw_image_paths(folder_value)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc




    from .routes.onnx_export import build_router as build_onnx_export_router
    app.include_router(build_onnx_export_router(
        state=app.state, store=store, settings=settings, app_home=app_home,
        get_training_snapshot=get_training_snapshot,
        hosted_data_root=hosted_data_root if deploy_mode == "hosted" else None,
    ))

    @app.post("/api/v1/train/jobs/{job_id}/detect", status_code=202)
    def detect_from_training_job(job_id: str, request: DetectRequest) -> dict[str, Any]:
        """Reuse inference with the exact checkpoint published by a completed training job."""
        if request.weights_path:
            raise HTTPException(status_code=422, detail="Model is fixed by the completed training job.")
        source = store.get_raw_job_result(job_id)
        if not source or source.get("kind") != "training":
            raise HTTPException(status_code=404, detail="Training job not found.")
        if source.get("status") != "completed":
            raise HTTPException(status_code=409, detail="Training must complete before detection.")
        result = source.get("result")
        if not isinstance(result, dict) or not result.get("model_id") or not result.get("model_path"):
            raise HTTPException(status_code=409, detail="Training has no published model.")
        try:
            model = store.get_model_version(str(result["model_id"]))
            if not model or model.get("project_id") != source.get("project_id"):
                raise ValueError("Published model is not registered in the training project.")
            weights = Path(str(result["model_path"])).expanduser()
            if hosted_data_root is not None:
                # Training publishes server-owned checkpoints under app_home/models.
                model_root = app_home / "models"
                reject_linked_path_components(app_home, weights, label="Trained model")
                weights = resolve_within_root(model_root, weights, label="Trained model", must_exist=True)
            if is_link_or_reparse_point(weights) or not weights.is_file() or weights.suffix.lower() != ".pt" or weights.stat().st_size == 0:
                raise ValueError("Published training checkpoint is unavailable.")
            if weights.resolve(strict=True) != Path(str(model.get("weights_path") or "")).resolve(strict=True):
                raise ValueError("Training checkpoint does not match its registered model.")
            import hashlib
            digest = hashlib.sha256()
            with open_regular_file_verified(weights) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            if digest.hexdigest() != model.get("sha256"):
                raise ValueError("Published checkpoint integrity verification failed.")
            selected = request.model_copy(update={"weights_path": str(weights.resolve(strict=True))})
        except (OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        started = run_detection(selected)
        return {**started, "source_training_job_id": job_id, "source_model_id": result["model_id"]}

    @app.get("/api/v1/models")
    def list_available_models() -> dict[str, Any]:
        """List registered trained/uploaded models for the active project and current default weights."""
        proj = store.ensure_default_project()
        rows = store.list_project_records(proj["id"], "models")
        try:
            _ui_vals = ui_state.get()
            active_path = str(_ui_vals.get("weightsPath") or _ui_vals.get("p.weightsPath") or "").strip()
        except Exception:
            active_path = ""
        seen_paths: set[str] = set()
        items: list[dict[str, Any]] = []
        for m in sorted(rows, key=lambda x: str(x.get("created_at") or ""), reverse=True):
            wp = str(m.get("weights_path") or "").strip()
            if not wp or wp in seen_paths:
                continue
            seen_paths.add(wp)
            p = Path(wp).expanduser()
            exists = not is_link_or_reparse_point(p) and p.is_file() and p.suffix.lower() in {".pt", ".onnx"}
            items.append({
                "id": m.get("id"),
                "name": m.get("name") or p.stem,
                "weights_path": wp,
                "format": p.suffix.lower().lstrip("."),
                "framework": m.get("framework"),
                "created_at": m.get("created_at"),
                "exists": exists,
            })
        try:
            cfg_paths = (settings.get() or {}).get("PATHS") or {}
            wf_raw = str(cfg_paths.get("WeightsFolder") or "").strip()
            if wf_raw:
                wf_dir = Path(wf_raw).expanduser()
                if hosted_data_root is not None:
                    wf_dir = resolve_within_root(hosted_data_root, wf_dir, label="WeightsFolder", must_exist=False)
                if not is_link_or_reparse_point(wf_dir) and wf_dir.is_dir():
                    wf_files = sorted(
                        (p for p in wf_dir.iterdir() if not is_link_or_reparse_point(p) and p.is_file() and p.suffix.lower() in {".pt", ".onnx"}),
                        key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
                        reverse=True,
                    )[:50]
                    for wf_p in wf_files:
                        wp_str = str(wf_p.resolve())
                        if wp_str in seen_paths or str(wf_p) in seen_paths:
                            continue
                        seen_paths.add(wp_str)
                        items.append({
                            "id": f"wf-{wf_p.name}",
                            "name": f"{wf_p.stem} (WeightsFolder)",
                            "weights_path": wp_str,
                            "format": wf_p.suffix.lower().lstrip("."),
                            "framework": "onnxruntime-yolo26-obb" if wf_p.suffix.lower() == ".onnx" else "ultralytics-yolo26-obb",
                            "created_at": None,
                            "exists": True,
                        })
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 3359", exc_info=True)
        return {"models": items, "active_weights_path": active_path}

    @app.post("/api/v1/models/register-uploaded", status_code=201)
    def register_uploaded_model(payload: dict[str, Any]) -> dict[str, Any]:
        """Promote an uploaded .pt/.onnx model into permanent model storage and optionally set it as active."""
        raw_path = str((payload or {}).get("weights_path") or "").strip()
        if not raw_path:
            raise HTTPException(status_code=422, detail="weights_path is required.")
        source = Path(raw_path).expanduser()
        if hosted_data_root is not None:
            try:
                reject_linked_path_components(hosted_data_root, source, label="Uploaded model")
                source = resolve_within_root(hosted_data_root, source, label="Uploaded model", must_exist=True)
            except PathBoundaryError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        suffix = source.suffix.lower()
        if is_link_or_reparse_point(source) or not source.is_file() or suffix not in {".pt", ".onnx"} or source.stat().st_size == 0:
            raise HTTPException(status_code=422, detail="Uploaded model must be a non-empty .pt or .onnx file.")
        models_dir = app_home / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", source.stem).strip("._-") or "model"
        try:
            source_resolved = source.resolve(strict=True)
            models_resolved = models_dir.resolve(strict=True)
            already_in_models = models_resolved in source_resolved.parents
        except OSError:
            already_in_models = False
        if already_in_models:
            dest = source_resolved
        else:
            dest = models_dir / f"{safe_stem}_{uuid.uuid4().hex[:8]}{suffix}"
            shutil.copy2(source, dest)
        proj = store.ensure_default_project()
        display_name = str((payload or {}).get("name") or source.stem).strip()[:120] or safe_stem
        model_id = store.register_model_version(
            proj["id"], display_name, dest,
            framework=("onnxruntime-yolo26-obb" if suffix == ".onnx" else "ultralytics-yolo26-obb"),
            variant=None, taxonomy_profile="unverified", class_map_sha256=None,
            metadata={"role": "uploaded_checkpoint", "format": suffix.lstrip(".")},
        )
        set_default = bool((payload or {}).get("set_default", True))
        if set_default:
            ui_state.update({"weightsPath": str(dest), "p.weightsPath": str(dest)})
        return {
            "model_id": model_id,
            "name": display_name,
            "weights_path": str(dest),
            "format": suffix.lstrip("."),
            "set_default": set_default,
        }

    @app.post("/api/v1/models/active")
    def set_active_model(payload: dict[str, Any]) -> dict[str, Any]:
        """Set the active default YOLO26-OBB model for detections."""
        raw_path = str((payload or {}).get("weights_path") or "").strip()
        if not raw_path:
            raise HTTPException(status_code=422, detail="weights_path is required.")
        candidate = Path(raw_path).expanduser()
        if is_link_or_reparse_point(candidate) or not candidate.is_file() or candidate.suffix.lower() not in {".pt", ".onnx"}:
            raise HTTPException(status_code=422, detail=f"Model file does not exist or is not .pt/.onnx: {candidate}")
        ui_state.update({"weightsPath": str(candidate), "p.weightsPath": str(candidate)})
        return {"active_weights_path": str(candidate)}

    @app.post("/api/v1/detect", status_code=202)
    def run_detection(request: DetectRequest) -> dict[str, Any]:
        from .inference import InferenceMode
        from .object_storage import ObjectStorageError, get_storage_backend, parse_object_uri
        # Stage remote s3:// or gs:// inputs locally before hosted path validation and inference.
        object_cache_root = (hosted_data_root if hosted_data_root is not None else app_home) / ".object_cache"
        for field in ("asset_path", "reflectance_map_path", "raw_folder_path", "calibration_path", "module_footprints_path", "weights_path"):
            raw_val = getattr(request, field)
            if not raw_val:
                continue
            try:
                loc = parse_object_uri(raw_val)
            except ObjectStorageError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            if loc.is_remote:
                safe_rel = Path(*[part for part in Path(loc.key).parts if part not in {"", ".", ".."}])
                staged_dest = object_cache_root / loc.scheme / loc.bucket / safe_rel
                try:
                    backend = get_storage_backend(loc)
                    backend.download_file(loc, staged_dest)
                except ObjectStorageError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
                setattr(request, field, str(staged_dest))

        # Internal Co-Pilot calls bypass HTTP middleware; enforce the same source boundary here.
        if hosted_data_root is not None:
            try:
                for field in ("asset_path", "reflectance_map_path", "raw_folder_path", "calibration_path", "module_footprints_path"):
                    value = getattr(request, field)
                    if value:
                        raw = Path(value).expanduser()
                        reject_linked_path_components(hosted_data_root, raw, label=field)
                        setattr(request, field, str(resolve_within_root(hosted_data_root, raw, label=field, must_exist=True)))
                if request.weights_path:
                    raw = Path(request.weights_path).expanduser()
                    # Only server-owned published checkpoints may use the internal models directory.
                    root = app_home / "models" if raw.is_absolute() and raw.is_relative_to(app_home / "models") else hosted_data_root
                    reject_linked_path_components(app_home if root != hosted_data_root else root, raw, label="Model checkpoint")
                    request.weights_path = str(resolve_within_root(root, raw, label="Model checkpoint", must_exist=True))
            except (OSError, RuntimeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail="Inference source is unavailable within the permitted hosted directories.") from exc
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
                from .module_association import inspect_module_footprint_file
                module_source_info = inspect_module_footprint_file(request.module_footprints_path)
                request.module_footprints_path = module_source_info["source_path"]
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"Module-footprint layer is invalid: {exc}") from exc

        raw_paths: list[Path] = []
        from .inference_paths import resolve_orthomosaic_or_zip_path
        if request.reflectance_map_path:
            try:
                refl_resolved = resolve_orthomosaic_or_zip_path(request.reflectance_map_path)
                request.reflectance_map_path = str(refl_resolved)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=f"Reflectance map is invalid: {exc}") from exc
        if mode == InferenceMode.ORTHOMOSAIC_ONLY:
            if not request.asset_path:
                raise HTTPException(status_code=422, detail="Select or upload one orthomosaic GeoTIFF or .zip file.")
            try:
                ortho = resolve_orthomosaic_or_zip_path(request.asset_path)
                request.asset_path = str(ortho)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        elif mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK:
            if not request.asset_path:
                raise HTTPException(status_code=422, detail="Select or upload one orthomosaic GeoTIFF or .zip file.")
            try:
                ortho = resolve_orthomosaic_or_zip_path(request.asset_path)
                request.asset_path = str(ortho)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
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
        def _resolve_active_model_path() -> str | None:
            try:
                _ui_vals = ui_state.get()
                saved = str(_ui_vals.get("weightsPath") or _ui_vals.get("p.weightsPath") or "").strip()
            except Exception:
                saved = ""
            if saved:
                candidate = Path(saved).expanduser()
                if not is_link_or_reparse_point(candidate) and candidate.is_file() and candidate.suffix.lower() in {".pt", ".onnx"}:
                    return str(candidate)
            try:
                proj = store.ensure_default_project()
                models = store.list_project_records(proj["id"], "models")
                for m in sorted(models, key=lambda x: str(x.get("created_at") or ""), reverse=True):
                    raw_p = str(m.get("weights_path") or "").strip()
                    if not raw_p:
                        continue
                    candidate = Path(raw_p).expanduser()
                    if not is_link_or_reparse_point(candidate) and candidate.is_file() and candidate.suffix.lower() in {".pt", ".onnx"}:
                        return str(candidate)
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 3571", exc_info=True)
            try:
                wf_raw = str(((settings.get() or {}).get("PATHS") or {}).get("WeightsFolder") or "").strip()
                if wf_raw:
                    wf_dir = Path(wf_raw).expanduser()
                    if hosted_data_root is not None:
                        wf_dir = resolve_within_root(hosted_data_root, wf_dir, label="WeightsFolder", must_exist=False)
                    if not is_link_or_reparse_point(wf_dir) and wf_dir.is_dir():
                        cands = sorted(
                            (p for p in wf_dir.iterdir() if not is_link_or_reparse_point(p) and p.is_file() and p.suffix.lower() in {".pt", ".onnx"}),
                            key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
                            reverse=True,
                        )
                        if cands:
                            return str(cands[0].resolve())
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 3587", exc_info=True)
            return None

        resolved_weights_input = str(request.weights_path or "").strip() or _resolve_active_model_path()
        if not resolved_weights_input:
            raise HTTPException(status_code=422, detail="Select or upload a trained YOLO26-OBB .pt checkpoint or validated .onnx export. The untrained default architecture must not be used for defect detection.")
        weights = Path(resolved_weights_input).expanduser()
        model_format = weights.suffix.lower()
        if not weights.is_file() or model_format not in {".pt", ".onnx"}:
            raise HTTPException(status_code=422, detail=f"Select an existing YOLO26-OBB .pt or .onnx model file: {weights}")
        request.weights_path = str(weights.resolve())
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
            with accelerator_dispatch_guard(wait_seconds=10.0 if inference_dispatch_mode == "external" else 0.0):
                if inference_dispatch_mode == "external":
                    job_id, run_id, duplicate = store.enqueue_hosted_inference_job(
                        job_id, project["id"], db_mode, model_id, run_config
                    )
                else:
                    run_id = store.create_inference_run_job_if_idle(
                        job_id, project["id"], db_mode, model_id, run_config
                    )
                    duplicate = False
        except HTTPException:
            raise
        except StoreError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not create persistent inference record: {exc}") from exc
        if inference_dispatch_mode == "external":
            # Only the independent worker may claim queued jobs. If this is an
            # idempotent retry, report the persisted status of the original job.
            existing = store.get_job_status(job_id) if duplicate else None
            return {"job_id": job_id, "run_id": run_id, "project_id": project["id"],
                    "model_id": model_id, "worker_pid": None,
                    "status": existing["status"] if existing else "queued",
                    "phase": existing["phase"] if existing else "queued",
                    "worker_mode": "external_polling", "duplicate": duplicate,
                    "gsd_comparison": gsd_comparison}
        dispatch_owner = uuid.uuid4().hex
        if not store.claim_worker_job(job_id, dispatch_owner, kind="inference"):
            raise HTTPException(status_code=409, detail="Could not atomically claim this inference job; another accelerator job may be active.")
        try:
            process = _dispatch_claimed_job_to_local_worker(job_id, dispatch_owner)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not start/dispatch inference worker: {exc}") from exc
        latest_job = store.get_job_status(job_id) or {}
        return {
            "job_id": job_id, "run_id": run_id, "project_id": project["id"], "model_id": model_id,
            "worker_pid": process.pid, "status": latest_job.get("status", "running"),
            "phase": latest_job.get("phase"), "worker_mode": "persistent_headless",
            "gsd_comparison": gsd_comparison,
        }

    _queue_pump_guard = threading.Lock()

    def _dispatch_claimed_job_to_local_worker(claimed_jid: str, dispatch_owner: str) -> Any:
        """Single shared local headless inference worker launcher & supervisor (zero duplicate implementations)."""
        worker_log_dir = app_home / "logs" / "inference_workers"
        try:
            if is_link_or_reparse_point(app_home / "logs") or is_link_or_reparse_point(worker_log_dir):
                raise OSError("Inference worker log directory cannot be a link or Windows reparse point.")
            (app_home / "logs").mkdir(parents=True, exist_ok=True)
            worker_log_dir.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(app_home, worker_log_dir, label="Inference worker log directory")
        except (OSError, PathBoundaryError) as exc:
            store.update_job(
                claimed_jid, dispatch_owner=dispatch_owner, status="failed", phase="worker_log_path_failed",
                message="Could not create a safe inference worker log directory.",
                error={"type": type(exc).__name__, "message": str(exc)},
            )
            raise
        worker_log_path = worker_log_dir / "persistent_worker.log"
        if is_link_or_reparse_point(worker_log_path):
            store.update_job(
                claimed_jid, dispatch_owner=dispatch_owner, status="failed", phase="worker_log_path_failed",
                message="Inference worker log path is unsafe.", error={"type": "unsafe_log_path"},
            )
            raise OSError("Inference worker log path is a link or Windows reparse point.")

        from .bundle_paths import executable_dir, is_frozen_exe
        worker_env = os.environ.copy()
        if is_frozen_exe():
            pkg_root = str(executable_dir())
            infer_cmd = [sys.executable, "--internal-inference-worker", "--database", str(database_path), "--serve"]
        else:
            pkg_root = str(Path(__file__).resolve().parent.parent)
            existing_pp = worker_env.get("PYTHONPATH", "")
            worker_env["PYTHONPATH"] = pkg_root + (os.pathsep + existing_pp if existing_pp else "")
            infer_cmd = [sys.executable, "-m", "thermoai.inference_worker", "--database", str(database_path), "--serve"]
        cflags = (getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)) if os.name == "nt" else 0

        def _start_worker():
            with worker_log_path.open("ab") as wlog:
                return subprocess.Popen(
                    infer_cmd, cwd=pkg_root, env=worker_env, stdin=subprocess.PIPE,
                    stdout=wlog, stderr=subprocess.STDOUT, close_fds=True,
                    creationflags=cflags, start_new_session=(os.name != "nt"),
                    text=True, encoding="utf-8", bufsize=1,
                )

        channel = getattr(app.state, "inference_worker_channel", None)
        if channel is None:
            channel = PersistentWorkerChannel(_start_worker, lock=app.state.inference_worker_lock)
            app.state.inference_worker_channel = channel

        try:
            def _attach_before_send(wproc: Any) -> None:
                w_ident = process_identity_for_pid(wproc.pid)
                if not w_ident:
                    raise RuntimeError("Could not verify the inference worker process identity before dispatch.")
                store.attach_worker_process(
                    claimed_jid, "inference_process", wproc.pid, w_ident,
                    metadata={
                        "worker_log": str(worker_log_path),
                        "worker_mode": "persistent_headless",
                        "cancel_file": str(app_home / "cache" / "inference_workers" / f"{claimed_jid}.cancel"),
                    },
                    dispatch_owner=dispatch_owner,
                )

            proc = channel.dispatch(claimed_jid, dispatch_owner=dispatch_owner, before_send=_attach_before_send)
            app.state.inference_worker_process = proc
        except (OSError, BrokenPipeError, WorkerDispatchError, RuntimeError, StoreError) as exc:
            fw = channel.process
            if fw is not None:
                channel.discard(fw)
            app.state.inference_worker_process = None
            store.update_job(
                claimed_jid, dispatch_owner=dispatch_owner, status="failed", phase="worker_start_failed",
                message="Could not dispatch the job to the persistent inference worker.",
                error={"type": type(exc).__name__, "message": str(exc)},
            )
            raise

        with app.state.inference_processes_lock:
            app.state.inference_processes[claimed_jid] = proc

        def _supervise() -> None:
            try:
                last_hb = time.monotonic()
                while True:
                    if time.monotonic() - last_hb >= 3.0:
                        if not store.heartbeat_worker_claim(claimed_jid, dispatch_owner):
                            logging.warning("Inference worker claim was lost for job %s; supervisor stopped writing.", claimed_jid)
                            break
                        last_hb = time.monotonic()
                    latest = store.get_job_status(claimed_jid)
                    if latest is None or latest.get("status") not in {"queued", "running"}:
                        break
                    ec = proc.poll()
                    if ec is not None:
                        canc = latest.get("phase") == "cancelling"
                        store.update_job(
                            claimed_jid, dispatch_owner=dispatch_owner,
                            status="cancelled" if canc else "failed",
                            phase="cancelled" if canc else "worker_exit",
                            message=("Inference worker exited after a cancellation request." if canc else f"Persistent inference worker exited unexpectedly with code {ec}."),
                            error=None if canc else {"type": "worker_exit", "exit_code": ec, "log_path": str(worker_log_path)},
                        )
                        break
                    time.sleep(0.25)
            except Exception:
                logging.exception("Could not supervise persistent inference worker job %s", claimed_jid)
                try:
                    latest = store.get_job_status(claimed_jid)
                    if latest and latest.get("status") in {"queued", "running"}:
                        store.update_job(
                            claimed_jid, dispatch_owner=dispatch_owner,
                            status="failed", phase="worker_supervision_failed",
                            message="Inference worker supervision failed.",
                            error={"type": "worker_supervision_failed", "log_path": str(worker_log_path)},
                        )
                except Exception:
                    logging.exception("Could not persist inference worker supervision failure for %s", claimed_jid)
            finally:
                cf = app_home / "cache" / "inference_workers" / f"{claimed_jid}.cancel"
                try:
                    if not is_link_or_reparse_point(cf) and is_regular_nonsymlink_file(cf):
                        cf.unlink(missing_ok=True)
                except OSError:
                    logging.warning("Could not remove inference cancellation marker for %s", claimed_jid, exc_info=True)
                with app.state.inference_processes_lock:
                    app.state.inference_processes.pop(claimed_jid, None)
                if proc.poll() is not None:
                    channel.clear_if_exited(proc)
                    if app.state.inference_worker_process is proc:
                        app.state.inference_worker_process = None
                _pump_local_inference_queue()

        threading.Thread(target=_supervise, daemon=True, name=f"inference-supervisor-{claimed_jid[:8]}").start()
        return proc

    def _pump_local_inference_queue() -> dict[str, Any] | None:
        """Claim and dispatch the oldest queued SQLite inference job via the shared worker helper."""
        if inference_dispatch_mode == "external":
            return None
        if not _queue_pump_guard.acquire(blocking=False):
            return None
        try:
            dispatch_owner = uuid.uuid4().hex
            claimed_jid = store.claim_queued_worker_job("inference", dispatch_owner)
            if not claimed_jid:
                return None
            proc = _dispatch_claimed_job_to_local_worker(claimed_jid, dispatch_owner)
            return {"job_id": claimed_jid, "worker_pid": proc.pid}
        except Exception:
            logging.exception("Failed to pump queued inference job to local worker")
            return None
        finally:
            _queue_pump_guard.release()

    app.state.pump_local_inference_queue = _pump_local_inference_queue

    from .routes.detection_exports import build_router as build_detection_exports_router
    app.include_router(build_detection_exports_router(store=store, app_home=app_home, state=app.state))
    from .routes.storage import build_storage_router
    app.include_router(build_storage_router(app_home=app_home, hosted_data_root=hosted_data_root))
    app.state.external_client_api_enabled = external_client_api_enabled
    if external_client_api_enabled:
        from .routes.qgis_plugin import build_qgis_plugin_router
        app.include_router(build_qgis_plugin_router(
            store=store,
            app_home=app_home,
            upload_root=upload_root,
            hosted_data_root=hosted_data_root,
            run_detection_fn=run_detection,
            refresh_detection_module_association=refresh_detection_module_association,
        ))

    app.state.training_executor = start_training

    # Jobs retained across an API restart no longer have their original
    # supervisor thread. Reap stale child identities periodically so a worker
    # that crashes later cannot reserve the accelerator forever.
    app.state.worker_reaper_stop = threading.Event()
    if recover_jobs:
        def reap_retained_workers() -> None:
            while not app.state.worker_reaper_stop.wait(3.0):
                if not database_path.parent.exists():
                    break
                try:
                    active_workers = store.list_active_worker_jobs()
                    for worker in active_workers:
                        # Do not use the API container's PID namespace to retire an
                        # independent worker's durable claim; operator-verified death
                        # requires an explicit recovery action, never a heartbeat guess.
                        if (inference_dispatch_mode == "external"
                                and worker.get("kind") == "inference"
                                and worker.get("dispatch_owner")):
                            continue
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
                    if inference_dispatch_mode != "external":
                        _pump_local_inference_queue()
                except Exception:
                    logging.exception("Retained worker reaper iteration failed")

        app.state.worker_reaper_thread = threading.Thread(
            target=reap_retained_workers, daemon=True, name="solar-pv-worker-reaper"
        )
        app.state.worker_reaper_thread.start()

    def run_retention_sweep() -> dict[str, Any]:
        """Run the managed-artifact and Co-Pilot attachment retention sweeps."""
        try:
            from .retention import cleanup_managed_artifacts

            virtual_days = int(os.environ.get("SOLARPV_VIRTUAL_MERGE_RETENTION_DAYS", "14"))
            reviewed_days = int(os.environ.get("SOLARPV_REVIEWED_ZIP_RETENTION_DAYS", "30"))
            copilot_days = max(1, int(os.environ.get(
                "SOLARPV_COPILOT_INPUT_RETENTION_DAYS",
                str(settings.get().get("AI_COPILOT", {}).get("DetectionInputRetentionDays", 14)),
            )))
            report = cleanup_managed_artifacts(
                app_home, store, virtual_merge_retention_days=virtual_days,
                reviewed_zip_retention_days=reviewed_days,
                copilot_input_retention_days=copilot_days,
                completed_upload_retention_days=int(os.environ.get("SOLARPV_COMPLETED_UPLOAD_RETENTION_DAYS", "90")),
                backup_retention_days=int(os.environ.get("SOLARPV_BACKUP_RETENTION_DAYS", "90")),
            )
            sweep_copilot_attachments()
            app.state.managed_retention_report = report
            logging.info("Managed artifact retention completed: %s", report)
            return report
        except Exception:
            # Retention is maintenance only: malformed configuration or a database
            # read failure must never prevent the local inspection app from starting.
            report = {"aborted": True, "removed_count": 0}
            app.state.managed_retention_report = report
            logging.exception("Managed artifact retention failed; existing artifacts were preserved")
            return report

    app.state.run_retention_sweep = run_retention_sweep
    app.state.managed_retention_report = {"status": "scheduled", "removed_count": 0}

    return app
