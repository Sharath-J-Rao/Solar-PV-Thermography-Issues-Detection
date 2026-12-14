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
        from ..email_delivery import enabled, history
        return {"enabled": enabled(), "provider": "Gmail SMTP", "configured": bool(os.getenv("SOLARPV_SMTP_USER") and os.getenv("SOLARPV_SMTP_PASSWORD") and os.getenv("SOLARPV_EMAIL_TO")), "automatic": os.getenv("SOLARPV_EMAIL_AUTO") == "1", "deliveries": history(app_home) if enabled() else []}

    @router.post("/api/v1/system/email/test")
    def test_email() -> dict[str, Any]:
        from ..email_delivery import enabled, send
        import uuid
        if not enabled():
            raise HTTPException(409, "Email is disabled.")
        try:
            send(None, "test", uuid.uuid4().hex)
        except Exception as exc:
            raise HTTPException(502, f"Email delivery failed: {type(exc).__name__}") from exc
        return {"sent": True}

    @router.post("/api/v1/system/email/detection/{job_id}")
    def queue_detection_email(job_id: str) -> dict[str, Any]:
        from ..email_delivery import enabled, enqueue
        if not enabled():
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
        if not enabled() or not retry(app_home, delivery_id):
            raise HTTPException(409, "Delivery cannot be retried.")
        return {"status": "queued"}

    return router
