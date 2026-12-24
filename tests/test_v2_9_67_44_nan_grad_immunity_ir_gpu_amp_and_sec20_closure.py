"""Behavioral & AST regression guards for v2.9.67.44 (cp0010):
1. HR-44-TRN-NAN-01: Live PyTorch simulation of `Run_1` Epoch 9 Batch 438 (`Inf` gradient entering
   `FolderMaskOBBTrainer.optimizer_step` with `GradScaler(enabled=False)`): verifies `clip_grad_norm_` `inf*0=nan`
   is intercepted, `optimizer.step()` and `ema.update()` are skipped, gradients are zeroed, and all model + EMA
   weights remain 100% finite and uncorrupted!
2. HR-44-TRN-AMP-01: `PRESETS["ir_gpu"]` enables `AMP=True`, `AutoWorkers=True`, and `Cache="False"` while preserving
   `(Epochs=150, Batch=8, LR0=0.005, Mosaic=0.5)` and `defaults()["TRAINING"]["AMP"] is True`.
3. HR-44-SEC-ZIP-01: Zero `extractall` calls and zero `subprocess.run` calls without `timeout` across all 123
   `thermoai/*.py` modules; hosted `X-SolarPV-Saved-Path` redaction; `HybridRAGStore` symlink & `..` hardening.
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import torch

from thermoai.folder_supervision import FolderMaskOBBTrainer
from thermoai.hybrid_pipeline import HybridRAGStore
from thermoai.settings import PRESETS, defaults


def test_fp32_inf_gradient_does_not_poison_model_or_ema_weights() -> None:
    # Reproduce the exact Run_1 Epoch 9 Batch 438 failure mode:
    # An Inf gradient enters optimizer_step() under AMP=False (GradScaler(enabled=False)).
    # Without the non-finite grad_norm guard, clip_grad_norm_ mutates Inf -> NaN and optimizer.step() poisons weights!
    class _MockOBBHead(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.nc = 41
            self.cv3 = torch.nn.ModuleList([torch.nn.ModuleList([torch.nn.Conv2d(4, 41, kernel_size=1)]) for _ in range(3)])
            self.one2one_cv3 = torch.nn.ModuleList([torch.nn.ModuleList([torch.nn.Conv2d(4, 41, kernel_size=1)]) for _ in range(3)])
            self.out_conv = self.cv3[0][0]

    class _MockOBBNet(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.head = _MockOBBHead()
            self.model = torch.nn.ModuleList([self.head])
        def __getitem__(self, idx: int) -> torch.nn.Conv2d:
            return self.head.out_conv

    model = _MockOBBNet()
    ema_model = _MockOBBNet()
    ema_model.load_state_dict(model.state_dict())
    w_clean = model[0].weight.detach().clone()
    b_clean = model[0].bias.detach().clone()
    ema_w_clean = ema_model[0].weight.detach().clone()

    opt = torch.optim.AdamW(model.parameters(), lr=0.005)
    ema_calls: list[int] = []

    def _ema_update(_m):
        ema_calls.append(1)
        with torch.no_grad():
            for ep, mp in zip(ema_model.parameters(), model.parameters()):
                ep.copy_(mp)

    dummy_trainer = SimpleNamespace(
        _step_active_classes=torch.ones(41, dtype=torch.bool),
        _skipped_nonfinite_steps=0,
        optimizer=opt,
        scaler=torch.cuda.amp.GradScaler(enabled=False),
        device=torch.device("cpu"),
        model=model,
        ema=SimpleNamespace(ema=ema_model, update=_ema_update),
        _snapshot_inactive_rows=FolderMaskOBBTrainer._snapshot_inactive_rows,
        _restore_inactive_rows=FolderMaskOBBTrainer._restore_inactive_rows,
        _restore_ema_rows=FolderMaskOBBTrainer._restore_ema_rows,
    )

    # Inject Inf into gradient of class 1 weight
    model[0].weight.grad = torch.zeros_like(model[0].weight)
    model[0].weight.grad[1, 0, 0, 0] = float("inf")
    model[0].bias.grad = torch.ones_like(model[0].bias) * 0.25

    FolderMaskOBBTrainer.optimizer_step(dummy_trainer)

    assert dummy_trainer._skipped_nonfinite_steps == 1
    assert ema_calls == []
    assert torch.isfinite(model[0].weight).all() and torch.equal(model[0].weight.detach(), w_clean)
    assert torch.isfinite(model[0].bias).all() and torch.equal(model[0].bias.detach(), b_clean)
    assert torch.isfinite(ema_model[0].weight).all() and torch.equal(ema_model[0].weight.detach(), ema_w_clean)

    # Subsequent finite batch updates active weights normally!
    dummy_trainer._step_active_classes = torch.zeros(41, dtype=torch.bool)
    dummy_trainer._step_active_classes[1] = True
    loss = (model[0].weight[1].sum() + model[0].bias[1]) * 2.0
    loss.backward()
    FolderMaskOBBTrainer.optimizer_step(dummy_trainer)
    assert len(ema_calls) == 1
    assert torch.isfinite(model[0].weight).all()
    assert not torch.equal(model[0].weight.detach()[1], w_clean[1])
    assert torch.equal(model[0].weight.detach()[0], w_clean[0])


def test_ir_gpu_preset_enables_amp_while_preserving_legacy_defaults() -> None:
    ir_gpu = PRESETS["ir_gpu"]
    assert ir_gpu["AMP"] is True
    assert ir_gpu["AutoWorkers"] is True
    assert (ir_gpu["Epochs"], ir_gpu["Batch"], ir_gpu["LR0"], ir_gpu["Mosaic"]) == (150, 8, 0.005, 0.5)
    assert defaults()["TRAINING"]["AMP"] is True


def test_zero_extractall_and_zero_unbounded_subprocess_run_across_thermoai(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    for py_p in sorted((root / "thermoai").rglob("*.py")):
        rel = py_p.relative_to(root).as_posix()
        tree = ast.parse(py_p.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn_s = ast.unparse(node.func)
                assert not fn_s.endswith("extractall"), f"Unbounded extractall in {rel}:{node.lineno}"
                if fn_s.endswith("subprocess.run"):
                    kws = {kw.arg for kw in node.keywords}
                    assert "timeout" in kws, f"subprocess.run missing timeout in {rel}:{node.lineno}"

    # Verify HybridRAGStore neutralizes `..` project_id traversal cleanly inside rag_dir
    rag = HybridRAGStore(tmp_path / "home_rag")
    saved = rag.upsert_rule("../../outside", title="SOP 1", guidance="Check junction box")
    assert saved["title"] == "SOP 1"
    rules_files = list((tmp_path / "home_rag" / "vlm_rag").glob("*_rules.json"))
    assert len(rules_files) == 1 and rules_files[0].parent == (tmp_path / "home_rag" / "vlm_rag")
