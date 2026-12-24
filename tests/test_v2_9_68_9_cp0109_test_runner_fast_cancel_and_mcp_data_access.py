"""Regression guards for v2.9.68.9 (cp0109) — Test Runner Window, Fast Cancel, Setup Cleanup, AFK MCP VLM Training & Startup Speed."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
import pytest

from thermoai.auth import required_role_for_request
from thermoai.mcp_data_access import build_mcp_data_inventory, read_mcp_data_metadata_file
from thermoai.mcp_server import DEFAULT_SCOPED_AUTO_APPROVE_TOOLS, resolve_mcp_auto_approve_policy
from thermoai.settings import FIELDS
from thermoai.test_runner import TestRunnerService, extract_error_summary, parse_pytest_summary
from thermoai.training_control import resolve_training_cancel_grace_seconds


def test_hr109_test_runner_executes_extracts_errors_cancels_and_blocks_shell_injection(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    app_home.mkdir()
    svc = TestRunnerService(app_root=Path(__file__).resolve().parents[1], app_home=app_home)

    with pytest.raises(ValueError, match="disallowed"):
        svc.start("full_pytest", filter_expr="foo; rm -rf /")
    with pytest.raises(ValueError, match="disallowed"):
        svc.start("full_pytest", filter_expr="../secrets")

    fake_pytest_script = (
        "print('..F\\n"
        "=================================== FAILURES ===================================\\n"
        "______________________________ test_demo_failure _______________________________\\n"
        "E   AssertionError: expected 1 == 2\\n"
        "=========================== short test summary info ============================\\n"
        "FAILED tests/test_demo.py::test_demo_failure - AssertionError: expected 1 == 2\\n"
        "1 failed, 2 passed, 1 skipped in 0.12s')"
    )
    svc.start("full_pytest", custom_commands=[("Sim Fail", [sys.executable, "-c", fake_pytest_script])])
    deadline = time.monotonic() + 5.0
    st = svc.get_status()["run"]
    while time.monotonic() < deadline and st["status"] == "running":
        time.sleep(0.05)
        st = svc.get_status()["run"]
    assert st["status"] == "failed"
    assert st["counts"]["passed"] == 2
    assert st["counts"]["failed"] == 1
    assert st["counts"]["skipped"] == 1
    assert "AssertionError: expected 1 == 2" in st["error_summary"]
    assert "FAILED tests/test_demo.py::test_demo_failure" in st["error_summary"]

    svc.start("full_pytest", custom_commands=[("Sleep", [sys.executable, "-c", "import time; time.sleep(30)"])])
    time.sleep(0.15)
    t_stop = time.monotonic()
    svc.stop()
    deadline2 = time.monotonic() + 4.0
    st2 = svc.get_status()["run"]
    while time.monotonic() < deadline2 and st2["status"] == "running":
        time.sleep(0.05)
        st2 = svc.get_status()["run"]
    assert st2["status"] == "stopped"
    assert (time.monotonic() - t_stop) < 4.0
    svc.shutdown()


def test_hr109_mcp_parent_folder_yolo_vlm_data_and_afk_auto_approve(tmp_path: Path, monkeypatch) -> None:
    app_home = tmp_path / "app_home"
    app_home.mkdir()
    parent_data = tmp_path / "MySolarData"
    yolo_ds = parent_data / "yolo_train" / "site_poly_a"
    (yolo_ds / "images").mkdir(parents=True)
    (yolo_ds / "labels").mkdir(parents=True)
    (yolo_ds / "images" / "tile_01.png").write_bytes(b"png")
    (yolo_ds / "labels" / "tile_01.txt").write_text("1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n", encoding="utf-8")
    (yolo_ds / "data.yaml").write_text("path: .\ntrain: images\nval: images\nnc: 41\n", encoding="utf-8")

    vlm_dir = parent_data / "vlm_sft"
    vlm_dir.mkdir(parents=True)
    (vlm_dir / "qwen3_sft.jsonl").write_text(json.dumps({"messages": [{"role": "user", "content": "classify"}]}) + "\n", encoding="utf-8")
    (vlm_dir / "site_rules.json").write_text("[]", encoding="utf-8")
    (parent_data / "best_poly.pt").write_bytes(b"pt-bytes")
    (parent_data / ".env").write_text("SOLARPV_API_TOKEN=secret\n", encoding="utf-8")

    # Settings schema exposes DataParentFolder, VlmTrainingDataFolder & McpUnattendedLocalAutoApprove
    assert "DataParentFolder" in FIELDS["PATHS"]
    assert "VlmTrainingDataFolder" in FIELDS["PATHS"]
    assert "McpUnattendedLocalAutoApprove" in FIELDS["AI_COPILOT"]

    # AFK auto-approve policy on loopback enables VLM training tools when Settings toggle is ON,
    # and strictly blocks non-loopback/remote URLs!
    monkeypatch.delenv("SOLARPV_MCP_AUTO_APPROVE", raising=False)
    monkeypatch.delenv("SOLARPV_MCP_AUTO_APPROVE_TOOLS", raising=False)
    pol_local = resolve_mcp_auto_approve_policy("http://127.0.0.1:8765", settings_auto_approve=True)
    assert pol_local["enabled"] is True and pol_local["mode"] == "scoped"
    for req_tool in ("start_vlm_training", "prepare_vlm_training", "build_vlm_ollama_model", "install_vlm_lora_deps", "start_training"):
        assert req_tool in pol_local["allowed_tools"]
        assert req_tool in DEFAULT_SCOPED_AUTO_APPROVE_TOOLS
    pol_remote = resolve_mcp_auto_approve_policy("https://solar.example.com", settings_auto_approve=True)
    assert pol_remote["enabled"] is False and pol_remote["reason"] == "non_loopback_blocked"

    settings_doc = {
        "PATHS": {
            "DataParentFolder": str(parent_data),
            "TrainingInputFolder": str(parent_data / "yolo_train"),
            "VlmTrainingDataFolder": str(vlm_dir),
        }
    }
    inv = build_mcp_data_inventory(app_home, settings_doc, folder_key="all", max_depth=4)
    assert inv["folders"]["data_parent"]["accessible"] is True
    assert inv["folders"]["vlm_training_data"]["accessible"] is True
    assert any(d["name"] == "site_poly_a" and d["image_count"] == 1 and d["label_count"] == 1 for d in inv["yolo_datasets"])
    assert any(v["name"] == "qwen3_sft.jsonl" and v["kind"] == "vlm_jsonl" for v in inv["vlm_datasets"])
    assert any(m["name"] == "best_poly.pt" for m in inv["models"])

    browsed = build_mcp_data_inventory(app_home, settings_doc, folder_key="data_parent", subpath="")
    names = [e["name"] for e in browsed["browse"]["entries"]]
    assert "yolo_train" in names and "vlm_sft" in names and ".env" not in names

    meta = read_mcp_data_metadata_file(app_home, settings_doc, folder_key="vlm_training_data", relative_path="qwen3_sft.jsonl")
    assert "classify" in meta["content"]
    with pytest.raises(PermissionError):
        read_mcp_data_metadata_file(app_home, settings_doc, folder_key="data_parent", relative_path=".env")
    with pytest.raises(ValueError):
        read_mcp_data_metadata_file(app_home, settings_doc, folder_key="vlm_training_data", relative_path="../best_poly.pt")


def test_hr109_setup_cleanup_fast_cancel_startup_speed_rbac_mcp_and_ci(monkeypatch) -> None:
    root = Path(__file__).resolve().parents[1]

    monkeypatch.delenv("SOLARPV_TRAINING_CANCEL_GRACE_SECONDS", raising=False)
    assert resolve_training_cancel_grace_seconds() == 5.0

    assert required_role_for_request("GET", "/api/v1/system/test-runner/status") == "admin"
    assert required_role_for_request("POST", "/api/v1/system/test-runner/start") == "admin"
    assert required_role_for_request("POST", "/api/v1/system/mcp-data/inventory") == "operator"
    assert required_role_for_request("POST", "/api/v1/system/mcp-data/read-file") == "operator"

    mcp_src = (root / "thermoai/mcp_server.py").read_text(encoding="utf-8")
    for tool_name in (
        "def solarpv_get_training_and_vlm_data_inventory(",
        "def solarpv_browse_configured_data_folder(",
        "def solarpv_read_data_metadata_file(",
        "def solarpv_prepare_vlm_training(",
        "def solarpv_start_vlm_training(",
        "def solarpv_build_vlm_ollama_model(",
        "def solarpv_cancel_vlm_training(",
        "def solarpv_install_vlm_lora_deps(",
        "def solarpv_get_vlm_learning_insights(",
    ):
        assert tool_name in mcp_src, f"Missing MCP tool {tool_name}"
    assert 'getattr(client_obj, "base_url", "")' in mcp_src

    bat_src = (root / "Launch_Solar_PV_Thermography_Detection_App.bat").read_text(encoding="utf-8")
    assert 'set "APP_CHECKPOINT=cp' in bat_src
    assert 'startup_ready_v%APP_VERSION%_%APP_CHECKPOINT%_rev%RUNTIME_DEPS_REV%.txt' in bat_src
    assert '%%~zL GEQ 10485760' in bat_src

    ps_src = (root / "Install_Application_Source.ps1").read_text(encoding="utf-8")
    assert "[System.IO.File]::Copy($item.FullName, $target, $true)" in ps_src

    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "0. Run Mode & 24GB GPU Presets" not in html
    assert "function TestRunnerWindow(" in html
    assert 'children: "Run Tests"' in html
    assert '?window=test_runner' in html
    assert 'Copy Errors Only' in html

    pyp = (root / "pyproject.toml").read_text(encoding="utf-8")
    ci = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    for mod in ("thermoai/test_runner.py", "thermoai/mcp_data_access.py"):
        assert mod in pyp and mod in ci

    assert parse_pytest_summary("174 passed, 4 skipped in 2.34s")["passed"] == 174
    assert "AssertionError" in extract_error_summary("ok\nTraceback (most recent call last):\n  x\nAssertionError: boom\n")
