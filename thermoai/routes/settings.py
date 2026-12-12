"""Settings and browser-state routes with application services injected by the API composition layer."""
from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, HTTPException

from ..schemas import SettingsPatch, SettingsReset, UIStatePatch
from ..settings import PRESETS, SCHEMA, SettingsError, apply_preset
from ..ui_state import UIStateError


def build_router(*, settings: Any, ui_state: Any, backup_lock: threading.RLock) -> APIRouter:
    """Build settings routes around caller-owned stores and backup coordination."""
    router = APIRouter(tags=["settings"])

    @router.get("/api/v1/settings/schema")
    def settings_schema() -> dict[str, Any]:
        return {"sections": SCHEMA, "presets": PRESETS}

    @router.get("/api/v1/settings")
    def get_settings() -> dict[str, dict[str, Any]]:
        return settings.get()

    @router.put("/api/v1/settings")
    def put_settings(request: SettingsPatch) -> dict[str, Any]:
        try:
            with backup_lock:
                return settings.update(request.values)
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/settings/reset")
    def reset_settings(request: SettingsReset) -> dict[str, Any]:
        try:
            with backup_lock:
                return settings.reset(request.sections)
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/settings/preset/{name}")
    def load_preset(name: str) -> dict[str, Any]:
        try:
            with backup_lock:
                return apply_preset(settings, name)
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/ui-state")
    def get_ui_state() -> dict[str, dict[str, str]]:
        try:
            return {"values": ui_state.get()}
        except UIStateError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @router.put("/api/v1/ui-state")
    @router.post("/api/v1/ui-state")
    def put_ui_state(request: UIStatePatch) -> dict[str, Any]:
        try:
            with backup_lock:
                saved = ui_state.update(request.values)
            return {"saved": True, "count": len(saved)}
        except UIStateError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
