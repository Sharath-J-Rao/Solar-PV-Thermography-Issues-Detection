from __future__ import annotations

import sys
import types
from pathlib import Path

import numpy as np
import pytest

from thermoai.onnx_detector import DetectorError, ONNXDetector


class _FakeSession:
    def __init__(self, provider: str, *, fail: bool = False, offset: float = 0.0):
        if fail:
            raise RuntimeError(f"synthetic {provider} initialization failure")
        self.provider = provider
        self.offset = offset

    def get_providers(self):
        return [self.provider, "CPUExecutionProvider"] if self.provider != "CPUExecutionProvider" else [self.provider]

    def get_inputs(self):
        return [types.SimpleNamespace(name="images", shape=[1, 3, 32, 32], type="tensor(float)")]

    def get_outputs(self):
        return [types.SimpleNamespace(name="predictions")]

    def run(self, _names, _feed):
        return [np.ones((1, 46, 10), dtype=np.float32) + self.offset]


class _FakeOptions:
    def __init__(self):
        self.intra_op_num_threads = 0
        self.execution_mode = None
        self.enable_mem_pattern = True


def _fake_ort(providers, *, fail_provider=None, offsets=None):
    offsets = offsets or {}
    module = types.ModuleType("onnxruntime")
    module.__version__ = "fake"
    module.ExecutionMode = types.SimpleNamespace(ORT_SEQUENTIAL=1)
    module.SessionOptions = _FakeOptions
    module.get_available_providers = lambda: list(providers)

    def make_session(_path, sess_options=None, providers=None):
        provider = providers[0]
        if provider == "DmlExecutionProvider":
            assert sess_options.enable_mem_pattern is False
            assert sess_options.execution_mode == 1
        return _FakeSession(provider, fail=provider == fail_provider, offset=offsets.get(provider, 0.0))

    module.InferenceSession = make_session
    return module


def test_directml_provider_selection_and_session_options(tmp_path, monkeypatch):
    model = tmp_path / "model.onnx"
    model.write_bytes(b"fake-model")
    monkeypatch.setitem(sys.modules, "onnxruntime", _fake_ort(["DmlExecutionProvider", "CPUExecutionProvider"]))

    detector = ONNXDetector(model, execution_provider="DmlExecutionProvider")
    selection = detector.load()

    assert selection.provider == "DmlExecutionProvider"
    assert selection.requested_provider == "DmlExecutionProvider"
    assert selection.session_providers[0] == "DmlExecutionProvider"
    raw = detector.infer_raw(np.zeros((1, 3, 32, 32), dtype=np.float32))
    assert raw.outputs[0].shape == (1, 46, 10)


def test_unavailable_directml_falls_back_to_cpu_with_reason(tmp_path, monkeypatch):
    model = tmp_path / "model.onnx"
    model.write_bytes(b"fake-model")
    monkeypatch.setitem(sys.modules, "onnxruntime", _fake_ort(["CPUExecutionProvider"]))

    selection = ONNXDetector(model, execution_provider="DmlExecutionProvider").load()

    assert selection.provider == "CPUExecutionProvider"
    assert "unavailable" in selection.fallback_reason.lower()


def test_directml_initialization_failure_falls_back_to_cpu(tmp_path, monkeypatch):
    model = tmp_path / "model.onnx"
    model.write_bytes(b"fake-model")
    monkeypatch.setitem(sys.modules, "onnxruntime", _fake_ort(
        ["DmlExecutionProvider", "CPUExecutionProvider"], fail_provider="DmlExecutionProvider"
    ))

    selection = ONNXDetector(model, execution_provider="DmlExecutionProvider").load()

    assert selection.provider == "CPUExecutionProvider"
    assert "initialization failed" in selection.fallback_reason.lower()


def test_provider_parity_reports_matching_and_mismatching_outputs(tmp_path, monkeypatch):
    model = tmp_path / "model.onnx"
    model.write_bytes(b"fake-model")
    batch = np.zeros((1, 3, 32, 32), dtype=np.float32)
    fake = _fake_ort(["CPUExecutionProvider", "CUDAExecutionProvider"], offsets={"CUDAExecutionProvider": 0.0})
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)

    report = ONNXDetector(model, execution_provider="CPUExecutionProvider").validate_provider_parity(
        batch, ["CPUExecutionProvider", "CUDAExecutionProvider"]
    )
    assert report["passed"] is True
    assert [item["status"] for item in report["providers"]] == ["reference", "passed"]

    mismatch = _fake_ort(["CPUExecutionProvider", "CUDAExecutionProvider"], offsets={"CUDAExecutionProvider": 0.1})
    monkeypatch.setitem(sys.modules, "onnxruntime", mismatch)
    report = ONNXDetector(model, execution_provider="CPUExecutionProvider").validate_provider_parity(
        batch, ["CPUExecutionProvider", "CUDAExecutionProvider"], rtol=0.0, atol=1e-5
    )
    assert report["passed"] is False
    assert report["providers"][1]["status"] == "failed"


def test_invalid_provider_is_rejected(tmp_path):
    with pytest.raises(DetectorError, match="Unsupported ONNX execution provider"):
        ONNXDetector(tmp_path / "missing.onnx", execution_provider="FakeExecutionProvider")


def test_provider_parity_does_not_pass_with_a_single_available_provider(tmp_path, monkeypatch):
    model = tmp_path / "model.onnx"
    model.write_bytes(b"fake-model")
    monkeypatch.setitem(sys.modules, "onnxruntime", _fake_ort(["CPUExecutionProvider"]))
    report = ONNXDetector(model, execution_provider="CPUExecutionProvider").validate_provider_parity(
        np.zeros((1, 3, 32, 32), dtype=np.float32), ["CPUExecutionProvider", "DmlExecutionProvider"]
    )
    assert report["passed"] is False
    assert report["comparison_count"] == 0


def test_auto_selection_uses_directml_when_cuda_is_not_installed(tmp_path, monkeypatch):
    model = tmp_path / "model.onnx"
    model.write_bytes(b"fake-model")
    monkeypatch.setitem(sys.modules, "onnxruntime", _fake_ort(["DmlExecutionProvider", "CPUExecutionProvider"]))
    selection = ONNXDetector(model, execution_provider="auto").load()
    assert selection.provider == "DmlExecutionProvider"


def test_auto_selection_falls_back_from_cuda_to_directml_before_cpu(tmp_path, monkeypatch):
    model = tmp_path / "model.onnx"
    model.write_bytes(b"fake-model")
    monkeypatch.setitem(sys.modules, "onnxruntime", _fake_ort(
        ["CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider"],
        fail_provider="CUDAExecutionProvider",
    ))
    selection = ONNXDetector(model, execution_provider="auto").load()
    assert selection.provider == "DmlExecutionProvider"
    assert "CUDAExecutionProvider initialization failed" in selection.fallback_reason


@pytest.mark.parametrize("dtype", [np.uint16, np.float32])
def test_onnx_preprocessing_rejects_unormalized_non_uint8_images(dtype):
    from thermoai.onnx_detector import ONNXRuntimeOBBAdapter, DetectorError
    image = np.full((32, 32, 3), 8000, dtype=dtype)
    with pytest.raises(DetectorError, match="normalized to uint8 RGB"):
        ONNXRuntimeOBBAdapter._letterbox_rgb(image, (32, 32))
