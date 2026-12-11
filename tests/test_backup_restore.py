"""Regression coverage for checksummed app backup and guarded restore."""
from __future__ import annotations

import io
import json
import zipfile

from fastapi.testclient import TestClient

from thermoai.api import create_app


def _app(tmp_path):
    app = create_app(tmp_path / "app.sqlite3")
    return app, TestClient(app)


def test_backup_download_restore_round_trip_includes_database_and_config(tmp_path):
    app, client = _app(tmp_path)
    first = client.post("/api/v1/projects", json={"name": "Original Project", "settings": {}})
    assert first.status_code == 201
    (tmp_path / "user_settings.json").write_text('{"theme":"dark"}\n', encoding="utf-8")
    (tmp_path / "ui_state.json").write_text('{"active_tab":"training"}\n', encoding="utf-8")

    backup = client.get("/api/v1/backup")
    assert backup.status_code == 200
    assert backup.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
        assert set(archive.namelist()) == {"manifest.json", "database.sqlite3", "user_settings.json", "ui_state.json"}
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["external_references_included"] is False

    second = client.post("/api/v1/projects", json={"name": "Later Project", "settings": {}})
    assert second.status_code == 201
    (tmp_path / "user_settings.json").write_text('{"theme":"light"}\n', encoding="utf-8")

    restored = client.post("/api/v1/backup/restore", content=backup.content,
                           headers={"Content-Type": "application/zip"})
    assert restored.status_code == 200, restored.text
    assert restored.json()["restored"] is True
    assert restored.json()["external_references_included"] is False
    assert [project["name"] for project in client.get("/api/v1/projects").json()] == ["Original Project"]
    assert json.loads((tmp_path / "user_settings.json").read_text(encoding="utf-8")) == {"theme": "dark"}
    assert json.loads((tmp_path / "ui_state.json").read_text(encoding="utf-8")) == {"active_tab": "training"}
    assert (tmp_path / "backups" / restored.json()["safety_backup"].split("/")[-1]).is_file()


def test_restore_rejects_tampered_member_checksum(tmp_path):
    _app_instance, client = _app(tmp_path)
    original = client.get("/api/v1/backup").content
    tampered_stream = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(original), "r") as source, zipfile.ZipFile(tampered_stream, "w") as altered:
        for item in source.infolist():
            payload = source.read(item.filename)
            if item.filename == "database.sqlite3":
                payload = bytes([payload[0] ^ 1]) + payload[1:]
            altered.writestr(item.filename, payload)
    response = client.post("/api/v1/backup/restore", content=tampered_stream.getvalue(),
                           headers={"Content-Type": "application/zip"})
    assert response.status_code == 422
    assert "checksum" in response.json()["detail"].lower()


def test_restore_is_blocked_while_a_job_is_active(tmp_path):
    app, client = _app(tmp_path)
    project = client.post("/api/v1/projects", json={"name": "PV Site", "settings": {}}).json()
    backup = client.get("/api/v1/backup").content
    app.state.store.create_job("active-job", project["id"], None, "inference", {})
    response = client.post("/api/v1/backup/restore", content=backup,
                           headers={"Content-Type": "application/zip"})
    assert response.status_code == 409
    assert "active jobs" in response.json()["detail"].lower()


def test_restore_rejects_non_backup_payload(tmp_path):
    _app_instance, client = _app(tmp_path)
    response = client.post("/api/v1/backup/restore", content=b"not a zip file",
                           headers={"Content-Type": "application/zip"})
    assert response.status_code == 422
