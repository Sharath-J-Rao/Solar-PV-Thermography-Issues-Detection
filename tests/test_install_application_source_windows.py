from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.parametrize('version', ['2.9.2', '3.0.0', '2.1.10.73', '2.1.10.69.4'])
def test_permanent_source_installer_runs_with_windows_paths_containing_spaces_and_parentheses(tmp_path: Path, version: str) -> None:
    """Execute the PowerShell installer, including its reserved-variable-sensitive path logic."""
    if os.name != "nt":
        pytest.skip("The source installer is a Windows PowerShell entry point.")

    powershell = shutil.which("powershell.exe") or shutil.which("powershell")
    if not powershell:
        pytest.skip("Windows PowerShell is not available on this runner.")

    repository_root = Path(__file__).resolve().parents[1]
    installer = repository_root / "Install_Application_Source.ps1"
    assert installer.is_file()

    source_root = tmp_path / "ZIP extraction (SolarPV)" / "source"
    app_home = tmp_path / "permanent application (Solar PV)"
    output_file = tmp_path / "resolved source path (installer).txt"
    (source_root / "thermoai").mkdir(parents=True)
    app_home.mkdir(parents=True)

    (source_root / "pyproject.toml").write_text("[project]\nname='solarpv-test'\n", encoding="utf-8")
    (source_root / "run_api.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (source_root / "deployment_preflight.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (source_root / "thermoai" / "__init__.py").write_text("", encoding="utf-8")
    # The production installer requires all launcher prerequisites in its staged source.
    for required in ("Run_Installer_Locked.ps1", "Resolve_Application_Folder.ps1",
                     "Find_Python310.ps1", "Check_Real_Directory.ps1",
                     "Ensure_Application_Directories.ps1", "Install_Application_Source.ps1"):
        shutil.copy2(repository_root / required, source_root / required)

    completed = subprocess.run(
        [
            powershell,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(installer),
            "-SourceRoot",
            str(source_root),
            "-AppHome",
            str(app_home),
            "-AppVersion",
            version,
            "-OutputFile",
            str(output_file),
        ],
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )

    assert completed.returncode == 0, (
        f"PowerShell source installer failed with exit code {completed.returncode}.\n"
        f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    )

    installed_source = app_home / "app" / version
    assert installed_source.is_dir()
    assert (installed_source / "pyproject.toml").is_file()
    assert (installed_source / "run_api.py").is_file()
    assert (installed_source / "thermoai" / "__init__.py").is_file()
    assert output_file.is_file()
    actual_output = os.path.normcase(output_file.read_text(encoding="utf-8").strip())
    expected_output = os.path.normcase(str(installed_source.resolve()))
    assert actual_output == expected_output


@pytest.mark.parametrize("exit_code", [0, 7])
def test_locked_launcher_preserves_spaced_path_and_exit_code(tmp_path: Path, exit_code: int) -> None:
    if os.name != "nt":
        pytest.skip("Windows CMD and PowerShell required.")
    powershell = shutil.which("powershell.exe")
    if not powershell:
        pytest.skip("Windows PowerShell unavailable.")
    folder = tmp_path / "Sharath Solar PV (release)"
    folder.mkdir()
    batch = folder / "launch test.bat"
    batch.write_text(
        '@echo off\nif not "%SOLARPV_INSTALL_LOCK_HELD%"=="1" exit /b 99\n'
        f'exit /b {exit_code}\n', encoding="ascii"
    )
    helper = Path(__file__).resolve().parents[1] / "Run_Installer_Locked.ps1"
    isolated_env = {**os.environ, "SOLARPV_MUTEX_NAMESPACE": f"Local\\SolarPVTest_{os.getpid()}_{exit_code}"}
    result = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-File", str(helper), "-Installer", str(batch)],
        env=isolated_env,
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == exit_code, result.stdout + result.stderr
