"""Regression guards for v2.9.68.10 (cp0114) — WS14 Test Runner Env Isolation & PyCOLMAP Fallback Chain."""
from __future__ import annotations

from pathlib import Path
from thermoai.test_runner import build_isolated_test_env, extract_error_summary


def test_hr114_test_runner_strips_live_solarpv_home_and_places_short_summary_first() -> None:
    dirty = {
        "PATH": "/usr/bin",
        "SOLARPV_HOME": r"D:\Sharath(DONT DELETE)\Solar PV Thermography Detection\Files",
        "DRONETHERMO_DATA": r"D:\Sharath(DONT DELETE)\Solar PV Thermography Detection\Files\data",
        "SOLARPV_DEPLOY_MODE": "hosted",
        "SOLARPV_DATA_ROOT": r"D:\data",
        "SOLARPV_API_TOKEN": "secret-token-value-12345678901234567890",
    }
    clean = build_isolated_test_env(dirty, keep_app_home=False)
    assert "SOLARPV_HOME" not in clean
    assert "DRONETHERMO_DATA" not in clean
    assert "SOLARPV_DEPLOY_MODE" not in clean
    assert "SOLARPV_DATA_ROOT" not in clean
    assert "SOLARPV_API_TOKEN" not in clean
    assert clean["PATH"] == "/usr/bin"
    assert clean["PYTHONUNBUFFERED"] == "1"
    assert clean["MPLBACKEND"] == "Agg"

    # Preflight mode preserves SOLARPV_HOME so real install folder can be verified
    preflight_env = build_isolated_test_env(dirty, keep_app_home=True)
    assert preflight_env["SOLARPV_HOME"] == dirty["SOLARPV_HOME"]

    # extract_error_summary puts `short test summary info` FIRST so large runs never truncate it!
    long_pytest = (
        "================================== FAILURES ===================================\n"
        + ("detail line\n" * 500)
        + "=========================== short test summary info ===========================\n"
        + "FAILED tests/test_demo.py::test_x - AssertionError\n"
        + "1 failed, 700 passed in 10.0s\n"
    )
    summary = extract_error_summary(long_pytest, max_chars=250)
    assert summary.startswith("=========================== short test summary info ===========================")
    assert "FAILED tests/test_demo.py::test_x" in summary

    root = Path(__file__).resolve().parents[1]
    assert (root / "tests/conftest.py").is_file()
    conftest_src = (root / "tests/conftest.py").read_text(encoding="utf-8")
    assert '"SOLARPV_HOME"' in conftest_src and "autouse=True" in conftest_src
