"""Desktop-hosted MCP endpoint: authenticated by the parent API middleware."""
from __future__ import annotations
import hmac
from contextlib import asynccontextmanager
from typing import Any

# Explicitly expose project, source and YOLO operations, not arbitrary REST or deletion.
REMOTE_TOOLS = frozenset({
    'solarpv_health', 'solarpv_get_mcp_policy', 'solarpv_get_saved_workspace_status',
    'solarpv_list_training_runs', 'solarpv_get_live_training_metrics', 'solarpv_get_training_metrics',
    'solarpv_list_projects', 'solarpv_create_project', 'solarpv_get_project_summary', 'solarpv_get_accelerator_queue',
    'solarpv_list_datasets', 'solarpv_list_jobs', 'solarpv_get_job_status',
    'solarpv_get_training_and_vlm_data_inventory', 'solarpv_browse_configured_data_folder',
    'solarpv_read_data_metadata_file', 'solarpv_write_data_file', 'solarpv_delete_data_file',
    'solarpv_get_gpu_status', 'solarpv_inspect_dataset',
    'solarpv_start_make_data', 'solarpv_start_batch_make_data', 'solarpv_train_from_make_data_job',
    'solarpv_prepare_vlm_training', 'solarpv_start_vlm_training', 'solarpv_get_vlm_learning_insights',
    'solarpv_get_training_status', 'solarpv_start_training', 'solarpv_stop_training', 'solarpv_resume_training',
    'solarpv_start_inference', 'solarpv_start_batch_folder_detection', 'solarpv_get_inference_summary', 'solarpv_list_detections',
    'solarpv_pause_job', 'solarpv_resume_job', 'solarpv_cancel_job',
    'solarpv_get_scheduler_status', 'solarpv_add_scheduler_run', 'solarpv_start_training_scheduler',
    'solarpv_stop_training_scheduler', 'solarpv_skip_scheduler_run', 'solarpv_save_scheduler_lists',
    'solarpv_intervene_scheduler_copilot', 'solarpv_resume_scheduler_copilot',
    'solarpv_list_models', 'solarpv_test_model', 'solarpv_compare_models', 'solarpv_export_model',
    'solarpv_set_active_model', 'solarpv_register_model',
    'solarpv_get_settings', 'solarpv_update_settings', 'solarpv_get_ui_state', 'solarpv_update_ui_state',
    'solarpv_list_source_files', 'solarpv_search_source', 'solarpv_read_source_file',
    'solarpv_edit_source_file', 'solarpv_delete_source_file', 'solarpv_reload_workers',
    'solarpv_project_maintenance', 'solarpv_run_all_tests', 'solarpv_get_test_runner_status',
    'solarpv_get_system_logs', 'solarpv_get_training_log', 'solarpv_get_worker_logs',
    'solarpv_list_vlm_rag_rules', 'solarpv_save_vlm_rag_rule', 'solarpv_delete_vlm_rag_rule',
    'solarpv_list_training_feedback', 'solarpv_clear_training_feedback',
    'solarpv_get_storage_status', 'solarpv_clear_application_cache', 'solarpv_get_qgis_transfer_status',
    'solarpv_get_backend_restart_status', 'solarpv_restart_backend',
    # Explicitly expose registered, approval-gated workflow tools to remote clients.
    'solarpv_get_vlm_candidate_evaluation', 'solarpv_start_vlm_candidate_evaluation',
    'solarpv_get_vlm_training_status', 'solarpv_cancel_vlm_training',
    'solarpv_prepare_vlm_dataset', 'solarpv_build_vlm_ollama_model',
    'solarpv_get_active_batch_folder_job', 'solarpv_get_batch_folder_job_status',
    'solarpv_cancel_batch_folder_job', 'solarpv_detect_from_training_job',
    'solarpv_get_missed_diagnostics_log', 'solarpv_analyze_review_crops',
    'solarpv_list_visual_patterns', 'solarpv_save_visual_pattern',
    'solarpv_bulk_review_detections', 'solarpv_reclassify_detection',
    'solarpv_batch_reclassify_detections', 'solarpv_add_detection', 'solarpv_remove_detection',
    'solarpv_ai_training_recommendation', 'solarpv_start_ai_recommended_training',
    'solarpv_compare_ai_experiments', 'solarpv_apply_settings_preset',
    'solarpv_scan_micro_anomalies',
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


def _with_keepalive_headers(raw_headers: list[tuple[bytes, bytes]] | None) -> list[tuple[bytes, bytes]]:
    """REV33-MCP-01: Ensure reverse proxies (Caddy/Nginx/Cloudflare Tunnel) disable response buffering on /mcp."""
    headers = list(raw_headers or [])
    present = {k.lower() for k, _ in headers}
    if b"x-accel-buffering" not in present:
        headers.append((b"x-accel-buffering", b"no"))
    if b"cache-control" not in present:
        headers.append((b"cache-control", b"no-cache, no-transform"))
    return headers


class EmbeddedMCPRoute:
    """Forward only MCP requests with proxy-safe no-buffering headers; never accept requests before lifespan startup."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        from starlette.responses import JSONResponse
        target = getattr(self.app.state, 'embedded_mcp_http', None)
        if target is None:
            await JSONResponse({'detail': 'MCP SDK is not available or is not initialized.'}, status_code=503)(scope, receive, send)
            return

        async def _send_with_keepalive(message):
            if message.get("type") == "http.response.start":
                message = {**message, "headers": _with_keepalive_headers(message.get("headers"))}
            await send(message)

        await target(scope, receive, _send_with_keepalive)


@asynccontextmanager
async def embedded_mcp_lifespan(app):
    """Mount the existing MCP tool service without a second public server or process."""
    import os
    from .mcp_server import create_mcp_server, SolarPVApiClient, SolarPVMCPService
    from mcp.server.transport_security import TransportSecuritySettings
    port = int(app.state.local_port)
    try:
        emb_timeout = max(5.0, min(600.0, float(os.environ.get("SOLARPV_MCP_API_TIMEOUT", "60.0") or "60.0")))
    except ValueError:
        emb_timeout = 60.0
    server = create_mcp_server(
        SolarPVMCPService(SolarPVApiClient(api_url=f'http://127.0.0.1:{port}', token='', timeout=emb_timeout)),
        port=port,
        stateless_http=True,
    )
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
