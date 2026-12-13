"""Regression test for the OBBDetection field-name bug found while live-testing Detect & Review.

Running Detect & Review on a real georeferenced orthomosaic always came back
``inference_error · 0 detections`` with ``OBBDetection.__init__() got an unexpected keyword
argument 'class_id'``. The cause: ``OBBDetection`` (thermoai/obb.py) only has
``polygon``/``confidence``/``class_index``/``source_id`` fields, but both
``YOLO26OBBAdapter.predict()`` and ``decode_yolo26_obb_onnx_output()`` in
``thermoai/yolo26_obb.py`` were constructing it with ``class_id``/``class_name``/``cx``/``cy``/
``w``/``h``/``angle_deg`` kwargs that do not exist on the dataclass.

The bug only triggered once a detection actually survived the confidence threshold, so the
pre-existing test (``tests/test_yolo26_obb.py``) never caught it: it calls the decoder with
``conf_thresh=0.99`` against random logits, which almost always discards every candidate before
``OBBDetection(...)`` is ever constructed. This file exercises the decoder directly, with a
synthetic (1, 4+nc+1, N) tensor engineered so at least one candidate clears a low confidence
threshold, so the previously-broken construction path actually runs.

This file intentionally does NOT import torch/ultralytics (the heavy "training" extra), so it
runs in any environment that has the base + raster + image extras installed, same as the rest
of the test suite other than ``test_yolo26_obb.py``.
"""
from __future__ import annotations

import numpy as np
import pytest

from thermoai.config import load_class_map
from thermoai.obb import OBBDetection
from thermoai.yolo26_obb import DEFAULT_CLASSES_PATH, decode_yolo26_obb_onnx_output


def _synthetic_raw_output(nc: int, n: int = 8) -> np.ndarray:
    """Build a (1, 4+nc+1, N) tensor where candidate 0 clearly wins class 0 with high confidence.

    Layout per the model contract documented in decode_yolo26_obb_onnx_output: rows are
    [cx, cy, w, h, <nc class scores>, angle_rad], columns are candidates.
    """
    channels = 4 + nc + 1
    arr = np.zeros((1, channels, n), dtype=np.float32)
    arr[0, 0, :] = 100.0   # cx
    arr[0, 1, :] = 80.0    # cy
    arr[0, 2, :] = 40.0    # w  (must stay > 0 to survive the w<=0/h<=0 guard)
    arr[0, 3, :] = 20.0    # h
    arr[0, 4, 0] = 0.95    # class-0 score for candidate 0: comfortably above any reasonable thresh
    arr[0, 4 + nc, :] = 0.3  # angle_rad
    return arr


def test_decode_yolo26_obb_onnx_output_builds_valid_obbdetections() -> None:
    """A kept candidate must construct a real OBBDetection (polygon/confidence/class_index)."""
    class_map = load_class_map(DEFAULT_CLASSES_PATH)
    nc = len(class_map.model_by_index)
    raw = _synthetic_raw_output(nc)

    detections = decode_yolo26_obb_onnx_output(raw, class_map=class_map, conf_thresh=0.5, iou_thresh=0.45)

    assert len(detections) == 1
    det = detections[0]
    assert isinstance(det, OBBDetection)
    assert det.class_index == 0
    assert 0.0 <= det.confidence <= 1.0
    assert len(det.polygon) == 4  # a rectangle's 4 corners, from xywha_to_polygon
    # polygon corners must be finite pixel coordinates, not placeholders
    assert all(np.isfinite(x) and np.isfinite(y) for x, y in det.polygon)


def test_decode_yolo26_obb_onnx_output_below_threshold_is_empty() -> None:
    """Unchanged baseline behaviour: nothing survives an unreachable confidence threshold."""
    class_map = load_class_map(DEFAULT_CLASSES_PATH)
    nc = len(class_map.model_by_index)
    raw = _synthetic_raw_output(nc)

    detections = decode_yolo26_obb_onnx_output(raw, class_map=class_map, conf_thresh=0.99, iou_thresh=0.45)
    assert detections == []


def test_obbdetection_rejects_the_old_broken_kwargs() -> None:
    """Documents the exact shape of the original bug so a future refactor can't silently reintroduce it."""
    with pytest.raises(TypeError):
        OBBDetection(class_id=0, class_name="x", confidence=0.9, cx=1.0, cy=1.0, w=1.0, h=1.0, angle_deg=0.0)


@pytest.mark.parametrize("class_index", [-1, 41, 999, 1.5, True, "2"])
def test_obbdetection_rejects_invalid_or_out_of_taxonomy_class_index(class_index) -> None:
    with pytest.raises(ValueError, match="class_index"):
        OBBDetection(
            polygon=((0, 0), (10, 0), (10, 10), (0, 10)),
            confidence=0.9,
            class_index=class_index,
        )


def test_obbdetection_normalizes_numpy_integer_class_index() -> None:
    detection = OBBDetection(
        polygon=((0, 0), (10, 0), (10, 10), (0, 10)),
        confidence=0.9,
        class_index=np.int64(40),
    )
    assert detection.class_index == 40
    assert type(detection.class_index) is int
