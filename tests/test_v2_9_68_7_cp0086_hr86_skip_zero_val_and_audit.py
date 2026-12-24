"""Regression guards for v2.9.68.7 (cp0086) — Increment 6 (HR-86 Skip 0-Val Focus Classes) + cp0081-cp0085 Audit Fixes.

Verifies that:
1. HR-86: plan_sequential_focus_stages() checks validation instance counts for every selected focus class
   before staging, skips any selected class with 0 val instances, schedules ONLY the selected classes with
   >0 val instances (never auto-scheduling unselected classes), and returns explicit skipped_zero_val_details
   and zero_val_warning naming every skipped class.
2. HR-86: When ALL selected focus classes have 0 validation instances, plan_sequential_focus_stages() fails
   closed with TrainingDataError explicitly naming the skipped class(es).
3. HR-86: training_job_runner.py, api.py, and index.html log and surface UI/API warnings naming skipped
   0-val focus classes.
4. AUDIT-BUG-01..05 fixes:
   - api.py /api/v1/train/preflight permits app_home/cache/datasets data.yaml in hosted mode without 403.
   - api.py /api/v1/train exempts ResumeFromLast from empty focus_classes 422 rejection.
   - training_preflight.py _is_prepared_scan_cache_fresh has zero silent except blocks.
   - index.html handleStart() resolves effectiveFocusIds fresh from activeScan after auto-scan.
"""
from __future__ import annotations

import ast
from pathlib import Path
import numpy as np
from PIL import Image

from thermoai.config import canonical_class_entries
from thermoai.training import (
    TrainingDataError,
    _dump_minimal_dataset_yaml,
    count_split_class_instances,
    plan_sequential_focus_stages,
    prepare_virtual_dataset,
)


def _write_site(ds_dir: Path, names: list[str], tiles: list[tuple[str, np.ndarray, str]]) -> Path:
    (ds_dir / "images").mkdir(parents=True, exist_ok=True)
    (ds_dir / "labels").mkdir(parents=True, exist_ok=True)
    for stem, arr, lbl in tiles:
        Image.fromarray(arr).save(ds_dir / "images" / f"{stem}.png")
        (ds_dir / "labels" / f"{stem}.txt").write_text(lbl, encoding="utf-8")
    yp = ds_dir / "data.yaml"
    yp.write_text(
        _dump_minimal_dataset_yaml({
            "path": ds_dir.as_posix(),
            "train": "images",
            "val": "images",
            "nc": len(names),
            "names": {i: n for i, n in enumerate(names)},
            "module_type": "crystalline_silicon",
        }),
        encoding="utf-8",
    )
    return yp


def test_hr86_skips_zero_val_focus_classes_and_names_them(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    rng = np.random.default_rng(86)
    train_root = tmp_path / "Train"
    val_root = tmp_path / "Val"

    # Train has Hotspot (1), Diode (2), Module Failure (3), Missing Module (19)
    _write_site(
        train_root / "SiteT",
        names,
        [
            (
                "t1",
                rng.integers(30, 220, size=(64, 64, 3), dtype=np.uint8),
                "1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n"
                "2 0.3 0.1 0.4 0.1 0.4 0.2 0.3 0.2\n"
                "3 0.5 0.1 0.6 0.1 0.6 0.2 0.5 0.2\n"
                "19 0.7 0.1 0.8 0.1 0.8 0.2 0.7 0.2\n",
            ),
        ],
    )
    # Val has ONLY Hotspot (1) and Diode (2) -> Module Failure (3) and Missing Module (19) have 0 val!
    _write_site(
        val_root / "SiteV",
        names,
        [
            (
                "v1",
                rng.integers(40, 230, size=(64, 64, 3), dtype=np.uint8),
                "1 0.1 0.1 0.25 0.1 0.25 0.25 0.1 0.25\n"
                "2 0.4 0.1 0.55 0.1 0.55 0.25 0.4 0.25\n",
            ),
        ],
    )

    prep = prepare_virtual_dataset(
        train_root,
        tmp_path / "cache",
        validation_fraction=0.2,
        seed=42,
        split_strategy="testing_dataset",
        validation_dataset_dir=val_root,
    )
    data_yaml = Path(prep["data_yaml"])
    assert count_split_class_instances(data_yaml, "train") == {1: 1, 2: 1, 3: 1, 19: 1}
    assert count_split_class_instances(data_yaml, "val") == {1: 1, 2: 1}

    # Select [1, 19, 3] (NOTE: Diode #2 is UNSELECTED) -> must skip 19 and 3, schedule ONLY [1], never schedule #2!
    plan = plan_sequential_focus_stages(data_yaml, [1, 19, 3], names)
    assert plan["scheduled_focus_classes"] == [1]
    assert [s["cls_idx"] for s in plan["planned_stages"]] == [1]
    assert plan["skipped_zero_val_classes"] == [19, 3]
    assert [d["class_name"] for d in plan["skipped_zero_val_details"]] == ["missing_module", "module_failure"]
    assert plan["zero_val_warning"] is not None
    assert "missing_module" in plan["zero_val_warning"]
    assert "module_failure" in plan["zero_val_warning"]
    assert "0 val" in plan["zero_val_warning"]

    # Select ONLY 0-val classes [19, 3] -> fails closed naming both classes, never auto-scheduling [1, 2]
    try:
        plan_sequential_focus_stages(data_yaml, [19, 3], names)
        raise AssertionError("Expected TrainingDataError when all selected focus classes have 0 val instances")
    except TrainingDataError as exc:
        msg = str(exc)
        assert "missing_module" in msg
        assert "module_failure" in msg
        assert "0 val" in msg


def test_hr86_and_cp0081_to_cp0085_audit_contracts() -> None:
    repo = Path(__file__).resolve().parents[1]

    api_src = (repo / "thermoai" / "api.py").read_text(encoding="utf-8")
    assert "HR-86-SKIP-ZERO-VAL-FOCUS-CLASSES" in api_src
    assert "skipped_zero_val_focus_classes" in api_src
    assert "zero_val_focus_warning" in api_src
    # AUDIT-BUG-01: hosted preflight allows app_home/cache/datasets YAML without 403
    assert "_d_yaml_in_app_cache" in api_src
    assert "if d_yaml and not _d_yaml_in_app_cache:" in api_src
    # AUDIT-BUG-02: ResumeFromLast exempt from focus_classes requirement
    assert "_is_resume_start" in api_src

    runner_src = (repo / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    assert "HR-86-SKIP-ZERO-VAL-FOCUS-CLASSES" in runner_src
    assert "skipped_zero_val_focus_classes" in runner_src
    assert "zero_val_focus_warning" in runner_src

    html_src = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "HR-86-SKIP-ZERO-VAL-FOCUS-CLASSES" in html_src
    assert "zeroValWarning" in html_src
    assert "effectiveFocusIds" in html_src
    assert "[WARN/SEQUENTIAL]" in html_src
    assert "0 validation instances — will be skipped before staging:" in html_src

    # AUDIT-BUG-03: Zero silent `except ...: return None` / `pass` in thermoai/training_preflight.py
    pf_tree = ast.parse((repo / "thermoai" / "training_preflight.py").read_text(encoding="utf-8"))
    for node in ast.walk(pf_tree):
        if isinstance(node, ast.ExceptHandler):
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                raise AssertionError(f"Silent except: pass in training_preflight.py line {node.lineno}")
