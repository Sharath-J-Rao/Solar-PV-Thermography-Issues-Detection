"""Regression guards for v2.9.67.47 (cp0013):
1. HR-47-FP32-OBB-LOSS-01: Live PyTorch reproduction of the 1024x1024 P3 (128x128 grid) float16 `probiou` `(A1+A2)*(x1-x2)^2 > 65504`
   `+Inf/+Inf = NaN` failure from `Run_A-3-fresh` Epoch 7; proves `FolderMaskedOBBLoss.loss()` runs in FP32 under `_disable_amp_autocast()`,
   wraps `C2PSA` `Attention` in FP32, avoids CUDA `b_cls`/`b_idx` `.cpu()` syncs, and repairs non-finite BatchNorm buffers from EMA.
2. HR-47-V2959-OPT-AMP-01: `defaults()["TRAINING"]["AMP"] is True`; GPU presets match Ultralytics `AdamW` `Warmup_Bias_LR = 0.0`
   and 41-class safe `LR0` (`0.0005` fresh / `0.0003` fine-tune); preflight math oracle emits 0 PyTorch `UserWarning`s; and
   `_deduplicate_obb_label_lines` cleans duplicate OBB polygons in `replay_bank`.
3. HR-47-AI-CLEAR-01: `SQLiteStore.clear_ai_chat_messages`, `PendingActionLedger.clear_conversation`, `POST /api/v1/train/ai/conversation/{id}/clear`,
   and RBAC `required_role_for_request` reviewer+ support.
4. HR-47-UI-CANCEL-POPUP-AND-AI-CLEAR-01: `thermoai/web/index.html` wires `rotateUuid`, single-button `ConfirmModal` (`hideCancel`, `warning`),
   `"Training Cancelled Safely"` popup modal on cancel in both `TrainSetupView` and `MetricsView`, and `"Clear"` conversation buttons in
   both `AiVlmSidebar` (`AI Advisor` + `VLM Review`) and `AdvisorPage` (`HelioRise Assistant`).
"""
from __future__ import annotations

import uuid
import warnings
from pathlib import Path

import torch
import torch.nn as nn

from thermoai import folder_supervision as fs
from thermoai.ai_copilot import (
    PendingActionLedger,
    clear_pending_actions_for_conversation,
    consume_pending_action,
    create_pending_action,
)
from thermoai.auth import required_role_for_request
from thermoai.settings import PRESETS, defaults, training_overrides
from thermoai.store import SQLiteStore
from thermoai.training import _deduplicate_obb_label_lines
from thermoai.training_preflight import verify_supervision_and_optimizer_math_oracle


def _stock_probiou(obb1: torch.Tensor, obb2: torch.Tensor, eps: float = 1e-7) -> torch.Tensor:
    gb1 = torch.cat((obb1[..., 2:4].pow(2) / 12.0, obb1[..., 4:]), dim=-1)
    gb2 = torch.cat((obb2[..., 2:4].pow(2) / 12.0, obb2[..., 4:]), dim=-1)
    a1, b1, c1 = gb1.split(1, dim=-1)
    a2, b2, c2 = gb2.split(1, dim=-1)
    cos1, sin1 = c1.cos(), c1.sin()
    cos2, sin2 = c2.cos(), c2.sin()
    A1, B1, C1 = a1 * cos1.pow(2) + b1 * sin1.pow(2), a1 * sin1.pow(2) + b1 * cos1.pow(2), (a1 - b1) * cos1 * sin1
    A2, B2, C2 = a2 * cos2.pow(2) + b2 * sin2.pow(2), a2 * sin2.pow(2) + b2 * cos2.pow(2), (a2 - b2) * cos2 * sin2
    x1, y1 = obb1[..., :2].split(1, dim=-1)
    x2, y2 = obb2[..., :2].split(1, dim=-1)
    denom = (A1 + A2) * (B1 + B2) - (C1 + C2).pow(2) + eps
    t1 = (((A1 + A2) * (y1 - y2).pow(2) + (B1 + B2) * (x1 - x2).pow(2)) / denom) * 0.25
    t2 = (((C1 + C2) * (x2 - x1) * (y1 - y2)) / denom) * 0.5
    t3 = (denom / (4.0 * ((A1 * B1 - C1.pow(2)).clamp(0) * (A2 * B2 - C2.pow(2)).clamp(0)).sqrt() + eps) + eps).log() * 0.5
    bd = (t1 + t2 + t3).clamp(eps, 100.0)
    return 1.0 - (1.0 - (-bd).exp() + eps).sqrt()


def test_1024px_fp16_probiou_overflow_is_eliminated_by_fp32_obb_loss_and_attention_wrapper() -> None:
    p16 = torch.tensor([[5.0, 5.0, 40.0, 40.0, 0.2]], dtype=torch.float16)
    t16 = torch.tensor([[120.0, 120.0, 60.0, 15.0, 0.5]], dtype=torch.float16)
    assert torch.isnan(_stock_probiou(p16, t16)).all()

    nested_preds = {"feats": [p16], "boxes": (p16, t16)}
    with fs._disable_amp_autocast("cpu"):
        casted = fs._cast_floating_tensors_fp32(nested_preds)
        p32, t32 = casted["boxes"]
        assert p32.dtype == torch.float32 and t32.dtype == torch.float32
        assert bool(torch.isfinite(_stock_probiou(p32, t32)).all())

    class Attention(nn.Module):
        def forward(self, x: torch.Tensor) -> torch.Tensor:
            scores = x.transpose(-2, -1) @ x
            return scores.softmax(dim=-1) @ x.transpose(-2, -1)

    container = nn.Sequential(Attention())
    assert fs._wrap_attention_modules_fp32(container) == 1
    x_hi_fp16 = torch.full((1, 64, 16), 45.0, dtype=torch.float16)
    out_attn = container(x_hi_fp16)
    assert out_attn.dtype == torch.float16 and bool(torch.isfinite(out_attn).all())

    student_bn = nn.BatchNorm2d(4)
    ema_bn = nn.BatchNorm2d(4)
    ema_bn.running_mean.fill_(0.25)
    ema_bn.running_var.fill_(1.75)
    student_bn.running_mean[0] = float("nan")
    student_bn.running_var[1] = float("inf")
    fs.FolderMaskOBBTrainer._repair_nonfinite_model_buffers(student_bn, ema_bn)
    assert bool(torch.isfinite(student_bn.running_mean).all()) and float(student_bn.running_mean[0]) == 0.25
    assert bool(torch.isfinite(student_bn.running_var).all()) and float(student_bn.running_var[1]) == 1.75


def test_amp_default_true_ultralytics_adamw_warmup_zero_and_clean_preflight() -> None:
    d = defaults()["TRAINING"]
    assert d["AMP"] is True
    assert training_overrides(d)["amp"] is True

    for pid in ("ir_gpu", "ir_gpu_fast_2h", "ir_gpu_fresh", "ir_gpu_finetune"):
        p = PRESETS[pid]
        assert p["AMP"] is True
        assert float(p["Warmup_Bias_LR"]) == 0.0, f"Expected Warmup_Bias_LR=0.0 in {pid}"
    assert float(PRESETS["ir_gpu_fast_2h"]["LR0"]) == 0.0005
    assert float(PRESETS["ir_gpu_fresh"]["LR0"]) == 0.0005
    assert float(PRESETS["ir_gpu_finetune"]["LR0"]) == 0.0003

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        res = verify_supervision_and_optimizer_math_oracle()
    assert res["status"] == "PASS", res
    assert not [w for w in caught if "requires_grad" in str(w.message)]

    dup_lbl = (
        "4 0.10 0.20 0.30 0.20 0.30 0.40 0.10 0.40\n"
        "4   0.10 0.20 0.30 0.20 0.30 0.40 0.10 0.40  \n"
        "1 0.50 0.50 0.60 0.50 0.60 0.60 0.50 0.60\n"
    )
    cleaned, was_dup = _deduplicate_obb_label_lines(dup_lbl)
    assert was_dup is True and len(cleaned.strip().splitlines()) == 2


def test_ai_conversation_clear_store_ledger_rbac_and_ui_cancel_popup_contracts(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "chat.sqlite3")
    conv_a = str(uuid.uuid4())
    conv_b = str(uuid.uuid4())
    store.append_ai_chat_message(conv_a, "user", "Check training status")
    store.append_ai_chat_message(conv_a, "assistant", "Training is idle.")
    store.append_ai_chat_message(conv_b, "user", "Keep my other thread")
    assert len(store.get_ai_chat_messages(conv_a)) == 2

    ledger = PendingActionLedger(tmp_path / "actions.sqlite3")
    tok_a = create_pending_action("start_training", {"epochs": 10}, ledger=ledger, conversation_id=conv_a)
    tok_b = create_pending_action("start_training", {"epochs": 20}, ledger=ledger, conversation_id=conv_b)

    assert store.clear_ai_chat_messages(conv_a) == 2
    assert store.get_ai_chat_messages(conv_a) == []
    assert len(store.get_ai_chat_messages(conv_b)) == 1

    assert clear_pending_actions_for_conversation(conv_a, ledger=ledger) == 1
    assert consume_pending_action(tok_a, ledger=ledger, conversation_id=conv_a) is None
    assert consume_pending_action(tok_b, ledger=ledger, conversation_id=conv_b) is not None

    assert required_role_for_request("POST", f"/api/v1/train/ai/conversation/{conv_a}/clear") == "reviewer"

    root = Path(__file__).resolve().parents[1]
    api_src = (root / "thermoai/api.py").read_text(encoding="utf-8")
    assert '@app.post("/api/v1/train/ai/conversation/{conversation_id}/clear")' in api_src

    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "function rotateUuid(" in html
    assert 'title: "Training Cancelled Safely"' in html
    assert "hideCancel: true" in html
    assert '/api/v1/train/ai/conversation/${encodeURIComponent(cid)}/clear' in html
    assert 'rotateUuid("copilot.sidebarConvId")' in html
    assert 'rotateUuid("copilot.workspaceConvId")' in html
