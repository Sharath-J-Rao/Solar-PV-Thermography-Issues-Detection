"""Regression tests for v2.9.6 NWD loss batching, settings helpers, OAuth2 callback, and M365 email."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_m365_provider_and_semicolon_recipients_supported(tmp_path: Path) -> None:
    from thermoai import email_delivery as mail

    mail.save_email_config(
        tmp_path,
        {
            "SOLARPV_EMAIL_ENABLED": "1",
            "SOLARPV_EMAIL_PROVIDER": "m365",
            "SOLARPV_EMAIL_TO": "ops@example.com; qc@example.com",
            "SOLARPV_SMTP_USER": "sender@example.com",
            "SOLARPV_SMTP_PASSWORD": "secret-password",
        },
    )
    assert mail.recipients("SOLARPV_EMAIL_TO", tmp_path) == ["ops@example.com", "qc@example.com"]
    assert mail.configured(tmp_path) is True


def test_setup_component_badges_check_pycolmap_and_fiona(tmp_path: Path, monkeypatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from thermoai.api import create_app

    real_find_spec = importlib.util.find_spec

    def fake_find_spec(name: str, *args, **kwargs):
        if name in {"pycolmap", "fiona", "lightglue"}:
            return None
        if name in {"rasterio", "pyproj", "shapely", "torch"}:
            return SimpleNamespace(name=name)
        return real_find_spec(name, *args, **kwargs)

    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path))
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    monkeypatch.setattr(importlib.util, "find_spec", fake_find_spec)
    app = create_app(tmp_path / "app.sqlite3")
    with TestClient(app) as client:
        resp = client.get("/api/v1/system/setup/components")
        assert resp.status_code == 200
        by_id = {item["id"]: item for item in resp.json()["components"]}
        assert by_id["localization"]["installed"] is False
        assert "pycolmap" in by_id["localization"]["detail"]
        assert by_id["module_vector"]["installed"] is False


def test_gmail_oauth_dynamic_redirect_and_callback_landing_page(tmp_path: Path, monkeypatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from thermoai.api import create_app

    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path))
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    app = create_app(tmp_path / "app.sqlite3")
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        auth_resp = client.post(
            "/api/v1/system/email/gmail/auth-url",
            json={"client_id": "cid.apps.googleusercontent.com"},
        )
        assert auth_resp.status_code == 200
        data = auth_resp.json()
        assert data["redirect_uri"] == "http://127.0.0.1:8765/api/v1/system/email/gmail/callback"
        cb = client.get(
            "/api/v1/system/email/gmail/callback",
            params={"code": "oauth-code-abc", "state": data["state"]},
        )
        assert cb.status_code == 200
        assert "text/html" in cb.headers["content-type"]
        assert "oauth-code-abc" in cb.text


def test_onnx_parity_endpoint_passes_resolved_model_argument(tmp_path: Path, monkeypatch) -> None:
    pytest.importorskip("fastapi")
    import subprocess
    from fastapi.testclient import TestClient
    from thermoai.api import create_app

    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path))
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True)
    onnx_file = models_dir / "validated_obb.onnx"
    onnx_file.write_bytes(b"onnx-placeholder")

    captured: dict[str, list[str]] = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = [str(c) for c in cmd]
        return subprocess.CompletedProcess(cmd, 0, stdout='{"passed": true}', stderr="")

    app = create_app(tmp_path / "app.sqlite3")
    monkeypatch.setattr(subprocess, "run", fake_run)
    with TestClient(app) as client:
        resp = client.post("/api/v1/system/onnx-parity", json={})
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert Path(body["model"]).resolve() == onnx_file.resolve()
        assert captured["cmd"][-1] == str(onnx_file.resolve())
