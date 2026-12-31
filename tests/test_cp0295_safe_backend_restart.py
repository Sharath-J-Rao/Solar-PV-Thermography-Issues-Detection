from pathlib import Path
import ast

ROOT=Path(__file__).resolve().parents[1]

def test_supervisor_is_only_enabled_on_fixed_port():
    api=(ROOT/"run_api.py").read_text(encoding="utf-8")
    launcher=(ROOT/"Launch_Solar_PV_Thermography_Detection_App.bat").read_text(encoding="utf-8")
    assert 'SOLARPV_BACKEND_RESTART_SUPERVISED") == "1" and port == DEFAULT_PORT' in api
    assert 'return 75 if restart_requested.is_set() else None' in api
    assert 'if errorlevel 75 if not errorlevel 76' in launcher
    assert 'SOLARPV_BACKEND_RESTART_EXPECTED_PORT=8765' in launcher
    assert 'refusing to switch ports' in api
    ast.parse(api)

def test_restart_requires_confirmation_and_checks_active_work_twice():
    src=(ROOT/"thermoai/api.py").read_text(encoding="utf-8")
    ast.parse(src)
    assert 'payload.get("confirm") is not True' in src
    assert src.count('blocker = _backend_restart_blocker()')==2
    assert 'SELECT COUNT(*) FROM jobs WHERE status IN' in src
    assert 'vlm_training_manager._proc.poll() is None' in src
    assert 'if restart_info["pending"]:' in src
    assert 'server.should_exit' in (ROOT/"run_api.py").read_text(encoding="utf-8")

def test_project_maintenance_reports_new_instance_not_just_http_ok():
    html=(ROOT/"thermoai/web/project_maintenance.html").read_text(encoding="utf-8")
    assert 'Restart backend' in html
    assert "s.instance_id!==data.instance_id" in html
    assert "confirm:true" in html
