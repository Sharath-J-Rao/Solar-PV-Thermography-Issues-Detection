"""Batch accuracy feedback loop: scoring aggregation, training boost and confidence calibration."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image
from shapely import Polygon

from thermoai.batch_feedback import (
    aggregate_class_scores, apply_calibration, build_calibration, build_training_feedback,
    class_repeat_extra, extra_repeats_for_image, fit_isotonic, load_calibration,
    load_training_feedback, write_batch_feedback,
)
from thermoai.config import canonical_class_entries
from thermoai.detection_metrics import score_issue_detections
from thermoai.training import _dump_minimal_dataset_yaml, prepare_virtual_dataset


def _site(label: str, classes: dict, outcomes=None) -> dict:
    return {"site_label": label, "tif_path": f"/data/{label}.tif", "geojson_path": f"/data/{label}.geojson",
            "metrics": {"classes": classes, **({"outcomes": outcomes} if outcomes else {})}}


def test_score_issue_detections_outcomes_are_opt_in() -> None:
    sq = lambda x: Polygon([(x, 0), (x + 1, 0), (x + 1, 1), (x, 1)])  # noqa: E731
    refs = [(sq(0), 1), (sq(5), 1)]
    preds = [(sq(0), 1, 0.9), (sq(9), 1, 0.4)]
    plain = score_issue_detections(refs, preds)
    assert "outcomes" not in plain and (plain["tp"], plain["fp"], plain["fn"]) == (1, 1, 1)
    with_out = score_issue_detections(refs, preds, return_outcomes=True)
    assert with_out["outcomes"] == [[1, 0.9, 1], [1, 0.4, 0]]


def test_aggregate_and_training_feedback_thresholds() -> None:
    agg = aggregate_class_scores([
        {"classes": {"1": {"tp": 2, "fp": 0, "fn": 8}, "2": {"tp": 7, "fp": 1, "fn": 3}, "3": {"tp": 9, "fp": 0, "fn": 1}, "4": {"tp": 0, "fp": 0, "fn": 2}}},
        {"classes": {"1": {"tp": 0, "fp": 1, "fn": 2}}},
    ])
    assert agg["classes"]["1"]["tp"] == 2 and agg["classes"]["1"]["fn"] == 10
    fb = build_training_feedback(agg, min_support=5)["classes"]
    assert fb["1"]["missed_repeat_extra"] == 2 and fb["1"]["status"] == "weak_recall"
    assert fb["2"]["missed_repeat_extra"] == 1 and fb["2"]["status"] == "low_recall"
    assert fb["3"]["missed_repeat_extra"] == 0 and fb["3"]["status"] == "ok"
    assert fb["4"]["missed_repeat_extra"] == 0 and fb["4"]["status"] == "insufficient_support"
    assert class_repeat_extra({"classes": fb}) == {1: 2, 2: 1}


def test_extra_repeats_use_largest_boost_among_image_classes() -> None:
    assert extra_repeats_for_image({1: 2, 2: 1}, [(2, 3), (1, 1)]) == 2
    assert extra_repeats_for_image({1: 2}, [(5, 4)]) == 0
    assert extra_repeats_for_image(None, [(1, 1)]) == 0
    assert extra_repeats_for_image({1: 2}, []) == 0


def test_isotonic_is_monotonic_and_calibrates() -> None:
    rng = np.random.default_rng(0)
    conf = rng.uniform(0.2, 1.0, 600)
    hit = (rng.uniform(0, 1, 600) < conf * 0.6).astype(int)  # detector is over-confident
    curve = fit_isotonic(list(zip(conf, hit)))
    probs = [p for _, p in curve]
    assert probs == sorted(probs)
    cal = build_calibration([[7, c, h] for c, h in zip(conf, hit)], min_samples=30)
    q = cal["quality"]["7"]
    assert q["status"] == "fitted" and q["ece_calibrated"] < q["ece_raw"]
    assert apply_calibration(cal, 7, 0.95) < 0.95
    assert apply_calibration(cal, 8, 0.95) is None  # class without a fit stays untouched


def test_calibration_skips_sparse_or_one_sided_classes() -> None:
    cal = build_calibration([[1, 0.5, 1]] * 10 + [[2, 0.5, 1]] * 40, min_samples=30)
    assert cal["classes"] == {} and cal["quality"]["1"]["status"] == "insufficient_samples"
    assert cal["quality"]["2"]["status"] == "insufficient_samples"  # all hits: nothing to calibrate


def test_write_batch_feedback_is_idempotent_and_never_double_counts_a_site(tmp_path: Path) -> None:
    site = _site("A", {"1": {"tp": 1, "fp": 0, "fn": 9}}, outcomes=[[1, 0.8, 1]] * 3)
    first = write_batch_feedback(tmp_path, "proj", [site])
    assert first["added"] == ["A"] and first["boosted_classes"] == {"1": 2}
    again = write_batch_feedback(tmp_path, "proj", [site, _site("B", {"1": {"tp": 4, "fp": 0, "fn": 0}})])
    assert again["skipped_repeat"] == ["A"] and again["added"] == ["B"]
    report = json.loads((Path(first["report_dir"]) / "batch_score_report.json").read_text())
    assert report["classes"]["1"]["tp"] == 5 and report["classes"]["1"]["fn"] == 9  # A counted once
    assert load_training_feedback(tmp_path, "proj")["classes"]["1"]["support"] == 14
    assert load_calibration(tmp_path, "proj") is not None
    assert load_training_feedback(tmp_path, "other") is None


def _write_ds(root: Path, names: list[str], stem: str, label: str, seed: int) -> Path:
    (root / "images").mkdir(parents=True, exist_ok=True)
    (root / "labels").mkdir(parents=True, exist_ok=True)
    arr = np.random.default_rng(seed).integers(30, 220, size=(64, 64, 3), dtype=np.uint8)
    Image.fromarray(arr).save(root / "images" / f"{stem}.png")
    (root / "labels" / f"{stem}.txt").write_text(label, encoding="utf-8")
    payload = {"path": root.as_posix(), "train": "images", "val": "images", "nc": len(names),
               "names": {i: n for i, n in enumerate(names)}, "module_type": "crystalline_silicon"}
    return payload


def test_prepare_virtual_dataset_boosts_only_weak_class_missed_images(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    ds_root = tmp_path / "Datasets"
    for site, seed in (("TrainSite", 1), ("ValSite", 2)):
        payload = _write_ds(ds_root / site, names, f"{site}_t", "1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n", seed)
        (ds_root / site / "data.yaml").write_text(_dump_minimal_dataset_yaml(payload), encoding="utf-8")
    fb = tmp_path / "fb"
    weak = _write_ds(fb, names, "weak", "1 0.4 0.4 0.5 0.4 0.5 0.5 0.4 0.5\n", 3)
    weak.update({"training_only": True, "reviewed_missed_issues": True, "known_active_classes": [1]})
    (fb / "data.yaml").write_text(_dump_minimal_dataset_yaml(weak), encoding="utf-8")

    def run(extra):
        return prepare_virtual_dataset(
            ds_root, tmp_path / ("cache_boost" if extra else "cache_plain"), validation_fraction=0.5, seed=42,
            split_strategy="source_folder", training_only_yamls=[fb / "data.yaml"], class_repeat_extra=extra)

    plain, boosted = run(None), run({1: 2})
    assert plain["batch_feedback_extra_repeats"] == 0
    assert boosted["batch_feedback_extra_repeats"] == 2
    unrelated = run({9: 2})  # boost for a class this image does not contain
    assert unrelated["batch_feedback_extra_repeats"] == 0
