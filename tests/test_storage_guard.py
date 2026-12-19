import pytest

from thermoai.storage_guard import InsufficientDiskSpace, check_disk_space, require_disk_space


def test_disk_space_guard_uses_nearest_existing_parent(tmp_path, monkeypatch):
    class Usage:
        free = 2_000

    monkeypatch.setattr("thermoai.storage_guard.shutil.disk_usage", lambda path: Usage())
    report = check_disk_space(tmp_path / "not-created" / "exports", required_bytes=500, reserve_bytes=250)
    assert report.path == str(tmp_path)
    assert report.available
    assert not (tmp_path / "not-created").exists()


def test_disk_space_guard_rejects_when_requirement_plus_reserve_does_not_fit(tmp_path, monkeypatch):
    class Usage:
        free = 900

    monkeypatch.setattr("thermoai.storage_guard.shutil.disk_usage", lambda path: Usage())
    with pytest.raises(InsufficientDiskSpace, match="Insufficient disk space"):
        require_disk_space(tmp_path, required_bytes=700, reserve_bytes=300, purpose="ZIP export")


def test_disk_space_guard_rejects_negative_requirements(tmp_path):
    with pytest.raises(ValueError, match="cannot be negative"):
        check_disk_space(tmp_path, required_bytes=-1)
