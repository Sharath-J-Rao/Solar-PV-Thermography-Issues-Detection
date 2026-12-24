"""Regression guards for v2.9.68.10 (cp0117) — HR-117 One-Click Run All Tests, Unified API/CLI & Report Bundle."""
from __future__ import annotations

import io
import json
import sys
import time
import zipfile
from pathlib import Path

from thermoai.auth import required_role_for_request
from thermoai.test_runner import TestRunnerService, available_test_suites, build_isolated_test_env


def test_hr117_run_all_suite_env_isolation_and_report_bundle_zip(tmp_path: Path) -> None:
    suites = {s["id"]: s for s in available_test_suites()}
    assert "run_all" in suites
    assert "failed_only" in suites

    iso_env = build_isolated_test_env({
        "SOLARPV_HOME": "D:\\live\\Files",
        "SOLARPV_APP_HOME": "D:\\live\\Files",
        "HELIORISE_APP_HOME": "D:\\live\\Files",
        "PATH": "/usr/bin",
    })
    assert "SOLARPV_HOME" not in iso_env
    assert "SOLARPV_APP_HOME" not in iso_env
    assert "HELIORISE_APP_HOME" not in iso_env
    assert iso_env.get("PYTHONUTF8") == "1"
    assert iso_env.get("SOLARPV_MUTEX_NAMESPACE", "").startswith("Local\\SolarPVTestRunner_")

    repo = Path(__file__).resolve().parents[1]
    svc = TestRunnerService(app_root=repo, app_home=tmp_path)
    label, cmds = svc._build_commands("run_all", None)
    assert "Run All Tests" in label
    assert any("pytest" in " ".join(argv) for _d, argv in cmds)

    svc.start(
        "run_all",
        custom_commands=[(
            "Simulated verification summary",
            [sys.executable, "-c", 'print("=== 12 passed, 1 skipped in 0.42s ==="); print("ok")'],
        )],
    )
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        st = svc.get_status()["run"]
        if st["status"] != "running":
            break
        time.sleep(0.05)
    final_st = svc.get_status()["run"]
    assert final_st["status"] == "passed"
    assert final_st["counts"]["passed"] == 12
    assert final_st["counts"]["skipped"] == 1

    bname, zbytes = svc.build_report_bundle_zip()
    assert bname.startswith("heliorise_run_all_report_") and bname.endswith(".zip")
    with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
        assert zf.testzip() is None
        names = zf.namelist()
        assert len(names) == 3
        j_name = next(n for n in names if n.endswith(".json"))
        c_name = next(n for n in names if n.endswith(".csv"))
        l_name = next(n for n in names if n.endswith(".log"))
        jdoc = json.loads(zf.read(j_name).decode("utf-8"))
        assert jdoc["suite_id"] == "run_all"
        assert jdoc["status"] == "passed"
        assert jdoc["counts"]["passed"] == 12
        csv_txt = zf.read(c_name).decode("utf-8")
        assert "summary,run_all,passed,12,0,0,1" in csv_txt
        assert "12 passed, 1 skipped" in zf.read(l_name).decode("utf-8")


def test_hr117_unified_tests_api_rbac_tunnel_guard_and_ui_wiring() -> None:
    repo = Path(__file__).resolve().parents[1]
    assert required_role_for_request("POST", "/api/v1/tests/run-all") == "admin"
    assert required_role_for_request("POST", "/api/v1/tests/rerun-failed") == "admin"
    assert required_role_for_request("GET", "/api/v1/tests/status") == "admin"
    assert required_role_for_request("GET", "/api/v1/tests/report-bundle") == "admin"

    api_src = (repo / "thermoai" / "api.py").read_text(encoding="utf-8")
    assert '@app.post("/api/v1/tests/run-all"' in api_src
    assert '@app.post("/api/v1/tests/rerun-failed"' in api_src
    assert '@app.get("/api/v1/tests/report-bundle"' in api_src
    assert 'path.startswith("/api/v1/tests/")' in api_src

    html = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert '"/api/v1/tests/run-all"' in html
    assert '"/api/v1/tests/rerun-failed"' in html
    assert '"/api/v1/tests/report-bundle"' in html
    assert 'children: "Run All Tests"' in html
    assert 'children: "Re-Run Last Failed Tests Only"' in html
    assert 'children: "Download Bundle (JSON+CSV+LOG)"' in html
