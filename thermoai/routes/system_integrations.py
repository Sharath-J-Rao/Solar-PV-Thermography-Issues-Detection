"""System provider and external integration status endpoints."""
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from ..filesystem import PathBoundaryError, is_real_directory, open_regular_file_verified, reject_linked_path_components
from ..settings import SettingsStore
from ..store import SQLiteStore, process_identity_for_pid


def build_router(*, settings: SettingsStore, store: SQLiteStore, app_home: Path, deploy_mode: str) -> APIRouter:
    """Expose status using the same application settings and deployment mode."""
    router = APIRouter()

    @router.get("/api/v1/system/onnx-providers")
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

    @router.get("/api/v1/system/integrations")
    def integration_status(request: Request) -> dict[str, Any]:
        """Expose safe local setup information for the AI advisor and external MCP host."""
        import importlib.util

        from ..ai_provider import configured_providers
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
            package_root = Path(__file__).resolve().parents[2]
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

    @router.get("/api/v1/system/mcp/status")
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

    @router.get("/api/v1/system/email")
    def email_status() -> dict[str, Any]:
        from ..email_delivery import configured, enabled, gmail_oauth_configured, history, provider
        is_enabled = enabled(app_home)
        return {
            "enabled": is_enabled,
            "provider": provider(app_home),
            "configured": configured(app_home),
            "gmail_oauth_configured": gmail_oauth_configured(app_home),
            "failure_notifications": os.getenv("SOLARPV_EMAIL_FAILURE") == "1",
            "automatic": os.getenv("SOLARPV_EMAIL_AUTO") == "1",
            "deliveries": history(app_home) if is_enabled else [],
        }

    @router.get("/api/v1/system/email/config")
    def get_email_config() -> dict[str, Any]:
        from ..email_delivery import configured, enabled, gmail_oauth_configured, load_email_config, provider
        stored = load_email_config(app_home)
        return {
            "enabled": enabled(app_home),
            "provider": provider(app_home),
            "configured": configured(app_home),
            "gmail_oauth_configured": gmail_oauth_configured(app_home),
            "email_from": stored.get("SOLARPV_EMAIL_FROM") or os.getenv("SOLARPV_EMAIL_FROM", ""),
            "email_to": stored.get("SOLARPV_EMAIL_TO") or os.getenv("SOLARPV_EMAIL_TO", ""),
            "email_cc": stored.get("SOLARPV_EMAIL_CC") or os.getenv("SOLARPV_EMAIL_CC", ""),
            "email_bcc": stored.get("SOLARPV_EMAIL_BCC") or os.getenv("SOLARPV_EMAIL_BCC", ""),
            "smtp_host": stored.get("SOLARPV_SMTP_HOST") or os.getenv("SOLARPV_SMTP_HOST", ""),
            "smtp_port": stored.get("SOLARPV_SMTP_PORT") or os.getenv("SOLARPV_SMTP_PORT", ""),
            "smtp_security": stored.get("SOLARPV_SMTP_SECURITY") or os.getenv("SOLARPV_SMTP_SECURITY", ""),
            "smtp_user": stored.get("SOLARPV_SMTP_USER") or os.getenv("SOLARPV_SMTP_USER", ""),
            "has_smtp_password": bool(stored.get("SOLARPV_SMTP_PASSWORD") or os.getenv("SOLARPV_SMTP_PASSWORD")),
            "has_api_key": bool(stored.get("SOLARPV_EMAIL_API_KEY") or os.getenv("SOLARPV_EMAIL_API_KEY")),
            "gmail_client_id": stored.get("SOLARPV_GMAIL_CLIENT_ID") or os.getenv("SOLARPV_GMAIL_CLIENT_ID", ""),
            "has_gmail_client_secret": bool(stored.get("SOLARPV_GMAIL_CLIENT_SECRET") or os.getenv("SOLARPV_GMAIL_CLIENT_SECRET")),
            "has_gmail_refresh_token": bool(stored.get("SOLARPV_GMAIL_REFRESH_TOKEN") or os.getenv("SOLARPV_GMAIL_REFRESH_TOKEN")),
        }

    @router.post("/api/v1/system/email/config")
    def save_email_config_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        from ..email_delivery import configured, enabled, gmail_oauth_configured, provider, save_email_config
        from ..secret_store import SecretStoreError

        field_map = {
            "enabled": "SOLARPV_EMAIL_ENABLED",
            "provider": "SOLARPV_EMAIL_PROVIDER",
            "email_from": "SOLARPV_EMAIL_FROM",
            "email_to": "SOLARPV_EMAIL_TO",
            "email_cc": "SOLARPV_EMAIL_CC",
            "email_bcc": "SOLARPV_EMAIL_BCC",
            "api_key": "SOLARPV_EMAIL_API_KEY",
            "smtp_host": "SOLARPV_SMTP_HOST",
            "smtp_port": "SOLARPV_SMTP_PORT",
            "smtp_security": "SOLARPV_SMTP_SECURITY",
            "smtp_user": "SOLARPV_SMTP_USER",
            "smtp_password": "SOLARPV_SMTP_PASSWORD",
            "gmail_client_id": "SOLARPV_GMAIL_CLIENT_ID",
            "gmail_client_secret": "SOLARPV_GMAIL_CLIENT_SECRET",
            "gmail_refresh_token": "SOLARPV_GMAIL_REFRESH_TOKEN",
        }
        updates: dict[str, Any] = {}
        for key, env_key in field_map.items():
            if key not in payload:
                continue
            val = payload[key]
            if key == "enabled":
                updates[env_key] = "1" if bool(val) and str(val) != "0" else "0"
            elif val == "__MASKED__":
                continue
            else:
                updates[env_key] = val
        try:
            save_email_config(app_home, updates)
        except SecretStoreError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {
            "saved": True,
            "enabled": enabled(app_home),
            "provider": provider(app_home),
            "configured": configured(app_home),
            "gmail_oauth_configured": gmail_oauth_configured(app_home),
        }

    @router.post("/api/v1/system/email/gmail/auth-url")
    def gmail_oauth_auth_url(payload: dict[str, Any]) -> dict[str, str]:
        import uuid
        from ..email_delivery import build_gmail_oauth_authorize_url, load_email_config

        stored = load_email_config(app_home)
        client_id = str(payload.get("client_id") or stored.get("SOLARPV_GMAIL_CLIENT_ID") or os.getenv("SOLARPV_GMAIL_CLIENT_ID", "")).strip()
        redirect_uri = str(payload.get("redirect_uri") or "http://127.0.0.1:8000/api/v1/system/email/gmail/callback").strip()
        state = str(payload.get("state") or uuid.uuid4().hex).strip()
        try:
            url = build_gmail_oauth_authorize_url(client_id, redirect_uri, state)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"authorize_url": url, "state": state, "redirect_uri": redirect_uri}

    @router.post("/api/v1/system/email/gmail/exchange")
    def gmail_oauth_exchange(payload: dict[str, Any]) -> dict[str, Any]:
        from ..email_delivery import exchange_gmail_oauth_code, load_email_config
        from ..secret_store import SecretStoreError

        stored = load_email_config(app_home)
        client_id = str(payload.get("client_id") or stored.get("SOLARPV_GMAIL_CLIENT_ID") or os.getenv("SOLARPV_GMAIL_CLIENT_ID", "")).strip()
        client_secret = str(payload.get("client_secret") or stored.get("SOLARPV_GMAIL_CLIENT_SECRET") or os.getenv("SOLARPV_GMAIL_CLIENT_SECRET", "")).strip()
        code = str(payload.get("code") or "").strip()
        redirect_uri = str(payload.get("redirect_uri") or "http://127.0.0.1:8000/api/v1/system/email/gmail/callback").strip()
        if not client_id or not client_secret or not code:
            raise HTTPException(status_code=422, detail="client_id, client_secret, and authorization code are required.")
        try:
            return exchange_gmail_oauth_code(
                app_home,
                client_id=client_id,
                client_secret=client_secret,
                code=code,
                redirect_uri=redirect_uri,
            )
        except (ValueError, SecretStoreError, OSError) as exc:
            raise HTTPException(status_code=422, detail=f"Gmail OAuth2 code exchange failed: {exc}") from exc

    @router.post("/api/v1/system/email/test")
    def test_email() -> dict[str, Any]:
        from ..email_delivery import enabled, send
        import uuid
        if not enabled(app_home):
            raise HTTPException(409, "Email is disabled.")
        try:
            send(None, "test", uuid.uuid4().hex, app_home)
        except Exception as exc:
            raise HTTPException(502, f"Email delivery failed: {type(exc).__name__}") from exc
        return {"sent": True}

    @router.post("/api/v1/system/email/detection/{job_id}")
    def queue_detection_email(job_id: str) -> dict[str, Any]:
        from ..email_delivery import enabled, enqueue
        if not enabled(app_home):
            raise HTTPException(409, "Email is disabled.")
        job = store.get_job(job_id)
        if not job or job.get("kind") != "inference" or job.get("status") != "completed":
            raise HTTPException(404, "Completed inference job not found.")
        try:
            key = enqueue(app_home, job_id, job.get("result") or {}, manual=True)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"delivery_id": key, "status": "queued"}

    @router.post("/api/v1/system/email/retry/{delivery_id}")
    def retry_email(delivery_id: str) -> dict[str, Any]:
        from ..email_delivery import enabled, retry
        if not enabled(app_home) or not retry(app_home, delivery_id):
            raise HTTPException(409, "Delivery cannot be retried.")
        return {"status": "queued"}

    @router.post("/api/v1/system/maintenance/cleanup")
    def run_maintenance_cleanup(request: Request) -> dict[str, Any]:
        runner = getattr(request.app.state, "run_retention_sweep", None)
        if callable(runner):
            return runner()
        from ..retention import cleanup_managed_artifacts
        return cleanup_managed_artifacts(app_home, store)

    @router.get("/api/v1/system/endpoints")
    def list_api_endpoints(request: Request) -> dict[str, Any]:
        """Return a structured catalog of all HTTP API endpoints for external app integration."""
        from ..auth import required_role_for_request

        spec = request.app.openapi()
        paths = spec.get("paths") or {}
        items: list[dict[str, Any]] = []
        for path, ops in paths.items():
            if not str(path).startswith("/api/") or not isinstance(ops, dict):
                continue
            methods = sorted(
                m.upper() for m in ops.keys()
                if m.lower() in {"get", "post", "put", "patch", "delete"}
            )
            first_op = ops.get(methods[0].lower(), {}) if methods else {}
            summary = str(first_op.get("summary") or first_op.get("description") or "").splitlines()[0].strip()
            tags = list(first_op.get("tags") or [])
            role = required_role_for_request(methods[0] if methods else "GET", str(path))
            items.append({
                "methods": methods,
                "path": str(path),
                "name": str(first_op.get("operationId") or ""),
                "summary": summary,
                "tags": tags,
                "required_role": role,
            })
        items.sort(key=lambda r: (r["path"], ",".join(r["methods"])))
        return {
            "count": len(items),
            "base_url": str(request.base_url).rstrip("/"),
            "openapi_url": "/openapi.json",
            "docs_url": "/docs",
            "endpoints": items,
        }

    @router.post("/api/v1/system/mcp/verify")
    def verify_mcp_server(request: Request) -> dict[str, Any]:
        """Verify the local MCP server SDK and tool registration end-to-end."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="MCP verification is only available in local desktop mode.")
        import importlib.util
        if importlib.util.find_spec("mcp") is None:
            raise HTTPException(status_code=503, detail="MCP Python SDK is not installed in this environment.")
        try:
            from ..mcp_server import JSONLAuditLog, SolarPVApiClient, SolarPVMCPService, create_mcp_server
            base_url = str(request.base_url).rstrip("/")
            mcp_api_url = base_url if any(h in base_url for h in ("127.0.0.1", "localhost", "[::1]", "https://")) else "http://127.0.0.1:8765"
            audit = JSONLAuditLog(app_home=app_home)
            server = create_mcp_server(SolarPVMCPService(SolarPVApiClient(api_url=mcp_api_url, audit=audit)))
            tool_manager = getattr(server, "_tool_manager", None)
            tools = list(getattr(tool_manager, "_tools", {}).keys()) if tool_manager is not None else []
            return {
                "ok": True,
                "server_name": getattr(server, "name", "solarpv"),
                "tools_count": len(tools),
                "tools": sorted(tools),
                "api_url": mcp_api_url,
            }
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"MCP server verification failed: {exc}") from exc

    @router.post("/api/v1/system/mcp/auto-configure")
    def auto_configure_mcp_hosts(request: Request, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Safely merge the SolarPV MCP server entry into detected local MCP host configs."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="MCP host auto-configuration is only available in local desktop mode.")
        import importlib.util
        if importlib.util.find_spec("mcp") is None:
            raise HTTPException(status_code=503, detail="Install the MCP SDK first before configuring an MCP host.")

        base_url = str(request.base_url).rstrip("/")
        mcp_api_url = base_url if any(h in base_url for h in ("127.0.0.1", "localhost", "[::1]", "https://")) else "http://127.0.0.1:8765"
        server_entry = {
            "command": sys.executable,
            "args": ["-m", "thermoai.mcp_server"],
            "env": {
                "DRONETHERMO_DATA": str(app_home),
                "SOLARPV_MCP_API_URL": mcp_api_url,
            },
        }
        home_dir = Path.home()
        candidates: list[tuple[str, Path]] = [
            ("antigravity", home_dir / ".gemini" / "antigravity" / "mcp_config.json"),
            ("cursor", home_dir / ".cursor" / "mcp.json"),
        ]
        if os.name == "nt":
            appdata = os.environ.get("APPDATA")
            if appdata:
                candidates.append(("claude_desktop", Path(appdata) / "Claude" / "claude_desktop_config.json"))
        elif sys.platform == "darwin":
            candidates.append(("claude_desktop", home_dir / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"))
        else:
            candidates.append(("claude_desktop", home_dir / ".config" / "Claude" / "claude_desktop_config.json"))

        requested_targets = set((payload or {}).get("targets") or [])
        create_missing = bool((payload or {}).get("create_missing", False))
        configured_hosts: list[dict[str, str]] = []
        skipped_hosts: list[dict[str, str]] = []

        for host_name, cfg_path in candidates:
            if requested_targets and host_name not in requested_targets:
                continue
            if not cfg_path.parent.is_dir():
                if create_missing and requested_targets:
                    cfg_path.parent.mkdir(parents=True, exist_ok=True)
                else:
                    skipped_hosts.append({"host": host_name, "path": str(cfg_path), "reason": "host directory not found"})
                    continue
            try:
                existing: dict[str, Any] = {}
                if cfg_path.exists():
                    existing = json.loads(cfg_path.read_text(encoding="utf-8") or "{}")
                if not isinstance(existing, dict):
                    existing = {}
                servers = existing.get("mcpServers")
                if not isinstance(servers, dict):
                    servers = {}
                servers["solarpv"] = server_entry
                existing["mcpServers"] = servers
                cfg_path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
                configured_hosts.append({"host": host_name, "path": str(cfg_path)})
            except Exception as exc:
                skipped_hosts.append({"host": host_name, "path": str(cfg_path), "reason": str(exc)})

        return {
            "ok": bool(configured_hosts),
            "configured": configured_hosts,
            "skipped": skipped_hosts,
            "server_entry": {"mcpServers": {"solarpv": server_entry}},
        }

    return router
