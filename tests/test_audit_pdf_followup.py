from __future__ import annotations

import hashlib

import numpy as np
import rasterio
from fastapi.testclient import TestClient
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from thermoai.api import create_app
from thermoai.inference import InferenceConfig
from thermoai.ui import render_ui_html


def _geotiff_bytes() -> bytes:
    """Create a small two-band GeoTIFF to exercise multi-chunk upload assembly."""
    payload = np.zeros((2, 512, 512), dtype=np.uint8)
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff", width=512, height=512, count=2, dtype="uint8",
            crs="EPSG:32643", transform=from_origin(500000, 1500000, 0.1, 0.1),
        ) as dataset:
            dataset.write(payload)
        return memory.read()


def test_chunked_geotiff_upload_assembles_and_verifies_sha256(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app"))
    app = create_app(tmp_path / "app" / "solar.sqlite3")
    payload = _geotiff_bytes()
    headers = {"Content-Type": "application/octet-stream"}
    with TestClient(app) as client:
        start = client.post("/api/v1/uploads/chunked", json={
            "filename": "site_ortho.tif", "total_size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(), "chunk_size": 262144,
        })
        assert start.status_code == 200, start.text
        upload = start.json()
        chunk_size = upload["chunk_size"]
        for index in range(upload["chunk_count"]):
            part = payload[index * chunk_size:(index + 1) * chunk_size]
            response = client.put(
                f"/api/v1/uploads/chunked/{upload['upload_id']}/{index}",
                content=part, headers=headers,
            )
            assert response.status_code == 200, response.text
        complete = client.post(f"/api/v1/uploads/chunked/{upload['upload_id']}/complete")
    assert complete.status_code == 200, complete.text
    result = complete.json()
    assert result["sha256"] == hashlib.sha256(payload).hexdigest()
    with rasterio.open(result["path"]) as dataset:
        assert dataset.count == 2
        assert dataset.width == 512 and dataset.height == 512


def test_chunked_geotiff_upload_rejects_missing_chunk(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app"))
    app = create_app(tmp_path / "app" / "solar.sqlite3")
    payload = b"x" * 300000
    with TestClient(app) as client:
        start = client.post("/api/v1/uploads/chunked", json={
            "filename": "incomplete.tif", "total_size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(), "chunk_size": 262144,
        })
        upload = start.json()
        response = client.put(
            f"/api/v1/uploads/chunked/{upload['upload_id']}/0",
            content=payload[:262144], headers={"Content-Type": "application/octet-stream"},
        )
        assert response.status_code == 200
        complete = client.post(f"/api/v1/uploads/chunked/{upload['upload_id']}/complete")
    assert complete.status_code == 409


def test_chunked_geotiff_upload_rejects_invalid_raster_payload(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path / "app"))
    app = create_app(tmp_path / "app" / "solar.sqlite3")
    payload = b"not-a-tiff"
    with TestClient(app) as client:
        start = client.post("/api/v1/uploads/chunked", json={
            "filename": "broken.tif", "total_size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(), "chunk_size": 262144,
        })
        upload = start.json()
        put = client.put(
            f"/api/v1/uploads/chunked/{upload['upload_id']}/0",
            content=payload, headers={"Content-Type": "application/octet-stream"},
        )
        assert put.status_code == 200
        complete = client.post(f"/api/v1/uploads/chunked/{upload['upload_id']}/complete")
    assert complete.status_code == 415


def test_upload_cleanup_reclaims_expired_and_crash_abandoned_storage(tmp_path):
    import json
    import os
    from datetime import datetime, timedelta, timezone

    from thermoai.routes.chunked_uploads import _cleanup_upload_storage

    staging = tmp_path / "staging"
    complete = tmp_path / "complete"
    staging.mkdir()
    complete.mkdir()
    now = datetime.now(timezone.utc)
    expired = staging / ("a" * 32)
    expired.mkdir()
    (expired / "manifest.json").write_text(json.dumps({
        "created_utc": (now - timedelta(hours=30)).isoformat(),
        "last_activity_utc": (now - timedelta(hours=25)).isoformat(),
    }))
    crashed = staging / ("b" * 32)
    crashed.mkdir()
    (crashed / ".manifest.tmp").write_text("partial write")
    old_timestamp = (now - timedelta(hours=25)).timestamp()
    os.utime(crashed, (old_timestamp, old_timestamp))
    recent = staging / ("c" * 32)
    recent.mkdir()
    (recent / "manifest.json").write_text(json.dumps({
        "created_utc": now.isoformat(), "last_activity_utc": now.isoformat(),
    }))
    abandoned_assembly = complete / ("." + "d" * 32 + "." + "e" * 32 + ".partial")
    abandoned_assembly.write_bytes(b"incomplete")
    os.utime(abandoned_assembly, (old_timestamp, old_timestamp))

    _cleanup_upload_storage(staging, complete, now=now)

    assert not expired.exists()
    assert not crashed.exists()
    assert recent.is_dir()
    assert not abandoned_assembly.exists()


def test_ui_html_is_loaded_from_packaged_static_asset():
    html = render_ui_html()
    assert "<title>HelioRise — Solar PV Thermography Workstation</title>" in html
    assert "NativeTileModal" in html


def test_inference_reader_pool_configuration_is_bounded():
    config = InferenceConfig(tile_reader_workers=4, tile_prefetch_batches=4)
    assert config.tile_reader_workers == 4
    assert config.tile_prefetch_batches == 4


def test_inference_reader_pool_rejects_unbounded_values():
    import pytest

    with pytest.raises(ValueError, match="tile reader workers"):
        InferenceConfig(tile_reader_workers=5)
    with pytest.raises(ValueError, match="prefetch batches"):
        InferenceConfig(tile_prefetch_batches=5)


def _child_waits_for_upload_session_lock(session_path, upload_id, attempting, acquired):
    from pathlib import Path

    from thermoai.routes.chunked_uploads import _session_lock

    attempting.set()
    with _session_lock(Path(session_path), upload_id):
        acquired.set()


def test_upload_session_mutations_are_serialized_across_processes(tmp_path):
    import multiprocessing

    from thermoai.routes.chunked_uploads import _session_lock

    upload_id = "e" * 32
    session = tmp_path / "staging" / upload_id
    session.mkdir(parents=True)
    context = multiprocessing.get_context("spawn")
    attempting = context.Event()
    acquired = context.Event()
    child = context.Process(
        target=_child_waits_for_upload_session_lock,
        args=(str(session), upload_id, attempting, acquired),
    )

    with _session_lock(session, upload_id):
        child.start()
        try:
            assert attempting.wait(5), "child process did not start the lock attempt"
            assert not acquired.wait(0.2), "second process bypassed the upload session lock"
        finally:
            # The child must always be released, even if an assertion fails.
            pass

    assert acquired.wait(5), "child process did not acquire the lock after release"
    child.join(timeout=5)
    if child.is_alive():
        child.terminate()
        child.join(timeout=5)
    assert child.exitcode == 0
