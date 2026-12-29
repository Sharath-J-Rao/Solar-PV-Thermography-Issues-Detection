"""Connected-component regression guards for cp0202 (SIM-03..SIM-07 & full auto/local/cloud/hybrid + disk/memory parity)."""
from __future__ import annotations

import socket
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from thermoai import ai_provider, dataset_stat_cache, label_cleanup, secret_store, settings, yoloe_pass2


def test_sim03_label_cleanup_atomic_write_and_stat_cache_invalidation(tmp_path: Path) -> None:
    ds_root = tmp_path / "ds_clean"
    img_dir = ds_root / "images"
    lbl_dir = ds_root / "labels"
    img_dir.mkdir(parents=True)
    lbl_dir.mkdir(parents=True)

    img_p = img_dir / "tile_001.png"
    Image.new("RGB", (64, 64), (80, 80, 80)).save(img_p)
    lbl_p = lbl_dir / "tile_001.txt"
    lbl_p.write_text(
        "1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n"
        "2 1.5 0.1 1.6 0.1 1.6 0.2 1.5 0.2\n",
        encoding="utf-8",
    )

    cache = dataset_stat_cache.get_shared_dataset_stat_cache(tmp_path / "home")
    assert cache.get_or_compute_label_counts(lbl_p) == {"1": 1, "2": 1}

    report = label_cleanup.clean_out_of_bounds_pairs([(img_p, lbl_p)], ds_root)
    assert report["rows_removed"] == 1 and report["files_modified"] == 1
    assert cache.get_or_compute_label_counts(lbl_p) == {"1": 1}


def test_sim05_yoloe_in_memory_vs_disk_path_gate_c_parity(tmp_path: Path) -> None:
    # Build identical synthetic flat-background vs sharp-defect PNG on disk and in memory
    flat_img = np.full((256, 256, 3), 120, dtype=np.uint8)
    sharp_img = np.full((256, 256, 3), 40, dtype=np.uint8)
    sharp_img[90:150, 90:160, :] = 235

    flat_path = tmp_path / "flat.png"
    sharp_path = tmp_path / "sharp.png"
    Image.fromarray(flat_img, mode="RGB").save(flat_path)
    Image.fromarray(sharp_img, mode="RGB").save(sharp_path)

    pass1_seed = [{
        "class_index": 1,
        "class_name": "hotspot",
        "confidence": 0.90,
        "polygon": [[10.0, 10.0], [45.0, 10.0], [45.0, 40.0], [10.0, 40.0]],
    }]

    def _mock_pred(_rgb, _prompts):
        return [{
            "prompt_cls": 0,
            "confidence": 0.65,
            "mask_xy": np.asarray([[95.0, 95.0], [155.0, 95.0], [155.0, 145.0], [95.0, 145.0]], dtype=np.float64),
        }]

    cfg = yoloe_pass2.YOLOEPass2Config(enabled=True, min_rectilinear_edge_contrast=12.0, tile_size=256)
    conn = yoloe_pass2.YOLOEPass2Connector(cfg, predictor_fn=_mock_pred)

    # Flat image: BOTH in-memory and disk paths MUST reject via Gate C even when celsius_map=None!
    res_flat_mem = conn.run_on_orthomosaic(pass1_detections=pass1_seed, image_rgb=flat_img, width=256, height=256)
    res_flat_disk = conn.run_on_orthomosaic(pass1_detections=pass1_seed, image_rgb=None, asset_path=flat_path, width=256, height=256)
    assert len(res_flat_mem.recoveries) == 0 and res_flat_mem.gate_c_rejected == 1
    assert len(res_flat_disk.recoveries) == 0 and res_flat_disk.gate_c_rejected == 1

    # Sharp image: BOTH in-memory and disk paths MUST accept identically!
    res_sharp_mem = conn.run_on_orthomosaic(pass1_detections=pass1_seed, image_rgb=sharp_img, width=256, height=256)
    res_sharp_disk = conn.run_on_orthomosaic(pass1_detections=pass1_seed, image_rgb=None, asset_path=sharp_path, width=256, height=256)
    assert len(res_sharp_mem.recoveries) == 1 and res_sharp_mem.gate_c_rejected == 0
    assert len(res_sharp_disk.recoveries) == 1 and res_sharp_disk.gate_c_rejected == 0
    assert res_sharp_disk.prompts_retained_count >= 1


def test_sim06_vlm_backend_mode_full_four_mode_contract(tmp_path: Path) -> None:
    st_store = settings.SettingsStore(tmp_path / "user_settings.json")
    ai_sec = secret_store.SecretStore(tmp_path / ".ai.enc", tmp_path / ".ai.key")
    vlm_sec = secret_store.SecretStore(tmp_path / ".vlm.enc", tmp_path / ".vlm.key")
    ai_sec.set("AIza-copilot-key-12345")
    vlm_sec.set("sk-vlm-cloud-key-67890")

    def _fake_gai(host, port, *a, **kw):
        h = str(host or "").casefold()
        if h in {"localhost", "127.0.0.1", "::1"}:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", int(port or 0)))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.190.78", int(port or 443)))]

    ai_provider.configure_fallback(st_store, ai_sec, vlm_sec)
    try:
        with patch.object(socket, "getaddrinfo", side_effect=_fake_gai):
            # 1. auto -> respects explicit local provider
            st_store.update({"VLM": {"BackendMode": "auto", "Provider": "local", "Model": "qwen3-vl:8b-instruct", "BaseUrl": "http://127.0.0.1:11434/v1"}})
            p_auto = ai_provider.configured_vlm_only_providers()
            assert len(p_auto) == 1 and p_auto[0].name == "local" and p_auto[0].model == "qwen3-vl:8b-instruct"

            # 2. local -> refuses to pair cloud-only model tag with local Ollama, and ignores sticky cloud URL
            st_store.update({"VLM": {"BackendMode": "local", "Provider": "gemini", "Model": "gemini-2.5-flash", "BaseUrl": "https://generativelanguage.googleapis.com/v1beta/openai"}})
            assert ai_provider.configured_vlm_only_providers() == []
            st_store.update({"VLM": {"BackendMode": "local", "Provider": "gemini", "Model": "qwen3-vl:8b-instruct", "BaseUrl": "https://generativelanguage.googleapis.com/v1beta/openai"}})
            p_loc = ai_provider.configured_vlm_only_providers()
            assert len(p_loc) == 1 and p_loc[0].name == "local" and "127.0.0.1" in p_loc[0].base_url

            # 3. cloud -> switches local provider+model to CloudFallbackProvider+CloudFallbackModel; preserves explicit cloud override
            st_store.update({"VLM": {"BackendMode": "cloud", "Provider": "local", "Model": "qwen3-vl:8b-instruct", "CloudFallbackProvider": "gemini", "CloudFallbackModel": "gemini-2.5-flash"}})
            p_cld1 = ai_provider.configured_vlm_only_providers()
            assert len(p_cld1) == 1 and p_cld1[0].name == "gemini" and p_cld1[0].model == "gemini-2.5-flash"

            st_store.update({"VLM": {"BackendMode": "cloud", "Provider": "openai", "Model": "gpt-4o", "CloudFallbackProvider": "gemini", "CloudFallbackModel": "gemini-2.5-flash"}})
            p_cld2 = ai_provider.configured_vlm_only_providers()
            assert len(p_cld2) == 1 and p_cld2[0].name == "openai" and p_cld2[0].model == "gpt-4o"

            # 4. hybrid -> Local Primary + Cloud Fallback
            st_store.update({"VLM": {"BackendMode": "hybrid", "Provider": "local", "Model": "qwen3-vl:8b-instruct", "BaseUrl": "http://127.0.0.1:11434/v1", "CloudFallbackProvider": "gemini", "CloudFallbackModel": "gemini-2.5-flash"}})
            p_hyb = ai_provider.configured_vlm_only_providers()
            assert len(p_hyb) == 2 and p_hyb[0].name == "local" and p_hyb[1].name == "gemini" and p_hyb[1].model == "gemini-2.5-flash"
    finally:
        ai_provider.configure_fallback(None, None, None)


def test_sim04_and_sim07_api_lifespan_closes_connector_registry_and_fd_cleanup() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    api_src = (repo_root / "thermoai/api.py").read_text(encoding="utf-8")
    jl_src = (repo_root / "thermoai/job_lifecycle.py").read_text(encoding="utf-8")
    assert "conn_reg_close.close" in api_src
    assert "os.close(context_fd)" in api_src
    assert "os.close(descriptor)" in jl_src
