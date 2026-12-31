"""Regression checks for the VLM MCP and CUDA installer additions."""
import ast
from pathlib import Path
import subprocess

import install_torch
from thermoai.embedded_mcp import REMOTE_TOOLS


def test_vlm_mcp_new_tools_are_allowlisted():
    assert {
        "solarpv_prepare_vlm_training",
        "solarpv_start_vlm_training",
        "solarpv_get_vlm_learning_insights",
        "solarpv_get_vlm_training_status", "solarpv_cancel_vlm_training",
        "solarpv_start_vlm_candidate_evaluation", "solarpv_get_vlm_candidate_evaluation",
        "solarpv_scan_micro_anomalies", "solarpv_get_batch_folder_job_status",
        "solarpv_analyze_review_crops", "solarpv_bulk_review_detections",
    } <= REMOTE_TOOLS
    assert not {"solarpv_api_request", "solarpv_head_object", "solarpv_delete_training_run", "solarpv_install_vlm_lora_deps"} & REMOTE_TOOLS


def test_remote_allowlist_matches_registered_tools():
    tree = ast.parse((Path(__file__).parents[1] / "thermoai" / "mcp_server.py").read_text(encoding="utf-8"))
    registered = {node.name for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef) and node.name.startswith("solarpv_")}
    assert REMOTE_TOOLS <= registered
    for name in ("solarpv_scan_micro_anomalies", "solarpv_start_vlm_candidate_evaluation"):
        fn = next(node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef) and node.name == name)
        assert "_approved(" in ast.unparse(fn)


def test_copilot_vlm_tools_distinguish_read_and_approved_action():
    from thermoai.ai_copilot import TOOLS, READ_ONLY_TOOLS
    names = {tool["function"]["name"] for tool in TOOLS}
    assert {"get_vlm_status", "start_vlm_candidate_evaluation"} <= names
    assert "get_vlm_status" in READ_ONLY_TOOLS
    assert "start_vlm_candidate_evaluation" not in READ_ONLY_TOOLS


def test_vlm_mcp_defaults_use_original_positive_labels():
    tree = ast.parse((Path(__file__).parents[1] / "thermoai" / "mcp_server.py").read_text(encoding="utf-8"))
    for name in ("solarpv_prepare_vlm_training", "solarpv_start_vlm_training"):
        func = next(node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef) and node.name == name)
        defaults = dict(zip([a.arg for a in func.args.args][-len(func.args.defaults):], func.args.defaults))
        assert ast.literal_eval(defaults["merge_reviewed_corpus"]) is False
        assert ast.literal_eval(defaults["local_yolo_dataset_path"]) is None
        assert "qwen2_vl" in ast.unparse(func)
        assert "'positive_only': True" in ast.unparse(func)


def test_driver_api_fallback_when_smi_omits_version(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, "NVIDIA GPU", ""))
    monkeypatch.setattr(install_torch, "_driver_api_version", lambda: "CUDA Version: 13.5")
    assert install_torch.choose_index(install_torch.detect_driver())[0] == "cu132"


def test_vision_only_repair_installs_shared_dependencies(monkeypatch, tmp_path):
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(subprocess, "run", run)
    assert install_torch.install("cu126", tmp_path / "install.log", vision_only=True) == 0
    assert "numpy<3" in calls[0] and "Pillow" in calls[0]
    assert not any(item.startswith("torch==") for item in calls[1])
    assert any(item.startswith("torchvision==") for item in calls[1])
