"""Regression guards for v2.9.68.9 (cp0105) — Audit of Recent 6–10 Versions (Duplications, Under-Implementations, Regressions)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import numpy as np
from PIL import Image
import pytest

from thermoai.annotation import (
    _register_review_export,
    list_deduplicated_review_dataset_yamls,
)
from thermoai.store import SQLiteStore
from thermoai.training_scheduler import TrainingSchedulerService


def test_hr105_scheduler_upfront_validation_and_stage_lr0_freeze_forwarding(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    svc = TrainingSchedulerService(
        app_home=app_home,
        store=store,
        settings=None,
        start_training_fn=lambda req: {"job_id": "noop"},
        cancel_job_fn=lambda jid: {"job_id": jid},
    )
    with pytest.raises(ValueError, match="does not exist"):
        svc.start({
            "dataset_parent": str(tmp_path / "missing_datasets"),
            "items": [{"id": "r1", "label": "R1", "epochs": 5}],
        })

    req = svc._build_train_request(
        {
            "label": "Hotspot Refine",
            "technology_filter": "crystalline_silicon",
            "epochs": 15,
            "focus_classes": [1],
            "sequential_class_finetuning": True,
            "focus_replay_fraction": 0.35,
            "lr0": 0.00015,
            "freeze": 10,
        },
        {"dataset_parent": str(app_home), "imgsz_w": 1024, "imgsz_h": 1024, "cuda_fast_kernels": True},
        chained_pt=None,
    )
    assert req.sequential_class_finetuning is True
    assert req.sequential_stage_epochs == 15
    assert req.sequential_consolidation_epochs == 0
    assert req.sequential_stage_lr0 == pytest.approx(0.00015)
    assert req.sequential_stage_freeze == 10
    assert req.imgsz_w == 1024 and req.imgsz_h == 1024 and req.cuda_fast_kernels is True


def test_hr105_consolidated_fast_dedup_and_ui_wiring_guards(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]

    app_home = tmp_path / "app_home"
    pid = "proj_105"
    fb_root = app_home / "reviewed_missed_issues" / pid
    rng = np.random.default_rng(105)
    shared = rng.integers(20, 220, size=(64, 64, 3), dtype=np.uint8)
    uniq = rng.integers(30, 210, size=(64, 64, 3), dtype=np.uint8)
    lbl_a = "1 0.10 0.10 0.30 0.10 0.30 0.30 0.10 0.30\n"
    lbl_b = "2 0.50 0.50 0.70 0.50 0.70 0.70 0.50 0.70\n"

    def _mk(sid: str, aid: str, arr: np.ndarray, lbl: str, cls_i: int, ts: float) -> Path:
        ds = fb_root / f"class_{cls_i:02d}" / sid / "site_dataset"
        (ds / "images").mkdir(parents=True, exist_ok=True)
        (ds / "labels").mkdir(parents=True, exist_ok=True)
        ip, lp = ds / "images" / "t.png", ds / "labels" / "t.txt"
        Image.fromarray(arr).save(ip)
        lp.write_text(lbl, encoding="utf-8")
        yp = ds / "data.yaml"
        yp.write_text("path: .\ntrain: images\nval: images\nnc: 41\n", encoding="utf-8")
        mp = ds / "export_manifest.json"
        mp.write_text(json.dumps({
            "review_annotation_id": aid,
            "known_active_classes": [cls_i],
            "tiles": [{"labels": 1, "image_path": str(ip), "label_path": str(lp)}],
        }), encoding="utf-8")
        for fp in (ip, lp, yp, mp):
            os.utime(fp, (ts, ts))
        _register_review_export(fb_root, mp)
        return ds.parent

    old_dup = _mk("dup_old", "a-old", shared, lbl_a, 1, 1700000000.0)
    new_dup = _mk("dup_new", "a-new", shared, lbl_a, 1, 1760000000.0)
    diff_box = _mk("diff_box", "a-dif", shared, lbl_b, 2, 1700000000.0)
    uniq_tile = _mk("uniq_tile", "a-unq", uniq, lbl_a, 1, 1700000000.0)

    yamls = list_deduplicated_review_dataset_yamls(app_home, pid)
    assert len(yamls) == 3
    assert not old_dup.exists() and new_dup.exists() and diff_box.exists() and uniq_tile.exists()

    api_src = (root / "thermoai/api.py").read_text(encoding="utf-8")
    assert api_src.count("list_deduplicated_review_dataset_yamls(") == 3
    assert "reject_linked_path_components(hosted_data_root, raw_p, label=pfield)" in api_src

    bdc_src = (root / "thermoai/batch_detect_compare.py").read_text(encoding="utf-8")
    assert "deduplicate_reviewed_feedback_keep_latest" in bdc_src
    ijr_src = (root / "thermoai/inference_job_runner.py").read_text(encoding="utf-8")
    assert "deduplicate_reviewed_feedback_keep_latest" in ijr_src

    html_src = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "seqTechOrder" not in html_src and "setSeqTechOrder" not in html_src
    assert "listsDirtyRef.current" in html_src
