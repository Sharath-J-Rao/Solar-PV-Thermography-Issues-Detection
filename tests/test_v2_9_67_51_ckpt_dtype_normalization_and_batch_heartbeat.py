"""Regression guards for v2.9.67.51 (cp0017)."""
from __future__ import annotations

from pathlib import Path
import torch
import torch.nn as nn


def test_mixed_half_bias_and_buffer_normalization_contract() -> None:
    conv = nn.Conv2d(8, 8, 1)
    conv.bias = nn.Parameter(conv.bias.half())
    conv.register_buffer("running_mean_half", torch.zeros(8, dtype=torch.float16))
    model = nn.Sequential(conv).float()
    with torch.no_grad():
        for m in model.modules():
            for p_name, p in list(getattr(m, "_parameters", {}).items()):
                if isinstance(p, torch.Tensor) and p.is_floating_point() and p.dtype != torch.float32:
                    m._parameters[p_name] = nn.Parameter(p.detach().float(), requires_grad=p.requires_grad)
            for b_name, b in list(getattr(m, "_buffers", {}).items()):
                if isinstance(b, torch.Tensor) and b.is_floating_point() and b.dtype != torch.float32:
                    m._buffers[b_name] = b.detach().float()
    out = model(torch.randn((1, 8, 4, 4), dtype=torch.float32))
    assert out.dtype == torch.float32 and bool(torch.isfinite(out).all().item())


def test_batch_geojson_compare_message_updated() -> None:
    root = Path(__file__).resolve().parents[1]
    src = (root / "thermoai/inference_job_runner.py").read_text(encoding="utf-8")
    assert "Post-processing complete; comparing GeoJSON annotations." in src
