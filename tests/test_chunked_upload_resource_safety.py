from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from fastapi import HTTPException
from fastapi.testclient import TestClient
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from thermoai.api import create_app
from thermoai.routes.chunked_uploads import (
    _estimate_cog_output_bytes,
    _receive_chunk_to_spool,
    _required_assembly_free_bytes,
    _required_upload_admission_bytes,
)


def _small_geotiff() -> bytes:
    data = np.zeros((1, 128, 128), dtype=np.uint16)
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff", width=128, height=128, count=1, dtype="uint16",
            crs="EPSG:32643", transform=from_origin(500000, 1500000, 0.1, 0.1),
        ) as dataset:
            dataset.write(data)
        return memory.read()


class _ChunkRequest:
    def __init__(self, parts: list[bytes]):
        self._parts = parts

    async def stream(self):
        for part in self._parts:
            yield part


def test_upload_admission_reserves_staged_and_assembly_copies():
    size = 10 * 1024**3
    old_single_copy_check = size + int(size * 0.05)
    required = _required_upload_admission_bytes(0, size)
    assert required > old_single_copy_check
    assert required >= 2 * size + int(size * 0.05)


def test_cog_admission_includes_uncompressed_pixels_and_overviews():
    raster = SimpleNamespace(width=1000, height=500, count=2, dtypes=("uint16", "float32"))
    # 1,000 * 500 * (2 + 4) * 1.5
    assert _estimate_cog_output_bytes(raster, source_size=100_000) == 4_500_000


def test_assembly_free_space_reserve_includes_safety_margin():
    size = 4 * 1024**3
    assert _required_assembly_free_bytes(size) >= size + 256 * 1024**2


def test_request_body_streams_to_disk_spool_and_hashes_incrementally(tmp_path: Path):
    async def exercise():
        path = tmp_path / "chunk.spool"
        with path.open("w+b") as spool:
            received, digest = await _receive_chunk_to_spool(
                _ChunkRequest([b"solar-", b"panel-", b"thermal"]), 19, spool
            )
            spool.seek(0)
            stored = spool.read()
        return received, digest, stored

    received, digest, stored = asyncio.run(exercise())
    assert received == 19
    assert stored == b"solar-panel-thermal"
    assert digest == hashlib.sha256(stored).hexdigest()


def test_request_body_stream_rejects_oversized_and_short_chunks(tmp_path: Path):
    async def oversized():
        with (tmp_path / "oversized.spool").open("w+b") as spool:
            return await _receive_chunk_to_spool(_ChunkRequest([b"123", b"456"]), 5, spool)

    async def short():
        with (tmp_path / "short.spool").open("w+b") as spool:
            return await _receive_chunk_to_spool(_ChunkRequest([b"123"]), 5, spool)

    with pytest.raises(HTTPException) as too_large:
        asyncio.run(oversized())
    assert too_large.value.status_code == 413

    with pytest.raises(HTTPException) as too_short:
        asyncio.run(short())
    assert too_short.value.status_code == 400


def test_stale_chunk_temp_does_not_break_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app"))
    app = create_app(tmp_path / "app" / "solar.sqlite3")
    payload = _small_geotiff()
    with TestClient(app) as client:
        started = client.post("/api/v1/uploads/chunked", json={
            "filename": "stale-temp.tif", "total_size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(), "chunk_size": 262144,
        })
        assert started.status_code == 200, started.text
        upload_id = started.json()["upload_id"]
        session = tmp_path / "app" / "uploads" / "staging" / upload_id
        # Simulate a deterministic temporary left by an older interrupted writer.
        (session / "chunk-00000000.part.tmp").write_bytes(b"stale partial")
        size = 262144
        for index in range((len(payload) + size - 1) // size):
            response = client.put(
                f"/api/v1/uploads/chunked/{upload_id}/{index}",
                content=payload[index * size:(index + 1) * size],
                headers={"Content-Type": "application/octet-stream"},
            )
            assert response.status_code == 200, response.text
        complete = client.post(f"/api/v1/uploads/chunked/{upload_id}/complete")
    assert complete.status_code == 200, complete.text
    with rasterio.open(complete.json()["path"]) as dataset:
        assert dataset.width == 128 and dataset.height == 128


def test_upload_start_rejects_disk_that_cannot_hold_staging_and_assembly(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app"))
    monkeypatch.setenv("SOLARPV_UPLOAD_MAX_STAGING_GIB", "200")
    requested = 10 * 1024**3
    # This would pass the old one-copy-plus-5% check but cannot hold both staged
    # chunks and an assembled output concurrently.
    monkeypatch.setattr(
        "thermoai.routes.chunked_uploads.shutil.disk_usage",
        lambda _path: SimpleNamespace(free=int(requested * 1.5), total=requested * 4, used=0),
    )
    app = create_app(tmp_path / "app" / "solar.sqlite3")
    with TestClient(app) as client:
        response = client.post("/api/v1/uploads/chunked", json={
            "filename": "large-site.tif", "total_size": requested,
            "sha256": "a" * 64, "chunk_size": 16 * 1024 * 1024,
        })
    assert response.status_code == 507
    assert "assembly capacity" in response.text.lower()


def test_complete_rechecks_assembly_space_and_keeps_session_resumable(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app"))
    free = {"value": 2 * 1024**3}
    monkeypatch.setattr(
        "thermoai.routes.chunked_uploads.shutil.disk_usage",
        lambda _path: SimpleNamespace(free=free["value"], total=4 * 1024**3, used=0),
    )
    app = create_app(tmp_path / "app" / "solar.sqlite3")
    payload = _small_geotiff()
    with TestClient(app) as client:
        started = client.post("/api/v1/uploads/chunked", json={
            "filename": "resumable-after-space-check.tif", "total_size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(), "chunk_size": 262144,
        })
        assert started.status_code == 200, started.text
        upload_id = started.json()["upload_id"]
        chunk_size = started.json()["chunk_size"]
        for index in range(started.json()["chunk_count"]):
            response = client.put(
                f"/api/v1/uploads/chunked/{upload_id}/{index}",
                content=payload[index * chunk_size:(index + 1) * chunk_size],
                headers={"Content-Type": "application/octet-stream"},
            )
            assert response.status_code == 200, response.text
        free["value"] = 0
        completed = client.post(f"/api/v1/uploads/chunked/{upload_id}/complete")
        status = client.get(f"/api/v1/uploads/chunked/{upload_id}/status")
    assert completed.status_code == 507
    assert status.status_code == 200
    assert status.json()["received_chunk_count"] == started.json()["chunk_count"]


def test_concurrent_chunk_stream_limit_has_safe_bounds(monkeypatch):
    from thermoai.routes.chunked_uploads import _concurrent_chunk_stream_limit

    monkeypatch.delenv("SOLARPV_UPLOAD_MAX_CONCURRENT_CHUNKS", raising=False)
    assert _concurrent_chunk_stream_limit() == 4
    monkeypatch.setenv("SOLARPV_UPLOAD_MAX_CONCURRENT_CHUNKS", "16")
    assert _concurrent_chunk_stream_limit() == 16
    monkeypatch.setenv("SOLARPV_UPLOAD_MAX_CONCURRENT_CHUNKS", "17")
    with pytest.raises(RuntimeError, match="between 1 and 16"):
        _concurrent_chunk_stream_limit()


def test_cog_space_failure_keeps_original_chunks_resumable(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app"))
    free = {"value": 2 * 1024**3}
    monkeypatch.setattr(
        "thermoai.routes.chunked_uploads.shutil.disk_usage",
        lambda _path: SimpleNamespace(free=free["value"], total=4 * 1024**3, used=0),
    )
    monkeypatch.setattr(
        "thermoai.routes.chunked_uploads._estimate_cog_output_bytes",
        lambda _dataset, _size: 500 * 1024**2,
    )
    app = create_app(tmp_path / "app" / "solar.sqlite3")
    payload = _small_geotiff()
    with TestClient(app) as client:
        started = client.post("/api/v1/uploads/chunked", json={
            "filename": "cog-space-check.tif", "total_size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(), "chunk_size": 262144,
            "convert_to_cog": True,
        })
        assert started.status_code == 200, started.text
        upload_id = started.json()["upload_id"]
        chunk_size = started.json()["chunk_size"]
        for index in range(started.json()["chunk_count"]):
            response = client.put(
                f"/api/v1/uploads/chunked/{upload_id}/{index}",
                content=payload[index * chunk_size:(index + 1) * chunk_size],
                headers={"Content-Type": "application/octet-stream"},
            )
            assert response.status_code == 200, response.text
        free["value"] = 300 * 1024**2
        completed = client.post(f"/api/v1/uploads/chunked/{upload_id}/complete")
        status = client.get(f"/api/v1/uploads/chunked/{upload_id}/status")
    assert completed.status_code == 507
    assert "COG output" in completed.text
    assert status.status_code == 200
    assert status.json()["received_chunk_count"] == started.json()["chunk_count"]


def test_folder_upload_records_safe_retention_ownership_marker(tmp_path: Path) -> None:
    payload = b"time,latitude,longitude\\n12:30,1.0,2.0\\n"
    with TestClient(create_app(tmp_path / "app.sqlite3")) as client:
        response = client.post("/api/v1/uploads/chunked", json={
            "filename": "locations.pos",
            "relative_path": "ManagedSurvey/calibration/locations.pos",
            "total_size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "chunk_size": 256 * 1024,
        })
        assert response.status_code == 200, response.text
        upload_id = response.json()["upload_id"]
        assert client.put(f"/api/v1/uploads/chunked/{upload_id}/0", content=payload).status_code == 200
        complete = client.post(f"/api/v1/uploads/chunked/{upload_id}/complete")
        assert complete.status_code == 200, complete.text
    folder = Path(complete.json()["folder_path"])
    assert (folder / "calibration" / "locations.pos").read_bytes() == payload
    assert (folder / ".solarpv-completed-upload").read_bytes() == b"SolarPV completed browser-folder upload v1\\n"
