from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path

import pytest

from thermoai.backup import BackupError, create_backup_file, restore_backup_file
from thermoai.diagnostics import build_support_bundle
from thermoai.store import SQLiteStore


def test_backup_refuses_linked_managed_settings_file(tmp_path: Path):
    store = SQLiteStore(tmp_path / "app.sqlite3")
    project = store.ensure_default_project()
    outside = tmp_path / "outside.json"
    outside.write_text('{"keep":true}', encoding="utf-8")
    try:
        os.symlink(outside, tmp_path / "user_settings.json")
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable")
    with pytest.raises(BackupError, match="symbolic link or reparse point"):
        create_backup_file(store, tmp_path, tmp_path / "backup.zip")
    assert outside.read_text(encoding="utf-8") == '{"keep":true}'


def test_restore_refuses_linked_managed_settings_file(tmp_path: Path):
    store = SQLiteStore(tmp_path / "app.sqlite3")
    project = store.ensure_default_project()
    archive = create_backup_file(store, tmp_path, tmp_path / "safe-backup.zip")
    outside = tmp_path / "external.json"
    outside.write_text('{"external":true}', encoding="utf-8")
    try:
        os.symlink(outside, tmp_path / "ui_state.json")
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable")
    with pytest.raises(BackupError, match="contains a symbolic link or Windows reparse point"):
        restore_backup_file(store, tmp_path, archive)
    assert outside.read_text(encoding="utf-8") == '{"external":true}'


def test_support_bundle_omits_symlink_logs_and_rejects_linked_cache(tmp_path: Path):
    home = tmp_path / "home"
    (home / "logs").mkdir(parents=True)
    (home / "logs" / "application-1.jsonl").write_text('{"message":"safe"}\n', encoding="utf-8")
    outside = tmp_path / "external.log"
    outside.write_text('{"message":"external"}\n', encoding="utf-8")
    try:
        os.symlink(outside, home / "logs" / "application-2.jsonl")
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable")
    bundle = build_support_bundle(home, home / "missing.sqlite3", "test")
    try:
        with zipfile.ZipFile(bundle) as archive:
            manifest = __import__("json").loads(archive.read("diagnostics.json"))
            assert "application-1.jsonl" in manifest["included_log_files"]
            assert "application-2.jsonl" not in manifest["included_log_files"]
    finally:
        bundle.unlink(missing_ok=True)

    linked_cache = tmp_path / "linked_cache"
    linked_cache.mkdir()
    shutil.rmtree(home / "cache")
    try:
        os.symlink(linked_cache, home / "cache", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlink creation is unavailable")
    with pytest.raises(RuntimeError, match="links or Windows reparse points"):
        build_support_bundle(home, home / "missing.sqlite3", "test")


def test_backup_zip_archive_does_not_escape_paths(tmp_path: Path):
    store = SQLiteStore(tmp_path / "app.sqlite3")
    store.ensure_default_project()
    (tmp_path / "ui_state.json").write_text("{}\n", encoding="utf-8")
    archive = create_backup_file(store, tmp_path, tmp_path / "safe.zip")
    tampered = tmp_path / "traversal.zip"
    with zipfile.ZipFile(archive, "r") as source, zipfile.ZipFile(tampered, "w") as output:
        for info in source.infolist():
            payload = source.read(info.filename)
            if info.filename == "ui_state.json":
                # Keep the checksum manifest valid; path validation must reject the name first.
                info.filename = "../outside.json"
            output.writestr(info, payload)
    from thermoai.backup import _validate_archive
    with pytest.raises(BackupError, match="unsafe archive path"):
        _validate_archive(tampered)
