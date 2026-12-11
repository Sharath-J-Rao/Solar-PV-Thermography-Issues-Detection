from __future__ import annotations

from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from thermoai.api import create_app


def test_annotation_overview_supports_jpeg_source_images(tmp_path: Path) -> None:
    image_path = tmp_path / "source.jpg"
    Image.new("RGB", (240, 120), (220, 80, 30)).save(image_path, quality=95)

    with TestClient(create_app(tmp_path / "app.sqlite3")) as client:
        response = client.get("/api/v1/annotation/overview", params={"path": str(image_path), "max_side": 128})

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("image/png")
    with Image.open(BytesIO(response.content)) as overview:
        assert overview.size == (128, 64)
        assert overview.mode in {"RGB", "RGBA"}


def test_api_rejects_host_header_rebinding(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "app.sqlite3")) as client:
        response = client.get("/api/v1/health", headers={"host": "attacker.example"})
    assert response.status_code == 400


def test_api_rejects_cross_origin_browser_writes(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "app.sqlite3")) as client:
        response = client.put(
            "/api/v1/ui-state",
            headers={"origin": "https://attacker.example"},
            json={"values": {"tab": "training"}},
        )
    assert response.status_code == 403


def test_api_sets_basic_security_headers(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path / "app.sqlite3")) as client:
        response = client.get("/api/v1/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
