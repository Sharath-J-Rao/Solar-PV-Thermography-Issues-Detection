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
            send(None, "test", uuid.uuid4().hex, home=app_home)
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
            key = enqueue(app_home, job_id, job.get("result") or {}, manual=True, project_id=str(job.get("project_id") or ""))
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

    docker_op_state: dict[str, Any] = {"busy": False, "phase": "idle", "error": "", "message": ""}
    repo_root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent.parent

    def _parse_env_file(env_path: Path) -> dict[str, str]:
        values: dict[str, str] = {}
        if not env_path.exists():
            return values
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            values[k.strip()] = v.strip()
        return values

    def _ensure_hosted_docker_env() -> tuple[Path, dict[str, str]]:
        import secrets
        env_path = repo_root / ".env"
        example_path = repo_root / ".env.example"
        lines = (
            env_path.read_text(encoding="utf-8").splitlines()
            if env_path.exists()
            else (example_path.read_text(encoding="utf-8").splitlines() if example_path.exists() else [])
        )
        parsed = _parse_env_file(env_path) if env_path.exists() else _parse_env_file(example_path)
        changed = not env_path.exists()
        if len(parsed.get("SOLARPV_API_TOKEN", "")) < 32:
            tok = secrets.token_hex(24)
            lines = [l for l in lines if not l.strip().startswith("SOLARPV_API_TOKEN=")]
            lines.insert(0, f"SOLARPV_API_TOKEN={tok}")
            parsed["SOLARPV_API_TOKEN"] = tok
            changed = True
        if not parsed.get("SOLARPV_ALLOWED_HOSTS"):
            lines = [l for l in lines if not l.strip().startswith("SOLARPV_ALLOWED_HOSTS=")]
            lines.append("SOLARPV_ALLOWED_HOSTS=localhost,127.0.0.1")
            parsed["SOLARPV_ALLOWED_HOSTS"] = "localhost,127.0.0.1"
            changed = True
        if changed:
            env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return env_path, parsed

    def _write_env_updates(updates: dict[str, str]) -> dict[str, str]:
        env_path, _ = _ensure_hosted_docker_env()
        lines = env_path.read_text(encoding="utf-8").splitlines()
        remaining = dict(updates)
        new_lines: list[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key = stripped.split("=", 1)[0].strip()
                if key in remaining:
                    new_lines.append(f"{key}={remaining.pop(key)}")
                    continue
            new_lines.append(line)
        for key, val in remaining.items():
            new_lines.append(f"{key}={val}")
        env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        return _parse_env_file(env_path)

    def _docker_compose_files(parsed_env: dict[str, str] | None = None) -> list[str]:
        import shutil
        import subprocess
        env_map = parsed_env or {}
        profile = env_map.get("SOLARPV_COMPOSE_PROFILE", "standard").strip() or "standard"
        if profile == "gpu-worker" and (repo_root / "docker-compose.gpu-worker.yml").is_file():
            return ["-f", "docker-compose.yml", "-f", "docker-compose.gpu-worker.yml"]
        if profile == "inference-worker" and (repo_root / "docker-compose.inference-worker.yml").is_file():
            return ["-f", "docker-compose.yml", "-f", "docker-compose.inference-worker.yml"]
        files = ["-f", "docker-compose.yml"]
        torch_channel = env_map.get("SOLARPV_TORCH_CHANNEL", "cpu").strip().lower() or "cpu"
        gpu_compose = repo_root / "docker-compose.gpu.yml"
        if torch_channel != "cpu" and gpu_compose.is_file() and shutil.which("nvidia-smi"):
            try:
                info = subprocess.run(
                    ["docker", "info", "--format", "{{.Runtimes}}"],
                    cwd=str(repo_root), capture_output=True, text=True, timeout=6,
                )
                if info.returncode == 0 and "nvidia" in (info.stdout or "").lower():
                    files.extend(["-f", "docker-compose.gpu.yml"])
            except Exception:
                pass
        https_compose = repo_root / "docker-compose.https.yml"
        domain = env_map.get("SOLARPV_DOMAIN", "").strip()
        if domain and https_compose.is_file():
            files.extend(["-f", "docker-compose.https.yml"])
        return files

    docker_probe_cache: dict[str, Any] = {"ts": 0.0, "engine_running": False, "running": False, "healthy": False}
    tunnel_state: dict[str, Any] = {"active": False, "url": "", "error": "", "proc": None, "installing": False}

    def _find_cloudflared() -> str | None:
        import shutil
        on_path = shutil.which("cloudflared")
        if on_path:
            return on_path
        local_bin = app_home / "bin" / ("cloudflared.exe" if os.name == "nt" else "cloudflared")
        return str(local_bin) if local_bin.is_file() else None

    def _detect_lan_ip() -> str:
        import socket
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return str(ip)
        except OSError:
            pass
        finally:
            sock.close()
        return ""

    def _disk_stats() -> tuple[float | None, float | None]:
        import shutil
        try:
            usage = shutil.disk_usage(app_home)
            return round(usage.free / (1024 ** 3), 1), round(usage.total / (1024 ** 3), 1)
        except OSError:
            return None, None

    @router.get("/api/v1/system/docker-host")
    def get_docker_host_status(refresh: bool = False) -> dict[str, Any]:
        """Inspect local Docker Hosted container status and auto-generated .env access details."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Docker host launcher is only available in local desktop mode.")
        import shutil
        import subprocess
        import time
        env_path = repo_root / ".env"
        parsed = _parse_env_file(env_path)
        port = parsed.get("PORT") or "8000"
        bind_address = parsed.get("SOLARPV_BIND_ADDRESS") or "127.0.0.1"
        allowed_hosts = parsed.get("SOLARPV_ALLOWED_HOSTS") or "localhost,127.0.0.1"
        domain = parsed.get("SOLARPV_DOMAIN", "")
        torch_channel = parsed.get("SOLARPV_TORCH_CHANNEL") or "cpu"
        compose_profile = parsed.get("SOLARPV_COMPOSE_PROFILE") or "standard"
        token = parsed.get("SOLARPV_API_TOKEN", "")
        cloud_storage_configured = bool(parsed.get("AWS_ACCESS_KEY_ID") or parsed.get("GOOGLE_APPLICATION_CREDENTIALS"))
        aws_region = parsed.get("AWS_DEFAULT_REGION", "")
        s3_endpoint_url = parsed.get("S3_ENDPOINT_URL", "")
        startup_cmd = (
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "SolarPV_Thermography.cmd"
            if os.name == "nt" and os.environ.get("APPDATA")
            else None
        )
        try:
            startup_enabled = bool(startup_cmd and startup_cmd.is_file())
            startup_avail = bool(startup_cmd)
        except OSError:
            startup_enabled = False
            startup_avail = False
        windows_startup = {"available": startup_avail, "enabled": startup_enabled}
        url = f"https://{domain}" if domain else f"http://127.0.0.1:{port}"
        lan_ip = _detect_lan_ip()
        lan_url = f"http://{lan_ip}:{port}" if lan_ip else ""
        disk_free_gb, disk_total_gb = _disk_stats()
        tunnel_info = {
            "available": bool(_find_cloudflared()),
            "installing": bool(tunnel_state["installing"]),
            "active": bool(tunnel_state["active"] and tunnel_state["proc"] is not None and tunnel_state["proc"].poll() is None),
            "url": tunnel_state["url"] if (tunnel_state["proc"] is not None and tunnel_state["proc"].poll() is None) else "",
            "error": tunnel_state["error"],
        }
        compose_path = repo_root / "docker-compose.yml"
        if not compose_path.is_file():
            return {"available": False, "engine_running": False, "running": False, "healthy": False, "port": port, "bind_address": bind_address, "allowed_hosts": allowed_hosts, "domain": domain, "torch_channel": torch_channel, "compose_profile": compose_profile, "cloud_storage_configured": cloud_storage_configured, "aws_region": aws_region, "s3_endpoint_url": s3_endpoint_url, "windows_startup": windows_startup, "url": url, "lan_ip": lan_ip, "lan_url": lan_url, "disk_free_gb": disk_free_gb, "disk_total_gb": disk_total_gb, "token": token, "tunnel": tunnel_info, "detail": "docker-compose.yml not found.", **docker_op_state}
        docker_bin = shutil.which("docker")
        if not docker_bin:
            return {"available": False, "engine_running": False, "running": False, "healthy": False, "port": port, "bind_address": bind_address, "allowed_hosts": allowed_hosts, "domain": domain, "torch_channel": torch_channel, "compose_profile": compose_profile, "cloud_storage_configured": cloud_storage_configured, "aws_region": aws_region, "s3_endpoint_url": s3_endpoint_url, "windows_startup": windows_startup, "url": url, "lan_ip": lan_ip, "lan_url": lan_url, "disk_free_gb": disk_free_gb, "disk_total_gb": disk_total_gb, "token": token, "tunnel": tunnel_info, "detail": "Docker Desktop / CLI is not installed on PATH.", **docker_op_state}

        now = time.monotonic()
        if refresh or docker_op_state["busy"] or (now - docker_probe_cache["ts"] > 15.0):
            try:
                info = subprocess.run([docker_bin, "info"], cwd=str(repo_root), capture_output=True, text=True, timeout=2.5)
                engine_running = info.returncode == 0
            except Exception:
                engine_running = False
            running = False
            if engine_running:
                try:
                    ps = subprocess.run(
                        [docker_bin, "compose", "ps", "--status", "running", "--services"],
                        cwd=str(repo_root), capture_output=True, text=True, timeout=3.0,
                    )
                    running = ps.returncode == 0 and "solarpv" in (ps.stdout or "").splitlines()
                except Exception:
                    running = False
            healthy = False
            if running:
                import urllib.request
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1.0) as resp:
                        healthy = 200 <= resp.status < 300
                except Exception:
                    healthy = False
            docker_probe_cache.update({"ts": now, "engine_running": engine_running, "running": running, "healthy": healthy})
        return {
            "available": True,
            "engine_running": bool(docker_probe_cache["engine_running"]),
            "running": bool(docker_probe_cache["running"]),
            "healthy": bool(docker_probe_cache.get("healthy")),
            "env_ready": len(token) >= 32 and bool(allowed_hosts),
            "url": url,
            "lan_ip": lan_ip,
            "lan_url": lan_url,
            "disk_free_gb": disk_free_gb,
            "disk_total_gb": disk_total_gb,
            "token": token,
            "port": port,
            "bind_address": bind_address,
            "allowed_hosts": allowed_hosts,
            "domain": domain,
            "torch_channel": torch_channel,
            "compose_profile": compose_profile,
            "cloud_storage_configured": cloud_storage_configured,
            "aws_region": aws_region,
            "s3_endpoint_url": s3_endpoint_url,
            "windows_startup": windows_startup,
            "tunnel": tunnel_info,
            **docker_op_state,
        }

    @router.post("/api/v1/system/docker-host/config")
    def save_docker_host_config(payload: dict[str, Any]) -> dict[str, Any]:
        """Save hosted Docker networking/domain settings into .env."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Docker host config is only available in local desktop mode.")
        import ipaddress
        port_raw = str(payload.get("port", "8000")).strip()
        try:
            port_num = int(port_raw)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Port must be an integer between 1 and 65535.") from exc
        if not 1 <= port_num <= 65535:
            raise HTTPException(status_code=422, detail="Port must be between 1 and 65535.")
        bind_addr = str(payload.get("bind_address", "127.0.0.1")).strip() or "127.0.0.1"
        try:
            ipaddress.ip_address(bind_addr)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Bind address must be a valid IPv4/IPv6 address (e.g. 127.0.0.1 or 0.0.0.0).") from exc
        allowed_hosts = ",".join(h.strip() for h in str(payload.get("allowed_hosts", "localhost,127.0.0.1")).split(",") if h.strip())
        if not allowed_hosts:
            raise HTTPException(status_code=422, detail="Allowed hosts cannot be empty (e.g. localhost,127.0.0.1).")
        domain = str(payload.get("domain", "")).strip()
        if any(c in domain for c in (" ", "/", ":", "\n", "\r")):
            raise HTTPException(status_code=422, detail="Domain must be a bare hostname without protocol or port.")
        torch_channel = str(payload.get("torch_channel", "cpu")).strip().lower()
        if torch_channel not in {"cpu", "cu126", "cu130", "cu132"}:
            raise HTTPException(status_code=422, detail="Torch channel must be 'cpu', 'cu126', 'cu130', or 'cu132'.")
        compose_profile = str(payload.get("compose_profile", "standard")).strip().lower()
        if compose_profile not in {"standard", "gpu-worker", "inference-worker"}:
            raise HTTPException(status_code=422, detail="Compose profile must be 'standard', 'gpu-worker', or 'inference-worker'.")
        parsed = _write_env_updates({
            "PORT": str(port_num),
            "SOLARPV_BIND_ADDRESS": bind_addr,
            "SOLARPV_ALLOWED_HOSTS": allowed_hosts,
            "SOLARPV_DOMAIN": domain,
            "SOLARPV_TORCH_CHANNEL": torch_channel,
            "SOLARPV_COMPOSE_PROFILE": compose_profile,
        })
        return {
            "ok": True,
            "port": parsed.get("PORT", str(port_num)),
            "bind_address": parsed.get("SOLARPV_BIND_ADDRESS", bind_addr),
            "allowed_hosts": parsed.get("SOLARPV_ALLOWED_HOSTS", allowed_hosts),
            "domain": parsed.get("SOLARPV_DOMAIN", domain),
            "torch_channel": parsed.get("SOLARPV_TORCH_CHANNEL", torch_channel),
            "compose_profile": parsed.get("SOLARPV_COMPOSE_PROFILE", compose_profile),
            "token": parsed.get("SOLARPV_API_TOKEN", ""),
        }

    @router.post("/api/v1/system/docker-host/preflight")
    def run_docker_host_preflight() -> dict[str, Any]:
        """Run deployment_preflight.py against the current .env configuration."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Hosting preflight is only available in local desktop mode.")
        import subprocess
        script = repo_root / "deployment_preflight.py"
        if not script.is_file():
            raise HTTPException(status_code=404, detail="deployment_preflight.py not found.")
        _, parsed = _ensure_hosted_docker_env()
        env = os.environ.copy()
        env.update(parsed)
        env["SOLARPV_DEPLOY_MODE"] = "hosted"
        env.setdefault("SOLARPV_DATA_ROOT", str(app_home))
        proc = subprocess.run([sys.executable, str(script)], cwd=str(repo_root), env=env, capture_output=True, text=True, timeout=30)
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return {"ok": proc.returncode == 0, "exit_code": proc.returncode, "output": output.strip() or "(no output)"}

    @router.get("/api/v1/system/docker-host/logs")
    def get_docker_host_logs(tail: int = 120) -> dict[str, Any]:
        """Return recent logs from the hosted Docker container."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Docker logs are only available in local desktop mode.")
        import shutil
        import subprocess
        docker_bin = shutil.which("docker")
        if not docker_bin:
            raise HTTPException(status_code=503, detail="Docker CLI was not found on PATH.")
        safe_tail = max(10, min(500, int(tail)))
        proc = subprocess.run(
            [docker_bin, "compose", "logs", "--tail", str(safe_tail), "--no-color"],
            cwd=str(repo_root), capture_output=True, text=True, timeout=15,
        )
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return {"ok": proc.returncode == 0, "logs": output.strip() or "(no container logs yet)"}

    @router.post("/api/v1/system/docker-host/start")
    def start_docker_host() -> dict[str, Any]:
        """Auto-generate .env if needed and start the local Docker hosted container."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Docker host launcher is only available in local desktop mode.")
        import shutil
        import subprocess
        import threading
        docker_bin = shutil.which("docker")
        if not docker_bin:
            raise HTTPException(status_code=503, detail="Docker Desktop / CLI was not found on PATH.")
        if docker_op_state["busy"]:
            return {"ok": True, "started": False, "message": "Docker startup already in progress.", **docker_op_state}
        _, parsed = _ensure_hosted_docker_env()
        info = subprocess.run([docker_bin, "info"], cwd=str(repo_root), capture_output=True, text=True, timeout=8)
        need_engine_start = info.returncode != 0
        desktop_exe: Path | None = None
        if need_engine_start:
            if os.name == "nt":
                for cand in (
                    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "Docker Desktop.exe",
                    Path(os.environ.get("LocalAppData", "")) / "Docker" / "Docker Desktop.exe",
                ):
                    if cand.is_file():
                        desktop_exe = cand
                        break
            if desktop_exe is None:
                raise HTTPException(status_code=503, detail="Docker Desktop engine is not running and Docker Desktop.exe was not found. Open Docker Desktop first, then click Start Hosted Docker.")

        docker_op_state.update({
            "busy": True,
            "phase": "starting_engine" if need_engine_start else "starting",
            "error": "",
            "message": "Starting Docker Desktop engine…" if need_engine_start else "Building and starting Docker container…",
        })

        def _worker() -> None:
            import time
            try:
                if need_engine_start and desktop_exe is not None:
                    subprocess.Popen([str(desktop_exe)], cwd=str(desktop_exe.parent))
                    ready = False
                    for _ in range(45):
                        time.sleep(2)
                        chk = subprocess.run([docker_bin, "info"], cwd=str(repo_root), capture_output=True, text=True, timeout=6)
                        if chk.returncode == 0:
                            ready = True
                            break
                    if not ready:
                        docker_op_state.update({"busy": False, "phase": "failed", "error": "Docker Desktop did not become ready within 90s.", "message": "Docker Desktop startup timed out."})
                        return
                docker_op_state.update({"phase": "starting", "message": "Building and starting Docker container…"})
                compose_args = _docker_compose_files(parsed)
                proc = subprocess.run(
                    [docker_bin, "compose", *compose_args, "up", "-d", "--build"],
                    cwd=str(repo_root), capture_output=True, text=True, timeout=1800,
                )
                if proc.returncode != 0:
                    err_tail = (proc.stderr or proc.stdout or "docker compose up failed").strip().splitlines()[-4:]
                    docker_op_state.update({"busy": False, "phase": "failed", "error": " | ".join(err_tail), "message": "Docker startup failed."})
                else:
                    docker_op_state.update({"busy": False, "phase": "running", "error": "", "message": "Hosted Docker container is running."})
            except Exception as exc:
                docker_op_state.update({"busy": False, "phase": "failed", "error": str(exc), "message": "Docker startup failed."})

        threading.Thread(target=_worker, name="solarpv-docker-start", daemon=True).start()
        return {
            "ok": True,
            "started": True,
            "url": f"http://127.0.0.1:{parsed.get('PORT') or '8000'}",
            "token": parsed.get("SOLARPV_API_TOKEN", ""),
            **docker_op_state,
        }

    @router.post("/api/v1/system/docker-host/stop")
    def stop_docker_host() -> dict[str, Any]:
        """Stop the local Docker hosted container cleanly."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Docker host launcher is only available in local desktop mode.")
        import shutil
        import subprocess
        docker_bin = shutil.which("docker")
        if not docker_bin:
            raise HTTPException(status_code=503, detail="Docker CLI was not found on PATH.")
        proc = subprocess.run([docker_bin, "compose", "down"], cwd=str(repo_root), capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            raise HTTPException(status_code=500, detail=(proc.stderr or proc.stdout or "docker compose down failed").strip())
        docker_op_state.update({"busy": False, "phase": "stopped", "error": "", "message": "Hosted Docker container stopped."})
        return {"ok": True, "running": False, **docker_op_state}

    setup_op_state: dict[str, Any] = {"busy": False, "active_id": "", "phase": "idle", "message": "", "error": ""}
    SETUP_COMPONENTS: tuple[dict[str, str], ...] = (
        {"id": "training", "name": "Training & PyTorch (YOLO26-OBB)", "script": "Install_Training_Components.bat", "desc": "Installs PyTorch and Ultralytics for local model training and GPU inference."},
        {"id": "onnx_cuda", "name": "ONNX Runtime CUDA", "script": "Install_ONNX_CUDA_Components.bat", "desc": "Installs NVIDIA CUDA execution provider for fast ONNX inference."},
        {"id": "onnx_dml", "name": "ONNX Runtime DirectML", "script": "Install_ONNX_DirectML_Components.bat", "desc": "Installs Windows DirectML GPU provider for AMD/Intel/NVIDIA GPUs."},
        {"id": "mcp", "name": "MCP Server SDK", "script": "Install_MCP_Components.bat", "desc": "Installs the Model Context Protocol SDK for AI host integration."},
        {"id": "localization", "name": "Advanced Localization", "script": "Install_Advanced_Localization_Components.bat", "desc": "Installs geospatial localization and projection dependencies."},
        {"id": "module_vector", "name": "Module Vector Footprints", "script": "Install_Module_Vector_Components.bat", "desc": "Installs vector geometry libraries for PV module footprint mapping."},
    )

    ort_provider_cache: dict[str, Any] = {"ts": 0.0, "providers": None, "error": ""}

    def _get_ort_providers() -> tuple[list[str] | None, str]:
        import importlib.util
        import time
        now = time.monotonic()
        if ort_provider_cache["ts"] > 0 and (now - ort_provider_cache["ts"] < 60.0):
            return ort_provider_cache["providers"], ort_provider_cache["error"]
        if importlib.util.find_spec("onnxruntime") is None:
            ort_provider_cache.update({"ts": now, "providers": None, "error": "onnxruntime not installed"})
            return None, "onnxruntime not installed"
        try:
            import onnxruntime as ort
            provs = list(ort.get_available_providers())
            ort_provider_cache.update({"ts": now, "providers": provs, "error": ""})
            return provs, ""
        except Exception as exc:
            ort_provider_cache.update({"ts": now, "providers": None, "error": str(exc)})
            return None, str(exc)

    def _component_installed(comp_id: str) -> tuple[bool, str]:
        import importlib.util
        if comp_id == "training":
            has_torch = importlib.util.find_spec("torch") is not None
            has_yolo = importlib.util.find_spec("ultralytics") is not None
            return (has_torch and has_yolo), ("Installed" if (has_torch and has_yolo) else "Missing torch/ultralytics")
        if comp_id == "onnx_cuda":
            provs, err = _get_ort_providers()
            if provs is None:
                return False, err
            ok = "CUDAExecutionProvider" in provs
            return ok, ("CUDAExecutionProvider ready" if ok else f"Providers: {', '.join(provs)}")
        if comp_id == "onnx_dml":
            provs, err = _get_ort_providers()
            if provs is None:
                return False, err
            ok = "DmlExecutionProvider" in provs
            return ok, ("DmlExecutionProvider ready" if ok else f"Providers: {', '.join(provs)}")
        if comp_id == "mcp":
            ok = importlib.util.find_spec("mcp") is not None
            return ok, ("Installed" if ok else "Not installed")
        if comp_id == "localization":
            ok = importlib.util.find_spec("rasterio") is not None and importlib.util.find_spec("pyproj") is not None
            return ok, ("Installed" if ok else "Missing rasterio/pyproj")
        if comp_id == "module_vector":
            ok = importlib.util.find_spec("shapely") is not None
            return ok, ("Installed" if ok else "Missing shapely")
        return False, "Unknown"

    @router.get("/api/v1/system/setup/components")
    def list_setup_components() -> dict[str, Any]:
        """Return install status and one-click installer availability for all optional components."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Component installers are only available in local desktop mode.")
        items = []
        for comp in SETUP_COMPONENTS:
            script_path = repo_root / comp["script"]
            installed, detail = _component_installed(comp["id"])
            items.append({
                "id": comp["id"],
                "name": comp["name"],
                "description": comp["desc"],
                "script": comp["script"],
                "script_available": os.name == "nt" and script_path.is_file(),
                "installed": installed,
                "detail": detail,
            })
        return {"components": items, **setup_op_state}

    @router.post("/api/v1/system/setup/components/{component_id}/install")
    def install_setup_component(component_id: str) -> dict[str, Any]:
        """Run an allowlisted component installer script in the background from the UI."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Component installers are only available in local desktop mode.")
        import subprocess
        import threading
        comp = next((c for c in SETUP_COMPONENTS if c["id"] == component_id), None)
        if comp is None:
            raise HTTPException(status_code=404, detail=f"Unknown component: {component_id}")
        if os.name != "nt":
            raise HTTPException(status_code=400, detail="Batch component installers are only supported on Windows.")
        script_path = repo_root / comp["script"]
        if not script_path.is_file():
            raise HTTPException(status_code=404, detail=f"Installer script not found: {comp['script']}")
        if setup_op_state["busy"]:
            return {"ok": True, "started": False, "message": "Another component installation is already running.", **setup_op_state}

        setup_op_state.update({
            "busy": True, "active_id": component_id, "phase": "installing",
            "message": f"Running {comp['script']}…", "error": "",
        })

        def _worker() -> None:
            try:
                proc = subprocess.run(
                    ["cmd.exe", "/c", str(script_path)],
                    cwd=str(repo_root), stdin=subprocess.DEVNULL,
                    capture_output=True, text=True, timeout=1800,
                )
                if proc.returncode != 0:
                    tail = (proc.stderr or proc.stdout or f"{comp['script']} failed").strip().splitlines()[-4:]
                    setup_op_state.update({
                        "busy": False, "phase": "failed",
                        "message": f"{comp['name']} installer failed.", "error": " | ".join(tail),
                    })
                else:
                    ort_provider_cache["ts"] = 0.0
                    setup_op_state.update({
                        "busy": False, "phase": "completed",
                        "message": f"{comp['name']} finished installing.", "error": "",
                    })
            except Exception as exc:
                setup_op_state.update({
                    "busy": False, "phase": "failed",
                    "message": f"{comp['name']} installer failed.", "error": str(exc),
                })

        threading.Thread(target=_worker, name=f"solarpv-setup-{component_id}", daemon=True).start()
        return {"ok": True, "started": True, **setup_op_state}

    @router.post("/api/v1/system/docker-host/rotate-token")
    def rotate_docker_host_token() -> dict[str, Any]:
        """Generate and save a fresh 48-char SOLARPV_API_TOKEN in .env."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Token rotation is only available in local desktop mode.")
        import secrets
        new_token = secrets.token_hex(24)
        _write_env_updates({"SOLARPV_API_TOKEN": new_token})
        return {"ok": True, "token": new_token, "message": "Generated a new SOLARPV_API_TOKEN. Restart Hosted Docker to apply it to running containers."}

    @router.post("/api/v1/system/docker-host/tunnel/install")
    def install_docker_tunnel_cli() -> dict[str, Any]:
        """Download cloudflared into app_home/bin in the background for one-click Quick Tunnels."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="cloudflared installation is only available in local desktop mode.")
        if _find_cloudflared():
            return {"ok": True, "installed": True, "message": "cloudflared is already available."}
        if tunnel_state["installing"]:
            return {"ok": True, "installing": True, "message": "cloudflared download is already in progress."}
        if os.name != "nt":
            raise HTTPException(status_code=400, detail="One-click cloudflared download is currently supported on Windows; install cloudflared via your package manager.")
        import threading
        import urllib.request
        tunnel_state.update({"installing": True, "error": ""})

        def _dl() -> None:
            dest_dir = app_home / "bin"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / "cloudflared.exe"
            tmp_dest = dest_dir / "cloudflared.exe.tmp"
            url_bin = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
            try:
                urllib.request.urlretrieve(url_bin, str(tmp_dest))
                os.replace(tmp_dest, dest)
                tunnel_state.update({"installing": False, "error": ""})
            except Exception as exc:
                try:
                    tmp_dest.unlink(missing_ok=True)
                except OSError:
                    pass
                tunnel_state.update({"installing": False, "error": f"cloudflared download failed: {exc}"})

        threading.Thread(target=_dl, name="solarpv-cloudflared-dl", daemon=True).start()
        return {"ok": True, "installing": True, "message": "Downloading cloudflared.exe in background…"}

    @router.post("/api/v1/system/docker-host/tunnel/start")
    def start_docker_tunnel() -> dict[str, Any]:
        """Start a Cloudflare Quick Tunnel pointing at the local hosted port and allowlist its hostname."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Quick tunnel is only available in local desktop mode.")
        import re
        import subprocess
        import threading
        import urllib.parse
        cf_bin = _find_cloudflared()
        if not cf_bin:
            raise HTTPException(status_code=503, detail="cloudflared CLI was not found. Click Install cloudflared first.")
        if tunnel_state["proc"] is not None and tunnel_state["proc"].poll() is None and tunnel_state["url"]:
            return {"ok": True, "active": True, "url": tunnel_state["url"]}
        _, parsed = _ensure_hosted_docker_env()
        port = parsed.get("PORT") or "8000"
        proc = subprocess.Popen(
            [cf_bin, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
            cwd=str(repo_root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        tunnel_state.update({"active": True, "url": "", "error": "", "proc": proc})

        def _reader() -> None:
            pattern = re.compile(r"https://[a-zA-Z0-9.-]+\.trycloudflare\.com")
            if proc.stdout is None:
                return
            for line in proc.stdout:
                m = pattern.search(line)
                if m:
                    public_url = m.group(0)
                    tunnel_state["url"] = public_url
                    host = urllib.parse.urlsplit(public_url).hostname or ""
                    if host:
                        cur = _parse_env_file(repo_root / ".env").get("SOLARPV_ALLOWED_HOSTS", "localhost,127.0.0.1")
                        hosts = [h.strip() for h in cur.split(",") if h.strip()]
                        if host not in hosts:
                            hosts.append(host)
                            _write_env_updates({"SOLARPV_ALLOWED_HOSTS": ",".join(hosts)})
                if proc.poll() is not None:
                    break
            if proc.poll() is not None and not tunnel_state["url"]:
                tunnel_state.update({"active": False, "error": "cloudflared exited before producing a tunnel URL."})

        threading.Thread(target=_reader, name="solarpv-cloudflared", daemon=True).start()
        return {"ok": True, "active": True, "url": tunnel_state["url"], "message": "Starting Cloudflare Quick Tunnel…"}

    @router.post("/api/v1/system/docker-host/tunnel/stop")
    def stop_docker_tunnel() -> dict[str, Any]:
        """Stop the active Cloudflare Quick Tunnel."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Quick tunnel is only available in local desktop mode.")
        proc = tunnel_state.get("proc")
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
        tunnel_state.update({"active": False, "url": "", "error": "", "proc": None})
        return {"ok": True, "active": False}

    @router.get("/api/v1/system/worker-logs")
    def get_worker_logs(kind: str = "train", tail: int = 120) -> dict[str, Any]:
        """Return the tail of the newest training or inference worker log file."""
        safe_tail = max(10, min(500, int(tail)))
        log_root = app_home / "logs"
        search_dir = (log_root / "inference_workers") if kind == "detect" and (log_root / "inference_workers").is_dir() else log_root
        if not search_dir.is_dir():
            return {"ok": True, "log_file": "", "content": "(no log directory created yet)"}
        candidates = sorted(
            [p for p in search_dir.glob("*.log") if p.is_file()],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if not candidates and search_dir != log_root and log_root.is_dir():
            candidates = sorted(
                [p for p in log_root.glob("*.log") if p.is_file()],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        if not candidates:
            return {"ok": True, "log_file": "", "content": "(no worker log files found yet)"}
        newest = candidates[0]
        lines = newest.read_text(encoding="utf-8", errors="replace").splitlines()
        return {"ok": True, "log_file": newest.name, "content": "\n".join(lines[-safe_tail:]) or "(log file is empty)"}

    @router.post("/api/v1/system/onnx-parity")
    def run_onnx_parity_check() -> dict[str, Any]:
        """Run onnx_provider_parity.py to verify CPU vs GPU ONNX numerical parity."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="ONNX parity check is only available in local desktop mode.")
        import subprocess
        script = repo_root / "onnx_provider_parity.py"
        if not script.is_file():
            raise HTTPException(status_code=404, detail="onnx_provider_parity.py not found.")
        proc = subprocess.run([sys.executable, str(script)], cwd=str(repo_root), capture_output=True, text=True, timeout=60)
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return {"ok": proc.returncode == 0, "exit_code": proc.returncode, "output": output.strip() or "(no output)"}

    @router.get("/api/v1/system/app-update/check")
    def check_app_updates() -> dict[str, Any]:
        """Check whether the local git installation is behind origin/main."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="App updater is only available in local desktop mode.")
        import shutil
        import subprocess
        git_bin = shutil.which("git")
        if not git_bin or not (repo_root / ".git").exists():
            return {"git_available": False, "update_available": False, "detail": "Not a git checkout (or git not on PATH)."}
        subprocess.run([git_bin, "fetch", "--quiet", "origin", "main"], cwd=str(repo_root), capture_output=True, text=True, timeout=15)
        cur = subprocess.run([git_bin, "rev-parse", "--short", "HEAD"], cwd=str(repo_root), capture_output=True, text=True, timeout=5)
        rem = subprocess.run([git_bin, "rev-parse", "--short", "origin/main"], cwd=str(repo_root), capture_output=True, text=True, timeout=5)
        cnt = subprocess.run([git_bin, "rev-list", "--count", "HEAD..origin/main"], cwd=str(repo_root), capture_output=True, text=True, timeout=5)
        dirty = subprocess.run([git_bin, "status", "--porcelain"], cwd=str(repo_root), capture_output=True, text=True, timeout=5)
        behind = int(cnt.stdout.strip() or "0") if cnt.returncode == 0 else 0
        return {
            "git_available": True,
            "current_commit": cur.stdout.strip(),
            "remote_commit": rem.stdout.strip(),
            "behind_count": behind,
            "update_available": behind > 0,
            "dirty": bool(dirty.stdout.strip()),
        }

    @router.post("/api/v1/system/app-update/apply")
    def apply_app_updates() -> dict[str, Any]:
        """Fast-forward pull origin/main when working tree is clean."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="App updater is only available in local desktop mode.")
        import shutil
        import subprocess
        git_bin = shutil.which("git")
        if not git_bin or not (repo_root / ".git").exists():
            raise HTTPException(status_code=400, detail="Not a git checkout (or git not on PATH).")
        dirty = subprocess.run([git_bin, "status", "--porcelain"], cwd=str(repo_root), capture_output=True, text=True, timeout=5)
        if dirty.stdout.strip():
            raise HTTPException(status_code=409, detail="Local files have uncommitted modifications; commit or stash them before auto-updating.")
        proc = subprocess.run([git_bin, "pull", "--ff-only", "origin", "main"], cwd=str(repo_root), capture_output=True, text=True, timeout=45)
        if proc.returncode != 0:
            raise HTTPException(status_code=500, detail=(proc.stderr or proc.stdout or "git pull failed").strip())
        return {"ok": True, "output": (proc.stdout or "Updated.").strip(), "restart_recommended": True}

    @router.post("/api/v1/system/docker-host/cloud-storage")
    def save_cloud_storage_env(payload: dict[str, Any]) -> dict[str, Any]:
        """Save S3/GCS object-storage credentials into .env for hosted orthomosaic staging."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Cloud storage configuration is only available in local desktop mode.")
        updates: dict[str, str] = {}
        for payload_key, env_key in (
            ("aws_access_key_id", "AWS_ACCESS_KEY_ID"),
            ("aws_secret_access_key", "AWS_SECRET_ACCESS_KEY"),
            ("aws_region", "AWS_DEFAULT_REGION"),
            ("s3_endpoint_url", "S3_ENDPOINT_URL"),
            ("gcs_credentials_path", "GOOGLE_APPLICATION_CREDENTIALS"),
        ):
            val = str(payload.get(payload_key, "") or "").strip()
            if val:
                updates[env_key] = val
        if not updates:
            raise HTTPException(status_code=422, detail="Provide at least one cloud storage setting to save.")
        parsed = _write_env_updates(updates)
        return {
            "ok": True,
            "cloud_storage_configured": bool(parsed.get("AWS_ACCESS_KEY_ID") or parsed.get("GOOGLE_APPLICATION_CREDENTIALS")),
            "aws_region": parsed.get("AWS_DEFAULT_REGION", ""),
            "s3_endpoint_url": parsed.get("S3_ENDPOINT_URL", ""),
        }

    @router.post("/api/v1/system/startup")
    def toggle_windows_startup(payload: dict[str, Any]) -> dict[str, Any]:
        """Enable or disable launching SolarPV automatically on Windows login."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Startup toggle is only available in local desktop mode.")
        if os.name != "nt" or not os.environ.get("APPDATA"):
            raise HTTPException(status_code=400, detail="Windows startup shortcut is only supported on Windows.")
        startup_dir = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup_cmd = startup_dir / "SolarPV_Thermography.cmd"
        enable = bool(payload.get("enabled", False))
        if enable:
            startup_dir.mkdir(parents=True, exist_ok=True)
            launcher = repo_root / "Launch_Solar_PV_Thermography_Detection_App.bat"
            if getattr(sys, "frozen", False):
                target_cmd = f'@echo off\r\nstart "" "{sys.executable}"\r\n'
            elif launcher.is_file():
                target_cmd = f'@echo off\r\ncd /d "{repo_root}"\r\ncall "{launcher}"\r\n'
            else:
                target_cmd = f'@echo off\r\ncd /d "{repo_root}"\r\n"{sys.executable}" run_api.py\r\n'
            startup_cmd.write_text(target_cmd, encoding="utf-8")
        else:
            startup_cmd.unlink(missing_ok=True)
        return {"ok": True, "enabled": startup_cmd.is_file()}

    return router
