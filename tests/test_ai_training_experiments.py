from __future__ import annotations

import json
from pathlib import Path

import pytest

from thermoai.ai_training import (
    AITrainingError,
    compare_validation_runs,
    request_experiment_plan,
    summarize_training_sources,
    validate_experiment_plan,
)
from thermoai.config import canonical_class_entries


def _experiment_plan() -> dict:
    return {
        "experiments": [
            {"name": "Native tile baseline", "epochs": 100, "batch": 8, "imgsz_h": 512,
             "imgsz_w": 640, "rationale": "Use the validated camera-native profile."},
            {"name": "Longer schedule", "epochs": 160, "batch": 8, "imgsz_h": 512,
             "imgsz_w": 640, "rationale": "Test whether more epochs improve convergence."},
        ],
        "rationale": "Two isolated parameter candidates for the same unchanged dataset.",
    }


def _candidate(job_id: str, fingerprint: str, score: float) -> dict:
    return {
        "job_id": job_id, "status": "completed",
        "model_id": "model-" + job_id, "model_path": "/models/" + job_id + ".pt",
        "model_sha256": "a" * 64, "dataset_fingerprint": fingerprint,
        "metrics": {
            "metrics_available": True,
            "final": {
                "metrics/mAP50-95(B)": score, "metrics/mAP50(B)": score + 0.1,
                "metrics/precision(B)": 0.9, "metrics/recall(B)": 0.8,
            },
            "metadata": {"dataset": {"validation_image_count": 12}},
        },
    }


def test_experiment_plan_is_bounded_parameter_only_and_requires_distinct_configs():
    result = validate_experiment_plan(_experiment_plan(), {
        "epochs": 80, "batch": 8, "imgsz_h": 512, "imgsz_w": 640,
    })
    assert len(result["experiments"]) == 2
    assert result["experiments"][0]["configuration"]["batch"] == 8
    assert all(set(item["configuration"]) == {
        "epochs", "batch", "imgsz_h", "imgsz_w", "rationale", "quality_warnings"
    } for item in result["experiments"])

    duplicated = _experiment_plan()
    duplicated["experiments"][1]["epochs"] = 100
    with pytest.raises(AITrainingError, match="distinct"):
        validate_experiment_plan(duplicated, {})


def test_experiment_plan_provider_receives_aggregate_dataset_metadata_only():
    captured = {}

    def provider(messages, **_kwargs):
        captured["messages"] = messages
        return {"content": json.dumps(_experiment_plan())}

    result = request_experiment_plan(
        {"class_instance_counts": [1, 2], "dataset_fingerprint": "f" * 64},
        {"epochs": 80, "batch": 8, "imgsz_h": 512, "imgsz_w": 640},
        provider=provider,
    )
    serialized = json.dumps(captured["messages"])
    assert result["experiments"]
    assert "thermal.jpg" not in serialized
    assert "labels/train" not in serialized
    assert "dataset_fingerprint" in serialized


def test_validation_comparison_ranks_only_completed_models_with_same_dataset():
    result = compare_validation_runs([
        _candidate("job-a", "f" * 64, 0.61),
        _candidate("job-b", "f" * 64, 0.72),
    ])
    assert result["recommended_candidate"]["job_id"] == "job-b"
    assert result["deployment_allowed"] is False
    assert result["dataset_fingerprint"] == "f" * 64


def test_validation_comparison_rejects_different_sources_or_missing_validation():
    with pytest.raises(AITrainingError, match="different dataset fingerprints"):
        compare_validation_runs([
            _candidate("job-a", "a" * 64, 0.61),
            _candidate("job-b", "b" * 64, 0.72),
        ])
    invalid = _candidate("job-c", "f" * 64, 0.72)
    invalid["metrics"]["metadata"]["dataset"]["validation_image_count"] = 0
    with pytest.raises(AITrainingError, match="validation"):
        compare_validation_runs([_candidate("job-a", "f" * 64, 0.61), invalid])


def test_parent_dataset_fingerprint_includes_split_and_registered_negative_samples(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    root = tmp_path / "source"
    (root / "images" / "train").mkdir(parents=True)
    (root / "images" / "val").mkdir(parents=True)
    (root / "labels" / "train").mkdir(parents=True)
    (root / "labels" / "val").mkdir(parents=True)
    names = [item["name"] for item in canonical_class_entries()]
    for split in ("train", "val"):
        Image.new("RGB", (24, 24), (100, 100, 100)).save(root / "images" / split / "tile.png")
        (root / "labels" / split / "tile.txt").write_text(
            "0 0.1 0.1 0.8 0.1 0.8 0.8 0.1 0.8\n", encoding="utf-8"
        )
    yaml_path = root / "data.yaml"
    yaml_path.write_text(
        json.dumps({
            "path": ".", "train": "images/train", "val": "images/val",
            "nc": len(names), "names": names, "module_type": "other",
        }),
        encoding="utf-8",
    )
    negative = tmp_path / "negative.png"
    Image.new("RGB", (24, 24), (20, 20, 20)).save(negative)

    base = summarize_training_sources(root, validation_fraction=0.2, negative_samples=[])
    changed_negative = summarize_training_sources(
        root, validation_fraction=0.2,
        negative_samples=[{"path": str(negative), "category": "ground", "source": str(tmp_path)}],
    )
    changed_split = summarize_training_sources(
        root, validation_fraction=0.2, split_strategy="source_folder",
        negative_samples=[],
    )
    assert base["dataset_fingerprint"] != changed_negative["dataset_fingerprint"]
    assert base["dataset_fingerprint"] != changed_split["dataset_fingerprint"]
    assert changed_negative["negative_sample_count"] == 1
