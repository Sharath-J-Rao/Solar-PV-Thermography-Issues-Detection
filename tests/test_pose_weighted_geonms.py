from __future__ import annotations

from pathlib import Path

from thermoai.obb import OBBDetection, deduplicate_tile_detections, pose_view_weight
from thermoai.photo_registration import load_camera_pose_index


def _det(confidence: float, weight: float | None = None) -> OBBDetection:
    return OBBDetection(
        polygon=((10, 10), (30, 10), (30, 30), (10, 30)),
        confidence=confidence,
        class_index=0,
        source_id=f"frame-{confidence}",
        view_weight=weight,
    )


def test_pose_view_weight_uses_explicit_off_nadir_and_border_penalty():
    center = pose_view_weight(30, ((40, 40), (60, 40), (60, 60), (40, 60)), 100, 100)
    edge = pose_view_weight(30, ((1, 40), (10, 40), (10, 60), (1, 60)), 100, 100)

    assert center is not None and 0.74 < center < 0.76
    assert edge is not None and 0.37 < edge < 0.38
    assert pose_view_weight(None, ((1, 1), (2, 1), (2, 2)), 100, 100) is None
    assert pose_view_weight(120, ((1, 1), (2, 1), (2, 2)), 100, 100) is None


def test_geonms_prefers_nadir_weight_only_when_both_scores_are_supplied():
    legacy = deduplicate_tile_detections([_det(0.9), _det(0.7)])
    weighted = deduplicate_tile_detections([_det(0.9, 0.1), _det(0.7, 1.0)])

    assert len(legacy) == 1 and legacy[0].confidence == 0.9
    assert len(weighted) == 1 and weighted[0].confidence == 0.7


def test_missing_view_metadata_keeps_confidence_order_unchanged():
    result = deduplicate_tile_detections([_det(0.8, None), _det(0.6, None)])
    assert result[0].confidence == 0.8


def test_pose_csv_reads_explicit_off_nadir_angle_without_using_pitch_as_proxy(tmp_path: Path):
    pos = tmp_path / "camera_positions.csv"
    pos.write_text(
        "Image Name,X,Y,Z,Pitch (deg),Off Nadir Angle (deg)\n"
        "frame-01.jpg,500000,4500000,120,-90,28\n",
        encoding="utf-8",
    )

    index, _summary = load_camera_pose_index(pos, target_crs="EPSG:32643")
    pose = index["frame-01.jpg"]

    assert pose is not None
    assert pose.pitch == -90
    assert pose.off_nadir_angle_deg == 28


def test_xmp_explicit_off_nadir_angle_is_preserved(tmp_path: Path):
    xmp = tmp_path / "frame-02.xmp"
    xmp.write_text(
        '<x:xmpmeta xmlns:x="adobe:ns:meta/" xmlns:drone="urn:drone">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description drone:GPSLatitude="12.0" drone:GPSLongitude="77.0" '
        'drone:OffNadirAngle="18" />'
        '</rdf:RDF></x:xmpmeta>',
        encoding="utf-8",
    )

    index, _summary = load_camera_pose_index(xmp, target_crs="EPSG:4326")
    pose = index["frame-02"]

    assert pose is not None
    assert pose.off_nadir_angle_deg == 18
