"""End-to-end regression guards for v2.9.68.10 (cp0121) — HR-121 Fix Lr0 Crash, Remote MCP Save/Lock Policy & 84-Tool Full App Control."""
from __future__ import annotations

from pathlib import Path
import re

from thermoai.auth import required_role_for_request
from thermoai.mcp_server import resolve_mcp_auto_approve_policy
from thermoai.settings import FIELDS, SettingsStore, coerce
from thermoai.store import SQLiteStore
from thermoai.training_scheduler import TrainingSchedulerService


def test_hr121_sequential_scheduler_emits_only_valid_training_settings_no_lr0_crash(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    sched = TrainingSchedulerService(
        app_home=app_home,
        store=store,
        settings=None,
        start_training_fn=lambda _r: {"job_id": "j1"},
        cancel_job_fn=lambda _j: {"status": "cancelled"},
    )
    req = sched._build_train_request(
        {
            "label": "Poly Stage",
            "technology_filter": "poly",
            "epochs": 15,
            "lr0": 0.00025,
            "freeze": 10,
            "optimizer": "AdamW",
            "lrf": 0.05,
            "warmup_epochs": 1.5,
            "patience": 10,
            "cls": 0.5,
            "mosaic": 0.25,
            "close_mosaic": 5,
        },
        {"dataset_parent": str(tmp_path), "split_strategy": "source_folder", "val_period": 1},
        chained_pt=str(tmp_path / "best.pt"),
    )
    assert req.technology_filter == "crystalline_silicon"
    assert req.params is not None
    assert "Lr0" not in req.params, "Invalid casing 'Lr0' must never be emitted (caused Unknown training setting: Lr0)"
    assert req.params["LR0"] == 0.00025
    for key, value in req.params.items():
        assert key in FIELDS["TRAINING"], f"Emitted unknown training setting key: {key}"
        coerce(FIELDS["TRAINING"][key], value)

    repo = Path(__file__).resolve().parents[1]
    tjr_src = (repo / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    assert "_tr_alias_map" in tjr_src


def test_hr121_remote_mcp_auto_approve_save_lock_policy_and_84_full_control_tools(tmp_path: Path) -> None:
    assert "McpAutoApproveMode" in FIELDS["AI_COPILOT"]
    assert "McpAllowRemoteAutoApprove" in FIELDS["AI_COPILOT"]
    sstore = SettingsStore(tmp_path / "user_settings.json")
    sstore.update({
        "AI_COPILOT": {
            "McpAutoApproveMode": "full",
            "McpUnattendedLocalAutoApprove": True,
            "McpAllowRemoteAutoApprove": True,
        }
    })
    reloaded = SettingsStore(tmp_path / "user_settings.json").get()
    assert reloaded["AI_COPILOT"]["McpAutoApproveMode"] == "full"
    assert reloaded["AI_COPILOT"]["McpAllowRemoteAutoApprove"] is True

    pol_blocked = resolve_mcp_auto_approve_policy("https://solar.example.com", settings_auto_approve=True, settings_mode="full", settings_allow_remote=False)
    assert pol_blocked["enabled"] is False and pol_blocked["reason"] == "non_loopback_blocked"

    pol_remote_locked = resolve_mcp_auto_approve_policy("https://solar.example.com", settings_auto_approve=True, settings_mode="full", settings_allow_remote=True)
    assert pol_remote_locked["enabled"] is True and pol_remote_locked["mode"] == "full" and pol_remote_locked["allow_all"] is True

    pol_local_full = resolve_mcp_auto_approve_policy("http://127.0.0.1:8765", settings_auto_approve=True, settings_mode="full", settings_allow_remote=False)
    assert pol_local_full["enabled"] is True and pol_local_full["mode"] == "full" and pol_local_full["allow_all"] is True

    assert required_role_for_request("POST", "/api/v1/system/mcp/policy") == "admin"

    repo = Path(__file__).resolve().parents[1]
    html = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert '"/api/v1/system/mcp/policy"' in html
    assert "Save & Lock Policy" in html
    assert "Allow remote systems (LAN / Tunnel / ChatGPT)" in html

    mcp_src = (repo / "thermoai" / "mcp_server.py").read_text(encoding="utf-8")
    exposed = set(re.findall(r"def (solarpv_[a-z0-9_]+)\(", mcp_src))
    for req_t in (
        "solarpv_get_settings",
        "solarpv_update_settings",
        "solarpv_get_ui_state",
        "solarpv_update_ui_state",
        "solarpv_create_project",
        "solarpv_list_models",
        "solarpv_set_active_model",
        "solarpv_save_scheduler_lists",
        "solarpv_resume_scheduler_copilot",
        "solarpv_list_vlm_rag_rules",
        "solarpv_save_vlm_rag_rule",
        "solarpv_delete_vlm_rag_rule",
        "solarpv_list_training_feedback",
        "solarpv_clear_training_feedback",
        "solarpv_run_all_tests",
        "solarpv_get_test_runner_status",
    ):
        assert req_t in exposed, f"Missing full-app MCP tool: {req_t}"
    assert len(exposed) >= 84
