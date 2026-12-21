"""Field scoring, legacy model scope, time budgets and validation coverage."""
from types import SimpleNamespace
import json

import pytest
from shapely.geometry import box

from thermoai.detection_metrics import score_issue_detections


def test_strict_score_respects_class_iou_and_one_to_one():
    a = box(0, 0, 2, 2)
    b = box(4, 0, 6, 2)
    result = score_issue_detections(
        [(a, 1), (b, 2)],
        [(a, 1, .55), (a, 1, .93), (b, 1, .98), (box(4, 0, 5, 1), 2, .8)],
    )
    assert (result["tp"], result["fp"], result["fn"]) == (1, 3, 1)
    assert result["precision"] == .25 and result["recall"] == .5
    assert result["classes"]["2"]["fn"] == 1
    assert score_issue_detections([(a, 1)], [(box(0, 0, 1, 2), 1, .8)])["tp"] == 1
    assert score_issue_detections([], [(a, 1, .9)])["recall"] is None
    assert score_issue_detections([(a, 1)], [])["precision"] is None
    assert score_issue_detections([(a, 1), (a, 1)], [(a, 1, .9)])["fn"] == 1


def test_many_overlapping_candidates():
    targets = [(box(3*i, 0, 3*i+2, 2), i % 7) for i in range(2000)]
    result = score_issue_detections(targets, [(p, c, s) for p, c in targets for s in (.1, .9, .5)])
    assert (result["tp"], result["fp"], result["fn"]) == (2000, 4000, 0)


def test_raw_scope_before_technology_rollup():
    from thermoai.config import load_class_map, DEFAULT_CLASSES_PATH
    from thermoai.inference import select_model_detections
    from thermoai.obb import OBBDetection
    from thermoai.schemas import DetectRequest
    cmap = load_class_map(DEFAULT_CLASSES_PATH)
    def predict(ids):
        return select_model_detections(
            [OBBDetection(polygon=((0, 0), (1, 0), (1, 1), (0, 1)), confidence=.8, class_index=8)],
            cmap, "crystalline_silicon", consolidate=True, allowed=ids,
        )
    assert not predict({1})
    assert predict({8})[0].class_index == 1
    assert predict(None)[0].class_index == 1
    assert DetectRequest(model_classes=[0, 1, 2]).model_classes == [0, 1, 2]
    for bad in ([], [-1], [41], [True], ["1"]):
        with pytest.raises(ValueError):
            DetectRequest(model_classes=bad)


def test_validation_is_not_a_training_allowlist(tmp_path):
    from thermoai.yolo26_obb import resolve_trained_classes_for_checkpoint
    (tmp_path / "classwise_metrics.json").write_text(json.dumps({
        "classes": [{"instances": 8, "class_index": 1}]
    }))
    assert resolve_trained_classes_for_checkpoint(tmp_path / "best.pt") is None
    (tmp_path / "run_metadata.json").write_text('{"trained_classes":[1,2]}')
    assert resolve_trained_classes_for_checkpoint(tmp_path / "best.pt") == (1, 2)


def test_time_budget_and_preset_switch(tmp_path):
    from thermoai.settings import apply_preset, SettingsStore, training_overrides
    store = SettingsStore(tmp_path / "settings.json")
    for name, tune in (("ir_baseline", False), ("ir_recovery", True)):
        config = apply_preset(store, name)["TRAINING"]
        args = training_overrides(config)
        assert args["time"] == 1.75 and args["batch"] == 8 and args["fraction"] == 1
        assert config["FineTune"] is tune and not config["ResumeFromLast"]
    assert "time" not in training_overrides(apply_preset(store, "ir_gpu_fresh")["TRAINING"])


def test_mask_summary_survives_metrics_api(tmp_path):
    from thermoai.training_live_metrics import write_classwise_metrics
    from thermoai.training import _read_classwise_json_file
    audit = {"raw_predictions": 100, "filtered_unknown_class_predictions": 40}
    validator = SimpleNamespace(names={0: "test"}, nt_per_class=[1], ap_class_index=[0],
                                class_result=lambda i: (.5, .5, .5, .5), _last_val_mask_filter_summary=audit)
    write_classwise_metrics(validator, run_dir=tmp_path, epoch=3)
    assert _read_classwise_json_file(tmp_path / "classwise_metrics.json")["validation_mask"] == audit


def test_batch_reuse_requires_matching_checkpoint_settings_and_raster(tmp_path):
    from thermoai.routes.detection_actions import _batch_reuse_key
    from thermoai.schemas import DetectRequest

    asset = tmp_path / "image.tif"
    asset.write_bytes(b"sample")

    def key(digest="model-a", compare=True, **kwargs):
        req = DetectRequest(asset_path=str(asset), **kwargs)
        return _batch_reuse_key(digest, req, {"match_same_class_only": compare}, "taxonomy")

    old = key()
    assert old and old == key()
    assert key(digest=None) is None
    assert old != key(digest="model-b")
    assert old != key(conf=.8)
    assert old != key(compare=False)
    assert old != key(model_classes=[1, 2])
    assert key(model_classes=[1, 2]) == key(model_classes=[2, 1])
    asset.write_bytes(b"replacement")
    assert old != key()


def test_metadata_parser():
    from xml.etree.ElementTree import ParseError
    from thermoai.xml_metadata import parse_metadata_xml

    assert parse_metadata_xml("<root><x>12</x></root>").findtext("x") == "12"
    with pytest.raises(ParseError):
        parse_metadata_xml('<!DOCTYPE root><root/>')
