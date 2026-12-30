"""Regression coverage for checksummed app backup and guarded restore."""
from __future__ import annotations

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from thermoai.api import create_app


@pytest.fixture
def app_client(tmp_path):
    app = create_app(tmp_path / "app.sqlite3", recover_jobs=False)
    with TestClient(app) as client:
        yield app, client


def test_backup_download_restore_round_trip_includes_database_and_config(tmp_path, app_client):
    app, client = app_client
    first = client.post("/api/v1/projects", json={"name": "Original Project", "settings": {}})
    assert first.status_code == 201
    (tmp_path / "user_settings.json").write_text('{"theme":"dark"}\n', encoding="utf-8")
    (tmp_path / "ui_state.json").write_text('{"active_tab":"training"}\n', encoding="utf-8")

    backup = client.get("/api/v1/backup")
    assert backup.status_code == 200
    assert backup.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
        assert set(archive.namelist()) == {
            "manifest.json", "database.sqlite3", "user_settings.json", "ui_state.json",
            "vlm_review_proposals.sqlite3",
        }
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["external_references_included"] is False
        assert manifest["vlm_pattern_memory_included"] is True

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


def test_backup_restore_preserves_project_visual_pattern_memory(tmp_path, app_client):
    from PIL import Image
    from thermoai.vlm_review import VLMReviewLedger

    app, client = app_client
    project = app.state.store.ensure_default_project()
    image_path = tmp_path / "pattern-reference.png"
    Image.new("RGB", (64, 64), (70, 70, 70)).save(image_path)
    ledger = VLMReviewLedger(tmp_path / "vlm_review_proposals.sqlite3")
    saved = ledger.save_pattern(
        project_id=project["id"], job_id="pattern-source-job",
        name="Persistent edge heating",
        description="Narrow heating along an outer module edge.",
        target_class_index=1, target_class_name="Junction Box Hot",
        detections=[{
            "id": "reference-detection", "asset_path": str(image_path),
            "class_index": 0, "class_name": "Hotspot", "confidence": 0.9,
            "geometry": {"polygon": [[10, 10], [50, 10], [50, 45], [10, 45]]},
        }],
    )

    backup = client.get("/api/v1/backup")
    assert backup.status_code == 200, backup.text
    with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
        assert "vlm_review_proposals.sqlite3" in archive.namelist()
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["vlm_pattern_memory_included"] is True

    # Destroy the current memory DB to prove restore reinstates the saved references.
    (tmp_path / "vlm_review_proposals.sqlite3").unlink()
    restored = client.post("/api/v1/backup/restore", content=backup.content,
                           headers={"Content-Type": "application/zip"})
    assert restored.status_code == 200, restored.text
    assert restored.json()["vlm_pattern_memory_restored"] is True

    reopened = VLMReviewLedger(tmp_path / "vlm_review_proposals.sqlite3")
    patterns = reopened.list_patterns(project["id"])
    assert len(patterns) == 1
    assert patterns[0]["pattern_id"] == saved["pattern_id"]
    assert patterns[0]["name"] == "Persistent edge heating"
    assert patterns[0]["example_count"] == 1
    assert reopened.get_pattern(project["id"], saved["pattern_id"]) is not None


def test_restore_rejects_tampered_member_checksum(tmp_path, app_client):
    _app_instance, client = app_client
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


def test_restore_is_blocked_while_a_job_is_active(tmp_path, app_client):
    app, client = app_client
    project = client.post("/api/v1/projects", json={"name": "PV Site", "settings": {}}).json()
    backup = client.get("/api/v1/backup").content
    app.state.store.create_job("active-job", project["id"], None, "inference", {})
    response = client.post("/api/v1/backup/restore", content=backup,
                           headers={"Content-Type": "application/zip"})
    assert response.status_code == 409
    assert "active jobs" in response.json()["detail"].lower()


def test_restore_rejects_non_backup_payload(tmp_path, app_client):
    _app_instance, client = app_client
    response = client.post("/api/v1/backup/restore", content=b"not a zip file",
                           headers={"Content-Type": "application/zip"})
    assert response.status_code == 422


def test_backup_and_restore_preserve_referenced_inference_evidence_sidecar(tmp_path, app_client):
    from thermoai.inference_evidence import read_image_detection_evidence, write_image_detection_evidence

    app, client = app_client
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "images_only_batch", {})
    job_id = "backup-evidence-job"
    store.create_job(job_id, project["id"], run_id, "inference", {})
    expected = [{"asset_path": "frame.tif", "detections": [{"id": "raw-1"}]}]
    reference = write_image_detection_evidence(tmp_path, project["id"], job_id, expected)
    store.update_job(job_id, status="completed", phase="completed", result={
        "assets": [], "image_detection_evidence_ref": reference,
        "source_image_evidence_compacted": True,
    })

    response = client.get("/api/v1/backup")
    assert response.status_code == 200, response.text
    sidecar_member = reference.replace("\\", "/")
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert sidecar_member in archive.namelist()
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["inference_evidence_included"] is True

    (tmp_path / sidecar_member).unlink()
    restored = client.post("/api/v1/backup/restore", content=response.content,
                           headers={"Content-Type": "application/zip"})
    assert restored.status_code == 200, restored.text
    assert read_image_detection_evidence(tmp_path, project["id"], job_id, reference) == expected


def test_legacy_cache_evidence_reference_remains_readable_and_backup_includes_it(tmp_path, app_client):
    import gzip
    from thermoai.inference_evidence import legacy_evidence_relative_path, read_image_detection_evidence

    app, client = app_client
    store = app.state.store
    project = store.ensure_default_project()
    job_id = "legacy-evidence-job"
    store.create_job(job_id, project["id"], None, "inference", {})
    reference = legacy_evidence_relative_path(project["id"], job_id)
    target = tmp_path / reference
    target.parent.mkdir(parents=True)
    with gzip.open(target, "wt", encoding="utf-8") as stream:
        json.dump([{"asset_path": "old-frame.tif"}], stream)
    store.update_job(job_id, status="completed", phase="completed", result={
        "image_detection_evidence_ref": reference,
    })

    assert read_image_detection_evidence(tmp_path, project["id"], job_id, reference) == [{"asset_path": "old-frame.tif"}]
    response = client.get("/api/v1/backup")
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert reference in archive.namelist()
