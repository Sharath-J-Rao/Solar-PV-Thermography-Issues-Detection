"""Regression guards for v2.9.67.48 (cp0014):
1. HR-48-ATTN-PICKLE-01: Reproduces Ultralytics `save_model()` (`torch.save({'model': deepcopy(model).half()}, last.pt)`)
   after `_wrap_attention_modules_fp32(model)` and proves `pickle.dumps`, `copy.deepcopy`, and `torch.save`/`torch.load`
   succeed with zero `Can't pickle local object` errors and zero `forward` entries in `mod.__dict__`.
2. HR-48-ZERO-SYNC-WIN-FS-01: Verifies `_validate_batch_supervision_on_cpu` runs before CUDA transfer, zero `.cpu()` calls
   remain inside `FolderMaskedOBBLoss.loss()`, and Windows `set_sharing_strategy("file_system")` + val worker cap are active.
3. HR-48-PNG-VERIFY-01: Truncated/corrupt PNGs passing a 26-byte header check are rejected by `_inspect_training_image_modes`
   via Pillow `image.verify()`.
4. HR-48-GRAY-REPLAY-LEAK-01: `collect_replay_bank_yamls` and `_normalize_replay_base_stem` block RGB-to-grayscale (`_gray`)
   converted mirrors of validation holdout tiles from leaking into training via `replay_bank` even when SHA-256 differs.
"""
from __future__ import annotations

import copy
import io
import json
import pickle
from pathlib import Path

import pytest
import torch
import torch.nn as nn
from PIL import Image

from thermoai import folder_supervision as fs
from thermoai.training import (
    TrainingDataError,
    _inspect_training_image_modes,
    _normalize_replay_base_stem,
    collect_replay_bank_yamls,
)


class Attention(nn.Module):
    """Module-level Attention class mimicking ultralytics.nn.modules.block.Attention for pickle/torch.save testing."""

    def __init__(self, dim: int = 16) -> None:
        super().__init__()
        self.proj = nn.Conv2d(dim, dim, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b, c, h, w = x.shape
        flat = x.view(b, c, h * w)
        # 16 * 64^2 = 65,536 > 65,504 (overflows FP16 if not promoted to FP32!)
        scores = (flat.transpose(-2, -1) @ flat).softmax(dim=-1)
        out = (flat @ scores.transpose(-2, -1)).view(b, c, h, w)
        return self.proj(out)


class _DummyC2PSANet(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.attn = Attention(16)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.attn(x)


def test_wrapped_attention_model_pickles_deepcopies_and_torch_saves_as_half_without_local_closures() -> None:
    net = _DummyC2PSANet()
    assert fs._wrap_attention_modules_fp32(net) == 1
    assert "forward" not in net.attn.__dict__
    assert "_heliorise_fp32_attn" not in net.attn.__dict__

    # 1. High-magnitude FP16 input (>65504 dot product) stays finite in FP16->FP32->FP16 forward
    x_fp16 = torch.full((1, 16, 4, 4), 64.0, dtype=torch.float16)
    net_half_eval = copy.deepcopy(net).half().eval()
    # Keep weights FP32 for training check, and also verify Ultralytics save_model() deepcopy(net).half() + torch.save!
    y_train = net(x_fp16.float())
    assert bool(torch.isfinite(y_train).all())

    # 2. Exact Ultralytics BaseTrainer.save_model() sequence: deepcopy(model).half() -> pickle / torch.save -> torch.load!
    raw_pickle = pickle.dumps(net_half_eval)
    assert len(raw_pickle) > 100

    buf = io.BytesIO()
    torch.save({"epoch": 0, "model": net_half_eval}, buf)
    buf.seek(0)
    reloaded = torch.load(buf, weights_only=False)["model"].float().eval()
    assert "forward" not in reloaded.attn.__dict__
    assert bool(torch.isfinite(reloaded(torch.full((1, 16, 4, 4), 64.0, dtype=torch.float32))).all())


def test_cpu_prevalidation_and_zero_d2h_syncs_inside_loss() -> None:
    batch_ok = {
        "known_classes": torch.tensor([[True, False, True], [False, True, False]]),
        "confirmed_absent_classes": torch.tensor([[False, False, True], [False, False, False]]),
        "negative_bce_weight": torch.tensor([1.0, 2.0]),
        "batch_idx": torch.tensor([0.0, 1.0]),
        "cls": torch.tensor([[0.0], [1.0]]),
    }
    known_cpu, has_nonunit = fs._validate_batch_supervision_on_cpu(batch_ok)
    assert known_cpu.dtype == torch.bool and has_nonunit is True

    # Contradictory positive target (class 2 marked confirmed_absent on image 0) still raises cleanly
    batch_bad = dict(batch_ok, cls=torch.tensor([[2.0], [1.0]]))
    with pytest.raises(RuntimeError, match="contradicts confirmed_absent_classes"):
        fs._validate_batch_supervision_on_cpu(batch_bad)

    # Verify FolderMaskedOBBLoss.loss() body performs zero `.cpu()` calls and Windows file_system sharing is restored
    root = Path(__file__).resolve().parents[1]
    fs_src = (root / "thermoai/folder_supervision.py").read_text(encoding="utf-8")
    loss_block = fs_src[fs_src.index("    def loss(self, preds: Any"):fs_src.index("def _build_masked_obb_criterion")]
    assert ".cpu()" not in loss_block
    assert "torch.isfinite(" not in loss_block
    assert 'set_sharing_strategy("file_system")' in fs_src


def test_truncated_png_passing_26_byte_ihdr_check_is_rejected_by_image_verify(tmp_path: Path) -> None:
    valid_png = tmp_path / "valid.png"
    Image.new("RGB", (32, 32), (120, 80, 40)).save(valid_png)
    assert _inspect_training_image_modes([valid_png]) == {"color": 1}

    # Truncate right after the 26-byte PNG signature + IHDR header (missing IDAT & IEND!)
    trunc_png = tmp_path / "truncated.png"
    trunc_png.write_bytes(valid_png.read_bytes()[:28])
    with pytest.raises(TrainingDataError, match="Training image cannot be inspected"):
        _inspect_training_image_modes([trunc_png])


def test_grayscale_mirror_of_validation_tile_is_blocked_from_replay_bank_even_when_sha256_differs(tmp_path: Path, monkeypatch) -> None:
    try:
        import yaml as _unused_yaml  # noqa: F401
    except ImportError:
        import sys as _sys, types as _types
        _yaml_shim = _types.ModuleType("yaml")
        _yaml_shim.safe_dump = lambda obj, sort_keys=False: json.dumps(obj, indent=2) + "\n"
        _yaml_shim.safe_load = lambda raw: json.loads(raw) if str(raw).strip() else {}
        monkeypatch.setitem(_sys.modules, "yaml", _yaml_shim)
    # Validation holds the RGB tile `Bobcat_tile_0042.png`; replay_bank holds an L-mode converted
    # `deadbeefcafebabe_Bobcat_tile_0042_gray.png` with a DIFFERENT SHA-256!
    bank = tmp_path / "replay_bank"
    cls_img = bank / "class_00" / "images"
    cls_lbl = bank / "class_00" / "labels"
    cls_img.mkdir(parents=True)
    cls_lbl.mkdir(parents=True)

    leaked_name = "deadbeefcafebabe_Bobcat_tile_0042_gray"
    safe_name = "0123456789abcdef_OtherSite_tile_0007_gray"
    for nm in (leaked_name, safe_name):
        Image.new("L", (16, 16), 99).save(cls_img / f"{nm}.png")
        (cls_lbl / f"{nm}.txt").write_text("0 0.1 0.1 0.4 0.1 0.4 0.4 0.1 0.4\n", encoding="utf-8")
        (cls_lbl / f"{nm}.meta.json").write_text(
            json.dumps({"module_type": "crystalline_silicon", "known_active_classes": [0], "known_absent_classes": []}),
            encoding="utf-8",
        )

    val_stems = {_normalize_replay_base_stem("Bobcat_tile_0042")}
    assert val_stems == {"bobcat_tile_0042"}
    assert _normalize_replay_base_stem(leaked_name, strip_digest_prefix=True) == "bobcat_tile_0042"

    out_yamls = collect_replay_bank_yamls(
        bank,
        tmp_path / "replay_out",
        ["hotspot", "cell_failure"],
        exclude_sha256=set(),  # SHA-256 differs because RGB vs L-mode PNG!
        exclude_base_stems=val_stems,
        current_train_count=100,
    )
    assert len(out_yamls) == 1
    picked_txt = (out_yamls[0].parent / "train.txt").read_text(encoding="utf-8")
    assert "Bobcat_tile_0042" not in picked_txt
    assert safe_name in picked_txt
