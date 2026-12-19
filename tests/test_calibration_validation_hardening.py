from pathlib import Path
import os

import pytest

from thermoai.photo_registration import load_camera_pose_index


def test_camera_pose_index_rejects_invalid_target_crs(tmp_path):
    source = tmp_path / "poses.csv"
    source.write_text("Image,Latitude,Longitude\na.jpg,12.0,77.0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid camera-position CRS"):
        load_camera_pose_index(source, target_crs="not-a-crs")


def test_camera_pose_index_skips_linked_entries(tmp_path):
    root = tmp_path / "calibration"
    root.mkdir()
    outside = tmp_path / "outside.csv"
    outside.write_text("Image,Latitude,Longitude\na.jpg,12.0,77.0\n", encoding="utf-8")
    try:
        os.symlink(outside, root / "linked.csv")
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable")
    index, summary = load_camera_pose_index(root, target_crs="EPSG:32643")
    assert index == {}
    assert summary["skipped_symlinks"] == 1
    assert any("symbolic-link" in message for message in summary["warnings"])


def test_camera_pose_index_rejects_out_of_range_geographic_coordinates(tmp_path):
    source = tmp_path / "poses.csv"
    source.write_text("Image,Latitude,Longitude\na.jpg,112.0,77.0\n", encoding="utf-8")
    index, summary = load_camera_pose_index(source, target_crs="EPSG:32643")
    assert index == {}
    assert summary["pose_records"] == 0
    assert any("outside longitude/latitude bounds" in message for message in summary["warnings"])
