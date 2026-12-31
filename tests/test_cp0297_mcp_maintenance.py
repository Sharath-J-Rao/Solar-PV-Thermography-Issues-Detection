"""CP0297: explicit, bounded maintenance operations through authenticated MCP."""
from unittest.mock import Mock
import pytest
from thermoai.embedded_mcp import REMOTE_TOOLS
from thermoai.mcp_server import SolarPVMCPService

def test_cp0297_cache_clear_uses_safe_defaults_and_requires_approval():
    client = Mock()
    client.request.return_value = {"ok": True, "reclaimed_bytes": 123}
    service = SolarPVMCPService(client)
    with pytest.raises(PermissionError):
        service.clear_application_cache(confirmed=False)
    client.request.assert_not_called()
    assert service.clear_application_cache(confirmed=True)["reclaimed_bytes"] == 123
    client.request.assert_called_once_with(
        "POST", "/api/v1/system/maintenance/clear-cache",
        payload={"include_old_zips": False, "include_pip_cache": False},
        tool="clear_application_cache", sensitive=True, timeout=600.0,
    )

def test_cp0297_restart_is_confirmed_and_uses_existing_api():
    client = Mock()
    client.request.return_value = {"accepted": True}
    service = SolarPVMCPService(client)
    with pytest.raises(PermissionError):
        service.restart_backend(confirmed=False)
    client.request.assert_not_called()
    assert service.restart_backend(confirmed=True)["accepted"] is True
    client.request.assert_called_once_with("POST", "/api/v1/system/backend/restart", payload={"confirm": True}, tool="restart_backend", sensitive=True)

def test_cp0297_maintenance_read_operations_are_exposed():
    assert {"solarpv_get_storage_status", "solarpv_clear_application_cache", "solarpv_get_backend_restart_status", "solarpv_restart_backend"} <= REMOTE_TOOLS
    client = Mock()
    client.request.return_value = {"available": True}
    service = SolarPVMCPService(client)
    assert service.get_backend_restart_status()["available"] is True
    client.request.assert_called_once_with("GET", "/api/v1/system/backend/restart-status", tool="get_backend_restart_status")
    service.get_storage_status()
    client.request.assert_called_with("GET", "/api/v1/system/maintenance/storage", tool="get_storage_status", timeout=120.0)
