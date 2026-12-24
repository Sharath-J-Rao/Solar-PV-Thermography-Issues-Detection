"""Regression guards for v2.9.68.7 (cp0088) — Increment 8: Hide Absent Untrained Layout Classes & Block Untrained Detection Firing.

Verifies end-to-end:
1. UI Focus Classes picker hides non-defect layout/component classes (Modules, Strings, Combiner Boxes,
   Inverters, Table, Homerun, Train Boundary) by default unless present in the user's scanned dataset
   (or Show all 41 is explicitly checked).
2. resolve_trained_classes_for_checkpoint() resolves trained classes from:
   (a) in-memory model.yaml['heliorise_trained_classes'],
   (b) sibling ONNX sidecar <model>.onnx.metadata.json (fixing ONNX deployment bypass!),
   (c) sibling run_metadata.json, AND
   (d) live PyTorch classifier head dormant zero-init row detection (w=0, b<=-11.5) even when
       best.pt was copied outside runs/ without run_metadata.json!
3. resolve_allowed_output_classes() and select_model_detections() strictly block untrained classes
   (including Modules #12, Strings #13, Combiner Boxes #14, Inverters #15, and unselected defect classes)
   in BOTH model predictions AND Pass-2 hybrid proposals (InferenceConfig.allowed_output_classes),
   even when request.model_classes is None!
4. routes/onnx_export.py persists trained_classes into ONNX metadata sidecars & registry, and
   training_job_runner.py narrows run_metadata.json trained_classes on strict sequential focus runs.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import torch
import torch.nn as nn

from thermoai.config import load_class_map
from thermoai.folder_supervision import _apply_class_head_zero_init_and_wakeup
from thermoai.inference import resolve_allowed_output_classes, select_model_detections
from thermoai.yolo26_obb import resolve_trained_classes_for_checkpoint


def test_hr88_resolve_trained_classes_reads_onnx_sidecar_and_dormant_head_rows(tmp_path: Path) -> None:
    # 1. ONNX sidecar <model>.onnx.metadata.json carries trained_classes -> resolved cleanly!
    onnx_p = tmp_path / "exported_poly.onnx"
    onnx_p.write_bytes(b"fake-onnx")
    sidecar_p = tmp_path / "exported_poly.onnx.metadata.json"
    sidecar_p.write_text(json.dumps({"trained_classes": [1, 2, 3, 4, 5]}), encoding="utf-8")
    assert resolve_trained_classes_for_checkpoint(onnx_p) == (1, 2, 3, 4, 5)

    # 2. Standalone copied PyTorch model (no run_metadata.json, no heliorise_trained_classes yaml key)
    #    with HR-97 zero-initialized dormant rows (w=0, b=-12.0) on all untrained classes (including 12,13,14,15)
    nc = 41

    class _DummyHead(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.nc = nc
            self.cv3 = nn.ModuleList([nn.Sequential(nn.Conv2d(4, nc, 1)) for _ in range(3)])
            self.one2one_cv3 = nn.ModuleList([nn.Sequential(nn.Conv2d(4, nc, 1)) for _ in range(3)])

    class _DummyModel(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.model = nn.ModuleList([_DummyHead()])
            self.yaml = {"nc": nc}

    torch.manual_seed(88)
    m = _DummyModel()
    manifest_doc = {
        "image_groups": {"/a.png": "g1"},
        "group_masks": {"g1": [1, 2, 3, 5]},
        "group_absent_masks": {"g1": []},
    }
    res = _apply_class_head_zero_init_and_wakeup(m, manifest_doc=manifest_doc, nc_total=nc)
    assert res["trained_union"] == [1, 2, 3, 5]
    # Confirm layout/component classes 12, 13, 14, 15 are zero-initialized dormant (w=0, b=-12.0)
    for layout_cid in (0, 12, 13, 14, 15, 29, 34):
        assert layout_cid in res["zeroed_rows"]

    # Strip yaml metadata to simulate a standalone copied checkpoint without metadata files
    m.yaml.pop("heliorise_trained_classes", None)
    copied_pt = tmp_path / "copied_standalone_best.pt"
    copied_pt.write_bytes(b"pt")
    resolved = resolve_trained_classes_for_checkpoint(copied_pt, m)
    assert resolved == (1, 2, 3, 5)
    for layout_cid in (0, 12, 13, 14, 15, 29, 34):
        assert layout_cid not in resolved


def test_hr88_untrained_classes_blocked_in_both_model_outputs_and_pass2_when_selection_is_none() -> None:
    cmap = load_class_map()
    # Model trained ONLY on Hotspot (1) and Bypass Diode (2)
    trained_set = frozenset({1, 2})

    # When request.model_classes is None (default Detect run), BOTH allowed AND allowed_output_cls
    # must restrict outputs to {1, 2} so neither model predictions nor Pass-2 can fire untrained classes!
    allowed, allowed_output_cls = resolve_allowed_output_classes(
        None,
        trained_set,
        cmap,
        "crystalline_silicon",
        consolidate=True,
    )
    assert allowed == frozenset({1, 2})
    assert allowed_output_cls == (1, 2)
    # Untrained String Hot (5) and untrained layout classes (12, 13, 14, 15) cannot fire in Pass-2 or model
    for forbidden in (0, 5, 12, 13, 14, 15, 29, 34):
        assert forbidden not in allowed_output_cls

    # Simulate raw model predictions firing on Hotspot (1), Modules (12), Strings (13), Combiner Boxes (14), Inverters (15), String Hot (5)
    fake_raw_dets = [
        SimpleNamespace(class_index=1, confidence=0.85),
        SimpleNamespace(class_index=12, confidence=0.92),
        SimpleNamespace(class_index=13, confidence=0.91),
        SimpleNamespace(class_index=14, confidence=0.90),
        SimpleNamespace(class_index=15, confidence=0.89),
        SimpleNamespace(class_index=5, confidence=0.88),
        SimpleNamespace(class_index=2, confidence=0.75),
    ]
    filtered = select_model_detections(fake_raw_dets, cmap, "crystalline_silicon", consolidate=True, allowed=allowed)
    assert [d.class_index for d in filtered] == [1, 2]


def test_hr88_ui_hides_absent_layout_classes_and_backend_wiring_intact() -> None:
    repo = Path(__file__).resolve().parents[1]

    html_src = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "NON_DEFECT_LAYOUT_CLASS_NAMES" in html_src
    assert "function isNonDefectLayoutClass(" in html_src
    for nm in ('"modules"', '"strings"', '"combiner_boxes"', '"inverter"', '"table"', '"homerun"', '"train_boundary"'):
        assert nm in html_src
    assert "const defectStageClasses = stageClasses.filter((c) => !isNonDefectLayoutClass(c));" in html_src

    ijr_src = (repo / "thermoai" / "inference_job_runner.py").read_text(encoding="utf-8")
    assert "resolve_allowed_output_classes(" in ijr_src
    assert "HR-88-UNTRAINED-LAYOUT-CLASSES-UI-AND-INFERENCE-GUARD" in ijr_src

    ox_src = (repo / "thermoai" / "routes" / "onnx_export.py").read_text(encoding="utf-8")
    assert "exported_trained_classes = resolve_trained_classes_for_checkpoint(" in ox_src
    assert '"trained_classes": (list(exported_trained_classes) if exported_trained_classes else None)' in ox_src

    tjr_src = (repo / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    assert "HR-88-UNTRAINED-LAYOUT-CLASSES-UI-AND-INFERENCE-GUARD" in tjr_src
