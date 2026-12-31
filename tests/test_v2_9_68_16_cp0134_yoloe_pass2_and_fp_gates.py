"""Regression guards for v2.9.68.16 (cp0134) — Full-Orthomosaic YOLOE-26 Pass-2 & Layout-Agnostic FP Gates A–C."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from thermoai.inference import InferenceConfig, InferenceMode, InferencePipeline
from thermoai.yoloe_pass2 import (
    YOLOEPass2Config,
    YOLOEPass2Connector,
    build_thermal_visual_prompts,
    estimate_dominant_site_angle_rad,
    load_thermal_prompt_manifest,
    mask_polygon_to_obb_corners,
    validate_yoloe_weights_path,
)


def test_yoloe_weights_validation_rejects_prompt_free_and_gracefully_skips_missing(tmp_path: Path) -> None:
    pf = tmp_path / "yoloe-26m-seg-pf.pt"
    pf.write_bytes(b"PF")
    path_out, err = validate_yoloe_weights_path(pf)
    assert path_out is None and err == "prompt_free_weights_not_allowed"

    # Missing weights -> graceful yoloe_pass2_skipped warning (never crashes)
    conn = YOLOEPass2Connector(YOLOEPass2Config(enabled=True, weights_path=str(tmp_path / "missing.pt")))
    res = conn.run_on_orthomosaic(pass1_detections=[], image_rgb=np.full((64, 64, 3), 100, dtype=np.uint8))
    assert res.skipped is True
    assert res.skip_reason == "weights_file_not_found"
    assert any("yoloe_pass2_skipped" in w for w in res.warnings)

    # Curated manifest loads cleanly with IEC 62446 delta-T >= 40C rule and negative prompts
    mf = load_thermal_prompt_manifest()
    assert mf.get("iec_62446_delta_t_severity3_c") == 40.0
    assert len(mf.get("negative_prompt_classes") or []) >= 3


def test_yoloe_pass2_full_sweep_gates_a_b_c_and_pass1_dedup() -> None:
    # Build synthetic 400x400 thermal image with a sharp bright rectangular PV module defect at (220..260, 220..240)
    # and a flat uniform diffuse soil region at (300..340, 300..320)
    img = np.full((400, 400, 3), 90, dtype=np.uint8)
    img[220:240, 220:260] = 235  # sharp rectilinear step edge -> passes Gate C
    # Diffuse smooth region has zero sharp edge -> fails Gate C
    img[300:320, 300:340] = 92

    # High-confidence Pass-1 horizontal PV module detections (0 deg orientation)
    pass1 = [
        {
            "id": "p1-1",
            "class_index": 2,
            "class_name": "diode_failure",
            "confidence": 0.88,
            "polygon": [[20, 20], [80, 20], [80, 40], [20, 40]],
        },
        {
            "id": "p1-2",
            "class_index": 2,
            "class_name": "diode_failure",
            "confidence": 0.91,
            "polygon": [[20, 70], [80, 70], [80, 90], [20, 90]],
        },
    ]

    theta = estimate_dominant_site_angle_rad(pass1)
    assert theta is not None and min(math.degrees(theta), 180.0 - math.degrees(theta)) < 2.0

    prompts = build_thermal_visual_prompts(pass1, module_type="crystalline_silicon")
    assert prompts["positive_class_count"] == 1
    assert prompts["negative_class_count"] >= 3
    pos_pid = [k for k, v in prompts["prompt_map"].items() if not v["is_negative"]][0]
    neg_pid = [k for k, v in prompts["prompt_map"].items() if v["is_negative"]][0]

    def _mock_predictor(_rgb, _prompts):
        return [
            # 1. Valid missed diode defect aligned with 0 deg & sharp edge -> MUST SURVIVE!
            {"prompt_cls": pos_pid, "confidence": 0.62, "mask_xy": np.array([[220, 220], [260, 220], [260, 240], [220, 240]], dtype=np.float64)},
            # 2. Gate A negative terrain prompt match -> MUST REJECT!
            {"prompt_cls": neg_pid, "confidence": 0.80, "mask_xy": [[140, 140], [180, 140], [180, 160], [140, 160]]},
            # 3. Duplicate overlapping Pass-1 p1-1 -> MUST DEDUP!
            {"prompt_cls": pos_pid, "confidence": 0.70, "mask_xy": [[22, 21], [79, 21], [79, 39], [22, 39]]},
            # 4. Gate B off-axis 45 deg diagonal tire track -> MUST REJECT!
            {"prompt_cls": pos_pid, "confidence": 0.65, "mask_xy": [[120, 220], [150, 250], [140, 260], [110, 230]]},
            # 5. Gate C diffuse low-edge soil patch -> MUST REJECT!
            {"prompt_cls": pos_pid, "confidence": 0.60, "mask_xy": [[300, 300], [340, 300], [340, 320], [300, 320]]},
            # 6. Degenerate 2-point mask -> MUST DROP cleanly into geometry_rejected_count!
            {"prompt_cls": pos_pid, "confidence": 0.60, "mask_xy": [[10, 10], [20, 10]]},
        ]

    conn = YOLOEPass2Connector(
        YOLOEPass2Config(enabled=True, module_type="crystalline_silicon"),
        predictor_fn=_mock_predictor,
    )
    res = conn.run_on_orthomosaic(
        pass1_detections=pass1,
        image_rgb=img,
        gsd_m_per_px=0.04,
        width=400,
        height=400,
    )
    assert res.skipped is False
    assert res.raw_proposals == 6
    assert res.gate_a_rejected == 1
    assert res.dedup_rejected == 1
    assert res.gate_b_rejected == 1
    assert res.gate_c_rejected == 1
    assert res.geometry_rejected_count == 1
    assert len(res.recoveries) == 1
    rec = res.recoveries[0]
    assert rec["detection_source"] == "yoloe_pass2"
    assert rec["review_status"] == "needs_review"
    assert rec["class_index"] == 2
    assert rec["yolo_original_class_index"] == 2
    assert "mask_xy" not in rec  # Raw ndarray must never reach persistence.
    json.dumps(res.recoveries, allow_nan=False)


def test_enable_yoloe_pass2_disables_legacy_heuristic_brightness_scanners(tmp_path: Path) -> None:
    from PIL import Image

    arr = np.full((256, 256, 3), 85, dtype=np.uint8)
    arr[110:128, 130:146] = 238
    img_p = tmp_path / "frame_spot.png"
    Image.fromarray(arr).save(img_p)

    # When enable_yoloe_pass2=True, legacy heuristic brightness scanner is bypassed even if hybrid_missed_defect_pipeline=True
    pipe = InferencePipeline(
        lambda _im: [],
        InferenceConfig(
            mode=InferenceMode.STANDALONE_THERMAL_BATCH,
            tile_raw_images=False,
            hybrid_missed_defect_pipeline=True,
            enable_yoloe_pass2=True,
            conf_thresh=0.25,
        ),
    )
    res, _ = pipe.run_standalone_batch([img_p], batch_id="b-yoloe")
    assert len(res) == 1 and len(res[0].detections) == 0

    # Verify _triage_map is no longer discarded in thermoai/inference.py
    inf_src = (Path(__file__).resolve().parents[1] / "thermoai" / "inference.py").read_text(encoding="utf-8")
    assert "_triage_map" not in inf_src
    assert 'hybrid_triangulation_summary["triage_map"] = triage_map' in inf_src
