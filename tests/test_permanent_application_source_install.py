from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_main_launcher_installs_and_runs_from_permanent_versioned_source() -> None:
    launcher = (ROOT / "Launch_Solar_PV_Thermography_Detection_App.bat").read_text(encoding="utf-8")
    assert "Install_Application_Source.ps1" in launcher
    assert r"%INSTALL_DIR%\\app\\%APP_VERSION%" in launcher or "APP_DIR" in launcher
    assert 'pip install -e "%APP_ROOT%[' not in launcher
    assert 'pip install --upgrade "%APP_DIR%[' in launcher
    assert 'set "PYTHONPATH=%APP_DIR%"' in launcher
    assert '"%APP_DIR%\\run_api.py"' in launcher
    assert '--app-root "%APP_DIR%"' in launcher


def test_optional_installers_share_permanent_non_editable_application_source() -> None:
    optional = {
        "Install_Training_Components.bat": "Training",
        "Install_MCP_Components.bat": "MCP",
        "Install_Advanced_Localization_Components.bat": "AdvancedLocalization",
        "Install_Module_Vector_Components.bat": "ModuleVector",
        "Install_ONNX_CUDA_Components.bat": "OnnxCuda",
        "Install_ONNX_DirectML_Components.bat": "OnnxDirectML",
        "Install_VLM_LoRA_Components.bat": "VlmLora",
    }
    for filename, comp_id in optional.items():
        content = (ROOT / filename).read_text(encoding="utf-8")
        assert "Run_Installer_Locked.ps1" in content, filename
        assert "Install_Component.ps1" in content, filename
        assert f'-Component "{comp_id}"' in content, filename
        assert len(content.splitlines()) <= 30, f"{filename} should remain a thin wrapper"

    ps1 = (ROOT / "Install_Component.ps1").read_text(encoding="utf-8")
    assert "Install_Application_Source.ps1" in ps1
    assert "pip install -e" not in ps1
    assert "'--only-binary=:all:'" in ps1
    assert ps1.index("'download'") < ps1.index("pip uninstall")
    assert "ORT_ROLLBACK_DIR" in ps1
    assert "$env:PYTHONPATH = $appDir" in ps1
    assert "finally {" in ps1 and "$instMutex.ReleaseMutex()" in ps1


def test_permanent_source_installer_uses_staging_and_excludes_runtime_state() -> None:
    installer = (ROOT / "Install_Application_Source.ps1").read_text(encoding="utf-8")
    for required in ("SOURCE_INSTALL_VERSION.txt", "pyproject.toml", "run_api.py", "deployment_preflight.py"):
        assert required in installer
    for excluded in ("'.git'", "'venv'", "'app'", "'data'", "'models'", "'runs'", "'logs'", "'cache'"):
        assert excluded in installer
    assert ".stage-" in installer
    assert ".old-" in installer
    assert "ReparsePoint" in installer
    assert "New-Item -ItemType Directory -Path $To -Force" in installer
    assert "$excludedDirectories -contains $name.ToLowerInvariant()" in installer
    assert ".Contains($name.ToLowerInvariant())" not in installer


def test_python310_startup_compatibility_contract() -> None:
    """Guard against the startup regression that rejected existing Python 3.10 environments."""
    launcher = (ROOT / "Launch_Solar_PV_Thermography_Detection_App.bat").read_text(encoding="utf-8")
    finder = (ROOT / "Find_Python310.ps1").read_text(encoding="utf-8")
    metadata = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    preflight = (ROOT / "thermoai" / "deployment.py").read_text(encoding="utf-8")
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert launcher.count("sys.version_info >= (3,10)") == 2
    assert "else 'tomli'" in launcher
    assert 'RUNTIME_DEPS_REV=9' in launcher
    assert 'sys.version_info >= (3,10)' in finder
    assert "Python310" in finder
    assert 'requires-python = ">=3.10"' in metadata
    assert "tomli>=2; python_version < '3.11'" in metadata
    assert "Pillow>=12,<13; python_version < '3.11'" in metadata
    assert "Pillow>=13,<14; python_version >= '3.11'" in metadata
    assert 'sys.version_info >= (3, 10)' in preflight
    assert "filelock>=3.32.7,<4; python_version < '3.11'" in metadata
    assert "filelock>=4.3,<5; python_version >= '3.11'" in metadata
    assert 'python-version: "3.10"' in ci
    assert 'os: windows-latest' in ci
