from __future__ import annotations

from fastapi.testclient import TestClient

from thermoai.api import create_app


def _hosted_app(tmp_path, monkeypatch):
    data_root = tmp_path / "hosted-data"
    data_root.mkdir()
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "hosted")
    monkeypatch.setenv("SOLARPV_DATA_ROOT", str(data_root))
    monkeypatch.setenv("SOLARPV_API_TOKEN", "t" * 48)
    monkeypatch.setenv("SOLARPV_ALLOWED_HOSTS", "testserver")
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app-home"))
    app = create_app(tmp_path / "app-home" / "solar.sqlite3")
    return app, data_root


def test_hosted_mode_requires_bearer_auth_for_api_but_keeps_health_public(tmp_path, monkeypatch):
    app, _data_root = _hosted_app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        assert client.get("/api/v1/healthz").status_code == 200
        assert client.get("/api/v1/projects").status_code == 401
        response = client.get("/api/v1/projects", headers={"Authorization": "Bearer " + "t" * 48})
        assert response.status_code == 200, response.text


def test_hosted_mode_rejects_absolute_paths_outside_data_root(tmp_path, monkeypatch):
    app, _data_root = _hosted_app(tmp_path, monkeypatch)
    headers = {"Authorization": "Bearer " + "t" * 48}
    with TestClient(app) as client:
        response = client.put("/api/v1/labels/label", json={
            "root": str(tmp_path / "outside"), "image": "sample.png", "text": "",
        }, headers=headers)
    assert response.status_code == 403
    assert "outside SOLARPV_DATA_ROOT" in response.json()["detail"]


def test_hosted_mode_allows_paths_inside_data_root(tmp_path, monkeypatch):
    app, data_root = _hosted_app(tmp_path, monkeypatch)
    allowed = data_root / "project"
    allowed.mkdir()
    headers = {"Authorization": "Bearer " + "t" * 48}
    with TestClient(app) as client:
        response = client.post("/api/v1/labels/open", json={"root": str(allowed)}, headers=headers)
    assert response.status_code == 200, response.text


def test_hosted_mode_requires_all_security_environment_values(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "hosted")
    monkeypatch.delenv("SOLARPV_DATA_ROOT", raising=False)
    monkeypatch.delenv("SOLARPV_API_TOKEN", raising=False)
    monkeypatch.delenv("SOLARPV_ALLOWED_HOSTS", raising=False)
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app"))
    import pytest
    with pytest.raises(RuntimeError, match="Hosted mode requires"):
        create_app(tmp_path / "app" / "solar.sqlite3")
