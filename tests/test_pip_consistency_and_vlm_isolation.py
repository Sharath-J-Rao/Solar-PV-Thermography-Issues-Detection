"""Regression guards for scoped runtime pip consistency, mcp/pydantic floor alignment, auto-heal, and isolated VLM LoRA venv."""
from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

from thermoai import __version__, deployment
from thermoai.vlm_trainer import resolve_lora_trainer_command


def test_pyproject_enforces_mcp_compatible_floors_and_no_mcp_no_deps_poison_pill() -> None:
    root = Path(__file__).resolve().parents[1]
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert '"pydantic>=2.11.0,<3"' in pyproject
    assert '"PyJWT>=2.15.0,<3"' in pyproject
    assert '"anyio>=4.5,<5"' in pyproject
    assert '"httpx>=0.27.1,<1"' in pyproject
    assert '"mcp>=1.30.0,<2"' in pyproject

    for script_name in ("Launch_Solar_PV_Thermography_Detection_App.bat", "Install_MCP_Components.bat", "Install_Component.ps1"):
        txt = (root / script_name).read_text(encoding="utf-8")
        assert "--no-deps" not in txt, f"Dangerous --no-deps remained in {script_name}"
    assert "Version('1.30.0')" in (root / "Launch_Solar_PV_Thermography_Detection_App.bat").read_text(encoding="utf-8")
    assert "Version('1.30.0')" in (root / "Install_Component.ps1").read_text(encoding="utf-8")


def test_pip_consistency_ignores_llamafactory_and_gradio_conflicts_from_ws14_log() -> None:
    root = Path(__file__).resolve().parents[1]
    managed = deployment.heliorise_managed_distributions(root)
    assert "drone-thermoai-engine" in managed
    assert "numpy" in managed
    assert "pillow" in managed
    assert "fastapi" in managed
    assert "mcp" in managed
    assert "llamafactory" not in managed
    assert "gradio" not in managed

    ws14_pip_check_output = (
        "llamafactory 0.9.3 has requirement numpy<2.0.0, but you have numpy 2.2.6.\n"
        "gradio 5.31.0 has requirement pillow<12.0,>=8.0, but you have pillow 12.3.0.\n"
    )
    ok, detail = deployment.evaluate_pip_check_output(1, ws14_pip_check_output, managed_distributions=managed)
    assert ok is True
    assert "ignored unrelated third-party metadata conflict" in detail
    assert "llamafactory 0.9.3" in detail
    assert "gradio 5.31.0" in detail


def test_ws14_mcp_pydantic_2_10_6_conflict_remediation_and_scoped_extras() -> None:
    root = Path(__file__).resolve().parents[1]
    ws14_mcp_conflict = (
        'mcp 1.30.0 has requirement pydantic<3.0.0,>=2.11.0; python_version < "3.14", but you have pydantic 2.10.6.\n'
    )
    all_managed = deployment.heliorise_managed_distributions(root)
    remediations = deployment.extract_pip_conflict_remediations(ws14_mcp_conflict, target_distributions=all_managed)
    assert remediations == ["pydantic<3.0.0,>=2.11.0"]

    calls: list[list[str]] = []

    class _Proc:
        def __init__(self, rc: int, out: str) -> None:
            self.returncode = rc
            self.stdout = out
            self.stderr = ""

    responses = [
        _Proc(1, ws14_mcp_conflict),
        _Proc(0, "Successfully installed pydantic-2.12.3\n"),
        _Proc(0, "No broken requirements found.\n"),
    ]

    def _fake_run(cmd, **_kwargs):
        calls.append([str(c) for c in cmd])
        return responses.pop(0)

    with patch.object(deployment.subprocess, "run", side_effect=_fake_run):
        assert deployment.main(["--app-root", str(root), "--pip-check-only", "--extras", "raster,image,cuda,mcp", "--heal"]) == 0
    assert any("pydantic<3.0.0,>=2.11.0" in c for c in calls if "install" in c)

    core_only = deployment.heliorise_managed_distributions(root, extras={"raster", "image", "cuda"})
    assert "mcp" not in core_only
    ok_core, detail_core = deployment.evaluate_pip_check_output(
        1,
        ws14_mcp_conflict,
        managed_distributions=core_only,
        advisory_distributions=all_managed - core_only,
    )
    assert ok_core is True
    assert "non-blocking optional extra conflict" in detail_core


def test_pip_consistency_fails_closed_on_heliorise_core_or_unparseable_conflicts() -> None:
    root = Path(__file__).resolve().parents[1]
    core_managed = deployment.heliorise_managed_distributions(root, extras={"raster", "image", "cuda"})

    core_conflict = (
        "llamafactory 0.9.3 has requirement numpy<2.0.0, but you have numpy 2.2.6.\n"
        "rasterio 1.4.4 requires affine, which is not installed.\n"
    )
    ok, detail = deployment.evaluate_pip_check_output(1, core_conflict, managed_distributions=core_managed)
    assert ok is False
    assert "rasterio 1.4.4" in detail
    assert "llamafactory" not in detail

    unknown_line = "ERROR: corrupted package metadata entry in site-packages\n"
    ok_unk, detail_unk = deployment.evaluate_pip_check_output(1, unknown_line, managed_distributions=core_managed)
    assert ok_unk is False
    assert "corrupted package metadata" in detail_unk


def test_deployment_cli_pip_check_only_exit_codes() -> None:
    root = Path(__file__).resolve().parents[1]

    class _Proc:
        def __init__(self, rc: int, out: str) -> None:
            self.returncode = rc
            self.stdout = out
            self.stderr = ""

    with patch.object(
        deployment.subprocess,
        "run",
        return_value=_Proc(
            1,
            "llamafactory 0.9.3 has requirement numpy<2.0.0, but you have numpy 2.2.6.\n"
            "gradio 5.31.0 has requirement pillow<12.0,>=8.0, but you have pillow 12.3.0.\n",
        ),
    ):
        assert deployment.main(["--app-root", str(root), "--pip-check-only"]) == 0

    with patch.object(
        deployment.subprocess,
        "run",
        return_value=_Proc(
            1,
            f"drone-thermoai-engine {__version__} requires Pillow<13,>=12, but you have pillow 11.3.0.\n",
        ),
    ):
        assert deployment.main(["--app-root", str(root), "--pip-check-only"]) == 1


def test_launchers_use_scoped_pip_check_and_vlm_lora_uses_isolated_venv(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    for script_name in ("Launch_Solar_PV_Thermography_Detection_App.bat", "Install_Component.ps1"):
        content = (root / script_name).read_text(encoding="utf-8")
        assert "-m pip check" not in content, script_name
        assert "--pip-check-only" in content, script_name
        assert "--extras" in content, script_name
        assert "--heal" in content, script_name

    for bat_name in (
        "Install_Advanced_Localization_Components.bat",
        "Install_MCP_Components.bat",
        "Install_Module_Vector_Components.bat",
        "Install_ONNX_CUDA_Components.bat",
        "Install_ONNX_DirectML_Components.bat",
        "Install_Training_Components.bat",
        "Install_VLM_LoRA_Components.bat",
    ):
        content = (root / bat_name).read_text(encoding="utf-8")
        assert "Install_Component.ps1" in content and "-m pip check" not in content, bat_name

    assert "venv_vlm_lora" in (root / "Install_Component.ps1").read_text(encoding="utf-8")

    fake_home = tmp_path / "app_home"
    bin_dir = fake_home / "venv_vlm_lora" / ("Scripts" if os.name == "nt" else "bin")
    bin_dir.mkdir(parents=True)
    cli_name = "llamafactory-cli.exe" if os.name == "nt" else "llamafactory-cli"
    cli_file = bin_dir / cli_name
    cli_file.write_bytes(b"stub")
    resolved = resolve_lora_trainer_command(app_home=fake_home)
    assert resolved["available"] is True
    assert resolved["engine"] == "llamafactory-cli"
    assert Path(resolved["path"]) == cli_file
