"""Regression guards for v2.9.68.7 (cp0085) — Increment 5: Enforce Strict Focus-Class Selection.

Verifies that:
1. plan_sequential_focus_stages() rejects empty or None focus_classes with TrainingDataError —
   NEVER auto-scheduling all present dataset classes.
2. Selecting 1 class (e.g., [1] Hotspot) in a multi-class dataset ({1, 2, 3, 5}) schedules ONLY
   1 stage exclusively for class 1 (zero unselected classes scheduled).
3. Selecting multiple classes preserves exact user-selected order and excludes all unselected classes.
4. Selecting a mix of present + 0-train classes schedules ONLY the present selected class(es), reports
   missing_train_classes, and never substitutes unselected classes; selecting only absent classes fails closed.
5. stage_class_virtual_dataset() builds a valid stage data.yaml without requiring PyYAML.
6. training_job_runner.py defaults consolidation_epochs=0 when sequential_class_finetuning=True and
   sequential_consolidation_epochs is unset; api.py and index.html enforce non-empty focus class selection.
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image

from thermoai.config import canonical_class_entries
from thermoai.training import (
    TrainingDataError,
    _dump_minimal_dataset_yaml,
    plan_sequential_focus_stages,
    prepare_virtual_dataset,
    stage_class_virtual_dataset,
)


def _build_multiclass_dataset(tmp_path: Path) -> tuple[Path, list[str]]:
    names = [str(c["name"]) for c in canonical_class_entries()]
    ds_root = tmp_path / "Datasets"
    rng = np.random.default_rng(85)
    for site, boxes in (
        ("SiteA", [(1, 0.1, 0.1), (2, 0.3, 0.1), (3, 0.5, 0.1), (5, 0.7, 0.1)]),
        ("SiteB", [(1, 0.15, 0.2), (2, 0.35, 0.2), (3, 0.55, 0.2), (5, 0.75, 0.2)]),
    ):
        d = ds_root / site
        (d / "images").mkdir(parents=True, exist_ok=True)
        (d / "labels").mkdir(parents=True, exist_ok=True)
        for cls_id, x0, y0 in boxes:
            arr = rng.integers(30, 220, size=(64, 64, 3), dtype=np.uint8)
            stem = f"{site}_c{cls_id}"
            Image.fromarray(arr).save(d / "images" / f"{stem}.png")
            x1, y1 = x0 + 0.12, y0 + 0.12
            (d / "labels" / f"{stem}.txt").write_text(
                f"{cls_id} {x0:.4f} {y0:.4f} {x1:.4f} {y0:.4f} {x1:.4f} {y1:.4f} {x0:.4f} {y1:.4f}\n",
                encoding="utf-8",
            )
        (d / "data.yaml").write_text(
            _dump_minimal_dataset_yaml({
                "path": d.as_posix(),
                "train": "images",
                "val": "images",
                "nc": len(names),
                "names": {i: n for i, n in enumerate(names)},
                "module_type": "crystalline_silicon",
            }),
            encoding="utf-8",
        )
    prep = prepare_virtual_dataset(
        ds_root,
        tmp_path / "cache",
        validation_fraction=0.5,
        seed=42,
        split_strategy="source_folder",
    )
    return Path(prep["data_yaml"]), names


def test_hr85_strict_focus_selection_never_auto_schedules_unselected_classes(tmp_path: Path) -> None:
    data_yaml, names = _build_multiclass_dataset(tmp_path)

    # 1. Empty or None focus_classes must fail closed (never auto-schedule {1, 2, 3, 5})
    for empty_val in (None, []):
        try:
            plan_sequential_focus_stages(data_yaml, empty_val, names)
            raise AssertionError(f"Expected TrainingDataError for focus_classes={empty_val!r}")
        except TrainingDataError as exc:
            assert "never auto-scheduled" in str(exc).lower()

    # 2. Single focus class [1] -> schedules ONLY [1], zero unselected classes {2, 3, 5}
    plan_one = plan_sequential_focus_stages(data_yaml, [1], names)
    assert plan_one["scheduled_focus_classes"] == [1]
    assert [s["cls_idx"] for s in plan_one["planned_stages"]] == [1]
    assert plan_one["missing_train_classes"] == []

    # 3. Multiple selected classes preserve exact user order and exclude unselected {2, 3}
    plan_two = plan_sequential_focus_stages(data_yaml, [5, 1, 5], names)
    assert plan_two["selected_focus_classes"] == [5, 1]
    assert plan_two["scheduled_focus_classes"] == [5, 1]
    assert [s["cls_idx"] for s in plan_two["planned_stages"]] == [5, 1]

    # 4. Mix of present [2] + absent [19] -> schedules ONLY [2], reports [19] missing, never schedules {1, 3, 5}
    plan_mix = plan_sequential_focus_stages(data_yaml, [2, 19], names)
    assert plan_mix["scheduled_focus_classes"] == [2]
    assert plan_mix["missing_train_classes"] == [19]
    assert [s["cls_idx"] for s in plan_mix["planned_stages"]] == [2]

    # 5. Only absent selected class [19] -> fails closed without falling back to unselected classes
    try:
        plan_sequential_focus_stages(data_yaml, [19], names)
        raise AssertionError("Expected TrainingDataError when no selected focus class has train instances")
    except TrainingDataError as exc:
        assert "will not be auto-scheduled" in str(exc).lower()

    # 6. stage_class_virtual_dataset works without PyYAML
    staged = stage_class_virtual_dataset(data_yaml, 1, tmp_path / "stage_cls_1", replay_fraction=0.2, seed=42)
    assert staged["target_class_index"] == 1
    assert staged["focus_train_count"] == 1
    assert Path(staged["data_yaml"]).is_file()


def test_hr85_runner_api_and_ui_enforce_strict_focus_class_selection() -> None:
    repo = Path(__file__).resolve().parents[1]
    runner_src = (repo / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    assert "plan_sequential_focus_stages(" in runner_src
    assert "HR-85-STRICT-FOCUS-CLASS-SELECTION" in runner_src
    assert "(0 if seq_class_enabled else" in runner_src

    api_src = (repo / "thermoai" / "api.py").read_text(encoding="utf-8")
    assert "HR-85-STRICT-FOCUS-CLASS-SELECTION" in api_src
    assert "unselected classes are never auto-scheduled" in api_src

    html_src = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'Focus classes (${focusClassIds.length} selected)' in html_src
    assert 'Focus classes (${focusClassIds.length || "All"})' not in html_src
    assert "Select at least one Focus Class before starting sequential training" in html_src
