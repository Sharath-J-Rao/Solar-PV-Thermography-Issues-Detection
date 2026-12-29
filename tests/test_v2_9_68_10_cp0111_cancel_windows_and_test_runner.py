"""Regression guards for v2.9.68.10 (cp0111) — Version Bump, Windows Cancel/Force-Stop Fix, Terminal Command Note & Test Runner Auto-Install."""
from __future__ import annotations

from pathlib import Path
import thermoai
from thermoai.job_lifecycle import JobLifecycleService
from thermoai.store import SQLiteStore
from thermoai.test_runner import TestRunnerService, available_test_suites


def test_hr111_cancel_repeat_click_unsticks_even_without_worker_pid_or_with_dead_pid(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    proj_id = store.ensure_default_project()["id"]
    run_id = store.create_run(proj_id, "training", {"run": "stuck_cancel_111"})
    svc = JobLifecycleService(store=store, app_home=tmp_path)

    # Case 1: Stuck training job with NO worker_pid attached -> click 1 sets cancelling, click 2 unconditionally cancels!
    jid1 = "train-no-pid-111"
    store.create_job(jid1, proj_id, run_id, "training", {})
    store.update_job(jid1, status="running", phase="training", message="Running Epoch 10/10")
    r1 = svc.cancel(jid1)
    assert r1["status"] == "cancelling"
    r2 = svc.cancel(jid1)
    assert r2["status"] == "cancelled"
    assert store.get_job_status(jid1)["status"] == "cancelled"

    # Case 2: Stuck training job with dead PID -> first click immediately finalizes cancelled!
    jid2 = "train-dead-pid-111"
    store.create_job(jid2, proj_id, run_id, "training", {})
    store.attach_worker_process(jid2, "training_process", 999999, "windows-filetime:123456")
    r3 = svc.cancel(jid2)
    assert r3["status"] == "cancelled"
    assert store.get_job_status(jid2)["status"] == "cancelled"


def test_hr111_version_bump_tests_included_auto_install_and_terminal_cancel_note(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    assert tuple(int(x) for x in thermoai.__version__.split(".")) >= (2, 9, 68, 10)

    # Install_Application_Source.ps1 MUST copy tests/ so workstation Run Tests finds all tests!
    ps_src = (root / "Install_Application_Source.ps1").read_text(encoding="utf-8")
    assert "'tests'" not in ps_src

    # TestRunnerService exposes install_test_tools & auto-installs missing pytest
    suite_ids = {s["id"] for s in available_test_suites()}
    assert "install_test_tools" in suite_ids
    tr_svc = TestRunnerService(app_root=root, app_home=tmp_path)
    st = tr_svc.get_status()
    assert "installed_tools" in st and st["tests_dir_present"] is True
    _lbl, cmds = tr_svc._build_commands("full_pytest", None)
    assert any("pytest" in " ".join(argv) for _, argv in cmds)

    # Windows GetExitCodeProcess == 259 check present in both store.py and process_tree.py
    assert "GetExitCodeProcess" in (root / "thermoai/store.py").read_text(encoding="utf-8")
    assert "GetExitCodeProcess" in (root / "thermoai/process_tree.py").read_text(encoding="utf-8")

    # Terminal force-close note & copy button directly below Cancel button in index.html
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "Note — Terminal force-close command" in html
    assert "run_training_worker" in html
    assert "taskkill /F /T /PID" in html
    assert "Install Pytest & Tools" in html
