from pathlib import Path
import os

from thermoai import windows_desktop_startup as startup


def test_supervisor_reloads_only_on_verified_restart(monkeypatch, tmp_path):
    calls = []
    codes = iter([75, 0])
    def fake_call(command, cwd, env):
        calls.append((command, cwd, env.copy()))
        return next(codes)
    monkeypatch.setattr(startup.subprocess, "call", fake_call)
    monkeypatch.setattr(startup.time, "sleep", lambda _: None)
    entry = tmp_path / "run_api.py"
    assert startup.supervise(entry) == 0
    assert len(calls) == 2
    assert calls[0][2]["SOLARPV_BACKEND_RESTART_SUPERVISED"] == "1"
    assert calls[1][2]["SOLARPV_BACKEND_RESTART_EXPECTED_PORT"] == "8765"


def test_supervisor_does_not_restart_failed_child(monkeypatch, tmp_path):
    calls = []
    def fake_call(*args, **kwargs):
        calls.append(args)
        return 1
    monkeypatch.setattr(startup.subprocess, "call", fake_call)
    assert startup.supervise(tmp_path / "run_api.py") == 1
    assert len(calls) == 1


def test_autostart_restores_persistent_data_and_port(monkeypatch, tmp_path):
    home = tmp_path / "Files (Solar PV)"
    venv = home / "venv" / "Scripts"
    venv.mkdir(parents=True)
    (venv / "python.exe").touch()
    source = home / "app" / "2.13.0.35"
    source.mkdir(parents=True)
    # monkeypatch tracks the environment and cwd changes for test isolation.
    monkeypatch.setattr(startup.os, "environ", dict(os.environ))
    monkeypatch.setattr(startup.os, "chdir", lambda _: None)
    startup.prepare_autostart_environment(home, source / "run_api.py")
    assert startup.os.environ["SOLARPV_HOME"] == str(home.resolve())
    assert startup.os.environ["DRONETHERMO_DATA"] == str(home.resolve() / "data")
    assert startup.os.environ["SOLARPV_BACKEND_RESTART_EXPECTED_PORT"] == "8765"

def test_startup_file_quotes_windows_paths_and_is_opt_in(monkeypatch, tmp_path):
    home = tmp_path / "Files 100% (Solar PV)"
    venv = home / "venv" / "Scripts"
    venv.mkdir(parents=True)
    (venv / "python.exe").touch()
    entry = home / "run_api.py"
    target = tmp_path / startup.STARTUP_NAME
    monkeypatch.setattr(startup, "_startup_file", lambda: target)
    startup.refresh_windows_autostart(entry, home)
    assert not target.exists()
    (home / startup.OPT_IN_NAME).write_text("1", encoding="utf-8")
    startup.refresh_windows_autostart(entry, home)
    assert "100%% (Solar PV)" in target.read_text(encoding="utf-8")
    assert "--windows-autostart" in target.read_text(encoding="utf-8")
    startup.configure_windows_autostart(entry, home, False)
    assert not target.exists()
    assert not (home / startup.OPT_IN_NAME).exists()
