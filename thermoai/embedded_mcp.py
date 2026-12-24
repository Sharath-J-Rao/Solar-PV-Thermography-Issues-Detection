"""Desktop-hosted MCP endpoint: authenticated by the parent API middleware."""
from __future__ import annotations
import hmac
from contextlib import asynccontextmanager
from typing import Any

# Explicitly expose project, source and YOLO operations, not arbitrary REST or deletion.
REMOTE_TOOLS = frozenset({
    'solarpv_health', 'solarpv_get_mcp_policy', 'solarpv_get_saved_workspace_status',
    'solarpv_list_training_runs', 'solarpv_get_live_training_metrics', 'solarpv_get_training_metrics',
    'solarpv_list_projects', 'solarpv_get_project_summary', 'solarpv_get_accelerator_queue',
    'solarpv_list_datasets', 'solarpv_list_jobs', 'solarpv_get_job_status',
    'solarpv_get_training_and_vlm_data_inventory', 'solarpv_browse_configured_data_folder',
    'solarpv_read_data_metadata_file', 'solarpv_get_gpu_status', 'solarpv_inspect_dataset',
    'solarpv_get_training_status', 'solarpv_start_training', 'solarpv_resume_training',
    'solarpv_pause_job', 'solarpv_resume_job', 'solarpv_cancel_job',
    'solarpv_get_scheduler_status', 'solarpv_add_scheduler_run', 'solarpv_start_training_scheduler',
    'solarpv_stop_training_scheduler', 'solarpv_skip_scheduler_run', 'solarpv_save_scheduler_lists',
    'solarpv_list_models', 'solarpv_test_model', 'solarpv_compare_models', 'solarpv_get_settings',
    'solarpv_update_settings', 'solarpv_list_source_files', 'solarpv_search_source',
    'solarpv_read_source_file', 'solarpv_edit_source_file', 'solarpv_get_training_log',
    'solarpv_get_worker_logs', 'solarpv_get_test_runner_status',
    'solarpv_project_maintenance', 'solarpv_write_data_file', 'solarpv_set_active_model',
    'solarpv_get_ui_state', 'solarpv_update_ui_state', 'solarpv_register_model',
})


def remote_mcp_status(authorization: str, token: str, settings: dict[str, Any]) -> int:
    """Fail closed on missing credentials or explicit local administrator opt-in."""
    scheme, _, supplied = str(authorization or '').partition(' ')
    if len(token) < 32 or scheme.casefold() != 'bearer' or not hmac.compare_digest(supplied.strip(), token):
        return 401
    ai = settings.get('AI_COPILOT') or {}
    if str(ai.get('McpAutoApproveMode') or '').strip().casefold() != 'full' or ai.get('McpAllowRemoteAutoApprove') is not True:
        return 403
    return 200


class EmbeddedMCPRoute:
    """Forward only MCP requests; never accept requests before lifespan startup."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        from starlette.responses import JSONResponse
        target = getattr(self.app.state, 'embedded_mcp_http', None)
        if target is None:
            await JSONResponse({'detail': 'MCP SDK is not available or is not initialized.'}, status_code=503)(scope, receive, send)
            return
        await target(scope, receive, send)


@asynccontextmanager
async def embedded_mcp_lifespan(app):
    """Mount the existing MCP tool service without a second public server or process."""
    from .mcp_server import create_mcp_server, SolarPVApiClient, SolarPVMCPService
    from mcp.server.transport_security import TransportSecuritySettings
    port = int(app.state.local_port)
    server = create_mcp_server(SolarPVMCPService(SolarPVApiClient(api_url=f'http://127.0.0.1:{port}', token='')), port=port, stateless_http=True)
    # Parent middleware already validates actual tunnel hosts, Origin and the bearer token.
    # Avoid the SDK's localhost-only duplicate host check, not the parent security check.
    server.settings.transport_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    server.settings.json_response = True
    for tool in await server.list_tools():
        if tool.name not in REMOTE_TOOLS:
            server.remove_tool(tool.name)
    app.state.embedded_mcp_http = server.streamable_http_app()
    try:
        async with server.session_manager.run():
            yield
    finally:
        app.state.embedded_mcp_http = None
