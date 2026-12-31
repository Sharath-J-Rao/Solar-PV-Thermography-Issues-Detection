"""Regression checks for independent VLM and YOLO class lineage."""
from thermoai.vlm_corpus_collector import resolve_vlm_label
from thermoai.schemas import VLMTrainConfigRequest

CLASSES = {1: {"name": "hotspot"}, 8: {"name": "dirt"}, 16: {"name": "single_cell_hotspot"}}

def test_original_geojson_overrides_consolidated_yolo():
    row = {"model_index": 1, "measurement": {"original_geojson_class": "single_cell_hotspot"}}
    assert resolve_vlm_label(row, CLASSES) == 16
    assert row["model_index"] == 1

def test_legacy_raw_and_human_edit_precedence():
    row = {"model_index": 1, "raw_yolo_class_index": 16}
    assert resolve_vlm_label(row, CLASSES) == 16
    assert resolve_vlm_label({**row, "edited": True}, CLASSES) == 1

def test_nested_annotation_provenance_and_invalid_label():
    row = {"model_index": 1, "measurement": {"provenance": {"extra_measurement": {"original_geojson_class": "dirt"}}}}
    assert resolve_vlm_label(row, CLASSES) == 8
    assert resolve_vlm_label({"model_index": 1, "original_geojson_class": "unknown"}, CLASSES) == 1

def test_quick_train_is_opt_in():
    assert VLMTrainConfigRequest().quick_train is False
    assert VLMTrainConfigRequest(quick_train=True).quick_train is True
