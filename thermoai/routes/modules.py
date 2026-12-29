"""Plug-and-play Modules & Connectors switchboard routes (`GET/PATCH /api/v1/modules`)."""
from __future__ import annotations

from typing import Any

from ..connectors.registry import ConnectorRegistry

try:
    from fastapi import APIRouter, Body, HTTPException
except ImportError:  # pragma: no cover - headless fallback
    APIRouter = Any  # type: ignore[misc,assignment]
    def Body(default=None, **_kw):  # type: ignore[no-redef]
        return default
    class HTTPException(Exception):  # type: ignore[no-redef]
        def __init__(self, status_code: int, detail: str = "") -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail



def build_router(registry: ConnectorRegistry) -> APIRouter:
    """Execute build router."""
    router = APIRouter(tags=["modules"])

    @router.get("/api/v1/modules")
    def list_modules() -> dict[str, Any]:
        """Return all registered built-in, plugin, and webhook modules with current enabled/health state."""
        items = registry.list_modules()
        return {
            "modules": items,
            "enabled_modules": [m["module_id"] for m in items if m["enabled"]],
            "count": len(items),
        }

    @router.patch("/api/v1/modules/{module_id}")
    def update_module_state(module_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Toggle an optional module ON or OFF cleanly without requiring a server restart."""
        if not isinstance(payload, dict) or "enabled" not in payload:
            raise HTTPException(status_code=422, detail="Provide a boolean 'enabled' field.")
        try:
            updated = registry.set_enabled(module_id, bool(payload["enabled"]))
            return {"ok": True, "module": updated}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/api/v1/modules/{module_id}/health")
    def check_module_health(module_id: str) -> dict[str, Any]:
        """Run the module's lightweight healthcheck without loading disabled modules."""
        try:
            return registry.healthcheck_module(module_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/api/v1/modules/webhooks", status_code=201)
    def register_webhook_module(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Register an SSRF-validated external HTTP webhook connector with optional encrypted HMAC secret."""
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="Webhook payload must be a JSON object.")
        display_name = str(payload.get("display_name") or "").strip()
        raw_id = str(payload.get("module_id") or "").strip()
        if not raw_id and display_name:
            slug = "".join(ch if ch.isalnum() else "_" for ch in display_name.lower()).strip("_")[:48]
            raw_id = f"webhook.{slug or 'custom'}"
        events_raw = payload.get("events")
        if isinstance(events_raw, str):
            events_list = [e.strip() for e in events_raw.split(",") if e.strip()]
        elif isinstance(events_raw, list):
            events_list = [str(e).strip() for e in events_raw if str(e).strip()]
        else:
            events_list = ["detection.completed"]
        try:
            created = registry.register_webhook_connector(
                module_id=raw_id,
                display_name=display_name or raw_id,
                connector_slot=str(payload.get("connector_slot") or "ExportSinkConnector").strip(),
                url=str(payload.get("url") or "").strip(),
                events=events_list,
                timeout_seconds=float(payload.get("timeout_seconds") or 10.0),
                secret=(None if payload.get("secret") is None else str(payload.get("secret")).strip()),
            )
            return {"ok": True, "module": created}
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.delete("/api/v1/modules/webhooks/{module_id}")
    def delete_webhook_module(module_id: str) -> dict[str, Any]:
        """Remove a registered external webhook connector and clear its stored secret."""
        try:
            return registry.unregister_webhook_connector(module_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/api/v1/modules/{module_id}/test-ping")
    def test_ping_webhook_module(module_id: str, payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        """Send an SSRF-validated, HMAC-signed test ping to a registered webhook connector."""
        timeout_s = (payload or {}).get("timeout_seconds") if isinstance(payload, dict) else None
        try:
            return registry.ping_webhook_connector(module_id, timeout_seconds=float(timeout_s) if timeout_s else None)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
