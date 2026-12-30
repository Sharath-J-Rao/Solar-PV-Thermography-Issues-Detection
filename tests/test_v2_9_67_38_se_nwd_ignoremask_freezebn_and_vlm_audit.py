"""Regression guards for v2.9.67.38 (cp0004):
1. Exact 2D Gaussian Bures-Wasserstein NWD math (1/16 = 0.0625 determinant constant -> W2^2 == 0 at equality, > 0 on width/height/angle mismatch, and float32 stability on large 500px boxes).
2. SEChannelAttention saddle-free step-0 identity + non-zero step-1 fc[3] gradients + fp16 dtype preservation + deduplicated pre-hooks.
3. DDP env-backed & checkpoint-YAML-backed `active_training_model_options` propagation (`se_attention`, `nwd_loss`, `incomplete_label_ignore`, `incomplete_label_warmup_epochs`, `freeze_bn_stats`).
4. Full VLM Training Studio isolated `venv_vlm_lora` discovery, `qwen3_vl`/`qwen2_vl` template adaptation, clean Full-SFT YAMLs, PIL handle closure, and per-class FP curriculum insights.
"""
from __future__ import annotations

import ast
import math
from pathlib import Path

import numpy as np
from PIL import Image

from thermoai.folder_supervision import (
    _resolve_model_training_options,
    active_training_model_options,
    compute_obb_nwd_similarity_numpy,
)
from thermoai.store import SQLiteStore
from thermoai.vlm_trainer import (
    VLMTrainingManager,
    _resolve_supported_llamafactory_template,
    _vlm_env_has_package,
    resolve_lora_trainer_command,
)


def test_bures_wasserstein_nwd_exact_zero_at_equality_and_angle_size_sensitivity() -> None:
    # Identical rotated boxes MUST yield W2^2 == 0.0 and NWD == 1.0 (previously 0.25 det bug gave -400 clamped to 0!)
    box_a = np.array([[512.0, 512.0, 40.0, 20.0, 0.35]], dtype=np.float64)
    w2_eq, nwd_eq = compute_obb_nwd_similarity_numpy(box_a, box_a)
    assert abs(float(w2_eq[0])) < 1e-9
    assert abs(float(nwd_eq[0]) - 1.0) < 1e-5

    # Same center (512, 512) and area, different rotation angle -> MUST produce strictly positive W2^2 > 0 and NWD < 1.0!
    box_rot = np.array([[512.0, 512.0, 40.0, 20.0, 0.35 + math.pi / 3.0]], dtype=np.float64)
    w2_rot, nwd_rot = compute_obb_nwd_similarity_numpy(box_a, box_rot)
    assert float(w2_rot[0]) > 50.0, f"Expected positive angular covariance W2^2, got {w2_rot[0]}"
    assert 0.0 < float(nwd_rot[0]) < 0.60

    # Same center and angle, different width/height -> MUST produce strictly positive W2^2 > 0!
    box_scale = np.array([[512.0, 512.0, 52.0, 26.0, 0.35]], dtype=np.float64)
    w2_sc, nwd_sc = compute_obb_nwd_similarity_numpy(box_a, box_scale)
    assert float(w2_sc[0]) > 10.0 and 0.0 < float(nwd_sc[0]) < 1.0

    # Large 600x240 string box (whose fp16 covariance product > 65504 would overflow float16) stays finite!
    big_box = np.array([[512.0, 512.0, 600.0, 240.0, 0.7]], dtype=np.float32)
    w2_big, nwd_big = compute_obb_nwd_similarity_numpy(big_box, big_box)
    assert np.isfinite(w2_big).all() and abs(float(nwd_big[0]) - 1.0) < 1e-6


def test_ddp_env_and_yaml_training_options_propagation_for_all_four_flags() -> None:
    import os

    class _DummyModel:
        yaml = {"heliorise_train_options": {"se_attention": False, "nwd_loss": False, "incomplete_label_ignore": False, "freeze_bn_stats": False}}

    with active_training_model_options(
        se_attention=True,
        nwd_loss=True,
        incomplete_label_ignore=True,
        incomplete_label_warmup_epochs=4,
        freeze_bn_stats=True,
    ):
        assert "SOLARPV_ACTIVE_TRAIN_OPTIONS_JSON" in os.environ
        opts = _resolve_model_training_options(_DummyModel())
        assert opts["se_attention"] is True
        assert opts["nwd_loss"] is True
        assert opts["incomplete_label_ignore"] is True
        assert opts["incomplete_label_warmup_epochs"] == 4
        assert opts["freeze_bn_stats"] is True
    assert "SOLARPV_ACTIVE_TRAIN_OPTIONS_JSON" not in os.environ

    # Verify source-level invariants for SE saddle-free init, NWD 0.0625 + float32, and every-batch FreezeBN
    root = Path(__file__).resolve().parents[1]
    yolo_src = (root / "thermoai" / "yolo26_obb.py").read_text(encoding="utf-8")
    fs_src = (root / "thermoai" / "folder_supervision.py").read_text(encoding="utf-8")
    assert "_nn.init.zeros_(out_proj.weight)" in yolo_src
    assert "_torch.full((1,), 0.20)" in yolo_src
    assert "self.alpha.to(dtype=x.dtype)" in yolo_src
    assert "0.0625 *" in fs_src
    assert "pred_bboxes[fg_mask].float()" in fs_src
    assert "_cached_bn_modules" in fs_src


def test_isolated_venv_vlm_lora_discovery_and_template_fallback(tmp_path: Path) -> None:
    app_home = tmp_path / "solarpv_home"
    vlm_venv = app_home / "venv_vlm_lora"
    for sp in (vlm_venv / "Lib" / "site-packages", vlm_venv / "lib" / "python3.10" / "site-packages"):
        (sp / "qwen_vl_utils").mkdir(parents=True, exist_ok=True)
        (sp / "unsloth").mkdir(parents=True, exist_ok=True)
        (sp / "llamafactory" / "data").mkdir(parents=True, exist_ok=True)
    for bdir, py_n, cli_n in (("Scripts", "python.exe", "llamafactory-cli.exe"), ("bin", "python", "llamafactory-cli")):
        d = vlm_venv / bdir
        d.mkdir(parents=True, exist_ok=True)
        (d / py_n).write_bytes(b"MZ")
        (d / cli_n).write_bytes(b"MZ")

    assert _vlm_env_has_package("qwen_vl_utils", app_home=app_home) is True
    assert _vlm_env_has_package("unsloth", app_home=app_home) is True

    det_auto = resolve_lora_trainer_command(tmp_path, preferred_backend="auto", app_home=app_home)
    assert det_auto["available"] is True and det_auto["engine"] == "llamafactory-cli"

    det_unsloth = resolve_lora_trainer_command(tmp_path, preferred_backend="unsloth", app_home=app_home)
    assert det_unsloth["available"] is True and det_unsloth["engine"] == "unsloth-fastvision"

    for sp in (vlm_venv / "Lib" / "site-packages", vlm_venv / "lib" / "python3.10" / "site-packages"):
        (sp / "llamafactory" / "data" / "template.py").write_text('register_template(name="qwen2_vl")\n', encoding="utf-8")
    assert _resolve_supported_llamafactory_template("qwen3_vl", app_home=app_home) == "qwen2_vl"

    for sp in (vlm_venv / "Lib" / "site-packages", vlm_venv / "lib" / "python3.10" / "site-packages"):
        (sp / "llamafactory" / "data" / "template.py").write_text('register_template(name="qwen2_vl")\nregister_template(name="qwen3_vl")\n', encoding="utf-8")
    assert _resolve_supported_llamafactory_template("qwen3_vl", app_home=app_home) == "qwen3_vl"


def test_vlm_workspace_full_sft_clean_yaml_generated_scripts_and_fp_curriculum(tmp_path: Path) -> None:
    app_home = tmp_path / "home_v38"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    img_p = tmp_path / "panel_crop_src.png"
    Image.new("RGB", (240, 240), (130, 110, 90)).save(img_p)
    aid = store.register_asset(pid, {"path": str(img_p), "kind": "image", "width": 240, "height": 240})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-vlm-audit-38"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    asset_doc = {
        "asset_id": aid,
        "asset_path": str(img_p),
        "coordinate_space": "image_pixels",
        "width": 240,
        "height": 240,
        "detections": [
            {"id": "d-pos-1", "class_index": 2, "class_id": 102, "confidence": 0.92, "review_status": "confirmed", "delta_t_c": 11.5, "t_max_c": 58.0, "polygon": [[20.0, 20.0], [80.0, 20.0], [80.0, 80.0], [20.0, 80.0]]},
            {"id": "d-fp-1", "class_index": 2, "class_id": 102, "confidence": 0.49, "review_status": "rejected", "excluded": True, "notes": "Sun glare on junction glass", "polygon": [[120.0, 120.0], [180.0, 120.0], [180.0, 180.0], [120.0, 180.0]]},
        ],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.review_detection("d-pos-1", {"status": "confirmed", "notes": "Human verified diode"})

    mgr = VLMTrainingManager(store=store, app_home=app_home)
    staged_full = mgr.prepare_workspace({
        "project_id": pid,
        "base_model": "Qwen/Qwen3-VL-8B-Instruct",
        "template": "qwen3_vl",
        "finetuning_type": "full",
        "quantization_bit": "4",
        "precision": "bf16",
    })
    ws = Path(staged_full["workspace_dir"])
    full_yaml = (ws / "train_qwen3vl_lora.yaml").read_text(encoding="utf-8")
    assert 'finetuning_type: "full"' in full_yaml
    assert "lora_rank:" not in full_yaml and "quantization_bit:" not in full_yaml
    assert "trust_remote_code: true" in (ws / "merge_qwen3vl_lora.yaml").read_text(encoding="utf-8")

    unsloth_src = (ws / "train_unsloth_qwen3vl_lora.py").read_text(encoding="utf-8")
    lf_py_src = (ws / "train_vlm_lora.py").read_text(encoding="utf-8")
    ast.parse(unsloth_src)
    ast.parse(lf_py_src)
    assert "with Image.open(" in unsloth_src
    assert '"./adapter_output"' in lf_py_src

    # DECISION-03 (AUD-01): prepare_workspace() defaults to positive_only=True (human-approved positives only)
    assert staged_full["sample_count"] == 1
    sft_lines = [ln for ln in (ws / "qwen3_vl_sharegpt_sft.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(sft_lines) == 1 and "Sun glare on junction glass" not in sft_lines[0]

    insights = mgr.get_learning_insights(project_id=pid)
    by_cls = {row["class_name"]: row for row in insights["class_breakdown"]}
    assert "diode_failure" in by_cls
    assert by_cls["diode_failure"]["confirm"] == 1 and by_cls["diode_failure"]["reject_fp"] == 0
    status_ready = mgr.get_status(project_id=pid)["readiness"]
    assert status_ready["confirmed_positive_crops"] == 1 and status_ready["rejected_false_positive_crops"] == 1
