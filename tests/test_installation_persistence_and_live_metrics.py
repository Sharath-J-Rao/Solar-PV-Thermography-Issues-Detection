from __future__ import annotations

import os
from pathlib import Path

from thermoai.training import read_run_metrics


ROOT = Path(__file__).resolve().parents[1]


def test_windows_installers_use_the_persistent_private_venv_and_pip_cache() -> None:
    """Every optional installer must share the same durable app environment and cache."""
    launch = (ROOT / "Launch_Solar_PV_Thermography_Detection_App.bat").read_text(encoding="utf-8")
    assert r"%INSTALL_DIR%\venv\Scripts\python.exe" in launch
    assert r"%INSTALL_DIR%\cache\pip" in launch

    for installer in ROOT.glob("Install_*.bat"):
        contents = installer.read_text(encoding="utf-8")
        assert "Install_Component.ps1" in contents, installer.name
        assert "-Component " in contents, installer.name
    shared = (ROOT / "Install_Component.ps1").read_text(encoding="utf-8")
    assert r"Join-Path $InstallDir 'venv\Scripts\python.exe'" in shared
    assert r"Join-Path $InstallDir 'cache\pip'" in shared
    assert "$env:PIP_CACHE_DIR = $pipCacheDir" in shared

    directory_setup = (ROOT / "Ensure_Application_Directories.ps1").read_text(encoding="utf-8")
    assert r"cache\pip" in directory_setup
    torch_installer = (ROOT / "install_torch.py").read_text(encoding="utf-8")
    assert 'os.environ.get("PIP_CACHE_DIR"' in torch_installer
    assert 'command.extend(["--cache-dir", cache_dir])' in torch_installer


def test_mcp_installer_targets_the_application_venv_and_checks_the_sdk() -> None:
    wrapper = (ROOT / "Install_MCP_Components.bat").read_text(encoding="utf-8")
    assert "Install_Component.ps1" in wrapper and '-Component "MCP"' in wrapper
    installer = (ROOT / "Install_Component.ps1").read_text(encoding="utf-8")
    assert r"venv\Scripts\python.exe" in installer
    assert "Extra = 'mcp'" in installer
    assert "pip install -e" not in installer
    assert "Install_Application_Source.ps1" in installer
    assert "$env:PYTHONPATH = $appDir" in installer
    assert "print('MCP SDK verified:', v)" in installer
    assert "mcp_dependencies_install.log" in installer


def test_metrics_csv_reader_sees_rows_appended_during_training(tmp_path: Path) -> None:
    """The API reader should observe newly flushed epochs without requiring run completion."""
    run_dir = tmp_path / "live-run"
    run_dir.mkdir()
    results = run_dir / "results.csv"
    header = "epoch,train/box_loss,metrics/mAP50(B)\n"
    results.write_text(header + "1,1.25,0.41\n", encoding="utf-8")

    first = read_run_metrics(run_dir)
    assert len(first["rows"]) == 1
    assert first["final"]["epoch"] == 1

    with results.open("a", encoding="utf-8") as stream:
        stream.write("2,1.08,0.48\n")

    second = read_run_metrics(run_dir)
    assert len(second["rows"]) == 2
    assert second["final"]["epoch"] == 2
    assert second["final"]["metrics/mAP50(B)"] == 0.48


def test_live_metrics_api_reads_the_current_run_while_status_is_running(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from thermoai.api import create_app

    app = create_app(tmp_path / "live-metrics.sqlite")
    run_dir = tmp_path / "runs" / "active-run"
    run_dir.mkdir(parents=True)
    (run_dir / "results.csv").write_text(
        "epoch,train/box_loss,metrics/mAP50(B)\n1,1.2,0.4\n", encoding="utf-8"
    )
    # The live endpoint requires a persisted active job, not a stale memory snapshot.
    store = app.state.store
    project = store.ensure_default_project()
    store.create_job("live-training", project["id"], None, "training", {})
    store.update_job("live-training", status="running", phase="training",
                     progress={"run_name": "active-run", "run_dir": str(run_dir)})

    response = TestClient(app).get("/api/v1/train/live-metrics")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "running"
    assert payload["metrics"]["run_name"] == "active-run"
    assert payload["metrics"]["rows"][-1]["epoch"] == 1


def test_mcp_integration_command_targets_persistent_app_paths(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from thermoai.api import create_app

    app = create_app(tmp_path / "mcp-integration.sqlite")
    payload = TestClient(app).get("/api/v1/system/integrations").json()
    mcp = payload["mcp"]

    assert mcp["python"]
    cache_dir = tmp_path / "cache" / "pip"
    assert mcp["pip_cache_dir"] == str(cache_dir)
    if os.name == "nt":
        # Windows launches the dedicated installer; that installer resolves and
        # configures the permanent pip cache itself instead of embedding a path
        # in a cmd.exe command string.
        assert "Install_MCP_Components.bat" in mcp["install_command"]
        installer = Path(__file__).resolve().parents[1] / "Install_Component.ps1"
        installer_text = installer.read_text(encoding="utf-8")
        assert "Join-Path $InstallDir 'cache\\pip'" in installer_text
        assert "'--cache-dir', $pipCacheDir" in installer_text
    else:
        assert str(cache_dir) in mcp["install_command"]


def test_pytorch_installer_passes_the_persistent_cache_to_pip(tmp_path: Path, monkeypatch) -> None:
    import install_torch

    cache_dir = tmp_path / "permanent-cache" / "pip"
    monkeypatch.setenv("PIP_CACHE_DIR", str(cache_dir))
    captured: list[str] = []

    def fake_run(command, check=False, **_kwargs):
        captured.extend(str(item) for item in command)

        class Result:
            returncode = 0

        return Result()

    monkeypatch.setattr(install_torch.subprocess, "run", fake_run)
    log_path = tmp_path / "install.log"
    assert install_torch.install("cu130", log_path) == 0
    assert "--cache-dir" in captured
    assert str(cache_dir) in captured
    assert cache_dir.is_dir()
