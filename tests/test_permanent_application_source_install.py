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
    optional = (
        "Install_Training_Components.bat",
        "Install_MCP_Components.bat",
        "Install_Advanced_Localization_Components.bat",
        "Install_Module_Vector_Components.bat",
        "Install_ONNX_CUDA_Components.bat",
        "Install_ONNX_DirectML_Components.bat",
    )
    for filename in optional:
        content = (ROOT / filename).read_text(encoding="utf-8")
        assert "Install_Application_Source.ps1" in content, filename
        assert 'pip install -e "%APP_ROOT%[' not in content, filename
        if filename.startswith("Install_ONNX_"):
            assert 'pip install "%APP_DIR%[' in content, filename
            assert 'pip download --only-binary=:all:' in content, filename
            assert content.index("pip download") < content.index("pip uninstall"), filename
            assert "ORT_ROLLBACK_DIR" in content, filename
        else:
            assert 'pip install --upgrade "%APP_DIR%[' in content, filename
        assert 'set "PYTHONPATH=%APP_DIR%"' in content, filename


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
