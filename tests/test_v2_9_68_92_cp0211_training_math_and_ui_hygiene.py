"""Regression guards for cp0211: REM-01c pure training_math extraction (M-03/BUG-13a) & REV33-CANVAS-01b UI hygiene."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import numpy as np

from thermoai import training_math


def test_rem01c_training_math_is_torch_free_and_numerically_sound() -> None:
    repo = Path(__file__).resolve().parents[1]
    src = (repo / "thermoai/training_math.py").read_text(encoding="utf-8")
    tree = ast.parse(src, filename="thermoai/training_math.py")
    top_imports = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            top_imports.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            top_imports.add(node.module.split(".")[0])
    assert "torch" not in top_imports and "ultralytics" not in top_imports

    # 1. Identical boxes -> W2^2 == 0, NWD == 1.0, ProbIoU ~ 1.0
    box = np.asarray([[100.0, 120.0, 24.0, 12.0, 0.35]], dtype=np.float64)
    w2, nwd = training_math.compute_obb_nwd_similarity_numpy(box, box)
    piou = training_math.compute_obb_probiou_numpy(box, box)
    assert float(w2[0]) < 1e-12 and abs(float(nwd[0]) - 1.0) < 1e-9
    assert float(piou[0]) > 0.999

    # 2. 90-deg rotated elongated box -> strictly lower similarity & finite
    rot90 = np.asarray([[100.0, 120.0, 24.0, 12.0, 0.35 + np.pi / 2.0]], dtype=np.float64)
    w2_r, nwd_r = training_math.compute_obb_nwd_similarity_numpy(box, rot90)
    piou_r = training_math.compute_obb_probiou_numpy(box, rot90)
    assert 0.0 < float(nwd_r[0]) < 0.95 and 0.0 <= float(piou_r[0]) < 0.90 and np.isfinite(w2_r).all()

    # 3. Extreme edge cases (tiny 1e-6 clamped to 1e-3, huge 1e4) stay strictly finite
    tiny = np.asarray([[0.0, 0.0, 1e-6, 1e-6, 0.0]], dtype=np.float64)
    huge = np.asarray([[500.0, 500.0, 1e4, 1e4, 0.1]], dtype=np.float64)
    assert np.isfinite(training_math.compute_obb_probiou_numpy(tiny, tiny)).all()
    assert np.isfinite(training_math.compute_obb_probiou_numpy(huge, huge)).all()
    assert np.isfinite(training_math.compute_obb_probiou_numpy(tiny, huge)).all()

    # 4. Stride alignment BUG-06 across 1D / 2D / 3D shapes
    class _FakeT:
        def __init__(self, arr: np.ndarray) -> None:
            self._a = arr
            self.shape = arr.shape
            self.ndim = arr.ndim
        def view(self, *s: int) -> "_FakeT":
            return _FakeT(self._a.reshape(*s))
        def unsqueeze(self, d: int) -> "_FakeT":
            return _FakeT(np.expand_dims(self._a, axis=d))
        def expand(self, *s: int) -> "_FakeT":
            return _FakeT(np.broadcast_to(self._a, s))

    fg = _FakeT(np.zeros((4, 16)))
    for sh in ((16,), (4, 16), (16, 1), (1, 16), (4, 16, 1)):
        assert training_math._align_nwd_stride_tensor(_FakeT(np.ones(sh)), fg).shape == (4, 16, 1)

    # 5. PerBatchOneCycleController warmup/anneal & state_dict roundtrip
    class _DummyOpt:
        def __init__(self) -> None:
            self.param_groups = [{"lr": 1e-3, "initial_lr": 1e-3, "betas": (0.9, 0.999)}]

    opt = _DummyOpt()
    ctrl = training_math.PerBatchOneCycleController(opt, total_steps=20, pct_start=0.25)
    lr0 = ctrl.get_last_lr()[0]
    for _ in range(4):
        ctrl.step()
    lr_peak = ctrl.get_last_lr()[0]
    for _ in range(15):
        ctrl.step()
    lr_end = ctrl.get_last_lr()[0]
    assert lr0 < lr_peak and lr_end < lr_peak
    sd = ctrl.state_dict()
    ctrl2 = training_math.PerBatchOneCycleController(_DummyOpt(), total_steps=20, pct_start=0.25)
    ctrl2.load_state_dict(sd)
    assert ctrl2.step_count == ctrl.step_count

    # 6. active_training_model_options thread+env binding roundtrip (incl. cls_pos_weight & incomplete_ignore_thresh)
    with training_math.active_training_model_options(nwd_loss=True, cls_pos_weight=1.75, incomplete_ignore_thresh=0.40):
        opts = training_math._resolve_model_training_options()
        assert opts["nwd_loss"] is True and opts["cls_pos_weight"] == 1.75 and opts["incomplete_ignore_thresh"] == 0.40


def test_rev33_canvas_01b_css_tail_dedup_and_localstorage_migration() -> None:
    repo = Path(__file__).resolve().parents[1]
    html = (repo / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert 'appVersion: "2.9.68.11"' not in html
    assert 'if (k.startsWith("solarpv.") && k !== "solarpv.trackedActiveJobs.v1")' in html or 'else if (k.startsWith("solarpv.") && k !== "solarpv.trackedActiveJobs.v1")' in html
    assert "localStorage.removeItem(lk)" in html

    style_s = html[html.index("<style>") : html.index("</style>")]
    style_lines = style_s.splitlines()
    earlier = "\n".join(style_lines[:3100])
    seen_tail: set[str] = set()
    for ln in style_lines[3100:]:
        m = re.match(r"^\s*(\.[A-Za-z0-9_\\:/\[\]\(\)%.-]+)\s*\{[^}]*\}\s*$", ln)
        if m:
            sel = m.group(1)
            assert sel not in seen_tail, f"Duplicate tail CSS selector: {sel}"
            seen_tail.add(sel)
            assert not re.search(r"(?:^|\n)\s*" + re.escape(sel) + r"\s*\{", earlier), f"Redundant tail CSS selector: {sel}"
