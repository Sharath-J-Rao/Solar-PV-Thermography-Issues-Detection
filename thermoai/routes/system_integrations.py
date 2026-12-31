"""System provider and external integration status endpoints."""
import logging
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from ..filesystem import PathBoundaryError, is_link_or_reparse_point, is_real_directory, is_regular_nonsymlink_file, open_regular_file_verified, reject_linked_path_components
from ..settings import SettingsStore
from ..store import SQLiteStore, process_identity_for_pid
from ..ui_state import UIStateStore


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

        from ..ai_provider import configured_providers, configured_vlm_only_providers
        ai_providers = configured_providers()
        ai_configured = bool(ai_providers)
        vlm_providers = configured_vlm_only_providers()
        vlm_configured = bool(vlm_providers)
        try:
            ai_max_rpm = max(0, min(600, int(os.environ.get("SOLARPV_AI_MAX_RPM", "0") or 0)))
        except (TypeError, ValueError):
            ai_max_rpm = 0
        default_project = store.ensure_default_project()
        result: dict[str, Any] = {
            "ai_chat": {"configured": ai_configured,
                        "model": ai_providers[0].model if ai_configured else None,
                        "providers": [item.name for item in ai_providers],
                        "max_rpm": ai_max_rpm,
                        "default_project_id": default_project["id"]},
            "vlm_review": {"configured": vlm_configured,
                           "separate_from_copilot": True,
                           "provider": vlm_providers[0].name if vlm_configured else None,
                           "model": vlm_providers[0].model if vlm_configured else None,
                           "base_url": vlm_providers[0].base_url if vlm_configured else None,
                           "sft_packages_dir": str((app_home / "vlm_sft_packages" / default_project["id"]).resolve(strict=False)),
                           "pattern_memory_db": str((app_home / "vlm_review_proposals.sqlite3").resolve(strict=False)),
                           "rag_rules_file": str((app_home / "vlm_rag" / f"{default_project['id']}_rules.json").resolve(strict=False))},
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

    def _normalize_mcp_auto_approve_mode(raw: Any) -> str:
        val = str(raw or "off").strip().casefold()
        return val if val in {"off", "scoped", "full"} else "off"

    def _read_saved_mcp_policy() -> dict[str, Any]:
        ai_sec = (settings.get().get("AI_COPILOT") or {}) if settings is not None else {}
        saved_mode = _normalize_mcp_auto_approve_mode(ai_sec.get("McpAutoApproveMode"))
        if saved_mode == "off" and bool(ai_sec.get("McpUnattendedLocalAutoApprove", False)):
            saved_mode = "scoped"
        allow_remote = bool(ai_sec.get("McpAllowRemoteAutoApprove", False))
        return {
            "auto_approve_mode": saved_mode,
            "allow_remote": allow_remote,
            "unattended_local": bool(saved_mode != "off" or ai_sec.get("McpUnattendedLocalAutoApprove", False)),
            "locked": saved_mode != "off",
        }

    def _build_mcp_env(mcp_api_url: str, auto_approve_mode: str, *, allow_remote: bool = False) -> dict[str, str]:
        env_map: dict[str, str] = {
            "DRONETHERMO_DATA": str(app_home),
            "SOLARPV_MCP_API_URL": mcp_api_url,
        }
        mode = _normalize_mcp_auto_approve_mode(auto_approve_mode)
        is_local = any(h in mcp_api_url for h in ("127.0.0.1", "localhost", "[::1]"))
        if (is_local or allow_remote) and mode == "scoped":
            env_map["SOLARPV_MCP_AUTO_APPROVE_TOOLS"] = "scoped"
        elif (is_local or allow_remote) and mode == "full":
            env_map["SOLARPV_MCP_AUTO_APPROVE"] = "1"
        if allow_remote and mode != "off":
            env_map["SOLARPV_MCP_ALLOW_REMOTE_AUTO_APPROVE"] = "1"
        return env_map

    def _build_codex_toml_block(command_exe: str, args_list: list[str], env_map: dict[str, str]) -> str:
        def _tstr(val: str) -> str:
            return json.dumps(str(val))
        args_toml = ", ".join(_tstr(a) for a in args_list)
        env_lines = "\n".join(f"{k} = {_tstr(v)}" for k, v in env_map.items())
        return (
            "[mcp_servers.solarpv]\n"
            f"command = {_tstr(command_exe)}\n"
            f"args = [{args_toml}]\n"
            "\n[mcp_servers.solarpv.env]\n"
            f"{env_lines}\n"
        )

    def _upsert_codex_toml(existing_text: str, block_text: str) -> str:
        out_lines: list[str] = []
        skip = False
        for ln in (existing_text or "").splitlines():
            s = ln.strip()
            if s.startswith("[") and s.endswith("]"):
                sec = s[1:-1].strip()
                skip = sec in {"mcp_servers.solarpv", "mcp_servers.solarpv.env"}
            if not skip:
                out_lines.append(ln)
        prefix = "\n".join(out_lines).rstrip()
        return (prefix + "\n\n" + block_text) if prefix else block_text

    @router.post("/api/v1/system/mcp/policy")
    def save_mcp_approval_policy(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Persist and lock MCP auto-approve mode ('off'|'scoped'|'full') and remote-system opt-in on the server."""
        doc = payload if isinstance(payload, dict) else {}
        mode = _normalize_mcp_auto_approve_mode(doc.get("auto_approve_mode"))
        allow_remote = bool(doc.get("allow_remote", False))
        settings.update({
            "AI_COPILOT": {
                "McpAutoApproveMode": mode,
                "McpUnattendedLocalAutoApprove": bool(mode != "off"),
                "McpAllowRemoteAutoApprove": allow_remote,
            }
        })
        saved = _read_saved_mcp_policy()
        return {
            "ok": True,
            "saved_policy": saved,
            "message": (
                f"Locked MCP policy on server: {saved['auto_approve_mode']}"
                + (" (local + remote systems enabled)" if saved["allow_remote"] and saved["auto_approve_mode"] != "off" else " (local loopback only)")
                + "."
            ),
        }

    @router.get("/api/v1/system/mcp/status")
    def mcp_connection_status(request: Request, auto_approve_mode: str | None = None) -> dict[str, Any]:
        """Report live MCP server status, saved server approval policy, install command, and host client JSON."""
        import importlib.util
        from ..bundle_paths import is_frozen_exe

        saved_pol = _read_saved_mcp_policy()
        eff_mode = _normalize_mcp_auto_approve_mode(auto_approve_mode) if auto_approve_mode is not None else saved_pol["auto_approve_mode"]
        if deploy_mode != "desktop":
            raw_h_base = str(getattr(request, "base_url", "") or "").rstrip("/") or "http://127.0.0.1:8000"
            msg_h = "Remote/hosted MCP ready via Streamable HTTP (/mcp) or saved server auto-approve policy."
            return {
                "available": True,
                "sdk_installed": importlib.util.find_spec("mcp") is not None,
                "connected": False,
                "active_sessions": 0,
                "saved_policy": saved_pol,
                "client_config": {
                    "mcpServers": {
                        "solarpv": {
                            "command": sys.executable,
                            "args": ["-m", "thermoai.mcp_server"],
                            "env": _build_mcp_env(raw_h_base, eff_mode, allow_remote=saved_pol["allow_remote"]),
                        }
                    }
                },
                "message": msg_h,
                "detail": msg_h,
            }
        try:
            sdk_installed = importlib.util.find_spec("mcp") is not None
        except (ImportError, ValueError):
            sdk_installed = False
        raw_base = str(getattr(request, "base_url", "") or "").rstrip("/")
        mcp_api_url = raw_base if any(h in raw_base for h in ("127.0.0.1", "localhost", "[::1]", "https://")) else "http://127.0.0.1:8765"
        package_root = Path(__file__).resolve().parents[2]
        mcp_installer = package_root / "Install_MCP_Components.bat"
        pip_cache_dir = app_home / "cache" / "pip"
        install_command = (
            f'cmd.exe /c ""{mcp_installer}""'
            if os.name == "nt" and mcp_installer.is_file()
            else f'"{sys.executable}" -m pip install -e "{package_root}[mcp]" --cache-dir "{pip_cache_dir}"'
        )
        norm_auto_mode = eff_mode
        client_config = {
            "mcpServers": {
                "solarpv": {
                    "command": sys.executable,
                    "args": ["--internal-mcp-server"] if is_frozen_exe() else ["-m", "thermoai.mcp_server"],
                    "env": _build_mcp_env(mcp_api_url, norm_auto_mode, allow_remote=saved_pol["allow_remote"]),
                }
            }
        }
        session_dir = app_home / "mcp_sessions"
        sessions: list[dict[str, str]] = []
        if session_dir.exists():
            try:
                reject_linked_path_components(app_home, session_dir, label="MCP session directory")
                if not is_real_directory(session_dir):
                    raise PathBoundaryError("MCP session directory is not a real directory.")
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
                        logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/system_integrations.py:266", exc_info=True)
                        continue
            except (OSError, PathBoundaryError) as exc:
                raise HTTPException(status_code=503, detail=f"MCP session status is unavailable: {exc}") from exc
        msg = (
            "MCP server process detected; protocol connection is managed by the external host."
            if sessions
            else ("MCP SDK installed; no active external MCP host session detected yet."
                  if sdk_installed else "MCP Python SDK is not installed yet. Run Install_MCP_Components.bat below.")
        )
        return {
            "available": True,
            "sdk_installed": sdk_installed,
            "connected": bool(sessions),
            "active_sessions": len(sessions),
            "started_at": max((item["started_at"] for item in sessions), default=None),
            "message": msg,
            "detail": msg,
            "install_command": install_command,
            "auto_approve_mode": norm_auto_mode,
            "client_config": client_config,
            "saved_policy": saved_pol,
            "remote_http_config": {
                "streamable_http_command": f'"{sys.executable}" -m thermoai.mcp_server --transport streamable-http --host 127.0.0.1 --port 8766 --stateless-http',
                "chatgpt_developer_mode_url": "https://<your-https-tunnel-domain>/mcp",
                "antigravity_remote_config": {
                    "mcpServers": {
                        "solarpv": {
                            "serverUrl": "https://<your-https-tunnel-domain>/mcp",
                        }
                    }
                },
            },
            "codex_toml_config": _build_codex_toml_block(
                sys.executable,
                ["--internal-mcp-server"] if is_frozen_exe() else ["-m", "thermoai.mcp_server"],
                _build_mcp_env(mcp_api_url, norm_auto_mode, allow_remote=saved_pol["allow_remote"]),
            ),
        }

    @router.get("/api/v1/system/email")
    def email_status() -> dict[str, Any]:
        from ..email_delivery import auto_enabled, configured, enabled, failure_notifications_enabled, gmail_oauth_configured, history, provider
        is_enabled = enabled(app_home)
        return {
            "enabled": is_enabled,
            "provider": provider(app_home),
            "configured": configured(app_home),
            "gmail_oauth_configured": gmail_oauth_configured(app_home),
            "failure_notifications": failure_notifications_enabled(app_home),
            "automatic": auto_enabled(app_home),
            "deliveries": history(app_home) if is_enabled else [],
        }

    @router.get("/api/v1/system/email/config")
    def get_email_config() -> dict[str, Any]:
        from ..email_delivery import auto_enabled, configured, enabled, failure_notifications_enabled, gmail_oauth_configured, load_email_config, provider
        stored = load_email_config(app_home)
        return {
            "enabled": enabled(app_home),
            "automatic": auto_enabled(app_home),
            "failure_notifications": failure_notifications_enabled(app_home),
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
        from ..email_delivery import auto_enabled, configured, enabled, failure_notifications_enabled, gmail_oauth_configured, provider, save_email_config
        from ..secret_store import SecretStoreError

        field_map = {
            "enabled": "SOLARPV_EMAIL_ENABLED",
            "automatic": "SOLARPV_EMAIL_AUTO",
            "failure_notifications": "SOLARPV_EMAIL_FAILURE",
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
            if key in {"enabled", "automatic", "failure_notifications"}:
                updates[env_key] = "1" if bool(val) and str(val) not in {"0", "false", "False"} else "0"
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
            "automatic": auto_enabled(app_home),
            "failure_notifications": failure_notifications_enabled(app_home),
            "provider": provider(app_home),
            "configured": configured(app_home),
            "gmail_oauth_configured": gmail_oauth_configured(app_home),
        }

    gmail_oauth_states: dict[str, tuple[float, str]] = {}

    def _default_gmail_redirect_uri(request: Request) -> str:
        base = str(request.base_url).rstrip("/")
        return f"{base}/api/v1/system/email/gmail/callback"

    @router.post("/api/v1/system/email/gmail/auth-url")
    def gmail_oauth_auth_url(request: Request, payload: dict[str, Any]) -> dict[str, str]:
        import time
        import uuid
        from ..email_delivery import build_gmail_oauth_authorize_url, load_email_config

        now = time.monotonic()
        for stale_key, state_meta in list(gmail_oauth_states.items()):
            if state_meta[0] <= now:
                gmail_oauth_states.pop(stale_key, None)
        stored = load_email_config(app_home)
        client_id = str(payload.get("client_id") or stored.get("SOLARPV_GMAIL_CLIENT_ID") or os.getenv("SOLARPV_GMAIL_CLIENT_ID", "")).strip()
        redirect_uri = str(payload.get("redirect_uri") or _default_gmail_redirect_uri(request)).strip()
        state = str(payload.get("state") or uuid.uuid4().hex).strip()
        try:
            url = build_gmail_oauth_authorize_url(client_id, redirect_uri, state)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        gmail_oauth_states[state] = (now + 900.0, redirect_uri)
        return {"authorize_url": url, "state": state, "redirect_uri": redirect_uri}

    @router.get("/api/v1/system/email/gmail/callback", response_class=HTMLResponse)
    def gmail_oauth_callback(request: Request, code: str = "", state: str = "", error: str = "") -> HTMLResponse:
        import html
        import time
        from ..email_delivery import exchange_gmail_oauth_code, load_email_config

        now = time.monotonic()
        state_entry = gmail_oauth_states.pop(state, None) if state else None
        state_valid = bool(state_entry and state_entry[0] > now)
        if deploy_mode == "hosted" and not state_valid:
            return HTMLResponse(
                content=(
                    "<!doctype html><html><head><meta charset='utf-8'><title>SolarPV Gmail OAuth2</title></head>"
                    "<body style='font-family:system-ui,sans-serif;background:#0b1120;color:#e2e8f0;padding:32px'>"
                    "<h2>Invalid or Expired OAuth2 State</h2>"
                    "<p>Generate a fresh Gmail Consent URL from Settings &rarr; Email Delivery and try again.</p>"
                    "</body></html>"
                ),
                status_code=400,
            )
        redirect_uri = state_entry[1] if state_entry else _default_gmail_redirect_uri(request)
        exchanged = False
        status_title = "Gmail OAuth2 Authorization Received"
        status_detail = "Copy the authorization code below or return to the SolarPV Settings tab."
        if error:
            status_title = "Gmail Consent Declined or Failed"
            status_detail = f"Google returned error: {error}"
        elif not code:
            status_title = "Missing Authorization Code"
            status_detail = "No code query parameter was supplied in the callback URL."
        elif state_valid:
            stored = load_email_config(app_home)
            cid = str(stored.get("SOLARPV_GMAIL_CLIENT_ID") or os.getenv("SOLARPV_GMAIL_CLIENT_ID", "")).strip()
            csec = str(stored.get("SOLARPV_GMAIL_CLIENT_SECRET") or os.getenv("SOLARPV_GMAIL_CLIENT_SECRET", "")).strip()
            if cid and csec:
                try:
                    exchange_gmail_oauth_code(
                        app_home, client_id=cid, client_secret=csec, code=code, redirect_uri=redirect_uri
                    )
                    exchanged = True
                    status_title = "Gmail OAuth2 Connected Successfully"
                    status_detail = "Your encrypted refresh token has been stored. You may close this browser tab."
                except Exception as exc:
                    status_detail = f"Save your Client Secret in Settings and click Exchange Code ({type(exc).__name__})."
        safe_title = html.escape(status_title)
        safe_detail = html.escape(status_detail)
        safe_code = html.escape(code)
        code_json = json.dumps(code)
        exchanged_json = "true" if exchanged else "false"
        code_box = (
            f'<div style="margin:14px 0"><input id="oauthCode" readonly value="{safe_code}" '
            'style="width:100%;padding:8px;font-family:monospace;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:6px">'
            '<button onclick="navigator.clipboard.writeText(document.getElementById(\'oauthCode\').value)" '
            'style="margin-top:8px;padding:6px 12px;cursor:pointer">Copy Authorization Code</button></div>'
            if code and not exchanged else ""
        )
        page = (
            "<!doctype html><html><head><meta charset='utf-8'><title>SolarPV Gmail OAuth2</title></head>"
            "<body style='font-family:system-ui,sans-serif;background:#0b1120;color:#e2e8f0;padding:32px;max-width:560px;margin:40px auto'>"
            f"<h2 style='margin-top:0'>{safe_title}</h2><p>{safe_detail}</p>{code_box}"
            "<script>(function(){try{if(window.opener){window.opener.postMessage("
            f"{{type:'solarpv-gmail-oauth',code:{code_json},exchanged:{exchanged_json}}}"
            ",window.location.origin);}}catch(e){}})();</script></body></html>"
        )
        return HTMLResponse(content=page, status_code=200)

    @router.post("/api/v1/system/email/gmail/exchange")
    def gmail_oauth_exchange(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
        from ..email_delivery import exchange_gmail_oauth_code, load_email_config
        from ..secret_store import SecretStoreError

        stored = load_email_config(app_home)
        client_id = str(payload.get("client_id") or stored.get("SOLARPV_GMAIL_CLIENT_ID") or os.getenv("SOLARPV_GMAIL_CLIENT_ID", "")).strip()
        client_secret = str(payload.get("client_secret") or stored.get("SOLARPV_GMAIL_CLIENT_SECRET") or os.getenv("SOLARPV_GMAIL_CLIENT_SECRET", "")).strip()
        code = str(payload.get("code") or "").strip()
        redirect_uri = str(payload.get("redirect_uri") or _default_gmail_redirect_uri(request)).strip()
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
            key = enqueue(
                app_home,
                job_id,
                job.get("result") or {},
                manual=True,
                project_id=str(job.get("project_id") or ""),
                store=store,
                run_id=str(job.get("run_id") or ""),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"delivery_id": key, "status": "queued"}

    @router.post("/api/v1/system/email/retry/{delivery_id}")
    def retry_email(delivery_id: str) -> dict[str, Any]:
        from ..email_delivery import enabled, retry
        if not enabled(app_home) or not retry(app_home, delivery_id):
            raise HTTPException(409, "Delivery cannot be retried.")
        return {"status": "queued"}

    def _safe_dir_usage(root_dir: Path, *, max_entries: int = 120000) -> dict[str, Any]:
        """Measure non-symlink byte size and file count inside an application-owned directory."""
        total_bytes = 0
        file_count = 0
        truncated = False
        if not root_dir.exists() or is_link_or_reparse_point(root_dir) or not is_real_directory(root_dir):
            return {"path": str(root_dir), "exists": False, "bytes": 0, "files": 0, "truncated": False}
        stack = [root_dir]
        scanned = 0
        while stack:
            cur = stack.pop()
            try:
                with os.scandir(cur) as it:
                    for entry in it:
                        scanned += 1
                        if scanned > max_entries:
                            truncated = True
                            stack.clear()
                            break
                        try:
                            if entry.is_symlink():
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                p_ent = Path(entry.path)
                                if not is_link_or_reparse_point(p_ent):
                                    stack.append(p_ent)
                            elif entry.is_file(follow_symlinks=False):
                                total_bytes += int(entry.stat(follow_symlinks=False).st_size)
                                file_count += 1
                        except OSError:
                            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/system_integrations.py:581", exc_info=True)
                            continue
            except OSError:
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/system_integrations.py:583", exc_info=True)
                continue
        return {
            "path": str(root_dir),
            "exists": True,
            "bytes": total_bytes,
            "files": file_count,
            "truncated": truncated,
        }

    def _safe_sqlite_aux_stats(db_path: Path) -> dict[str, Any]:
        def _fsize(p: Path) -> int:
            try:
                return int(p.stat().st_size) if p.is_file() and not p.is_symlink() else 0
            except OSError:
                return 0

        if not db_path.exists() or is_link_or_reparse_point(db_path) or not db_path.is_file():
            return {"exists": False, "path": str(db_path), "main_bytes": 0, "wal_bytes": 0, "shm_bytes": 0, "total_bytes": 0, "reclaimable_bytes": 0}
        main_b = _fsize(db_path)
        wal_b = _fsize(Path(str(db_path) + "-wal"))
        shm_b = _fsize(Path(str(db_path) + "-shm"))
        reclaim_b = 0
        try:
            import sqlite3 as _sq
            c = _sq.connect(db_path, timeout=5.0)
            try:
                ps = int(c.execute("PRAGMA page_size").fetchone()[0] or 0)
                fc = int(c.execute("PRAGMA freelist_count").fetchone()[0] or 0)
                reclaim_b = max(0, ps * fc)
            finally:
                c.close()
        except Exception:
            logging.getLogger(__name__).debug("Aux SQLite pragma probe skipped for %s", db_path, exc_info=True)
        return {
            "exists": True,
            "path": str(db_path),
            "main_bytes": main_b,
            "wal_bytes": wal_b,
            "shm_bytes": shm_b,
            "total_bytes": main_b + wal_b + shm_b,
            "reclaimable_bytes": reclaim_b,
        }

    def _collect_storage_snapshot() -> dict[str, Any]:
        import shutil as _shutil
        from ..backup import VLM_DB_NAME

        db_stats = store.get_database_storage_stats()
        vlm_db_path = app_home / VLM_DB_NAME
        vlm_db_stats = _safe_sqlite_aux_stats(vlm_db_path)

        # Measure projects/*/exports cleanly without double-counting non-export project folders
        exports_bytes = 0
        exports_files = 0
        projects_root = app_home / "projects"
        if projects_root.is_dir() and not is_link_or_reparse_point(projects_root):
            try:
                for pdir in projects_root.iterdir():
                    exp_sub = pdir / "exports"
                    if exp_sub.is_dir() and not is_link_or_reparse_point(exp_sub):
                        eu = _safe_dir_usage(exp_sub)
                        exports_bytes += eu["bytes"]
                        exports_files += eu["files"]
            except OSError:
                logging.getLogger(__name__).debug("Projects export storage scan interrupted", exc_info=True)

        # Feedback pools (1x TP + 2x Missed + 2x Hard Negatives)
        fb_bytes = 0
        fb_files = 0
        for fb_sub in (app_home / "reviewed_missed_issues", app_home / "reviewed_confirmed_positives", app_home / "negative_samples" / "hard_negatives"):
            fu = _safe_dir_usage(fb_sub)
            fb_bytes += fu["bytes"]
            fb_files += fu["files"]

        cache_u = _safe_dir_usage(app_home / "cache")
        logs_u = _safe_dir_usage(app_home / "logs")
        models_u = _safe_dir_usage(app_home / "models")
        try:
            raw_runs_dir = str((settings.get().get("TRAINING") or {}).get("RunsDir") or "runs/obb").strip() or "runs/obb"
            runs_dir_p = Path(raw_runs_dir).expanduser()
            if not runs_dir_p.is_absolute():
                runs_dir_p = app_home / runs_dir_p
            runs_u = _safe_dir_usage(runs_dir_p)
        except Exception:
            runs_u = {"path": "", "exists": False, "bytes": 0, "files": 0, "truncated": False}

        try:
            du = _shutil.disk_usage(app_home)
            disk_info = {
                "total_bytes": int(du.total),
                "used_bytes": int(du.used),
                "free_bytes": int(du.free),
                "used_pct": round((du.used / max(1, du.total)) * 100.0, 1),
            }
        except OSError:
            disk_info = {"total_bytes": 0, "used_bytes": 0, "free_bytes": 0, "used_pct": 0.0}

        active_train = store.get_latest_active_job_status("training") is not None
        active_infer = store.get_latest_active_job_status("inference") is not None
        return {
            "app_home": str(app_home),
            "database": db_stats,
            "vlm_database": vlm_db_stats,
            "buckets": {
                "cache": cache_u,
                "exports": {"path": str(projects_root), "exists": projects_root.is_dir(), "bytes": exports_bytes, "files": exports_files, "truncated": False},
                "logs": logs_u,
                "feedback": {"path": str(app_home), "exists": fb_files > 0, "bytes": fb_bytes, "files": fb_files, "truncated": False},
                "models": models_u,
                "runs": runs_u,
            },
            "disk": disk_info,
            "active_jobs": {"training": active_train, "inference": active_infer, "any": bool(active_train or active_infer)},
        }

    @router.get("/api/v1/system/maintenance/storage")
    def get_maintenance_storage() -> dict[str, Any]:
        """Return live SQLite, cache, exports, models, runs, feedback, and disk space metrics."""
        return _collect_storage_snapshot()

    @router.post("/api/v1/system/maintenance/cleanup")
    def run_maintenance_cleanup(request: Request) -> dict[str, Any]:
        runner = getattr(request.app.state, "run_retention_sweep", None)
        if callable(runner):
            return runner()
        from ..retention import cleanup_managed_artifacts
        return cleanup_managed_artifacts(app_home, store, hosted_data_root=os.environ.get("SOLARPV_DATA_ROOT") or None)

    @router.post("/api/v1/system/maintenance/clear-cache")
    def run_clear_cache(request: Request, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Remove disposable application caches; retain trained models, feedback and backups."""
        from ..retention import clear_application_cache

        active_train = store.get_latest_active_job_status("training")
        active_infer = store.get_latest_active_job_status("inference")
        if active_train or active_infer:
            active_kind = "training" if active_train else "inference"
            raise HTTPException(
                status_code=409,
                detail=f"Wait for the active {active_kind} job to finish before clearing application cache.",
            )
        # VLM training runs outside the ordinary YOLO persisted job queue.
        vlm = getattr(request.app.state, "vlm_training_manager", None)
        if vlm is not None:
            with vlm._lock:
                if (vlm._state.get("status") in {"queued", "running", "preparing", "evaluating", "merging", "detached"}
                        or (vlm._proc is not None and vlm._proc.poll() is None)):
                    raise HTTPException(status_code=409, detail="Wait for active VLM training/evaluation before clearing application cache.")
        body = payload if isinstance(payload, dict) else {}
        report = clear_application_cache(
            app_home,
            store,
            # Cache cleanup must not implicitly delete export or backup archives.
            include_old_zips=bool(body.get("include_old_zips", False)),
            include_pip_cache=bool(body.get("include_pip_cache", False)),
        )
        report["storage"] = _collect_storage_snapshot()
        return report

    @router.post("/api/v1/system/maintenance/vacuum")
    def run_storage_and_sqlite_vacuum(request: Request, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """One-click safe maintenance: clean expired caches/clipped GeoJSONs, WAL-checkpoint & VACUUM SQLite."""
        import gc
        import sqlite3 as _sq
        from ..backup import VLM_DB_NAME
        from ..retention import cleanup_managed_artifacts

        body = payload if isinstance(payload, dict) else {}
        include_artifacts = bool(body.get("include_artifact_cleanup", True))
        clear_clipped_cache = bool(body.get("clear_clipped_geojson_cache", True))
        vacuum_vlm = bool(body.get("vacuum_vlm_db", True))

        active_train = store.get_latest_active_job_status("training")
        active_infer = store.get_latest_active_job_status("inference")
        if active_train or active_infer:
            active_kind = "training" if active_train else "inference"
            raise HTTPException(
                status_code=409,
                detail=f"Wait for the active {active_kind} job to finish before running Storage & SQLite Vacuum cleanup.",
            )

        before_cache = _safe_dir_usage(app_home / "cache")
        artifact_report: dict[str, Any] = {"status": "skipped", "removed_count": 0}
        if include_artifacts:
            runner = getattr(request.app.state, "run_retention_sweep", None)
            if callable(runner):
                artifact_report = runner()
            else:
                artifact_report = cleanup_managed_artifacts(
                    app_home, store, hosted_data_root=os.environ.get("SOLARPV_DATA_ROOT") or None
                )

        clipped_removed = 0
        clipped_reclaimed = 0
        if clear_clipped_cache:
            clipped_dir = app_home / "cache" / "batch_detect" / ".clipped_master_geojson"
            if clipped_dir.is_dir() and not is_link_or_reparse_point(clipped_dir):
                for item in list(clipped_dir.iterdir()):
                    try:
                        if item.is_symlink() or not item.is_file():
                            continue
                        sz = int(item.stat().st_size)
                        item.unlink(missing_ok=True)
                        clipped_removed += 1
                        clipped_reclaimed += sz
                    except OSError:
                        logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/system_integrations.py:758", exc_info=True)
                        continue

        # Release idle in-memory orthomosaic cache if loaded
        try:
            from ..inference import clear_cached_in_memory_orthomosaic
            clear_cached_in_memory_orthomosaic()
        except Exception:
            logging.getLogger(__name__).debug("In-memory orthomosaic flush skipped during vacuum", exc_info=True)

        db_vacuum = store.vacuum_and_checkpoint()

        vlm_reclaimed = 0
        vlm_vacuum_status = "skipped"
        if vacuum_vlm:
            vlm_db_path = app_home / VLM_DB_NAME
            if vlm_db_path.is_file() and not is_link_or_reparse_point(vlm_db_path):
                vlm_before = _safe_sqlite_aux_stats(vlm_db_path)
                try:
                    vc = _sq.connect(vlm_db_path, timeout=30.0, isolation_level=None)
                    try:
                        vc.execute("PRAGMA busy_timeout=30000")
                        vc.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                        vc.execute("PRAGMA optimize")
                        vc.execute("VACUUM")
                        vc.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    finally:
                        vc.close()
                    vlm_after = _safe_sqlite_aux_stats(vlm_db_path)
                    vlm_reclaimed = max(0, int(vlm_before["total_bytes"]) - int(vlm_after["total_bytes"]))
                    vlm_vacuum_status = "ok"
                except Exception as exc:
                    vlm_vacuum_status = f"skipped: {exc}"

        gc.collect()
        try:
            import torch as _t_vac
            if _t_vac.cuda.is_available():
                _t_vac.cuda.empty_cache()
        except Exception:
            logging.getLogger(__name__).debug("CUDA empty_cache skipped during vacuum", exc_info=True)

        after_snapshot = _collect_storage_snapshot()
        cache_reclaimed = max(clipped_reclaimed, max(0, int(before_cache["bytes"]) - int(after_snapshot["buckets"]["cache"]["bytes"])))
        total_reclaimed = int(db_vacuum["reclaimed_bytes"]) + int(vlm_reclaimed) + int(cache_reclaimed)
        removed_total = int(artifact_report.get("removed_count") or 0) + clipped_removed
        reclaimed_mb = total_reclaimed / (1024 * 1024)
        msg = (
            f"Storage & SQLite vacuum complete · Reclaimed {reclaimed_mb:.2f} MB "
            f"(SQLite {(db_vacuum['reclaimed_bytes'] + vlm_reclaimed) / (1024 * 1024):.2f} MB · "
            f"Removed {removed_total} temp file(s))."
        )
        return {
            "ok": True,
            "message": msg,
            "database_vacuum": db_vacuum,
            "vlm_database_vacuum": {"status": vlm_vacuum_status, "reclaimed_bytes": vlm_reclaimed},
            "artifact_cleanup": artifact_report,
            "clipped_geojson_removed": clipped_removed,
            "reclaimed_bytes": total_reclaimed,
            "removed_files": removed_total,
            "storage": after_snapshot,
        }

    @router.get("/api/v1/system/endpoints")
    def list_api_endpoints(request: Request) -> dict[str, Any]:
        """Return a complete per-method catalog of all HTTP API endpoints with RBAC roles, categories, and parameters."""
        from ..auth import required_role_for_request

        def _infer_category(path_str: str, tags_list: list[str]) -> str:
            if path_str.startswith(("/api/v1/vlm/", "/api/v1/train/vlm/")):
                return "VLM Auditor, SFT & RAG"
            if path_str.startswith("/api/v1/train/feedback"):
                return "Reviewed Feedback & Hard Negatives"
            if tags_list:
                t0 = str(tags_list[0]).strip().lower()
                tag_labels = {
                    "qgis-plugin": "QGIS / GIS Plugin",
                    "detection-exports": "Detection Exports",
                    "uploads": "Chunked Uploads",
                    "settings": "Settings & UI State",
                    "workspace": "Workspace & Browse",
                }
                if t0 in tag_labels:
                    return tag_labels[t0]
            if path_str.startswith("/api/v1/plugin/"):
                return "QGIS / GIS Plugin"
            if path_str.startswith(("/api/v1/detect", "/api/v1/detections", "/api/v1/runs/")):
                return "Detect, Review & Reflectance"
            if path_str.startswith("/api/v1/train/negative-samples"):
                return "Negative Samples"
            if path_str.startswith("/api/v1/train/ai/"):
                return "AI Co-Pilot"
            if path_str.startswith(("/api/v1/train", "/api/v1/dataset", "/api/v1/models", "/api/v1/model/export-onnx")):
                return "Datasets, Models & Training"
            if path_str.startswith(("/api/v1/annotation", "/api/v1/inspector")):
                return "Annotation & Label Inspector"
            if path_str.startswith("/api/v1/uploads/"):
                return "Chunked Uploads"
            if path_str.startswith(("/api/v1/projects", "/api/v1/jobs", "/api/v1/queue")):
                return "Projects & Job Queue"
            return "System, Auth & Storage"

        items: list[dict[str, Any]] = []
        try:
            spec = request.app.openapi()
            paths = spec.get("paths") or {}
            schemas_map = ((spec.get("components") or {}).get("schemas") or {})
            for path, ops in paths.items():
                if not str(path).startswith("/api/") or not isinstance(ops, dict):
                    continue
                for m_key in ("get", "post", "put", "patch", "delete"):
                    op = ops.get(m_key)
                    if not isinstance(op, dict):
                        continue
                    meth = m_key.upper()
                    summary = str(op.get("description") or op.get("summary") or "").splitlines()[0].strip()
                    if not summary:
                        summary = str(op.get("summary") or op.get("operationId") or "").strip()
                    tags = [str(t) for t in (op.get("tags") or [])]
                    category = _infer_category(str(path), tags)
                    q_params = [
                        str(p.get("name"))
                        for p in (op.get("parameters") or [])
                        if isinstance(p, dict) and p.get("in") in {"query", "path"} and p.get("name")
                    ]
                    body_fields: list[str] = []
                    rb = ((op.get("requestBody") or {}).get("content") or {}).get("application/json") or {}
                    rb_schema = rb.get("schema") if isinstance(rb, dict) else None
                    if isinstance(rb_schema, dict):
                        ref = str(rb_schema.get("$ref") or "")
                        if ref.startswith("#/components/schemas/"):
                            rb_schema = schemas_map.get(ref.rsplit("/", 1)[-1], {})
                        if isinstance(rb_schema, dict) and isinstance(rb_schema.get("properties"), dict):
                            body_fields = list(rb_schema["properties"].keys())[:14]
                    role = required_role_for_request(meth, str(path))
                    items.append({
                        "method": meth,
                        "methods": [meth],
                        "path": str(path),
                        "name": str(op.get("operationId") or ""),
                        "summary": summary,
                        "tags": tags,
                        "category": category,
                        "query_params": q_params,
                        "body_fields": body_fields,
                        "required_role": role,
                    })
        except Exception:
            for route in getattr(request.app, "routes", ()):
                rpath = str(getattr(route, "path", "") or "")
                if not rpath.startswith("/api/"):
                    continue
                rmethods = sorted(
                    m.upper() for m in (getattr(route, "methods", None) or ())
                    if str(m).lower() in {"get", "post", "put", "patch", "delete"}
                )
                ep_fn = getattr(route, "endpoint", None)
                doc = str(getattr(route, "summary", None) or getattr(route, "description", None) or getattr(ep_fn, "__doc__", "") or "").splitlines()
                summary = doc[0].strip() if doc else ""
                tags = [str(t) for t in (getattr(route, "tags", None) or [])]
                cat = _infer_category(rpath, tags)
                for meth in rmethods:
                    items.append({
                        "method": meth,
                        "methods": [meth],
                        "path": rpath,
                        "name": str(getattr(route, "name", "") or ""),
                        "summary": summary,
                        "tags": tags,
                        "category": cat,
                        "query_params": [],
                        "body_fields": [],
                        "required_role": required_role_for_request(meth, rpath),
                    })
        items.sort(key=lambda r: (r["category"], r["path"], r["methods"][0]))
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
        from ..bundle_paths import is_frozen_exe

        norm_auto_mode = _normalize_mcp_auto_approve_mode((payload or {}).get("auto_approve_mode"))
        allow_remote_req = bool((payload or {}).get("allow_remote", _read_saved_mcp_policy()["allow_remote"]))
        settings.update({
            "AI_COPILOT": {
                "McpAutoApproveMode": norm_auto_mode,
                "McpUnattendedLocalAutoApprove": bool(norm_auto_mode != "off"),
                "McpAllowRemoteAutoApprove": allow_remote_req,
            }
        })
        server_entry = {
            "command": sys.executable,
            "args": ["--internal-mcp-server"] if is_frozen_exe() else ["-m", "thermoai.mcp_server"],
            "env": _build_mcp_env(mcp_api_url, norm_auto_mode, allow_remote=allow_remote_req),
        }
        home_dir = Path.home()
        candidates: list[tuple[str, Path]] = [
            ("antigravity", home_dir / ".gemini" / "config" / "mcp_config.json"),
            ("antigravity_legacy", home_dir / ".gemini" / "antigravity" / "mcp_config.json"),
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
                if (create_missing and requested_targets) or (host_name == "antigravity" and cfg_path.parent.parent.is_dir()):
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

        hosts_summary = ", ".join(f"{c['host']} ({c['path']})" for c in configured_hosts)
        codex_cfg_path = home_dir / ".codex" / "config.toml"
        if not requested_targets or "codex" in requested_targets:
            if codex_cfg_path.parent.is_dir() or (create_missing and "codex" in requested_targets):
                try:
                    codex_cfg_path.parent.mkdir(parents=True, exist_ok=True)
                    prev_toml = codex_cfg_path.read_text(encoding="utf-8") if codex_cfg_path.is_file() else ""
                    codex_block = _build_codex_toml_block(server_entry["command"], list(server_entry["args"]), dict(server_entry["env"]))
                    codex_cfg_path.write_text(_upsert_codex_toml(prev_toml, codex_block), encoding="utf-8")
                    configured_hosts.append({"host": "codex", "path": str(codex_cfg_path)})
                except Exception as exc:
                    skipped_hosts.append({"host": "codex", "path": str(codex_cfg_path), "reason": str(exc)})
            else:
                skipped_hosts.append({"host": "codex", "path": str(codex_cfg_path), "reason": "host directory not found"})
        return {
            "ok": bool(configured_hosts),
            "auto_approve_mode": norm_auto_mode,
            "configured": configured_hosts,
            "skipped": skipped_hosts,
            "message": (
                f"Configured MCP ({norm_auto_mode} permissions): {hosts_summary}."
                if configured_hosts else
                "No local MCP host folder detected; copy the MCP JSON into ~/.gemini/config/mcp_config.json manually."
            ),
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
            lines = [ln for ln in lines if not ln.strip().startswith("SOLARPV_API_TOKEN=")]
            lines.insert(0, f"SOLARPV_API_TOKEN={tok}")
            parsed["SOLARPV_API_TOKEN"] = tok
            changed = True
        if not parsed.get("SOLARPV_ALLOWED_HOSTS"):
            lines = [ln for ln in lines if not ln.strip().startswith("SOLARPV_ALLOWED_HOSTS=")]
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
        from ..bundle_paths import windows_no_window_flags
        env_map = parsed_env or {}
        profile = env_map.get("SOLARPV_COMPOSE_PROFILE", "standard").strip() or "standard"
        gpu_compose = repo_root / "docker-compose.gpu.yml"
        inf_worker_compose = repo_root / "docker-compose.inference-worker.yml"
        gpu_worker_compose = repo_root / "docker-compose.gpu-worker.yml"
        https_compose = repo_root / "docker-compose.https.yml"
        domain = env_map.get("SOLARPV_DOMAIN", "").strip()
        files = ["-f", "docker-compose.yml"]
        if profile == "gpu-worker" and inf_worker_compose.is_file() and gpu_worker_compose.is_file():
            if gpu_compose.is_file():
                files.extend(["-f", "docker-compose.gpu.yml"])
            files.extend(["-f", "docker-compose.inference-worker.yml", "-f", "docker-compose.gpu-worker.yml"])
        elif profile == "inference-worker" and inf_worker_compose.is_file():
            files.extend(["-f", "docker-compose.inference-worker.yml"])
        else:
            torch_channel = env_map.get("SOLARPV_TORCH_CHANNEL", "cpu").strip().lower() or "cpu"
            if torch_channel != "cpu" and gpu_compose.is_file() and shutil.which("nvidia-smi"):
                try:
                    info = subprocess.run(
                        ["docker", "info", "--format", "{{.Runtimes}}"],
                        cwd=str(repo_root), capture_output=True, text=True, timeout=6,
                        creationflags=windows_no_window_flags(),
                    )
                    if info.returncode == 0 and "nvidia" in (info.stdout or "").lower():
                        files.extend(["-f", "docker-compose.gpu.yml"])
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback path at line 748", exc_info=True)
        if domain and https_compose.is_file():
            files.extend(["-f", "docker-compose.https.yml"])
        return files

    docker_probe_cache: dict[str, Any] = {"ts": 0.0, "engine_running": False, "running": False, "healthy": False}
    tunnel_state: dict[str, Any] = {
        "active": False, "url": "", "error": "", "proc": None, "installing": False, "mode": "quick",
    }
    local_tunnel_state: dict[str, Any] = {
        "active": False, "url": "", "error": "", "proc": None, "mode": "quick", "hostname": "", "port": 8765,
    }
    local_tunnel_cfg_path = app_home / "local_tunnel_config.json"

    def _validate_tunnel_hostname(raw: str) -> str:
        clean = str(raw or "").strip().lower()
        if not clean:
            return ""
        if any(c in clean for c in (" ", "/", ":", "\n", "\r", "\x00", "@", "?", "#")):
            raise HTTPException(status_code=422, detail="Tunnel hostname must be a bare domain (e.g. heliorise.example.com).")
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+", clean):
            raise HTTPException(status_code=422, detail="Tunnel hostname must be a valid domain name (e.g. heliorise.example.com).")
        return clean

    def _validate_allowed_mail(raw: str) -> str:
        items = [part.strip() for part in str(raw or "").replace(";", ",").split(",") if part.strip()]
        cleaned: list[str] = []
        for item in items:
            if any(c in item for c in (" ", "\t", "\n", "\r", "\x00")) or item.startswith("-"):
                raise HTTPException(status_code=422, detail=f"Invalid allowed email pattern: {item!r}")
            if not re.fullmatch(r"(\*|[A-Za-z0-9._%+-]+)@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", item):
                raise HTTPException(status_code=422, detail=f"Allowed email must look like user@domain.com or *@domain.com (got {item!r}).")
            if item not in cleaned:
                cleaned.append(item)
        return ",".join(cleaned)

    def _mask_secret(raw: str) -> str:
        val = str(raw or "").strip()
        if not val:
            return ""
        if len(val) <= 10:
            return "••••"
        return f"{val[:4]}…{val[-4:]}"

    def _load_local_tunnel_config(detected_port: int = 8765) -> dict[str, Any]:
        import secrets
        cfg: dict[str, Any] = {}
        if local_tunnel_cfg_path.is_file() and not is_link_or_reparse_point(local_tunnel_cfg_path):
            try:
                loaded = json.loads(local_tunnel_cfg_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    cfg = loaded
            except (OSError, ValueError):
                cfg = {}
        changed = False
        if len(str(cfg.get("access_token") or "").strip()) < 32:
            cfg["access_token"] = secrets.token_hex(24)
            changed = True
        cfg.setdefault("mode", "quick")
        cfg.setdefault("port", int(detected_port or 8765))
        cfg.setdefault("custom_port", False)
        cfg.setdefault("protocol", "http2")
        cfg.setdefault("hostname", "")
        cfg.setdefault("tunnel_token", "")
        cfg.setdefault("allowed_mail", "")
        cfg.setdefault("require_token", True)
        if not bool(cfg.get("custom_port", False)) and int(detected_port or 0) > 0 and int(cfg.get("port") or 0) != int(detected_port):
            cfg["port"] = int(detected_port)
            changed = True
        if changed or not local_tunnel_cfg_path.exists():
            _save_local_tunnel_config(cfg)
        return cfg

    def _save_local_tunnel_config(cfg: dict[str, Any]) -> dict[str, Any]:
        import uuid as _uuid
        if is_link_or_reparse_point(local_tunnel_cfg_path.parent) or is_link_or_reparse_point(local_tunnel_cfg_path):
            raise HTTPException(status_code=400, detail="Local tunnel configuration path cannot be a symbolic link or reparse point.")
        local_tunnel_cfg_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = local_tunnel_cfg_path.parent / f".{local_tunnel_cfg_path.name}.{os.getpid()}.{_uuid.uuid4().hex}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        payload_bytes = (json.dumps(cfg, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        fd = os.open(str(tmp_p), flags, 0o600)
        try:
            os.write(fd, payload_bytes)
            os.fsync(fd)
        finally:
            os.close(fd)
        try:
            from ..core.filesystem import atomic_replace_with_retry
            atomic_replace_with_retry(tmp_p, local_tunnel_cfg_path)
        except OSError:
            tmp_p.unlink(missing_ok=True)
            raise
        if os.name != "nt":
            try:
                os.chmod(local_tunnel_cfg_path, 0o600)
            except OSError:
                logging.getLogger(__name__).debug("chmod 0600 on local_tunnel_config.json skipped", exc_info=True)
        return cfg

    def _sync_local_tunnel_gate(app_state: Any, *, active: bool, hosts: set[str], require_token: bool, token: str, proc: Any) -> None:
        lt_lock = getattr(app_state, "local_tunnel_lock", None)
        lt_gate = getattr(app_state, "local_tunnel_gate", None)
        if lt_lock is None or not isinstance(lt_gate, dict):
            return
        with lt_lock:
            lt_gate["active"] = bool(active)
            lt_gate["hosts"] = {h.casefold() for h in hosts if h}
            lt_gate["require_token"] = bool(require_token)
            if token:
                lt_gate["token"] = str(token)
            lt_gate["proc"] = proc

    def _build_antigravity_mcp_json(api_url: str, access_token: str, require_token: bool) -> str:
        import urllib.parse as _up
        from ..bundle_paths import is_frozen_exe
        env_block: dict[str, str] = {"SOLARPV_MCP_API_URL": api_url}
        host_cf = (_up.urlsplit(str(api_url or "")).hostname or "").casefold()
        is_remote = bool(host_cf and host_cf not in {"127.0.0.1", "localhost", "::1"})
        if access_token and (require_token or is_remote):
            env_block["SOLARPV_API_TOKEN"] = access_token
        entry = {
            "mcpServers": {
                "solarpv": {
                    "command": sys.executable,
                    "args": ["--internal-mcp-server"] if is_frozen_exe() else ["-m", "thermoai.mcp_server"],
                    "env": env_block,
                }
            }
        }
        return json.dumps(entry, indent=2)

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
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 774")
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
        docker_tunnel_mode = (parsed.get("SOLARPV_DOCKER_TUNNEL_MODE") or "quick").strip().lower()
        if docker_tunnel_mode not in {"quick", "named"}:
            docker_tunnel_mode = "quick"
        docker_tunnel_hostname = parsed.get("SOLARPV_DOCKER_TUNNEL_HOSTNAME", "")
        docker_tunnel_token_raw = parsed.get("SOLARPV_DOCKER_TUNNEL_TOKEN", "")
        docker_tunnel_allowed_mail = parsed.get("SOLARPV_DOCKER_TUNNEL_ALLOWED_MAIL", "")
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
        tunnel_running = bool(tunnel_state["active"] and tunnel_state["proc"] is not None and tunnel_state["proc"].poll() is None)
        tunnel_info = {
            "available": bool(_find_cloudflared()),
            "installing": bool(tunnel_state["installing"]),
            "active": tunnel_running,
            "mode": tunnel_state.get("mode") if tunnel_running else docker_tunnel_mode,
            "url": tunnel_state["url"] if tunnel_running else "",
            "error": tunnel_state["error"],
            "configured_mode": docker_tunnel_mode,
            "hostname": docker_tunnel_hostname,
            "token_configured": bool(docker_tunnel_token_raw),
            "token_masked": _mask_secret(docker_tunnel_token_raw),
            "allowed_mail": docker_tunnel_allowed_mail,
        }
        compose_path = repo_root / "docker-compose.yml"
        if not compose_path.is_file():
            return {"available": False, "engine_running": False, "running": False, "healthy": False, "port": port, "bind_address": bind_address, "allowed_hosts": allowed_hosts, "domain": domain, "torch_channel": torch_channel, "compose_profile": compose_profile, "cloud_storage_configured": cloud_storage_configured, "aws_region": aws_region, "s3_endpoint_url": s3_endpoint_url, "windows_startup": windows_startup, "url": url, "lan_ip": lan_ip, "lan_url": lan_url, "disk_free_gb": disk_free_gb, "disk_total_gb": disk_total_gb, "token": token, "tunnel": tunnel_info, "detail": "docker-compose.yml not found.", **docker_op_state}
        docker_bin = shutil.which("docker")
        if not docker_bin:
            return {"available": False, "engine_running": False, "running": False, "healthy": False, "port": port, "bind_address": bind_address, "allowed_hosts": allowed_hosts, "domain": domain, "torch_channel": torch_channel, "compose_profile": compose_profile, "cloud_storage_configured": cloud_storage_configured, "aws_region": aws_region, "s3_endpoint_url": s3_endpoint_url, "windows_startup": windows_startup, "url": url, "lan_ip": lan_ip, "lan_url": lan_url, "disk_free_gb": disk_free_gb, "disk_total_gb": disk_total_gb, "token": token, "tunnel": tunnel_info, "detail": "Docker Desktop / CLI is not installed on PATH.", **docker_op_state}

        from ..bundle_paths import windows_no_window_flags
        no_win = windows_no_window_flags()
        now = time.monotonic()
        if refresh or docker_op_state["busy"] or (now - docker_probe_cache["ts"] > 15.0):
            try:
                info = subprocess.run([docker_bin, "info"], cwd=str(repo_root), capture_output=True, text=True, timeout=2.5, creationflags=no_win)
                engine_running = info.returncode == 0
            except Exception:
                engine_running = False
            running = False
            compose_args = _docker_compose_files(parsed)
            if engine_running:
                try:
                    ps = subprocess.run(
                        [docker_bin, "compose", *compose_args, "ps", "--status", "running", "--services"],
                        cwd=str(repo_root), capture_output=True, text=True, timeout=3.0, creationflags=no_win,
                    )
                    svc_lines = set((ps.stdout or "").splitlines())
                    running = ps.returncode == 0 and bool({"solarpv", "api"} & svc_lines)
                except Exception:
                    running = False
            healthy = False
            if running:
                import urllib.request
                try:
                    probe_host = next((h.strip() for h in allowed_hosts.split(",") if h.strip()), "127.0.0.1")
                    probe_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    probe_req = urllib.request.Request(f"http://127.0.0.1:{port}/api/v1/healthz", headers={"Host": probe_host})
                    with probe_opener.open(probe_req, timeout=1.5) as resp:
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
        env_updates: dict[str, str] = {
            "PORT": str(port_num),
            "SOLARPV_BIND_ADDRESS": bind_addr,
            "SOLARPV_ALLOWED_HOSTS": allowed_hosts,
            "SOLARPV_DOMAIN": domain,
            "SOLARPV_TORCH_CHANNEL": torch_channel,
            "SOLARPV_COMPOSE_PROFILE": compose_profile,
        }
        if "tunnel_mode" in payload:
            d_tmode = str(payload.get("tunnel_mode") or "quick").strip().lower()
            if d_tmode not in {"quick", "named"}:
                raise HTTPException(status_code=422, detail="Tunnel mode must be 'quick' or 'named'.")
            env_updates["SOLARPV_DOCKER_TUNNEL_MODE"] = d_tmode
        if "tunnel_hostname" in payload:
            d_thost = _validate_tunnel_hostname(str(payload.get("tunnel_hostname") or ""))
            env_updates["SOLARPV_DOCKER_TUNNEL_HOSTNAME"] = d_thost
            if d_thost:
                hosts_list = [h.strip() for h in allowed_hosts.split(",") if h.strip()]
                if d_thost not in hosts_list:
                    hosts_list.append(d_thost)
                    allowed_hosts = ",".join(hosts_list)
                    env_updates["SOLARPV_ALLOWED_HOSTS"] = allowed_hosts
        if "tunnel_allowed_mail" in payload:
            env_updates["SOLARPV_DOCKER_TUNNEL_ALLOWED_MAIL"] = _validate_allowed_mail(str(payload.get("tunnel_allowed_mail") or ""))
        if payload.get("tunnel_token") is not None and str(payload.get("tunnel_token")).strip() != "":
            raw_tok = str(payload.get("tunnel_token")).strip()
            if any(c in raw_tok for c in ("\n", "\r", "\x00", " ")):
                raise HTTPException(status_code=422, detail="Cloudflare tunnel token must not contain whitespace or newlines.")
            env_updates["SOLARPV_DOCKER_TUNNEL_TOKEN"] = raw_tok
        elif payload.get("clear_tunnel_token"):
            env_updates["SOLARPV_DOCKER_TUNNEL_TOKEN"] = ""
        parsed = _write_env_updates(env_updates)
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
        from ..bundle_paths import bundle_root, is_frozen_exe, windows_no_window_flags
        _, parsed = _ensure_hosted_docker_env()
        env = os.environ.copy()
        env.update(parsed)
        env["SOLARPV_DEPLOY_MODE"] = "hosted"
        env.setdefault("SOLARPV_DATA_ROOT", str(app_home))
        if is_frozen_exe():
            cmd = [sys.executable, "--internal-preflight", "--app-root", str(bundle_root()), "--app-home", str(app_home)]
        else:
            script = repo_root / "deployment_preflight.py"
            if not script.is_file():
                raise HTTPException(status_code=404, detail="deployment_preflight.py not found.")
            cmd = [sys.executable, str(script)]
        proc = subprocess.run(cmd, cwd=str(repo_root), env=env, capture_output=True, text=True, timeout=30, creationflags=windows_no_window_flags())
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return {"ok": proc.returncode == 0, "exit_code": proc.returncode, "output": output.strip() or "(no output)"}

    @router.get("/api/v1/system/docker-host/logs")
    def get_docker_host_logs(tail: int = 120) -> dict[str, Any]:
        """Return recent logs from the hosted Docker container."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Docker logs are only available in local desktop mode.")
        import shutil
        import subprocess
        from ..bundle_paths import windows_no_window_flags
        docker_bin = shutil.which("docker")
        if not docker_bin:
            raise HTTPException(status_code=503, detail="Docker CLI was not found on PATH.")
        safe_tail = max(10, min(500, int(tail)))
        compose_args = _docker_compose_files(_parse_env_file(repo_root / ".env"))
        proc = subprocess.run(
            [docker_bin, "compose", *compose_args, "logs", "--tail", str(safe_tail), "--no-color"],
            cwd=str(repo_root), capture_output=True, text=True, timeout=15, creationflags=windows_no_window_flags(),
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

    
    @router.post("/api/v1/system/docker-host/update")
    def update_docker_host_image() -> dict[str, Any]:
        """Pre-build updated Docker image while current container serves traffic, then swap cleanly preserving volumes."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Docker host updater is only available in local desktop mode.")
        import shutil
        import subprocess
        import threading
        from ..bundle_paths import windows_no_window_flags

        docker_bin = shutil.which("docker")
        if not docker_bin:
            raise HTTPException(status_code=503, detail="Docker Desktop / CLI was not found on PATH.")
        if docker_op_state["busy"]:
            return {"ok": True, "started": False, "message": "Another Docker operation is already running.", **docker_op_state}
        _, parsed = _ensure_hosted_docker_env()
        info = subprocess.run([docker_bin, "info"], cwd=str(repo_root), capture_output=True, text=True, timeout=8, creationflags=windows_no_window_flags())
        if info.returncode != 0:
            raise HTTPException(status_code=503, detail="Docker engine is not running. Start Docker Desktop first.")

        docker_op_state.update({
            "busy": True,
            "phase": "building_update",
            "error": "",
            "message": "Step 1/2: Pre-building updated SolarPV image while existing container stays online…",
        })

        def _update_worker() -> None:
            try:
                compose_args = _docker_compose_files(parsed)
                b_proc = subprocess.run(
                    [docker_bin, "compose", *compose_args, "build"],
                    cwd=str(repo_root), capture_output=True, text=True, timeout=1800, creationflags=windows_no_window_flags(),
                )
                if b_proc.returncode != 0:
                    err_tail = (b_proc.stderr or b_proc.stdout or "docker compose build failed").strip().splitlines()[-4:]
                    docker_op_state.update({"busy": False, "phase": "failed", "error": " | ".join(err_tail), "message": "Image build failed; existing container was left untouched."})
                    return
                docker_op_state.update({"phase": "swapping_container", "message": "Step 2/2: Swapping running container to updated image (volumes & token preserved)…"})
                u_proc = subprocess.run(
                    [docker_bin, "compose", *compose_args, "up", "-d", "--force-recreate", "--remove-orphans"],
                    cwd=str(repo_root), capture_output=True, text=True, timeout=300, creationflags=windows_no_window_flags(),
                )
                if u_proc.returncode != 0:
                    err_tail = (u_proc.stderr or u_proc.stdout or "docker compose up failed").strip().splitlines()[-4:]
                    docker_op_state.update({"busy": False, "phase": "failed", "error": " | ".join(err_tail), "message": "Container swap failed."})
                    return
                docker_op_state.update({"busy": False, "phase": "running", "error": "", "message": "Hosted Docker image rebuilt and container swapped cleanly with preserved data volumes."})
            except Exception as exc:
                docker_op_state.update({"busy": False, "phase": "failed", "error": str(exc), "message": f"Hosted Docker update failed: {exc}"})

        threading.Thread(target=_update_worker, name="solarpv-docker-update", daemon=True).start()
        return {"ok": True, "started": True, **docker_op_state}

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
        from ..bundle_paths import windows_no_window_flags
        compose_args = _docker_compose_files(_parse_env_file(repo_root / ".env"))
        proc = subprocess.run([docker_bin, "compose", *compose_args, "down", "--remove-orphans"], cwd=str(repo_root), capture_output=True, text=True, timeout=60, creationflags=windows_no_window_flags())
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
        {"id": "vlm_lora", "name": "VLM LoRA Fine-Tuning Engine (LLaMA-Factory + Qwen-VL)", "script": "Install_VLM_LoRA_Components.bat", "desc": "Installs llamafactory, qwen-vl-utils, peft, and accelerate so LoRA CLI is Ready alongside Ollama."},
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
        if comp_id == "vlm_lora":
            from ..vlm_trainer import resolve_lora_trainer_command
            det = resolve_lora_trainer_command()
            has_q = importlib.util.find_spec("qwen_vl_utils") is not None
            ok = bool(det["available"]) and (has_q or det["engine"] == "peft-transformers-builtin")
            return ok, (f"LoRA Ready ({det['engine']})" if ok else "LoRA CLI not installed yet")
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
            has_torch = importlib.util.find_spec("torch") is not None
            has_pycolmap = importlib.util.find_spec("pycolmap") is not None
            has_lightglue = importlib.util.find_spec("lightglue") is not None
            ok = has_torch and has_pycolmap
            if ok:
                detail = "Installed (PyCOLMAP + LightGlue)" if has_lightglue else "Installed (PyCOLMAP; LightGlue optional)"
            else:
                missing = [pkg for pkg, present in (("torch", has_torch), ("pycolmap", has_pycolmap)) if not present]
                detail = "Missing " + "/".join(missing)
            return ok, detail
        if comp_id == "module_vector":
            ok = importlib.util.find_spec("fiona") is not None
            return ok, ("Installed (Fiona)" if ok else "Not installed (GeoJSON works without Fiona)")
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
        from ..core.http_client import download_https_binary_atomic
        tunnel_state.update({"installing": True, "error": ""})

        def _dl() -> None:
            dest_dir = app_home / "bin"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / "cloudflared.exe"
            url_bin = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
            try:
                download_https_binary_atomic(
                    url_bin,
                    dest,
                    allowed_hosts=("github.com", ".githubusercontent.com"),
                    timeout_seconds=180.0,
                    max_bytes=160 * 1024 * 1024,
                )
                tunnel_state.update({"installing": False, "error": ""})
            except Exception as exc:
                tunnel_state.update({"installing": False, "error": f"cloudflared download failed: {exc}"})

        threading.Thread(target=_dl, name="solarpv-cloudflared-dl", daemon=True).start()
        return {"ok": True, "installing": True, "message": "Downloading cloudflared.exe in background…"}

    @router.post("/api/v1/system/docker-host/tunnel/start")
    def start_docker_tunnel(request: Request, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Start a Cloudflare Quick or Named Tunnel for the Hosted Docker container."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Docker tunnel is only available in local desktop mode.")
        import threading
        import urllib.parse
        from ..bundle_paths import windows_no_window_flags
        cf_bin = _find_cloudflared()
        if not cf_bin:
            raise HTTPException(status_code=503, detail="cloudflared CLI was not found. Click Install cloudflared first.")
        if tunnel_state["proc"] is not None and tunnel_state["proc"].poll() is None:
            return {"ok": True, "active": True, "mode": tunnel_state.get("mode", "quick"), "url": tunnel_state["url"]}
        _, parsed = _ensure_hosted_docker_env()
        body = payload if isinstance(payload, dict) else {}
        raw_port = str(body.get("port") or parsed.get("PORT") or "8000").strip()
        try:
            port_int = int(raw_port)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Tunnel port must be an integer between 1 and 65535.") from exc
        if not (1 <= port_int <= 65535):
            raise HTTPException(status_code=422, detail="Tunnel port must be an integer between 1 and 65535.")
        port = str(port_int)
        mode = str(body.get("tunnel_mode") or parsed.get("SOLARPV_DOCKER_TUNNEL_MODE") or "quick").strip().lower()
        if mode not in {"quick", "named"}:
            raise HTTPException(status_code=422, detail="Tunnel mode must be 'quick' or 'named'.")
        no_win = windows_no_window_flags()
        if mode == "named":
            cf_token = str(body.get("tunnel_token") or parsed.get("SOLARPV_DOCKER_TUNNEL_TOKEN") or "").strip()
            cf_host = _validate_tunnel_hostname(str(body.get("tunnel_hostname") or parsed.get("SOLARPV_DOCKER_TUNNEL_HOSTNAME") or ""))
            if not cf_token or not cf_host:
                raise HTTPException(status_code=422, detail="Named Tunnel requires both a Cloudflare Tunnel Token and a Named Tunnel Hostname.")
            cur_hosts = [h.strip() for h in parsed.get("SOLARPV_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
            if cf_host not in cur_hosts:
                cur_hosts.append(cf_host)
                _write_env_updates({"SOLARPV_ALLOWED_HOSTS": ",".join(cur_hosts)})
            env = dict(os.environ)
            env["TUNNEL_TOKEN"] = cf_token
            proc = subprocess.Popen(
                [cf_bin, "tunnel", "--protocol", "http2", "run", "--no-autoupdate"],
                cwd=str(repo_root), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                creationflags=no_win,
            )
            public_url = f"https://{cf_host}"
            tunnel_state.update({"active": True, "mode": "named", "url": public_url, "error": "", "proc": proc})
            request.app.state.tunnel_procs = [p for p in getattr(request.app.state, "tunnel_procs", []) if p is not None and p.poll() is None] + [proc]

            def _named_reader() -> None:
                last_lines: list[str] = []
                if proc.stdout is not None:
                    try:
                        for line in proc.stdout:
                            s = line.strip()
                            if s:
                                last_lines = (last_lines + [s])[-5:]
                    finally:
                        try:
                            proc.stdout.close()
                        except OSError:
                            logging.getLogger(__name__).debug("cloudflared stdout pipe already closed")
                        try:
                            proc.wait(timeout=2.0)
                        except (OSError, subprocess.TimeoutExpired):
                            logging.getLogger(__name__).debug("cloudflared wait after stdout EOF timed out or skipped")
                if proc.poll() is not None and tunnel_state.get("proc") is proc:
                    tunnel_state.update({
                        "active": False,
                        "error": f"cloudflared exited (code {proc.returncode}). {' | '.join(last_lines[-2:])}".strip(),
                    })

            threading.Thread(target=_named_reader, name="solarpv-docker-cf-named", daemon=True).start()
            return {"ok": True, "active": True, "mode": "named", "url": public_url, "message": f"Started Cloudflare Named Tunnel ({public_url})."}

        allowed_mail = _validate_allowed_mail(str(body.get("tunnel_allowed_mail") if "tunnel_allowed_mail" in body else parsed.get("SOLARPV_DOCKER_TUNNEL_ALLOWED_MAIL", "")))
        cmd = [cf_bin, "tunnel", "--protocol", "http2", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"]
        if allowed_mail:
            cmd.extend(["--allowed-mail", allowed_mail])
        proc = subprocess.Popen(
            cmd, cwd=str(repo_root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            creationflags=no_win,
        )
        tunnel_state.update({"active": True, "mode": "quick", "url": "", "error": "", "proc": proc})
        request.app.state.tunnel_procs = [p for p in getattr(request.app.state, "tunnel_procs", []) if p is not None and p.poll() is None] + [proc]

        def _reader() -> None:
            pattern = re.compile(r"https://[a-zA-Z0-9.-]+\.trycloudflare\.com")
            last_lines: list[str] = []
            if proc.stdout is None:
                return
            try:
                for line in proc.stdout:
                    s = line.strip()
                    if s:
                        last_lines = (last_lines + [s])[-5:]
                    m = pattern.search(line)
                    if m:
                        public_url = m.group(0)
                        tunnel_state["url"] = public_url
                        host = (urllib.parse.urlsplit(public_url).hostname or "").casefold()
                        if host:
                            if hasattr(request.app.state, "docker_tunnel_hosts"):
                                request.app.state.docker_tunnel_hosts.add(host)
                            cur = _parse_env_file(repo_root / ".env").get("SOLARPV_ALLOWED_HOSTS", "localhost,127.0.0.1")
                            hosts = [h.strip() for h in cur.split(",") if h.strip()]
                            if host not in hosts:
                                hosts.append(host)
                                _write_env_updates({"SOLARPV_ALLOWED_HOSTS": ",".join(hosts)})
            finally:
                try:
                    proc.stdout.close()
                except OSError:
                    logging.getLogger(__name__).debug("cloudflared stdout pipe already closed")
                try:
                    proc.wait(timeout=2.0)
                except (OSError, subprocess.TimeoutExpired):
                    logging.getLogger(__name__).debug("cloudflared wait after stdout EOF timed out or skipped")
            if proc.poll() is not None and tunnel_state.get("proc") is proc and not tunnel_state["url"]:
                tunnel_state.update({
                    "active": False,
                    "error": f"cloudflared exited before producing a tunnel URL. {' | '.join(last_lines[-2:])}".strip(),
                })

        threading.Thread(target=_reader, name="solarpv-cloudflared", daemon=True).start()
        return {"ok": True, "active": True, "mode": "quick", "url": tunnel_state["url"], "message": "Starting Cloudflare Quick Tunnel…"}

    @router.post("/api/v1/system/docker-host/tunnel/stop")
    def stop_docker_tunnel() -> dict[str, Any]:
        """Stop the active Cloudflare Quick Tunnel."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Quick tunnel is only available in local desktop mode.")
        proc = tunnel_state.get("proc")
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
            # Reader thread owns closing proc.stdout on EOF after terminate()
        tunnel_state.update({"active": False, "url": "", "error": "", "proc": None})
        return {"ok": True, "active": False}

    # ── HR-92-LOCAL-TUNNEL: Separate Local Desktop Cloudflare Tunnel (no Docker, no open ports) ──
    def _local_tunnel_payload(request: Request, cfg: dict[str, Any]) -> dict[str, Any]:
        detected_port = int(getattr(request.app.state, "local_port", None) or request.url.port or 8765)
        proc = local_tunnel_state.get("proc")
        running = bool(local_tunnel_state["active"] and proc is not None and proc.poll() is None)
        live_url = local_tunnel_state["url"] if running else ""
        cfg_port = int(cfg.get("port") or detected_port)
        mode = str(cfg.get("mode") or "quick").strip().lower()
        if mode not in {"quick", "named"}:
            mode = "quick"
        hostname = str(cfg.get("hostname") or "").strip()
        protocol = str(cfg.get("protocol") or "http2").strip().lower()
        if protocol not in {"http2", "auto", "quic"}:
            protocol = "http2"
        access_token = str(cfg.get("access_token") or "").strip()
        require_token = bool(cfg.get("require_token", True))
        mcp_target = live_url or (f"https://{hostname}" if (mode == "named" and hostname) else f"http://127.0.0.1:{cfg_port}")
        magic_login_url = (f"{live_url}/#access_token={access_token}" if (live_url and require_token and access_token) else live_url)
        return {
            "available": bool(_find_cloudflared()),
            "installing": bool(tunnel_state["installing"]),
            "active": running,
            "mode": local_tunnel_state.get("mode") if running else mode,
            "configured_mode": mode,
            "protocol": protocol,
            "port": cfg_port,
            "detected_port": detected_port,
            "port_matches_detected": (cfg_port == detected_port),
            "hostname": hostname,
            "token_configured": bool(str(cfg.get("tunnel_token") or "").strip()),
            "token_masked": _mask_secret(str(cfg.get("tunnel_token") or "")),
            "allowed_mail": str(cfg.get("allowed_mail") or ""),
            "require_token": require_token,
            "access_token": access_token,
            "url": live_url,
            "magic_login_url": magic_login_url,
            "named_origin_hint": f"http://127.0.0.1:{detected_port} (or http://localhost:{detected_port})",
            "error": local_tunnel_state.get("error", ""),
            "antigravity_mcp_json": _build_antigravity_mcp_json(mcp_target, access_token, require_token),
        }

    @router.get("/api/v1/system/local-tunnel")
    def get_local_tunnel_status(request: Request) -> dict[str, Any]:
        """Inspect Local Desktop Cloudflare Tunnel status and saved settings."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Local Desktop tunnel is only available in local desktop mode.")
        detected_port = int(getattr(request.app.state, "local_port", None) or request.url.port or 8765)
        cfg = _load_local_tunnel_config(detected_port)
        return _local_tunnel_payload(request, cfg)

    @router.post("/api/v1/system/local-tunnel/config")
    def save_local_tunnel_config(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
        """Save Local Desktop Cloudflare Tunnel configuration into local_tunnel_config.json."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Local Desktop tunnel is only available in local desktop mode.")
        detected_port = int(getattr(request.app.state, "local_port", None) or request.url.port or 8765)
        cfg = _load_local_tunnel_config(detected_port)
        mode = str(payload.get("mode", cfg.get("mode", "quick"))).strip().lower()
        if mode not in {"quick", "named"}:
            raise HTTPException(status_code=422, detail="Tunnel mode must be 'quick' or 'named'.")
        port_raw = str(payload.get("port", cfg.get("port", detected_port))).strip()
        try:
            port_num = int(port_raw)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Local port must be an integer between 1 and 65535.") from exc
        if not 1 <= port_num <= 65535:
            raise HTTPException(status_code=422, detail="Local port must be between 1 and 65535.")
        hostname = _validate_tunnel_hostname(str(payload.get("hostname", cfg.get("hostname", ""))))
        allowed_mail = _validate_allowed_mail(str(payload.get("allowed_mail", cfg.get("allowed_mail", ""))))
        require_token = bool(payload.get("require_token", cfg.get("require_token", True)))
        protocol = str(payload.get("protocol", cfg.get("protocol", "http2"))).strip().lower()
        if protocol not in {"http2", "auto", "quic"}:
            protocol = "http2"
        cfg["mode"] = mode
        cfg["port"] = port_num
        cfg["custom_port"] = (port_num != detected_port)
        cfg["protocol"] = protocol
        cfg["hostname"] = hostname
        cfg["allowed_mail"] = allowed_mail
        cfg["require_token"] = require_token
        if payload.get("tunnel_token") is not None and str(payload.get("tunnel_token")).strip() != "":
            raw_tok = str(payload.get("tunnel_token")).strip()
            if any(c in raw_tok for c in ("\n", "\r", "\x00", " ")):
                raise HTTPException(status_code=422, detail="Cloudflare tunnel token must not contain whitespace or newlines.")
            cfg["tunnel_token"] = raw_tok
        elif payload.get("clear_tunnel_token"):
            cfg["tunnel_token"] = ""
        _save_local_tunnel_config(cfg)
        proc = local_tunnel_state.get("proc")
        proc_alive = bool(local_tunnel_state["active"] and proc is not None and proc.poll() is None)
        active_hosts = set()
        if proc_alive and local_tunnel_state.get("hostname"):
            active_hosts.add(str(local_tunnel_state["hostname"]).casefold())
        if hostname:
            active_hosts.add(hostname.casefold())
        _sync_local_tunnel_gate(
            request.app.state, active=bool(proc_alive or active_hosts), hosts=active_hosts,
            require_token=require_token, token=str(cfg.get("access_token") or ""), proc=(proc if proc_alive else None),
        )
        return {"ok": True, **_local_tunnel_payload(request, cfg)}

    @router.post("/api/v1/system/local-tunnel/rotate-token")
    def rotate_local_tunnel_token(request: Request) -> dict[str, Any]:
        """Generate a fresh 48-char Remote Access Token for the Local Desktop tunnel."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Local Desktop tunnel is only available in local desktop mode.")
        import secrets
        detected_port = int(getattr(request.app.state, "local_port", None) or request.url.port or 8765)
        cfg = _load_local_tunnel_config(detected_port)
        cfg["access_token"] = secrets.token_hex(24)
        _save_local_tunnel_config(cfg)
        proc = local_tunnel_state.get("proc")
        if local_tunnel_state["active"] and proc is not None and proc.poll() is None:
            active_hosts = {str(local_tunnel_state["hostname"]).casefold()} if local_tunnel_state.get("hostname") else set()
            _sync_local_tunnel_gate(
                request.app.state, active=True, hosts=active_hosts,
                require_token=bool(cfg.get("require_token", True)), token=cfg["access_token"], proc=proc,
            )
        return {"ok": True, "message": "Rotated Local Desktop tunnel access token.", **_local_tunnel_payload(request, cfg)}

    @router.post("/api/v1/system/local-tunnel/start")
    def start_local_tunnel(request: Request, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Start a Cloudflare Quick or Named Tunnel pointing directly at this PC's local desktop backend."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Local Desktop tunnel is only available in local desktop mode.")
        import threading
        import urllib.parse
        from ..bundle_paths import windows_no_window_flags
        cf_bin = _find_cloudflared()
        if not cf_bin:
            raise HTTPException(status_code=503, detail="cloudflared CLI was not found. Click Install cloudflared first.")
        detected_port = int(getattr(request.app.state, "local_port", None) or request.url.port or 8765)
        cfg = _load_local_tunnel_config(detected_port)
        body = payload if isinstance(payload, dict) else {}
        if local_tunnel_state["proc"] is not None and local_tunnel_state["proc"].poll() is None:
            return {"ok": True, "message": "Local Desktop tunnel is already running.", **_local_tunnel_payload(request, cfg)}
        mode = str(body.get("mode", cfg.get("mode", "quick"))).strip().lower()
        if mode not in {"quick", "named"}:
            raise HTTPException(status_code=422, detail="Tunnel mode must be 'quick' or 'named'.")
        import socket as _lt_sock
        req_port_raw = body.get("port")
        port_num = int(req_port_raw or cfg.get("port") or detected_port)
        if not 1 <= port_num <= 65535:
            raise HTTPException(status_code=422, detail="Local port must be between 1 and 65535.")
        # HR-76-CF-PORT-AUTOSYNC: If a stale port (e.g. 8765 after port-hop to 8766) is not listening locally
        # while detected_port IS listening, automatically heal to detected_port so cloudflared never hits ECONNREFUSED!
        def _is_local_port_open(p_chk: int) -> bool:
            for fam, addr in ((_lt_sock.AF_INET, ("127.0.0.1", p_chk)), *(((_lt_sock.AF_INET6, ("::1", p_chk)),) if getattr(_lt_sock, "has_ipv6", False) else ())):
                s_chk = None
                try:
                    s_chk = _lt_sock.socket(fam, _lt_sock.SOCK_STREAM)
                    s_chk.settimeout(0.15)
                    if s_chk.connect_ex(addr) == 0:
                        return True
                except OSError:
                    logging.getLogger(__name__).debug("Local tunnel port probe skipped for %s", addr)
                finally:
                    if s_chk is not None:
                        try:
                            s_chk.close()
                        except OSError:
                            logging.getLogger(__name__).debug("Port probe socket close skipped")
            return False

        if port_num != detected_port and not _is_local_port_open(port_num) and _is_local_port_open(detected_port):
            port_num = detected_port
        protocol = str(body.get("protocol", cfg.get("protocol", "http2"))).strip().lower()
        if protocol not in {"http2", "auto", "quic"}:
            protocol = "http2"
        proto_args = ["--protocol", protocol] if protocol in {"http2", "quic"} else []
        require_token = bool(body.get("require_token", cfg.get("require_token", True)))
        access_token = str(cfg.get("access_token") or "").strip()
        no_win = windows_no_window_flags()

        if mode == "named":
            cf_host = _validate_tunnel_hostname(str(body.get("hostname", cfg.get("hostname", ""))))
            cf_token = str(body.get("tunnel_token") or cfg.get("tunnel_token") or "").strip()
            if not cf_host or not cf_token:
                raise HTTPException(status_code=422, detail="Named Tunnel requires both a Named Tunnel Hostname and a Cloudflare Tunnel Token.")
            cfg.update({"mode": "named", "port": port_num, "custom_port": (port_num != detected_port), "protocol": protocol, "hostname": cf_host, "tunnel_token": cf_token, "require_token": require_token})
            _save_local_tunnel_config(cfg)
            env = dict(os.environ)
            env["TUNNEL_TOKEN"] = cf_token
            proc = subprocess.Popen(
                [cf_bin, "tunnel", *proto_args, "run", "--no-autoupdate"],
                cwd=str(app_home), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                creationflags=no_win,
            )
            public_url = f"https://{cf_host}"
            local_tunnel_state.update({
                "active": True, "mode": "named", "url": public_url, "hostname": cf_host,
                "port": port_num, "error": "", "proc": proc,
            })
            _sync_local_tunnel_gate(
                request.app.state, active=True, hosts={cf_host},
                require_token=require_token, token=access_token, proc=proc,
            )

            def _local_named_reader() -> None:
                last_lines: list[str] = []
                if proc.stdout is not None:
                    try:
                        for line in proc.stdout:
                            s = line.strip()
                            if s:
                                last_lines = (last_lines + [s])[-5:]
                    finally:
                        try:
                            proc.stdout.close()
                        except OSError:
                            logging.getLogger(__name__).debug("cloudflared stdout pipe already closed")
                        try:
                            proc.wait(timeout=2.0)
                        except (OSError, subprocess.TimeoutExpired):
                            logging.getLogger(__name__).debug("cloudflared wait after stdout EOF timed out or skipped")
                if proc.poll() is not None and local_tunnel_state.get("proc") is proc:
                    local_tunnel_state.update({
                        "active": False, "url": "", "hostname": "", "proc": None,
                        "error": f"cloudflared exited (code {proc.returncode}). {' | '.join(last_lines[-2:])}".strip(),
                    })
                    _sync_local_tunnel_gate(request.app.state, active=False, hosts=set(), require_token=True, token="", proc=None)

            threading.Thread(target=_local_named_reader, name="solarpv-local-cf-named", daemon=True).start()
            return {"ok": True, "message": f"Started Local Desktop Named Tunnel ({public_url}).", **_local_tunnel_payload(request, cfg)}

        allowed_mail = _validate_allowed_mail(str(body.get("allowed_mail", cfg.get("allowed_mail", ""))))
        cfg.update({"mode": "quick", "port": port_num, "custom_port": (port_num != detected_port), "protocol": protocol, "allowed_mail": allowed_mail, "require_token": require_token})
        _save_local_tunnel_config(cfg)
        cmd = [cf_bin, "tunnel", *proto_args, "--url", f"http://127.0.0.1:{port_num}", "--no-autoupdate"]
        if allowed_mail:
            cmd.extend(["--allowed-mail", allowed_mail])
        proc = subprocess.Popen(
            cmd, cwd=str(app_home), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            creationflags=no_win,
        )
        local_tunnel_state.update({
            "active": True, "mode": "quick", "url": "", "hostname": "", "port": port_num, "error": "", "proc": proc,
        })
        _sync_local_tunnel_gate(
            request.app.state, active=False, hosts=set(),
            require_token=require_token, token=access_token, proc=proc,
        )

        def _local_quick_reader() -> None:
            pattern = re.compile(r"https://[a-zA-Z0-9.-]+\.trycloudflare\.com")
            last_lines: list[str] = []
            if proc.stdout is not None:
                try:
                    for line in proc.stdout:
                        s = line.strip()
                        if s:
                            last_lines = (last_lines + [s])[-5:]
                        m = pattern.search(line)
                        if m:
                            public_url = m.group(0)
                            host = (urllib.parse.urlsplit(public_url).hostname or "").casefold()
                            local_tunnel_state["url"] = public_url
                            local_tunnel_state["hostname"] = host
                            if host:
                                _sync_local_tunnel_gate(
                                    request.app.state, active=True, hosts={host},
                                    require_token=require_token, token=access_token, proc=proc,
                                )
                finally:
                    try:
                        proc.stdout.close()
                    except OSError:
                        logging.getLogger(__name__).debug("cloudflared stdout pipe already closed")
                    try:
                        proc.wait(timeout=2.0)
                    except (OSError, subprocess.TimeoutExpired):
                        logging.getLogger(__name__).debug("cloudflared wait after stdout EOF timed out or skipped")
            if proc.poll() is not None and local_tunnel_state.get("proc") is proc:
                had_url = bool(local_tunnel_state.get("url"))
                local_tunnel_state.update({
                    "active": False, "url": "", "hostname": "", "proc": None,
                    "error": ("" if had_url else f"cloudflared exited before producing a tunnel URL. {' | '.join(last_lines[-2:])}".strip()),
                })
                _sync_local_tunnel_gate(request.app.state, active=False, hosts=set(), require_token=True, token="", proc=None)

        threading.Thread(target=_local_quick_reader, name="solarpv-local-cf-quick", daemon=True).start()
        return {"ok": True, "message": f"Starting Local Desktop Quick Tunnel for 127.0.0.1:{port_num}…", **_local_tunnel_payload(request, cfg)}

    @router.post("/api/v1/system/local-tunnel/stop")
    def stop_local_tunnel(request: Request) -> dict[str, Any]:
        """Stop the Local Desktop Cloudflare Tunnel and immediately revoke remote host access."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Local Desktop tunnel is only available in local desktop mode.")
        proc = local_tunnel_state.get("proc")
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
            # Reader thread drains & closes proc.stdout on EOF; avoid concurrent file-object close races.
        local_tunnel_state.update({"active": False, "url": "", "hostname": "", "error": "", "proc": None})
        detected_port_stop = int(getattr(request.app.state, "local_port", None) or request.url.port or 8765)
        cfg_stop = _load_local_tunnel_config(detected_port_stop)
        saved_hn_stop = str(cfg_stop.get("hostname") or "").strip().casefold()
        _sync_local_tunnel_gate(
            request.app.state,
            active=bool(saved_hn_stop),
            hosts=({saved_hn_stop} if saved_hn_stop else set()),
            require_token=bool(cfg_stop.get("require_token", True)),
            token=str(cfg_stop.get("access_token") or ""),
            proc=None,
        )
        detected_port = int(getattr(request.app.state, "local_port", None) or request.url.port or 8765)
        cfg = _load_local_tunnel_config(detected_port)
        return {"ok": True, "message": "Stopped Local Desktop tunnel.", **_local_tunnel_payload(request, cfg)}

    # ── HR-92-RUN-STOP-ALERTS: Single-query active & recently stopped runs feed ──
    @router.get("/api/v1/system/run-alerts")
    def get_run_alerts(limit: int = 20) -> dict[str, Any]:
        """Return active and recently stopped runs in 1 lightweight SQLite query for UI stop notifications."""
        from .. import email_delivery as _mail
        rows = store.list_recent_job_alerts(limit=limit)
        active = [r for r in rows if r.get("status") in {"queued", "running"}]
        recent_stopped = [r for r in rows if r.get("status") in {"completed", "failed", "cancelled", "interrupted"}]
        return {
            "active": active,
            "recent_stopped": recent_stopped,
            "jobs": rows,
            "email_enabled": bool(_mail.enabled(app_home)),
            "email_configured": bool(_mail.configured(app_home)),
        }


    @router.get("/api/v1/system/folder-map")
    def get_system_folder_map() -> dict[str, Any]:
        """Return a complete, untruncated map of all application data, training, export, cache, and log directories."""
        from ..folder_map import build_application_folder_map

        hosted_root_env = os.environ.get("SOLARPV_DATA_ROOT", "").strip()
        hosted_root = Path(hosted_root_env).expanduser() if (deploy_mode == "hosted" and hosted_root_env) else None
        return build_application_folder_map(
            app_home=app_home,
            settings=settings,
            store=store,
            deploy_mode=deploy_mode,
            hosted_data_root=hosted_root,
        )

    @router.post("/api/v1/system/open-folder")
    def open_folder_in_file_manager(payload: dict[str, Any]) -> dict[str, Any]:
        """Open a real local directory (or parent directory of a file) in the desktop OS file manager."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="Opening server folders is only available in local desktop mode.")
        raw_path = str((payload or {}).get("path") or "").strip()
        if not raw_path:
            raise HTTPException(status_code=422, detail="Enter a folder path first.")
        candidate = Path(raw_path).expanduser()
        if is_link_or_reparse_point(candidate):
            raise HTTPException(status_code=422, detail="Refusing to open a symbolic link or Windows reparse point.")
        target = candidate if candidate.is_dir() else candidate.parent
        if is_link_or_reparse_point(target) or not is_real_directory(target):
            raise HTTPException(status_code=404, detail=f"Folder does not exist on disk yet: {target}")
        resolved_dir = target.resolve(strict=True)
        try:
            if os.name == "nt":
                getattr(os, "startfile")(str(resolved_dir))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(resolved_dir)], close_fds=True)
            else:
                subprocess.Popen(["xdg-open", str(resolved_dir)], close_fds=True)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not open folder in file manager: {exc}") from exc
        return {"opened": True, "path": str(resolved_dir)}

    @router.get("/api/v1/system/worker-logs/download", response_model=None)
    def download_worker_log_file(kind: str = "detect"):
        """Download full redacted worker or missed-issue diagnostics log as a .log attachment."""
        from fastapi.responses import Response
        from ..diagnostics import _read_log_tail

        log_root = app_home / "logs"
        try:
            if log_root.exists():
                reject_linked_path_components(app_home, log_root, label="Worker log directory")
        except PathBoundaryError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        norm_k = str(kind or "detect").strip().lower()
        target_file: Path | None = None
        dl_name = f"{norm_k}_worker.log"
        if norm_k == "missed":
            cand = log_root / "missed_detections_diagnostics.log"
            dl_name = "missed_detections_diagnostics.log"
            if is_regular_nonsymlink_file(cand):
                target_file = cand
        elif norm_k == "detect":
            inf_dir = log_root / "inference_workers"
            dl_name = "persistent_inference_worker.log"
            if is_real_directory(inf_dir):
                cands = sorted(
                    (p for p in inf_dir.glob("*.log") if is_regular_nonsymlink_file(p)),
                    key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
                    reverse=True,
                )
                if cands:
                    target_file = cands[0]
        else:
            dl_name = "training_worker.log"
            if is_real_directory(log_root):
                cands = sorted(
                    (p for p in log_root.glob("training_*.log") if is_regular_nonsymlink_file(p)),
                    key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
                    reverse=True,
                )
                if cands:
                    target_file = cands[0]

        if target_file is not None:
            payload_bytes = _read_log_tail(target_file, app_home)
        else:
            payload_bytes = f"(No {norm_k} log entries recorded on disk yet.)\n".encode("utf-8")
        return Response(
            content=payload_bytes,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{dl_name}"'},
        )

    @router.get("/api/v1/system/worker-logs")
    def get_worker_logs(kind: str = "train", tail: int = 120) -> dict[str, Any]:
        """Return a bounded, secret-redacted tail of the newest training or inference worker log file."""
        from ..diagnostics import _read_log_tail

        safe_tail = max(10, min(500, int(tail)))
        log_root = app_home / "logs"
        try:
            if log_root.exists():
                reject_linked_path_components(app_home, log_root, label="Worker log directory")
        except PathBoundaryError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if kind == "missed":
            missed_log = log_root / "missed_detections_diagnostics.log"
            if is_regular_nonsymlink_file(missed_log):
                redacted_m = _read_log_tail(missed_log, app_home).decode("utf-8", errors="replace")
                m_lines = redacted_m.splitlines()
                return {
                    "ok": True,
                    "log_file": str(missed_log),
                    "content": "\n".join(m_lines[-safe_tail:]) or "(missed-issue diagnostics log is empty)",
                }
            return {
                "ok": True,
                "log_file": str(missed_log),
                "content": "(no missed-issue diagnostic entries recorded yet — draw & save or import missed GeoJSON issues, or click 'Check in raw image & diagnose miss')",
            }
        inf_dir = log_root / "inference_workers"
        search_dir = inf_dir if kind == "detect" and is_real_directory(inf_dir) else log_root
        if not is_real_directory(search_dir):
            return {"ok": True, "log_file": "", "content": "(no log directory created yet)"}
        candidates = sorted(
            [p for p in search_dir.glob("*.log") if is_regular_nonsymlink_file(p)],
            key=lambda p: p.lstat().st_mtime,
            reverse=True,
        )
        if not candidates and search_dir != log_root and is_real_directory(log_root):
            candidates = sorted(
                [p for p in log_root.glob("*.log") if is_regular_nonsymlink_file(p)],
                key=lambda p: p.lstat().st_mtime,
                reverse=True,
            )
        if not candidates:
            return {"ok": True, "log_file": "", "content": "(no worker log files found yet)"}
        newest = candidates[0]
        redacted_tail = _read_log_tail(newest, app_home).decode("utf-8", errors="replace")
        lines = redacted_tail.splitlines()
        return {"ok": True, "log_file": newest.name, "content": "\n".join(lines[-safe_tail:]) or "(log file is empty)"}

    def _resolve_parity_onnx_model(requested: str = "") -> Path:
        if requested:
            candidate = Path(requested).expanduser()
            if is_regular_nonsymlink_file(candidate) and candidate.suffix.lower() == ".onnx":
                return candidate.resolve()
            raise HTTPException(status_code=422, detail=f"Valid .onnx model file not found: {requested}")
        try:
            active_wp = str(UIStateStore(app_home / "ui_state.json").get().get("weightsPath") or "").strip()
            if active_wp:
                active_cand = Path(active_wp).expanduser()
                if is_regular_nonsymlink_file(active_cand) and active_cand.suffix.lower() == ".onnx":
                    return active_cand.resolve()
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 1542", exc_info=True)
        try:
            proj = store.ensure_default_project()
            rows = store.list_project_records(proj["id"], "models")
            for rec in sorted(rows, key=lambda x: str(x.get("created_at") or ""), reverse=True):
                wp = str(rec.get("weights_path") or "").strip()
                if wp:
                    reg_cand = Path(wp).expanduser()
                    if is_regular_nonsymlink_file(reg_cand) and reg_cand.suffix.lower() == ".onnx":
                        return reg_cand.resolve()
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 1553", exc_info=True)
        weights_cfg = str(settings.get().get("PATHS", {}).get("WeightsFolder", "") or "").strip()
        search_dirs: list[Path] = ([Path(weights_cfg).expanduser()] if weights_cfg else []) + [
            app_home / "models", app_home / "weights", app_home / "runs", repo_root / "models",
        ]
        found: list[Path] = []
        for folder in search_dirs:
            if folder.is_dir():
                found.extend(item for item in folder.rglob("*.onnx") if is_regular_nonsymlink_file(item))
        if not found:
            raise HTTPException(
                status_code=422,
                detail="No .onnx model found. Select, upload, or export a validated .onnx model first.",
            )
        found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return found[0].resolve()

    @router.post("/api/v1/system/onnx-parity")
    def run_onnx_parity_check(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run onnx_provider_parity.py to verify CPU vs GPU ONNX numerical parity."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="ONNX parity check is only available in local desktop mode.")
        import subprocess
        from ..bundle_paths import is_frozen_exe, windows_no_window_flags
        requested_model = str((payload or {}).get("model") or "").strip()
        model_path = _resolve_parity_onnx_model(requested_model)
        if is_frozen_exe():
            cmd = [sys.executable, "--internal-onnx-parity", str(model_path)]
        else:
            script = repo_root / "onnx_provider_parity.py"
            if not script.is_file():
                raise HTTPException(status_code=404, detail="onnx_provider_parity.py not found.")
            cmd = [sys.executable, str(script), str(model_path)]
        proc = subprocess.run(
            cmd,
            cwd=str(repo_root), capture_output=True, text=True, timeout=90,
            creationflags=windows_no_window_flags(),
        )
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return {"ok": proc.returncode == 0, "exit_code": proc.returncode, "model": str(model_path), "output": output.strip() or "(no output)"}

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
            if any(ch in val for ch in ("\r", "\n", "\x00")):
                raise HTTPException(status_code=422, detail=f"Invalid control character in {payload_key}.")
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


    @router.get("/api/v1/system/gpu-status")
    def get_live_gpu_vram_status() -> dict[str, Any]:
        """Check live CUDA availability, VRAM total/allocated/free, and GPU utilization %."""
        from ..mcp_vlm_eval import collect_gpu_status
        return collect_gpu_status(store=store)

    @router.get("/api/v1/system/torch-status")
    def get_torch_accelerator_status() -> dict[str, Any]:
        """Inspect installed PyTorch / TorchVision / CUDA versions and detected NVIDIA driver channel."""
        info: dict[str, Any] = {"torch_installed": False, "torch_version": None, "cuda_available": False, "cuda_version": None, "gpu_name": None, "recommended_channel": "cpu"}
        try:
            import torch
            info["torch_installed"] = True
            info["torch_version"] = getattr(torch, "__version__", None)
            info["cuda_version"] = getattr(torch.version, "cuda", None)
            info["cuda_available"] = bool(torch.cuda.is_available())
            if info["cuda_available"]:
                info["gpu_name"] = str(torch.cuda.get_device_name(0))
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 1701", exc_info=True)
        try:
            import install_torch as _it
            drv = _it.detect_driver()
            ch, _ = _it.choose_index(drv)
            info["nvidia_smi_summary"] = (drv or "").splitlines()[0] if drv else None
            info["recommended_channel"] = ch
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 1709", exc_info=True)
        return info

    @router.post("/api/v1/system/install-torch")
    def run_install_torch_channel(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Expose install_torch.py (--channel auto|cpu|cu126|cu128|cu130 / --verify) directly in the UI."""
        if deploy_mode != "desktop":
            raise HTTPException(status_code=403, detail="PyTorch channel installer is only available in local desktop mode.")
        import subprocess
        from ..bundle_paths import windows_no_window_flags
        body = payload or {}
        channel = str(body.get("channel") or "auto").strip().lower()
        if channel not in {"auto", "cpu", "cu126", "cu128", "cu130", "cu132"}:
            raise HTTPException(status_code=422, detail="Unsupported PyTorch channel.")
        verify_only = bool(body.get("verify_only", False))
        script = repo_root / "install_torch.py"
        if not script.is_file():
            raise HTTPException(status_code=404, detail="install_torch.py not found.")
        log_file = app_home / "logs" / f"install_torch_{channel}.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(script), "--channel", channel, "--log", str(log_file)]
        if verify_only:
            cmd.append("--verify")
        proc = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, timeout=600 if not verify_only else 45, creationflags=windows_no_window_flags())
        return {
            "ok": proc.returncode == 0,
            "channel": channel,
            "verify_only": verify_only,
            "return_code": proc.returncode,
            "output": ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip(),
            "log_file": str(log_file),
        }

    @router.post("/api/v1/system/preflight")
    def run_local_deployment_preflight(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run thermoai.deployment.run_preflight() directly from the UI without CLI commands."""
        from ..deployment import run_preflight
        profile = str((payload or {}).get("profile") or "auto").strip()
        if profile not in {"auto", "cpu", "cu126", "cu128", "cu130", "cu132"}:
            profile = "auto"
        is_desktop = (deploy_mode == "desktop")
        return run_preflight(app_root=repo_root, app_home=app_home, create_directories=is_desktop, skip_pip_check=(not is_desktop))

    @router.get("/api/v1/system/deployment-profiles")
    def get_system_deployment_profiles() -> dict[str, Any]:
        """AUD-27: Inspect local-host vs cloud-host deployment profile readiness and Compose overlays."""
        from ..deployment import get_deployment_profile_matrix
        return get_deployment_profile_matrix(repo_root, app_home)

    return router
