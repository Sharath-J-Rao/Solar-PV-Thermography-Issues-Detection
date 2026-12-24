"""Regression guards for v2.9.68.7 (cp0082) — Increment 2: HR-89 Audit & Resolve Duplicate Handling.

Verifies that:
1. Scan & Prepare merges .txt OBB labels and unions known_active_classes (and intersects known_absent_classes)
   for multi-box reviewed feedback tiles sharing an image SHA-256 — never dropping labels or losing wider masks.
2. All-black / all-zero NoData tiles (RGB PNG, grayscale mirror _gray.png, negative samples, and uncompressed
   >96 KiB TIFF) are excluded BEFORE split assignment and BEFORE SHA-256 comparison, so they NEVER inflate
   cross_split_leakage_skipped, duplicate_images_skipped, or negative_duplicate_images_skipped.
3. Real non-blank cross-site / cross-split duplicates ARE detected and reported in cross_split_leakage_skipped
   separately from blank_nodata_images_skipped.
4. update_replay_bank() skips solid-black NoData tiles and unions known_active_classes even when box count matches.
"""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
from PIL import Image

from thermoai.config import canonical_class_entries
from thermoai.training import _dump_minimal_dataset_yaml, prepare_virtual_dataset, update_replay_bank


def _write_ds(
    ds_dir: Path,
    names: list[str],
    tiles: list[tuple[str, np.ndarray, str, str]],
    *,
    training_only: bool = False,
    reviewed_missed: bool = False,
    confirmed_tp: bool = False,
    known_active: list[int] | None = None,
    known_absent: list[int] | None = None,
) -> Path:
    (ds_dir / "images").mkdir(parents=True, exist_ok=True)
    (ds_dir / "labels").mkdir(parents=True, exist_ok=True)
    for stem, arr, ext, lbl_txt in tiles:
        Image.fromarray(arr).save(ds_dir / "images" / f"{stem}{ext}")
        (ds_dir / "labels" / f"{stem}.txt").write_text(lbl_txt, encoding="utf-8")
    payload: dict = {
        "path": ds_dir.as_posix(),
        "train": "images",
        "val": "images",
        "nc": len(names),
        "names": {i: n for i, n in enumerate(names)},
        "module_type": "crystalline_silicon",
    }
    if training_only:
        payload["training_only"] = True
    if reviewed_missed:
        payload["reviewed_missed_issues"] = True
    if confirmed_tp:
        payload["confirmed_positive_feedback"] = True
    if known_active is not None:
        payload["known_active_classes"] = known_active
    if known_absent is not None:
        payload["known_absent_classes"] = known_absent
    yp = ds_dir / "data.yaml"
    yp.write_text(_dump_minimal_dataset_yaml(payload), encoding="utf-8")
    return yp


def test_hr89_blank_nodata_excluded_from_cross_site_leakage_and_negative_dups(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    ds_root = tmp_path / "Datasets"
    rng = np.random.default_rng(89)

    site_a_img = rng.integers(30, 210, size=(64, 64, 3), dtype=np.uint8)
    site_b_img = rng.integers(40, 220, size=(64, 64, 3), dtype=np.uint8)
    shared_real_img = rng.integers(50, 230, size=(64, 64, 3), dtype=np.uint8)
    blank_png = np.zeros((64, 64, 3), dtype=np.uint8)
    blank_tiff = np.zeros((256, 256, 3), dtype=np.uint8)

    _write_ds(
        ds_root / "Site_A",
        names,
        [
            ("site_a_valid", site_a_img, ".png", "1 0.10 0.10 0.25 0.10 0.25 0.25 0.10 0.25\n"),
            ("site_a_shared", shared_real_img, ".png", "1 0.30 0.30 0.45 0.30 0.45 0.45 0.30 0.45\n"),
            ("site_a_blank_edge", blank_png, ".png", "1 0.10 0.10 0.20 0.10 0.20 0.20 0.10 0.20\n"),
            ("site_a_blank_tif", blank_tiff, ".tif", "1 0.10 0.10 0.20 0.10 0.20 0.20 0.10 0.20\n"),
        ],
    )
    _write_ds(
        ds_root / "Site_B",
        names,
        [
            ("site_b_valid", site_b_img, ".png", "1 0.15 0.15 0.30 0.15 0.30 0.30 0.15 0.30\n"),
            ("site_b_shared", shared_real_img, ".png", "1 0.30 0.30 0.45 0.30 0.45 0.45 0.30 0.45\n"),
            ("site_b_blank_edge", blank_png, ".png", "1 0.10 0.10 0.20 0.10 0.20 0.20 0.10 0.20\n"),
        ],
    )

    neg_dir = tmp_path / "negatives"
    neg_dir.mkdir(parents=True)
    neg_blank_path = neg_dir / "neg_blank.png"
    Image.fromarray(blank_png).save(neg_blank_path)
    neg_real_path = neg_dir / "neg_real.png"
    Image.fromarray(rng.integers(10, 180, size=(64, 64, 3), dtype=np.uint8)).save(neg_real_path)

    summary = prepare_virtual_dataset(
        ds_root,
        tmp_path / "cache",
        validation_fraction=0.5,
        seed=42,
        split_strategy="source_folder",
        negative_samples=[
            {"path": str(neg_blank_path), "category": "hard_negative", "folder": "neg"},
            {"path": str(neg_real_path), "category": "hard_negative", "folder": "neg"},
        ],
    )

    assert summary["blank_nodata_images_skipped"] == 4
    assert summary["cross_split_leakage_skipped"] == 1
    assert summary["duplicate_images_skipped"] == 1
    assert summary["negative_duplicate_images_skipped"] == 0
    by_ds = {Path(s["dataset"]).name: s for s in summary["sources"]}
    assert by_ds["Site_A"]["images"] == 2
    assert by_ds["Site_A"]["blank_nodata_images_skipped"] == 2
    assert by_ds["Site_B"]["images"] == 2
    assert by_ds["Site_B"]["blank_nodata_images_skipped"] == 1


def test_hr89_same_box_different_mask_merges_active_and_replay_bank_skips_blanks(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    ds_root = tmp_path / "Datasets"
    rng = np.random.default_rng(189)
    valid_a = rng.integers(30, 200, size=(64, 64, 3), dtype=np.uint8)
    valid_b = rng.integers(35, 205, size=(64, 64, 3), dtype=np.uint8)
    fb_tile = rng.integers(45, 235, size=(64, 64, 3), dtype=np.uint8)
    blank_tile = np.zeros((64, 64, 3), dtype=np.uint8)

    _write_ds(ds_root / "TrainSite", names, [("t1", valid_a, ".png", "1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n")])
    _write_ds(ds_root / "ValSite", names, [("v1", valid_b, ".png", "1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n")])

    same_box = "1 0.400000 0.400000 0.550000 0.400000 0.550000 0.550000 0.400000 0.550000\n"
    fb1 = _write_ds(
        tmp_path / "fb" / "fb1",
        names,
        [("shared_fb", fb_tile, ".png", same_box)],
        training_only=True,
        reviewed_missed=True,
        known_active=[1, 2],
        known_absent=[2],
    )
    fb2 = _write_ds(
        tmp_path / "fb" / "fb2",
        names,
        [("shared_fb", fb_tile, ".png", same_box)],
        training_only=True,
        confirmed_tp=True,
        known_active=[1, 3],
        known_absent=[],
    )

    summary = prepare_virtual_dataset(
        ds_root,
        tmp_path / "cache",
        validation_fraction=0.5,
        seed=42,
        split_strategy="source_folder",
        training_only_yamls=[fb1, fb2],
    )
    assert summary["consolidated_multibox_tiles"] == 1
    assert summary["duplicate_images_skipped"] == 0

    sup = json.loads(Path(summary["supervision_manifest"]).read_text(encoding="utf-8"))
    cons_gid = next(gid for k, gid in sup["image_groups"].items() if "consolidated_feedback" in k)
    assert {1, 2, 3}.issubset(set(sup["group_masks"][cons_gid]))
    assert 2 not in set(sup["group_absent_masks"][cons_gid])
    assert {21, 36, 37, 38, 39}.issubset(set(sup["group_absent_masks"][cons_gid]))

    rb_dir = tmp_path / "replay_bank"
    blank_ds = _write_ds(tmp_path / "rb_blank", names, [("only_blank", blank_tile, ".png", same_box)])
    update_replay_bank(rb_dir, blank_ds)
    assert not list((rb_dir / "class_01" / "images").glob("*")) if (rb_dir / "class_01" / "images").exists() else True

    rb_ds1 = _write_ds(tmp_path / "rb_1", names, [("shared_fb", fb_tile, ".png", same_box)], known_active=[1])
    (tmp_path / "rb_1" / "supervision_manifest.json").write_text(
        json.dumps({
            "schema_version": "1.0.0",
            "class_count": len(names),
            "classes": names,
            "image_groups": {str((tmp_path / "rb_1" / "images" / "shared_fb.png").resolve()).casefold(): "g1"},
            "group_masks": {"g1": [1]},
            "group_absent_masks": {"g1": []},
            "group_module_types": {"g1": "crystalline_silicon"},
        }),
        encoding="utf-8",
    )
    rb_ds2 = _write_ds(tmp_path / "rb_2", names, [("shared_fb", fb_tile, ".png", same_box)], known_active=[1, 5])
    (tmp_path / "rb_2" / "supervision_manifest.json").write_text(
        json.dumps({
            "schema_version": "1.0.0",
            "class_count": len(names),
            "classes": names,
            "image_groups": {str((tmp_path / "rb_2" / "images" / "shared_fb.png").resolve()).casefold(): "g2"},
            "group_masks": {"g2": [1, 5]},
            "group_absent_masks": {"g2": []},
            "group_module_types": {"g2": "crystalline_silicon"},
        }),
        encoding="utf-8",
    )
    update_replay_bank(rb_dir, rb_ds1)
    update_replay_bank(rb_dir, rb_ds2)
    metas = list((rb_dir / "class_01" / "labels").glob("*.meta.json"))
    assert len(metas) == 1
    m_doc = json.loads(metas[0].read_text(encoding="utf-8"))
    assert {1, 5}.issubset(set(m_doc["known_active_classes"]))


def test_hr89_image_level_split_never_places_blank_nodata_into_val(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    ds_root = tmp_path / "Datasets"
    rng = np.random.default_rng(289)
    blank = np.zeros((64, 64, 3), dtype=np.uint8)
    tiles = [
        (f"valid_{i}", rng.integers(20 + i * 5, 220, size=(64, 64, 3), dtype=np.uint8), ".png", "1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n")
        for i in range(4)
    ] + [
        (f"blank_{i}", blank, ".png", "1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n")
        for i in range(4)
    ]
    _write_ds(ds_root / "MixedSite", names, tiles)
    summary = prepare_virtual_dataset(ds_root, tmp_path / "cache", validation_fraction=0.25, seed=7, split_strategy="image")
    assert summary["blank_nodata_images_skipped"] == 4
    assert summary["train_images"] == 3
    assert summary["val_images"] == 1
    assert summary["duplicate_images_skipped"] == 0
