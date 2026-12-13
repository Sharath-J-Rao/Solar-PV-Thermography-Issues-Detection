from __future__ import annotations

import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from thermoai.routes.settings import build_router
from thermoai.schemas import CreateProjectRequest, DetectRequest, SettingsPatch
from thermoai.settings import SettingsStore
from thermoai.ui_state import UIStateStore


def test_extracted_settings_router_uses_injected_stores(tmp_path) -> None:
    settings = SettingsStore(tmp_path / "settings.json")
    ui_state = UIStateStore(tmp_path / "ui-state.json")
    app = FastAPI()
    app.include_router(build_router(settings=settings, ui_state=ui_state, backup_lock=threading.RLock()))
    client = TestClient(app)

    response = client.put("/api/v1/settings", json={"values": {"DETECTION": {"Provider": "DmlExecutionProvider"}}})
    assert response.status_code == 200
    assert response.json()["DETECTION"]["Provider"] == "DmlExecutionProvider"
    assert settings.get()["DETECTION"]["Provider"] == "DmlExecutionProvider"

    saved = client.post("/api/v1/ui-state", json={"values": {"active_tab": "review"}})
    assert saved.status_code == 200
    assert saved.json() == {"saved": True, "count": 1}
    assert client.get("/api/v1/ui-state").json() == {"values": {"active_tab": "review"}}


def test_extracted_schemas_keep_existing_validation_contracts() -> None:
    assert CreateProjectRequest(name="Solar site").name == "Solar site"
    assert DetectRequest(module_dimensions=[]).conf == 0.25
    # SettingsPatch validates the payload shape; the injected settings service
    # validates configured section and field names when an update is submitted.
    assert SettingsPatch(values={"UNKNOWN": {"field": "value"}}).values["UNKNOWN"]
    try:
        CreateProjectRequest(name="")
    except ValidationError:
        pass
    else:
        raise AssertionError("empty project name must remain invalid")

