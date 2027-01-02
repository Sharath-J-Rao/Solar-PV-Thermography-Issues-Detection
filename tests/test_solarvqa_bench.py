"""Unit tests for thermoai.solarvqa_bench."""
from __future__ import annotations

import json

from thermoai.solarvqa_bench import (
    extract_predicted_class,
    make_shuffled_image_records,
    run_solarvqa_benchmark,
)


def test_extract_predicted_class_parses_json_and_flags_bad_format():
    assert extract_predicted_class('{"class_name": "Diode_Failure"}') == ("diode_failure", True)
    assert extract_predicted_class("not json at all") == (None, False)
    assert extract_predicted_class('prefix {"defect_class": "hotspot"} suffix') == ("hotspot", True)


def test_shuffled_control_swaps_to_different_class_images():
    records = [
        {"class_name": "hotspot", "image": "img_h.jpg", "technology": "poly"},
        {"class_name": "string_failure", "image": "img_s.jpg", "technology": "thin_film"},
    ]
    shuffled = make_shuffled_image_records(records, seed=7)
    assert shuffled[0]["class_name"] == "hotspot"
    assert shuffled[0]["image"] == "img_s.jpg"
    assert shuffled[1]["class_name"] == "string_failure"
    assert shuffled[1]["image"] == "img_h.jpg"


def test_run_solarvqa_benchmark_computes_grounding_gap():
    records = [
        {"class_name": "hotspot", "image": "img_h.jpg", "technology": "crystalline_silicon"},
        {"class_name": "diode_failure", "image": "img_d.jpg", "technology": "crystalline_silicon"},
        {"class_name": "string_failure", "image": "img_s.jpg", "technology": "thin_film"},
    ]
    # Visually grounded model: predicts class from the image, not text
    img_to_cls = {"img_h.jpg": "hotspot", "img_d.jpg": "diode_failure", "img_s.jpg": "string_failure"}
    res = run_solarvqa_benchmark(records, lambda r: json.dumps({"class_name": img_to_cls[r["image"]]}), seed=3)
    assert res["normal"]["accuracy"] == 1.0
    assert res["normal"]["json_format_rate"] == 1.0
    assert res["normal"]["error_modes"] == {}
    assert res["normal"]["top_confusions"] == []
    assert res["shuffled_image_control"]["accuracy"] == 0.0
    assert res["grounding_gap"] == 1.0
    assert res["grounding_breakdown"]["image_grounded_correct"] == 3
    assert res["grounding_breakdown"]["text_shortcut_hits"] == 0
    assert res["normal"]["per_technology"]["thin_film"]["accuracy"] == 1.0
    assert res["sample_failures"] == []


def test_sharegpt_conversations_and_images_list_grounding():
    records = [
        {
            "id": "s1",
            "images": ["crops/h.jpg"],
            "module_technology": "crystalline_silicon",
            "conversations": [
                {"from": "human", "value": "<image>\nClassify the defect."},
                {"from": "gpt", "value": '{"class_name": "hotspot"}'},
            ],
        },
        {
            "id": "s2",
            "images": ["crops/d.jpg"],
            "module_technology": "thin_film",
            "conversations": [
                {"from": "human", "value": "<image>\nClassify the defect."},
                {"from": "gpt", "value": '{"class_name": "diode_failure"}'},
            ],
        },
    ]
    img_to_cls = {"crops/h.jpg": "hotspot", "crops/d.jpg": "diode_failure"}
    res = run_solarvqa_benchmark(records, lambda r: json.dumps({"class_name": img_to_cls[r["images"][0]]}), seed=3)
    assert res["normal"]["accuracy"] == 1.0
    assert res["shuffled_image_control"]["accuracy"] == 0.0
    assert res["grounding_gap"] == 1.0


def test_error_modes_top_confusions_and_text_shortcut_hits():
    records = [
        {"class_name": "hotspot", "image": "h1.jpg", "technology": "poly"},
        {"class_name": "hotspot", "image": "h2.jpg", "technology": "poly"},
        {"class_name": "diode_failure", "image": "d1.jpg", "technology": "mono"},
        {"class_name": "string_failure", "image": "s1.jpg", "technology": "thin_film"},
    ]
    replies = {
        "h1.jpg": "not json",
        "h2.jpg": '{"note": "missing key"}',
        "d1.jpg": '{"class_name": "made_up_defect"}',
        "s1.jpg": '{"class_name": "hotspot"}',
    }
    res = run_solarvqa_benchmark(records, lambda r: replies[r["image"]], seed=5)
    assert res["normal"]["error_modes"] == {
        "class_confusion": 1,
        "invalid_json": 1,
        "missing_class_key": 1,
        "unknown_class": 1,
    }
    assert res["normal"]["top_confusions"] == [
        {"ground_truth": "diode_failure", "predicted": "made_up_defect", "count": 1},
        {"ground_truth": "string_failure", "predicted": "hotspot", "count": 1},
    ]
    assert {f["error_mode"] for f in res["sample_failures"]} == {
        "invalid_json",
        "missing_class_key",
        "unknown_class",
        "class_confusion",
    }
    assert res["grounding_breakdown"]["text_shortcut_hits"] >= 0
    assert "text_shortcut_rate" in res["grounding_breakdown"]
