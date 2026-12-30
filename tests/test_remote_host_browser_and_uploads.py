"""Robust tests for remote Host Workstation browse RBAC, UI contracts, and upload feedback."""
from __future__ import annotations

from pathlib import Path

from thermoai.auth import required_role_for_request, role_allows


def test_remote_host_browser_rbac_and_ui_contract() -> None:
    for route in ("/api/v1/workspace/browse", "/api/v1/hosted/files"):
        role = required_role_for_request("GET", route)
        assert role == "operator"
        assert role_allows("viewer", role) is False
        assert role_allows("reviewer", role) is False
        assert role_allows("operator", role) is True
        assert role_allows("admin", role) is True

    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'await get("/api/v1/workspace/browse' not in html
    assert 'api("/api/v1/workspace/browse"' in html
    assert "formatBytesHuman(" in html
    assert 'assetLabel: "Orthomosaic"' in html
    assert 'assetLabel: "Raw Thermal Images ZIP"' in html
    assert 'assetLabel: "Training Dataset Folder"' in html

    cu_src = (root / "thermoai" / "routes" / "chunked_uploads.py").read_text(encoding="utf-8")
    assert '".yaml"' in cu_src and '".yml"' in cu_src
