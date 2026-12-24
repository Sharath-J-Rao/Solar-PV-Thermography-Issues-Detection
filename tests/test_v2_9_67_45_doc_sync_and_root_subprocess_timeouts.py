"""Regression guards for v2.9.67.45 (cp0011):
1. HR-45-TORCH-TIMEOUT-01: Zero untimed `subprocess.run` calls across ALL non-test `.py` files in the repository
   (including root entrypoints `install_torch.py`, `run_api.py`, `run_training_worker.py`, `deployment_preflight.py`,
   `onnx_provider_parity.py`); `install_torch.install()` passes `timeout` and returns `124` on `TimeoutExpired`.
2. HR-45-DOC-SYNC-01: All root tracking records (`PROJECT_STATE.json`, `CHANGELOG.md`, `PROJECT_AUDIT.md`,
   `PENDING_TASKS.md`, `REGRESSION_REGISTER.md`, `TEST_RESULTS.md`, and `BUILD_INFO_v{__version__}.json`) match
   `thermoai.__version__`.
"""
from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path

import install_torch
import thermoai


def test_zero_untimed_subprocess_run_across_all_non_test_python_files() -> None:
    root = Path(__file__).resolve().parents[1]
    checked = 0
    for py_p in sorted(root.rglob("*.py")):
        rel = py_p.relative_to(root).as_posix()
        if rel.startswith("tests/"):
            continue
        checked += 1
        tree = ast.parse(py_p.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and ast.unparse(node.func).endswith("subprocess.run"):
                kws = {kw.arg for kw in node.keywords}
                assert "timeout" in kws, f"Untimed subprocess.run in {rel}:{node.lineno}"
    assert checked >= 128


def test_install_torch_passes_timeout_and_handles_timeout_expired(tmp_path: Path, monkeypatch) -> None:
    seen_timeouts: list[int | None] = []

    def _ok_run(cmd, check=False, **kwargs):
        seen_timeouts.append(kwargs.get("timeout"))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setenv("SOLARPV_PIP_INSTALL_TIMEOUT_SECONDS", "1800")
    monkeypatch.setattr(install_torch.subprocess, "run", _ok_run)
    assert install_torch.install("cu130", tmp_path / "torch.log") == 0
    assert seen_timeouts == [1800, 1800]

    def _timeout_run(cmd, check=False, **kwargs):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=kwargs.get("timeout", 120))

    monkeypatch.setattr(install_torch.subprocess, "run", _timeout_run)
    assert install_torch.install("cu130", tmp_path / "torch_timeout.log") == 124


def test_all_root_tracking_documents_match_active_package_version() -> None:
    root = Path(__file__).resolve().parents[1]
    ver = thermoai.__version__

    assert (root / f"BUILD_INFO_v{ver}.json").is_file()
    ps = json.loads((root / "PROJECT_STATE.json").read_text(encoding="utf-8"))
    assert ps["version"] == ver
    assert f"v{ver}_" in ps["archive_filename"]
    assert f"## [{ver}]" in (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## Release `{ver}`" in (root / "PROJECT_AUDIT.md").read_text(encoding="utf-8")
    assert ver in (root / "PENDING_TASKS.md").read_text(encoding="utf-8")
    assert ver in (root / "REGRESSION_REGISTER.md").read_text(encoding="utf-8")
    assert ver in (root / "TEST_RESULTS.md").read_text(encoding="utf-8")
