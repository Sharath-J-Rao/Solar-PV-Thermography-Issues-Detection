"""Regression guards for v2.9.67.50 (cp0016)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import torch

from thermoai.folder_supervision import FolderMaskedE2ELoss, FolderMaskOBBTrainer, _safe_probiou_fp32
from thermoai.training_live_metrics import write_live_batch_metrics


def test_safe_probiou_fp32_finite_forward_and_backward_on_degenerate_boxes() -> None:
    p = torch.tensor(
        [
            [50.0, 50.0, 0.0, 12.0, 0.4],
            [100.0, 100.0, 900.0, 1e-4, 0.7853982],
            [20.0, 20.0, 10.0, 8.0, 0.3],
        ],
        dtype=torch.float32,
        requires_grad=True,
    )
    t = torch.tensor(
        [
            [50.0, 50.0, 10.0, 12.0, 0.4],
            [100.0, 100.0, 900.0, 10.0, 0.7853982],
            [20.0, 20.0, 10.0, 8.0, 0.3],
        ],
        dtype=torch.float32,
    )
    iou = _safe_probiou_fp32(p, t)
    assert bool(torch.isfinite(iou).all().item())
    (1.0 - iou).sum().backward()
    assert p.grad is not None and bool(torch.isfinite(p.grad).all().item())


def test_cross_epoch_accumulation_preserves_step_active_classes(monkeypatch) -> None:
    import thermoai.folder_supervision as fs_mod

    if fs_mod.OBBTrainer is object:
        return
    monkeypatch.setattr(fs_mod.OBBTrainer, "preprocess_batch", lambda self, batch: batch)
    trainer = object.__new__(FolderMaskOBBTrainer)
    trainer._step_active_classes = None
    trainer._step_epoch = None
    trainer.epoch = 0
    trainer.model = None

    b_ep0 = {
        "known_classes": torch.tensor([[False] * 37 + [True] + [False] * 3], dtype=torch.bool),
        "confirmed_absent_classes": torch.zeros((1, 41), dtype=torch.bool),
        "negative_bce_weight": torch.tensor([1.0], dtype=torch.float32),
    }
    FolderMaskOBBTrainer.preprocess_batch(trainer, b_ep0)
    assert bool(trainer._step_active_classes[37].item()) is True

    trainer.epoch = 1
    b_ep1 = {
        "known_classes": torch.tensor([[False, False, True] + [False] * 38], dtype=torch.bool),
        "confirmed_absent_classes": torch.zeros((1, 41), dtype=torch.bool),
        "negative_bce_weight": torch.tensor([1.0], dtype=torch.float32),
    }
    FolderMaskOBBTrainer.preprocess_batch(trainer, b_ep1)
    assert bool(trainer._step_active_classes[37].item()) is True
    assert bool(trainer._step_active_classes[2].item()) is True


def test_branch_loss_telemetry_and_thermal_aug_override_contracts(tmp_path: Path) -> None:
    class _StubBranchLoss:
        def __init__(self, vals):
            self._vals = torch.tensor(vals, dtype=torch.float32)
        def loss(self, preds, batch):
            total = self._vals.sum()
            return total, self._vals.clone()

    base_model = SimpleNamespace(model=[SimpleNamespace(nc=41)])
    e2e = object.__new__(FolderMaskedE2ELoss)
    e2e.one2many = _StubBranchLoss([1.2, 3.4, 0.1, 0.02])
    e2e.one2one = _StubBranchLoss([0.8, 2.1, 0.05, 0.01])
    e2e.o2m = 0.75
    e2e.o2o = 0.25
    e2e._base_model_ref = lambda: base_model
    e2e._o2m_nonfinite_count = 0
    e2e._o2o_nonfinite_count = 0

    _, items = e2e({"one2many": None, "one2one": None}, {})
    assert torch.allclose(items, torch.tensor([0.8, 2.1, 0.05, 0.01]))
    bt = base_model._last_branch_loss_telemetry
    assert len(bt["one2many"]) == 4 and all(abs(a - b) < 1e-6 for a, b in zip(bt["one2many"], [1.2, 3.4, 0.1, 0.02]))
    assert len(bt["one2one"]) == 4 and all(abs(a - b) < 1e-6 for a, b in zip(bt["one2one"], [0.8, 2.1, 0.05, 0.01]))

    trainer = SimpleNamespace(
        save_dir=tmp_path,
        epoch=0,
        epochs=60,
        nb=590,
        model=base_model,
        tloss=torch.tensor([0.8, 2.1, 0.05, 0.01]),
        lr={"lr/pg0": 0.0005},
    )
    snap = write_live_batch_metrics(trainer, batch_override=1, batches_override=590)
    assert snap is not None and snap["branch_losses"]["o2m_weight"] == 0.75

    root = Path(__file__).resolve().parents[1]
    tjr_src = (root / "thermoai/training_job_runner.py").read_text(encoding="utf-8")
    html_src = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert 'over["hsv_s"] = 0.0' in tjr_src
    assert "incomplete_label_warmup_epochs:" in html_src
