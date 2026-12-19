"""Tests for durable source-frame evidence used by compact inference jobs."""

from __future__ import annotations

import pytest

from thermoai.inference_evidence import (
    InferenceEvidenceError,
    read_image_detection_evidence,
    write_image_detection_evidence,
)


def test_image_detection_evidence_round_trip(tmp_path) -> None:
    assets = [
        {"asset_path": "frame-001.tif", "width": 640, "height": 512,
         "detections": [{"id": "raw-1", "polygon": [[1, 2], [4, 2], [4, 5], [1, 5]]}]},
        {"asset_path": "frame-002.tif", "width": 640, "height": 512, "detections": []},
    ]

    relative_path = write_image_detection_evidence(tmp_path, "project-1", "job-1", assets)

    assert relative_path.endswith("job-1.json.gz")
    assert (tmp_path / relative_path).is_file()
    assert read_image_detection_evidence(tmp_path, "project-1", "job-1", relative_path) == assets


def test_image_detection_evidence_rejects_cross_job_reference(tmp_path) -> None:
    relative_path = write_image_detection_evidence(tmp_path, "project-1", "job-1", [])

    with pytest.raises(InferenceEvidenceError, match="does not match"):
        read_image_detection_evidence(tmp_path, "project-1", "job-2", relative_path)


def test_compact_result_moves_raw_evidence_but_keeps_detection_count(tmp_path) -> None:
    from thermoai.inference_evidence import compact_inference_result

    result = {
        "detection_count": 1,
        "assets": [{"asset_path": "ortho.tif", "detection_count": 1,
                    "detections": [{"id": "map-1", "polygon": [[1, 1], [5, 1], [5, 5], [1, 5]]}] }],
        "image_detection_assets": [{"asset_path": "frame.jpg", "detections": [
            {"id": "raw-1", "polygon": [[2, 2], [4, 2], [4, 4], [2, 4]]}
        ]}],
    }

    compacted = compact_inference_result(result, tmp_path, "project-1", "job-1")

    assert compacted["detections_compacted"] is True
    assert compacted["result_storage_schema"] == 2
    assert compacted["source_image_evidence_compacted"] is True
    assert "detections" not in compacted["assets"][0]
    assert compacted["assets"][0]["detection_count"] == 1
    assert "image_detection_assets" not in compacted
    assert read_image_detection_evidence(
        tmp_path, "project-1", "job-1", compacted["image_detection_evidence_ref"]
    )[0]["detections"][0]["id"] == "raw-1"
    # The function works on a defensive copy and never mutates the caller's result.
    assert "detections" in result["assets"][0]
    assert "image_detection_assets" in result


def test_compact_result_retains_inline_evidence_when_sidecar_write_fails(tmp_path) -> None:
    from thermoai.inference_evidence import compact_inference_result

    result = {
        "assets": [{"asset_path": "ortho.tif", "detections": []}],
        "image_detection_assets": [{"asset_path": "frame.jpg", "detections": []}],
    }
    compacted = compact_inference_result(result, tmp_path, "bad/project", "job-1")

    assert compacted["source_image_evidence_compacted"] is False
    assert "image_detection_evidence_error" in compacted
    assert compacted["image_detection_assets"] == result["image_detection_assets"]
    assert "detections" not in compacted["assets"][0]
