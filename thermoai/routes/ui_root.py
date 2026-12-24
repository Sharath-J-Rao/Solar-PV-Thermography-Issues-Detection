"""Root HTML UI entrypoint route."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse


def build_router(*, ai_copilot_enabled: bool) -> APIRouter:
    """Serve the single-page web UI."""
    router = APIRouter()

    @router.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        from ..ui import render_ui_html

        return HTMLResponse(
            content=render_ui_html(ai_copilot_enabled=ai_copilot_enabled),
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )

    @router.get("/project-maintenance", response_class=HTMLResponse)
    def maintenance_page() -> HTMLResponse:
        from pathlib import Path
        path = Path(__file__).resolve().parents[1] / "web" / "project_maintenance.html"
        return HTMLResponse(path.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})

    return router
