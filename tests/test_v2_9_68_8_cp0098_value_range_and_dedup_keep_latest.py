"""Regression guards for v2.9.68.8 (cp0098) — Make Dataset value_range UnboundLocalError Fix & Keep-Latest Deduplication."""
from __future__ import annotations

import json
import os
from pathlib import Path
import numpy as np
from PIL import Image

from thermoai.annotation import deduplicate_reviewed_feedback_keep_latest, _register_review_export
from thermoai.config import canonical_class_entries
from thermoai.training import _dump_minimal_dataset_yaml, prepare_virtual_dataset


def test_hr98_dataset_builder_initializes_value_range_on_all_paths() -> None:
    root = Path(__file__).resolve().parents[1]
    src = (root / "thermoai/dataset_builder.py").read_text(encoding="utf-8")
    assert "value_range: Any = None" in src
    assert "value_range = preload_vrange" in src
    assert "nonlocal value_range" in src and "value_range = vrange" in src
    assert 'written_tile_ids = {str(rec["tile_id"]) for rec in tile_records}' in src


def test_hr98_scan_prepare_and_feedback_dedup_keep_latest_only_when_same(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    ds_root = tmp_path / "Datasets"
    rng = np.random.default_rng(98)
    shared_tile = rng.integers(30, 220, size=(64, 64, 3), dtype=np.uint8)
    other_tile_a = rng.integers(40, 200, size=(64, 64, 3), dtype=np.uint8)
    other_tile_b = rng.integers(50, 210, size=(64, 64, 3), dtype=np.uint8)
    lbl_same = "1 0.100000 0.100000 0.300000 0.100000 0.300000 0.300000 0.100000 0.300000\n"

    def _mk(folder: Path, items: list[tuple[str, np.ndarray, str]], mtime_s: float) -> Path:
        (folder / "images").mkdir(parents=True, exist_ok=True)
        (folder / "labels").mkdir(parents=True, exist_ok=True)
        for st, arr, txt in items:
            ip = folder / "images" / f"{st}.png"
            lp = folder / "labels" / f"{st}.txt"
            Image.fromarray(arr).save(ip)
            lp.write_text(txt, encoding="utf-8")
            os.utime(ip, (mtime_s, mtime_s))
            os.utime(lp, (mtime_s, mtime_s))
        yp = folder / "data.yaml"
        yp.write_text(_dump_minimal_dataset_yaml({
            "path": folder.as_posix(), "train": "images", "val": "images",
            "nc": len(names), "names": {i: n for i, n in enumerate(names)},
            "module_type": "crystalline_silicon",
        }), encoding="utf-8")
        return yp

    t_old = 1700000000.0
    t_new = 1750000000.0
    _mk(ds_root / "site_old", [("dup_old", shared_tile, lbl_same), ("uniq_a", other_tile_a, lbl_same)], t_old)
    _mk(ds_root / "site_new", [("dup_new", shared_tile, lbl_same), ("uniq_b", other_tile_b, lbl_same)], t_new)

    summary = prepare_virtual_dataset(
        ds_root,
        tmp_path / "cache",
        validation_fraction=0.25,
        seed=42,
        split_strategy="image",
        include_grayscale_mirrors=False,
    )
    train_paths = Path(summary["train_list"]).read_text(encoding="utf-8").splitlines()
    val_paths = Path(summary["val_list"]).read_text(encoding="utf-8").splitlines()
    if any("dup_new.png" in p for p in train_paths) or any("dup_old.png" in p for p in train_paths):
        if not (any("dup_new.png" in p for p in val_paths) or any("dup_old.png" in p for p in val_paths)):
            assert any("dup_new.png" in p for p in train_paths)
            assert not any("dup_old.png" in p for p in train_paths)

    fb_root = tmp_path / "reviewed_missed_issues" / "proj_1"
    lbl_diff = "2 0.500000 0.500000 0.700000 0.500000 0.700000 0.700000 0.500000 0.700000\n"

    def _mk_fb(sample_id: str, aid: str, txt: str, cls_idx: int, mtime_s: float) -> Path:
        ds_d = fb_root / f"class_{cls_idx:02d}" / sample_id / "site_dataset"
        (ds_d / "images").mkdir(parents=True, exist_ok=True)
        (ds_d / "labels").mkdir(parents=True, exist_ok=True)
        ip = ds_d / "images" / "tile.png"
        lp = ds_d / "labels" / "tile.txt"
        Image.fromarray(shared_tile).save(ip)
        lp.write_text(txt, encoding="utf-8")
        mp = ds_d / "export_manifest.json"
        mp.write_text(json.dumps({
            "review_annotation_id": aid,
            "known_active_classes": [cls_idx],
            "tiles": [{"labels": 1, "image_path": str(ip), "label_path": str(lp)}],
        }), encoding="utf-8")
        for fp in (ip, lp, mp):
            os.utime(fp, (mtime_s, mtime_s))
        _register_review_export(fb_root, mp)
        return ds_d.parent

    old_dir = _mk_fb("s_old", "man-old-00000001", lbl_same, 1, t_old)
    new_dir = _mk_fb("s_new", "man-new-00000002", lbl_same, 1, t_new)
    diff_dir = _mk_fb("s_diff", "man-dif-00000003", lbl_diff, 2, t_old)

    dd_res = deduplicate_reviewed_feedback_keep_latest(fb_root)
    assert dd_res == {"scanned": 3, "removed": 1, "kept": 2}
    assert not old_dir.exists()
    assert new_dir.exists()
    assert diff_dir.exists()
