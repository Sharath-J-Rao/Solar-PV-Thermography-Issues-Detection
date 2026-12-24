"""End-to-end verification for v2.9.68.10 (cp0122) — HR-122 Full Edit/Write MCP Autonomy (Gated Strictly to Full Connector Mode) & PUT/Query Fix."""
from __future__ import annotations

import io
import json
from pathlib import Path
import re

from thermoai.auth import required_role_for_request
from thermoai.mcp_data_access import read_mcp_source_file, write_mcp_data_file, write_mcp_source_file
from thermoai.mcp_server import JSONLAuditLog, SolarPVApiClient, SolarPVMCPService, resolve_mcp_auto_approve_policy
from thermoai.training_scheduler import _sanitize_run_item


class _FakeResponse:
    def __init__(self, body: dict, status: int = 200) -> None:
        self.status = status
        self._buf = io.BytesIO(json.dumps(body).encode("utf-8"))

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_hr122_api_client_put_patch_query_params_and_scheduler_tech_alias(tmp_path: Path) -> None:
    seen: list[tuple[str, str, dict | None]] = []

    class _FakeOpener:
        def open(self, req, timeout=8.0):
            body = json.loads(req.data.decode("utf-8")) if req.data else None
            seen.append((req.get_method(), req.full_url, body))
            return _FakeResponse({"ok": True, "echo_method": req.get_method()})

    client = SolarPVApiClient(
        api_url="http://127.0.0.1:8765",
        audit=JSONLAuditLog(tmp_path / "audit.jsonl"),
        opener=_FakeOpener(),
    )
    svc = SolarPVMCPService(client)

    r_put = svc.update_settings({"TRAINING": {"Epochs": 45, "LR0": 0.0003}}, confirmed=True)
    assert r_put["ok"] is True
    assert seen[-1][0] == "PUT" and seen[-1][1].endswith("/api/v1/settings")

    r_rag = svc.list_vlm_rag_rules(project_id="proj-abc")
    assert r_rag["ok"] is True
    assert seen[-1][0] == "GET" and seen[-1][1].endswith("/api/v1/vlm/rag/rules?project_id=proj-abc")

    r_patch = svc.api_request("PATCH", "/api/v1/projects/proj-abc", payload={"name": "Plant X"}, query_params={"sync": "1"}, confirmed=True)
    assert r_patch["ok"] is True
    assert seen[-1][0] == "PATCH" and "sync=1" in seen[-1][1]

    assert _sanitize_run_item({"label": "P", "technology_filter": "poly"}, 0)["technology_filter"] == "crystalline_silicon"
    assert _sanitize_run_item({"label": "T", "technology_filter": "thinfilm"}, 1)["technology_filter"] == "thin_film"


def test_hr122_data_and_source_full_write_safety_ast_guard_and_90_mcp_tools(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    data_dir = tmp_path / "data_parent"
    app_root = tmp_path / "repo"
    app_home.mkdir()
    data_dir.mkdir()
    app_root.mkdir()
    settings_dict = {"PATHS": {"DataParentFolder": str(data_dir)}}

    w_res = write_mcp_data_file(
        app_home, settings_dict, folder_key="data_parent", relative_path="site1/labels/t0.txt", content="1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n"
    )
    assert w_res["ok"] is True and (data_dir / "site1" / "labels" / "t0.txt").is_file()
    try:
        write_mcp_data_file(app_home, settings_dict, folder_key="data_parent", relative_path=".env", content="SECRET=1")
        raise AssertionError(".env writes must be blocked")
    except PermissionError:
        pass

    src_py = app_root / "sample_mod.py"
    src_py.write_text("VALUE = 1\n", encoding="utf-8")
    rd = read_mcp_source_file(app_root, relative_path="sample_mod.py")
    assert "VALUE = 1" in rd["content"]

    wr_ok = write_mcp_source_file(app_root, relative_path="sample_mod.py", search_text="VALUE = 1", replace_text="VALUE = 42")
    assert wr_ok["ok"] is True and src_py.read_text(encoding="utf-8") == "VALUE = 42\n"

    try:
        write_mcp_source_file(app_root, relative_path="sample_mod.py", content="def broken(:\n")
        raise AssertionError("Broken Python syntax must be refused before write")
    except ValueError as exc:
        assert "invalid Python syntax" in str(exc)
    assert src_py.read_text(encoding="utf-8") == "VALUE = 42\n"

    assert required_role_for_request("POST", "/api/v1/system/mcp-data/write-file") == "admin"
    assert required_role_for_request("POST", "/api/v1/system/mcp-source/write") == "admin"

    pol_scoped = resolve_mcp_auto_approve_policy("http://127.0.0.1:8765", settings_mode="scoped")
    assert pol_scoped["enabled"] is True and pol_scoped["allow_all"] is False
    pol_full = resolve_mcp_auto_approve_policy("http://127.0.0.1:8765", settings_mode="full")
    assert pol_full["enabled"] is True and pol_full["allow_all"] is True

    repo = Path(__file__).resolve().parents[1]
    mcp_src = (repo / "thermoai" / "mcp_server.py").read_text(encoding="utf-8")
    exposed = set(re.findall(r"def (solarpv_[a-z0-9_]+)\(", mcp_src))
    for tname in (
        "solarpv_api_request",
        "solarpv_write_data_file",
        "solarpv_read_source_file",
        "solarpv_edit_source_file",
        "solarpv_apply_settings_preset",
        "solarpv_delete_training_run",
    ):
        assert tname in exposed
    assert len(exposed) >= 90
    assert "_require_full_connector_mode" in mcp_src

    html = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "Copy Codex TOML" in html
