from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from thermoai.api import create_app
from thermoai.geo_nms import GeoNMSConfig, geospatial_nms
from thermoai.ui import render_ui_html


def test_geospatial_nms_suppresses_ground_duplicates() -> None:
    detections = [
        {
            "id": "d1",
            "class_index": 0,
            "confidence": 0.90,
            "geo_polygon": [[100.0, 200.0], [102.0, 200.0], [102.0, 202.0], [100.0, 202.0]],
            "camera_pose": {"pitch_deg": 2.0, "roll_deg": 1.0},
        },
        {
            "id": "d2",
            "class_index": 0,
            "confidence": 0.85,
            "geo_polygon": [[100.2, 200.1], [102.1, 200.1], [102.1, 202.1], [100.2, 202.1]],
            "camera_pose": {"pitch_deg": 15.0, "roll_deg": 10.0},
        },
        {
            "id": "d3",
            "class_index": 1,
            "confidence": 0.70,
            "geo_polygon": [[100.1, 200.1], [102.0, 200.1], [102.0, 202.0], [100.1, 202.0]],
        },
    ]
    kept = geospatial_nms(detections, config=GeoNMSConfig(iou_threshold=0.4, class_agnostic=False))
    assert [item["id"] for item in kept] == ["d1", "d3"]

    kept_agnostic = geospatial_nms(detections, config=GeoNMSConfig(iou_threshold=0.4, class_agnostic=True))
    assert [item["id"] for item in kept_agnostic] == ["d1"]


def test_vlm_detection_ui_is_linked_to_selected_issue() -> None:
    html = render_ui_html()
    assert "vlmFocusedCrop" in html
    assert "updateVlmFocusedIssue" in html
    assert "analyzeFocusedDetectionWithVLM" in html
    assert "/detections/' + encodeURIComponent(d.id) + '/crop" in html


def test_detection_crop_project_report_and_page_filters(tmp_path: Path) -> None:
    app = create_app(tmp_path / "app.sqlite3")
    client = TestClient(app)

    proj = client.post("/api/v1/projects", json={"name": "Site Alpha"})
    assert proj.status_code == 201
    project_id = proj.json()["id"]

    report_json = client.get(f"/api/v1/projects/{project_id}/report?format=json")
    assert report_json.status_code == 200
    assert report_json.json()["project_id"] == project_id

    report_csv = client.get(f"/api/v1/projects/{project_id}/report?format=csv")
    assert report_csv.status_code == 200
    assert "run_id,mode,status,created_at,detection_count" in report_csv.text

    # Verify detection crop endpoint works on persisted detection
    img_path = tmp_path / "thermal.png"
    Image.new("RGB", (64, 64), color=(255, 120, 40)).save(img_path)

    import json as _json
    store = app.state.store
    run_id = store.create_run(project_id, "images_only_batch", {})
    asset_id = store.register_asset(project_id, {"path": str(img_path), "coordinate_space": "pixel"})
    store.link_run_asset(run_id, asset_id, "source")
    with store.transaction() as conn:
        conn.execute(
            "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,measurement_json,notes,review_status,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                "det-crop-1",
                run_id,
                asset_id,
                0,
                "cell_hot",
                0.91,
                _json.dumps({"polygon": [[10, 10], [30, 10], [30, 30], [10, 30]]}),
                "{}",
                "",
                "needs_review",
                "2026-12-14T00:00:00Z",
            ),
        )
    job_id = "job-crop-1"
    store.create_job(job_id, project_id, run_id, "inference", {"mode": "standalone_thermal_batch"})
    store.update_job(job_id, status="completed", result={"run_id": run_id})

    crop_resp = client.get(f"/api/v1/detect/{job_id}/detections/det-crop-1/crop")
    assert crop_resp.status_code == 200
    assert crop_resp.headers["content-type"].startswith("image/jpeg")
    assert len(crop_resp.content) > 100

    page_filtered = client.get(f"/api/v1/runs/{run_id}/detections/page?min_confidence=0.9&search=cell_hot")
    assert page_filtered.status_code == 200
    assert len(page_filtered.json()["items"]) == 1

    page_empty = client.get(f"/api/v1/runs/{run_id}/detections/page?min_confidence=0.95")
    assert page_empty.status_code == 200
    assert page_empty.json()["items"] == []


def test_encrypted_email_config_and_gmail_oauth_setup(tmp_path: Path, monkeypatch) -> None:
    app = create_app(tmp_path / "app.sqlite3")
    client = TestClient(app)

    save_resp = client.post(
        "/api/v1/system/email/config",
        json={
            "enabled": True,
            "provider": "gmail",
            "email_to": "ops@example.com",
            "smtp_user": "alerts@example.com",
            "smtp_password": "app-secret-password",
            "gmail_client_id": "client-123.apps.googleusercontent.com",
        },
    )
    assert save_resp.status_code == 200
    assert save_resp.json()["saved"] is True
    assert save_resp.json()["enabled"] is True
    assert save_resp.json()["configured"] is True

    # Ensure plaintext password is not exposed by GET /config or user_settings.json
    cfg_resp = client.get("/api/v1/system/email/config")
    assert cfg_resp.status_code == 200
    cfg = cfg_resp.json()
    assert cfg["has_smtp_password"] is True
    assert "app-secret-password" not in cfg_resp.text
    settings_file = tmp_path / "user_settings.json"
    if settings_file.exists():
        assert "app-secret-password" not in settings_file.read_text(encoding="utf-8")

    auth_resp = client.post(
        "/api/v1/system/email/gmail/auth-url",
        json={"redirect_uri": "http://127.0.0.1:8000/callback", "state": "state-xyz"},
    )
    assert auth_resp.status_code == 200
    assert "accounts.google.com/o/oauth2/v2/auth" in auth_resp.json()["authorize_url"]
    assert "state=state-xyz" in auth_resp.json()["authorize_url"]

    import urllib.request

    class _FakeTokenResponse:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, _n=-1):
            return b'{"access_token":"ya29.test","refresh_token":"1//refresh-secret"}'

    class _FakeOpener:
        def open(self, *_a, **_kw):
            return _FakeTokenResponse()

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_a, **_kw: _FakeOpener())
    ex_resp = client.post(
        "/api/v1/system/email/gmail/exchange",
        json={
            "client_id": "client-123.apps.googleusercontent.com",
            "client_secret": "secret-xyz",
            "code": "auth-code-123",
            "redirect_uri": "http://127.0.0.1:8000/callback",
        },
    )
    assert ex_resp.status_code == 200
    assert ex_resp.json()["has_refresh_token"] is True
    assert client.get("/api/v1/system/email/config").json()["has_gmail_refresh_token"] is True


def test_vlm_connection_test_and_maintenance_cleanup_and_ui_wiring(tmp_path: Path, monkeypatch) -> None:
    from thermoai import ai_provider

    app = create_app(tmp_path / "app.sqlite3")
    client = TestClient(app)

    # Unconfigured AI provider should return 400 with clear message
    for env_key in (
        "SOLARPV_AI_PROVIDER", "SOLARPV_AI_API_KEY", "SOLARPV_AI_MODEL",
        "SOLARPV_OPENAI_API_KEY", "SOLARPV_OPENAI_MODEL",
    ):
        monkeypatch.delenv(env_key, raising=False)
    unconfigured = client.post("/api/v1/train/ai/test")
    assert unconfigured.status_code == 400

    # Configured provider should return ok=True using mocked _request_json
    monkeypatch.setenv("SOLARPV_AI_PROVIDER", "openai")
    monkeypatch.setenv("SOLARPV_AI_API_KEY", "sk-test-12345")
    monkeypatch.setenv("SOLARPV_AI_MODEL", "gpt-4o-mini")
    monkeypatch.setattr(
        ai_provider,
        "_request_json",
        lambda *_a, **_kw: {"choices": [{"message": {"content": "OK", "tool_calls": []}}]},
    )
    ok_resp = client.post("/api/v1/train/ai/test")
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["ok"] is True
    assert body["provider"] == "openai"
    assert body["model"] == "gpt-4o-mini"
    assert body["reply_preview"] == "OK"

    # Manual maintenance cleanup endpoint
    cleanup_resp = client.post("/api/v1/system/maintenance/cleanup")
    assert cleanup_resp.status_code == 200
    assert cleanup_resp.json().get("aborted") is False

    # UI wiring assertions
    html = client.get("/").text
    for symbol in (
        "testVLMConnection",
        "saveEmailConfig",
        "generateGmailAuthUrl",
        "exchangeGmailCode",
        "runMaintenanceCleanup",
        "/api/v1/train/ai/test",
        "/api/v1/system/email/config",
        "/api/v1/system/maintenance/cleanup",
    ):
        assert symbol in html


def test_folder_supervision_snapshot_and_restore_handle_none_optimizer() -> None:
    import pytest
    torch = pytest.importorskip("torch")
    pytest.importorskip("ultralytics")
    from thermoai.folder_supervision import FolderMaskOBBTrainer

    class _Head(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.nc = 3
            self.cv3 = torch.nn.ModuleList([torch.nn.Sequential(torch.nn.Conv2d(4, 3, kernel_size=1)) for _ in range(3)])
            self.one2one_cv3 = torch.nn.ModuleList([torch.nn.Sequential(torch.nn.Conv2d(4, 3, kernel_size=1)) for _ in range(3)])

    class _FakeModel(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.model = torch.nn.ModuleList([_Head()])

    model = _FakeModel()
    active = torch.tensor([True, False, True])
    snapshots = FolderMaskOBBTrainer._snapshot_inactive_rows(model, None, active)
    assert len(snapshots) == 12  # 6 convolutions * (weight + bias)
    with torch.no_grad():
        for branch in (model.model[0].cv3, model.model[0].one2one_cv3):
            for seq in branch:
                seq[-1].weight.zero_()
                seq[-1].bias.zero_()
    FolderMaskOBBTrainer._restore_inactive_rows(snapshots, None)


def test_dedicated_vlm_config_and_sidebar_ui(tmp_path: Path, monkeypatch) -> None:
    from thermoai import ai_provider

    for env_key in (
        "SOLARPV_AI_PROVIDER", "SOLARPV_AI_API_KEY", "SOLARPV_AI_MODEL",
        "SOLARPV_OPENAI_API_KEY", "SOLARPV_OPENAI_MODEL",
        "SOLARPV_VLM_PROVIDER", "SOLARPV_VLM_API_KEY", "SOLARPV_VLM_MODEL",
    ):
        monkeypatch.delenv(env_key, raising=False)

    app = create_app(tmp_path / "app.sqlite3")
    client = TestClient(app)

    put_resp = client.put(
        "/api/v1/settings",
        json={
            "values": {
                "AI_COPILOT": {"Provider": "openai", "Model": "gpt-4o-mini", "ApiKey": "sk-copilot-secret"},
                "VLM": {"Provider": "gemini", "Model": "gemini-2.5-flash", "ApiKey": "gk-vlm-secret"},
            }
        },
    )
    assert put_resp.status_code == 200
    body = put_resp.json()
    assert body["AI_COPILOT"]["ApiKey"] == "********"
    assert body["VLM"]["ApiKey"] == "********"
    settings_text = (tmp_path / "user_settings.json").read_text(encoding="utf-8")
    assert "sk-copilot-secret" not in settings_text
    assert "gk-vlm-secret" not in settings_text

    monkeypatch.setattr(
        ai_provider,
        "_request_json",
        lambda *_a, **_kw: {"choices": [{"message": {"content": "OK", "tool_calls": []}}]},
    )
    vlm_test = client.post("/api/v1/train/ai/test", json={"target": "vlm"}).json()
    assert vlm_test["ok"] is True
    assert vlm_test["provider"] == "gemini"
    assert vlm_test["model"] == "gemini-2.5-flash"
    assert vlm_test["source"] == "vlm"

    copilot_test = client.post("/api/v1/train/ai/test", json={"target": "copilot"}).json()
    assert copilot_test["ok"] is True
    assert copilot_test["provider"] == "openai"
    assert copilot_test["model"] == "gpt-4o-mini"
    assert copilot_test["source"] == "copilot"

    html = client.get("/").text
    for token in ("toggleVLMSidebar", "btnVlmSidebarToggle", "workspaceShell", "settingsDedicatedVlmTestStatus"):
        assert token in html


def test_endpoints_catalog_and_mcp_verify_and_auto_configure(tmp_path: Path, monkeypatch) -> None:
    import json
    import pytest

    app = create_app(tmp_path / "app.sqlite3")
    client = TestClient(app)

    ep_resp = client.get("/api/v1/system/endpoints")
    assert ep_resp.status_code == 200
    ep_data = ep_resp.json()
    assert ep_data["count"] > 10
    paths = {item["path"] for item in ep_data["endpoints"]}
    assert "/api/v1/system/endpoints" in paths
    assert "/api/v1/system/mcp/verify" in paths

    pytest.importorskip("mcp")
    verify_resp = client.post("/api/v1/system/mcp/verify")
    assert verify_resp.status_code == 200
    v_data = verify_resp.json()
    assert v_data["ok"] is True
    assert v_data["tools_count"] >= 1

    fake_home = tmp_path / "home"
    cursor_dir = fake_home / ".cursor"
    cursor_dir.mkdir(parents=True)
    (cursor_dir / "mcp.json").write_text(json.dumps({"mcpServers": {"other": {"command": "echo"}}}), encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    monkeypatch.delenv("APPDATA", raising=False)

    auto_resp = client.post("/api/v1/system/mcp/auto-configure", json={})
    assert auto_resp.status_code == 200
    a_data = auto_resp.json()
    assert a_data["ok"] is True
    updated = json.loads((cursor_dir / "mcp.json").read_text(encoding="utf-8"))
    assert "other" in updated["mcpServers"]
    assert "solarpv" in updated["mcpServers"]

    html = client.get("/").text
    for token in (
        "setSidebarMode",
        "sendSideAIChat",
        "showSettingsSubtab",
        "loadApiEndpoints",
        "verifyMcpServer",
        "autoConfigureMcpHosts",
        "sideCopilotPane",
        "settingsEndpointsPane",
        "zoomNegativeCrop",
        "handleNegativeGeojsonImport",
        "projectWgs84ToNegativePreview",
        "suggestLabelFixWithVLM",
        "VLM_SCOPED_TABS",
    ):
        assert token in html


def test_negative_sample_preview_georef_crop_and_ui_controls(tmp_path):
    """Negative sample preview returns WGS84 basis for GeoTIFFs and clip_region crops exact dimensions."""
    from PIL import Image
    from thermoai.negative_samples import NegativeSampleStore, preview_negative_source

    img_path = tmp_path / "clean_field.png"
    Image.new("RGB", (200, 160), color=(40, 80, 120)).save(img_path)

    prev = preview_negative_source(str(img_path))
    assert prev["width"] == 200
    assert prev["height"] == 160
    assert prev["is_orthomosaic"] is False

    store = NegativeSampleStore(tmp_path / "neg_manifest.json")
    res = store.clip_region(str(img_path), 10, 20, 64, 48, "ground")
    assert res["saved_count"] == 1
    out_img_path = Path(res["saved_images"][0]["path"])
    assert out_img_path.exists()
    with Image.open(out_img_path) as clipped:
        assert clipped.size == (64, 48)

    try:
        import numpy as np
        import rasterio
        from rasterio.transform import from_origin
    except ImportError:
        return

    tif_path = tmp_path / "ortho.tif"
    arr = np.full((3, 128, 128), 150, dtype=np.uint8)
    with rasterio.open(
        tif_path,
        "w",
        driver="GTiff",
        height=128,
        width=128,
        count=3,
        dtype="uint8",
        crs="EPSG:4326",
        transform=from_origin(-70.757, 43.799, 0.00001, 0.00001),
    ) as dst:
        dst.write(arr)

    tif_prev = preview_negative_source(str(tif_path))
    assert tif_prev["is_orthomosaic"] is True
    assert tif_prev["geo_ref"] is not None
    basis = tif_prev["geo_ref"]["wgs84_basis"]
    assert abs(basis["origin"][0] - (-70.757)) < 1e-6
    assert abs(basis["origin"][1] - 43.799) < 1e-6
    assert len(tif_prev["geo_ref"]["wgs84_bounds"]) == 4

    tif_res = store.clip_region(str(tif_path), 16, 16, 40, 32, "ground", tile_orthomosaic=False)
    assert tif_res["saved_count"] == 1
    with Image.open(tif_res["saved_images"][0]["path"]) as clipped_tif:
        assert clipped_tif.size == (40, 32)


def test_ui_setup_components_and_docker_host_endpoints(tmp_path, monkeypatch):
    """Desktop mode exposes UI component setup and Docker host status endpoints + UI cards."""
    from fastapi.testclient import TestClient
    from thermoai.api import create_app

    monkeypatch.setenv("DRONETHERMO_DATA", str(tmp_path / "app_home"))
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "desktop")
    app = create_app(tmp_path / "app.db")
    client = TestClient(app)

    comp_resp = client.get("/api/v1/system/setup/components")
    assert comp_resp.status_code == 200
    comp_ids = {c["id"] for c in comp_resp.json()["components"]}
    assert {"training", "onnx_cuda", "onnx_dml", "mcp", "localization", "module_vector"}.issubset(comp_ids)

    docker_resp = client.get("/api/v1/system/docker-host")
    assert docker_resp.status_code == 200
    d_data = docker_resp.json()
    assert "available" in d_data
    assert "port" in d_data
    assert "bind_address" in d_data
    assert "allowed_hosts" in d_data
    assert "tunnel" in d_data
    assert "lan_ip" in d_data
    assert "disk_free_gb" in d_data
    assert "torch_channel" in d_data
    assert "compose_profile" in d_data
    assert "healthy" in d_data
    assert "cloud_storage_configured" in d_data
    assert "windows_startup" in d_data

    import os
    fake_appdata = tmp_path / "appdata"
    monkeypatch.setenv("APPDATA", str(fake_appdata))
    st_on = client.post("/api/v1/system/startup", json={"enabled": True})
    if os.name == "nt":
        assert st_on.status_code == 200
        assert st_on.json()["enabled"] is True
        st_off = client.post("/api/v1/system/startup", json={"enabled": False})
        assert st_off.status_code == 200
        assert st_off.json()["enabled"] is False

    logs_dir = tmp_path / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    (logs_dir / "train_test.log").write_text("line1\nline2\nline3\n", encoding="utf-8")
    wl_resp = client.get("/api/v1/system/worker-logs?kind=train&tail=2")
    assert wl_resp.status_code == 200
    assert wl_resp.json()["log_file"] == "train_test.log"
    assert "line3" in wl_resp.json()["content"]

    bad_cfg = client.post("/api/v1/system/docker-host/config", json={"port": 99999})
    assert bad_cfg.status_code == 422

    html = client.get("/").text
    for token in (
        "setupComponentsCard",
        "dockerHostCard",
        "loadSetupComponents",
        "installSetupComponent",
        "startHostedDocker",
        "stopHostedDocker",
        "saveHostedDockerConfig",
        "runHostedDockerPreflight",
        "viewHostedDockerLogs",
        "startQuickTunnel",
        "stopQuickTunnel",
        "installCloudflared",
        "rotateDockerHostToken",
        "copyDockerConnectionInfo",
        "addLanIpToAllowedHosts",
        "dockerDiskBadge",
        "dockerLanHelper",
        "viewWorkerLog",
        "trainWorkerLogBox",
        "detectWorkerLogBox",
        "runONNXParityCheck",
        "checkForAppUpdates",
        "applyAppUpdates",
        "saveCloudStorageEnv",
        "toggleWindowsStartup",
        "cloudStorageBadge",
        "chkWindowsStartup",
        "dockerTorchChannelSelect",
        "dockerComposeProfileSelect",
        "dockerPortInput",
        "dockerBindSelect",
        "dockerAllowedHostsInput",
        "dockerDomainInput",
    ):
        assert token in html


def test_sqlite_store_busy_timeout_and_lock_retry(tmp_path):
    """SQLiteStore uses >=30s busy_timeout and retries transient BEGIN IMMEDIATE locks."""
    import sqlite3
    import threading
    import time
    from thermoai.store import SQLiteStore

    db_path = tmp_path / "lock_test.db"
    store = SQLiteStore(db_path)
    assert store.busy_timeout_ms >= 30000

    # Hold a brief write lock from another connection, then release it so retry succeeds.
    blocker = sqlite3.connect(db_path, check_same_thread=False)
    blocker.execute("BEGIN IMMEDIATE")
    blocker.execute("INSERT INTO projects(id,name,profile,settings_json,created_at,updated_at) VALUES('p_blk','b','p','{}','2026-01-01','2026-01-01')")

    def _release():
        time.sleep(0.2)
        blocker.commit()
        blocker.close()

    t = threading.Thread(target=_release, daemon=True)
    t.start()
    proj = store.create_project("After Lock")
    t.join(timeout=2)
    assert proj["name"] == "After Lock"
