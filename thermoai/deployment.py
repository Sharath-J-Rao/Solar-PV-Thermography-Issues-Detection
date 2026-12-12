"""Repeatable clean-install preflight for local Solar PV deployments."""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import __version__


@dataclass(frozen=True)
class Check:  # One machine-readable deployment acceptance result.
    name: str
    status: str
    detail: str
    required: bool = True


def run_preflight(app_root: str | Path, app_home: str | Path, *, create_directories: bool = True) -> dict[str, Any]:
    """Check runtime imports, writable persistent paths, DB support and taxonomy.

    Optional GPU/localization providers are reported, never treated as installed
    merely because a package setting exists. This check does not start inference.
    """
    root = Path(app_root).expanduser().resolve()
    home = Path(app_home).expanduser().resolve()
    checks: list[Check] = []

    def add(name: str, ok: bool, detail: str, required: bool = True) -> None:
        checks.append(Check(name, "passed" if ok else ("failed" if required else "warning"), detail, required))

    add("python_version", sys.version_info >= (3, 10), f"Python {sys.version.split()[0]} (requires >=3.10)")
    required_files = ["run_api.py", "run_training_worker.py", "deployment_preflight.py",
                      "thermoai/api.py", "config/classes.json", "Install_ONNX_DirectML_Components.bat"]
    missing = [item for item in required_files if not (root / item).is_file()]
    add("application_tree", not missing, "Required files present" if not missing else "Missing: " + ", ".join(missing))

    version_files = ["pyproject.toml", "thermoai/ui.py", "thermoai/dataset_builder.py",
                     "Launch_SolarPV_Thermography_AI.bat",
                     "Launch_Solar_PV_Thermography_Detection_App.bat",
                     "Install_Training_Components.bat",
                     "Install_Advanced_Localization_Components.bat",
                     "Install_ONNX_DirectML_Components.bat"]
    mismatched = []
    for relative in version_files:
        candidate = root / relative
        try:
            if __version__ not in candidate.read_text(encoding="utf-8"):
                mismatched.append(relative)
        except OSError:
            mismatched.append(relative)
    add("version_consistency", not mismatched,
        f"All {len(version_files)} active package/launcher files identify v{__version__}"
        if not mismatched else "Version marker missing/mismatched: " + ", ".join(mismatched))

    try:
        pip_check = subprocess.run([sys.executable, "-m", "pip", "check"],
                                   capture_output=True, text=True, timeout=60, check=False)
        add("pip_dependency_consistency", pip_check.returncode == 0,
            (pip_check.stdout or pip_check.stderr).strip() or "pip check passed")
    except (OSError, subprocess.TimeoutExpired) as exc:
        add("pip_dependency_consistency", False, f"{type(exc).__name__}: {exc}")

    imports = {
        "fastapi": "fastapi", "uvicorn": "uvicorn", "yaml": "PyYAML",
        "numpy": "numpy", "shapely": "shapely", "pyproj": "pyproj",
        "rasterio": "rasterio", "PIL": "Pillow", "cv2": "opencv-python-headless",
        "onnxruntime": "onnxruntime",
    }
    for module, distribution in imports.items():
        try:
            importlib.import_module(module)
            add(f"import_{module}", True, f"{distribution} import succeeded")
        except Exception as exc:
            add(f"import_{module}", False, f"{distribution}: {type(exc).__name__}: {exc}")

    # The persistent folders must be real directories, not linked escapes.
    directory_names = ("data", "runs", "models", "logs", "cache")
    for name in directory_names:
        path = home / name
        try:
            if path.is_symlink():
                raise OSError("directory is a symbolic link")
            if create_directories:
                path.mkdir(parents=True, exist_ok=True)
            if not path.is_dir():
                raise OSError("directory is missing")
            probe = path / f".preflight-{os.getpid()}.tmp"
            with probe.open("x", encoding="utf-8") as stream:
                stream.write("preflight")
            probe.unlink()
            add(f"writable_{name}", True, str(path))
        except OSError as exc:
            add(f"writable_{name}", False, f"{path}: {exc}")

    try:
        home.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="solarpv-sqlite-check-", dir=home) as folder:
            db_path = Path(folder) / "preflight.sqlite3"
            with sqlite3.connect(db_path) as connection:
                connection.execute("CREATE TABLE smoke_test (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
                connection.execute("INSERT INTO smoke_test(value) VALUES('ok')")
                integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
                value = connection.execute("SELECT value FROM smoke_test WHERE id=1").fetchone()[0]
            add("sqlite_runtime", integrity == "ok" and value == "ok", f"SQLite integrity={integrity}")
    except Exception as exc:
        add("sqlite_runtime", False, f"{type(exc).__name__}: {exc}")

    try:
        from .config import load_class_map
        class_map = load_class_map(root / "config" / "classes.json")
        add("class_taxonomy", len(class_map.model_by_index) == 41, f"Configured model classes: {len(class_map.model_by_index)}")
    except Exception as exc:
        add("class_taxonomy", False, f"{type(exc).__name__}: {exc}")

    try:
        import onnxruntime as ort
        providers = list(ort.get_available_providers())
        add("onnx_cpu_provider", "CPUExecutionProvider" in providers, str(providers))
        add("onnx_cuda_provider", "CUDAExecutionProvider" in providers, "CUDA available" if "CUDAExecutionProvider" in providers else "CUDA provider not installed", required=False)
        add("onnx_directml_provider", "DmlExecutionProvider" in providers, "DirectML available" if "DmlExecutionProvider" in providers else "Install optional DirectML runtime on supported Windows hardware", required=False)
    except Exception as exc:
        add("onnx_cpu_provider", False, f"ONNX Runtime CPU provider cannot be verified: {type(exc).__name__}: {exc}")
        add("onnx_cuda_provider", False, "ONNX Runtime provider list unavailable", required=False)
        add("onnx_directml_provider", False, "Install the optional DirectML runtime on supported Windows hardware", required=False)

    required_failed = [item for item in checks if item.required and item.status == "failed"]
    return {
        "app_version": __version__, "app_root": str(root), "app_home": str(home),
        "status": "passed" if not required_failed else "failed",
        "required_failures": len(required_failed),
        "checks": [asdict(item) for item in checks],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Solar PV application deployment preflight")
    parser.add_argument("--app-root", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--app-home", default=os.environ.get("SOLARPV_HOME") or str(Path.home() / "SolarPV_Thermography_AI"))
    parser.add_argument("--json", action="store_true", help="Print the machine-readable JSON report")
    args = parser.parse_args(argv)
    report = run_preflight(args.app_root, args.app_home)
    output = json.dumps(report, indent=2, ensure_ascii=False)
    print(output if args.json else f"Solar PV deployment preflight: {report['status'].upper()}\n" + "\n".join(
        f"[{item['status'].upper()}] {item['name']}: {item['detail']}" for item in report["checks"]
    ))
    try:
        log_dir = Path(args.app_home).expanduser().resolve() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        report_path = log_dir / f"deployment_preflight_v{__version__}.json"
        temporary = report_path.with_suffix(".json.tmp")
        temporary.write_text(output + "\n", encoding="utf-8")
        os.replace(temporary, report_path)
    except OSError as exc:
        print(f"Could not persist preflight report: {exc}", file=sys.stderr)
        return 1
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
