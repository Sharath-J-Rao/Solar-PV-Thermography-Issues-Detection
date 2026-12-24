"""Regression guards for v2.9.68.7 (cp0079) — Multi-Box Feedback Consolidation & Blank NoData Edge-Tile Guard:
1. HR-79-DEDUP-FEEDBACK-MERGE:
   - Reproduces the exact 8-box / 1-tile `ICR_02_r0003_c0001.png` scenario (`module_failure` x3, `string_failure` x2,
     `diode_failure` x1, `missing_module` x1 in `reviewed_missed_issues`, plus `hotspot` x1 in `reviewed_confirmed_positives`)
     where every reviewed export folder contains an identical byte-for-byte copy of `ICR_02_r0003_c0001.png` with 1 box.
   - Proves `prepare_virtual_dataset()` merges all 8 distinct OBB boxes into a consolidated tile + `.txt` label file,
     unions all 5 active classes `{1, 2, 3, 5, 19}` in `supervision_manifest.json`, preserves `2x` missed-issue oversampling
     in `train.txt`, reports `duplicate_images_skipped == 0` for those merged feedback boxes, and updates `class_counts`.
   - Also proves `update_replay_bank()` merges new boxes onto an existing tile SHA-256 exemplar instead of dropping them.
2. HR-79-BLANK-NODATA-SKIP:
   - Reproduces cross-site solid-black all-zero NoData edge tiles (`Brazoria_West_r0000_c0009.png`, `Brazoria_West_r0000_c0009_gray.png`,
     `Atlas_6_13_r0012_c0001.png`) and proves `prepare_virtual_dataset()` excludes them cleanly (`blank_nodata_images_skipped == 3`)
     before cross-split / within-split SHA-256 comparison.
"""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
from PIL import Image

from thermoai.config import canonical_class_entries
from thermoai.training import _dump_minimal_dataset_yaml, prepare_virtual_dataset, update_replay_bank


def _write_mini_dataset(
    ds_dir: Path,
    names: list[str],
    tiles: list[tuple[str, np.ndarray, str]],
    *,
    training_only: bool = False,
    reviewed_missed: bool = False,
    confirmed_tp: bool = False,
    known_active: list[int] | None = None,
) -> Path:
    (ds_dir / "images").mkdir(parents=True, exist_ok=True)
    (ds_dir / "labels").mkdir(parents=True, exist_ok=True)
    for stem, arr, lbl_txt in tiles:
        Image.fromarray(arr).save(ds_dir / "images" / f"{stem}.png")
        (ds_dir / "labels" / f"{stem}.txt").write_text(lbl_txt, encoding="utf-8")
    yaml_payload: dict = {
        "path": ds_dir.as_posix(),
        "train": "images",
        "val": "images",
        "nc": len(names),
        "names": {i: n for i, n in enumerate(names)},
        "module_type": "crystalline_silicon",
    }
    if training_only:
        yaml_payload["training_only"] = True
    if reviewed_missed:
        yaml_payload["reviewed_missed_issues"] = True
    if confirmed_tp:
        yaml_payload["confirmed_positive_feedback"] = True
    if known_active is not None:
        yaml_payload["known_active_classes"] = known_active
    yaml_p = ds_dir / "data.yaml"
    yaml_p.write_text(_dump_minimal_dataset_yaml(yaml_payload), encoding="utf-8")
    return yaml_p


def test_scan_prepare_merges_8_reviewed_feedback_boxes_on_same_tile_and_skips_blank_nodata_tiles(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    ds_root = tmp_path / "Datasets"

    rng = np.random.default_rng(79)
    brazoria_valid = rng.integers(30, 220, size=(64, 64, 3), dtype=np.uint8)
    atlas_valid = rng.integers(40, 230, size=(64, 64, 3), dtype=np.uint8)
    solid_black_nodata = np.zeros((64, 64, 3), dtype=np.uint8)

    _write_mini_dataset(
        ds_root / "Brazoria_West_dataset",
        names,
        [
            ("Brazoria_West_r0005_c0005", brazoria_valid, "1 0.10 0.10 0.25 0.10 0.25 0.25 0.10 0.25\n"),
            ("Brazoria_West_r0000_c0009", solid_black_nodata, "1 0.10 0.10 0.20 0.10 0.20 0.20 0.10 0.20\n"),
        ],
    )
    gray_dir = ds_root / "gray scale" / "Brazoria_West_dataset_gray"
    _write_mini_dataset(
        gray_dir,
        names,
        [
            ("Brazoria_West_r0005_c0005_gray", np.repeat(brazoria_valid[:, :, :1], 3, axis=2), "1 0.10 0.10 0.25 0.10 0.25 0.25 0.10 0.25\n"),
            ("Brazoria_West_r0000_c0009_gray", solid_black_nodata, "1 0.10 0.10 0.20 0.10 0.20 0.20 0.10 0.20\n"),
        ],
    )
    _write_mini_dataset(
        ds_root / "Atlas_6_dataset",
        names,
        [
            ("Atlas_6_13_r0004_c0004", atlas_valid, "1 0.30 0.30 0.45 0.30 0.45 0.45 0.30 0.45\n"),
            ("Atlas_6_13_r0012_c0001", solid_black_nodata, "1 0.15 0.15 0.25 0.15 0.25 0.25 0.15 0.25\n"),
        ],
    )

    icr_tile = rng.integers(25, 245, size=(64, 64, 3), dtype=np.uint8)
    feedback_specs = [
        ("missed_01_mod_fail_a", 3, 0.05, 0.05, True),
        ("missed_02_mod_fail_b", 3, 0.20, 0.05, True),
        ("missed_03_mod_fail_c", 3, 0.35, 0.05, True),
        ("missed_04_str_fail_a", 5, 0.50, 0.05, True),
        ("missed_05_str_fail_b", 5, 0.65, 0.05, True),
        ("missed_06_diode", 2, 0.05, 0.40, True),
        ("missed_07_missing_mod", 19, 0.30, 0.40, True),
        ("tp_08_hotspot", 1, 0.60, 0.40, False),
    ]
    extra_yamls: list[Path] = []
    fb_root = tmp_path / "feedback_exports"
    for folder_nm, c_idx, x0, y0, is_missed in feedback_specs:
        x1, y1 = round(x0 + 0.10, 4), round(y0 + 0.12, 4)
        lbl_line = f"{c_idx} {x0:.6f} {y0:.6f} {x1:.6f} {y0:.6f} {x1:.6f} {y1:.6f} {x0:.6f} {y1:.6f}\n"
        yp = _write_mini_dataset(
            fb_root / folder_nm / "ICR_02_dataset",
            names,
            [("ICR_02_r0003_c0001", icr_tile, lbl_line)],
            training_only=True,
            reviewed_missed=is_missed,
            confirmed_tp=(not is_missed),
            known_active=[c_idx],
        )
        extra_yamls.append(yp)

    summary = prepare_virtual_dataset(
        ds_root,
        tmp_path / "cache",
        validation_fraction=0.5,
        seed=42,
        split_strategy="source_folder",
        training_only_yamls=extra_yamls,
        include_grayscale_mirrors=True,
    )

    assert summary["blank_nodata_images_skipped"] == 3
    assert summary["consolidated_multibox_tiles"] == 1
    assert summary["consolidated_feedback_boxes_merged"] == 8
    assert summary["duplicate_images_skipped"] == 0

    train_lines = Path(summary["train_list"]).read_text(encoding="utf-8").splitlines()
    cons_entries = [Path(p) for p in train_lines if "consolidated_feedback" in p]
    assert len(cons_entries) == 2
    assert cons_entries[0] == cons_entries[1]

    cons_lbl = cons_entries[0].parent.parent / "labels" / f"{cons_entries[0].stem}.txt"
    merged_rows = [ln.strip() for ln in cons_lbl.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(merged_rows) == 8
    merged_cls_list = sorted(int(r.split()[0]) for r in merged_rows)
    assert merged_cls_list == [1, 2, 3, 3, 3, 5, 5, 19]

    sup_doc = json.loads(Path(summary["supervision_manifest"]).read_text(encoding="utf-8"))
    matched_gid = next((gid for ik, gid in sup_doc["image_groups"].items() if cons_entries[0].name.casefold() in ik.casefold()), None)
    assert matched_gid is not None
    active_for_cons = set(sup_doc["group_masks"][matched_gid])
    assert {1, 2, 3, 5, 19}.issubset(active_for_cons)

    rb_dir = tmp_path / "replay_bank"
    update_replay_bank(rb_dir, extra_yamls[0])
    update_replay_bank(rb_dir, extra_yamls[1])
    cls03_lbls = list((rb_dir / "class_03" / "labels").glob("*.txt"))
    assert len(cls03_lbls) == 1
    assert len([ln for ln in cls03_lbls[0].read_text(encoding="utf-8").splitlines() if ln.strip()]) == 2
