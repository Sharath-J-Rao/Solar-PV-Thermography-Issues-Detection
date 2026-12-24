"""End-to-end verification for v2.9.68.10 (cp0123) — HR-123 Full Parent-Folder Data Access (.geojson/.yaml/delete) + Error Diagnosis & Source Self-Healing MCP Loop."""
from __future__ import annotations

import json
from pathlib import Path
import re

from thermoai.auth import required_role_for_request
from thermoai.mcp_data_access import (
    build_mcp_data_inventory,
    delete_mcp_data_file,
    list_mcp_source_files,
    read_mcp_data_metadata_file,
    read_mcp_source_file,
    search_mcp_source,
    write_mcp_data_file,
    write_mcp_source_file,
)


def test_hr123_parent_folder_geojson_yaml_full_crud_and_self_healing_source_search_patch(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    parent_data = tmp_path / "Training_Parent"
    repo_root = tmp_path / "app_repo"
    app_home.mkdir()
    (parent_data / "site_alpha").mkdir(parents=True)
    (repo_root / "thermoai").mkdir(parents=True)

    settings_dict = {"PATHS": {"DataParentFolder": str(parent_data)}}

    # 1. Parent folder full data access: write, discover, read, and delete .geojson + data.yaml
    gj_payload = json.dumps({"type": "FeatureCollection", "features": []})
    w_gj = write_mcp_data_file(app_home, settings_dict, folder_key="data_parent", relative_path="site_alpha/defects.geojson", content=gj_payload)
    assert w_gj["ok"] is True

    w_yml = write_mcp_data_file(app_home, settings_dict, folder_key="data_parent", relative_path="site_alpha/data.yaml", content="nc: 41\n")
    assert w_yml["ok"] is True

    inv = build_mcp_data_inventory(app_home, settings_dict, folder_key="data_parent", subpath="site_alpha")
    assert inv["folders"]["data_parent"]["accessible"] is True
    assert any(e["name"] == "defects.geojson" and e["readable_metadata"] is True for e in inv["browse"]["entries"])

    rd_gj = read_mcp_data_metadata_file(app_home, settings_dict, folder_key="data_parent", relative_path="site_alpha/defects.geojson")
    assert "FeatureCollection" in rd_gj["content"]

    del_gj = delete_mcp_data_file(app_home, settings_dict, folder_key="data_parent", relative_path="site_alpha/defects.geojson")
    assert del_gj["ok"] is True and not (parent_data / "site_alpha" / "defects.geojson").exists()

    # 2. Error-driven self-healing loop: list -> search -> read -> AST-validated patch
    mod_p = repo_root / "thermoai" / "demo_fix.py"
    mod_p.write_text('def calc_lr():\n    return {"Lr0": 0.01}\n', encoding="utf-8")

    listed = list_mcp_source_files(repo_root, subpath="thermoai")
    assert any(f["relative_path"] == "thermoai/demo_fix.py" for f in listed["files"])

    found = search_mcp_source(repo_root, query="Lr0", subpath="thermoai")
    assert found["count"] == 1 and found["matches"][0]["line"] == 2

    read_out = read_mcp_source_file(repo_root, relative_path="thermoai/demo_fix.py", start_line=1, end_line=10)
    assert '"Lr0"' in read_out["content"]

    patched = write_mcp_source_file(repo_root, relative_path="thermoai/demo_fix.py", search_text='"Lr0"', replace_text='"LR0"')
    assert patched["ok"] is True and '"LR0"' in mod_p.read_text(encoding="utf-8")


def test_hr123_96_mcp_tools_rbac_remote_tunnel_test_unlock_and_antigravity_serverurl() -> None:
    assert required_role_for_request("POST", "/api/v1/system/mcp-data/delete-file") == "admin"
    assert required_role_for_request("POST", "/api/v1/system/mcp-source/list") == "admin"
    assert required_role_for_request("POST", "/api/v1/system/mcp-source/search") == "admin"

    repo = Path(__file__).resolve().parents[1]
    mcp_src = (repo / "thermoai" / "mcp_server.py").read_text(encoding="utf-8")
    exposed = set(re.findall(r"def (solarpv_[a-z0-9_]+)\(", mcp_src))
    for req_t in (
        "solarpv_delete_data_file",
        "solarpv_list_source_files",
        "solarpv_search_source",
        "solarpv_get_system_logs",
        "solarpv_get_worker_logs",
        "solarpv_get_training_log",
    ):
        assert req_t in exposed, f"Missing MCP tool: {req_t}"
    assert len(exposed) >= 96

    si_src = (repo / "thermoai" / "routes" / "system_integrations.py").read_text(encoding="utf-8")
    assert '"serverUrl":' in si_src and '"remote_http_config":' in si_src
