"""Regression guards for v2.9.68.7 (cp0083) — Increment 3: Auto-Run Scan & Preflight on Start Training.

Verifies that:
1. auto_prepare_and_preflight_training() automatically executes Scan & Prepare when prepared_dataset_dir
   is missing or stale (or parameters changed), runs inline preflight, and proceeds (ok=True) even when
   non-blocking NOT_VERIFIED notices occur (such as CPU auto-device probe on non-CUDA hosts).
2. When a fresh prepared_dataset_dir matches exact parameters and negative inventory, it reuses the fresh
   cache (scan_executed=False, reused_fresh_scan_cache=True) without redundant rescanning.
3. When prepared_dataset_dir is stale (mtime older than max_cache_age_seconds) or parameters change
   (e.g. validation_fraction), it automatically re-runs Scan & Prepare.
4. Actual blockers (e.g. Fine-Tune mode with empty/missing base_weights) halt launch with ok=False and
   populated blockers list.
5. Both thermoai/api.py (/api/v1/train) and thermoai/web/index.html (TrainSetupView.handleStart) wire
   auto-scan + inline preflight before launching the worker and halt only on actual blockers.
"""
from __future__ import annotations

import os
from pathlib import Path
import numpy as np
from PIL import Image

from thermoai.config import canonical_class_entries
from thermoai.training import _dump_minimal_dataset_yaml
from thermoai.training_preflight import auto_prepare_and_preflight_training


def _make_mini_dataset(ds_root: Path, names: list[str]) -> None:
    rng = np.random.default_rng(83)
    for site in ("SiteA", "SiteB"):
        d = ds_root / site
        (d / "images").mkdir(parents=True, exist_ok=True)
        (d / "labels").mkdir(parents=True, exist_ok=True)
        for idx in range(2):
            arr = rng.integers(30, 220, size=(64, 64, 3), dtype=np.uint8)
            Image.fromarray(arr).save(d / "images" / f"{site}_{idx}.png")
            (d / "labels" / f"{site}_{idx}.txt").write_text(
                "1 0.15 0.15 0.35 0.15 0.35 0.35 0.15 0.35\n", encoding="utf-8"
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


def test_hr83_auto_scan_when_missing_reuses_when_fresh_and_rescans_when_stale(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    ds_root = tmp_path / "Datasets"
    app_home = tmp_path / "app_home"
    _make_mini_dataset(ds_root, names)

    res1 = auto_prepare_and_preflight_training(
        app_home=app_home,
        dataset_parent=ds_root,
        prepared_dataset_dir=None,
        validation_fraction=0.5,
        split_seed=42,
        split_strategy="source_folder",
        technology_filter="crystalline_silicon",
        requested_device="auto",
        finetune_mode=False,
    )
    assert res1["ok"] is True
    assert res1["scan_executed"] is True
    assert res1["reused_fresh_scan_cache"] is False
    assert res1["blockers"] == []
    assert res1["prepared_dataset_dir"] and Path(res1["prepared_dataset_dir"]).is_dir()
    assert res1["data_yaml"] and Path(res1["data_yaml"]).is_file()
    assert res1["preflight"]["has_blockers"] is False
    assert any(g["gate"] == "dataset_and_supervision_manifest" and g["status"] == "PASS" for g in res1["preflight"]["gates"])

    res2 = auto_prepare_and_preflight_training(
        app_home=app_home,
        dataset_parent=ds_root,
        prepared_dataset_dir=res1["prepared_dataset_dir"],
        validation_fraction=0.5,
        split_seed=42,
        split_strategy="source_folder",
        technology_filter="crystalline_silicon",
        requested_device="auto",
        finetune_mode=False,
    )
    assert res2["ok"] is True
    assert res2["scan_executed"] is False
    assert res2["reused_fresh_scan_cache"] is True
    assert res2["prepared_dataset_dir"] == res1["prepared_dataset_dir"]

    res3 = auto_prepare_and_preflight_training(
        app_home=app_home,
        dataset_parent=ds_root,
        prepared_dataset_dir=res1["prepared_dataset_dir"],
        validation_fraction=0.25,
        split_seed=42,
        split_strategy="source_folder",
        technology_filter="crystalline_silicon",
        requested_device="auto",
        finetune_mode=False,
    )
    assert res3["ok"] is True
    assert res3["scan_executed"] is True
    assert res3["reused_fresh_scan_cache"] is False

    mf_path = Path(res3["prepared_dataset_dir"]) / "dataset_manifest.json"
    old_ts = mf_path.stat().st_mtime - 1200.0
    os.utime(mf_path, (old_ts, old_ts))
    res4 = auto_prepare_and_preflight_training(
        app_home=app_home,
        dataset_parent=ds_root,
        prepared_dataset_dir=res3["prepared_dataset_dir"],
        validation_fraction=0.25,
        split_seed=42,
        split_strategy="source_folder",
        technology_filter="crystalline_silicon",
        requested_device="auto",
        finetune_mode=False,
    )
    assert res4["ok"] is True
    assert res4["scan_executed"] is True
    assert res4["reused_fresh_scan_cache"] is False


def test_hr83_halts_only_on_actual_blockers(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    ds_root = tmp_path / "Datasets"
    app_home = tmp_path / "app_home"
    _make_mini_dataset(ds_root, names)

    blocked = auto_prepare_and_preflight_training(
        app_home=app_home,
        dataset_parent=ds_root,
        validation_fraction=0.5,
        split_seed=42,
        split_strategy="source_folder",
        technology_filter="crystalline_silicon",
        requested_device="auto",
        finetune_mode=True,
        base_weights=None,
    )
    assert blocked["ok"] is False
    assert blocked["preflight"]["overall_status"] == "FAIL"
    assert blocked["preflight"]["has_blockers"] is True
    assert any(b["gate"] == "base_checkpoint" for b in blocked["blockers"])


def test_hr83_api_and_ui_wire_inline_autoscan_and_preflight_on_start() -> None:
    repo = Path(__file__).resolve().parents[1]
    api_src = (repo / "thermoai" / "api.py").read_text(encoding="utf-8")
    assert "HR-83-AUTORUN-SCAN-AND-PREFLIGHT-ON-START" in api_src
    assert "auto_prepare_and_preflight_training(" in api_src
    assert "Training preflight blocked start:" in api_src
    assert "app.state.training_run_lock.locked()" in api_src
    assert "app.state.detection_run_lock.locked()" in api_src

    html_src = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "HR-83-AUTORUN-SCAN-AND-PREFLIGHT-ON-START" in html_src
    assert "handleScan({ autoStart: true })" in html_src
    assert 'post("/api/v1/train/preflight"' in html_src
    assert 'setJobStatus("Preflight Blocked")' in html_src
    assert "Preparing & Starting…" in html_src
