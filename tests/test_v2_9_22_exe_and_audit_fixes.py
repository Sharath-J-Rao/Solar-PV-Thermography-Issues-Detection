"""Regression tests for v2.9.22 frozen Windows .exe runtime support, bundle paths, and email/Docker fixes."""
from __future__ import annotations

import ast
import io
import os
import sys
from pathlib import Path
from unittest.mock import patch


def test_bundle_paths_resolves_frozen_meipass_and_source_assets(tmp_path: Path) -> None:
    from thermoai import bundle_paths

    assert bundle_paths.is_frozen_exe() is False
    classes_path = bundle_paths.resolve_bundled_path("config", "classes.json")
    assert classes_path.is_file()
    ui_path = bundle_paths.resolve_bundled_path("thermoai", "web", "index.html")
    assert ui_path.is_file()

    fake_meipass = tmp_path / "_mei_bundle"
    (fake_meipass / "config").mkdir(parents=True)
    fake_classes = fake_meipass / "config" / "classes.json"
    fake_classes.write_text("{}", encoding="utf-8")
    with patch.object(sys, "frozen", True, create=True), patch.object(sys, "_MEIPASS", str(fake_meipass), create=True):
        assert bundle_paths.is_frozen_exe() is True
        assert bundle_paths.bundle_root() == fake_meipass.resolve()
        assert bundle_paths.resolve_bundled_path("config", "classes.json") == fake_classes


def test_run_api_noconsole_stream_guard_and_internal_subcommands(tmp_path: Path) -> None:
    import types
    fake_uvicorn = types.ModuleType("uvicorn")
    with patch.dict(sys.modules, {"uvicorn": fake_uvicorn}):
        import run_api

    orig_out, orig_err = sys.stdout, sys.stderr
    try:
        with patch.dict(os.environ, {"SOLARPV_HOME": str(tmp_path)}):
            sys.stdout = None  # type: ignore[assignment]
            sys.stderr = None  # type: ignore[assignment]
            run_api._ensure_standard_streams()
            assert sys.stdout is not None and sys.stderr is not None
            print("frozen-stream-ok", flush=True)
            sys.stdout.close()
    finally:
        sys.stdout = orig_out
        sys.stderr = orig_err

    assert run_api._dispatch_internal_subcommand([]) is None
    assert run_api._dispatch_internal_subcommand(["--unknown-flag"]) is None

    db_path = tmp_path / "worker_hc.sqlite3"
    buf = io.StringIO()
    with patch.object(sys, "stdout", buf):
        rc = run_api._dispatch_internal_subcommand(["--internal-training-worker", "--database", str(db_path), "--healthcheck"])
    assert rc == 0
    assert '"status": "ok"' in buf.getvalue()


def test_frozen_exe_preflight_skips_bat_and_pip_checks(tmp_path: Path) -> None:
    from thermoai.deployment import run_preflight

    fake_bundle = tmp_path / "frozen_app"
    (fake_bundle / "config").mkdir(parents=True)
    (fake_bundle / "thermoai" / "web").mkdir(parents=True)
    root = Path(__file__).resolve().parents[1]
    (fake_bundle / "config" / "classes.json").write_bytes((root / "config" / "classes.json").read_bytes())
    (fake_bundle / "config" / "classes_v1.json").write_bytes((root / "config" / "classes_v1.json").read_bytes())
    (fake_bundle / "thermoai" / "web" / "index.html").write_text("<html></html>", encoding="utf-8")

    with patch.object(sys, "frozen", True, create=True), patch.object(sys, "_MEIPASS", str(fake_bundle), create=True):
        report = run_preflight(fake_bundle, tmp_path / "home")
    by_name = {c["name"]: c["status"] for c in report["checks"]}
    assert by_name["application_tree"] == "passed"
    assert by_name["version_consistency"] == "passed"
    assert by_name["pip_dependency_consistency"] == "passed"
    assert by_name["class_taxonomy"] == "passed"


def test_email_auto_and_failure_flags_persist_in_encrypted_secret_store(tmp_path: Path) -> None:
    from thermoai import email_delivery as mail

    assert mail.auto_enabled(tmp_path) is False
    assert mail.failure_notifications_enabled(tmp_path) is False
    mail.save_email_config(
        tmp_path,
        {
            "SOLARPV_EMAIL_ENABLED": "1",
            "SOLARPV_EMAIL_AUTO": "1",
            "SOLARPV_EMAIL_FAILURE": "1",
            "SOLARPV_EMAIL_TO": "alerts@example.com",
        },
    )
    assert mail.enabled(tmp_path) is True
    assert mail.auto_enabled(tmp_path) is True
    assert mail.failure_notifications_enabled(tmp_path) is True


def test_pyinstaller_spec_and_email_ui_controls_valid() -> None:
    root = Path(__file__).resolve().parents[1]
    spec_file = root / "SolarPV.spec"
    assert spec_file.is_file()
    ast.parse(spec_file.read_text(encoding="utf-8"), filename="SolarPV.spec")
    spec_text = spec_file.read_text(encoding="utf-8")
    assert "classes.json" in spec_text and "dji_thermal_sdk" in spec_text and "run_training_worker" in spec_text

    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="emAuto"' in html and 'id="emFailure"' in html
    assert "failure_notifications:" in html
