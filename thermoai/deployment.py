"""Repeatable clean-install preflight for local Solar PV deployments."""
from __future__ import annotations
import logging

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


import re

_PIP_CONFLICT_LINE_RE = re.compile(
    r"^([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s+\S+\s+(?:has requirement|requires)\s+(.+?)"
    r"(?:,\s+(?:but you have\s+.+|which is not installed)\.?|\s+which is incompatible\.?)$"
)
_PIP_CONFLICT_SUBJECT_RE = re.compile(
    r"^([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s+\S+\s+(?:has requirement|requires)\s+.+$"
)

CORE_RUNTIME_EXTRAS: frozenset[str] = frozenset({"raster", "image", "inference", "cuda", "directml"})


def canonicalize_distribution_name(name: str) -> str:
    """Normalize a Python distribution name per PEP 503."""
    return re.sub(r"[-_.]+", "-", str(name or "").strip()).lower()


def _parse_pyproject_dependency_groups(pyproject: Path) -> tuple[list[str], dict[str, list[str]]]:
    """Parse `[project].dependencies` and `[project.optional-dependencies]` with stdlib fallback."""
    if not pyproject.is_file():
        return [], {}
    py_text = pyproject.read_text(encoding="utf-8")
    tomllib_mod = None
    try:
        if sys.version_info >= (3, 11):
            import tomllib as tomllib_mod  # type: ignore[no-redef]
        else:
            import tomli as tomllib_mod  # type: ignore[no-redef]
    except ImportError:
        tomllib_mod = None

    if tomllib_mod is not None:
        project_meta = tomllib_mod.loads(py_text).get("project", {})
        base_deps = [str(x) for x in (project_meta.get("dependencies") or [])]
        opt_raw = project_meta.get("optional-dependencies") or {}
        opt_deps = {str(k).strip().lower(): [str(v) for v in (vals or [])] for k, vals in opt_raw.items()}
        return base_deps, opt_deps

    base_deps = []
    opt_deps = {}
    section = ""
    in_base_deps = False
    for raw_ln in py_text.splitlines():
        stripped = raw_ln.split("#", 1)[0].strip()
        if not stripped:
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped
            in_base_deps = False
            continue
        if section == "[project]":
            if stripped.startswith("dependencies"):
                in_base_deps = True
            if in_base_deps:
                for qm in re.finditer(r'"([^"]+)"', stripped):
                    base_deps.append(qm.group(1).strip())
                if "]" in stripped:
                    in_base_deps = False
        elif section == "[project.optional-dependencies]" and "=" in stripped:
            g_name, rhs = stripped.split("=", 1)
            g_key = g_name.strip().lower()
            opt_deps[g_key] = [qm.group(1).strip() for qm in re.finditer(r'"([^"]+)"', rhs)]
    return base_deps, opt_deps


def heliorise_managed_distributions(
    app_root: str | Path | None = None,
    *,
    extras: set[str] | frozenset[str] | None = None,
) -> set[str]:
    """Return PEP 503 distribution names owned or transitively required by HelioRise (scoped to `extras` when given)."""
    import importlib.metadata as importlib_metadata
    from packaging.requirements import Requirement

    root = Path(app_root).expanduser().resolve(strict=False) if app_root is not None else bundle_root()
    pyproject = root / "pyproject.toml"
    selected_extras = {e.strip().lower() for e in extras if e and e.strip()} if extras is not None else None

    managed: set[str] = {"drone-thermoai-engine"}
    if selected_extras is None or "localization" in selected_extras:
        managed.add("lightglue")
    queue: list[tuple[str, frozenset[str]]] = [("drone-thermoai-engine", frozenset(selected_extras or ()))]

    try:
        base_deps, opt_deps = _parse_pyproject_dependency_groups(pyproject)
        raw_reqs = list(base_deps)
        for group_name, group_reqs in opt_deps.items():
            if group_name in {"test", "quality"}:
                continue
            if selected_extras is not None and group_name not in selected_extras:
                continue
            raw_reqs.extend(group_reqs)
        for raw_req in raw_reqs:
            req = Requirement(str(raw_req))
            if req.marker is not None and not req.marker.evaluate({"extra": ""}):
                continue
            norm = canonicalize_distribution_name(req.name)
            req_extras = frozenset(canonicalize_distribution_name(e) for e in req.extras)
            managed.add(norm)
            queue.append((norm, req_extras))
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal fallback at line 125", exc_info=True)

    visited: set[tuple[str, frozenset[str]]] = set()
    while queue:
        dist_name, active_extras = queue.pop()
        state = (dist_name, active_extras)
        if state in visited:
            continue
        visited.add(state)
        try:
            dist_reqs = importlib_metadata.requires(dist_name) or []
        except importlib_metadata.PackageNotFoundError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/deployment.py:138", exc_info=True)
            continue
        for req_text in dist_reqs:
            try:
                req = Requirement(req_text)
            except Exception:
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/deployment.py:143", exc_info=True)
                continue
            if req.marker is not None:
                envs = [{"extra": ""}] + [{"extra": ex} for ex in active_extras]
                if not any(req.marker.evaluate(env) for env in envs):
                    continue
            child_norm = canonicalize_distribution_name(req.name)
            child_extras = frozenset(canonicalize_distribution_name(e) for e in req.extras)
            managed.add(child_norm)
            if (child_norm, child_extras) not in visited:
                queue.append((child_norm, child_extras))
    return managed


def extract_pip_conflict_remediations(
    output: str,
    *,
    target_distributions: set[str],
) -> list[str]:
    """Extract validated PEP 508 requirement strings needed to repair broken HelioRise packages."""
    from packaging.requirements import Requirement

    target_norm = {canonicalize_distribution_name(n) for n in target_distributions}
    specs: list[str] = []
    seen_specs: set[str] = set()
    for raw_ln in (output or "").splitlines():
        line = raw_ln.strip()
        if not line or line.startswith("[notice]"):
            continue
        m = _PIP_CONFLICT_LINE_RE.match(line)
        if m is None:
            continue
        subject = canonicalize_distribution_name(m.group(1))
        if subject not in target_norm:
            continue
        req_str = m.group(2).strip().rstrip(".")
        try:
            req = Requirement(req_str)
        except Exception:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/deployment.py:181", exc_info=True)
            continue
        if req.url:
            continue
        if req.marker is not None and not req.marker.evaluate({"extra": ""}):
            continue
        extras_suffix = ("[" + ",".join(sorted(req.extras)) + "]") if req.extras else ""
        clean_spec = f"{req.name}{extras_suffix}{req.specifier}"
        if clean_spec not in seen_specs:
            seen_specs.add(clean_spec)
            specs.append(clean_spec)
    return specs


def evaluate_pip_check_output(
    returncode: int,
    output: str,
    *,
    managed_distributions: set[str],
    advisory_distributions: set[str] | None = None,
) -> tuple[bool, str]:
    """Fail on conflicts in `managed_distributions`; log advisory optional/3rd-party conflicts."""
    lines = [
        ln.strip()
        for ln in (output or "").splitlines()
        if ln.strip()
        and not ln.lstrip().startswith("[notice]")
        and not ln.lstrip().casefold().startswith(("warning:", "deprecation:"))
    ]
    if returncode == 0:
        return True, (lines[0] if lines else "No broken requirements found.")

    managed_norm = {canonicalize_distribution_name(n) for n in managed_distributions}
    advisory_norm = {canonicalize_distribution_name(n) for n in (advisory_distributions or set())} - managed_norm
    blocking: list[str] = []
    advisory_notes: list[str] = []
    ignored_external: list[str] = []
    for line in lines:
        if line.casefold().startswith("no broken requirements found"):
            continue
        match = _PIP_CONFLICT_SUBJECT_RE.match(line)
        if match is None:
            blocking.append(line)
            continue
        subject_pkg = canonicalize_distribution_name(match.group(1))
        if subject_pkg in managed_norm:
            blocking.append(line)
        elif subject_pkg in advisory_norm:
            advisory_notes.append(line)
        else:
            ignored_external.append(line)

    if blocking:
        return False, "; ".join(blocking)
    notes: list[str] = []
    if advisory_notes:
        notes.append("non-blocking optional extra conflict(s): " + "; ".join(advisory_notes))
    if ignored_external:
        notes.append("ignored unrelated third-party metadata conflict(s): " + "; ".join(ignored_external))
    if notes:
        return True, "HelioRise runtime dependencies consistent; " + " | ".join(notes)
    return False, ("; ".join(lines) or f"pip check exited with code {returncode}")


def check_pip_consistency(
    app_root: str | Path | None = None,
    *,
    extras: set[str] | frozenset[str] | None = None,
    heal: bool = False,
) -> tuple[bool, str]:
    """Run `python -m pip check` scoped to HelioRise's active dependency graph, optionally self-healing stale pins."""
    all_heliorise = heliorise_managed_distributions(app_root, extras=None)
    blocking_managed = (
        heliorise_managed_distributions(app_root, extras=extras)
        if extras is not None
        else all_heliorise
    )
    advisory_optional = all_heliorise - blocking_managed

    pip_check = subprocess.run(
        [sys.executable, "-m", "pip", "check"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    combined = "\n".join(part for part in (pip_check.stdout, pip_check.stderr) if part)
    if heal and pip_check.returncode != 0:
        repair_specs = extract_pip_conflict_remediations(combined, target_distributions=all_heliorise)
        if repair_specs:
            heal_cmd = [
                sys.executable, "-m", "pip", "install", "--upgrade",
                "--disable-pip-version-check", "--no-input",
            ]
            cache_dir = os.environ.get("PIP_CACHE_DIR", "").strip()
            if cache_dir:
                Path(cache_dir).mkdir(parents=True, exist_ok=True)
                heal_cmd.extend(["--cache-dir", cache_dir])
            heal_cmd.extend(repair_specs)
            subprocess.run(heal_cmd, capture_output=True, text=True, timeout=300, check=False)
            pip_check = subprocess.run(
                [sys.executable, "-m", "pip", "check"],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            combined = "\n".join(part for part in (pip_check.stdout, pip_check.stderr) if part)

    return evaluate_pip_check_output(
        pip_check.returncode,
        combined,
        managed_distributions=blocking_managed,
        advisory_distributions=advisory_optional,
    )


@dataclass(frozen=True)
class Check:  # One machine-readable deployment acceptance result.
    """Encapsulates check state and operations."""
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
                      "Install_ONNX_CUDA_Components.bat", "Install_VLM_LoRA_Components.bat", "Ensure_Application_Directories.ps1",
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
                         "Install_ONNX_CUDA_Components.bat", "Install_MCP_Components.bat", "Install_VLM_LoRA_Components.bat",
                         "Build_Windows_EXE.bat", "Update_Hosted_Docker.bat"]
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
            pip_ok, pip_detail = check_pip_consistency(root, extras=CORE_RUNTIME_EXTRAS)
            add("pip_dependency_consistency", pip_ok, pip_detail)
        except (OSError, subprocess.TimeoutExpired) as exc:
            add("pip_dependency_consistency", False, f"{type(exc).__name__}: {exc}")

    imports = {
        "fastapi": "fastapi", "uvicorn": "uvicorn", "yaml": "PyYAML",
        "numpy": "numpy", "shapely": "shapely", "pyproj": "pyproj",
        "defusedxml.ElementTree": "defusedxml",  # XMP and calibration must use the hardened XML parser.
        "rasterio": "rasterio", "PIL": "Pillow", "cv2": "opencv-python-headless",
        "onnxruntime": "onnxruntime",
    }
    for module, distribution in imports.items():
        try:
            mod_obj = importlib.import_module(module)
            mod_loc = getattr(mod_obj, "__file__", None) or ""
            extra_dll_note = ""
            if module == "rasterio" and mod_loc:
                libs_dir = Path(mod_loc).resolve().parent.parent / "rasterio.libs"
                if libs_dir.is_dir():
                    extra_dll_note = f" (libs={libs_dir})"
            add(f"import_{module}", True, f"{distribution} import succeeded{extra_dll_note}")
        except Exception as exc:
            dll_hint = ""
            err_path = getattr(exc, "path", None) or getattr(exc, "filename", None)
            if err_path:
                dll_hint += f" [dll_path={err_path}]"
            try:
                spec_probe = importlib.util.find_spec(module)
                if spec_probe and spec_probe.origin:
                    sp_parent = Path(spec_probe.origin).resolve().parent.parent
                    cand_libs = sp_parent / f"{module}.libs"
                    dll_hint += f" [origin={spec_probe.origin}" + (f", libs_dir={cand_libs}" if cand_libs.is_dir() else "") + "]"
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 416", exc_info=True)
            add(f"import_{module}", False, f"{distribution}: {type(exc).__name__}: {exc}{dll_hint}")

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
            connection = sqlite3.connect(db_path, timeout=30.0)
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
        from .config import load_class_map, load_legacy_v1_class_map
        class_map = load_class_map(root / "config" / "classes.json")
        add("class_taxonomy", len(class_map.model_by_index) == 41, f"Configured model classes: {len(class_map.model_by_index)}")
        legacy_map = load_legacy_v1_class_map(root / "config" / "classes.json")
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
    """Execute main."""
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
    parser.add_argument("--pip-check-only", action="store_true",
                        help="Verify HelioRise pip dependency consistency without failing on unrelated third-party packages")
    parser.add_argument("--extras", default="",
                        help="Comma-separated HelioRise optional extras that must pass pip check (default: all managed)")
    parser.add_argument("--heal", action="store_true",
                        help="Automatically upgrade stale transitive packages required by installed HelioRise components")
    args = parser.parse_args(argv)
    if args.pip_check_only:
        parsed_extras = {e.strip().lower() for e in str(args.extras or "").split(",") if e.strip()} if str(args.extras or "").strip() else None
        try:
            ok, detail = check_pip_consistency(args.app_root, extras=parsed_extras, heal=bool(args.heal))
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"HelioRise pip check failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        stream = sys.stdout if ok else sys.stderr
        print(detail, file=stream)
        return 0 if ok else 1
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
        from .core.filesystem import atomic_write_text
        atomic_write_text(report_path, output + "\n", mode=0o644)
    except OSError as exc:
        print(f"Could not persist preflight report: {exc}", file=sys.stderr)
        return 1
    return 0 if report["status"] == "passed" else 1


def get_deployment_profile_matrix(app_root: str | Path, app_home: str | Path) -> dict[str, Any]:
    """AUD-27: Return explicit local-host vs cloud-host deployment profile readiness & commands."""
    root = Path(app_root)
    home = Path(app_home)
    deploy_mode = os.environ.get("SOLARPV_DEPLOY_MODE", "desktop").strip().lower() or "desktop"
    inf_mode = os.environ.get("SOLARPV_INFERENCE_DISPATCH_MODE", "embedded").strip().lower() or "embedded"
    trn_mode = os.environ.get("SOLARPV_TRAINING_DISPATCH_MODE", "embedded").strip().lower() or "embedded"
    has_token = len(os.environ.get("SOLARPV_API_TOKEN", "").strip()) >= 32
    has_oidc = bool(
        os.environ.get("SOLARPV_JWT_SECRET", "").strip()
        or os.environ.get("SOLARPV_JWT_PUBLIC_KEY", "").strip()
        or os.environ.get("SOLARPV_JWT_JWKS_URL", "").strip()
    )
    has_object_store = bool(
        os.environ.get("AWS_ACCESS_KEY_ID", "").strip()
        or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
        or os.environ.get("S3_ENDPOINT_URL", "").strip()
    )

    if deploy_mode != "hosted":
        active_profile = "local_desktop"
    elif inf_mode == "external" or trn_mode == "external":
        active_profile = "cloud_host_multi_gpu"
    elif has_object_store or has_oidc:
        active_profile = "cloud_host_single"
    else:
        active_profile = "local_host_docker"

    profiles = [
        {
            "profile_id": "local_desktop",
            "title": "Local Workstation Desktop (Direct GPU + Optional Local Tunnel)",
            "deploy_mode": "desktop",
            "recommended_for": "Primary 24 GB GPU workstation running YOLO/VLM training, raw-frame Option 2, and local QGIS.",
            "compose_files": [],
            "launch_command": "Launch_Solar_PV_Thermography_Detection_App.bat",
            "files_present": (root / "Launch_Solar_PV_Thermography_Detection_App.bat").is_file(),
        },
        {
            "profile_id": "local_host_docker",
            "title": "Local-Host Docker Workstation (Single GPU Container + Host Volume)",
            "deploy_mode": "hosted",
            "recommended_for": "Office LAN / Cloudflare Tunnel GPU host with host-mounted datasets and Bearer token auth.",
            "compose_files": ["docker-compose.yml", "docker-compose.gpu.yml", "docker-compose.local-host.yml"],
            "launch_command": "docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.local-host.yml up --build",
            "files_present": all((root / f).is_file() for f in ("docker-compose.yml", "docker-compose.gpu.yml", "docker-compose.local-host.yml")),
        },
        {
            "profile_id": "cloud_host_single",
            "title": "Cloud-Host Single Node (HTTPS + Bearer/OIDC Auth)",
            "deploy_mode": "hosted",
            "recommended_for": "Managed single-VM HTTPS deployment with TLS reverse proxy and cloud storage.",
            "compose_files": ["docker-compose.yml", "docker-compose.https.yml"],
            "launch_command": "docker compose -f docker-compose.yml -f docker-compose.https.yml up --build",
            "files_present": all((root / f).is_file() for f in ("docker-compose.yml", "docker-compose.https.yml")),
        },
        {
            "profile_id": "cloud_host_multi_gpu",
            "title": "Cloud-Host Multi-Service GPU Topology (API + Detached Inference & Training Workers)",
            "deploy_mode": "hosted",
            "recommended_for": "Production multi-user cloud hosting with isolated API, GPU inference worker, and GPU training worker.",
            "compose_files": [
                "docker-compose.multi.yml",
                "docker-compose.gpu-worker.yml",
                "docker-compose.gpu-training-worker.yml",
                "docker-compose.cloud-host.yml",
            ],
            "launch_command": "docker compose -f docker-compose.multi.yml -f docker-compose.gpu-worker.yml -f docker-compose.gpu-training-worker.yml -f docker-compose.cloud-host.yml up --build",
            "files_present": all(
                (root / f).is_file()
                for f in (
                    "docker-compose.multi.yml",
                    "docker-compose.gpu-worker.yml",
                    "docker-compose.gpu-training-worker.yml",
                    "docker-compose.cloud-host.yml",
                )
            ),
        },
    ]
    return {
        "app_version": __version__,
        "active_profile": active_profile,
        "deploy_mode": deploy_mode,
        "inference_dispatch_mode": inf_mode,
        "training_dispatch_mode": trn_mode,
        "app_home": str(home),
        "security_readiness": {
            "api_token_configured": has_token,
            "oidc_jwt_configured": has_oidc,
            "cloud_object_storage_configured": has_object_store,
        },
        "profiles": profiles,
    }


if __name__ == "__main__":
    raise SystemExit(main())
