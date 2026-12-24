"""End-to-end verification for v2.9.68.10 (cp0126) — HR-126 Strict MCP Parent-Folder Localization & Self-Escalation Lock."""
from __future__ import annotations

import io
import json
from pathlib import Path

from thermoai.mcp_data_access import validate_mcp_request_parent_folder_jail
from thermoai.mcp_server import JSONLAuditLog, SolarPVApiClient, SolarPVMCPService


def test_hr126_mcp_full_access_strictly_localized_to_parent_folder_and_workspace(tmp_path: Path) -> None:
    app_home = tmp_path / "solarpv_home"
    app_root = tmp_path / "solarpv_app"
    parent_folder = tmp_path / "Parent_Training_Data"
    outside_folder = tmp_path / "Private_User_Documents"
    for d in (app_home, app_root, parent_folder / "Site_A", outside_folder):
        d.mkdir(parents=True, exist_ok=True)
    (outside_folder / "secret_notes.txt").write_text("do not touch", encoding="utf-8")

    settings_dict = {
        "PATHS": {
            "DataParentFolder": str(parent_folder),
        },
        "TRAINING": {
            "RunsDir": "runs/obb",
        },
    }

    # 1. Paths INSIDE DataParentFolder and app_home SUCCEED cleanly!
    validate_mcp_request_parent_folder_jail(
        app_home, app_root, settings_dict,
        method="POST", route_path="/api/v1/dataset/inspect",
        json_payload={"dataset_path": str(parent_folder / "Site_A")},
    )
    validate_mcp_request_parent_folder_jail(
        app_home, app_root, settings_dict,
        method="POST", route_path="/api/v1/train",
        json_payload={
            "dataset_parent": str(parent_folder),
            "params": {"BaseModel": "yolo26m-obb.pt"},
        },
    )
    validate_mcp_request_parent_folder_jail(
        app_home, app_root, settings_dict,
        method="POST", route_path="/api/v1/train/vlm/start",
        json_payload={"base_model": "Qwen/Qwen3-VL-8B-Instruct"},
    )
    # Updating PATHS to a subfolder INSIDE DataParentFolder succeeds:
    validate_mcp_request_parent_folder_jail(
        app_home, app_root, settings_dict,
        method="PUT", route_path="/api/v1/settings",
        json_payload={"values": {"PATHS": {"TrainingInputFolder": str(parent_folder / "Site_A")}}},
    )

    # 2. Paths OUTSIDE DataParentFolder / app_home are REJECTED with PermissionError!
    for route, bad_payload in (
        ("/api/v1/dataset/inspect", {"dataset_path": str(outside_folder)}),
        ("/api/v1/train", {"dataset_parent": str(outside_folder)}),
        ("/api/v1/detect", {"asset_path": str(outside_folder / "secret_notes.txt")}),
        ("/api/v1/train/vlm/prepare-from-yolo", {"yolo_dataset_path": str(parent_folder / "Site_A"), "output_dir": str(outside_folder / "out")}),
        ("/api/v1/models/register", {"kind": "yolo", "name": "m", "model_path": str(outside_folder / "m.pt")}),
        ("/api/v1/settings", {"values": {"PATHS": {"DataParentFolder": str(outside_folder)}}}),
        ("/api/v1/settings", {"values": {"AI_COPILOT": {"McpAutoApproveMode": "full"}}}),
    ):
        meth = "PUT" if route == "/api/v1/settings" else "POST"
        try:
            validate_mcp_request_parent_folder_jail(
                app_home, app_root, settings_dict,
                method=meth, route_path=route, json_payload=bad_payload,
            )
            raise AssertionError(f"Expected PermissionError for outside-parent-folder request on {route}: {bad_payload}")
        except PermissionError:
            pass

    # 3. Direct OS browse / policy routes are blocked for MCP clients
    for blocked_rt in ("/api/v1/browse", "/api/v1/workspace/browse", "/api/v1/system/mcp/policy", "/api/v1/backup/restore"):
        try:
            validate_mcp_request_parent_folder_jail(
                app_home, app_root, settings_dict,
                method="POST", route_path=blocked_rt, json_payload={},
            )
            raise AssertionError(f"Expected PermissionError on blocked MCP route {blocked_rt}")
        except PermissionError:
            pass


def test_hr126_mcp_client_sends_jail_header_and_blocks_client_side_policy_escape(tmp_path: Path) -> None:
    seen_headers: list[dict[str, str]] = []

    class _Resp:
        status = 200
        def read(self, _n=-1):
            return b'{"ok": true}'
        def __enter__(self):
            return self
        def __exit__(self, *_a):
            return False

    class _Opener:
        def open(self, req, timeout=30.0):
            seen_headers.append({k.lower(): v for k, v in req.header_items()})
            return _Resp()

    client = SolarPVApiClient(
        api_url="http://127.0.0.1:8765",
        audit=JSONLAuditLog(tmp_path / "audit.jsonl"),
        opener=_Opener(),
    )
    svc = SolarPVMCPService(client)
    svc.health()
    assert seen_headers[-1].get("x-solarpv-mcp-client") == "1"

    for esc_fn in (
        lambda: svc.update_settings({"AI_COPILOT": {"McpAutoApproveMode": "full"}}, confirmed=True),
        lambda: svc.api_request("POST", "/api/v1/system/mcp/policy", payload={"auto_approve_mode": "full"}, confirmed=True),
        lambda: svc.api_request("GET", "/api/v1/browse", query_params={"path": "/"}, confirmed=True),
    ):
        try:
            esc_fn()
            raise AssertionError("MCP client-side escape guard must reject policy/browse calls")
        except PermissionError:
            pass
