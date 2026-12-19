from thermoai.obb import OBBDetection, deduplicate_tile_detections, distinct_source_frame_count
from thermoai.inference import apply_multiview_consensus, InferenceConfig, InferenceMode


def _det(frame: str, confidence: float = 0.20, x: float = 10.0) -> OBBDetection:
    return OBBDetection(
        polygon=((x, 10), (30 + x - 10, 10), (30 + x - 10, 30), (x, 30)),
        confidence=confidence, class_index=2, source_id=f"raw:{frame}.jpg",
        source_detection_id=f"{frame}-00001", source_frame_id=frame,
    )


def test_consensus_counts_distinct_frames_not_repeated_detection_ids():
    first = _det("aaaaaaaaaaaaaaaa")
    repeated_same_frame = _det("aaaaaaaaaaaaaaaa", x=10.5)
    merged = deduplicate_tile_detections([first, repeated_same_frame], iou_threshold=0.2, center_distance_ratio=0.45)
    assert len(merged) == 1
    assert distinct_source_frame_count(merged[0]) == 1
    kept, promoted = apply_multiview_consensus(merged, confidence_threshold=0.25, minimum_frames=3)
    assert kept == [] and promoted == 0


def test_low_confidence_detection_promoted_only_after_three_frame_consensus():
    detections = [_det("aaaaaaaaaaaaaaaa"), _det("bbbbbbbbbbbbbbbb"), _det("cccccccccccccccc")]
    merged = deduplicate_tile_detections(detections, iou_threshold=0.2, center_distance_ratio=0.45)
    kept, promoted = apply_multiview_consensus(merged, confidence_threshold=0.25, minimum_frames=3)
    assert len(kept) == 1 and promoted == 1
    assert kept[0].confidence == 0.20  # consensus never fabricates/inflates confidence
    assert kept[0].consensus_promoted is True
    assert kept[0].consensus_frame_count == 3


def test_confidence_above_operator_threshold_needs_no_consensus():
    kept, promoted = apply_multiview_consensus([_det("aaaaaaaaaaaaaaaa", 0.6)], confidence_threshold=0.25)
    assert len(kept) == 1 and promoted == 0
    assert kept[0].consensus_promoted is False


def test_raw_consensus_floor_is_separate_but_bounded():
    cfg = InferenceConfig(mode=InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK, conf_thresh=0.25, raw_consensus_floor=0.15)
    assert cfg.raw_consensus_floor == 0.15
    assert InferenceConfig(conf_thresh=0.10, raw_consensus_floor=0.15).conf_thresh == 0.10


def test_raw_batch_callback_receives_lower_floor_only_for_option2():
    import numpy as np

    calls = []

    def raw_batch(images, confidence):
        calls.append(confidence)
        return [[_det("aaaaaaaaaaaaaaaa", confidence)] for _ in images]

    pipeline = __import__("thermoai.inference", fromlist=["InferencePipeline"]).InferencePipeline(
        lambda _image: [],
        InferenceConfig(mode=InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK, conf_thresh=0.25, raw_consensus_floor=0.15),
        raw_batch_detector_fn=raw_batch,
    )
    output = pipeline._predict_raw_batch([np.zeros((32, 32, 3), dtype=np.uint8)])
    assert calls == [0.15]
    assert output[0][0][0].confidence == 0.15


def test_standalone_raw_batch_does_not_use_internal_low_confidence_floor():
    import numpy as np

    calls = []

    def raw_batch(images, confidence):
        calls.append(confidence)
        return [[] for _ in images]

    pipeline = __import__("thermoai.inference", fromlist=["InferencePipeline"]).InferencePipeline(
        lambda _image: [], InferenceConfig(mode=InferenceMode.STANDALONE_THERMAL_BATCH, conf_thresh=0.25),
        batch_detector_fn=lambda images: [[] for _ in images], raw_batch_detector_fn=raw_batch,
    )
    pipeline._predict_raw_batch([np.zeros((32, 32, 3), dtype=np.uint8)])
    assert calls == []
