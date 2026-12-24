"""End-to-end verification for v2.9.68.10 (cp0125) — HR-125 Full MCP Source Edit/Create/Delete/Reload & Audit Pass #2."""
from __future__ import annotations

import io
import json
from pathlib import Path
import re

from thermoai.auth import required_role_for_request
from thermoai.mcp_data_access import (
    _MAX_MCP_WRITE_BYTES,
    delete_mcp_source_file,
    list_mcp_source_files,
    read_mcp_source_file,
    search_mcp_source,
    write_mcp_source_file,
)
from thermoai.mcp_server import JSONLAuditLog, SolarPVApiClient, SolarPVMCPService


def test_hr125_full_source_access_unblocks_secret_store_py_supports_large_html_replace_all_and_delete(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]

    # 1. Real repository files previously falsely blocked by substring 'secret'/'token'/'.env' are now accessible!
    listed_thermo = list_mcp_source_files(repo, subpath="thermoai", limit=500)
    paths_thermo = {item["relative_path"] for item in listed_thermo["files"]}
    assert "thermoai/secret_store.py" in paths_thermo, "thermoai/secret_store.py must not be falsely blocked!"
    rd_ss = read_mcp_source_file(repo, relative_path="thermoai/secret_store.py", start_line=1, end_line=80)
    assert "SecretStore" in rd_ss["content"]
    rd_env_ex = read_mcp_source_file(repo, relative_path=".env.example", start_line=1, end_line=15)
    assert rd_env_ex["ok"] is True

    # 2. Actual runtime secrets/databases remain strictly blocked!
    mock_repo = tmp_path / "repo"
    (mock_repo / "thermoai").mkdir(parents=True)
    (mock_repo / ".env").write_text("SOLARPV_API_TOKEN=secret\n", encoding="utf-8")
    (mock_repo / ".ai_api_key.enc").write_text("ENC", encoding="utf-8")
    (mock_repo / "app.sqlite3").write_text("DB", encoding="utf-8")
    for forbidden in (".env", ".ai_api_key.enc", "app.sqlite3", "user_settings.json"):
        try:
            write_mcp_source_file(mock_repo, relative_path=forbidden, content="x")
            raise AssertionError(f"Must block writing sensitive file {forbidden}")
        except PermissionError:
            pass

    # 3. Full source create -> replace_all patch -> large (>1.7 MiB index.html-scale) search/write -> delete lifecycle
    assert _MAX_MCP_WRITE_BYTES >= 8 * 1024 * 1024
    created = write_mcp_source_file(
        mock_repo,
        relative_path="thermoai/new_helper.py",
        content=" FLAG = 'old'\nFLAG_2 = 'old'\n".lstrip(),
    )
    assert created["ok"] is True and created["mode"] == "overwrite"

    patched_all = write_mcp_source_file(
        mock_repo,
        relative_path="thermoai/new_helper.py",
        search_text="'old'",
        replace_text="'new'",
        replace_all=True,
    )
    assert patched_all["mode"] == "patch_all" and patched_all["replacements"] == 2
    assert (mock_repo / "thermoai" / "new_helper.py").read_text(encoding="utf-8").count("'new'") == 2

    deleted = delete_mcp_source_file(mock_repo, relative_path="thermoai/new_helper.py")
    assert deleted["ok"] is True and not (mock_repo / "thermoai" / "new_helper.py").exists()

    # Verify 1.63 MiB thermoai/web/index.html is searchable via search_mcp_source!
    found_html = search_mcp_source(repo, query="Save & Lock Policy", subpath="thermoai/web", max_matches=5)
    assert found_html["count"] >= 1


def test_hr125_mcp_long_timeouts_reload_workers_hosted_full_policy_and_98_tools(tmp_path: Path) -> None:
    observed_timeouts: list[float] = []

    class _Resp:
        status = 200
        def read(self, _n=-1):
            return b'{"ok": true}'
        def __enter__(self):
            return self
        def __exit__(self, *_a):
            return False

    class _Opener:
        def open(self, _req, timeout=8.0):
            observed_timeouts.append(float(timeout))
            return _Resp()

    client = SolarPVApiClient(
        api_url="http://127.0.0.1:8765",
        timeout=30.0,
        audit=JSONLAuditLog(tmp_path / "audit.jsonl"),
        opener=_Opener(),
    )
    svc = SolarPVMCPService(client)
    svc.inspect_dataset("/data/ds")
    assert observed_timeouts[-1] >= 300.0, "Heavy dataset/VLM/export routes must receive >=300s timeout"
    svc.reload_workers(force=False, confirmed=True)

    assert required_role_for_request("POST", "/api/v1/system/mcp-source/delete") == "admin"
    assert required_role_for_request("POST", "/api/v1/system/mcp-source/reload-workers") == "admin"

    repo = Path(__file__).resolve().parents[1]
    mcp_src = (repo / "thermoai" / "mcp_server.py").read_text(encoding="utf-8")
    exposed = set(re.findall(r"def (solarpv_[a-z0-9_]+)\(", mcp_src))
    assert "solarpv_delete_source_file" in exposed
    assert "solarpv_reload_workers" in exposed
    assert len(exposed) >= 98
    assert "solarpv_project_maintenance" in exposed

    vt_src = (repo / "thermoai" / "vlm_trainer.py").read_text(encoding="utf-8")
    assert not any("assert " in ln and ".stdout" in ln for ln in vt_src.splitlines())
