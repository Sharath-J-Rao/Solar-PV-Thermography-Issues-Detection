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
    assert res["shuffled_image_control"]["accuracy"] == 0.0
    assert res["grounding_gap"] == 1.0
    assert res["normal"]["per_technology"]["thin_film"]["accuracy"] == 1.0
    assert res["sample_failures"] == []
