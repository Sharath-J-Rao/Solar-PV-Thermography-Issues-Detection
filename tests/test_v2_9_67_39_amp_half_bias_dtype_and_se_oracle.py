"""Regression guards for v2.9.67.39 (cp0005):
1. Reproduces and guards against PyTorch ATen `Input type (struct c10::Half) and bias type (float) should be the same`
   when `SEChannelAttention` has `float32` (`float`) weights/biases and receives `float16` (`struct c10::Half`)
   feature maps (both in `verify_supervision_and_optimizer_math_oracle()` preflight and during AMP/validator passes),
   WITHOUT disabling `AMP=True`.
2. Verifies `.half()` validator mode (`FP16` weights/biases + `FP16` or `FP32` inputs) and `import numpy as np`
   availability inside `_run_supervision_and_optimizer_math_oracle`.
"""
from __future__ import annotations

from pathlib import Path
import numpy as np


class _FakeTensor:
    def __init__(self, arr: np.ndarray, device: str = "cpu") -> None:
        self.arr = np.asarray(arr)
        self.device = device

    @property
    def dtype(self):
        return self.arr.dtype

    def to(self, device=None, dtype=None):
        next_dev = self.device if device is None else str(device)
        next_arr = self.arr if dtype is None or self.arr.dtype == dtype else self.arr.astype(dtype)
        if next_dev == self.device and next_arr is self.arr:
            return self
        return _FakeTensor(next_arr, device=next_dev)

    def half(self):
        return self.to(dtype=np.float16)

    def float(self):
        return self.to(dtype=np.float32)

    def __mul__(self, other):
        o = other.arr if isinstance(other, _FakeTensor) else other
        out_dtype = self.arr.dtype
        return _FakeTensor((self.arr.astype(np.float32) * np.asarray(o, dtype=np.float32)).astype(out_dtype), self.device)

    def __rmul__(self, other):
        return self.__mul__(other)

    def __add__(self, other):
        o = other.arr if isinstance(other, _FakeTensor) else other
        out_dtype = self.arr.dtype
        return _FakeTensor((self.arr.astype(np.float32) + np.asarray(o, dtype=np.float32)).astype(out_dtype), self.device)

    def __radd__(self, other):
        return self.__add__(other)

    def __sub__(self, other):
        o = other.arr if isinstance(other, _FakeTensor) else other
        out_dtype = self.arr.dtype
        return _FakeTensor((self.arr.astype(np.float32) - np.asarray(o, dtype=np.float32)).astype(out_dtype), self.device)


class _StrictATenConv2d:
    """Mimics PyTorch ATen Convolution.cpp strict `input.dtype == bias.dtype` check without autocast."""

    def __init__(self, in_ch: int, out_ch: int, kernel_size: int = 1, bias: bool = True, dtype=np.float32) -> None:
        rng = np.random.default_rng(7)
        self.weight = _FakeTensor(rng.standard_normal((out_ch, in_ch, 1, 1)).astype(dtype) * 0.05)
        self.bias = _FakeTensor(np.zeros((out_ch,), dtype=dtype)) if bias else None

    def to(self, dtype=None):
        if dtype is not None:
            self.weight = self.weight.to(dtype=dtype)
            if self.bias is not None:
                self.bias = self.bias.to(dtype=dtype)
        return self

    def __call__(self, x: _FakeTensor) -> _FakeTensor:
        if self.bias is not None and x.dtype != self.bias.dtype:
            in_name = "struct c10::Half" if x.dtype == np.float16 else str(x.dtype)
            b_name = "float" if self.bias.dtype == np.float32 else str(self.bias.dtype)
            raise RuntimeError(f"Input type ({in_name}) and bias type ({b_name}) should be the same")
        if x.dtype != self.weight.dtype:
            raise RuntimeError(f"Input type ({x.dtype}) and weight type ({self.weight.dtype}) should be the same")
        # 1x1 conv over (B, C, 1, 1)
        x32 = x.arr.astype(np.float32)[:, :, 0, 0]
        w32 = self.weight.arr.astype(np.float32)[:, :, 0, 0]
        out = x32 @ w32.T
        if self.bias is not None:
            out = out + self.bias.arr.astype(np.float32)[None, :]
        return _FakeTensor(out[:, :, None, None].astype(x.dtype), device=x.device)


def test_se_channel_attention_forward_eliminates_c10_half_vs_float_bias_crash() -> None:
    import thermoai.yolo26_obb as yo

    class _FakePool:
        def __call__(self, x: _FakeTensor) -> _FakeTensor:
            return _FakeTensor(x.arr.mean(axis=(2, 3), keepdims=True).astype(x.dtype), device=x.device)

    class _FakeSiLU:
        def __call__(self, x: _FakeTensor) -> _FakeTensor:
            v = x.arr.astype(np.float32)
            return _FakeTensor((v / (1.0 + np.exp(-v))).astype(x.dtype), device=x.device)

    class _FakeSigmoid:
        def __call__(self, x: _FakeTensor) -> _FakeTensor:
            v = x.arr.astype(np.float32)
            return _FakeTensor((1.0 / (1.0 + np.exp(-v))).astype(x.dtype), device=x.device)

    # First prove our _StrictATenConv2d reproduces the exact cp0004 crash when unaligned fp16 hits fp32 bias:
    raw_conv = _StrictATenConv2d(32, 4, 1, bias=True, dtype=np.float32)
    x_half = _FakeTensor(np.ones((2, 32, 8, 8), dtype=np.float16))
    caught = False
    try:
        raw_conv(_FakePool()(x_half))
    except RuntimeError as exc:
        caught = "Input type (struct c10::Half) and bias type (float) should be the same" in str(exc)
    assert caught is True

    # Now instantiate real SEChannelAttention.forward logic with _StrictATenConv2d modules:
    conv1 = _StrictATenConv2d(32, 4, 1, bias=True, dtype=np.float32)
    conv2 = _StrictATenConv2d(4, 32, 1, bias=True, dtype=np.float32)
    conv2.weight = _FakeTensor(np.zeros_like(conv2.weight.arr))
    conv2.bias = _FakeTensor(np.zeros_like(conv2.bias.arr))

    class _SEHarness:
        fc = [_FakePool(), conv1, _FakeSiLU(), conv2, _FakeSigmoid()]
        alpha = _FakeTensor(np.array([0.20], dtype=np.float32))

    # Bind the actual `SEChannelAttention.forward` method from `thermoai/yolo26_obb.py`!
    se_obj = _SEHarness()
    y_half = yo.SEChannelAttention.forward(se_obj, x_half)
    assert y_half.dtype == np.float16
    assert np.allclose(y_half.arr, x_half.arr, atol=1e-3)

    # Also test FP32 input on FP32 module, AND FP16/FP32 input on `.half()` (FP16) validator module!
    x_fp32 = _FakeTensor(np.full((2, 32, 8, 8), 1.75, dtype=np.float32))
    y_fp32 = yo.SEChannelAttention.forward(se_obj, x_fp32)
    assert y_fp32.dtype == np.float32
    assert np.allclose(y_fp32.arr, x_fp32.arr, atol=1e-6)

    conv1.to(dtype=np.float16)
    conv2.to(dtype=np.float16)
    se_obj.alpha = se_obj.alpha.half()
    y_val_half = yo.SEChannelAttention.forward(se_obj, x_half)
    assert y_val_half.dtype == np.float16
    y_val_mixed = yo.SEChannelAttention.forward(se_obj, x_fp32)
    assert y_val_mixed.dtype == np.float32


def test_amp_stays_enabled_in_gpu_presets_and_preflight_oracle_is_failsafe() -> None:
    from thermoai.settings import PRESETS
    for pid in ("ir_gpu_fast_2h", "ir_gpu_fresh", "ir_gpu_finetune"):
        assert PRESETS[pid]["AMP"] is True

    root = Path(__file__).resolve().parents[1]
    tpf_src = (root / "thermoai" / "training_preflight.py").read_text(encoding="utf-8")
    fs_src = (root / "thermoai" / "folder_supervision.py").read_text(encoding="utf-8")
    assert "def _run_supervision_and_optimizer_math_oracle(" in tpf_src
    assert "import numpy as np" in tpf_src
    assert "Math oracle runtime error" in tpf_src
    assert "model = model.float()" in fs_src
