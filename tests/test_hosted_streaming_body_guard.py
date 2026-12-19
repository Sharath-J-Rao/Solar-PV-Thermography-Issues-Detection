from __future__ import annotations

import hashlib

import numpy as np
import rasterio
from fastapi.testclient import TestClient
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from starlette.requests import Request

from thermoai.api import create_app


def _tiny_geotiff() -> bytes:
    array = np.zeros((1, 32, 32), dtype=np.uint16)
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff", width=32, height=32, count=1, dtype="uint16",
            crs="EPSG:32643", transform=from_origin(500000, 1500000, 0.1, 0.1),
        ) as dataset:
            dataset.write(array)
        return memory.read()


def test_hosted_binary_chunk_route_is_not_prebuffered_by_path_guard(tmp_path, monkeypatch):
    data_root = tmp_path / "hosted-data"
    data_root.mkdir()
    app_home = tmp_path / "app-home"
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "hosted")
    monkeypatch.setenv("SOLARPV_DATA_ROOT", str(data_root))
    monkeypatch.setenv("SOLARPV_API_TOKEN", "t" * 48)
    monkeypatch.setenv("SOLARPV_ALLOWED_HOSTS", "testserver")
    monkeypatch.setenv("SOLARPV_HOME", str(app_home))

    original_body = Request.body

    async def reject_binary_body_buffering(request):
        if request.method == "PUT" and request.url.path.startswith("/api/v1/uploads/chunked/"):
            raise AssertionError("Hosted middleware must not buffer binary chunk request bodies")
        return await original_body(request)

    monkeypatch.setattr(Request, "body", reject_binary_body_buffering)
    app = create_app(app_home / "solar.sqlite3")
    headers = {"Authorization": "Bearer " + "t" * 48}
    payload = _tiny_geotiff()
    with TestClient(app) as client:
        started = client.post("/api/v1/uploads/chunked", json={
            "filename": "tiny-hosted.tif", "total_size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(), "chunk_size": 262144,
        }, headers=headers)
        assert started.status_code == 200, started.text
        upload_id = started.json()["upload_id"]
        chunk = client.put(
            f"/api/v1/uploads/chunked/{upload_id}/0", content=payload,
            headers={**headers, "Content-Type": "application/octet-stream"},
        )
    assert chunk.status_code == 200, chunk.text


def test_hosted_json_guard_rejects_malformed_deep_and_oversized_bodies(tmp_path, monkeypatch):
    data_root = tmp_path / "data"
    data_root.mkdir()
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "hosted")
    monkeypatch.setenv("SOLARPV_DATA_ROOT", str(data_root))
    monkeypatch.setenv("SOLARPV_API_TOKEN", "t" * 48)
    monkeypatch.setenv("SOLARPV_ALLOWED_HOSTS", "testserver")
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app"))
    app = create_app(tmp_path / "app" / "solar.sqlite3")
    headers = {"Authorization": "Bearer " + "t" * 48, "Content-Type": "application/json"}
    with TestClient(app) as client:
        for body in (b"{", b"[" * 2000 + b"0" + b"]" * 2000):
            response = client.post("/api/v1/uploads/chunked", content=body, headers=headers)
            assert response.status_code == 400, response.text
        response = client.post("/api/v1/uploads/chunked", content=b" " * (16 * 1024 * 1024 + 1), headers=headers)
        assert response.status_code == 413, response.text
        # FastAPI accepts headerless JSON; the hosted guard must inspect it too.
        response = client.post(
            "/api/v1/uploads/chunked",
            content=b'{"root": "../../outside"}',
            headers={"Authorization": "Bearer " + "t" * 48},
        )
        assert response.status_code == 403, response.text
