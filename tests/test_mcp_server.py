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
            return b" " * (2 * 1024 * 1024 + 1)

    class HugeOpener(_Opener):
        def open(self, request, timeout):
            return HugeResponse({})

    service, _ = _service(tmp_path, opener=HugeOpener())
    with pytest.raises(MCPServiceError, match="size limit"):
        service.health()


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

    server = create_mcp_server(StubService())
    async def approve(_context, _params):
        return ElicitResult(action="accept", content={"approve": True})

    async with create_connected_server_and_client_session(
        server, raise_exceptions=True, elicitation_callback=approve
    ) as session:
        tools = await session.list_tools()
        names = {tool.name for tool in tools.tools}
        assert names == {
            "solarpv_health", "solarpv_list_projects", "solarpv_list_datasets", "solarpv_list_jobs",
            "solarpv_get_job_status", "solarpv_get_inference_summary", "solarpv_start_training",
            "solarpv_start_inference", "solarpv_cancel_job", "solarpv_pause_job", "solarpv_resume_job",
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
