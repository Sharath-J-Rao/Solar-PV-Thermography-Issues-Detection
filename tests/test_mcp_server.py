from __future__ import annotations

import json
import urllib.error

import pytest

from thermoai.mcp_server import (
    JSONLAuditLog,
    MCPConfigurationError,
    MCPServiceError,
    SolarPVApiClient,
    SolarPVMCPService,
    _copilot_approval_message,
    _display_basename,
    _sanitize_mcp_value,
    COPILOT_ACTIONS,
    run_copilot_chat,
)


class _Response:
    status = 200

    def __init__(self, body: object):
        self.body = json.dumps(body).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit=-1):
        return self.body[:limit]


class _Opener:
    def __init__(self, responses=None, error=None):
        self.responses = list(responses or [])
        self.error = error
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        if self.error is not None:
            raise self.error
        return _Response(self.responses.pop(0))


def _service(tmp_path, responses=None, *, opener=None, api_url="http://127.0.0.1:8765", token=None):
    audit = JSONLAuditLog(tmp_path)
    client = SolarPVApiClient(api_url, token, audit=audit, opener=opener or _Opener(responses))
    return SolarPVMCPService(client), client


def test_remote_plain_http_and_remote_without_token_are_rejected(tmp_path):
    audit = JSONLAuditLog(tmp_path)
    with pytest.raises(MCPConfigurationError, match="HTTPS"):
        SolarPVApiClient("http://example.com", "x" * 40, audit=audit)
    with pytest.raises(MCPConfigurationError, match="bearer token"):
        SolarPVApiClient("https://example.com", audit=audit)


def test_health_and_project_summaries_omit_unknown_fields_and_cap_results(tmp_path):
    projects = [{"id": str(index), "name": f"Project {index}", "path": "C:/private"} for index in range(110)]
    service, _ = _service(tmp_path, [
        {"status": "ok", "version": "x", "private": "secret"}, projects,
    ])
    assert service.health() == {"status": "ok", "version": "x"}
    output = service.list_projects()
    assert len(output) == 100
    assert output[0] == {"id": "0", "name": "Project 0"}
    assert all("path" not in item for item in output)


def test_ids_are_validated_before_api_call(tmp_path):
    opener = _Opener([[]])
    service, _ = _service(tmp_path, opener=opener)
    with pytest.raises(ValueError, match="project_id"):
        service.list_datasets("../../etc")
    assert opener.requests == []


def test_training_requires_confirmation_and_logs_no_path_or_token(tmp_path):
    opener = _Opener([{"job_id": "job-123", "status": "queued", "worker_pid": 123}])
    service, client = _service(tmp_path, opener=opener, token="t" * 40)
    with pytest.raises(PermissionError, match="confirmed=true"):
        service.start_training(confirmed=False, data_yaml="C:/private/data.yaml")
    assert opener.requests == []

    result = service.start_training(confirmed=True, data_yaml="C:/private/data.yaml", epochs=10)
    assert result == {"job_id": "job-123", "status": "queued"}
    request, _ = opener.requests[0]
    assert json.loads(request.data)["data_yaml"] == "C:/private/data.yaml"
    assert request.get_header("Authorization") == "Bearer " + "t" * 40
    audit_text = (tmp_path / "logs" / "mcp_audit.jsonl").read_text(encoding="utf-8")
    assert "C:/private/data.yaml" not in audit_text
    assert "t" * 40 not in audit_text
    assert '"tool":"start_training"' in audit_text


def test_inference_requires_a_source_and_confirmation(tmp_path):
    opener = _Opener([{"job_id": "infer-1", "status": "queued"}])
    service, _ = _service(tmp_path, opener=opener)
    with pytest.raises(PermissionError):
        service.start_inference(confirmed=False, mode="orthomosaic_only", module_type="other", asset_path="x.tif")
    with pytest.raises(ValueError, match="needs asset_path"):
        service.start_inference(confirmed=True, mode="orthomosaic_only", module_type="other")
    result = service.start_inference(confirmed=True, mode="orthomosaic_only", module_type="other", asset_path="x.tif")
    assert result == {"job_id": "infer-1", "status": "queued"}
    assert len(opener.requests) == 1


def test_pause_and_resume_require_confirmation_and_use_validated_job_ids(tmp_path):
    opener = _Opener([
        {"job_id": "train-1", "status": "pause_requested", "message": "Pause requested."},
        {"job_id": "train-1", "status": "running", "message": "Resume requested."},
    ])
    service, _ = _service(tmp_path, opener=opener)
    with pytest.raises(PermissionError, match="confirmed=true"):
        service.pause_job("train-1", confirmed=False)
    with pytest.raises(PermissionError, match="confirmed=true"):
        service.resume_job("train-1", confirmed=False)
    with pytest.raises(ValueError, match="job_id"):
        service.pause_job("../bad", confirmed=True)
    assert opener.requests == []

    assert service.pause_job("train-1", confirmed=True)["status"] == "pause_requested"
    assert service.resume_job("train-1", confirmed=True)["status"] == "running"
    assert [request.full_url for request, _ in opener.requests] == [
        "http://127.0.0.1:8765/api/v1/jobs/train-1/pause",
        "http://127.0.0.1:8765/api/v1/jobs/train-1/resume",
    ]

def test_api_errors_do_not_echo_response_body_or_credentials(tmp_path):
    error = urllib.error.HTTPError(
        "http://127.0.0.1:8765/api/v1/projects", 500, "oops", {}, None
    )
    error.read = lambda *_args: b"secret path and bearer token"
    service, _ = _service(tmp_path, opener=_Opener(error=error), token="s" * 40)
    with pytest.raises(MCPServiceError) as caught:
        service.list_projects()
    assert str(caught.value) == "SolarPV API request failed with HTTP 500."
    assert "secret" not in str(caught.value)


def test_job_status_and_inference_summary_omit_errors_and_detection_payloads(tmp_path):
    service, _ = _service(tmp_path, [
        {"job_id": "j1", "status": "running", "phase": "tiles", "progress": {"percent": 20, "cancel_file": "C:/secret"}, "error": {"traceback": "private"}},
        {"id": "j1", "kind": "inference", "status": "completed", "result": {"assets": [{"detections": [1]}]}, "summary": {"detection_count": 4}},
    ])
    status = service.get_job_status("j1")
    summary = service.get_inference_summary("j1")
    assert status["progress"] == {"percent": 20}
    assert "error" not in status and "cancel_file" not in json.dumps(status)
    assert summary == {"id": "j1", "kind": "inference", "status": "completed", "summary": {"detection_count": 4}}


def test_api_response_size_is_bounded(tmp_path):
    class HugeResponse(_Response):
        def read(self, limit=-1):
            return b" " * (8 * 1024 * 1024 + 1)

    class HugeOpener(_Opener):
        def open(self, request, timeout):
            return HugeResponse({})

    service, _ = _service(tmp_path, opener=HugeOpener())
    with pytest.raises(MCPServiceError, match="size limit"):
        service.health()


def test_copilot_chat_uses_conversation_bound_api_actions_and_never_returns_tokens(tmp_path):
    import uuid

    conversation = str(uuid.uuid4())
    action_token = "a" * 32
    opener = _Opener([
        {"conversation_id": conversation, "reply": "I can pause this run.",
         "tool_results": [{"tool": "get_job", "result": {"job_id": "job-1", "status": "running"}}],
         "pending_actions": [{"token": action_token, "tool": "pause_job",
                              "arguments": {"job_id": "job-1"}, "summary": "Pause job-1"}]},
        {"tool": "pause_job", "result": {"job_id": "job-1", "status": "pause_requested"}},
        {"declined": True},
    ])
    service, client = _service(tmp_path, opener=opener)
    chat = service.copilot_chat("Pause the training run", conversation_id=conversation)
    assert chat["conversation_id"] == conversation
    assert chat["pending_actions"][0]["token"] == action_token  # internal hand-off only
    service.execute_copilot_action(action_token, conversation, action_name="pause_job")
    service.decline_copilot_action(action_token, conversation, action_name="pause_job")
    assert [request.full_url for request, _ in opener.requests] == [
        "http://127.0.0.1:8765/api/v1/train/ai/chat",
        "http://127.0.0.1:8765/api/v1/train/ai/actions/execute",
        "http://127.0.0.1:8765/api/v1/train/ai/actions/decline",
    ]
    chat_body = json.loads(opener.requests[0][0].data)
    assert chat_body["conversation_id"] == conversation
    assert chat_body["messages"] == [{"role": "user", "content": "Pause the training run"}]
    assert json.loads(opener.requests[1][0].data) == {
        "action_token": action_token, "conversation_id": conversation, "confirmed": True}
    assert action_token not in (tmp_path / "logs" / "mcp_audit.jsonl").read_text(encoding="utf-8")


def test_copilot_chat_orchestrator_executes_only_explicitly_approved_actions():
    import asyncio
    import uuid

    class _Service:
        def __init__(self):
            self.executed = []
            self.declined = []

        def copilot_chat(self, _message, *, conversation_id=None):
            conversation = conversation_id or str(uuid.uuid4())
            return {"conversation_id": conversation, "reply": "Review the action.",
                    "tool_results": [{"tool": "get_job", "result": {"job_id": "job-1", "status": "running",
                                                                            "asset_path": "C:/private/a.tif"}}],
                    "pending_actions": [
                        {"token": "b" * 32, "tool": "pause_job", "arguments": {"job_id": "job-1"}},
                        {"token": "c" * 32, "tool": "start_training", "arguments": {"dataset_parent": "C:/private/ds"}},
                    ]}

        def execute_copilot_action(self, token, conversation, *, action_name):
            self.executed.append((token, conversation, action_name))
            return {"job_id": "job-1", "status": "pause_requested", "asset_path": "C:/private/a.tif"}

        def decline_copilot_action(self, token, conversation, *, action_name):
            self.declined.append((token, conversation, action_name))
            return {"declined": True}

    async def scenario():
        service = _Service()
        prompts = []

        async def approve_first_only(prompt):
            prompts.append(prompt)
            return len(prompts) == 1

        result = await run_copilot_chat(service, "Pause the active job", None, approve_first_only)
        assert len(service.executed) == 1
        assert len(service.declined) == 1
        assert result["action_results"][0]["status"] == "executed"
        assert result["action_results"][1]["status"] == "declined"
        assert "C:/private" not in json.dumps(result)
        assert "C:/private" not in " ".join(prompts)

        async def unavailable(_prompt):
            raise RuntimeError("elicitation not supported")

        result2 = await run_copilot_chat(service, "Pause it", result["conversation_id"], unavailable)
        assert result2["action_results"][0]["status"] == "approval_unavailable"

    asyncio.run(scenario())


def test_ai_training_recommendation_is_bounded_and_start_requires_confirmation(tmp_path):
    opener = _Opener([
        {"recommendation_id": "rec-1", "status": "proposed", "requires_confirmation": True,
         "dataset_summary": {"train_image_count": 10, "data_yaml": "C:/private/data.yaml"},
         "recommendation": {"epochs": 80, "batch": 4, "rationale": "Balanced run", "learning_rate": 0.2}},
        {"job_id": "job-ai", "status": "queued", "ai_recommendation_status": "started"},
    ])
    service, _ = _service(tmp_path, opener=opener)
    result = service.create_ai_training_recommendation(
        project_id="project-1", data_yaml="C:/private/data.yaml",
        current_config={"epochs": 100, "batch": 8, "learning_rate": 0.4},
    )
    assert result["recommendation_id"] == "rec-1"
    assert result["recommendation"] == {"epochs": 80, "batch": 4, "rationale": "Balanced run"}
    assert "data_yaml" not in json.dumps(result)
    with pytest.raises(PermissionError, match="explicit user approval"):
        service.start_ai_recommended_training("rec-1", confirmed=False)
    started = service.start_ai_recommended_training("rec-1", confirmed=True)
    assert started == {"job_id": "job-ai", "status": "queued", "ai_recommendation_status": "started"}
    assert json.loads(opener.requests[0][0].data)["current_config"] == {"epochs": 100, "batch": 8}

@pytest.mark.anyio
async def test_official_mcp_protocol_lists_and_calls_allowlisted_tools(tmp_path):
    pytest.importorskip("mcp")
    from mcp.shared.memory import create_connected_server_and_client_session
    from mcp.types import ElicitResult
    from thermoai.mcp_server import create_mcp_server

    class StubService:
        def health(self):
            return {"status": "ok"}

        def list_projects(self):
            return [{"id": "p1", "name": "PV"}]

        def list_datasets(self, _project_id):
            return []

        def list_jobs(self, _project_id):
            return []

        def get_job_status(self, _job_id):
            return {"job_id": "j1", "status": "completed"}

        def get_inference_summary(self, _job_id):
            return {"id": "j1", "summary": {"detection_count": 1}}

        def start_training(self, **kwargs):
            assert kwargs["confirmed"] is True
            return {"job_id": "j2", "status": "queued"}

        def start_inference(self, **kwargs):
            assert kwargs["confirmed"] is True
            return {"job_id": "j3", "status": "queued"}

        def cancel_job(self, _job_id, *, confirmed):
            assert confirmed is True
            return {"job_id": "j1", "status": "cancelling"}

        def pause_job(self, _job_id, *, confirmed):
            assert confirmed is True
            return {"job_id": "j1", "status": "pause_requested"}

        def resume_job(self, _job_id, *, confirmed):
            assert confirmed is True
            return {"job_id": "j1", "status": "running"}

        def copilot_chat(self, message, *, conversation_id=None):
            import uuid
            return {"conversation_id": conversation_id or str(uuid.uuid4()), "reply": "Hello",
                    "tool_results": [], "pending_actions": []}

        def create_ai_training_recommendation(self, **_kwargs):
            return {"recommendation_id": "rec-1", "requires_confirmation": True}

        def start_ai_recommended_training(self, recommendation_id, *, confirmed):
            assert confirmed is True
            return {"job_id": "j4", "recommendation_id": recommendation_id, "status": "queued"}

    server = create_mcp_server(StubService())
    async def approve(_context, _params):
        return ElicitResult(action="accept", content={"approve": True})

    async with create_connected_server_and_client_session(
        server, raise_exceptions=True, elicitation_callback=approve
    ) as session:
        tools = await session.list_tools()
        names = {tool.name for tool in tools.tools}
        assert names == {
            "solarpv_get_mcp_policy", "solarpv_get_saved_workspace_status",
            "solarpv_health", "solarpv_list_projects", "solarpv_get_project_summary",
            "solarpv_get_accelerator_queue", "solarpv_head_object",
            "solarpv_list_datasets", "solarpv_list_jobs",
            "solarpv_get_job_status", "solarpv_get_inference_summary", "solarpv_start_training",
            "solarpv_start_inference", "solarpv_cancel_job", "solarpv_pause_job", "solarpv_resume_job",
            "solarpv_list_training_runs", "solarpv_get_live_training_metrics",
            "solarpv_get_training_metrics",
            "solarpv_copilot_chat", "solarpv_ai_training_recommendation",
            "solarpv_start_ai_recommended_training",
            "solarpv_list_visual_patterns", "solarpv_delete_visual_pattern", "solarpv_save_visual_pattern",
            "solarpv_list_detections", "solarpv_analyze_review_crops",
            "solarpv_reclassify_detection", "solarpv_batch_reclassify_detections",
            "solarpv_remove_detection", "solarpv_add_detection",
            "solarpv_start_make_data", "solarpv_start_batch_make_data",
            "solarpv_train_from_make_data_job", "solarpv_detect_from_training_job",
            "solarpv_compare_ai_experiments",
            "solarpv_get_active_batch_folder_job", "solarpv_get_batch_folder_job_status",
            "solarpv_start_batch_folder_detection", "solarpv_cancel_batch_folder_job",
            "solarpv_bulk_review_detections", "solarpv_get_missed_diagnostics_log",
            "solarpv_get_vlm_training_status",
            "solarpv_start_vlm_candidate_evaluation", "solarpv_get_vlm_candidate_evaluation",
            "solarpv_scan_micro_anomalies",
            "solarpv_project_maintenance",
            "solarpv_browse_configured_data_folder",
            "solarpv_build_vlm_ollama_model",
            "solarpv_cancel_vlm_training",
            "solarpv_get_training_and_vlm_data_inventory",
            "solarpv_get_vlm_learning_insights",
            "solarpv_install_vlm_lora_deps",
            "solarpv_prepare_vlm_training",
            "solarpv_read_data_metadata_file",
            "solarpv_start_vlm_training",
            "solarpv_get_gpu_status",
            "solarpv_inspect_dataset",
            "solarpv_prepare_vlm_dataset",
            "solarpv_get_training_status",
            "solarpv_stop_training",
            "solarpv_resume_training",
            "solarpv_test_model",
            "solarpv_compare_models",
            "solarpv_export_model",
            "solarpv_register_model",
            "solarpv_get_scheduler_status",
            "solarpv_intervene_scheduler_copilot",
            "solarpv_add_scheduler_run",
            "solarpv_start_training_scheduler",
            "solarpv_stop_training_scheduler",
            "solarpv_skip_scheduler_run",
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
            "solarpv_get_storage_status", "solarpv_clear_application_cache", "solarpv_get_qgis_transfer_status",
            "solarpv_get_backend_restart_status", "solarpv_restart_backend",
            "solarpv_run_all_tests",
            "solarpv_get_test_runner_status",
            "solarpv_api_request",
            "solarpv_write_data_file",
            "solarpv_read_source_file",
            "solarpv_edit_source_file",
            "solarpv_apply_settings_preset",
            "solarpv_delete_training_run",
            "solarpv_delete_data_file",
            "solarpv_list_source_files",
            "solarpv_search_source",
            "solarpv_get_system_logs",
            "solarpv_get_worker_logs",
            "solarpv_get_training_log",
            "solarpv_delete_source_file",
            "solarpv_reload_workers",
        }
        training_tool = next(tool for tool in tools.tools if tool.name == "solarpv_start_training")
        assert "confirmed" not in training_tool.inputSchema["properties"]
        projects = await session.call_tool("solarpv_list_projects", {})
        assert projects.structuredContent == {"result": [{"id": "p1", "name": "PV"}]}
        started = await session.call_tool("solarpv_start_training", {
            "data_yaml": "C:/datasets/data.yaml", "epochs": 5,
        })
        assert started.structuredContent == {"job_id": "j2", "status": "queued"}
        paused = await session.call_tool("solarpv_pause_job", {"job_id": "j1"})
        assert paused.structuredContent == {"job_id": "j1", "status": "pause_requested"}
        resumed = await session.call_tool("solarpv_resume_job", {"job_id": "j1"})
        assert resumed.structuredContent == {"job_id": "j1", "status": "running"}
        chat = await session.call_tool("solarpv_copilot_chat", {"message": "Show current jobs"})
        assert chat.structuredContent["reply"] == "Hello"
        recommendation = await session.call_tool("solarpv_ai_training_recommendation", {
            "project_id": "p1", "data_yaml": "C:/datasets/data.yaml"})
        assert recommendation.structuredContent["recommendation_id"] == "rec-1"
        ai_started = await session.call_tool("solarpv_start_ai_recommended_training", {"recommendation_id": "rec-1"})
        assert ai_started.structuredContent["job_id"] == "j4"


@pytest.mark.anyio
async def test_protocol_mutations_fail_closed_when_user_declines(tmp_path):
    pytest.importorskip("mcp")
    from mcp.shared.memory import create_connected_server_and_client_session
    from mcp.types import ElicitResult
    from thermoai.mcp_server import create_mcp_server

    class StubService:
        called = False

        def start_training(self, **_kwargs):
            self.called = True
            return {"job_id": "j2"}

    service = StubService()
    server = create_mcp_server(service)

    async def decline(_context, _params):
        return ElicitResult(action="decline")

    async with create_connected_server_and_client_session(
        server, raise_exceptions=True, elicitation_callback=decline
    ) as session:
        result = await session.call_tool("solarpv_start_training", {"data_yaml": "dataset.yaml"})
        assert result.structuredContent["status"] == "cancelled"
        assert not service.called


def test_mcp_copilot_redacts_paths_and_credentials_embedded_in_free_text():
    value = _sanitize_mcp_value({
        "reply": "Dataset C:/private/Solar PV/site data.yaml uses /home/user/Solar PV/data.yaml; API_KEY=sk-live-secret; key sk-proj-abcdefghijklmnop123456",
        "details": {"asset_path": "C:/private/site/data.tif", "job_id": "job-1"},
    })
    rendered = json.dumps(value)
    assert "C:/private" not in rendered
    assert "/home/user" not in rendered
    assert "sk-live-secret" not in rendered
    assert "sk-proj-abcdefghijklmnop123456" not in rendered
    assert value["details"] == {"job_id": "job-1"}


def test_copilot_approval_prompt_identifies_target_and_semantic_change_without_full_path():
    train = _copilot_approval_message({"tool": "start_training", "arguments": {
        "data_yaml": "C:/private/site-a/data.yaml", "epochs": 120, "batch": 8, "variant": "yolo26-obb"}})
    assert "data.yaml" in train and "120" in train and "batch=8" in train
    assert "C:/private" not in train

    reclassify = _copilot_approval_message({"tool": "reclassify_detection", "arguments": {
        "job_id": "job-1", "detection_id": "det-2", "class_index": 4}})
    assert "det-2" in reclassify and "class index 4" in reclassify

    detection = _copilot_approval_message({"tool": "start_detection", "arguments": {
        "asset_path": "D:/private/site/ortho.tif", "mode": "orthomosaic_only",
        "module_type": "crystalline_silicon"}})
    assert "ortho.tif" in detection and "D:/private" not in detection

    secret_change = _copilot_approval_message({"tool": "change_setting", "arguments": {
        "section": "AI_COPILOT", "key": "Api_Key", "value": "do-not-display-this"}})
    assert "<redacted>" in secret_change and "do-not-display-this" not in secret_change


def test_mcp_copilot_action_allowlist_stays_in_sync_with_desktop_copilot_tools():
    from thermoai.ai_copilot import READ_ONLY_TOOLS, TOOLS

    desktop_tool_names = {item["function"]["name"] for item in TOOLS}
    desktop_mutations = desktop_tool_names - READ_ONLY_TOOLS
    assert desktop_mutations == COPILOT_ACTIONS


def test_mcp_declines_actions_unknown_to_older_mcp_builds():
    import asyncio

    class _Service:
        def __init__(self):
            self.declined = []
            self.executed = []

        def copilot_chat(self, _message, *, conversation_id=None):
            return {"conversation_id": conversation_id or "f221a0a8-d2f8-44e9-8a91-e12ca7d3d449",
                    "reply": "A newer action was proposed.", "tool_results": [],
                    "pending_actions": [{"token": "d" * 32, "tool": "future_action", "arguments": {}}]}

        def decline_copilot_action(self, token, conversation, *, action_name):
            self.declined.append((token, conversation, action_name))
            return {"declined": True}

        def execute_copilot_action(self, *args, **kwargs):
            self.executed.append((args, kwargs))
            raise AssertionError("Unsupported action must never execute")

    service = _Service()

    async def approve(_prompt):
        raise AssertionError("Unsupported actions should be declined without requesting approval")

    result = asyncio.run(run_copilot_chat(service, "Do a future action", None, approve))
    assert result["action_results"][0]["status"] == "rejected"
    assert service.declined == [(
        "d" * 32, "f221a0a8-d2f8-44e9-8a91-e12ca7d3d449", "unsupported_action")]
    assert service.executed == []


def test_mcp_display_basename_handles_windows_and_posix_paths_without_disclosure():
    assert _display_basename("C:\\Solar PV\\Site A\\data.yaml") == "data.yaml"
    assert _display_basename("/srv/solar/Site A/data.yaml") == "data.yaml"
