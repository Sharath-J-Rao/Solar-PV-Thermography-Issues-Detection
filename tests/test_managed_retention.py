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
