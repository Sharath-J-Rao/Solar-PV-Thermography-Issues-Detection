from __future__ import annotations

from contextlib import closing

from pathlib import Path
from fastapi.testclient import TestClient

from thermoai.dataset_index import DatasetIndexError, DatasetIndexService
from thermoai.store import SCHEMA_VERSION, SQLiteStore


def _service(tmp_path: Path, *, allowed_root: Path | None = None, max_entries: int = 100):
    store = SQLiteStore(tmp_path / "index.sqlite3")
    return DatasetIndexService(store, allowed_root=allowed_root, max_entries=max_entries), store


def test_incremental_index_tracks_new_changed_and_missing_files(tmp_path, monkeypatch):
    root = tmp_path / "Training Data" / "Datasets"
    (root / "site-a").mkdir(parents=True)
    image = root / "site-a" / "thermal.tif"
    image.write_bytes(b"fake-raster-one")
    (root / "site-a" / "data.yaml").write_text("train: images/train.txt\n", encoding="utf-8")
    raster_reads = []

    def raster_metadata(path):
        raster_reads.append(path)
        return ({"width": 640, "height": 512, "band_count": 3, "crs": "EPSG:32643"}, "read", None)

    monkeypatch.setattr("thermoai.dataset_index._raster_metadata", raster_metadata)
    service, _store = _service(tmp_path)

    first = service.scan(root)
    assert first["status"] == "completed"
    assert first["file_count"] == 2
    assert first["changed_count"] == 2
    assert first["missing_count"] == 0
    assert len(raster_reads) == 1

    second = service.scan(root)
    assert second["changed_count"] == 0
    assert len(raster_reads) == 1  # unchanged raster headers are reused

    image.write_bytes(b"fake-raster-two-with-new-size")
    (root / "site-a" / "data.yaml").unlink()
    third = service.scan(root)
    assert third["changed_count"] == 1
    assert third["missing_count"] == 1

    listing = service.list_files(root, offset=0, limit=1)
    assert listing["total"] == 1
    assert len(listing["items"]) == 1
    assert listing["items"][0]["metadata"]["width"] == 640
    missing = service.list_files(root, include_missing=True)
    assert missing["total"] == 2
    assert sum(not item["present"] for item in missing["items"]) == 1
    assert service.get_scan(third["scan_id"])["status"] == "completed"
    assert SCHEMA_VERSION == 13


def test_index_rejects_relative_roots_and_hosted_outside_roots(tmp_path):
    allowed = tmp_path / "authorized"
    allowed.mkdir()
    service, _store = _service(tmp_path, allowed_root=allowed)
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        service.scan("relative/path")
    except DatasetIndexError as exc:
        assert "absolute" in str(exc)
    else:
        raise AssertionError("Relative roots must be rejected")

    try:
        service.scan(outside)
    except DatasetIndexError as exc:
        assert "outside" in str(exc).casefold() or "within" in str(exc).casefold()
    else:
        raise AssertionError("Roots outside the hosted data root must be rejected")


def test_directory_index_has_a_hard_scan_limit_and_preserves_existing_index(tmp_path):
    root = tmp_path / "bounded"
    root.mkdir()
    (root / "a.txt").write_text("a", encoding="utf-8")
    service, store = _service(tmp_path, max_entries=2)
    first = service.scan(root)
    assert first["file_count"] == 1
    (root / "b.txt").write_text("b", encoding="utf-8")
    (root / "c.txt").write_text("c", encoding="utf-8")
    try:
        service.scan(root)
    except DatasetIndexError as exc:
        assert "safety limit" in str(exc)
    else:
        raise AssertionError("A scan over the configured entry cap must fail")
    with closing(store.connect()) as connection:
        row = connection.execute(
            "SELECT COUNT(*) FROM dataset_index_files WHERE root_path=? AND present=1",
            (str(root.resolve()).casefold(),),
        ).fetchone()
    assert int(row[0]) == 1


def test_dataset_index_api_jails_hosted_root_and_paginates(tmp_path, monkeypatch):
    from thermoai.api import create_app

    allowed = tmp_path / "data-root"
    allowed.mkdir()
    root = allowed / "datasets"
    root.mkdir()
    (root / "a.yaml").write_text("names: [hotspot]\n", encoding="utf-8")
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "hosted")
    monkeypatch.setenv("SOLARPV_HOME", str(allowed))
    monkeypatch.setenv("SOLARPV_DATA_ROOT", str(allowed))
    monkeypatch.setenv("SOLARPV_API_TOKEN", "x" * 40)
    monkeypatch.setenv("SOLARPV_ALLOWED_HOSTS", "testserver")
    client = TestClient(create_app(allowed / "app.sqlite3"))
    headers = {"Authorization": "Bearer " + "x" * 40}

    allowed_scan = client.post("/api/v1/dataset-index/scan", json={"root": str(root)}, headers=headers)
    assert allowed_scan.status_code == 200, allowed_scan.text
    assert allowed_scan.json()["file_count"] == 1
    page = client.get("/api/v1/dataset-index/files", params={"root": str(root), "limit": 1}, headers=headers)
    assert page.status_code == 200
    assert page.json()["total"] == 1

    outside = tmp_path / "other"
    outside.mkdir()
    denied = client.post("/api/v1/dataset-index/scan", json={"root": str(outside)}, headers=headers)
    assert denied.status_code == 403

