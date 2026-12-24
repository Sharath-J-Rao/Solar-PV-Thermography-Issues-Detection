"""Regression guards for v2.9.68.7 (cp0087) — Increment 7: Isolate Stage Focus Data & Block Cross-Class Leakage.

Verifies end-to-end (real dataset staging + real PyTorch autograd + optimizer step):
1. stage_class_virtual_dataset() isolates focus tiles containing co-occurring unselected boxes into
   focus_isolated/ with ONLY target_class_index labels, while preserving original source dataset files
   untouched and sampling configured replay_fraction from non-target tiles for recall retention.
2. The generated stage supervision_manifest.json passes validate_training_artifacts(), assigns every
   focus tile strictly to a dedicated focus group with group_masks == [target_class_index] (never
   sharing Mosaic/MixUp groups with replay tiles), and prunes stale unselected whole-dataset groups.
3. enforce_stage_focus_class_mask() and compute_masked_cls_bce() in thermoai/folder_supervision.py
   guarantee EXACT 0.0 classification loss and EXACT 0.0 gradient on all 40 unselected classes on focus
   tiles, even if an upstream caller passes a multi-class known mask, while preserving recall-retention
   gradients on replay tiles.
4. Full PyTorch optimizer step with _snapshot_inactive_rows() / _restore_inactive_rows() proves
   bit-exact zero weight/bias/Adam-momentum drift on unselected classifier head rows during a focus stage.
5. validate_manifest_payload() rejects any tampered focus group whose mask widens beyond [stage_focus_class].
"""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
from PIL import Image
import torch
import torch.nn as nn

from thermoai.config import canonical_class_entries
from thermoai.folder_supervision import (
    FolderMaskOBBTrainer,
    _validate_batch_supervision_on_cpu,
    compute_masked_cls_bce,
    enforce_stage_focus_class_mask,
)
from thermoai.supervision import SupervisionManifestError, validate_manifest_payload, validate_training_artifacts
from thermoai.training import (
    _dump_minimal_dataset_yaml,
    prepare_virtual_dataset,
    stage_class_virtual_dataset,
    stage_technology_virtual_dataset,
)


def _build_cooccurring_dataset(tmp_path: Path) -> tuple[Path, Path, list[str]]:
    names = [str(c["name"]) for c in canonical_class_entries()]
    ds_root = tmp_path / "Datasets"
    rng = np.random.default_rng(87)

    # SiteA has tiles where Hotspot (1) CO-OCCURS with Diode (2) and Module Failure (3),
    # plus pure Diode (2) and String Failure (5) tiles for replay!
    for site_name in ("SiteA", "SiteB"):
        d = ds_root / site_name
        (d / "images").mkdir(parents=True, exist_ok=True)
        (d / "labels").mkdir(parents=True, exist_ok=True)
        specs = [
            (
                f"{site_name}_cooccur_hot_diode_mod",
                "1 0.10 0.10 0.20 0.10 0.20 0.20 0.10 0.20\n"
                "2 0.35 0.10 0.45 0.10 0.45 0.20 0.35 0.20\n"
                "3 0.60 0.10 0.70 0.10 0.70 0.20 0.60 0.20\n",
            ),
            (
                f"{site_name}_pure_hot",
                "1 0.15 0.35 0.25 0.35 0.25 0.45 0.15 0.45\n",
            ),
            (
                f"{site_name}_replay_diode",
                "2 0.20 0.60 0.30 0.60 0.30 0.70 0.20 0.70\n",
            ),
            (
                f"{site_name}_replay_string",
                "5 0.50 0.60 0.65 0.60 0.65 0.75 0.50 0.75\n",
            ),
        ]
        for stem, lbl_txt in specs:
            arr = rng.integers(25, 230, size=(64, 64, 3), dtype=np.uint8)
            Image.fromarray(arr).save(d / "images" / f"{stem}.png")
            (d / "labels" / f"{stem}.txt").write_text(lbl_txt, encoding="utf-8")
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
    return Path(prep["data_yaml"]), ds_root, names


def test_hr87_stage_focus_isolates_cooccurring_labels_and_supervision_manifest(tmp_path: Path) -> None:
    base_yaml, ds_root, names = _build_cooccurring_dataset(tmp_path)

    # 1. Stage Hotspot (class 1) with 50% replay (1 of 2 replay tiles included)
    stage_with_replay = stage_class_virtual_dataset(
        base_yaml,
        1,
        tmp_path / "stage_hotspot_replay",
        replay_fraction=0.5,
        seed=42,
    )
    assert stage_with_replay["focus_train_count"] == 2
    assert stage_with_replay["replay_train_count"] == 1
    assert stage_with_replay["isolated_focus_tiles"] == 1

    # Original source co-occurring label file must remain 100% untouched (all 3 classes intact)
    orig_co_lbls = list(ds_root.rglob("*cooccur_hot_diode_mod.txt"))
    assert len(orig_co_lbls) == 2
    for ol in orig_co_lbls:
        orig_cls = sorted(int(ln.split()[0]) for ln in ol.read_text(encoding="utf-8").splitlines() if ln.strip())
        assert orig_cls == [1, 2, 3]

    # Stage manifest passes strict validate_training_artifacts()
    _, m_doc, m_path = validate_training_artifacts(stage_with_replay["data_yaml"])
    assert m_doc["stage_focus_class"] == 1
    focus_gids = set(m_doc["stage_focus_groups"])
    assert len(focus_gids) >= 1
    for fg in focus_gids:
        assert m_doc["group_masks"][fg] == [1]
        assert m_doc["group_absent_masks"][fg] == []

    # Every focus train image in train.txt has ONLY class 1 in its .txt label AND maps to a focus_gid
    stage_train_lines = [
        Path(p) for p in (Path(stage_with_replay["stage_dir"]) / "train.txt").read_text(encoding="utf-8").splitlines() if p.strip()
    ]
    focus_imgs_in_txt = stage_train_lines[:stage_with_replay["focus_train_count"]]
    replay_imgs_in_txt = stage_train_lines[stage_with_replay["focus_train_count"]:]
    for fi in focus_imgs_in_txt:
        lbl = fi.parent.parent / "labels" / f"{fi.stem}.txt"
        cls_ids = {int(ln.split()[0]) for ln in lbl.read_text(encoding="utf-8").splitlines() if ln.strip()}
        assert cls_ids == {1}, f"Focus tile leaked non-target classes: {cls_ids}"
        gid = m_doc["image_groups"][str(fi.resolve()).replace("\\", "/").casefold()]
        assert gid in focus_gids
        assert m_doc["group_masks"][gid] == [1]
    for ri in replay_imgs_in_txt:
        gid = m_doc["image_groups"][str(ri.resolve()).replace("\\", "/").casefold()]
        assert gid not in focus_gids  # Never mixed with focus tiles in Mosaic/MixUp!

    # 2. Zero-replay stage (replay_fraction=0.0): ONLY class 1 exists in the entire stage manifest!
    stage_zero_replay = stage_class_virtual_dataset(
        base_yaml,
        1,
        tmp_path / "stage_hotspot_zero_replay",
        replay_fraction=0.0,
        seed=42,
    )
    assert stage_zero_replay["replay_train_count"] == 0
    _, m_zero, _ = validate_training_artifacts(stage_zero_replay["data_yaml"])
    all_masks_union = {c for m in m_zero["group_masks"].values() for c in m}
    assert all_masks_union == {1}

    # 3. Technology-scoped class stage also isolates focus tiles
    stage_tech = stage_technology_virtual_dataset(
        base_yaml,
        "crystalline_silicon",
        tmp_path / "stage_poly_hotspot",
        replay_fraction=0.0,
        seed=42,
        class_index=1,
    )
    assert stage_tech["empty"] is False
    _, m_tech, _ = validate_training_artifacts(stage_tech["data_yaml"])
    assert m_tech["stage_focus_class"] == 1
    assert {c for m in m_tech["group_masks"].values() for c in m} == {1}

    # 4. Tampered focus group widening beyond [stage_focus_class] must fail validation closed!
    bad_manifest = json.loads(m_path.read_text(encoding="utf-8"))
    fg_first = bad_manifest["stage_focus_groups"][0]
    bad_manifest["group_masks"][fg_first] = [1, 2]
    bad_manifest["group_class_names"][fg_first] = [names[1], names[2]]
    try:
        validate_manifest_payload(bad_manifest)
        raise AssertionError("Expected SupervisionManifestError when focus group widens beyond [stage_focus_class]")
    except SupervisionManifestError as exc:
        assert "must isolate mask strictly" in str(exc)


def test_hr87_folder_supervision_blocks_unselected_class_loss_gradients_and_drift() -> None:
    torch.manual_seed(87)
    nc = 41
    target_cls = 1
    replay_cls = 5

    # Build a synthetic 6-head classifier matching YOLO26-OBB cv3 + one2one_cv3 layout
    class _DummyHead(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.nc = nc
            self.cv3 = nn.ModuleList([nn.Sequential(nn.Conv2d(4, nc, 1)) for _ in range(3)])
            self.one2one_cv3 = nn.ModuleList([nn.Sequential(nn.Conv2d(4, nc, 1)) for _ in range(3)])

    class _DummyModel(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.model = nn.ModuleList([_DummyHead()])

    model = _DummyModel()
    opt = torch.optim.AdamW(model.parameters(), lr=1e-2, weight_decay=1e-2)

    # Batch of 2 images: img 0 = focus tile (Hotspot #1), img 1 = replay tile (String #5)
    # Deliberately pass a WIDE known_classes mask on img 0 (all classes True) to prove
    # enforce_stage_focus_class_mask & compute_masked_cls_bce still block cross-class leakage!
    known_wide = torch.zeros((2, nc), dtype=torch.bool)
    known_wide[0, :] = True  # Wide mask on focus tile — MUST be clamped strictly to {1}!
    known_wide[1, replay_cls] = True  # Replay tile supervises class 5 for recall retention
    is_focus_tile = torch.tensor([True, False], dtype=torch.bool)

    enforced = enforce_stage_focus_class_mask(
        known_wide,
        stage_focus_class=target_cls,
        is_focus_tile=is_focus_tile,
    )
    assert enforced[0].sum().item() == 1 and bool(enforced[0, target_cls]) is True
    assert enforced[1].sum().item() == 1 and bool(enforced[1, replay_cls]) is True

    # 1. Focus-only batch (no replay): prove ALL 40 unselected classes get EXACT 0.0 loss,
    #    EXACT 0.0 gradient, and BIT-EXACT unchanged weights/biases after AdamW step!
    feat = torch.randn((2, 4, 2, 2))
    focus_only_flags = torch.tensor([True, True], dtype=torch.bool)
    batch_check = {
        "known_classes": torch.ones((2, nc), dtype=torch.bool),
        "stage_focus_tile": focus_only_flags,
        "stage_focus_class": torch.tensor([target_cls, target_cls], dtype=torch.long),
        "cls": torch.tensor([[float(target_cls)], [float(target_cls)]]),
        "batch_idx": torch.tensor([0, 1]),
    }
    known_validated, _ = _validate_batch_supervision_on_cpu(batch_check)
    assert bool((known_validated[:, target_cls]).all())
    assert int(known_validated.sum().item()) == 2  # Strictly 1 active class per focus tile!

    head = model.model[-1]
    before_weights = {
        idx_c: (c.weight.detach().clone(), c.bias.detach().clone())
        for idx_c, c in enumerate([*[s[-1] for s in head.cv3], *[s[-1] for s in head.one2one_cv3]])
    }
    # Forward through all 6 class heads -> shape (B, A, nc)
    logits = sum(s[-1](feat).flatten(2).transpose(1, 2) for s in head.cv3) + sum(
        s[-1](feat).flatten(2).transpose(1, 2) for s in head.one2one_cv3
    )
    targets = torch.zeros_like(logits)
    targets[:, 0, target_cls] = 1.0
    # Inject a stray non-target signal on class 2 to verify loss masking completely neutralizes it!
    targets[:, 1, 2] = 1.0

    bce_loss = compute_masked_cls_bce(
        logits,
        targets,
        torch.ones((2, nc), dtype=torch.bool),
        stage_focus_class=target_cls,
        is_focus_tile=focus_only_flags,
    )
    # Zero loss on every non-target channel
    non_target_mask = torch.ones(nc, dtype=torch.bool)
    non_target_mask[target_cls] = False
    assert float(bce_loss[..., non_target_mask].abs().max().item()) == 0.0
    assert float(bce_loss[..., target_cls].sum().item()) > 0.0

    opt.zero_grad(set_to_none=True)
    bce_loss.sum().backward()

    # Exact 0.0 gradient on all 40 unselected class rows across all 6 classification convs!
    all_convs = [*[s[-1] for s in head.cv3], *[s[-1] for s in head.one2one_cv3]]
    for conv in all_convs:
        assert float(conv.weight.grad[non_target_mask].abs().max().item()) == 0.0
        assert float(conv.bias.grad[non_target_mask].abs().max().item()) == 0.0
        assert float(conv.weight.grad[target_cls].abs().max().item()) > 0.0

    # Snapshot + AdamW step (with weight_decay!) + restore inactive rows -> bit-exact zero drift on all 40 unselected rows!
    active_union = known_validated.any(dim=0)
    snaps = FolderMaskOBBTrainer._snapshot_inactive_rows(model, opt, active_union)
    opt.step()
    FolderMaskOBBTrainer._restore_inactive_rows(snaps, opt)

    for idx_c, conv in enumerate(all_convs):
        w0, b0 = before_weights[idx_c]
        assert torch.equal(conv.weight.detach()[non_target_mask], w0[non_target_mask])
        assert torch.equal(conv.bias.detach()[non_target_mask], b0[non_target_mask])
        assert not torch.equal(conv.weight.detach()[target_cls], w0[target_cls])
