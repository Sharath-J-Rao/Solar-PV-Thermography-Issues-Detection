"""Robust tests for Option 2 GPS-nearest eligible raw-frame ranking & independent H^-1 markers."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image

from thermoai.config import load_class_map
from thermoai.export import render_single_issue_marked_jpeg
from thermoai.inference import project_ortho_box_to_nearest_raw_frames
from thermoai.obb import polygon_geometric_centroid
from thermoai.plugins.raw_frame_registration import CameraPose, serialize_camera_pose_metadata


def test_polygon_geometric_centroid_utm_precision_beats_skewed_vertex_mean() -> None:
    utm_poly = [
        [500100.0, 1500100.0],
        [500110.0, 1500100.0],
        [500110.0, 1500102.0],
        [500110.0, 1500108.0],
        [500100.0, 1500110.0],
    ]
    cx, cy = polygon_geometric_centroid(utm_poly)
    assert abs(cx - (500100.0 + (80.0 * 5.0 + 10.0 * (10.0 / 3.0)) / 90.0)) < 1e-6
    assert abs(cy - (1500100.0 + (80.0 * 4.0 + 10.0 * (26.0 / 3.0)) / 90.0)) < 1e-6


def test_option2_gps_nearest_beats_preferred_and_rejects_unanchored_or_oob(tmp_path: Path) -> None:
    ortho_tf = (0.1, 0.0, 500000.0, 0.0, -0.1, 1500000.0)
    ortho_box = [[200.0, 300.0], [240.0, 300.0], [240.0, 320.0], [200.0, 320.0]]
    H_near = np.array([[0.5, 0.0, 70.0], [0.0, 0.5, 185.0], [0.0001, 0.0, 1.0]], dtype=np.float64)
    H_near_inv = np.linalg.inv(H_near)
    exp_h = H_near_inv @ np.array([220.0, 310.0, 1.0])
    exp_marker = [round(float(exp_h[0] / exp_h[2]), 2), round(float(exp_h[1] / exp_h[2]), 2)]

    pose_unanch = serialize_camera_pose_metadata(CameraPose("U.JPG", 500022.1, 1499969.0, 45.0, "EPSG:32643", source_file="pos.csv"))
    pose_near = serialize_camera_pose_metadata(CameraPose("NEAR.JPG", 500024.0, 1499969.0, 45.0, "EPSG:32643", source_file="pos.csv"))
    pose_far = serialize_camera_pose_metadata(CameraPose("FAR.JPG", 500047.0, 1499969.0, 45.0, "EPSG:32643", source_file="pos.csv"))
    pose_oob = serialize_camera_pose_metadata(CameraPose("OOB.JPG", 500022.5, 1499969.0, 45.0, "EPSG:32643", source_file="pos.csv"))

    frames = [
        {"image_path": "/f/U.JPG", "width": 640, "height": 512, "homography": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "absolute_anchor_verified": False, **pose_unanch},
        {"image_path": "/f/FAR.JPG", "width": 640, "height": 512, "homography": [[1, 0, -100], [0, 1, 54], [0, 0, 1]], "absolute_anchor_verified": True, **pose_far},
        {"image_path": "/f/NEAR.JPG", "width": 640, "height": 512, "homography": H_near.tolist(), "absolute_anchor_verified": True, **pose_near},
        {"image_path": "/f/OOB.JPG", "width": 640, "height": 512, "homography": [[1, 0, -1000], [0, 1, -1000], [0, 0, 1]], "absolute_anchor_verified": True, **pose_oob},
    ]
    paths, markers = project_ortho_box_to_nearest_raw_frames(
        ortho_box, frames, preferred_image_names={"FAR.JPG"}, top_k=4, ortho_transform=ortho_tf, ortho_crs="EPSG:32643"
    )
    assert "/f/U.JPG" not in paths and "/f/OOB.JPG" not in paths
    assert markers[0]["image_name"] == "NEAR.JPG"
    assert markers[0]["selection_method"] == "gps_nearest_with_registration_validation"
    assert markers[0]["marker_px"] == exp_marker
    assert abs(float(markers[0]["image_distance_m"]) - 2.0) < 0.05

    # Local CRS falls back deterministically without treating unknown units as metres
    _, markers_local = project_ortho_box_to_nearest_raw_frames(
        ortho_box, frames, preferred_image_names={"FAR.JPG"}, top_k=4, ortho_transform=ortho_tf, ortho_crs="LOCAL_GRID"
    )
    assert markers_local[0]["selection_method"] == "registration_fallback"
    assert markers_local[0]["image_name"] == "FAR.JPG"

    # Full-frame marked JPEG preserves exact 640x512 raw dimensions
    raw_jpg = tmp_path / "NEAR.JPG"
    Image.new("RGB", (640, 512), (45, 50, 55)).save(raw_jpg, format="JPEG", quality=95)
    out_bytes = render_single_issue_marked_jpeg(raw_jpg, {**markers[0], "class_index": 1, "confidence": 0.9}, load_class_map(), crop_to_strip=False)
    with Image.open(io.BytesIO(out_bytes)) as im:
        assert im.size == (640, 512)
