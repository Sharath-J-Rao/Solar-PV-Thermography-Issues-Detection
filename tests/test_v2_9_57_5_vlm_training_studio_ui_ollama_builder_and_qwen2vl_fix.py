"""Regression tests for SolarPV v2.9.59:
1. Site-adaptive calibrated-Celsius `detect_thermal_hotspot_proposals(celsius_map=...)` recovers real
   localized `+12°C` hotspots even when the 8-bit AGC visual image is flat/compressed, while rejecting
   noisy bare-ground temperature fluctuations across diverse ambient site baselines (`15°C` vs `50°C`).
2. `VLMTrainingManager` stages `train_qwen25vl_lora.yaml` + `merge_qwen25vl_lora.yaml` with `qwen2_vl`
   template normalization, QLoRA, `freeze_vision_tower`, and `image_max_pixels`, and guards hosted mode.
3. `build_ollama_domain_model()` builds `Modelfile.ollama` and auto-activates `SettingsStore["VLM"]`.
4. Hosted RBAC requires `operator` role for `/api/v1/train/vlm/*` and `#vlmTrainView` exposes all UI controls.
"""
from __future__ import annotations

from pathlib import Path
import subprocess

import numpy as np
import pytest
from PIL import Image


def test_site_adaptive_calibrated_celsius_hotspot_proposals_across_cold_and_hot_sites() -> None:
    from thermoai.hybrid_pipeline import detect_thermal_hotspot_proposals

    # 8-bit visual RGB is completely flat (simulating camera AGC compression where RGB spots=0),
    # while calibrated Celsius has a +12°C localized hotspot on both a cold 14°C site and a hot 48°C site!
    flat_rgb = np.full((256, 256, 3), 110, dtype=np.uint8)
    for baseline_c in (14.0, 48.0):
        cmap = np.full((256, 256), baseline_c, dtype=np.float32)
        cmap[96:108, 140:152] = baseline_c + 12.5
        spots = detect_thermal_hotspot_proposals(flat_rgb, [], celsius_map=cmap, min_delta_t_c=4.5)
        assert len(spots) == 1 and spots[0].class_index == 1

    # Noisy high-IQR gravel patch (+8°C amidst +/-6°C random soil speckle) must be rejected!
    rng = np.random.default_rng(42)
    noisy_soil = 42.0 + rng.uniform(-6.5, 6.5, size=(256, 256)).astype(np.float32)
    noisy_soil[100:110, 100:110] = 51.0
    assert detect_thermal_hotspot_proposals(flat_rgb, [], celsius_map=noisy_soil, min_delta_t_c=4.5) == []


def test_vlm_training_manager_stages_full_qwen2vl_qlora_workspace_and_normalizes_template(tmp_path: Path) -> None:
    from thermoai import __version__
    from thermoai.store import SQLiteStore
    from thermoai.vlm_trainer import VLMTrainerError, VLMTrainingManager, normalize_vlm_template

    assert __version__ == "2.9.67.22"
    assert normalize_vlm_template("qwen2_5_vl") == "qwen2_vl"
    assert normalize_vlm_template("qwen2.5-vl") == "qwen2_vl"
    assert normalize_vlm_template("llava") == "llava"

    app_home = tmp_path / "home_57_5"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    img_p = tmp_path / "ortho_vlm.png"
    Image.new("RGB", (220, 220), (120, 110, 100)).save(img_p)
    aid = store.register_asset(pid, {"path": str(img_p), "kind": "image", "width": 220, "height": 220})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-vlm-studio-575"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    asset_doc = {
        "asset_id": aid,
        "asset_path": str(img_p),
        "coordinate_space": "image_pixels",
        "width": 220,
        "height": 220,
        "detections": [
            {"id": "d-pos", "class_index": 1, "class_id": 101, "confidence": 0.91, "review_status": "confirmed", "delta_t_c": 14.2, "t_max_c": 61.5, "polygon": [[30.0, 30.0], [80.0, 30.0], [80.0, 80.0], [30.0, 80.0]]},
            {"id": "d-fp", "class_index": 1, "class_id": 101, "confidence": 0.54, "review_status": "rejected", "excluded": True, "notes": "1-frame sun glare", "polygon": [[120.0, 120.0], [170.0, 120.0], [170.0, 170.0], [120.0, 170.0]]},
        ],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    mgr = VLMTrainingManager(store=store, app_home=app_home)
    status = mgr.get_status(project_id=pid)
    assert status["readiness"]["confirmed_positive_crops"] == 1
    assert status["readiness"]["rejected_false_positive_crops"] == 1
    assert status["readiness"]["total_reviewed_sft_samples"] == 2

    staged = mgr.prepare_workspace({
        "project_id": pid,
        "base_model": "Qwen/Qwen2.5-VL-7B-Instruct",
        "template": "qwen2_5_vl",
        "finetuning_type": "lora",
        "quantization_bit": "4",
        "precision": "bf16",
        "lora_rank": 32,
        "lora_alpha": 64,
        "lora_dropout": 0.05,
        "lora_target": "all",
        "freeze_vision_tower": True,
        "image_max_pixels": 589824,
        "cutoff_len": 2048,
        "per_device_train_batch_size": 1,
        "gradient_accumulation_steps": 8,
        "learning_rate": 1e-4,
        "num_train_epochs": 4.0,
    })
    assert staged["sample_count"] == 2
    assert staged["template"] == "qwen2_vl"
    train_yaml = Path(staged["train_yaml_path"]).read_text(encoding="utf-8")
    assert 'template: "qwen2_vl"' in train_yaml
    assert "quantization_bit: 4" in train_yaml
    assert "lora_rank: 32" in train_yaml
    assert "freeze_vision_tower: true" in train_yaml
    assert "image_max_pixels: 589824" in train_yaml
    assert Path(staged["merge_yaml_path"]).is_file()

    hosted_mgr = VLMTrainingManager(store=store, app_home=app_home, hosted_mode=True)
    with pytest.raises(VLMTrainerError, match="disabled in multi-user hosted mode"):
        hosted_mgr.start_lora_training({"project_id": pid})


def test_ollama_domain_model_builder_auto_activates_settings(tmp_path: Path, monkeypatch) -> None:
    import shutil as _shutil
    from thermoai.hybrid_pipeline import HybridRAGStore
    from thermoai.settings import SettingsStore
    from thermoai.store import SQLiteStore
    from thermoai.vlm_trainer import VLMTrainingManager

    app_home = tmp_path / "home_ollama_575"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    settings = SettingsStore(app_home / "user_settings.json")
    pid = store.ensure_default_project()["id"]
    HybridRAGStore(app_home).upsert_rule(pid, title="Custom Glare Reject SOP", guidance="Reject 1-view glare.", classes=["hotspot"])

    called_cmds: list[list[str]] = []

    def _fake_run(cmd, **kw):
        called_cmds.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="transferring model data\nsuccess\n", stderr="")

    monkeypatch.setattr(_shutil, "which", lambda name: "/usr/local/bin/ollama" if name == "ollama" else None)
    monkeypatch.setattr(subprocess, "run", _fake_run)

    mgr = VLMTrainingManager(store=store, app_home=app_home, settings_store=settings)
    out = mgr.build_ollama_domain_model({
        "project_id": pid,
        "ollama_base_model": "qwen2.5vl:7b",
        "ollama_model_name": "solarpv-site-vlm",
        "ollama_temperature": 0.1,
        "ollama_num_ctx": 8192,
        "auto_activate_in_settings": True,
    })
    assert out["status"] == "completed"
    assert out["activated_in_settings"] is True
    assert called_cmds and called_cmds[0][:3] == ["/usr/local/bin/ollama", "create", "solarpv-site-vlm"]
    assert settings.get()["VLM"]["Provider"] == "local"
    assert settings.get()["VLM"]["Model"] == "solarpv-site-vlm"
    mf_txt = Path(out["modelfile_path"]).read_text(encoding="utf-8")
    assert "FROM qwen2.5vl:7b" in mf_txt and "Custom Glare Reject SOP" in mf_txt


def test_vlm_training_ui_controls_rbac_and_task3_plan_present() -> None:
    from thermoai.auth import required_role_for_request, role_allows

    req_start = required_role_for_request("POST", "/api/v1/train/vlm/start")
    req_ollama = required_role_for_request("POST", "/api/v1/train/vlm/build-ollama")
    assert role_allows("reviewer", req_start) is False
    assert role_allows("reviewer", req_ollama) is False
    assert role_allows("operator", req_start) is True

    root = Path(__file__).resolve().parents[1]
    assert (root / "docs/TASK3_RAW_PANEL_GRID_PLAN.md").is_file()
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    for dom_id in (
        "vlmTrainSubTab", "vlmTrainView", "vlmTrBaseModel", "vlmTrTemplate", "vlmTrFinetuneType",
        "vlmTrQuantBit", "vlmTrPrecision", "vlmTrLoraRank", "vlmTrLoraAlpha", "vlmTrLoraDropout",
        "vlmTrLoraTarget", "vlmTrEpochs", "vlmTrLr", "vlmTrBatchSize", "vlmTrGradAccum",
        "vlmTrCutoffLen", "vlmTrMaxPixels", "vlmTrFreezeVision", "vlmTrAutoMerge",
        "vlmOllamaBase", "vlmOllamaTarget", "btnStartVlmLora", "btnBuildVlmOllama",
    ):
        assert f'id="{dom_id}"' in html, f"Missing VLM Studio control #{dom_id}"
