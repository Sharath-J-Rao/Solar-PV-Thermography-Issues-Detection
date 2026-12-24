"""Project-wide maintenance, checkpoint preservation and remote MCP publication."""
import hashlib
from pathlib import Path

import pytest

from thermoai.embedded_mcp import REMOTE_TOOLS, remote_mcp_status
from thermoai.project_maintenance import project_file_operation, resolve_project_checkpoint


def test_project_source_edit_and_conflict(tmp_path):
    src = tmp_path / "training.py"
    src.write_text("value = 1\n", encoding="utf-8")
    original = src.read_bytes()
    current = project_file_operation(tmp_path, {"operation": "stat", "relative_path": "training.py"})
    assert current["sha256"] == hashlib.sha256(original).hexdigest()
    report = project_file_operation(tmp_path, {"operation": "patch", "relative_path": "training.py", "search_text": "value = 1", "replace_text": "value = 2", "expected_sha256": current["sha256"]})
    assert (tmp_path / report["backup"]).read_bytes() == original
    assert src.read_text() == "value = 2\n"
    with pytest.raises(FileExistsError):
        project_file_operation(tmp_path, {"operation": "write", "relative_path": "training.py", "text": "value = 3\n", "expected_sha256": current["sha256"]})
    with pytest.raises(SyntaxError):
        project_file_operation(tmp_path, {"operation": "write", "relative_path": "training.py", "text": "def (", "expected_sha256": report["sha256"]})
    assert src.read_text() == "value = 2\n"


def test_copy_existing_checkpoint_preserves_original_and_refuses_active_run(tmp_path):
    (tmp_path / "best.pt").write_bytes(b"original checkpoint")
    (tmp_path / "candidate.pt").write_bytes(b"new checkpoint")
    expected = hashlib.sha256(b"original checkpoint").hexdigest()
    request = {"operation": "copy", "relative_path": "best.pt", "source_relative_path": "candidate.pt", "expected_sha256": expected}
    with pytest.raises(BlockingIOError):
        project_file_operation(tmp_path, request, busy=lambda: True)
    result = project_file_operation(tmp_path, request)
    assert (tmp_path / result["backup"]).read_bytes() == b"original checkpoint"
    assert (tmp_path / "candidate.pt").read_bytes() == (tmp_path / "best.pt").read_bytes()
    assert resolve_project_checkpoint(tmp_path, "candidate.pt") == tmp_path / "candidate.pt"
    (tmp_path / "empty.pt").touch()
    with pytest.raises(ValueError):
        resolve_project_checkpoint(tmp_path, "empty.pt")


@pytest.mark.parametrize("relative", ["../outside", "C:/Windows/x", "file.txt:stream", ".env", "Files/venv/x.py", "app.sqlite3", "CON"])
def test_project_maintenance_rejects_escape_and_protected_files(tmp_path, relative):
    with pytest.raises(PermissionError):
        project_file_operation(tmp_path, {"operation": "write", "relative_path": relative, "text": "x", "expected_sha256": "missing"})


def test_remote_maintenance_tools_require_explicit_policy():
    assert {"solarpv_project_maintenance", "solarpv_write_data_file", "solarpv_set_active_model", "solarpv_edit_source_file"} <= REMOTE_TOOLS
    token = "a" * 48
    assert remote_mcp_status(f"Bearer {token}", token, {}) == 403
    config = {"AI_COPILOT": {"McpAutoApproveMode": "full", "McpAllowRemoteAutoApprove": True}}
    assert remote_mcp_status("Bearer incorrect", token, config) == 401
    assert remote_mcp_status(f"Bearer {token}", token, config) == 200


def test_scheduler_does_not_pick_uncompleted_run_weights(tmp_path):
    from thermoai.store import SQLiteStore
    from thermoai.training_scheduler import TrainingSchedulerService
    old = tmp_path / "training_runs" / "completed" / "weights"
    new = tmp_path / "training_runs" / "cancelled" / "weights"
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    (old / "best.pt").write_bytes(b"completed")
    (new / "best.pt").write_bytes(b"cancelled")
    (old.parent / "run_metadata.json").write_text('{"status":"completed"}')
    (new.parent / "run_metadata.json").write_text('{"status":"cancelled"}')
    service = TrainingSchedulerService(app_home=tmp_path, store=SQLiteStore(tmp_path / "jobs.sqlite3"), settings=None, start_training_fn=lambda _: {}, cancel_job_fn=lambda _: {})
    assert Path(service.find_latest_completed_best_pt()) == old / "best.pt"


def test_authenticated_browser_and_mcp_share_project_endpoint(tmp_path):
    from fastapi.testclient import TestClient
    from thermoai.api import create_app
    root = tmp_path / "project"
    root.mkdir()
    (root / "best.pt").write_bytes(b"nonempty test checkpoint")
    app = create_app(tmp_path / "app.sqlite3", recover_jobs=False)
    token = "b" * 48
    host = "test.trycloudflare.com"
    app.state.local_tunnel_gate.update({"active": True, "hosts": {host}, "token": token, "require_token": True})
    app.state.settings.update({"PATHS": {"DataParentFolder": str(root)}})
    route = "/api/v1/system/mcp-source/project-files"
    body = {"operation": "stat", "relative_path": "best.pt"}
    client = TestClient(app, base_url=f"https://{host}")
    auth = {"Authorization": f"Bearer {token}"}
    assert client.post(route, json=body).status_code == 401
    assert client.post(route, json=body, headers=auth).status_code == 403
    app.state.settings.update({"AI_COPILOT": {"McpAutoApproveMode": "full", "McpAllowRemoteAutoApprove": True}})
    browser = client.post(route, json=body, headers=auth)
    mcp = client.post(route, json=body, headers={**auth, "X-SolarPV-MCP-Client": "1"})
    assert browser.status_code == mcp.status_code == 200, (browser.text, mcp.text)
    assert browser.json() == mcp.json()
    result = client.post(route, json={"operation": "select_checkpoint", "relative_path": "best.pt", "purpose": "training"}, headers=auth)
    assert result.status_code == 200, result.text
    assert Path(app.state.settings.get()["TRAINING"]["BaseModel"]) == root / "best.pt"
    assert app.state.settings.get()["TRAINING"]["FineTune"] is True
