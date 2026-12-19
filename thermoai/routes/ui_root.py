"""Root HTML UI entrypoint route."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse


def build_router(*, ai_copilot_enabled: bool) -> APIRouter:
    """Serve the single-page web UI."""
    router = APIRouter()

    @router.get("/", response_class=HTMLResponse)
    def index() -> str:
        from ..ui import render_ui_html

        return render_ui_html(ai_copilot_enabled=ai_copilot_enabled)

    return router
