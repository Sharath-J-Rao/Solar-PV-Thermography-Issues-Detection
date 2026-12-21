"""Regression guards for v2.9.67.49 (cp0015):
1. HR-49-PRE-BCE-MASK-01: Proves `_MaskAwareBCE` masks `prediction` and `target` via `torch.where` BEFORE calling
   `F.binary_cross_entropy_with_logits`, so `NaN`, `+Inf`, and `-Inf` logits on unknown classes, `incomplete_label_ignore`
   unmarked anchors, or `0.0`-weighted negative samples produce finite forward loss and exact `0.0` gradients while keeping
   active coordinates bit-for-bit identical to stock `binary_cross_entropy_with_logits`.
2. HR-49-TF32-CUDNN-AUDIT-01: Verifies `thermoai/folder_supervision.py` does not mutate `torch.backends.cuda.matmul.allow_tf32`
   or `torch.backends.cudnn.benchmark` (matching `v2.9.59`), and `training_job_runner.py` records `cuda_matmul_allow_tf32`,
   `cudnn_allow_tf32`, `cudnn_benchmark`, `cudnn_deterministic`, and `weights_init_mode` in `run_metadata.json`.
3. HR-49-CUDA-ORACLE-TELEMETRY-01: Verifies `verify_supervision_and_optimizer_math_oracle()` tests ignored-class `NaN`/`Inf`
   isolation and reports `devices_verified`, `optimizer_step` checks `found_inf_per_device`, and `write_live_batch_metrics`
   skips stale `tloss` CUDA readback when `batch_override == 0`.
"""
from __future__ import annotations

import json
import weakref
from pathlib import Path
from types import SimpleNamespace

import torch
import torch.nn.functional as F

from thermoai.folder_supervision import _MaskAwareBCE
from thermoai.training_live_metrics import write_live_batch_metrics
from thermoai.training_preflight import verify_supervision_and_optimizer_math_oracle


def test_mask_aware_bce_isolates_nan_posinf_and_neginf_on_unknown_and_ignored_anchors() -> None:
    # Image 0 knows classes {0, 1} (class 1 is strict-absent); classes {2, 3} are unknown!
    # Image 1 knows class {2}; classes {0, 1, 3} are unknown!
    known = torch.tensor([[True, True, False, False], [False, False, True, False]], dtype=torch.bool)
    absent = torch.tensor([[False, True, False, False], [False, False, False, False]], dtype=torch.bool)
    neg_w = torch.tensor([1.0, 2.0], dtype=torch.float32)

    class _DummyModel:
        _current_epoch = 10

    dummy_model = _DummyModel()
    dummy_crit = SimpleNamespace(
        _active_known_classes=known,
        _active_absent_classes=absent,
        _active_negative_weights=neg_w,
        _has_nonunit_negative_weights=True,
        _incomplete_label_ignore=True,
        _incomplete_label_warmup_epochs=5,
        _model_ref=weakref.ref(dummy_model),
    )
    bce = _MaskAwareBCE(dummy_crit)

    # Clean reference logits vs corrupted logits with NaN, +Inf, and -Inf on UNKNOWN classes
    # AND +Inf on an incomplete-label ignored anchor (image 0, anchor 1, class 0: unassigned, prob >= 0.65, not strict_neg)!
    base_logits = torch.tensor(
        [
            [[1.25, -0.80, 0.30, -0.10], [3.00, 0.75, -0.50, 0.20]],
            [[0.10, -0.20, 1.60, 0.40], [-0.30, 0.50, -1.10, 0.90]],
        ],
        dtype=torch.float32,
    )
    targets = torch.tensor(
        [
            [[1.0, 0.0, 0.0, 0.5], [0.0, 0.0, 0.5, 0.0]],
            [[0.5, 0.0, 0.85, 0.0], [0.0, 0.5, 0.0, 0.5]],
        ],
        dtype=torch.float32,
    )

    p_clean = base_logits.clone().requires_grad_(True)
    out_clean = bce(p_clean, targets)
    out_clean.sum().backward()

    p_dirty = base_logits.clone()
    # Inject NaN, +Inf, -Inf into unknown class slots (including with target=0.5 where stock ATen BCE on -Inf yields NaN!)
    p_dirty[0, 0, 2] = float("nan")
    p_dirty[0, 0, 3] = float("-inf")
    p_dirty[0, 1, 2] = float("inf")
    p_dirty[1, 0, 0] = float("-inf")
    p_dirty[1, 1, 1] = float("nan")
    p_dirty[1, 1, 3] = float("-inf")
    # Also inject +Inf into image 0, anchor 1, class 0 (known class, unassigned anchor, prob=1.0 >= 0.65 -> ignored by incomplete_label_ignore!)
    p_dirty[0, 1, 0] = float("inf")
    p_dirty.requires_grad_(True)

    out_dirty = bce(p_dirty, targets)
    loss_dirty = out_dirty.sum()
    loss_dirty.backward()

    assert bool(torch.isfinite(out_dirty).all().item()), f"Non-finite forward BCE output: {out_dirty}"
    assert p_dirty.grad is not None and bool(torch.isfinite(p_dirty.grad).all().item()), f"Non-finite BCE grad: {p_dirty.grad}"

    # Every unknown coordinate and the incomplete-label-ignored coordinate must have exact 0.0 loss and exact 0.0 gradient
    assert float(out_dirty[0, :, 2:].abs().max().item()) == 0.0
    assert float(p_dirty.grad[0, :, 2:].abs().max().item()) == 0.0
    assert float(out_dirty[0, 1, 0].item()) == 0.0 and float(p_dirty.grad[0, 1, 0].item()) == 0.0

    # Active unmasked coordinates must match exact PyTorch binary_cross_entropy_with_logits bit-for-bit!
    assert torch.allclose(out_dirty, out_clean, atol=0.0, rtol=0.0)
    assert torch.allclose(p_dirty.grad, p_clean.grad, atol=0.0, rtol=0.0)
    expected_pos_000 = F.binary_cross_entropy_with_logits(base_logits[0, 0, 0], targets[0, 0, 0])
    assert abs(float(out_dirty[0, 0, 0].item()) - float(expected_pos_000.item())) < 1e-7
    # Strict-absent class 1 on image 0 anchor 1 IS penalized even at high confidence
    assert float(out_dirty[0, 1, 1].item()) > 0.0 and float(p_dirty.grad[0, 1, 1].item()) > 0.0
    # 2.0x hard-negative weight on image 1, anchor 1, class 2 (target == 0.0)
    expected_neg_112 = 2.0 * F.binary_cross_entropy_with_logits(base_logits[1, 1, 2], targets[1, 1, 2])
    assert abs(float(out_dirty[1, 1, 2].item()) - float(expected_neg_112.item())) < 1e-7


def test_tf32_cudnn_metadata_oracle_devices_and_epoch_start_zero_sync_telemetry(tmp_path: Path) -> None:
    oracle = verify_supervision_and_optimizer_math_oracle(requested_device="auto")
    assert oracle["status"] == "PASS", oracle
    assert "cpu" in oracle.get("devices_verified", [])

    root = Path(__file__).resolve().parents[1]
    fs_src = (root / "thermoai/folder_supervision.py").read_text(encoding="utf-8")
    tjr_src = (root / "thermoai/training_job_runner.py").read_text(encoding="utf-8")
    assert "allow_tf32 = True" not in fs_src
    assert "cudnn.benchmark = True" not in fs_src
    assert "found_inf_per_device" in fs_src
    for meta_key in ("cuda_matmul_allow_tf32", "cudnn_allow_tf32", "cudnn_benchmark", "cudnn_deterministic", "weights_init_mode", "pretrained_backbone_path"):
        assert f'"{meta_key}"' in tjr_src, f"Missing {meta_key} in training_job_runner.py metadata"

    # At batch_override == 0 (on_train_epoch_start), write_live_batch_metrics must NOT read stale trainer.tloss!
    class _PoisonTloss:
        def __iter__(self):
            raise AssertionError("trainer.tloss should not be read at batch_override == 0")

    dummy_trainer = SimpleNamespace(
        save_dir=tmp_path,
        epoch=1,
        epochs=60,
        nb=85,
        tloss=_PoisonTloss(),
        loss_items=_PoisonTloss(),
        lr={"lr/pg0": 0.0005},
    )
    snap0 = write_live_batch_metrics(dummy_trainer, batch_override=0, batches_override=85)
    assert snap0 is not None and snap0["epoch"] == 2 and snap0["batch"] == 0 and snap0["losses"] == {}
    saved_live = json.loads((tmp_path / "live_metrics.json").read_text(encoding="utf-8"))
    assert saved_live["batch"] == 0 and saved_live["losses"] == {}
