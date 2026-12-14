"""Settings and browser-state routes with application services injected by the API composition layer."""
from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, HTTPException

from ..schemas import SettingsPatch, SettingsReset, UIStatePatch
from ..secret_store import SecretStoreError
from ..settings import PRESETS, SCHEMA, SettingsError, apply_preset
from ..ui_state import UIStateError

# Placeholder the UI sees in place of the real key, and sends back unchanged when the
# person didn't touch the field -- that round-trip is how we avoid ever re-saving (or
# clearing) a secret the caller never actually meant to change.
_AI_KEY_MASK = "********"


def _mask_ai_key(data: dict[str, Any], secret_store: Any, vlm_secret_store: Any = None) -> dict[str, dict[str, Any]]:
    """Replace the AI Co-Pilot and VLM API keys with a mask (or '') before leaving this process."""
    section = data.get("AI_COPILOT")
    if isinstance(section, dict) and "ApiKey" in section:
        section["ApiKey"] = _AI_KEY_MASK if (secret_store is not None and secret_store.has_value()) else ""
    vlm_section = data.get("VLM")
    if isinstance(vlm_section, dict) and "ApiKey" in vlm_section:
        vlm_section["ApiKey"] = _AI_KEY_MASK if (vlm_secret_store is not None and vlm_secret_store.has_value()) else ""
    return data


def build_router(*, settings: Any, ui_state: Any, backup_lock: threading.RLock, secret_store: Any = None, vlm_secret_store: Any = None) -> APIRouter:
    """Build settings routes around caller-owned stores and backup coordination.

    ``secret_store`` (thermoai.secret_store.SecretStore) holds the AI Co-Pilot API key,
    encrypted, in its own file -- it is never written into user_settings.json. Pass None
    to disable the AI Co-Pilot key field entirely (it will just read back as "").
    """
    router = APIRouter(tags=["settings"])

    @router.get("/api/v1/settings/schema")
    def settings_schema() -> dict[str, Any]:
        return {"sections": SCHEMA, "presets": PRESETS}

    @router.get("/api/v1/settings")
    def get_settings() -> dict[str, dict[str, Any]]:
        return _mask_ai_key(settings.get(), secret_store, vlm_secret_store)

    @router.put("/api/v1/settings")
    def put_settings(request: SettingsPatch) -> dict[str, Any]:
        # Pull the AI/VLM API keys out of the generic patch before they ever reach SettingsStore:
        # that store writes plain JSON, and a credential must never land there, not even
        # for one write. The mask placeholder means "leave it alone"; "" means "clear it".
        values = {sid: dict(vals) for sid, vals in request.values.items()}
        ai_section = values.get("AI_COPILOT")
        pending_key: str | None = None
        if isinstance(ai_section, dict) and "ApiKey" in ai_section:
            raw_key = str(ai_section.pop("ApiKey", "")).strip()
            if raw_key != _AI_KEY_MASK:
                pending_key = raw_key
            if not ai_section:
                del values["AI_COPILOT"]
        vlm_section = values.get("VLM")
        pending_vlm_key: str | None = None
        if isinstance(vlm_section, dict) and "ApiKey" in vlm_section:
            raw_vlm_key = str(vlm_section.pop("ApiKey", "")).strip()
            if raw_vlm_key != _AI_KEY_MASK:
                pending_vlm_key = raw_vlm_key
            if not vlm_section:
                del values["VLM"]
        try:
            with backup_lock:
                result = settings.update(values)
                if pending_key is not None and secret_store is not None:
                    if pending_key:
                        secret_store.set(pending_key)
                    else:
                        secret_store.clear()
                if pending_vlm_key is not None and vlm_secret_store is not None:
                    if pending_vlm_key:
                        vlm_secret_store.set(pending_vlm_key)
                    else:
                        vlm_secret_store.clear()
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except SecretStoreError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _mask_ai_key(result, secret_store, vlm_secret_store)

    @router.post("/api/v1/settings/reset")
    def reset_settings(request: SettingsReset) -> dict[str, Any]:
        try:
            with backup_lock:
                result = settings.reset(request.sections)
                # Resetting the AI_COPILOT / VLM section clears Provider/Model in the JSON file;
                # clear the encrypted key alongside them so "reset" really means reset.
                if secret_store is not None and (request.sections is None or "AI_COPILOT" in request.sections):
                    secret_store.clear()
                if vlm_secret_store is not None and (request.sections is None or "VLM" in request.sections):
                    vlm_secret_store.clear()
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _mask_ai_key(result, secret_store, vlm_secret_store)

    @router.post("/api/v1/settings/preset/{name}")
    def load_preset(name: str) -> dict[str, Any]:
        try:
            with backup_lock:
                result = apply_preset(settings, name)
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _mask_ai_key(result, secret_store, vlm_secret_store)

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
