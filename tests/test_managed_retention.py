from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path

from thermoai.retention import cleanup_managed_artifacts
from thermoai.store import SQLiteStore


def _old(path: Path, days: int = 60) -> None:
    stamp = (datetime.now(timezone.utc) - timedelta(days=days)).timestamp()
    os.utime(path, (stamp, stamp))


def test_retention_removes_old_orphaned_virtual_merge_but_preserves_active_reference(tmp_path):
    home = tmp_path / "app"
    (home / "cache" / "datasets").mkdir(parents=True)
    orphan = home / "cache" / "datasets" / "virtual_merge_orphan"
    active = home / "cache" / "datasets" / "virtual_merge_active"
    orphan.mkdir()
    active.mkdir()
    (orphan / "data.yaml").write_text("nc: 1\n", encoding="utf-8")
    (active / "data.yaml").write_text("nc: 1\n", encoding="utf-8")
    _old(orphan)
    _old(active)

    store = SQLiteStore(home / "solar.sqlite")
    project = store.ensure_default_project()
    store.create_job("active-training", project["id"], None, "training", {
        "prepared_dataset_dir": str(active),
    })
    store.update_job("active-training", status="running", phase="training")

    report = cleanup_managed_artifacts(home, store, virtual_merge_retention_days=14)

    assert not orphan.exists()
    assert active.is_dir()
    assert report["virtual_merge_removed"] == [str(orphan.resolve())]
    assert report["virtual_merge_preserved"] == [str(active.resolve())]


def test_retention_deletes_only_old_unreferenced_reviewed_exports(tmp_path):
    home = tmp_path / "app"
    store = SQLiteStore(home / "solar.sqlite")
    project = store.ensure_default_project()
    export_dir = home / "projects" / project["id"] / "exports"
    export_dir.mkdir(parents=True)

    stale = export_dir / "detections_reviewed_old.zip"
    current = export_dir / "detections_reviewed_current.zip"
    stale.write_bytes(b"stale-reviewed-zip")
    current.write_bytes(b"current-reviewed-zip")
    _old(stale, 60)
    _old(current, 60)

    store.create_job("stale-job", project["id"], None, "inference", {})
    store.update_job("stale-job", status="completed", phase="completed", result={})
    store.register_export(project["id"], "image_detection_zip", stale, job_id="stale-job")

    store.create_job("current-job", project["id"], None, "inference", {})
    store.update_job("current-job", status="completed", phase="completed", result={
        "image_detection_zip": {"storage_name": current.name},
    })
    store.register_export(project["id"], "image_detection_zip", current, job_id="current-job")

    report = cleanup_managed_artifacts(home, store, reviewed_zip_retention_days=30)

    assert not stale.exists()
    assert current.is_file()
    assert report["reviewed_zip_removed"] == [str(stale.resolve())]
    remaining = store.list_project_records(project["id"], "exports")
    assert len(remaining) == 1
    assert Path(remaining[0]["path"]).name == current.name


def test_retention_fails_closed_when_job_references_cannot_be_read(tmp_path):
    home = tmp_path / "app"
    cache = home / "cache" / "datasets"
    cache.mkdir(parents=True)
    old_cache = cache / "virtual_merge_keep"
    old_cache.mkdir()
    _old(old_cache)

    class BrokenStore:
        def list_projects(self):
            return [{"id": "project"}]

        def list_project_records(self, *_args):
            raise RuntimeError("database unavailable")

    try:
        cleanup_managed_artifacts(home, BrokenStore())
    except RuntimeError:
        pass
    else:
        raise AssertionError("The retention scan must not continue when references are unavailable")
    assert old_cache.is_dir()


def test_retention_preserves_referenced_evidence_and_removes_only_old_orphan(tmp_path):
    home = tmp_path / "app"
    store = SQLiteStore(home / "solar.sqlite")
    project = store.ensure_default_project()
    evidence_dir = home / "projects" / project["id"] / "evidence" / "inference"
    evidence_dir.mkdir(parents=True)
    referenced = evidence_dir / "job-kept.json.gz"
    orphan = evidence_dir / "job-orphan.json.gz"
    referenced.write_bytes(b"ref")
    orphan.write_bytes(b"orphan")
    _old(referenced, 120)
    _old(orphan, 120)
    store.create_job("job-kept", project["id"], None, "inference", {})
    store.update_job("job-kept", status="completed", phase="completed", result={
        "image_detection_evidence_ref": str(referenced.relative_to(home)).replace("\\", "/"),
    })

    report = cleanup_managed_artifacts(home, store, evidence_retention_days=90)
    assert referenced.is_file()
    assert not orphan.exists()
    assert report["evidence_preserved"] == [referenced.relative_to(home).as_posix()]
    assert report["evidence_removed"] == [orphan.relative_to(home).as_posix()]


def test_retention_cleans_only_old_unreferenced_completed_uploads_and_keeps_two_backups(tmp_path):
    home = tmp_path / "app"
    store = SQLiteStore(home / "solar.sqlite")
    project = store.ensure_default_project()
    completed = home / "uploads" / "complete"
    completed.mkdir(parents=True)
    orphan = completed / ("a" * 32 + "_orphan.png")
    kept = completed / ("b" * 32 + "_referenced.png")
    unrecognized = completed / "user-provided.txt"
    for path in (orphan, kept, unrecognized):
        path.write_bytes(b"file")
        _old(path, 120)
    group = completed / "orphan_folder"
    group.mkdir()
    group_file = group / "frame.jpg"
    group_file.write_bytes(b"image")
    marker = group / ".solarpv-completed-upload"
    marker.write_bytes(b"SolarPV completed browser-folder upload v1\\n")
    _old(group_file, 120)
    _old(marker, 120)
    _old(group, 120)
    # Arbitrary user folders without the upload ownership marker are preserved.
    unmarked = completed / "manual_folder"
    unmarked.mkdir()
    (unmarked / "keep.txt").write_text("user data", encoding="utf-8")
    _old(unmarked / "keep.txt", 120)
    _old(unmarked, 120)
    store.create_job("retained", project["id"], None, "inference", {})
    store.update_job("retained", status="completed", phase="completed", result={"asset_path": str(kept)})

    backups = home / "backups"
    backups.mkdir()
    for index in range(4):
        path = backups / f"application-backup-{index}.zip"
        path.write_bytes(b"backup")
        _old(path, 120 - index)

    report = cleanup_managed_artifacts(
        home, store, completed_upload_retention_days=90, backup_retention_days=90
    )
    assert not orphan.exists()
    assert not group.exists()
    assert kept.is_file()
    assert unrecognized.is_file()
    assert unmarked.is_dir()
    assert set(report["completed_uploads_removed"]) == {str(orphan), str(group)}
    assert str(kept) in report["completed_uploads_preserved"]
    assert len(report["backups_removed"]) == 2
    assert len(report["backups_preserved"]) == 2


def test_retention_preserves_completed_uploads_during_active_jobs(tmp_path):
    home = tmp_path / "app"
    store = SQLiteStore(home / "solar.sqlite")
    project = store.ensure_default_project()
    completed = home / "uploads" / "complete"
    completed.mkdir(parents=True)
    stale = completed / ("c" * 32 + "_input.png")
    stale.write_bytes(b"file")
    _old(stale, 120)
    store.create_job("active", project["id"], None, "inference", {})
    store.update_job("active", status="running", phase="processing")
    report = cleanup_managed_artifacts(home, store, completed_upload_retention_days=90)
    assert stale.is_file()
    assert str(stale) in report["completed_uploads_preserved"]
