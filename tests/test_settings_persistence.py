from pathlib import Path
import json

from fastapi.testclient import TestClient

from thermoai.api import create_app
from thermoai.settings import FIELDS, SettingsStore, defaults, training_overrides
from thermoai.ui_state import UIStateStore


def test_settings_survive_new_store_instance(tmp_path: Path) -> None:
    path = tmp_path / "user_settings.json"
    first = SettingsStore(path)
    first.update({"TRAINING": {"Epochs": 222, "Batch": 16}, "UI": {"Theme": "light"}})
    second = SettingsStore(path)
    saved = second.get()
    assert saved["TRAINING"]["Epochs"] == 222
    assert saved["TRAINING"]["Batch"] == 16
    assert saved["UI"]["Theme"] == "light"


def test_settings_corrupt_file_is_preserved_for_recovery(tmp_path: Path) -> None:
    path = tmp_path / "user_settings.json"
    path.write_text("{broken", encoding="utf-8")
    assert SettingsStore(path).get()["TRAINING"]["Epochs"] == 100
    assert not path.exists()
    assert list(tmp_path.glob("user_settings.json.corrupt-*"))


def test_ui_state_survives_new_store_instance_and_keeps_large_values(tmp_path: Path) -> None:
    path = tmp_path / "ui_state.json"
    first = UIStateStore(path)
    large_draft = "x" * (1024 * 1024 + 100)
    first.update({"tab": "training", "p.datasetParent": "D:/PV Data", "annotation.session": large_draft})
    second = UIStateStore(path)
    saved = second.get()
    assert saved["tab"] == "training"
    assert saved["p.datasetParent"] == "D:/PV Data"
    assert saved["annotation.session"] == large_draft


def test_ui_state_api_survives_app_restart(tmp_path: Path) -> None:
    db = tmp_path / "app.sqlite3"
    with TestClient(create_app(db)) as first:
        response = first.put("/api/v1/ui-state", json={"values": {"tab": "detection", "theme": "light"}})
        assert response.status_code == 200
    with TestClient(create_app(db)) as second:
        restored = second.get("/api/v1/ui-state")
        assert restored.status_code == 200
        assert restored.json()["values"] == {"tab": "detection", "theme": "light"}


def test_settings_ui_contains_application_folder_control(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "app.sqlite3")) as client:
        html = client.get("/").text
        assert "Application data &amp; environment folder" in html
        assert "changeApplicationFolder()" in html


def test_ui_state_sendbeacon_post_is_accepted(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "app.sqlite3")) as client:
        response = client.post("/api/v1/ui-state", json={"values": {"tab": "training", "theme": "dark"}})
        assert response.status_code == 200
        assert response.json()["saved"] is True
        assert client.get("/api/v1/ui-state").json()["values"] == {"tab": "training", "theme": "dark"}


def test_settings_api_survives_app_restart(tmp_path: Path) -> None:
    database = tmp_path / "app.sqlite3"
    with TestClient(create_app(database)) as first:
        response = first.put("/api/v1/settings", json={"values": {"TRAINING": {"Epochs": 222, "Batch": 12}}})
        assert response.status_code == 200
    with TestClient(create_app(database)) as second:
        saved = second.get("/api/v1/settings").json()
        assert saved["TRAINING"]["Epochs"] == 222
        assert saved["TRAINING"]["Batch"] == 12


def test_global_folder_paths_change_updates_launcher_pointer(tmp_path: Path, monkeypatch) -> None:
    version_file = tmp_path / "local_state" / "versions" / "2.1.6" / "installation_path.txt"
    shared_dir = tmp_path / "local_state"
    monkeypatch.setenv("SOLARPV_VERSION", "2.1.6")
    monkeypatch.setenv("SOLARPV_VERSION_STATE_FILE", str(version_file))
    monkeypatch.setenv("SOLARPV_SHARED_STATE_DIR", str(shared_dir))
    target = tmp_path / "New Files Folder"
    with TestClient(create_app(tmp_path / "current" / "app.sqlite3")) as client:
        response = client.post("/api/v1/system/folder-path", json={"path": str(target)})
        assert response.status_code == 200
        assert response.json()["restart_required"] is True
        assert Path(version_file).read_text(encoding="utf-8").strip() == str(target.resolve())
        assert (shared_dir / "last_installation_path.txt").read_text(encoding="utf-8").strip() == str(target.resolve())

def test_launcher_uses_validating_path_resolver_and_version_scoped_state() -> None:
    root = Path(__file__).parents[1]
    launcher = (root / "Launch_Solar_PV_Thermography_Detection_App.bat").read_text(encoding="utf-8")
    resolver = (root / "Resolve_Application_Folder.ps1").read_text(encoding="utf-8")
    assert r'set "STATE_FILE=%VERSION_STATE_DIR%\installation_path.txt"' in launcher
    assert 'Resolve_Application_Folder.ps1' in launcher
    assert '-VersionStateFile "%STATE_FILE%"' in launcher
    assert 'set /p "INSTALL_DIR="<"%RESOLVED_PATH_FILE%"' in launcher
    assert 'First launch of v%APP_VERSION%' not in launcher
    assert "Reusing this version's saved application folder" not in launcher
    assert 'GetFullPath($candidate)' in resolver
    assert "rejects relative CMD output" in resolver
    assert "candidate -notmatch" in resolver

def test_ui_store_uses_persistent_cache_before_localstorage() -> None:
    # The UI is a packaged static asset; ui.py only loads it at runtime.
    ui_source = (Path(__file__).parents[1] / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'Object.prototype.hasOwnProperty.call(UI_STATE_CACHE, k)' in ui_source
    assert "navigator.sendBeacon('/api/v1/ui-state', body)" in ui_source


def test_ui_state_structurally_invalid_json_is_preserved(tmp_path: Path) -> None:
    path = tmp_path / "ui_state.json"
    path.write_text('["not", "a", "mapping"]', encoding="utf-8")
    assert UIStateStore(path).get() == {}
    assert not path.exists()
    backups = list(tmp_path.glob("ui_state.json.invalid-*"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8")) == ["not", "a", "mapping"]


def test_ui_state_rejects_non_string_values_without_overwriting_existing_state(tmp_path: Path) -> None:
    path = tmp_path / "ui_state.json"
    store = UIStateStore(path)
    store.update({"tab": "training"})
    before = path.read_text(encoding="utf-8")
    try:
        store.update({"tab": {"nested": "not supported"}})
    except ValueError:
        pass
    else:
        raise AssertionError("Non-string UI-state values must be rejected")
    assert path.read_text(encoding="utf-8") == before


def test_new_training_settings_default_to_nondeterministic_for_cuda_throughput() -> None:
    training = defaults()["TRAINING"]
    assert training["Deterministic"] is False
    assert "can be slower" in FIELDS["TRAINING"]["Deterministic"]["hint"]


def test_saved_deterministic_preference_is_preserved_across_default_change(tmp_path: Path) -> None:
    path = tmp_path / "user_settings.json"
    path.write_text(json.dumps({"TRAINING": {"Deterministic": True}}), encoding="utf-8")
    assert SettingsStore(path).get()["TRAINING"]["Deterministic"] is True


def test_explicit_deterministic_off_is_forwarded_to_ultralytics() -> None:
    settings = defaults()["TRAINING"]
    settings["Deterministic"] = False
    assert training_overrides(settings)["deterministic"] is False
    settings["Deterministic"] = True
    assert training_overrides(settings)["deterministic"] is True

def test_default_onnx_provider_is_auto_without_overriding_saved_cpu(tmp_path: Path) -> None:
    assert defaults()["DETECTION"]["Provider"] == "auto"
    settings = SettingsStore(tmp_path / "user_settings.json")
    assert settings.get()["DETECTION"]["Provider"] == "auto"
    settings.update({"DETECTION": {"Provider": "CPUExecutionProvider"}})
    assert SettingsStore(tmp_path / "user_settings.json").get()["DETECTION"]["Provider"] == "CPUExecutionProvider"


def test_anomaly_copy_location_defaults_to_legacy_sibling_and_can_be_saved(tmp_path: Path) -> None:
    assert defaults()["DETECTION"]["AnomalyOutputMode"] == "sibling"
    store = SettingsStore(tmp_path / "user_settings.json")
    store.update({"DETECTION": {"AnomalyOutputMode": "application"}})
    assert SettingsStore(tmp_path / "user_settings.json").get()["DETECTION"]["AnomalyOutputMode"] == "application"
