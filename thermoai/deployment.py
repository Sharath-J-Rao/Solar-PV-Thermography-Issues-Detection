"""Repeatable clean-install preflight for local Solar PV deployments."""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sqlite3
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import __version__
from .bundle_paths import bundle_root, is_frozen_exe
from .filesystem import (PathBoundaryError, is_link_or_reparse_point, is_real_directory,
                         reject_linked_path_components)


@dataclass(frozen=True)
class Check:  # One machine-readable deployment acceptance result.
    name: str
    status: str
    detail: str
    required: bool = True


def run_preflight(app_root: str | Path, app_home: str | Path, *, create_directories: bool = True, skip_pip_check: bool = False) -> dict[str, Any]:
    """Check runtime imports, writable persistent paths, DB support and taxonomy.

    Optional GPU/localization providers are reported, never treated as installed
    merely because a package setting exists. This check does not start inference.
    """
    root_input = Path(app_root).expanduser().absolute()
    home_input = Path(app_home).expanduser().absolute()
    root_safe = is_real_directory(root_input)
    home_safe = not is_link_or_reparse_point(home_input)
    root = root_input.resolve(strict=False)
    home = home_input.resolve(strict=False)
    checks: list[Check] = []

    def add(name: str, ok: bool, detail: str, required: bool = True) -> None:
        checks.append(Check(name, "passed" if ok else ("failed" if required else "warning"), detail, required))

    add("python_version", sys.version_info >= (3, 10), f"Python {sys.version.split()[0]} (requires >=3.10)")
    add("application_root_safe", root_safe, "Application root is a real directory" if root_safe
        else "Application root is missing, a symbolic link, or a Windows reparse point")
    add("application_home_safe", home_safe, "Application data root is not a symbolic link or reparse point"
        if home_safe else "Application data root cannot be a symbolic link or Windows reparse point")
    required_files = ["run_api.py", "run_training_worker.py", "deployment_preflight.py",
                      "thermoai/api.py", "thermoai/inference_worker.py", "thermoai/training_worker_runtime.py",
                      "thermoai/training_worker_service.py", "thermoai/routes/chunked_uploads.py",
                      "thermoai/backup.py", "thermoai/diagnostics.py", "thermoai/runtime_acceptance.py",
                      "config/classes.json", "config/classes_v1.json",
                      "Check_Real_Directory.ps1",
                      "Launch_Solar_PV_Thermography_Detection_App.bat",
                      "Install_Training_Components.bat", "Install_Advanced_Localization_Components.bat",
                      "Install_Module_Vector_Components.bat", "Install_ONNX_DirectML_Components.bat",
                      "Install_ONNX_CUDA_Components.bat", "Ensure_Application_Directories.ps1",
                      "install_torch.py"]
    frozen = is_frozen_exe()
    if frozen:
        required_files = ["config/classes.json", "config/classes_v1.json", "thermoai/web/index.html"]
    elif os.name != "nt":
        required_files = [item for item in required_files if not item.endswith((".bat", ".ps1"))]
    missing = [item for item in required_files
               if not (root / item).is_file() or is_link_or_reparse_point(root / item)]
    add("application_tree", root_safe and not missing, "Required files present" if not missing else "Missing/unsafe: " + ", ".join(missing))

    if frozen:
        add("version_consistency", bool(__version__), f"Frozen executable bundle identifies v{__version__}")
    else:
        version_files = ["pyproject.toml", "thermoai/__init__.py", "thermoai/dataset_builder.py",
                         "Launch_Solar_PV_Thermography_Detection_App.bat",
                         "Install_Training_Components.bat",
                         "Install_Advanced_Localization_Components.bat",
                         "Install_Module_Vector_Components.bat", "Install_ONNX_DirectML_Components.bat",
                         "Install_ONNX_CUDA_Components.bat", "Install_MCP_Components.bat"]
        if os.name != "nt":
            version_files = [item for item in version_files if not item.endswith((".bat", ".ps1"))]
        mismatched = []
        for relative in version_files:
            candidate = root / relative
            try:
                if is_link_or_reparse_point(candidate) or not candidate.is_file():
                    mismatched.append(relative)
                elif __version__ not in candidate.read_text(encoding="utf-8"):
                    mismatched.append(relative)
            except OSError:
                mismatched.append(relative)
        add("version_consistency", not mismatched,
            f"All {len(version_files)} active package/launcher files identify v{__version__}"
            if not mismatched else "Version marker missing/mismatched: " + ", ".join(mismatched))

    if os.name == "nt" and not frozen:
        duplicate_launcher = root / "Launch_SolarPV_Thermography_AI.bat"
        add("single_canonical_launcher", not duplicate_launcher.exists() and not is_link_or_reparse_point(duplicate_launcher),
            "Only Launch_Solar_PV_Thermography_Detection_App.bat is retained"
            if not duplicate_launcher.exists() else "Remove the duplicate Launch_SolarPV_Thermography_AI.bat launcher")

    if frozen:
        add("pip_dependency_consistency", True, "Frozen executable bundle; pip metadata check not applicable", required=False)
    elif skip_pip_check:
        add("pip_dependency_consistency", True, "Verified by launcher pip check prior to preflight", required=False)
    else:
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
            if not home_safe or is_link_or_reparse_point(path):
                raise OSError("application data folder is a symbolic link or Windows reparse point")
            if create_directories:
                path.mkdir(parents=True, exist_ok=True)
            if not is_real_directory(path):
                raise OSError("directory is missing or is not a real directory")
            reject_linked_path_components(home, path, label=f"Application {name} directory")
            probe = path / f".preflight-{os.getpid()}.tmp"
            with probe.open("x", encoding="utf-8") as stream:
                stream.write("preflight")
            probe.unlink()
            add(f"writable_{name}", True, str(path))
        except (OSError, PathBoundaryError) as exc:
            add(f"writable_{name}", False, f"{path}: {exc}")

    try:
        minimum_free_mb = max(0, int(os.environ.get("SOLARPV_MIN_FREE_DISK_MB", "512")))
        disk_anchor = home if home.exists() else home.parent
        disk_usage = shutil.disk_usage(disk_anchor)
        free_mb = int(disk_usage.free // (1024 * 1024))
        add("available_disk_space", free_mb >= minimum_free_mb,
            f"{free_mb} MiB free on {disk_anchor}; configured minimum {minimum_free_mb} MiB",
            required=False)
    except (OSError, ValueError) as exc:
        add("available_disk_space", False, f"Could not inspect free disk space: {type(exc).__name__}: {exc}",
            required=False)

    try:
        if not home_safe:
            raise OSError("application data root is a link or reparse point")
        home.mkdir(parents=True, exist_ok=True)
        if not is_real_directory(home):
            raise OSError("application data root is not a real directory")
        with tempfile.TemporaryDirectory(prefix="solarpv-sqlite-check-", dir=home) as folder:
            db_path = Path(folder) / "preflight.sqlite3"
            connection = sqlite3.connect(db_path)
            try:
                connection.execute("CREATE TABLE smoke_test (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
                connection.execute("INSERT INTO smoke_test(value) VALUES('ok')")
                integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
                value = connection.execute("SELECT value FROM smoke_test WHERE id=1").fetchone()[0]
            finally:
                # sqlite3's context manager commits but leaves its file handle
                # open. Close before TemporaryDirectory removes SQLite/WAL files.
                connection.close()
            add("sqlite_runtime", integrity == "ok" and value == "ok", f"SQLite integrity={integrity}")
    except Exception as exc:
        add("sqlite_runtime", False, f"{type(exc).__name__}: {exc}")

    try:
        from .config import load_class_map
        class_map = load_class_map(root / "config" / "classes.json")
        add("class_taxonomy", len(class_map.model_by_index) == 41, f"Configured model classes: {len(class_map.model_by_index)}")
        legacy_map = load_class_map(root / "config" / "classes_v1.json")
        unchanged = all(
            legacy_map.model_by_index.get(index) == entry
            for index, entry in class_map.model_by_index.items() if index != 33
        )
        compatible = (
            len(legacy_map.model_by_index) == len(class_map.model_by_index) == 41
            and unchanged
            and legacy_map.model_by_index[33]["class_id"] == 318
            and class_map.model_by_index[33]["class_id"] == 112
        )
        add("legacy_taxonomy", compatible, "Legacy and current thermal mappings must differ only at index 33.")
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

    # Optional full-host profiles must verify the actual training runtime.
    profile = os.environ.get("SOLARPV_TORCH_CHANNEL", "").strip()
    if profile:
        try:
            import torch
            expected_cuda = {"cu126": "12.6", "cu130": "13.0", "cu132": "13.2"}.get(profile)
            compatible = (profile == "cpu" and torch.version.cuda is None) or (
                expected_cuda is not None and torch.version.cuda == expected_cuda
                and torch.cuda.is_available())
            if compatible and expected_cuda:
                # Exercise a real allocation, not merely a provider name.
                torch.ones(1, device="cuda").add_(1).cpu()
                # Verify ONNX CUDA execution with a tiny in-memory model and no CPU fallback.
                import numpy as np
                import onnx
                import onnxruntime as ort
                if hasattr(ort, "preload_dlls"):
                    ort.preload_dlls()
                helper = onnx.helper
                inputs = [helper.make_tensor_value_info(name, onnx.TensorProto.FLOAT, [1, 1])
                          for name in ("a", "b")]
                output = helper.make_tensor_value_info("c", onnx.TensorProto.FLOAT, [1, 1])
                graph = helper.make_graph([helper.make_node("MatMul", ["a", "b"], ["c"])],
                                          "cuda_preflight", inputs, [output])
                model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)], ir_version=8)
                options = ort.SessionOptions()
                session = ort.InferenceSession(model.SerializeToString(), sess_options=options,
                                               providers=["CUDAExecutionProvider"])
                if "CUDAExecutionProvider" not in session.get_providers():
                    raise RuntimeError("ONNX CUDA session silently fell back to CPU")
                value = np.ones((1, 1), dtype=np.float32)
                result = session.run(["c"], {"a": value, "b": value})[0]
                if not np.array_equal(result, value):
                    raise RuntimeError("ONNX CUDA smoke inference returned an incorrect result")
                del session

            add("torch_profile", compatible,
                f"Requested {profile}; PyTorch {torch.__version__}; CUDA {torch.version.cuda}")
        except Exception as exc:
            add("torch_profile", False, f"{type(exc).__name__}: {exc}")

    required_failed = [item for item in checks if item.required and item.status == "failed"]
    return {
        "app_version": __version__, "app_root": str(root), "app_home": str(home),
        "status": "passed" if not required_failed else "failed",
        "required_failures": len(required_failed),
        "checks": [asdict(item) for item in checks],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Solar PV application deployment preflight")
    parser.add_argument("--app-root", default=str(bundle_root()))
    parser.add_argument("--app-home", default=os.environ.get("DRONETHERMO_DATA") or os.environ.get("SOLARPV_HOME") or str(Path.home() / "SolarPV_Thermography_AI"))
    parser.add_argument("--json", action="store_true", help="Print the machine-readable JSON report")
    parser.add_argument("--runtime", action="store_true",
                        help="Construct the hosted FastAPI app and exercise route-table, ASGI and folder-upload smoke checks")
    parser.add_argument("--docker", action="store_true",
                        help="Also build/run Docker, verify non-root /data writes and named-volume persistence (implies --runtime)")
    parser.add_argument("--skip-pip-check", action="store_true",
                        help="Skip redundant subprocess pip check when caller already verified pip consistency")
    args = parser.parse_args(argv)
    report = run_preflight(args.app_root, args.app_home, skip_pip_check=args.skip_pip_check)
    if args.runtime or args.docker:
        from .runtime_acceptance import run_runtime_acceptance
        runtime = run_runtime_acceptance(args.app_root, args.app_home, docker=args.docker)
        report["runtime_acceptance"] = runtime
        if runtime["status"] == "failed":
            report["status"] = "failed"
            report["required_failures"] += int(runtime.get("required_failures", 0))
        elif runtime["status"] == "partial" and report["status"] == "passed":
            report["status"] = "partial"
    output = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json:
        print(output)
    else:
        lines = [f"Solar PV deployment preflight: {report['status'].upper()}"]
        lines.extend(
            f"[{item['status'].upper()}] {item['name']}: {item['detail']}"
            for item in report["checks"]
        )
        if "runtime_acceptance" in report:
            lines.append("Runtime acceptance:")
            lines.extend(
                f"[{item['status'].upper()}] {item['name']}: {item['detail']}"
                for item in report["runtime_acceptance"]["checks"]
            )
        print("\n".join(lines))
    try:
        raw_home = Path(args.app_home).expanduser().absolute()
        if is_link_or_reparse_point(raw_home) or not is_real_directory(raw_home):
            raise OSError("application data root is not a real directory")
        log_dir = raw_home / "logs"
        if is_link_or_reparse_point(log_dir):
            raise OSError("application logs directory is a link or reparse point")
        log_dir.mkdir(parents=True, exist_ok=True)
        reject_linked_path_components(raw_home, log_dir, label="Deployment preflight log directory")
        report_path = log_dir / f"deployment_preflight_v{__version__}.json"
        if is_link_or_reparse_point(report_path):
            raise OSError("deployment preflight report path is a link or reparse point")
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=log_dir, prefix=".preflight-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(output + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.replace(temporary, report_path)
        finally:
            temporary.unlink(missing_ok=True)
    except OSError as exc:
        print(f"Could not persist preflight report: {exc}", file=sys.stderr)
        return 1
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
