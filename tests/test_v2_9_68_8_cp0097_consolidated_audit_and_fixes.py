"""Regression guards for v2.9.68.8 (cp0097) — Consolidated cp0081-cp0096 Audit, Version Bump & Efficiency/Bug Fixes."""
from __future__ import annotations

import ast
import threading
from pathlib import Path
import numpy as np

from thermoai.inference import (
    InferenceConfig,
    InferenceMode,
    InferencePipeline,
    _convert_rgb_to_grayscale_3ch,
    _is_color_rgb_uint8,
)
from thermoai.obb import OBBDetection
from thermoai.plugins import raw_frame_registration as rfr
from thermoai.training import _get_fast_yaml_loader, _strip_yaml_inline_scalar


def test_hr97_grayscale_fallback_zero_alloc_on_hit_batch_and_warm_reset(monkeypatch) -> None:
    color_img = np.zeros((64, 64, 3), dtype=np.uint8)
    color_img[:, :, 0] = 220
    color_img[:, :, 1] = 40
    color_img[:, :, 2] = 10
    gray_img = np.full((64, 64, 3), 120, dtype=np.uint8)

    assert _is_color_rgb_uint8(color_img) is True
    assert _is_color_rgb_uint8(gray_img) is False

    almost_gray = gray_img.copy()
    almost_gray[17, 19, 0] = 125
    assert _is_color_rgb_uint8(almost_gray) is True

    dummy_det = OBBDetection(
        polygon=((15.0, 15.0), (25.0, 15.0), (25.0, 25.0), (15.0, 25.0)),
        confidence=0.85,
        class_index=1,
    )
    conv_calls = 0
    orig_conv = _convert_rgb_to_grayscale_3ch

    def _counting_conv(arr):
        nonlocal conv_calls
        conv_calls += 1
        return orig_conv(arr)

    monkeypatch.setattr("thermoai.inference._convert_rgb_to_grayscale_3ch", _counting_conv)
    pipe = InferencePipeline(
        detector_fn=lambda img: [],
        config=InferenceConfig(mode=InferenceMode.ORTHOMOSAIC_ONLY, grayscale_fallback=True, force_grayscale=False),
    )

    batch_imgs = [color_img, color_img, color_img, color_img]
    batch_res = [([], None), ([], None), ([], None), ([dummy_det], None)]
    out = pipe._run_grayscale_fallback_for_batch(batch_imgs, batch_res)
    assert conv_calls == 0
    assert pipe._paletted_hits_seen == 1
    assert out == batch_res

    pipe._run_grayscale_fallback_for_batch([color_img], [([], None)])
    assert conv_calls == 0

    src_inf = (Path(__file__).resolve().parents[1] / "thermoai/inference.py").read_text(encoding="utf-8")
    assert src_inf.count("self._paletted_hits_seen = 0") >= 3


def test_hr97_yaml_escaped_quote_fallback_and_inflight_timeout_bound() -> None:
    val, is_complex = _strip_yaml_inline_scalar(r'"C:\Users\QA\Site\"A"')
    assert is_complex is True and val is None
    val_ok, is_complex_ok = _strip_yaml_inline_scalar("'crystalline_silicon'")
    assert is_complex_ok is False and val_ok == "crystalline_silicon"

    assert _get_fast_yaml_loader() == _get_fast_yaml_loader()

    reg = rfr.OrthomosaicRegistrar.__new__(rfr.OrthomosaicRegistrar)
    reg._crop_cache = {}
    reg._crop_cache_lock = threading.Lock()
    stalled_ev = threading.Event()
    key = (0, 0, 64, 64, 1280)
    reg._crop_inflight = {key: stalled_ev}
    stalled_ev.wait = lambda timeout=None: False  # type: ignore[method-assign]
    read_calls = 0

    def _fake_read(x0, y0, w, h, max_dim):
        nonlocal read_calls
        read_calls += 1
        return np.zeros((32, 32, 3), dtype=np.uint8), 1.0, 1.0

    reg._read_raster = _fake_read  # type: ignore[method-assign]
    entry = reg._get_cached_crop_and_features(*key)
    assert read_calls == 1 and entry[0].shape == (32, 32, 3)

    rfr_src = (Path(__file__).resolve().parents[1] / "thermoai/plugins/raw_frame_registration.py").read_text(encoding="utf-8")
    assert 'ortho_lg_cache["entry"] = (device, features1, sx1, sy1)' in rfr_src


def test_hr97_whole_repo_zero_silent_excepts_and_zero_dynamic_exec() -> None:
    root = Path(__file__).resolve().parents[1]
    bad_silent, bad_dyn = [], []
    for py_p in sorted(root.rglob("*.py")):
        rel = py_p.relative_to(root).as_posix()
        tree = ast.parse(py_p.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if not rel.startswith("tests/") and isinstance(node, ast.ExceptHandler):
                if node.type is None or (len(node.body) == 1 and isinstance(node.body[0], ast.Pass)):
                    bad_silent.append((rel, node.lineno))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec", "compile"}:
                bad_dyn.append((rel, node.lineno, node.func.id))
    assert bad_silent == [], f"Unexpected silent/bare excepts: {bad_silent}"
    assert bad_dyn == [], f"Unexpected eval/exec/compile calls: {bad_dyn}"
