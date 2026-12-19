from __future__ import annotations

from pathlib import Path

import yaml
from PIL import Image

from thermoai.training import (
    collect_replay_bank_yaml,
    discover_present_classes_in_dataset,
    stage_class_virtual_dataset,
    update_replay_bank,
)
from thermoai.training_models import TrainRequest
from thermoai.ui import render_ui_html


def _make_obb_sample(img_dir: Path, lbl_dir: Path, stem: str, cls_idx: int) -> Path:
    img_path = img_dir / f"{stem}.png"
    Image.new("RGB", (64, 64), color=(100, 100, 100)).save(img_path)
    lbl_path = lbl_dir / f"{stem}.txt"
    lbl_path.write_text(f"{cls_idx} 0.1 0.1 0.5 0.1 0.5 0.5 0.1 0.5\n", encoding="utf-8")
    return img_path


def test_discover_and_stage_class_virtual_dataset_with_replay(tmp_path: Path) -> None:
    ds_dir = tmp_path / "base_ds"
    img_dir = ds_dir / "images"
    lbl_dir = ds_dir / "labels"
    img_dir.mkdir(parents=True)
    lbl_dir.mkdir(parents=True)

    # Class 0 (2 images), Class 4 (2 images), Class 12 (2 images)
    p0a = _make_obb_sample(img_dir, lbl_dir, "c0_a", 0)
    p0b = _make_obb_sample(img_dir, lbl_dir, "c0_b", 0)
    p4a = _make_obb_sample(img_dir, lbl_dir, "c4_a", 4)
    p4b = _make_obb_sample(img_dir, lbl_dir, "c4_b", 4)
    p12a = _make_obb_sample(img_dir, lbl_dir, "c12_a", 12)
    p12b = _make_obb_sample(img_dir, lbl_dir, "c12_b", 12)

    (ds_dir / "train.txt").write_text("\n".join(p.as_posix() for p in [p0a, p0b, p4a, p4b, p12a]) + "\n", encoding="utf-8")
    (ds_dir / "val.txt").write_text("\n".join(p.as_posix() for p in [p12b]) + "\n", encoding="utf-8")

    names = {i: f"cls_{i}" for i in range(41)}
    base_yaml = ds_dir / "data.yaml"
    base_yaml.write_text(
        yaml.safe_dump({"path": str(ds_dir), "train": "train.txt", "val": "val.txt", "nc": 41, "names": names}, sort_keys=False),
        encoding="utf-8",
    )

    present = discover_present_classes_in_dataset(base_yaml)
    assert present == [0, 4, 12]

    stage = stage_class_virtual_dataset(base_yaml, 4, tmp_path / "stage_4", replay_fraction=0.2, seed=42)
    assert stage["target_class_index"] == 4
    assert stage["focus_train_count"] == 2
    assert stage["replay_train_count"] >= 1
    assert stage["train_count"] == stage["focus_train_count"] + stage["replay_train_count"]

    stage_cfg = yaml.safe_load(Path(stage["data_yaml"]).read_text(encoding="utf-8"))
    assert stage_cfg["nc"] == 41
    assert len(stage_cfg["names"]) == 41
    assert stage_cfg["names"][4] == "cls_4"


def test_sequential_class_finetuning_request_and_ui_toggle() -> None:
    req = TrainRequest(sequential_class_finetuning=True)
    assert req.sequential_class_finetuning is True
    assert req.focus_replay_fraction == 0.15
    html = render_ui_html()
    assert "sequentialClassFinetuning" in html


def test_persistent_replay_bank_anti_overfitting_and_dedup(tmp_path: Path) -> None:
    ds_dir = tmp_path / "ds"
    img_dir = ds_dir / "images"
    lbl_dir = ds_dir / "labels"
    img_dir.mkdir(parents=True)
    lbl_dir.mkdir(parents=True)

    imgs = [_make_obb_sample(img_dir, lbl_dir, f"s_{i}", 3) for i in range(6)]
    (ds_dir / "train.txt").write_text("\n".join(p.as_posix() for p in imgs) + "\n", encoding="utf-8")
    (ds_dir / "val.txt").write_text("", encoding="utf-8")
    names = [f"cls_{i}" for i in range(41)]
    base_yaml = ds_dir / "data.yaml"
    base_yaml.write_text(
        yaml.safe_dump({"path": str(ds_dir), "train": "train.txt", "val": "val.txt", "nc": 41, "names": {i: n for i, n in enumerate(names)}}, sort_keys=False),
        encoding="utf-8",
    )

    bank = tmp_path / "replay_bank"
    res = update_replay_bank(bank, base_yaml, max_per_class=24, seed=42)
    assert res["added_exemplars"] >= 1

    # Collect with anti-overfitting cap (max_per_class_per_run=2, max_total_ratio=0.2 of 10 = 2)
    replay_yaml = collect_replay_bank_yaml(
        bank,
        tmp_path / "replay_stage",
        names,
        current_train_count=10,
        max_total_ratio=0.2,
        max_per_class_per_run=2,
        seed=42,
    )
    assert replay_yaml is not None and replay_yaml.is_file()
    cfg = yaml.safe_load(replay_yaml.read_text(encoding="utf-8"))
    assert cfg["training_only"] is True
    staged_lines = [l for l in (replay_yaml.parent / "train.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(staged_lines) <= 2
    assert (replay_yaml.parent / "val.txt").read_text(encoding="utf-8").strip() == ""
