"""End-to-end verification for v2.9.68.10 (cp0119) — HR-119 Complete Executable MCP VLM/YOLO Training & Evaluation Suite."""
from __future__ import annotations

import json
from pathlib import Path
import re

from PIL import Image

from thermoai.auth import required_role_for_request
from thermoai.mcp_vlm_eval import (
    collect_gpu_status,
    compare_model_evaluations,
    evaluate_model_predictions,
    inspect_yolo_dataset,
    prepare_vlm_dataset_from_yolo_obb,
)


def test_hr119_gpu_status_dataset_inspect_yolo_to_vlm_and_eval_compare(tmp_path: Path) -> None:
    # 1. GPU status probe returns structured VRAM/CUDA/utilization payload safely on CPU or GPU hosts
    gpu = collect_gpu_status()
    assert "cuda_available" in gpu and "devices" in gpu and "nvidia_smi" in gpu

    # 2. Build a real 2-class YOLO-OBB dataset and validate inspect_yolo_dataset()
    ds = tmp_path / "yolo_ds"
    (ds / "images").mkdir(parents=True)
    (ds / "labels").mkdir(parents=True)
    img1 = ds / "images" / "tile_01.png"
    img2 = ds / "images" / "tile_02.png"
    Image.new("RGB", (256, 256), (120, 80, 60)).save(img1)
    Image.new("RGB", (256, 256), (95, 110, 140)).save(img2)
    (ds / "labels" / "tile_01.txt").write_text(
        "1 0.20 0.20 0.45 0.20 0.45 0.45 0.20 0.45\n"
        "2 0.55 0.55 0.80 0.55 0.80 0.80 0.55 0.80\n",
        encoding="utf-8",
    )
    (ds / "labels" / "tile_02.txt").write_text(
        "1 0.10 0.10 0.35 0.10 0.35 0.35 0.10 0.35\n",
        encoding="utf-8",
    )

    insp = inspect_yolo_dataset(ds, verify_images=True)
    assert insp["valid"] is True
    assert insp["total_images"] == 2
    assert insp["total_annotations"] == 3
    assert insp["unique_classes_present"] == 2
    assert insp["class_distribution"]["hotspot"] == 2

    # 3. Convert YOLO-OBB annotations into class-balanced VLM training crops + ShareGPT JSONL
    vlm_out = tmp_path / "vlm_dataset"
    prep = prepare_vlm_dataset_from_yolo_obb(ds, vlm_out, max_samples_per_class=1, crop_padding=0.2, image_max_side=256)
    assert prep["ok"] is True
    assert prep["sample_count"] == 2  # balanced 1 per class across 2 classes
    assert prep["classes_covered"] == 2
    assert Path(prep["jsonl_path"]).is_file()
    assert Path(prep["dataset_info_path"]).is_file()
    rows = [json.loads(ln) for ln in Path(prep["jsonl_path"]).read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(rows) == 2 and all(Path(r["images"][0]).is_file() for r in rows)

    # 4. Evaluate precision, recall, F1, confusion matrix, hallucination rate, and compare models
    gt = [
        {"sample_id": "s1", "class_name": "hotspot"},
        {"sample_id": "s2", "class_name": "bypass_diode"},
        {"sample_id": "s3", "class_name": "clean"},
        {"sample_id": "s4", "class_name": "clean"},
    ]
    pred_vlm = [
        {"sample_id": "s1", "class_name": "hotspot"},
        {"sample_id": "s2", "class_name": "bypass_diode"},
        {"sample_id": "s3", "class_name": "clean"},
        {"sample_id": "s4", "class_name": "hotspot"},  # 1 hallucination on 2 clean samples -> 0.5
    ]
    ev_vlm = evaluate_model_predictions(pred_vlm, gt, latency_ms_samples=[42.0, 58.0], peak_vram_mb=9800.0)
    assert ev_vlm["hallucinations"] == 1
    assert ev_vlm["hallucination_rate"] == 0.5
    assert ev_vlm["micro_recall"] == 1.0
    assert ev_vlm["mean_latency_ms"] == 50.0
    assert "hotspot" in ev_vlm["per_class"] and "clean" in ev_vlm["confusion_matrix"]

    cmp_res = compare_model_evaluations([
        {"name": "qwen3_vl_r16", "kind": "vlm", "macro_f1": 0.92, "hallucination_rate": 0.04, "mean_latency_ms": 48.0, "peak_vram_mb": 9600.0},
        {"name": "yolo26m_obb", "kind": "yolo", "map50": 0.84, "hallucination_rate": 0.12, "mean_latency_ms": 14.0, "peak_vram_mb": 3200.0},
    ])
    assert cmp_res["compared_count"] == 2
    assert cmp_res["winner"]["name"] == "qwen3_vl_r16"


def test_hr119_all_13_required_executable_mcp_tools_exposed_and_rbac_guarded() -> None:
    repo = Path(__file__).resolve().parents[1]
    mcp_src = (repo / "thermoai" / "mcp_server.py").read_text(encoding="utf-8")
    exposed = set(re.findall(r"def (solarpv_[a-z0-9_]+)\(", mcp_src))
    required_13 = {
        "solarpv_get_gpu_status",
        "solarpv_list_datasets",
        "solarpv_inspect_dataset",
        "solarpv_prepare_vlm_dataset",
        "solarpv_start_vlm_training",
        "solarpv_get_training_status",
        "solarpv_get_training_metrics",
        "solarpv_stop_training",
        "solarpv_resume_training",
        "solarpv_test_model",
        "solarpv_compare_models",
        "solarpv_export_model",
        "solarpv_register_model",
    }
    missing = sorted(required_13 - exposed)
    assert not missing, f"Missing required executable MCP tools: {missing}"
    assert "lora_rank" in mcp_src and "freeze_vision_tower" in mcp_src and "image_max_pixels" in mcp_src
    assert "resume_from_checkpoint" in mcp_src
    assert required_role_for_request("GET", "/api/v1/system/gpu-status") == "operator"
