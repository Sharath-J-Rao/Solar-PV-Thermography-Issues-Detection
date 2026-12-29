"""In-app hardware/environment test runner for target-host suites (pytest, GPU/CUDA, preflight, lint/types)."""
from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import logging
import argparse
import csv
import io
import json
import os
import zipfile
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from typing import Any

from .core.time_utils import utc_now_iso as _utc_now_iso

logger = logging.getLogger(__name__)

_SAFE_FILTER_RE = re.compile(r"^[A-Za-z0-9_ .:/-]{1,120}$")
_MAX_OUTPUT_CHARS = 260_000
_ISOLATED_TEST_STRIP_ENV_VARS: frozenset[str] = frozenset({
    "SOLARPV_HOME",
    "SOLARPV_APP_HOME",
    "HELIORISE_APP_HOME",
    "HELIORISE_HOME",
    "DRONETHERMO_DATA",
    "SOLARPV_DEPLOY_MODE",
    "SOLARPV_DATA_ROOT",
    "SOLARPV_API_TOKEN",
    "SOLARPV_ALLOWED_HOSTS",
    "SOLARPV_JWT_SECRET",
    "SOLARPV_JWT_PUBLIC_KEY",
    "SOLARPV_JWT_JWKS_URL",
    "SOLARPV_JWT_ALGORITHMS",
    "SOLARPV_JWT_ISSUER",
    "SOLARPV_JWT_AUDIENCE",
    "SOLARPV_ALLOWED_TENANT_ID",
    "SOLARPV_VERSION_STATE_FILE",
    "SOLARPV_SHARED_STATE_DIR",
    "SOLARPV_INFERENCE_DISPATCH_MODE",
    "SOLARPV_TRAINING_DISPATCH_MODE",
    "SOLARPV_INFERENCE_ONLY",
    "SOLARPV_ENABLE_AI_COPILOT",
    "SOLARPV_ENABLE_EXTERNAL_CLIENT_API",
    "SOLARPV_ENABLE_HOSTED_DOCS",
    "SOLARPV_ALLOW_HOSTED_TEST_RUNNER",
    "SOLARPV_MCP_AUTO_APPROVE",
    "SOLARPV_MCP_AUTO_APPROVE_TOOLS",
    "SOLARPV_RATE_LIMIT_RPM",
    "SOLARPV_TRAINING_CANCEL_GRACE_SECONDS",
    "SOLARPV_WORKER_CANCEL_GRACE_SECONDS",
    "SOLARPV_EMAIL_ENABLED",
    "SOLARPV_EMAIL_PROVIDER",
    "SOLARPV_EMAIL_TO",
    "SOLARPV_EMAIL_FROM",
    "SOLARPV_SMTP_USER",
    "SOLARPV_SMTP_PASSWORD",
    "SOLARPV_SMTP_HOST",
})


def build_isolated_test_env(base_env: dict[str, str] | None = None, *, keep_app_home: bool = False) -> dict[str, str]:
    """Return a clean subprocess environment with live API-server SOLARPV_* variables stripped."""
    env = dict(os.environ if base_env is None else base_env)
    if not keep_app_home:
        for key in _ISOLATED_TEST_STRIP_ENV_VARS:
            env.pop(key, None)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("MPLBACKEND", "Agg")
    if not keep_app_home:
        env["SOLARPV_MUTEX_NAMESPACE"] = f"Local\\SolarPVTestRunner_{os.getpid()}"
    return env


def detect_installed_test_tools() -> dict[str, bool]:
    """Check which optional dev/test packages are currently installed in the active venv."""
    out: dict[str, bool] = {}
    for pkg in ("pytest", "httpx", "ruff", "mypy"):
        try:
            out[pkg] = importlib.util.find_spec(pkg) is not None
        except (ImportError, ValueError):
            out[pkg] = False
    return out


def available_test_suites() -> list[dict[str, str]]:
    """Return the built-in target-host test suites selectable in the Test Runner window."""
    return [
        {
            "id": "run_all",
            "label": "Run All Tests (Full Pytest + Orchestrator Verification)",
            "description": "One-click unattended run executing the complete pytest suite plus Autonomous Copilot Sequence & Multi-Tech Orchestrator verification with downloadable JSON/CSV/LOG report bundle.",
            "command_hint": "pytest -q --tb=short + orchestrator verification",
        },
        {
            "id": "full_pytest",
            "label": "Full Pytest Suite (All Latest Tests)",
            "description": "Runs the complete repository pytest suite including FastAPI, Rasterio, ONNX, Ultralytics, MCP, and PyYAML tests (auto-installs pytest/httpx if missing).",
            "command_hint": "pytest -q --tb=short",
        },
        {
            "id": "gpu_acceptance",
            "label": "GPU / CUDA, Preflight & Training Acceptance",
            "description": "Runs deployment_preflight, CUDA/TorchVision NMS & AMP/SE/hang-fix/MCP/security acceptance suites on your local NVIDIA GPU.",
            "command_hint": "deployment_preflight + GPU/training/MCP/security pytest",
        },
        {
            "id": "recent_regressions",
            "label": "Recent Checkpoints (cp0081–cp0111)",
            "description": "Fast run covering Make Dataset, keep-latest dedup, Run Scheduler, oversized EXIF, MCP AFK VLM training, security, and cancel/hang fixes.",
            "command_hint": "pytest tests/test_v2_9_68_*.py -q --tb=short",
        },
        {
            "id": "static_lint_types",
            "label": "Preflight, Ruff Lint & Mypy Type Checks",
            "description": "Runs deployment_preflight.py, ruff checks, and mypy across all 28 typed core modules (auto-installs ruff/mypy if missing).",
            "command_hint": "deployment_preflight + ruff + mypy",
        },
        {
            "id": "failed_only",
            "label": "Re-Run Last Failed Tests Only",
            "description": "Quickly re-runs only tests that failed in the previous pytest run (`pytest --lf`).",
            "command_hint": "pytest --lf -q --tb=short",
        },
        {
            "id": "install_test_tools",
            "label": "Install / Repair Test Tools (pytest, httpx, ruff, mypy)",
            "description": "Installs pytest, httpx, ruff, and mypy into this HelioRise venv so all local test suites run cleanly.",
            "command_hint": "pip install pytest httpx ruff mypy",
        },
    ]


def parse_pytest_summary(output_text: str) -> dict[str, int]:
    """Extract passed/failed/errors/skipped/warnings counts from pytest output."""
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "warnings": 0}
    if not output_text:
        return counts
    for line in reversed(output_text.splitlines()):
        low = line.strip().lower()
        if not low:
            continue
        if any(tok in low for tok in (" passed", " failed", " error", " skipped")) and (" in " in low or "===" in low):
            for key, pat in (
                ("passed", r"(\d+)\s+passed"),
                ("failed", r"(\d+)\s+failed"),
                ("errors", r"(\d+)\s+errors?"),
                ("skipped", r"(\d+)\s+skipped"),
                ("warnings", r"(\d+)\s+warnings?"),
            ):
                m = re.search(pat, low)
                if m:
                    counts[key] = int(m.group(1))
            if any(counts.values()):
                break
    return counts


def extract_error_summary(output_text: str, *, max_chars: int = 80_000) -> str:
    """Extract failure/error blocks with `short test summary info` placed FIRST so large runs never hide the summary."""
    if not output_text:
        return ""
    lines = output_text.splitlines()
    summary_idx: int | None = None
    detail_idx: int | None = None
    for idx, ln in enumerate(lines):
        s = ln.strip()
        if "short test summary info" in s and s.startswith("==="):
            summary_idx = idx
        elif detail_idx is None and (
            ("FAILURES" in s and s.startswith("==="))
            or ("ERRORS" in s and s.startswith("==="))
        ):
            detail_idx = idx
    if summary_idx is not None:
        short_block = "\n".join(lines[summary_idx:]).strip()
        if detail_idx is not None and detail_idx < summary_idx:
            details_block = "\n".join(lines[detail_idx:summary_idx]).strip()
            combined = f"{short_block}\n\n{details_block}"
            return combined[:max_chars]
        return short_block[:max_chars]
    if detail_idx is not None:
        return "\n".join(lines[detail_idx:]).strip()[:max_chars]

    err_lines: list[str] = []
    capture_tb = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("Traceback (most recent call last):"):
            capture_tb = True
            err_lines.append(ln)
            continue
        if capture_tb:
            err_lines.append(ln)
            if s and not ln.startswith(" ") and not ln.startswith("\t") and ":" in s:
                capture_tb = False
            continue
        if re.match(r"^(FAILED|ERROR|E\s+|\[FAIL\]|AssertionError|ImportError|ModuleNotFoundError|RuntimeError)", s):
            err_lines.append(ln)
    if err_lines:
        return "\n".join(err_lines).strip()[:max_chars]
    return ""


class TestRunnerService:
    """Thread-safe, cancellable subprocess runner for executing local/host test suites from the UI."""

    def __init__(self, *, app_root: Path, app_home: Path) -> None:
        self.app_root = Path(app_root).expanduser().resolve()
        self.app_home = Path(app_home).expanduser().resolve()
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._stop_requested = False
        self._state: dict[str, Any] = self._empty_state()

    def _empty_state(self) -> dict[str, Any]:
        return {
            "status": "idle",
            "suite_id": None,
            "suite_label": None,
            "started_utc": None,
            "finished_utc": None,
            "elapsed_seconds": 0.0,
            "return_code": None,
            "counts": {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "warnings": 0},
            "error_summary": "",
            "output": "",
            "commands_run": [],
        }

    def get_status(self) -> dict[str, Any]:
        """Execute get status on ``TestRunnerService``."""
        with self._lock:
            st = dict(self._state)
            st["counts"] = dict(self._state.get("counts") or {})
            st["commands_run"] = list(self._state.get("commands_run") or [])
        return {
            "suites": available_test_suites(),
            "run": st,
            "installed_tools": detect_installed_test_tools(),
            "tests_dir_present": (self.app_root / "tests").is_dir(),
            "app_root": str(self.app_root),
            "python_executable": sys.executable,
        }

    def clear(self) -> dict[str, Any]:
        """Execute clear on ``TestRunnerService``."""
        with self._lock:
            if self._state.get("status") == "running":
                raise RuntimeError("Cannot clear test output while tests are actively running.")
            self._state = self._empty_state()
        return self.get_status()

    def _build_commands(self, suite_id: str, filter_expr: str | None) -> tuple[str, list[tuple[str, list[str]]]]:
        suites_by_id = {s["id"]: s for s in available_test_suites()}
        if suite_id not in suites_by_id:
            raise ValueError(f"Unsupported test suite: {suite_id!r}")
        label = suites_by_id[suite_id]["label"]

        safe_filter: str | None = None
        if filter_expr is not None and str(filter_expr).strip():
            cand = str(filter_expr).strip()
            if not _SAFE_FILTER_RE.fullmatch(cand) or ".." in cand:
                raise ValueError("Filter expression contains disallowed characters.")
            safe_filter = cand

        py = sys.executable
        tools = detect_installed_test_tools()
        k_args = ["-k", safe_filter] if safe_filter else []

        def _pip_install_cmd(pkgs: list[str]) -> tuple[str, list[str]]:
            return (
                f"Auto-install missing test package(s): {', '.join(pkgs)}",
                [py, "-m", "pip", "install", *pkgs, "--disable-pip-version-check", "--no-input"],
            )

        if suite_id == "install_test_tools":
            return label, [(
                "Install pytest, httpx, ruff & mypy into active venv",
                [py, "-m", "pip", "install", "--upgrade", "pytest", "httpx", "ruff", "mypy", "--disable-pip-version-check", "--no-input"],
            )]

        if suite_id in {"run_all", "full_pytest", "failed_only", "recent_regressions"}:
            cmds: list[tuple[str, list[str]]] = []
            missing_py = [p for p in ("pytest", "httpx") if not tools.get(p)]
            if missing_py:
                cmds.append(_pip_install_cmd(missing_py))
            if suite_id == "run_all":
                cmds.append(("Full pytest suite", [py, "-m", "pytest", "-q", "--tb=short", *k_args]))
                orch_targets = [
                    rel for rel in (
                        "tests/test_v2_9_68_8_cp0100_train_run_scheduler.py",
                        "tests/test_v2_9_68_9_cp0108_training_hang_cancel_and_scheduler_layout.py",
                        "tests/test_v2_9_68_10_cp0117_run_all_tests_and_bundle.py",
                        "tests/test_v2_9_68_10_cp0118_autonomous_copilot_sequence.py",
                    )
                    if (self.app_root / rel).is_file()
                ]
                if orch_targets:
                    cmds.append((
                        "Autonomous Copilot Sequence & Multi-Tech Orchestrator Verification",
                        [py, "-m", "pytest", *orch_targets, "-q", "--tb=short"],
                    ))
            elif suite_id == "full_pytest":
                cmds.append(("Full pytest suite", [py, "-m", "pytest", "-q", "--tb=short", *k_args]))
            elif suite_id == "failed_only":
                cmds.append(("Re-run last failed tests", [py, "-m", "pytest", "--lf", "-q", "--tb=short", *k_args]))
            else:
                recent_files = sorted(
                    str(p.relative_to(self.app_root).as_posix())
                    for p in (self.app_root / "tests").glob("test_v2_9_68_*.py")
                ) if (self.app_root / "tests").is_dir() else []
                targets = recent_files or ["tests"]
                cmds.append(("Recent checkpoint regression suites", [py, "-m", "pytest", *targets, "-q", "--tb=short", *k_args]))
            return label, cmds

        if suite_id == "gpu_acceptance":
            gpu_targets = [
                rel for rel in (
                    "tests/test_yolo26_obb.py",
                    "tests/test_full_taxonomy_training.py",
                    "tests/test_mcp_server.py",
                    "tests/test_v2_9_67_39_amp_half_bias_dtype_and_se_oracle.py",
                    "tests/test_v2_9_67_96_post_training_hang_fast_cleanup_and_dataloader_teardown.py",
                    "tests/test_v2_9_68_9_cp0101_jpeg_metadata_and_issue_crop_exports.py",
                    "tests/test_v2_9_68_9_cp0108_training_hang_cancel_and_scheduler_layout.py",
                    "tests/test_v2_9_68_9_cp0109_test_runner_fast_cancel_and_mcp_data_access.py",
                    "tests/test_v2_9_68_9_cp0110_security_audit_and_hardening.py",
                    "tests/test_v2_9_68_10_cp0111_cancel_windows_and_test_runner.py",
                )
                if (self.app_root / rel).is_file()
            ]
            cmds = [
                ("Deployment & CUDA Preflight", [py, str(self.app_root / "deployment_preflight.py"), "--app-root", str(self.app_root)]),
            ]
            missing_py = [p for p in ("pytest", "httpx") if not tools.get(p)]
            if missing_py:
                cmds.append(_pip_install_cmd(missing_py))
            if gpu_targets:
                cmds.append(("GPU / Training / MCP / Security Acceptance Pytest", [py, "-m", "pytest", *gpu_targets, "-q", "--tb=short", *k_args]))
            return label, cmds

        if suite_id == "static_lint_types":
            cmds = [
                ("Deployment Preflight", [py, str(self.app_root / "deployment_preflight.py"), "--app-root", str(self.app_root), "--skip-pip-check"]),
            ]
            missing_lint = [p for p in ("ruff", "mypy") if not tools.get(p)]
            if missing_lint:
                cmds.append(_pip_install_cmd(missing_lint))
            cmds.append(("Ruff Undefined-Name & Syntax Gate", [py, "-m", "ruff", "check", "thermoai", "run_api.py", "run_training_worker.py", "install_torch.py", "--select", "E9,F63,F7,F82"]))
            cmds.append(("Mypy Core Typed Modules", [py, "-m", "mypy"]))
            return label, cmds

        raise ValueError(f"Unsupported test suite: {suite_id!r}")

    def start(
        self,
        suite_id: str,
        *,
        filter_expr: str | None = None,
        live_orchestrator: bool = False,
        custom_commands: list[tuple[str, list[str]]] | None = None,
    ) -> dict[str, Any]:
        """Execute start on ``TestRunnerService``."""
        if custom_commands is not None:
            label = f"Custom ({suite_id})"
            commands = list(custom_commands)
        else:
            label, commands = self._build_commands(suite_id, filter_expr)

        with self._lock:
            if self._thread is not None and self._thread.is_alive() and self._state.get("status") == "running":
                raise RuntimeError("A test run is already in progress. Stop it before starting another.")
            self._stop_requested = False
            self._state = {
                **self._empty_state(),
                "status": "running",
                "suite_id": suite_id,
                "suite_label": label,
                "live_orchestrator": bool(live_orchestrator),
                "started_utc": _utc_now_iso(),
                "commands_run": [desc for desc, _ in commands],
                "output": f"=== Starting {label} ({_utc_now_iso()}) ===\n",
            }
            self._thread = threading.Thread(
                target=self._run_worker,
                args=(commands, bool(live_orchestrator)),
                name="heliorise-test-runner",
                daemon=True,
            )
            self._thread.start()
        return self.get_status()

    def _append_output(self, chunk: str) -> None:
        with self._lock:
            combined = str(self._state.get("output") or "") + chunk
            if len(combined) > _MAX_OUTPUT_CHARS:
                combined = "... [truncated older output] ...\n" + combined[-_MAX_OUTPUT_CHARS:]
            self._state["output"] = combined

    def _run_worker(self, commands: list[tuple[str, list[str]]], live_orchestrator: bool = False) -> None:
        t_begin = time.monotonic()
        overall_rc = 0
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            for step_idx, (desc, argv) in enumerate(commands, start=1):
                with self._lock:
                    if self._stop_requested:
                        break
                is_preflight_step = any("deployment_preflight.py" in str(tok) for tok in argv)
                step_env = build_isolated_test_env(keep_app_home=is_preflight_step)
                if live_orchestrator:
                    step_env["SOLARPV_TEST_LIVE_ORCHESTRATOR"] = "1"
                self._append_output(f"\n--- Step {step_idx}/{len(commands)}: {desc} ---\n$ {' '.join(argv)}\n")
                try:
                    proc = subprocess.Popen(
                        argv,
                        cwd=str(self.app_root),
                        env=step_env,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        creationflags=creationflags,
                        start_new_session=(os.name != "nt"),
                    )
                except OSError as exc:
                    overall_rc = 127
                    self._append_output(f"[ERROR] Failed to launch command: {exc}\n")
                    continue

                with self._lock:
                    self._proc = proc
                try:
                    if proc.stdout is not None:
                        for line in proc.stdout:
                            self._append_output(line)
                finally:
                    if proc.stdout is not None:
                        try:
                            proc.stdout.close()
                        except OSError:
                            logger.debug("Test runner stdout pipe close skipped")
                try:
                    rc = int(proc.wait(timeout=5.0))
                except subprocess.TimeoutExpired:
                    proc.kill()
                    rc = int(proc.wait(timeout=2.0))
                with self._lock:
                    self._proc = None
                if rc != 0:
                    overall_rc = rc
                    self._append_output(f"[STEP EXIT CODE: {rc}]\n")

            elapsed = round(time.monotonic() - t_begin, 2)
            with self._lock:
                full_out = str(self._state.get("output") or "")
                counts = parse_pytest_summary(full_out)
                err_sum = extract_error_summary(full_out)
                if self._stop_requested:
                    final_status = "stopped"
                elif overall_rc == 0 and counts.get("failed", 0) == 0 and counts.get("errors", 0) == 0:
                    final_status = "passed"
                else:
                    final_status = "failed"
                    if not err_sum:
                        err_sum = "\n".join(full_out.splitlines()[-40:]).strip()
                self._state.update({
                    "status": final_status,
                    "finished_utc": _utc_now_iso(),
                    "elapsed_seconds": elapsed,
                    "return_code": overall_rc,
                    "counts": counts,
                    "error_summary": err_sum,
                })
        except Exception as exc:
            logger.exception("TestRunnerService crashed unexpectedly")
            with self._lock:
                self._proc = None
                self._state.update({
                    "status": "failed",
                    "finished_utc": _utc_now_iso(),
                    "elapsed_seconds": round(time.monotonic() - t_begin, 2),
                    "return_code": 1,
                    "error_summary": f"Test runner internal error: {type(exc).__name__}: {exc}",
                })

    def stop(self) -> dict[str, Any]:
        """Execute stop on ``TestRunnerService``."""
        proc_to_kill: subprocess.Popen[str] | None = None
        with self._lock:
            self._stop_requested = True
            proc_to_kill = self._proc
        if proc_to_kill is not None and proc_to_kill.poll() is None:
            try:
                from .process_tree import terminate_process_tree
                terminate_process_tree(proc_to_kill, grace_seconds=1.0, kill_grace_seconds=1.0)
            except Exception:
                try:
                    proc_to_kill.kill()
                except OSError:
                    logger.debug("Test runner kill fallback skipped")
        return self.get_status()

    def shutdown(self, timeout: float = 2.0) -> None:
        """Execute shutdown on ``TestRunnerService``."""
        self.stop()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)

    def build_report_bundle_zip(self) -> tuple[str, bytes]:
        """Build a single timestamped ZIP bundle containing JSON + CSV + LOG test results."""
        snap = self.get_status()
        run = dict(snap.get("run") or {})
        ts_slug = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        suite_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", str(run.get("suite_id") or "tests")).strip("_") or "tests"
        base = f"heliorise_{suite_slug}_report_{ts_slug}"
        counts = dict(run.get("counts") or {})
        output_text = str(run.get("output") or "")
        error_summary = str(run.get("error_summary") or "")

        def _csv_safe(val: Any) -> Any:
            if not isinstance(val, str):
                return val
            if val.startswith(("\t", "\r", "\n", "=", "+", "-", "@", "|")) or val.lstrip(" \t\r\n").startswith(("=", "+", "-", "@", "|")):
                return "'" + val
            return val

        report_json = {
            "generated_utc": _utc_now_iso(),
            "suite_id": run.get("suite_id"),
            "suite_label": run.get("suite_label"),
            "status": run.get("status"),
            "live_orchestrator": bool(run.get("live_orchestrator", False)),
            "started_utc": run.get("started_utc"),
            "finished_utc": run.get("finished_utc"),
            "elapsed_seconds": run.get("elapsed_seconds", 0.0),
            "return_code": run.get("return_code"),
            "counts": counts,
            "commands_run": list(run.get("commands_run") or []),
            "error_summary": error_summary,
            "installed_tools": snap.get("installed_tools") or {},
        }

        csv_buf = io.StringIO()
        writer = csv.writer(csv_buf)
        writer.writerow(["record_type", "suite_id", "status", "passed", "failed", "errors", "skipped", "warnings", "elapsed_seconds", "detail"])
        writer.writerow([
            "summary",
            _csv_safe(str(run.get("suite_id") or "")),
            _csv_safe(str(run.get("status") or "idle")),
            int(counts.get("passed", 0)),
            int(counts.get("failed", 0)),
            int(counts.get("errors", 0)),
            int(counts.get("skipped", 0)),
            int(counts.get("warnings", 0)),
            float(run.get("elapsed_seconds") or 0.0),
            _csv_safe(str(run.get("suite_label") or "")),
        ])
        for ln in error_summary.splitlines():
            s = ln.strip()
            if s.startswith(("FAILED ", "ERROR ")):
                writer.writerow(["failure", _csv_safe(str(run.get("suite_id") or "")), "failed", 0, 1, 0, 0, 0, 0.0, _csv_safe(s)])

        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            zf.writestr(f"{base}.json", json.dumps(report_json, indent=2, ensure_ascii=False) + "\n")
            zf.writestr(f"{base}.csv", csv_buf.getvalue())
            zf.writestr(f"{base}.log", output_text if output_text.endswith("\n") else (output_text + "\n"))
        return f"{base}.zip", zip_buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    """Unified CLI entrypoint: `python -m thermoai.test_runner --run-all [--export-bundle out.zip]`."""
    parser = argparse.ArgumentParser(description="HelioRise unified unattended Test Runner CLI")
    parser.add_argument("--run-all", action="store_true", help="Run the complete verification suite (default).")
    parser.add_argument("--rerun-failed", action="store_true", help="Re-run only last failed tests (--lf).")
    parser.add_argument("--suite", default="", help="Explicit suite ID (run_all, full_pytest, failed_only, gpu_acceptance, recent_regressions, static_lint_types).")
    parser.add_argument("-k", "--filter", dest="filter_expr", default=None, help="Optional pytest -k filter expression.")
    parser.add_argument("--live-orchestrator", action="store_true", help="Enable live orchestrator mode during verification.")
    parser.add_argument("--export-bundle", default="", help="Optional path to write timestamped JSON+CSV+LOG ZIP report bundle.")
    args = parser.parse_args(argv)

    suite_id = str(args.suite or ("failed_only" if args.rerun_failed else "run_all")).strip()
    root = Path(__file__).resolve().parents[1]
    svc = TestRunnerService(app_root=root, app_home=root)
    svc.start(suite_id, filter_expr=args.filter_expr, live_orchestrator=bool(args.live_orchestrator))
    while True:
        st = svc.get_status().get("run") or {}
        if st.get("status") != "running":
            break
        time.sleep(0.25)
    final_run = svc.get_status().get("run") or {}
    if args.export_bundle:
        _fname, zbytes = svc.build_report_bundle_zip()
        out_p = Path(args.export_bundle).expanduser()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes(zbytes)
    print(final_run.get("output") or "")
    return 0 if final_run.get("status") == "passed" else int(final_run.get("return_code") or 1)


if __name__ == "__main__":
    raise SystemExit(main())
