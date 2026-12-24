"""Regression guards for v2.9.68.7 (cp0084) — Increment 4: Display Train & Val Instance Counts in Sequential Picker.

Verifies that:
1. prepare_virtual_dataset() writes exact per-class train and val instance counts into both
   dataset_manifest.json and its returned scan payload (`class_counts`, `val_class_counts`,
   `train_class_counts_by_id`, `val_class_counts_by_id`), including 0-val classes absent from val_class_counts.
2. auto_prepare_and_preflight_training() preserves exact `class_counts`, `val_class_counts`,
   `train_class_counts_by_id`, and `val_class_counts_by_id` on fresh scan cache reuse.
3. thermoai/web/index.html renders exact split counts beside each class button in Train -> Setup & Run
   Focus Classes picker (e.g., `Hotspot (1,913 train, 741 val)`) from the scan manifest.
"""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
from PIL import Image

from thermoai.config import canonical_class_entries
from thermoai.training import _dump_minimal_dataset_yaml, prepare_virtual_dataset
from thermoai.training_preflight import auto_prepare_and_preflight_training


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


def test_hr84_scan_manifest_exposes_exact_train_and_val_counts_by_name_and_id(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    rng = np.random.default_rng(84)
    train_root = tmp_path / "TrainSites"
    val_root = tmp_path / "ValSites"

    # Train: 3 hotspot (id=1), 2 diode_failure (id=2), 1 missing_module (id=19)
    _write_site(
        train_root / "SiteTrain",
        names,
        [
            (
                "tr_01",
                rng.integers(25, 225, size=(64, 64, 3), dtype=np.uint8),
                "1 0.10 0.10 0.20 0.10 0.20 0.20 0.10 0.20\n"
                "1 0.30 0.10 0.40 0.10 0.40 0.20 0.30 0.20\n"
                "2 0.50 0.10 0.60 0.10 0.60 0.20 0.50 0.20\n",
            ),
            (
                "tr_02",
                rng.integers(30, 230, size=(64, 64, 3), dtype=np.uint8),
                "1 0.15 0.40 0.25 0.40 0.25 0.50 0.15 0.50\n"
                "2 0.35 0.40 0.45 0.40 0.45 0.50 0.35 0.50\n"
                "19 0.55 0.40 0.65 0.40 0.65 0.50 0.55 0.50\n",
            ),
        ],
    )
    # Val: 2 hotspot (id=1), 1 diode_failure (id=2), 0 missing_module (id=19)
    _write_site(
        val_root / "SiteVal",
        names,
        [
            (
                "va_01",
                rng.integers(35, 235, size=(64, 64, 3), dtype=np.uint8),
                "1 0.10 0.10 0.22 0.10 0.22 0.22 0.10 0.22\n"
                "1 0.32 0.10 0.44 0.10 0.44 0.22 0.32 0.22\n"
                "2 0.55 0.10 0.67 0.10 0.67 0.22 0.55 0.22\n",
            ),
        ],
    )

    app_home = tmp_path / "app_home"
    summary = prepare_virtual_dataset(
        train_root,
        app_home / "cache" / "datasets",
        validation_fraction=0.2,
        seed=42,
        split_strategy="testing_dataset",
        validation_dataset_dir=val_root,
        technology_filter="crystalline_silicon",
    )

    assert summary["class_counts"] == {"hotspot": 3, "diode_failure": 2, "missing_module": 1}
    assert summary["val_class_counts"] == {"hotspot": 2, "diode_failure": 1}
    assert summary["train_class_counts_by_id"] == {"1": 3, "2": 2, "19": 1}
    assert summary["val_class_counts_by_id"] == {"1": 2, "2": 1}

    manifest_doc = json.loads((Path(summary["dataset_dir"]) / "dataset_manifest.json").read_text(encoding="utf-8"))
    assert manifest_doc["class_counts"] == summary["class_counts"]
    assert manifest_doc["val_class_counts"] == summary["val_class_counts"]
    assert manifest_doc["train_class_counts_by_id"] == summary["train_class_counts_by_id"]
    assert manifest_doc["val_class_counts_by_id"] == summary["val_class_counts_by_id"]

    # Confirm fresh cache reuse preserves exact by-id and by-name split counts
    reused = auto_prepare_and_preflight_training(
        app_home=app_home,
        dataset_parent=train_root,
        prepared_dataset_dir=summary["dataset_dir"],
        validation_fraction=0.2,
        split_seed=42,
        split_strategy="testing_dataset",
        validation_dataset_dir=val_root,
        technology_filter="crystalline_silicon",
        requested_device="auto",
        finetune_mode=False,
    )
    assert reused["ok"] is True
    assert reused["reused_fresh_scan_cache"] is True
    assert reused["prepared"]["train_class_counts_by_id"] == {"1": 3, "2": 2, "19": 1}
    assert reused["prepared"]["val_class_counts_by_id"] == {"1": 2, "2": 1}


def test_hr84_ui_sequential_picker_renders_exact_train_val_instance_counts() -> None:
    repo = Path(__file__).resolve().parents[1]
    html_src = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "HR-84-SEQUENTIAL-PICKER-TRAIN-VAL-COUNTS" in html_src
    assert "train_class_counts_by_id" in html_src
    assert "val_class_counts_by_id" in html_src
    assert "val_class_counts" in html_src
    assert "${baseLabel} (${counts.train.toLocaleString()} train, ${counts.val.toLocaleString()} val)" in html_src
