"""In-app VLM Fine-Tuning (LLaMA-Factory LoRA / QLoRA) & Local Ollama Domain-Model Studio."""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty
import logging

from collections import deque
from contextlib import nullcontext
from datetime import datetime, timezone
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from typing import Any

from .filesystem import is_regular_nonsymlink_file, is_link_or_reparse_point, reject_linked_path_components, resolve_within_root
from .hybrid_pipeline import HybridRAGStore, export_vlm_sft_and_rag_package


import sys


def _candidate_vlm_lora_venv_dirs(app_home: Path | None = None) -> list[Path]:
    roots: list[Path] = []
    if app_home is not None:
        roots.extend([Path(app_home), Path(app_home).parent])
    for env_key in ("SOLARPV_HOME", "DRONETHERMO_DATA"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            p = Path(raw).expanduser()
            roots.extend([p, p.parent])
    py_parent = Path(sys.executable).resolve().parent
    roots.extend([py_parent.parent.parent, py_parent.parent])
    seen: set[Path] = set()
    vlm_dirs: list[Path] = []
    for r in roots:
        cand = r / "venv_vlm_lora"
        if cand not in seen and cand.is_dir() and not is_link_or_reparse_point(cand):
            seen.add(cand)
            vlm_dirs.append(cand)
    return vlm_dirs


def _venv_site_packages_dirs(venv_or_py: Path) -> list[Path]:
    """Return site-packages directories for either a venv root or a python executable inside it."""
    p = Path(venv_or_py)
    roots = [p]
    if p.is_file():
        roots.extend([p.parent.parent, p.parent])
    found: list[Path] = []
    for r in roots:
        win_sp = r / "Lib" / "site-packages"
        if win_sp.is_dir():
            found.append(win_sp)
        lib_dir = r / "lib"
        if lib_dir.is_dir():
            for sub in lib_dir.glob("python*/site-packages"):
                if sub.is_dir():
                    found.append(sub)
    return found


def _vlm_env_has_package(module_name: str, *, app_home: Path | None = None, python_exe: str | Path | None = None) -> bool:
    """Fast zero-subprocess check for a Python package across isolated venv_vlm_lora and active interpreter."""
    if python_exe is not None:
        py_p = Path(python_exe)
        try:
            if py_p.resolve() == Path(sys.executable).resolve() and importlib.util.find_spec(module_name) is not None:
                return True
        except OSError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 74")
        for sp in _venv_site_packages_dirs(py_p):
            if (sp / module_name).is_dir() or (sp / f"{module_name}.py").is_file():
                return True
    for vdir in _candidate_vlm_lora_venv_dirs(app_home):
        for sp in _venv_site_packages_dirs(vdir):
            if (sp / module_name).is_dir() or (sp / f"{module_name}.py").is_file():
                return True
    return importlib.util.find_spec(module_name) is not None


def _resolve_supported_llamafactory_template(template: str, *, app_home: Path | None = None, python_exe: str | Path | None = None) -> str:
    """Fallback `qwen3_vl` -> `qwen2_vl` only when an older installed LLaMA-Factory lacks `qwen3_vl` in template.py."""
    if template != "qwen3_vl":
        return template
    sp_dirs: list[Path] = []
    if python_exe:
        sp_dirs.extend(_venv_site_packages_dirs(Path(python_exe)))
    for vdir in _candidate_vlm_lora_venv_dirs(app_home):
        sp_dirs.extend(_venv_site_packages_dirs(vdir))
    sp_dirs.extend(_venv_site_packages_dirs(Path(sys.executable)))
    for sp in sp_dirs:
        tpl_py = sp / "llamafactory" / "data" / "template.py"
        if tpl_py.is_file():
            try:
                txt = tpl_py.read_text(encoding="utf-8", errors="ignore")
                return "qwen3_vl" if "qwen3_vl" in txt else "qwen2_vl"
            except OSError:
                return template
    return template


def _candidate_vlm_pythons(app_home: Path | None = None) -> list[Path]:
    out: list[Path] = []
    rel_names = ("Scripts/python.exe", "bin/python", "bin/python3") if os.name == "nt" else ("bin/python", "bin/python3", "Scripts/python.exe")
    for vdir in _candidate_vlm_lora_venv_dirs(app_home):
        for rel in rel_names:
            cand = vdir / rel
            if cand.is_file():
                out.append(cand)
                break
    cur_py = Path(sys.executable)
    if cur_py not in out:
        out.append(cur_py)
    return out


def resolve_lora_trainer_command(
    workspace_dir: Path | None = None,
    *,
    preferred_backend: str = "auto",
    app_home: Path | None = None,
) -> dict[str, Any]:
    """Detect LLaMA-Factory CLI or Unsloth across isolated venv_vlm_lora, active venv, and PATH."""
    pref = str(preferred_backend or "auto").strip().lower()
    py_candidates = _candidate_vlm_pythons(app_home)
    unsloth_script = str(workspace_dir / "train_unsloth_qwen3vl_lora.py") if workspace_dir is not None else "train_unsloth_qwen3vl_lora.py"

    if pref == "unsloth":
        for py_c in py_candidates:
            if _vlm_env_has_package("unsloth", python_exe=py_c):
                return {"available": True, "engine": "unsloth-fastvision", "path": str(py_c), "python_path": str(py_c), "cmd_prefix": [str(py_c), unsloth_script]}

    if pref in {"auto", "llamafactory"}:
        py_exe = Path(sys.executable)
        exe_names = ("llamafactory-cli.exe", "llamafactory-cli") if os.name == "nt" else ("llamafactory-cli", "llamafactory-cli.exe")
        search_dirs: list[Path] = []
        for vdir in _candidate_vlm_lora_venv_dirs(app_home):
            search_dirs.extend([vdir / "Scripts", vdir / "bin", vdir])
        search_dirs.extend([py_exe.parent, py_exe.parent / "Scripts", py_exe.parent / "bin"])
        for d in search_dirs:
            for ename in exe_names:
                cand = d / ename
                if cand.is_file():
                    sib_py = next((d / pn for pn in ("python.exe", "python", "python3") if (d / pn).is_file()), None)
                    eff_py = str(sib_py) if sib_py is not None else str(py_candidates[0])
                    return {"available": True, "engine": "llamafactory-cli", "path": str(cand), "python_path": eff_py, "cmd_prefix": [str(cand)]}
        which_bin = shutil.which("llamafactory-cli")
        if which_bin:
            wb_p = Path(which_bin).resolve()
            sib_py = next((wb_p.parent / pn for pn in ("python.exe", "python", "python3") if (wb_p.parent / pn).is_file()), None)
            eff_py = str(sib_py) if sib_py is not None else str(py_candidates[0])
            return {"available": True, "engine": "llamafactory-cli", "path": which_bin, "python_path": eff_py, "cmd_prefix": [str(which_bin)]}
        for py_c in py_candidates:
            if _vlm_env_has_package("llamafactory", python_exe=py_c):
                return {"available": True, "engine": "python -m llamafactory.cli", "path": str(py_c), "python_path": str(py_c), "cmd_prefix": [str(py_c), "-m", "llamafactory.cli"]}

    if pref in {"auto", "unsloth"}:
        for py_c in py_candidates:
            if _vlm_env_has_package("unsloth", python_exe=py_c):
                return {"available": True, "engine": "unsloth-fastvision", "path": str(py_c), "python_path": str(py_c), "cmd_prefix": [str(py_c), unsloth_script]}

    return {"available": False, "engine": None, "path": None, "python_path": None, "cmd_prefix": None}


class VLMTrainerError(ValueError):
    """Raised when VLM training or Ollama build inputs/prerequisites are invalid."""


_SAFE_MODEL_TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{1,159}$")
_SAFE_OLLAMA_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,79}$")
_SAFE_TEMPLATE = re.compile(r"^[A-Za-z0-9_.-]{2,64}$")
_SAFE_LORA_TARGET = re.compile(r"^[A-Za-z0-9_,.-]{1,256}$")


def normalize_vlm_template(template: str | None, *, base_model: str | None = None) -> str:
    """Normalize Qwen3-VL (`qwen3_vl`) and Qwen2.5-VL (`qwen2_vl`) template aliases."""
    raw = str(template or "").strip()
    bm_low = str(base_model or "").casefold()
    if raw in {"", "auto"}:
        return "qwen3_vl" if "qwen3" in bm_low else "qwen2_vl"
    if raw in {"qwen3_vl", "qwen3-vl", "qwen3.5_vl", "qwen3_5_vl"}:
        return "qwen3_vl"
    if raw in {"qwen2_vl", "qwen2_5_vl", "qwen2.5_vl", "qwen2.5-vl", "qwen2-vl"}:
        return "qwen3_vl" if ("qwen3" in bm_low and raw == "qwen2_vl") else "qwen2_vl"
    if not _SAFE_TEMPLATE.fullmatch(raw):
        raise VLMTrainerError(f"Unsupported VLM template identifier: {raw!r}")
    return raw


def _render_simple_yaml(mapping: dict[str, Any]) -> str:
    """Serialize flat LLaMA-Factory config keys to clean UTF-8 YAML without requiring PyYAML."""
    lines = ["# Generated by SolarPV VLM Fine-Tuning Studio"]
    for key, val in mapping.items():
        if val is None:
            continue
        if isinstance(val, bool):
            lines.append(f"{key}: {'true' if val else 'false'}")
        elif isinstance(val, float):
            # YAML 1.1 (PyYAML) parses bare scientific floats like 5e-05 as strings.
            rendered = f"{val:.12f}".rstrip("0")
            if rendered.endswith("."):
                rendered += "0"
            lines.append(f"{key}: {rendered}")
        elif isinstance(val, int):
            lines.append(f"{key}: {val}")
        else:
            lines.append(f"{key}: {json.dumps(str(val), ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


def inspect_vlm_training_dataset_and_env(
    *,
    store: Any,
    app_home: Path,
    project_id: str | None = None,
    scope_job_id: str | None = None,
) -> dict[str, Any]:
    """Summarize reviewed VLM SFT crops, 3-panel multi-view strips, RAG rules, and local CLI tools."""
    proj = store.ensure_default_project() or {}
    pid = str(project_id or proj.get("id") or "default")
    jobs_to_scan: list[dict[str, Any]] = []
    if scope_job_id and str(scope_job_id).strip():
        j = store.get_job(str(scope_job_id).strip())
        if j and j.get("kind") == "inference" and j.get("run_id"):
            jobs_to_scan.append(j)
            if j.get("project_id"):
                pid = str(j["project_id"])
    else:
        if hasattr(store, "list_completed_inference_job_refs"):
            raw_jobs = store.list_completed_inference_job_refs(pid) or []
            for j_meta in raw_jobs:
                if isinstance(j_meta, dict) and j_meta.get("kind") == "inference" and j_meta.get("run_id"):
                    jobs_to_scan.append(j_meta)
        else:
            raw_jobs = (
                store.list_project_records(pid, "jobs")
                if hasattr(store, "list_project_records")
                else (store.list_jobs(pid, limit=100000) if hasattr(store, "list_jobs") else [])
            )
            for j_meta in raw_jobs or []:
                if isinstance(j_meta, dict) and j_meta.get("kind") == "inference" and j_meta.get("status") == "completed" and j_meta.get("run_id"):
                    full_j = store.get_job(j_meta["id"]) if hasattr(store, "get_job") else j_meta
                    if full_j:
                        jobs_to_scan.append(full_j)

    confirmed_count = 0
    rejected_fp_count = 0
    needs_review_count = 0
    multiview_3panel_count = 0
    per_class_confirmed: dict[int, int] = {}

    def _iter_all_run_detections(rid: str):
        if hasattr(store, "list_detections_page"):
            cursor_tok: str | None = None
            seen_tok: set[str] = set()
            while True:
                page = store.list_detections_page(
                    rid, limit=500, cursor=cursor_tok, include_retired=False, include_excluded=True
                )
                items = list(page.get("items") or [])
                for it in items:
                    yield it
                nxt = page.get("next_cursor")
                if not page.get("has_more") or not nxt or str(nxt) in seen_tok:
                    break
                seen_tok.add(str(nxt))
                cursor_tok = str(nxt)
        else:
            yield from (store.list_detections(rid, limit=100000, include_retired=False, include_excluded=True) or [])

    for j_rec in jobs_to_scan:
        run_id = str(j_rec["run_id"])
        for row in _iter_all_run_detections(run_id):
            ap = str(row.get("asset_path") or "").strip()
            geom = dict_or_empty(row.get("geometry"))
            poly = geom.get("polygon") or row.get("polygon") or []
            if not ap or len(poly) < 3 or not Path(ap).is_file():
                continue
            st = str(row.get("review_status") or "")
            is_fp = bool(row.get("excluded")) or st == "rejected"
            has_mv = bool(isinstance(row.get("raw_image_markers"), list) and len(row["raw_image_markers"]) >= 1)
            if is_fp:
                rejected_fp_count += 1
                if has_mv:
                    multiview_3panel_count += 1
            elif st in {"confirmed", "approved"}:
                confirmed_count += 1
                raw_ci = row.get("raw_yolo_class_index")
                c_i = (
                    int(raw_ci)
                    if (not row.get("edited") and not row.get("vlm_changed") and isinstance(raw_ci, int) and not isinstance(raw_ci, bool) and 0 <= int(raw_ci) <= 40)
                    else int(row.get("model_index", row.get("class_index", 0)) or 0)
                )
                per_class_confirmed[c_i] = per_class_confirmed.get(c_i, 0) + 1
                if has_mv:
                    multiview_3panel_count += 1
            elif st == "needs_review":
                needs_review_count += 1

    rag_rules = HybridRAGStore(app_home).list_rules(pid)
    custom_rag = sum(1 for r in rag_rules if not r.get("builtin"))

    lora_res = resolve_lora_trainer_command(app_home=app_home)
    lf_bin = lora_res["path"] if lora_res["available"] else None
    ollama_bin = shutil.which("ollama")
    has_qwen_utils = _vlm_env_has_package("qwen_vl_utils", app_home=app_home, python_exe=lora_res.get("python_path"))
    has_unsloth = _vlm_env_has_package("unsloth", app_home=app_home, python_exe=lora_res.get("python_path"))
    cuda_available = False
    gpu_name = None
    try:
        import torch
        cuda_available = bool(torch.cuda.is_available())
        if cuda_available:
            gpu_name = str(torch.cuda.get_device_name(0))
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal fallback path at line 284", exc_info=True)

    vlm_runs_root = app_home / "models" / "vlm_lora"
    saved_runs: list[dict[str, Any]] = []
    if vlm_runs_root.is_dir():
        for d in sorted(vlm_runs_root.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)[:12]:
            if d.is_dir() and (d / "train_qwen25vl_lora.yaml").is_file():
                has_adapter = any((d / "adapter_output").glob("adapter_model.*")) if (d / "adapter_output").is_dir() else False
                saved_runs.append({
                    "run_dir": str(d),
                    "name": d.name,
                    "has_trained_adapter": has_adapter,
                    "train_yaml": str(d / "train_qwen25vl_lora.yaml"),
                })

    return {
        "project_id": pid,
        "completed_inference_runs_scanned": len(jobs_to_scan),
        "confirmed_positive_crops": confirmed_count,
        "rejected_false_positive_crops": rejected_fp_count,
        "total_reviewed_sft_samples": confirmed_count + rejected_fp_count,
        "needs_review_crops": needs_review_count,
        "multiview_3panel_samples": multiview_3panel_count,
        "total_rag_rules": len(rag_rules),
        "custom_site_rag_rules": custom_rag,
        "classes_with_20plus_examples": sum(1 for n in per_class_confirmed.values() if n >= 20),
        "classes_with_50plus_examples": sum(1 for n in per_class_confirmed.values() if n >= 50),
        "recommended_qwen3_tier": (
            "24GB GPU Sweet Spot: Qwen3-VL-8B-Instruct LoRA (~12GB VRAM; 20-50+ examples/class reached)"
            if any(n >= 20 for n in per_class_confirmed.values())
            else "24GB GPU Co-Resident: qwen3-vl:8b-instruct (~8-12GB VRAM) + IEC RAG, or qwen3-vl:32b-instruct (4-bit sequential teacher)"
        ),
        "environment": {
            "unsloth_installed": has_unsloth,
            "llamafactory_cli_available": bool(lora_res["available"]),
            "llamafactory_cli_path": lf_bin,
            "lora_engine": lora_res["engine"],
            "qwen_vl_utils_installed": has_qwen_utils,
            "ollama_cli_available": bool(ollama_bin),
            "ollama_cli_path": ollama_bin,
            "cuda_available": cuda_available,
            "gpu_name": gpu_name,
            "install_hint": "pip install llamafactory qwen-vl-utils",
        },
        "saved_vlm_workspaces": saved_runs,
        "cumulative_corpus": _safe_collector_summary(app_home),
        "unlimited_pagination": True,
    }


def _safe_collector_summary(app_home: Path) -> dict[str, Any]:
    try:
        from .vlm_corpus_collector import SiteVLMCorpusCollector
        return SiteVLMCorpusCollector(app_home).summary()
    except Exception:
        return {"policy": "positive_only_initial", "negative_learning_active": False, "positive_sample_count": 0, "site_count": 0}


def _build_consolidated_corpus_report(
    *,
    lineage_records: list[dict[str, Any]],
    site_split: dict[str, Any],
    positive_only: bool,
    duplicates_removed: int = 0,
    skip_counts: dict[str, Any] | None = None,
    sources_used: list[str] | None = None,
) -> dict[str, Any]:
    """Generate the Section 7.2 machine-readable consolidated VLM dataset quality & class-by-technology report."""
    per_class: dict[str, int] = {}
    per_tech: dict[str, int] = {}
    class_by_tech: dict[str, dict[str, int]] = {}
    prov_counts: dict[str, int] = {
        "ground_truth_positive": 0,
        "confirmed_positive": 0,
        "manually_added_positive": 0,
        "pseudo_positive": 0,
    }
    origin_counts: dict[str, int] = {
        "original_yolo_datasets": 0,
        "reviewed_yolo_detections": 0,
        "reviewed_yoloe_pass2": 0,
        "manually_added_positives": 0,
    }
    unique_images: set[str] = set()
    unknown_tech = 0

    for rec in lineage_records:
        if not isinstance(rec, dict):
            continue
        if positive_only and str(rec.get("verdict") or "") == "false_positive":
            continue
        cls_nm = str(rec.get("class_name") or "unknown_class")
        tech_nm = str(rec.get("module_technology") or rec.get("technology") or "unknown")
        per_class[cls_nm] = per_class.get(cls_nm, 0) + 1
        per_tech[tech_nm] = per_tech.get(tech_nm, 0) + 1
        bkt = class_by_tech.setdefault(cls_nm, {})
        bkt[tech_nm] = bkt.get(tech_nm, 0) + 1
        if tech_nm == "unknown":
            unknown_tech += 1
        src_img = str(rec.get("source_image_path") or rec.get("source_image") or rec.get("image") or "").strip()
        if src_img:
            unique_images.add(src_img)
        tier = str(rec.get("provenance_tier") or "confirmed_positive")
        prov_counts[tier] = prov_counts.get(tier, 0) + 1
        origin = str(rec.get("corpus_origin") or rec.get("detection_source") or "")
        if origin == "local_yolo_dataset":
            origin_counts["original_yolo_datasets"] += 1
        elif tier == "manually_added_positive" or "manual" in origin:
            origin_counts["manually_added_positives"] += 1
        elif "yoloe" in origin.casefold():
            origin_counts["reviewed_yoloe_pass2"] += 1
        else:
            origin_counts["reviewed_yolo_detections"] += 1

    return {
        "schema_version": "1.0.0",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sample_type_policy": "positive_only_initial" if positive_only else "legacy_confirm_and_reject",
        "negative_learning_active": False,
        "sources_consolidated": list(sources_used or []),
        "total_eligible_positive_samples": sum(per_class.values()),
        "unique_source_images": len(unique_images),
        "samples_per_original_class": dict(sorted(per_class.items(), key=lambda kv: (-kv[1], kv[0]))),
        "samples_per_technology": dict(sorted(per_tech.items())),
        "class_by_technology_distribution": {k: dict(sorted(v.items())) for k, v in sorted(class_by_tech.items())},
        "provenance_counts": prov_counts,
        "source_origin_counts": origin_counts,
        "duplicates_removed": int(duplicates_removed),
        "unknown_technology_samples": unknown_tech,
        "excluded_or_skipped": dict(skip_counts or {}),
        "site_split": {
            "train_site_ids": list(site_split.get("train_site_ids") or []),
            "val_site_ids": list(site_split.get("val_site_ids") or []),
            "train_count": int(site_split.get("train_count", 0)),
            "eval_count": int(site_split.get("eval_count", 0)),
            "leakage_verified": bool(site_split.get("leakage_verified", True)),
        },
    }


class VLMTrainingManager:
    """Thread-safe workspace builder & background subprocess supervisor for VLM LoRA & Ollama builds."""

    def __init__(self, *, store: Any, app_home: Path, settings_store: Any = None, hosted_mode: bool = False, hosted_data_root: Path | None = None, accelerator_guard: Any = None) -> None:
        self.store = store
        self._accelerator_guard = accelerator_guard or nullcontext
        self.app_home = Path(app_home)
        self.settings_store = settings_store
        self.hosted_mode = bool(hosted_mode)
        self.hosted_data_root = hosted_data_root
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._cancel_requested = False
        self._state: dict[str, Any] = {
            "job_id": None,
            "kind": None,
            "status": "idle",
            "message": "Ready to stage or train VLM.",
            "workspace_dir": None,
            "adapter_output_dir": None,
            "merged_output_dir": None,
            "sft_zip_path": None,
            "sample_count": 0,
            "started_at": None,
            "finished_at": None,
            "return_code": None,
            "ollama_model_name": None,
            "evaluation_progress": None,
        }
        self._logs: deque[str] = deque(maxlen=200)
        self._state_file = self.app_home / "models" / "vlm_lora" / "vlm_trainer_state.json"
        self._registry_file = self.app_home / "models" / "vlm_lora" / "vlm_model_registry.json"
        self._load_persisted_state()

    def _load_persisted_state(self) -> None:
        """Restore the last persisted VLM LoRA / Ollama job state after an API restart."""
        if not self._state_file.is_file() or is_link_or_reparse_point(self._state_file):
            return
        try:
            saved = json.loads(self._state_file.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                if str(saved.get("status") or "").lower() in {"queued", "running"}:
                    persisted = self.store.get_job_status(str(saved.get("job_id") or ""))
                    if persisted and persisted.get("status") in {"completed", "failed", "cancelled", "interrupted"}:
                        saved.update(status=persisted["status"], message=persisted.get("message") or "VLM job ended.")
                    else:
                        saved.update(status="detached", message="API restarted. The recorded VLM reservation remains protected; inspect the log and queue before restarting.")

                for k in self._state:
                    if k in saved:
                        self._state[k] = saved[k]
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 379", exc_info=True)

    def _persist_state(self) -> None:
        """Atomically save VLMTrainingManager state to disk so restarts preserve run history."""
        from .core.filesystem import atomic_write_json
        try:
            with self._lock:
                snap = dict(self._state)
            atomic_write_json(self._state_file, snap, indent=2, ensure_ascii=False, mode=0o644)
        except OSError:
            logging.getLogger(__name__).debug("Failed to persist VLM training state", exc_info=True)

    def _append_log(self, line: str, log_file: Path | None = None) -> None:
        clean = str(line).rstrip("\r\n")
        if not clean:
            return
        with self._lock:
            self._logs.append(clean)
        if log_file is not None:
            try:
                with log_file.open("a", encoding="utf-8") as fh:
                    fh.write(clean + "\n")
            except OSError:
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 405")

    def get_status(self, *, project_id: str | None = None, scope_job_id: str | None = None) -> dict[str, Any]:
        """Execute get status on ``VLMTrainingManager``."""
        readiness = inspect_vlm_training_dataset_and_env(
            store=self.store, app_home=self.app_home, project_id=project_id, scope_job_id=scope_job_id
        )
        with self._lock:
            state_copy = dict(self._state)
            logs_copy = list(self._logs)
        return {
            **state_copy,
            "logs": logs_copy,
            "readiness": readiness,
            "deployment": self.get_deployment_registry(),
        }


    def get_learning_insights(self, *, project_id: str | None = None, scope_job_id: str | None = None) -> dict[str, Any]:
        """Return concrete evidence of what the VLM is learning: class/verdict breakdown, sample prompt+JSON pairs, LoRA loss/eval_loss curve, and Ollama Modelfile rules."""
        status_doc = self.get_status(project_id=project_id, scope_job_id=scope_job_id)
        ws_candidates: list[Path] = []
        if status_doc.get("workspace_dir"):
            ws_candidates.append(Path(str(status_doc["workspace_dir"])))
        vlm_runs_root = self.app_home / "models" / "vlm_lora"
        if vlm_runs_root.is_dir():
            for d in sorted(vlm_runs_root.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)[:8]:
                if d.is_dir() and d not in ws_candidates:
                    ws_candidates.append(d)

        class_breakdown: dict[str, dict[str, int]] = {}
        sample_lessons: list[dict[str, Any]] = []
        loss_history: list[dict[str, Any]] = []
        modelfile_preview = ""
        active_ws_str = None

        for ws in ws_candidates:
            if active_ws_str is not None and str(ws) != active_ws_str:
                continue
            sft_file = (ws / "qwen3_vl_sharegpt_sft.jsonl") if (ws / "qwen3_vl_sharegpt_sft.jsonl").is_file() else (ws / "qwen2_5_vl_sharegpt_sft.jsonl")
            if sft_file.is_file() and not sample_lessons:
                active_ws_str = str(ws)
                for idx, raw_ln in enumerate(sft_file.read_text(encoding="utf-8", errors="replace").splitlines()):
                    if not raw_ln.strip():
                        continue
                    try:
                        rec = json.loads(raw_ln)
                    except Exception:
                        logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/vlm_trainer.py:451", exc_info=True)
                        continue
                    msgs = rec.get("messages") or rec.get("conversations") or []
                    u_txt = ""
                    a_txt = ""
                    for m in msgs:
                        r = str(m.get("role") or m.get("from") or "").lower()
                        c = str(m.get("content") or m.get("value") or "")
                        if r in {"user", "human"} and not u_txt:
                            u_txt = c
                        elif r in {"assistant", "gpt"} and not a_txt:
                            a_txt = c
                    verdict = "confirm"
                    cls_label = "thermal_defect"
                    try:
                        m_j = re.search(r"\{.*\}", a_txt, flags=re.S)
                        if m_j:
                            aj = json.loads(m_j.group(0))
                            verdict = str(aj.get("verdict") or verdict).lower()
                            cls_label = str(aj.get("suggested_class") or aj.get("predicted_class") or aj.get("class_name") or aj.get("source_class") or cls_label)
                    except Exception:
                        if "false_positive" in a_txt.lower() or "reject" in a_txt.lower():
                            verdict = "false_positive"
                    bucket = class_breakdown.setdefault(cls_label, {"confirm": 0, "reject_fp": 0, "total": 0})
                    if "false" in verdict or "reject" in verdict:
                        bucket["reject_fp"] += 1
                    else:
                        bucket["confirm"] += 1
                    bucket["total"] += 1
                    if len(sample_lessons) < 8:
                        imgs = rec.get("images") or []
                        img_rel = str(imgs[0]) if imgs else ""
                        sample_lessons.append({
                            "index": idx + 1,
                            "class_name": cls_label,
                            "verdict": verdict,
                            "image_rel": img_rel,
                            "is_multiview_3panel": "3panel" in img_rel or "multiview" in u_txt.lower() or "3-panel" in u_txt.lower(),
                            "prompt_excerpt": u_txt[:360],
                            "target_response": a_txt[:420],
                        })

            # Parse LoRA step loss & eval_loss from trainer_state.json or trainer_log.jsonl or vlm_training.log
            if not loss_history:
                ts_file = ws / "adapter_output" / "trainer_state.json"
                tl_file = ws / "adapter_output" / "trainer_log.jsonl"
                if ts_file.is_file():
                    try:
                        ts_doc = json.loads(ts_file.read_text(encoding="utf-8"))
                        for entry in (ts_doc.get("log_history") or []):
                            if "loss" in entry or "eval_loss" in entry:
                                loss_history.append({
                                    "step": entry.get("step"),
                                    "epoch": round(float(entry["epoch"]), 3) if entry.get("epoch") is not None else None,
                                    "loss": round(float(entry["loss"]), 4) if entry.get("loss") is not None else None,
                                    "eval_loss": round(float(entry["eval_loss"]), 4) if entry.get("eval_loss") is not None else None,
                                    "learning_rate": entry.get("learning_rate"),
                                })
                    except Exception:
                        logging.getLogger(__name__).debug("Non-fatal fallback path at line 508", exc_info=True)
                elif tl_file.is_file():
                    for ln in tl_file.read_text(encoding="utf-8", errors="replace").splitlines():
                        try:
                            entry = json.loads(ln)
                            if "loss" in entry or "eval_loss" in entry:
                                loss_history.append({
                                    "step": entry.get("current_steps") or entry.get("step"),
                                    "epoch": entry.get("epoch"),
                                    "loss": entry.get("loss"),
                                    "eval_loss": entry.get("eval_loss"),
                                    "learning_rate": entry.get("lr") or entry.get("learning_rate"),
                                })
                        except Exception:
                            logging.getLogger(__name__).debug("Non-fatal fallback path at line 522", exc_info=True)

            mf_p = ws / "Modelfile.ollama"
            if mf_p.is_file() and not modelfile_preview:
                modelfile_preview = mf_p.read_text(encoding="utf-8", errors="replace")[:3500]

        if not loss_history:
            for ln in (status_doc.get("logs") or []):
                if "'loss':" in ln or '"loss":' in ln or "'eval_loss':" in ln:
                    try:
                        m_d = re.search(r"\{[^\}]+\}", ln)
                        if m_d:
                            cleaned = m_d.group(0).replace("'", '"')
                            obj = json.loads(cleaned)
                            loss_history.append({
                                "step": obj.get("step"),
                                "epoch": obj.get("epoch"),
                                "loss": obj.get("loss"),
                                "eval_loss": obj.get("eval_loss"),
                                "learning_rate": obj.get("learning_rate"),
                            })
                    except Exception:
                        logging.getLogger(__name__).debug("Non-fatal fallback path at line 544", exc_info=True)

        breakdown_rows = [
            {"class_name": k, **v}
            for k, v in sorted(class_breakdown.items(), key=lambda kv: (-kv[1]["total"], kv[0]))
        ]
        return {
            "workspace_dir": active_ws_str,
            "readiness": status_doc.get("readiness"),
            "class_breakdown": breakdown_rows,
            "sample_lessons": sample_lessons,
            "loss_history": loss_history[-120:],
            "modelfile_preview": modelfile_preview,
        }

    def prepare_workspace(self, config: dict[str, Any]) -> dict[str, Any]:
        """Export reviewed SFT crops + ShareGPT JSONL and write ready-to-run LLaMA-Factory YAMLs."""
        proj = self.store.ensure_default_project() or {}
        pid = str(config.get("project_id") or proj.get("id") or "default")
        scope_jid = str(config.get("scope_job_id") or "").strip() or None
        if scope_jid:
            j = self.store.get_job(scope_jid)
            if j and j.get("project_id"):
                pid = str(j["project_id"])

        base_model = str(config.get("base_model") or "Qwen/Qwen3-VL-8B-Instruct").strip()
        is_hf_repo_id = bool(re.fullmatch(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}/[A-Za-z0-9][A-Za-z0-9._-]{0,119}$", base_model)) and not Path(base_model).exists()
        is_local_path = (not is_hf_repo_id) and (
            base_model.startswith(("/", "~", "."))
            or "\\" in base_model
            or base_model.count("/") >= 2
            or (len(base_model) >= 2 and base_model[1] == ":")
            or Path(base_model).expanduser().exists()
        )
        if is_local_path:
            bm_path = Path(base_model).expanduser()
            if self.hosted_data_root is not None:
                bm_path = resolve_within_root(self.hosted_data_root, bm_path, label="VLM base model path", must_exist=True)
            elif is_link_or_reparse_point(bm_path) or not bm_path.exists():
                raise VLMTrainerError(f"Local VLM base model path does not exist: {bm_path}")
            base_model = str(bm_path.resolve())
        elif not _SAFE_MODEL_TAG.fullmatch(base_model):
            raise VLMTrainerError(f"Invalid HuggingFace / local model identifier: {base_model!r}")

        template = normalize_vlm_template(config.get("template"), base_model=base_model)
        lora_target = str(config.get("lora_target") or "all").strip()
        if not _SAFE_LORA_TARGET.fullmatch(lora_target):
            raise VLMTrainerError("Invalid lora_target string.")

        managed_vlm_root = self.app_home / "models" / "vlm_lora"
        managed_vlm_root.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        raw_out = str(config.get("output_dir") or "").strip()
        if raw_out:
            cand_out = Path(raw_out).expanduser()
            if self.hosted_data_root is not None:
                if not cand_out.is_absolute():
                    cand_out = self.hosted_data_root / cand_out
                reject_linked_path_components(self.hosted_data_root, cand_out, label="VLM output folder")
                cand_out = resolve_within_root(self.hosted_data_root, cand_out, label="VLM output folder", must_exist=False)
            if is_link_or_reparse_point(cand_out):
                raise VLMTrainerError("VLM output folder cannot be a symbolic link or reparse point.")
            workspace_dir = cand_out.resolve(strict=False)
        else:
            workspace_dir = (managed_vlm_root / f"qwen25vl_sft_{ts}_{uuid.uuid4().hex[:6]}").resolve(strict=False)

        # A new run must never overwrite a prior adapter or best checkpoint.
        if workspace_dir.is_dir() and any(workspace_dir.iterdir()):
            workspace_dir = workspace_dir / f"vlm_sft_{ts}_{uuid.uuid4().hex[:6]}"
        workspace_dir.mkdir(parents=True, exist_ok=True)
        normalized_cfg = {**config, "base_model": base_model, "template": template, "lora_target": lora_target}
        local_dataset = str(config.get("local_yolo_dataset_path") or "").strip()
        merge_reviewed = bool(config.get("merge_reviewed_corpus", True))
        if local_dataset:
            source = Path(local_dataset).expanduser()
            if self.hosted_data_root is not None:
                reject_linked_path_components(self.hosted_data_root, source, label="Local VLM YOLO dataset")
                source = resolve_within_root(self.hosted_data_root, source, label="Local VLM YOLO dataset", must_exist=True)
            if is_link_or_reparse_point(source) or not source.exists():
                raise VLMTrainerError("Local YOLO dataset path is unavailable or linked.")
            if scope_jid and not merge_reviewed:
                raise VLMTrainerError("Cannot specify scope_job_id when merge_reviewed_corpus is disabled for a local YOLO dataset.")
            normalized_cfg["positive_only"] = True

        eff_positive_only = bool(normalized_cfg.get("positive_only", config.get("positive_only", True)))
        zip_path = export_vlm_sft_and_rag_package(
            store=self.store,
            app_home=self.app_home,
            project_id=pid,
            job_id=("__local_yolo_source_only__" if (local_dataset and not merge_reviewed) else scope_jid),
            include_needs_review=bool(config.get("include_needs_review", False)),
            vlm_train_params=normalized_cfg,
            positive_only=eff_positive_only,
        )
        _max_vlm_unpacked = 4 * 1024 * 1024 * 1024
        _unpacked_total = 0
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                m_name = info.filename.replace("\\", "/")
                if not m_name or m_name.startswith("/") or ".." in m_name.split("/"):
                    raise VLMTrainerError(f"Unsafe archive entry path in VLM SFT package: {info.filename!r}")
                if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                    raise VLMTrainerError(f"Symlink archive entry is forbidden in VLM SFT package: {info.filename!r}")
                dest_entry = resolve_within_root(workspace_dir, m_name, label="VLM SFT workspace entry", must_exist=False)
                if info.is_dir() or m_name.endswith("/"):
                    dest_entry.mkdir(parents=True, exist_ok=True)
                    continue
                _unpacked_total += max(0, int(info.file_size))
                if _unpacked_total > _max_vlm_unpacked:
                    raise VLMTrainerError("VLM SFT package exceeds the 4 GiB uncompressed safety limit.")
                dest_entry.parent.mkdir(parents=True, exist_ok=True)
                if is_link_or_reparse_point(dest_entry) or is_link_or_reparse_point(dest_entry.parent):
                    raise VLMTrainerError("VLM SFT workspace target cannot be a link or reparse point.")
                with zf.open(info, "r") as src_s, dest_entry.open("wb") as dst_s:
                    while True:
                        buf = src_s.read(65536)
                        if not buf:
                            break
                        dst_s.write(buf)

        corpus_sources_used: list[str] = []
        reviewed_count_merged = 0
        yolo_count_merged = 0
        duplicates_removed = 0
        yolo_skip_counts: dict[str, Any] = {}

        if local_dataset:
            from .mcp_vlm_eval import prepare_vlm_dataset_from_yolo_obb
            from .vlm_corpus_collector import build_site_level_vlm_splits

            val_frac = float(config.get("val_size", 0.1) if config.get("val_size") is not None else 0.1)
            converted = prepare_vlm_dataset_from_yolo_obb(
                source,
                workspace_dir / "local_yolo_source",
                max_samples_per_class=0,
                val_fraction=val_frac,
                image_max_side=max(128, min(2048, int(float(config.get("image_max_pixels") or 1048576) ** 0.5))),
            )
            yolo_skip_counts = dict(converted.get("skip_counts") or {})
            local_root = Path(converted["output_dir"])
            train_name, eval_name = "qwen3_vl_sharegpt_sft.jsonl", "heldout_site_eval.jsonl"

            reviewed_by_id: dict[str, dict[str, Any]] = {}
            if merge_reviewed:
                for rev_fn in (train_name, eval_name):
                    rev_p = workspace_dir / rev_fn
                    if rev_p.is_file():
                        for ln in rev_p.read_text(encoding="utf-8").splitlines():
                            if ln.strip():
                                obj = json.loads(ln)
                                reviewed_by_id[str(obj.get("id"))] = obj

            existing_lineage_p = workspace_dir / "site_sample_lineage.json"
            existing_lineage = (
                json.loads(existing_lineage_p.read_text(encoding="utf-8"))
                if (merge_reviewed and existing_lineage_p.is_file())
                else []
            )

            unified_entries: list[tuple[dict[str, Any], dict[str, Any]]] = []
            inspection_records: list[dict[str, Any]] = []
            seen_inspection_keys: set[str] = set()
            seen_dedup_keys: set[str] = set()

            for lin in existing_lineage:
                if not isinstance(lin, dict):
                    continue
                sid_item = str(lin.get("sample_id") or "")
                sg_obj = reviewed_by_id.get(sid_item)
                if not sg_obj:
                    continue
                img_rel_path = (sg_obj.get("images") or [""])[0]
                img_abs = workspace_dir / img_rel_path
                crop_sig = (
                    hashlib.sha256(img_abs.read_bytes()).hexdigest()[:20]
                    if img_abs.is_file()
                    else json.dumps(lin.get("crop_bounds") or [])
                )
                insp_k = f"{lin.get('site_id')}|{lin.get('scan_id')}|{lin.get('source_annotation_id') or sid_item}"
                if insp_k not in seen_inspection_keys:
                    seen_inspection_keys.add(insp_k)
                    inspection_records.append({**lin, "corpus_origin": "reviewed_detection"})
                d_key = f"{lin.get('site_id')}|{lin.get('class_name')}|{crop_sig}"
                if d_key in seen_dedup_keys:
                    duplicates_removed += 1
                    continue
                seen_dedup_keys.add(d_key)
                lin_copy = {**lin, "corpus_origin": "reviewed_detection"}
                unified_entries.append((sg_obj, lin_copy))
                reviewed_count_merged += 1

            if reviewed_count_merged > 0:
                corpus_sources_used.append("reviewed_positive_detections")

            with (local_root / "vlm_yolo_sft.jsonl").open(encoding="utf-8") as src_yolo:
                for line in src_yolo:
                    if not line.strip():
                        continue
                    record = json.loads(line)
                    meta = dict(record.get("metadata") or {})
                    user = next(m["content"] for m in record["messages"] if m["role"] == "user")
                    assistant = next(m["content"] for m in record["messages"] if m["role"] == "assistant")
                    rel_paths = [Path(path).relative_to(workspace_dir).as_posix() for path in record["images"]]
                    crop_abs = workspace_dir / rel_paths[0] if rel_paths else None
                    crop_sig = (
                        hashlib.sha256(crop_abs.read_bytes()).hexdigest()[:20]
                        if (crop_abs is not None and crop_abs.is_file())
                        else json.dumps(meta.get("original_obb") or [])
                    )
                    sid_insp = str(meta.get("sample_id") or "")
                    insp_yk = f"{meta.get('site_id')}|{meta.get('scan_id')}|{meta.get('source_annotation_id') or sid_insp}"
                    if insp_yk not in seen_inspection_keys:
                        seen_inspection_keys.add(insp_yk)
                        inspection_records.append({**meta, "sample_id": sid_insp, "corpus_origin": "local_yolo_dataset"})
                    d_key = f"{meta.get('site_id')}|{meta.get('class_name')}|{crop_sig}"
                    if d_key in seen_dedup_keys:
                        duplicates_removed += 1
                        continue
                    seen_dedup_keys.add(d_key)
                    sid_y = str(meta.get("sample_id") or f"yolo-{yolo_count_merged + 1:06d}")
                    sg_obj = {
                        "id": sid_y,
                        "images": rel_paths,
                        "conversations": [
                            {"from": "human", "value": user},
                            {"from": "gpt", "value": assistant},
                        ],
                    }
                    lin_obj = {
                        **meta,
                        "sample_id": sid_y,
                        "image": rel_paths[0] if rel_paths else "",
                        "verdict": "confirmed_defect",
                        "corpus_origin": "local_yolo_dataset",
                    }
                    unified_entries.append((sg_obj, lin_obj))
                    yolo_count_merged += 1

            corpus_sources_used.append("local_yolo_dataset")

            all_lineage = [lin for _, lin in unified_entries]
            if val_frac > 0.0 and len(all_lineage) > 0:
                split_res = build_site_level_vlm_splits(all_lineage, val_fraction=val_frac, seed=42)
            else:
                split_res = {
                    "train_samples": all_lineage,
                    "val_samples": [],
                    "train_site_ids": sorted({str(x.get("site_id") or "") for x in all_lineage}),
                    "val_site_ids": [],
                    "leakage_verified": True,
                    "warning": "Evaluation disabled by operator.",
                }
            heldout_ids = {str(x.get("sample_id")) for x in (split_res.get("val_samples") or [])}
            train_rows: list[str] = []
            eval_rows: list[str] = []
            for sg_item, lin_item in unified_entries:
                serialized = json.dumps(sg_item, ensure_ascii=False)
                if str(lin_item.get("sample_id")) in heldout_ids:
                    eval_rows.append(serialized)
                else:
                    train_rows.append(serialized)

            (workspace_dir / train_name).write_text(("\n".join(train_rows) + "\n") if train_rows else "", encoding="utf-8")
            shutil.copyfile(workspace_dir / train_name, workspace_dir / "qwen2_5_vl_sharegpt_sft.jsonl")
            if eval_rows:
                (workspace_dir / eval_name).write_text("\n".join(eval_rows) + "\n", encoding="utf-8")
            elif (workspace_dir / eval_name).is_file():
                (workspace_dir / eval_name).unlink(missing_ok=True)

            unified_split_doc = {
                "train_site_ids": list(split_res.get("train_site_ids") or []),
                "val_site_ids": list(split_res.get("val_site_ids") or []),
                "train_count": len(train_rows),
                "eval_count": len(eval_rows),
                "leakage_verified": bool(split_res.get("leakage_verified", True)),
                "warning": split_res.get("warning"),
                "positive_only": True,
                "merged_sources": list(corpus_sources_used),
                "reviewed_positive_count": reviewed_count_merged,
                "local_yolo_positive_count": yolo_count_merged,
                "duplicates_removed": duplicates_removed,
            }
            (workspace_dir / "site_split.json").write_text(json.dumps(unified_split_doc, indent=2) + "\n", encoding="utf-8")
            (workspace_dir / "site_sample_lineage.json").write_text(json.dumps(all_lineage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (workspace_dir / "site_inspection_lineage.json").write_text(json.dumps(inspection_records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            dataset_info_path = workspace_dir / "dataset_info.json"
            dataset_info = json.loads(dataset_info_path.read_text(encoding="utf-8"))
            if eval_rows:
                dataset_info["solarpv_heldout_site_eval"] = {**dataset_info["solarpv_thermal_vlm_sft"], "file_name": eval_name}
            else:
                dataset_info.pop("solarpv_heldout_site_eval", None)
            dataset_info_path.write_text(json.dumps(dataset_info, indent=2) + "\n", encoding="utf-8")

            report_doc = _build_consolidated_corpus_report(
                lineage_records=all_lineage,
                site_split=unified_split_doc,
                positive_only=True,
                duplicates_removed=duplicates_removed,
                skip_counts=yolo_skip_counts,
                sources_used=corpus_sources_used,
            )
            (workspace_dir / "consolidated_corpus_report.json").write_text(json.dumps(report_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

            local_package = Path(zip_path).with_name(Path(zip_path).stem + "_local.zip")
            with zipfile.ZipFile(local_package, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
                for name in (
                    train_name,
                    "qwen2_5_vl_sharegpt_sft.jsonl",
                    eval_name,
                    "dataset_info.json",
                    "site_split.json",
                    "site_sample_lineage.json",
                    "consolidated_corpus_report.json",
                    "rag_knowledge_base.json",
                    "train_vlm_lora.py",
                    "train_unsloth_qwen3vl_lora.py",
                    "Modelfile.ollama",
                ):
                    member = workspace_dir / name
                    if member.is_file():
                        archive.write(member, name)
                if (workspace_dir / "images").is_dir():
                    for r_crop in sorted((workspace_dir / "images").glob("*.jpg")):
                        if r_crop.is_file() and not is_link_or_reparse_point(r_crop):
                            archive.write(r_crop, r_crop.relative_to(workspace_dir).as_posix())
                for crop in sorted((local_root / "crops").glob("*.jpg")):
                    if crop.is_file() and not is_link_or_reparse_point(crop):
                        archive.write(crop, crop.relative_to(workspace_dir).as_posix())
                archive.write(local_root / "vlm_yolo_sft.jsonl", "local_yolo_source/source_lineage.jsonl")
            zip_path = local_package
        else:
            corpus_sources_used.append("reviewed_detections")
            lin_file = workspace_dir / "site_sample_lineage.json"
            rag_file = workspace_dir / "rag_knowledge_base.json"
            if lin_file.is_file():
                rev_lin = json.loads(lin_file.read_text(encoding="utf-8"))
            elif rag_file.is_file():
                rev_lin = (json.loads(rag_file.read_text(encoding="utf-8")).get("exemplars") or [])
            else:
                rev_lin = []
            sp_file = workspace_dir / "site_split.json"
            sp_doc = json.loads(sp_file.read_text(encoding="utf-8")) if sp_file.is_file() else {
                "train_site_ids": [], "val_site_ids": [], "train_count": len(rev_lin), "eval_count": 0, "leakage_verified": True,
            }
            report_doc = _build_consolidated_corpus_report(
                lineage_records=rev_lin if isinstance(rev_lin, list) else [],
                site_split=sp_doc,
                positive_only=eff_positive_only,
                duplicates_removed=0,
                skip_counts={},
                sources_used=corpus_sources_used,
            )
            (workspace_dir / "consolidated_corpus_report.json").write_text(json.dumps(report_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        sft_jsonl = workspace_dir / "qwen2_5_vl_sharegpt_sft.jsonl"
        sample_count = 0
        if sft_jsonl.is_file():
            with sft_jsonl.open(encoding="utf-8") as source_lines:
                sample_count = sum(1 for ln in source_lines if ln.strip())

        adapter_dir = workspace_dir / "adapter_output"
        merged_dir = workspace_dir / "merged_model"
        site_split_file = workspace_dir / "site_split.json"
        site_split = json.loads(site_split_file.read_text(encoding="utf-8")) if site_split_file.is_file() else {}
        has_site_eval = int(site_split.get("eval_count", 0)) > 0
        eff_val = 0.0 if normalized_cfg.get("positive_only") else float(config.get("val_size", 0.10) or 0.0) if sample_count >= 10 else 0.0
        qbit_raw = str(config.get("quantization_bit") or "none").strip().lower()
        prec_raw = str(config.get("precision") or "bf16").strip().lower()
        if prec_raw == "bf16":
            try:
                import torch as _vlm_torch
                if _vlm_torch.cuda.is_available() and hasattr(_vlm_torch.cuda, "is_bf16_supported") and not _vlm_torch.cuda.is_bf16_supported():
                    prec_raw = "fp16"
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback path at line 636", exc_info=True)

        ft_type = str(config.get("finetuning_type") or "lora").strip().lower()
        train_yaml_dict: dict[str, Any] = {
            "model_name_or_path": base_model,
            "stage": "sft",
            "do_train": True,
            "finetuning_type": ft_type,
        }
        if ft_type == "lora":
            train_yaml_dict["lora_rank"] = int(config.get("lora_rank") or 16)
            train_yaml_dict["lora_alpha"] = int(config.get("lora_alpha") or 32)
            train_yaml_dict["lora_dropout"] = float(config.get("lora_dropout") if config.get("lora_dropout") is not None else 0.05)
            train_yaml_dict["lora_target"] = lora_target
        train_yaml_dict.update({
            "freeze_vision_tower": bool(config.get("freeze_vision_tower", True)),
            "freeze_multi_modal_projector": bool(config.get("freeze_multi_modal_projector", False)),
            "image_max_pixels": int(config.get("image_max_pixels") or 1048576),
            "trust_remote_code": True,
            "dataset_dir": workspace_dir.as_posix(),
            "dataset": "solarpv_thermal_vlm_sft",
            "template": template,
            "cutoff_len": int(config.get("cutoff_len") or 2048),
            "overwrite_cache": True,
            "dataloader_num_workers": 0 if os.name == "nt" else 2,
            "ddp_timeout": 180000000,
            "output_dir": adapter_dir.as_posix(),
            "logging_steps": 5,
            "save_steps": 50,
            "overwrite_output_dir": True,
            "per_device_train_batch_size": int(config.get("per_device_train_batch_size") or 1),
            "gradient_accumulation_steps": int(config.get("gradient_accumulation_steps") or 8),
            "learning_rate": float(config.get("learning_rate") or 1.0e-4),
            "num_train_epochs": float(config.get("num_train_epochs") or 3.0),
            "lr_scheduler_type": str(config.get("lr_scheduler_type") or "cosine"),
            "warmup_ratio": float(config.get("warmup_ratio") if config.get("warmup_ratio") is not None else 0.10),
            "weight_decay": float(config.get("weight_decay") if config.get("weight_decay") is not None else 0.01),
            "max_grad_norm": float(config.get("max_grad_norm") if config.get("max_grad_norm") is not None else 1.0),
            "flash_attn": str(config.get("flash_attn") or "auto").strip().lower(),
            "optim": str(config.get("optim") or ("paged_adamw_8bit" if (ft_type == "lora" and qbit_raw in {"4", "8"}) else "adamw_torch_fused")).strip(),
            "gradient_checkpointing": bool(config.get("gradient_checkpointing", True)),
            "bf16": prec_raw == "bf16",
            "fp16": prec_raw == "fp16",
        })
        if ft_type == "lora" and qbit_raw in {"4", "8"}:
            train_yaml_dict["quantization_bit"] = int(qbit_raw)
        if has_site_eval:
            train_yaml_dict.update(eval_dataset="solarpv_heldout_site_eval", eval_strategy="steps", eval_steps=50, per_device_eval_batch_size=1, load_best_model_at_end=True, metric_for_best_model="eval_loss", greater_is_better=False, save_total_limit=3)
        # A beginner quick run is a bounded experiment, not an automatic deployment.
        if config.get("quick_train"):
            train_yaml_dict.update(max_steps=50, save_steps=50)
            if has_site_eval:
                train_yaml_dict["eval_steps"] = 50
        if eff_val > 0.0:
            train_yaml_dict["val_size"] = round(eff_val, 3)
            train_yaml_dict["eval_strategy"] = "steps"
            train_yaml_dict["eval_steps"] = 50
            train_yaml_dict["per_device_eval_batch_size"] = 1

        rendered_train_yaml = _render_simple_yaml(train_yaml_dict)
        train_yaml_path = workspace_dir / "train_qwen25vl_lora.yaml"
        train_yaml_path.write_text(rendered_train_yaml, encoding="utf-8")
        (workspace_dir / "train_qwen3vl_lora.yaml").write_text(rendered_train_yaml, encoding="utf-8")

        merge_yaml_dict: dict[str, Any] = {
            "model_name_or_path": base_model,
            "adapter_name_or_path": adapter_dir.as_posix(),
            "template": template,
            "finetuning_type": "lora",
            "trust_remote_code": True,
            "export_dir": merged_dir.as_posix(),
            "export_size": 5,
            "export_device": "cpu",
            "export_legacy_format": False,
        }
        rendered_merge_yaml = _render_simple_yaml(merge_yaml_dict)
        merge_yaml_path = workspace_dir / "merge_qwen25vl_lora.yaml"
        merge_yaml_path.write_text(rendered_merge_yaml, encoding="utf-8")
        (workspace_dir / "merge_qwen3vl_lora.yaml").write_text(rendered_merge_yaml, encoding="utf-8")

        (workspace_dir / "vlm_studio_config.json").write_text(
            json.dumps({**normalized_cfg, "project_id": pid, "sample_count": sample_count, "heldout_eval_count": int(site_split.get("eval_count", 0)), "sft_zip_path": str(zip_path)}, indent=2) + "\n",
            encoding="utf-8",
        )
        return {
            "project_id": pid,
            "workspace_dir": str(workspace_dir),
            "sft_zip_path": str(zip_path),
            "train_yaml_path": str(train_yaml_path),
            "merge_yaml_path": str(merge_yaml_path),
            "modelfile_path": str(workspace_dir / "Modelfile.ollama"),
            "adapter_output_dir": str(adapter_dir),
            "merged_output_dir": str(merged_dir),
            "sample_count": sample_count,
            "heldout_eval_count": int(site_split.get("eval_count", 0)),
            "consolidated_report_path": str(workspace_dir / "consolidated_corpus_report.json"),
            "sources_consolidated": corpus_sources_used,
            "duplicates_removed": duplicates_removed,
            "template": template,
        }

    def _publish_vlm_training_child(self, job_id: str, proc: subprocess.Popen[str]) -> None:
        """Track the exact child identity for safe accelerator recovery."""
        from .store import process_identity_for_pid
        from .process_tree import terminate_process_tree
        with self._lock:
            self._proc = proc
            cancelled = self._cancel_requested
        try:
            self.store.update_job(job_id, phase="training", progress={
                "worker_type": "vlm_training_process", "supervisor_pid": os.getpid(),
                "supervisor_identity": process_identity_for_pid(os.getpid()),
                "worker_pid": proc.pid, "worker_identity": process_identity_for_pid(proc.pid),
            })
            if cancelled and proc.poll() is None:
                terminate_process_tree(proc.pid, grace_seconds=3.0)
        except Exception:
            if proc.poll() is None:
                terminate_process_tree(proc.pid, grace_seconds=3.0)
            raise

    def _prepare_interrupted_resume(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Resume only the recorded interrupted local workspace with a complete checkpoint."""
        with self._lock:
            state = dict(self._state)
        if state.get("kind") != "vlm_lora_sft" or state.get("status") not in {"interrupted", "cancelled", "failed", "detached"}:
            raise VLMTrainerError("No interrupted VLM LoRA run is available to resume.")
        prior = self.store.get_job_status(str(state.get("job_id") or ""))
        if not prior or prior.get("status") not in {"interrupted", "cancelled", "failed"}:
            raise VLMTrainerError("Previous VLM reservation is not terminal; stop the recorded worker safely first.")
        ws = Path(str(state.get("workspace_dir") or ""))
        if not ws.is_absolute() or not ws.is_dir() or is_link_or_reparse_point(ws):
            raise VLMTrainerError("Previous VLM workspace is unavailable.")
        if self.hosted_data_root is not None:
            reject_linked_path_components(self.hosted_data_root, ws, label="VLM resume workspace")
            ws = resolve_within_root(self.hosted_data_root, ws, label="VLM resume workspace", must_exist=True)
        config_path, adapter = ws / "vlm_studio_config.json", ws / "adapter_output"
        if is_link_or_reparse_point(config_path) or is_link_or_reparse_point(adapter) or not config_path.is_file():
            raise VLMTrainerError("Resume lineage/configuration cannot be verified.")
        config = json.loads(config_path.read_text(encoding="utf-8"))
        if str(config.get("project_id") or "") != str(prior.get("project_id") or ""):
            raise VLMTrainerError("Resume workspace project ownership does not match the previous job.")
        checkpoints = []
        for candidate in adapter.glob("checkpoint-*"):
            if candidate.is_dir() and not is_link_or_reparse_point(candidate) and candidate.name[11:].isdigit():
                required = [candidate / x for x in ("trainer_state.json", "optimizer.pt", "scheduler.pt")]
                if all(x.is_file() and not is_link_or_reparse_point(x) for x in required):
                    checkpoints.append((int(candidate.name[11:]),candidate))
        if not checkpoints:
            raise VLMTrainerError("No complete resumable checkpoint exists; previous weights are preserved.")
        checkpoint = max(checkpoints)[1]
        original_yaml = ws / "train_qwen25vl_lora.yaml"
        if not original_yaml.is_file() or is_link_or_reparse_point(original_yaml):
            raise VLMTrainerError("Original training configuration is missing.")
        from .core.filesystem import atomic_write_text
        resume_yaml = ws / "train_resume.yaml"
        text = original_yaml.read_text(encoding="utf-8").replace("overwrite_output_dir: true","overwrite_output_dir: false").replace("overwrite_output_dir: True","overwrite_output_dir: False")
        if "resume_from_checkpoint:" in text:
            raise VLMTrainerError("Original training configuration already contains a resume override.")
        atomic_write_text(resume_yaml, text + "\nresume_from_checkpoint: " + json.dumps(checkpoint.as_posix()) + "\n",mode=0o600)
        config["lora_backend"] = "llamafactory"
        return config, {"project_id": prior["project_id"], "workspace_dir":str(ws),"sft_zip_path":config.get("sft_zip_path"),
                         "train_yaml_path":str(resume_yaml),"merge_yaml_path":str(ws/"merge_qwen25vl_lora.yaml"),
                         "adapter_output_dir":str(adapter),"merged_output_dir":str(ws/"merged_model"),
                         "sample_count":int(config.get("sample_count",0)),"heldout_eval_count":int(config.get("heldout_eval_count",0)),
                         "template":config["template"]}

    def start_lora_training(self, config: dict[str, Any]) -> dict[str, Any]:
        """Stage workspace and launch `llamafactory-cli train` in a supervised background thread."""
        if self.hosted_mode and os.environ.get("SOLARPV_ALLOW_HOSTED_VLM_TRAINING") != "1":
            raise VLMTrainerError("Subprocess VLM LoRA training is disabled in multi-user hosted mode unless SOLARPV_ALLOW_HOSTED_VLM_TRAINING=1.")
        with self._lock:
            if self._state.get("status") in {"queued", "running"} or (self._proc is not None and self._proc.poll() is None):
                raise VLMTrainerError("A VLM training or Ollama build job is already running.")

        # PNP-02: Respect explicit Switchboard OFF state for vlm_lora_studio while preserving default behavior.
        try:
            from .connectors.registry import get_connector_registry_for_app_home
            _vlm_reg = get_connector_registry_for_app_home(self.app_home)
            if not _vlm_reg.is_enabled("vlm_lora_studio") and "vlm_lora_studio" in getattr(_vlm_reg, "_enabled_overrides", {}):
                raise VLMTrainerError("VLM LoRA Studio module is disabled in Settings -> Modules & Connectors.")
        except VLMTrainerError:
            raise
        except Exception:
            logging.getLogger(__name__).debug("ConnectorRegistry vlm_lora_studio check skipped", exc_info=True)
        resuming = bool(config.get("resume_previous"))
        if resuming:
            config, prepared = self._prepare_interrupted_resume()
        elif config.get("resume_from_checkpoint"):
            # A completed candidate continues in a separate workspace, preserving the champion.
            from .vlm_continuation import prepare_completed_continuation
            config, prepared = prepare_completed_continuation(self, config)
        else:
            config = {**config, "positive_only": bool(config.get("positive_only", True))}
            prepared = self.prepare_workspace(config)
        if int(prepared["sample_count"]) < 1:
            raise VLMTrainerError(
                "0 eligible training samples were found. "
                "Provide a local annotated YOLO dataset or approve positive detections first."
            )

        ws_dir_check = Path(prepared["workspace_dir"])
        backend = str(config.get("lora_backend") or "auto")
        if prepared.get("heldout_eval_count") and backend == "auto":
            backend = "llamafactory"
        lora_res = resolve_lora_trainer_command(ws_dir_check, preferred_backend=backend, app_home=self.app_home)
        if resuming and lora_res["engine"] not in {"llamafactory-cli", "python -m llamafactory.cli"}:
            raise VLMTrainerError("Resuming a checkpoint requires the original LLaMA-Factory backend.")
        if prepared.get("heldout_eval_count") and lora_res["engine"] == "unsloth-fastvision":
            raise VLMTrainerError("Held-out site evaluation requires LLaMA-Factory; use that backend to avoid silently skipping evaluation.")
        if lora_res["engine"] == "unsloth-fastvision" and (
            str(config.get("quantization_bit") or "none").strip() == "8"
            or str(config.get("finetuning_type") or "lora").strip() != "lora"
            or str(config.get("lora_target") or "all").strip() != "all"
            or bool(config.get("freeze_multi_modal_projector", False))
        ):
            raise VLMTrainerError("Selected training options require LLaMA-Factory; Unsloth cannot silently substitute them.")
        has_qwen_utils = (
            lora_res["engine"] == "unsloth-fastvision"
            or _vlm_env_has_package("qwen_vl_utils", app_home=self.app_home, python_exe=lora_res.get("python_path"))
        )
        if not lora_res["available"] or not has_qwen_utils:
            missing_parts = []
            if not lora_res["available"]:
                missing_parts.append("llamafactory / unsloth")
            if not has_qwen_utils:
                missing_parts.append("qwen-vl-utils")
            raise VLMTrainerError(
                f"Prepared VLM SFT workspace ({prepared['sample_count']} sample(s)) at {prepared['workspace_dir']}, "
                f"but {', '.join(missing_parts)} is not installed in the VLM environment. "
                f"Click 'Install LoRA Engine (1-Click)' in Train VLM or run Install_VLM_LoRA_Components.bat."
            )

        eff_runtime_tpl = _resolve_supported_llamafactory_template(
            str(prepared["template"]), app_home=self.app_home, python_exe=lora_res.get("python_path")
        )
        if eff_runtime_tpl != prepared["template"] and lora_res["engine"] != "unsloth-fastvision":
            if resuming:
                raise VLMTrainerError("The original checkpoint template is not supported by the installed backend.")
            for yf_p in (Path(prepared["train_yaml_path"]), Path(prepared["merge_yaml_path"]), ws_dir_check / "train_qwen3vl_lora.yaml", ws_dir_check / "merge_qwen3vl_lora.yaml"):
                if yf_p.is_file():
                    yf_p.write_text(
                        yf_p.read_text(encoding="utf-8").replace(f'template: "{prepared["template"]}"', f'template: "{eff_runtime_tpl}"'),
                        encoding="utf-8",
                    )
            prepared["template"] = eff_runtime_tpl

        job_id = f"vlm-lora-{uuid.uuid4().hex[:10]}"
        ws_dir = Path(prepared["workspace_dir"])
        log_file = ws_dir / "vlm_training.log"
        auto_merge = bool(config.get("auto_merge_lora", True)) and str(config.get("finetuning_type") or "lora") == "lora"

        with self._lock:
            if self._state.get("status") in {"queued", "running"} or (self._proc is not None and self._proc.poll() is None):
                raise VLMTrainerError("A VLM job is already running.")
            # Atomic SQLite admission is authoritative across API and worker processes.
            try:
                with self._accelerator_guard():
                    admission = self.store.reserve_vlm_accelerator(job_id, str(prepared["project_id"]), queue_if_busy=True)
            except Exception as exc:
                raise VLMTrainerError(str(exc)) from exc
            self._cancel_requested = False
            self._logs.clear()
            self._state = {
                "job_id": job_id,
                "kind": "vlm_lora_sft",
                "status": admission,
                "message": "Waiting for the shared accelerator." if admission == "queued" else f"Running {lora_res['engine']} ({prepared['template']}) on {prepared['sample_count']} reviewed crop(s)…",
                "workspace_dir": prepared["workspace_dir"],
                "adapter_output_dir": prepared["adapter_output_dir"],
                "merged_output_dir": prepared["merged_output_dir"] if auto_merge else None,
                "sft_zip_path": prepared["sft_zip_path"],
                "sample_count": prepared["sample_count"],
                "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds") if admission == "running" else None,
                "finished_at": None,
                "return_code": None,
                "ollama_model_name": None,
            }

        def _runner() -> None:
            is_direct_py = lora_res["engine"] in {"peft-transformers-builtin", "unsloth-fastvision"}
            cmd_train = ([*lora_res["cmd_prefix"]] if is_direct_py else [*lora_res["cmd_prefix"], "train", str(prepared["train_yaml_path"])])
            rc = -1
            try:
                # A queued VLM request owns no GPU until SQLite grants the FIFO claim.
                while admission == "queued":
                    with self._lock:
                        if self._cancel_requested:
                            self._state.update(status="cancelled", message="VLM training cancelled before dispatch.")
                            return
                    persisted = self.store.get_job_status(job_id)
                    if not persisted or persisted.get("status") != "queued":
                        raise VLMTrainerError("VLM queued reservation is no longer active.")
                    with self._accelerator_guard():
                        claimed = self.store.claim_vlm_accelerator(job_id)
                    if claimed:
                        with self._lock:
                            self._state.update(status="running", message="VLM acquired the shared accelerator.",
                                               started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
                        self._persist_state()
                        break
                    time.sleep(0.5)
                with self._lock:
                    if self._cancel_requested:
                        self._state.update(status="cancelled", message="VLM training cancelled before launch.")
                        return
                # Never evict an active inference job's raster cache while waiting.
                try:
                    from .inference import clear_cached_in_memory_orthomosaic
                    clear_cached_in_memory_orthomosaic()
                except Exception:
                    logging.getLogger(__name__).debug("VLM cache eviction skipped", exc_info=True)
                self._append_log(f"$ {' '.join(cmd_train)}", log_file)
                if self._cancel_requested:
                    raise VLMTrainerError("Cancelled before subprocess launch.")
                child_env = {**os.environ, "DISABLE_VERSION_CHECK": "1", "PYTHONIOENCODING": "utf-8"}
                win_flags = (
                    int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) | int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
                    if os.name == "nt" else 0
                )
                proc = subprocess.Popen(
                    cmd_train,
                    cwd=str(ws_dir),
                    env=child_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=win_flags,
                    start_new_session=(os.name != "nt"),
                )
                self._publish_vlm_training_child(job_id, proc)
                if proc.stdout is not None:
                    try:
                        for line in proc.stdout:
                            self._append_log(line, log_file)
                    finally:
                        proc.stdout.close()
                rc = proc.wait()

                if rc == 0 and auto_merge and not self._cancel_requested and not is_direct_py:
                    cmd_merge = [*lora_res["cmd_prefix"], "export", str(prepared["merge_yaml_path"])]
                    with self._lock:
                        self._state["message"] = "LoRA SFT finished; merging LoRA adapter into standalone checkpoint…"
                    self._append_log(f"$ {' '.join(cmd_merge)}", log_file)
                    m_proc = subprocess.Popen(
                        cmd_merge,
                        cwd=str(ws_dir),
                        env=child_env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        creationflags=win_flags,
                        start_new_session=(os.name != "nt"),
                    )
                    self._publish_vlm_training_child(job_id, m_proc)
                    if m_proc.stdout is not None:
                        try:
                            for line in m_proc.stdout:
                                self._append_log(line, log_file)
                        finally:
                            m_proc.stdout.close()
                    rc = m_proc.wait()

                if rc == 0 and not self._cancel_requested:
                    adapter_dir = Path(prepared["adapter_output_dir"])
                    weight_files = [p for p in adapter_dir.glob("*") if p.is_file() and
                                    (p.name.startswith("adapter_model.") or p.name.endswith((".safetensors", ".bin")))]
                    if not weight_files:
                        raise VLMTrainerError("Training exited successfully but produced no model weights.")
                    merged_dir = Path(prepared["merged_output_dir"])
                    merged_ready = bool(auto_merge and merged_dir.is_dir() and (merged_dir / "config.json").is_file()
                                        and any(merged_dir.glob("*.safetensors")))
                    if auto_merge and not is_direct_py and not merged_ready:
                        raise VLMTrainerError("LoRA merge returned successfully but standalone model weights/config are missing.")
                    from .core.filesystem import atomic_write_json
                    from .core.hashing import sha256_file
                    adapter_hashes = {p.name: sha256_file(p) for p in sorted(weight_files)}
                    merged_hashes = (
                        {p.name: sha256_file(p) for p in sorted(merged_dir.glob("*.safetensors")) if p.is_file()}
                        if merged_ready else {}
                    )
                    cand_manifest = {
                        "job_id": job_id,
                        "backend": lora_res["engine"],
                        "template": prepared["template"],
                        "deployment_kind": "fine_tuned_weights",
                        "is_fine_tuned_weights": True,
                        "workspace_dir": str(ws_dir),
                        "adapter_output_dir": str(adapter_dir),
                        "adapter_weight_files": [p.name for p in sorted(weight_files)],
                        "adapter_sha256": adapter_hashes,
                        "merged_output_dir": str(merged_dir) if merged_ready else None,
                        "merged_sha256": merged_hashes,
                        "heldout_eval_count": int(prepared.get("heldout_eval_count", 0)),
                        "deployment_status": "candidate_not_promoted",
                        "evaluation_required": True,
                        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    }
                    atomic_write_json(ws_dir / "training_artifact_manifest.json", cand_manifest, mode=0o600)
                    self._record_candidate_in_vlm_registry(cand_manifest)
                with self._lock:
                    self._proc = None
                    self._state["return_code"] = rc
                    self._state["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    if self._cancel_requested:
                        self._state["status"] = "cancelled"
                        self._state["message"] = "VLM LoRA training cancelled by user."
                    elif rc == 0:
                        self._state["status"] = "completed"
                        self._state["message"] = (
                            f"VLM LoRA fine-tuning completed! Adapter saved to {prepared['adapter_output_dir']}"
                            + (f" and merged checkpoint saved to {prepared['merged_output_dir']}." if merged_ready else ".")
                        )
                    else:
                        self._state["status"] = "failed"
                        self._state["message"] = f"llamafactory-cli exited with code {rc}. Inspect console log below."
            except Exception as exc:
                # Do not release the GPU reservation while an unhandled child still runs.
                from .process_tree import terminate_process_tree
                with self._lock:
                    child = self._proc
                if child is not None and child.poll() is None:
                    try:
                        terminate_process_tree(child.pid, grace_seconds=3.0)
                    except Exception:
                        logging.getLogger(__name__).exception("VLM child termination failed")
                    child.wait()
                try:
                    self._append_log(f"ERROR: {exc}", log_file)
                except OSError:
                    logging.getLogger(__name__).exception("Could not write VLM failure log")
                with self._lock:
                    self._proc = None
                    self._state["status"] = "cancelled" if self._cancel_requested else "failed"
                    self._state["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    self._state["message"] = f"VLM LoRA execution failed: {exc}"
            finally:
                with self._lock:
                    terminal = str(self._state["status"])
                    message = str(self._state["message"])
                self.store.update_job(job_id, status=terminal, phase=terminal, message=message)
                self._persist_state()

        try:
            self._persist_state()
            threading.Thread(target=_runner, name=f"solarpv-{job_id}", daemon=True).start()
        except Exception as exc:
            self.store.update_job(job_id, status="failed", phase="failed", message=str(exc))
            with self._lock:
                self._state["status"] = "failed"
            raise
        return self.get_status(project_id=prepared["project_id"])

    def build_ollama_domain_model(self, request_cfg: dict[str, Any]) -> dict[str, Any]:
        """Build a local Ollama SolarPV domain-auditor model (`ollama create`) from reviewed exemplars & IEC/Site RAG rules."""
        if self.hosted_mode and os.environ.get("SOLARPV_ALLOW_HOSTED_VLM_TRAINING") != "1":
            raise VLMTrainerError("Local Ollama model creation is disabled in multi-user hosted mode unless SOLARPV_ALLOW_HOSTED_VLM_TRAINING=1.")
        try:
            from .connectors.registry import get_connector_registry_for_app_home
            _vlm_reg_ol = get_connector_registry_for_app_home(self.app_home)
            if not _vlm_reg_ol.is_enabled("vlm_lora_studio") and "vlm_lora_studio" in getattr(_vlm_reg_ol, "_enabled_overrides", {}):
                raise VLMTrainerError("VLM LoRA Studio module is disabled in Settings -> Modules & Connectors.")
        except VLMTrainerError:
            raise
        except Exception:
            logging.getLogger(__name__).debug("ConnectorRegistry vlm_lora_studio check skipped in build_ollama_domain_model", exc_info=True)
        with self._lock:
            if self._state.get("status") in {"queued", "running"} or (self._proc is not None and self._proc.poll() is None):
                raise VLMTrainerError("A VLM training or Ollama build job is already running.")

        base_tag = str(request_cfg.get("ollama_base_model") or "qwen3-vl:8b-instruct").strip()
        target_name = str(request_cfg.get("ollama_model_name") or "solarpv-vlm").strip()
        if not _SAFE_OLLAMA_NAME.fullmatch(base_tag):
            raise VLMTrainerError(f"Invalid Ollama base model tag: {base_tag!r}")
        if not _SAFE_OLLAMA_NAME.fullmatch(target_name):
            raise VLMTrainerError(f"Invalid target Ollama model name: {target_name!r}")
        temp_val = float(request_cfg.get("ollama_temperature") if request_cfg.get("ollama_temperature") is not None else 0.10)
        ctx_val = int(request_cfg.get("ollama_num_ctx") or 8192)
        auto_activate = bool(request_cfg.get("auto_activate_in_settings", True))

        proj = self.store.ensure_default_project() or {}
        pid = str(request_cfg.get("project_id") or proj.get("id") or "default")
        scope_jid = str(request_cfg.get("scope_job_id") or "").strip() or None
        rag_rules = HybridRAGStore(self.app_home).list_rules(pid)

        exemplar_bullets: list[str] = []
        raw_jobs = [self.store.get_job(scope_jid)] if scope_jid else [
            self.store.get_job(jm["id"])
            for jm in (self.store.list_jobs(pid, limit=25) if hasattr(self.store, "list_jobs") else self.store.list_project_records(pid, "jobs")[:25])
            if isinstance(jm, dict) and jm.get("kind") == "inference" and jm.get("status") == "completed"
        ]
        for jr in raw_jobs:
            if not jr or not jr.get("run_id"):
                continue
            m_tech = str((jr.get("request") or {}).get("module_type") or (jr.get("result") or {}).get("module_type") or "other")
            for row in self.store.list_detections(str(jr["run_id"]), limit=400, include_retired=False, include_excluded=True):
                st = str(row.get("review_status") or "")
                is_fp = bool(row.get("excluded")) or st == "rejected"
                if st != "confirmed" and not is_fp:
                    continue
                dt_v = row.get("delta_t_c")
                dt_txt = f", Delta_T={float(dt_v):.1f}C" if dt_v is not None else ""
                note_txt = str(row.get("notes") or "").strip()[:140]
                cls_disp = str(row.get("class_display_name") or row.get("class_name") or "Hotspot")
                verdict_lbl = "REJECT_FALSE_POSITIVE" if is_fp else f"CONFIRM ({cls_disp})"
                exemplar_bullets.append(
                    f"- [{verdict_lbl}] tech={m_tech}{dt_txt}, views={int(row.get('consensus_frame_count') or 1)}"
                    + (f" — {note_txt}" if note_txt else "")
                )
                if len(exemplar_bullets) >= 12:
                    break
            if len(exemplar_bullets) >= 12:
                break

        ws_dir = (self.app_home / "models" / "vlm_lora" / f"ollama_{target_name.replace(':', '_')}").resolve(strict=False)
        ws_dir.mkdir(parents=True, exist_ok=True)
        tq = chr(34) * 3
        sq = chr(39) * 3
        rules_block = "\n".join(
            f"- [{r.get('standard', 'Site SOP')}] {r.get('title', '')}: {r.get('guidance', '')}"
            for r in rag_rules[:20]
        ).replace(tq, sq)
        ex_block = ("\nReviewed Site Decision Exemplars:\n" + "\n".join(exemplar_bullets).replace(tq, sq)) if exemplar_bullets else ""
        modelfile_path = ws_dir / "Modelfile.ollama"
        modelfile_path.write_text(
            f"FROM {base_tag}\n"
            f"PARAMETER temperature {temp_val:.2f}\n"
            f"PARAMETER num_ctx {ctx_val}\n"
            f"SYSTEM {tq}You are the dedicated SolarPV Vision-Language Model (VLM) Detection Auditor. "
            "Inspect 20%-padded solar PV thermal crops (including 3-panel [ORTHO CROP | RAW VIEW #1 | RAW VIEW #2] strips) "
            "alongside calibrated Celsius T_max and Delta_T telemetry.\n"
            "Apply these Site SOP RAG rules:\n"
            f"{rules_block}"
            f"{ex_block}\n"
            f"Reject single-view specular sun glare when other covering raw views show cool uniform glass, preserve detailed technology-appropriate 41-class defect taxonomy (crystalline_silicon vs thin_film vs mixed/unknown) without collapsing child classes into coarse YOLO buckets, and emit uncertain whenever visual or radiometric evidence is ambiguous.{tq}\n",
            encoding="utf-8",
        )

        ollama_bin = shutil.which("ollama")
        if not ollama_bin:
            raise VLMTrainerError(
                f"Wrote Modelfile.ollama to {modelfile_path}, but the `ollama` CLI was not found on PATH. "
                f"Install Ollama and run: ollama create {target_name} -f \"{modelfile_path}\""
            )

        log_file = ws_dir / "ollama_build.log"
        cmd = [str(ollama_bin), "create", target_name, "-f", str(modelfile_path)]
        with self._lock:
            self._logs.clear()
            self._state.update({
                "job_id": f"ollama-{uuid.uuid4().hex[:8]}",
                "kind": "ollama_build",
                "status": "running",
                "message": f"Building local Ollama model '{target_name}' from '{base_tag}'…",
                "workspace_dir": str(ws_dir),
                "ollama_model_name": target_name,
                "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "finished_at": None,
            })
        self._append_log(f"$ {' '.join(cmd)}", log_file)
        res = subprocess.run(cmd, cwd=str(ws_dir), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        for out_line in (res.stdout or "").splitlines() + (res.stderr or "").splitlines():
            self._append_log(out_line, log_file)
        if res.returncode != 0:
            with self._lock:
                self._state.update({
                    "status": "failed",
                    "return_code": res.returncode,
                    "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "message": f"`ollama create {target_name}` failed (exit {res.returncode}). Ensure Ollama is running and `{base_tag}` is pulled (`ollama pull {base_tag}`).",
                })
            self._persist_state()
            raise VLMTrainerError(self._state["message"])

        activated = False
        if auto_activate and self.settings_store is not None:
            try:
                cur_vlm = (self.settings_store.get().get("VLM") or {}) if hasattr(self.settings_store, "get") else {}
                base_url = str(cur_vlm.get("BaseUrl") or "http://127.0.0.1:11434/v1").strip() or "http://127.0.0.1:11434/v1"
                self.settings_store.update({"VLM": {**cur_vlm, "Provider": "local", "Model": target_name, "BaseUrl": base_url}})
                activated = True
            except Exception:
                activated = False

        with self._lock:
            self._state.update({
                "status": "completed",
                "return_code": 0,
                "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "message": (
                    f"Built local Ollama model '{target_name}' ({len(rag_rules)} RAG rules, {len(exemplar_bullets)} site exemplars)"
                    + (" and activated it in Settings → VLM!" if activated else ".")
                ),
            })
        from .core.filesystem import atomic_write_json
        atomic_write_json(
            ws_dir / "ollama_prompt_wrapper_manifest.json",
            {
                "deployment_kind": "prompt_only_domain_wrapper",
                "is_fine_tuned_weights": False,
                "ollama_base_model": base_tag,
                "ollama_model_name": target_name,
                "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            },
            mode=0o600,
        )
        self._persist_state()
        return {
            **self.get_status(project_id=pid),
            "modelfile_path": str(modelfile_path),
            "activated_in_settings": activated,
            "deployment_kind": "prompt_only_domain_wrapper",
            "is_fine_tuned_weights": False,
        }


    def install_lora_dependencies(self) -> dict[str, Any]:
        """Install `llamafactory`, `qwen-vl-utils`, `peft`, and `accelerate` into the active Python environment."""
        if self.hosted_mode:
            raise VLMTrainerError("In-app package installation is disabled in multi-user hosted mode.")
        with self._lock:
            if self._state.get("status") in {"queued", "running"} or (self._proc is not None and self._proc.poll() is None):
                raise VLMTrainerError("Another VLM job or installation is already running.")
            self._cancel_requested = False
            self._logs.clear()
            job_id = f"vlm-deps-{uuid.uuid4().hex[:8]}"
            self._state.update({
                "job_id": job_id,
                "kind": "install_vlm_deps",
                "status": "running",
                "message": "Installing VLM LoRA engine (llamafactory, qwen-vl-utils, peft, accelerate) into active Python environment…",
                "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "finished_at": None,
                "return_code": None,
            })
        log_dir = self.app_home / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "vlm_lora_dependencies_install.log"
        pip_cache = self.app_home / "cache" / "pip"
        pip_cache.mkdir(parents=True, exist_ok=True)

        def _install_runner() -> None:
            from .bundle_paths import bundle_root
            vlm_venv = self.app_home / "venv_vlm_lora"
            vlm_py = vlm_venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            win_flags = (
                int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) | int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
                if os.name == "nt" else 0
            )
            try:
                if not vlm_py.is_file():
                    mk_cmd = [sys.executable, "-m", "venv", str(vlm_venv)]
                    self._append_log(f"$ {' '.join(mk_cmd)}", log_file)
                    subprocess.run(mk_cmd, check=True, capture_output=True, text=True, timeout=120, creationflags=win_flags)
                torch_installer = bundle_root() / "install_torch.py"
                if torch_installer.is_file() and shutil.which("nvidia-smi"):
                    t_cmd = [str(vlm_py), str(torch_installer), "--log", str(log_file)]
                    self._append_log(f"$ {' '.join(t_cmd)}", log_file)
                    t_proc = subprocess.Popen(
                        t_cmd,
                        env={**os.environ, "PIP_CACHE_DIR": str(pip_cache)},
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf-8", errors="replace", creationflags=win_flags,
                    )
                    with self._lock:
                        self._proc = t_proc
                    if t_proc.stdout is not None:
                        try:
                            for line in t_proc.stdout:
                                self._append_log(line, log_file)
                        finally:
                            t_proc.stdout.close()
                    torch_rc = t_proc.wait()
                    if torch_rc != 0 or self._cancel_requested:
                        with self._lock:
                            self._proc = None
                            self._state["return_code"] = torch_rc
                            self._state["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                            if self._cancel_requested:
                                self._state["status"] = "cancelled"
                                self._state["message"] = "LoRA dependency installation cancelled during PyTorch stage."
                            else:
                                self._state["status"] = "failed"
                                self._state["message"] = f"PyTorch installer failed with exit code {torch_rc}. Inspect console log for details."
                        return
                cmd = [
                    str(vlm_py), "-m", "pip", "install", "--upgrade",
                    "--cache-dir", str(pip_cache),
                    "llamafactory", "qwen-vl-utils>=0.0.14", "peft", "accelerate",
                ]
                self._append_log(f"$ {' '.join(cmd)}", log_file)
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=win_flags,
                )
                with self._lock:
                    self._proc = proc
                if proc.stdout is not None:
                    try:
                        for line in proc.stdout:
                            self._append_log(line, log_file)
                    finally:
                        proc.stdout.close()
                rc = proc.wait()
                if rc == 0 and not self._cancel_requested:
                    bnb_cmd = [str(vlm_py), "-m", "pip", "install", "--upgrade", "--cache-dir", str(pip_cache), "bitsandbytes"]
                    self._append_log(f"$ {' '.join(bnb_cmd)} (optional 4/8-bit QLoRA)", log_file)
                    subprocess.run(bnb_cmd, capture_output=True, text=True, timeout=300, check=False, creationflags=win_flags)
                det = resolve_lora_trainer_command(app_home=self.app_home)
                with self._lock:
                    self._proc = None
                    self._state["return_code"] = rc
                    self._state["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    if self._cancel_requested:
                        self._state["status"] = "cancelled"
                        self._state["message"] = "LoRA dependency installation cancelled by user."
                    elif rc == 0 and det["available"]:
                        self._state["status"] = "completed"
                        self._state["message"] = f"LoRA CLI Ready ({det['engine']}) in isolated venv_vlm_lora!"
                    else:
                        self._state["status"] = "failed"
                        self._state["message"] = f"pip exited with code {rc}. Inspect console log for details."
            except Exception as exc:
                self._append_log(f"ERROR: {exc}", log_file)
                with self._lock:
                    self._proc = None
                    self._state["status"] = "failed"
                    self._state["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    self._state["message"] = f"LoRA dependency installation failed: {exc}"
            finally:
                self._persist_state()

        self._persist_state()
        threading.Thread(target=_install_runner, name="solarpv-vlm-deps", daemon=True).start()
        return self.get_status()


    def _load_vlm_registry_locked(self) -> dict[str, Any]:
        if is_regular_nonsymlink_file(self._registry_file):
            try:
                doc = json.loads(self._registry_file.read_text(encoding="utf-8"))
                if isinstance(doc, dict):
                    return {
                        "schema_version": "1.0.0",
                        "registry_scope": "vlm_only_independent_of_yolo",
                        "current_model": doc.get("current_model"),
                        "previous_model": doc.get("previous_model"),
                        "rolled_back_model": doc.get("rolled_back_model"),
                        "candidates": list(doc.get("candidates") or []),
                        "updated_utc": doc.get("updated_utc"),
                    }
            except (OSError, ValueError):
                logging.getLogger(__name__).debug("Corrupt VLM model registry ignored", exc_info=True)
        return {
            "schema_version": "1.0.0",
            "registry_scope": "vlm_only_independent_of_yolo",
            "current_model": None,
            "previous_model": None,
            "rolled_back_model": None,
            "candidates": [],
            "updated_utc": None,
        }

    def _save_vlm_registry_locked(self, doc: dict[str, Any]) -> None:
        from .core.filesystem import atomic_write_json
        doc["updated_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        atomic_write_json(self._registry_file, doc, indent=2, ensure_ascii=False, mode=0o600)

    def _record_candidate_in_vlm_registry(self, cand_manifest: dict[str, Any]) -> None:
        with self._lock:
            reg = self._load_vlm_registry_locked()
            cands = [c for c in reg["candidates"] if isinstance(c, dict) and c.get("workspace_dir") != cand_manifest.get("workspace_dir")]
            cands.insert(0, dict(cand_manifest))
            reg["candidates"] = cands[:25]
            self._save_vlm_registry_locked(reg)

    def get_deployment_registry(self) -> dict[str, Any]:
        """Return independent VLM model deployment state, active lineage, and rollback availability."""
        with self._lock:
            reg = self._load_vlm_registry_locked()
        active_vlm_cfg = {}
        if self.settings_store is not None and hasattr(self.settings_store, "get"):
            try:
                v_sec = (self.settings_store.get() or {}).get("VLM") or {}
                active_vlm_cfg = {
                    "Provider": v_sec.get("Provider"),
                    "Model": v_sec.get("Model"),
                    "BaseUrl": v_sec.get("BaseUrl"),
                    "BackendMode": v_sec.get("BackendMode"),
                }
            except Exception:
                active_vlm_cfg = {}
        from .model_selection import choose_best_vlm_candidate
        best_candidate = choose_best_vlm_candidate(reg)
        return {
            **reg,
            "recommended_candidate": best_candidate,
            "rollback_available": isinstance(reg.get("previous_model"), dict),
            "active_vlm_settings": active_vlm_cfg,
            "managed_runtime": __import__("thermoai.vlm_managed_runtime", fromlist=["runtime_status"]).runtime_status(),
        }

    def _resolve_target_vlm_workspace(self, workspace_ref: str | None = None) -> Path:
        vlm_root = (self.app_home / "models" / "vlm_lora").resolve(strict=False)
        ref = str(workspace_ref or "").strip()
        ws_dir: Path | None = None
        if ref:
            cand = Path(ref).expanduser()
            if not cand.is_absolute() and Path(ref).name == ref:
                ws_dir = resolve_within_root(vlm_root, ref, label="VLM workspace", must_exist=True)
            else:
                if self.hosted_data_root is not None:
                    reject_linked_path_components(self.hosted_data_root, cand, label="VLM workspace")
                    ws_dir = resolve_within_root(self.hosted_data_root, cand, label="VLM workspace", must_exist=True)
                else:
                    if is_link_or_reparse_point(cand) or not cand.is_dir():
                        raise VLMTrainerError(f"VLM workspace directory not found: {ref}")
                    ws_dir = cand.resolve(strict=True)
        else:
            with self._lock:
                cur_ws = str(self._state.get("workspace_dir") or "").strip()
            if cur_ws and Path(cur_ws).is_dir() and not is_link_or_reparse_point(Path(cur_ws)):
                ws_dir = Path(cur_ws).resolve(strict=True)
            elif vlm_root.is_dir():
                dirs = sorted(
                    (d for d in vlm_root.iterdir() if d.is_dir() and not is_link_or_reparse_point(d) and not d.name.startswith("ollama_")),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if dirs:
                    ws_dir = dirs[0]
        if ws_dir is None or not ws_dir.is_dir() or is_link_or_reparse_point(ws_dir):
            raise VLMTrainerError("No VLM fine-tuning workspace found. Stage or run VLM LoRA training first.")
        return ws_dir

    @staticmethod
    def _parse_predicted_class_name(raw_content: str, *, strict: bool = False) -> str:
        from .config import DEFAULT_CLASSES_PATH, load_class_map
        cmap = load_class_map(DEFAULT_CLASSES_PATH)
        by_idx = {int(k): str(v.get("name") or "") for k, v in cmap.model_by_index.items()}
        canonical = {nm.casefold(): nm for nm in by_idx.values() if nm}
        txt = str(raw_content or "").strip()
        if not txt:
            return "unknown"
        m_json = re.search(r"\{.*\}", txt, flags=re.S)
        if m_json:
            try:
                obj = json.loads(m_json.group(0))
                if isinstance(obj, dict):
                    verdict = str(obj.get("verdict") or obj.get("decision") or "").casefold()
                    if "reject" in verdict or "false_positive" in verdict:
                        return "background"
                    for k in ("class_name", "suggested_class", "predicted_class", "source_class"):
                        val = str(obj.get(k) or "").strip().casefold()
                        if val in {"background", "clean", "none"}:
                            return "background"
                        if val in canonical:
                            return canonical[val]
                    if type(obj.get("class_index")) is int and int(obj["class_index"]) in by_idx:
                        return by_idx[int(obj["class_index"])]
            except ValueError:
                logging.getLogger(__name__).debug("Invalid VLM prediction JSON.")
        if strict:
            return canonical.get(txt.casefold(), "background" if txt.casefold() in {"background", "none", "clean"} else "unknown")
        low = txt.casefold()
        for c_low, c_exact in sorted(canonical.items(), key=lambda kv: -len(kv[0])):
            if c_low in low:
                return c_exact
        return "unknown"

    def evaluate_known_site_temporal_memory(self, request_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        """Evaluate repeated-scan sites temporally (earlier scan(s) -> site memory bank, later scan -> evaluation) separately from unseen-site metrics."""
        from .core.filesystem import atomic_write_json

        cfg = dict(request_cfg or {})
        ws_dir = self._resolve_target_vlm_workspace(cfg.get("workspace_dir") or cfg.get("workspace_name"))
        lineage_p = (ws_dir / "site_inspection_lineage.json") if is_regular_nonsymlink_file(ws_dir / "site_inspection_lineage.json") else (ws_dir / "site_sample_lineage.json")
        if not is_regular_nonsymlink_file(lineage_p):
            raise VLMTrainerError(f"Workspace '{ws_dir.name}' has no site_sample_lineage.json for temporal evaluation.")
        lineage = [r for r in json.loads(lineage_p.read_text(encoding="utf-8")) if isinstance(r, dict) and r.get("site_id") and r.get("scan_id")]
        by_site_scans: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for rec in lineage:
            by_site_scans.setdefault(str(rec["site_id"]), {}).setdefault(str(rec["scan_id"]), []).append(rec)

        multi_scan_sites = {sid: scans for sid, scans in by_site_scans.items() if len(scans) >= 2}
        if not multi_scan_sites:
            return {
                "schema_version": "1.0.0",
                "evaluation_scope": "known_site_temporal_memory_separate_from_unseen_sites",
                "applicable": False,
                "multi_scan_site_count": 0,
                "reason": "No site in the workspace has >=2 distinct scans.",
            }

        pred_map = {
            str(r.get("sample_id") or r.get("id")): str(r.get("class_name") or r.get("label") or "").strip().casefold()
            for r in (cfg.get("predictions") or [])
            if isinstance(r, dict) and (r.get("sample_id") or r.get("id"))
        }
        site_reports: dict[str, dict[str, Any]] = {}
        later_total = 0
        later_with_prior_class_ref = 0
        later_correct = 0

        for sid, scans_map in sorted(multi_scan_sites.items()):
            ordered_scans = sorted(
                scans_map.items(),
                key=lambda kv: (str(kv[1][0].get("scan_date") or "0000-00-00"), kv[0]),
            )
            prior_records = [r for _, recs in ordered_scans[:-1] for r in recs]
            later_scan_id, later_records = ordered_scans[-1]
            prior_classes = {str(r.get("class_name") or "").strip().casefold() for r in prior_records if r.get("class_name")}
            s_cov = 0
            s_hit = 0
            for lr in later_records:
                later_total += 1
                gt_c = str(lr.get("class_name") or "").strip().casefold()
                if gt_c in prior_classes:
                    s_cov += 1
                    later_with_prior_class_ref += 1
                if pred_map:
                    if pred_map.get(str(lr.get("sample_id")), "") == gt_c:
                        s_hit += 1
                        later_correct += 1
            site_reports[sid] = {
                "prior_scan_ids": [k for k, _ in ordered_scans[:-1]],
                "evaluated_later_scan_id": later_scan_id,
                "prior_reference_count": len(prior_records),
                "later_scan_sample_count": len(later_records),
                "prior_same_class_reference_coverage": round(s_cov / max(1, len(later_records)), 5),
                "later_scan_accuracy": round(s_hit / max(1, len(later_records)), 5) if pred_map else None,
            }

        report = {
            "schema_version": "1.0.0",
            "evaluated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "evaluation_scope": "known_site_temporal_memory_separate_from_unseen_sites",
            "applicable": True,
            "multi_scan_site_count": len(multi_scan_sites),
            "later_scan_evaluated_samples": later_total,
            "prior_same_class_reference_coverage": round(later_with_prior_class_ref / max(1, later_total), 5),
            "later_scan_classification_accuracy": round(later_correct / max(1, later_total), 5) if pred_map else None,
            "sites": site_reports,
        }
        atomic_write_json(ws_dir / "known_site_temporal_eval.json", report, indent=2, ensure_ascii=False, mode=0o600)
        return report

    @staticmethod
    def _evaluation_fingerprint(ws_dir: Path) -> dict[str, str]:
        """Hash the exact held-out data metadata, images and candidate files; reject linked files."""
        from .core.hashing import sha256_file
        paths = [ws_dir / name for name in ("heldout_site_eval.jsonl", "site_sample_lineage.json", "site_split.json")]
        if not all(is_regular_nonsymlink_file(p) for p in paths):
            raise VLMTrainerError("Complete held-out site metadata is required.")
        merged, adapter = ws_dir / "merged_model", ws_dir / "adapter_output"
        root = merged if (merged / "config.json").is_file() and list(merged.glob("*.safetensors")) else adapter
        if not root.is_dir() or is_link_or_reparse_point(root):
            raise VLMTrainerError("Train the candidate before live held-out evaluation.")
        weights = [p for p in root.iterdir() if p.name.endswith((".safetensors", ".bin"))]
        if not weights:
            raise VLMTrainerError("Candidate has no fine-tuned weight files.")
        paths.extend(weights)
        paths.extend(p for p in root.iterdir() if p.name.endswith(".json"))
        for line in paths[0].read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            for image in json.loads(line).get("images") or []:
                # Do not allow a malformed workspace to read unrelated user files.
                image_path = ws_dir / str(image)
                reject_linked_path_components(ws_dir, image_path, label="Held-out crop")
                paths.append(resolve_within_root(ws_dir, image_path, label="Held-out crop", must_exist=True))
        result = {}
        for p in sorted(set(paths)):
            if not is_regular_nonsymlink_file(p):
                raise VLMTrainerError(f"Unsafe or missing evaluation input: {p.name}")
            result[p.relative_to(ws_dir).as_posix()] = sha256_file(p)
        return result

    def evaluate_heldout_workspace(self, request_cfg: dict[str, Any] | None = None, *, _candidate_chat=None, _on_progress=None) -> dict[str, Any]:
        """Evaluate a VLM candidate on held-out sites with honest positive-only technology & unseen-site metrics."""
        import base64
        from .core.filesystem import atomic_write_json
        from .mcp_vlm_eval import evaluate_model_predictions

        cfg = dict(request_cfg or {})
        ws_dir = self._resolve_target_vlm_workspace(cfg.get("workspace_dir") or cfg.get("workspace_name"))
        eval_jsonl = ws_dir / "heldout_site_eval.jsonl"
        lineage_path = ws_dir / "site_sample_lineage.json"
        split_path = ws_dir / "site_split.json"

        lineage_by_id: dict[str, dict[str, Any]] = {}
        if is_regular_nonsymlink_file(lineage_path):
            try:
                for item in json.loads(lineage_path.read_text(encoding="utf-8")):
                    if isinstance(item, dict) and item.get("sample_id"):
                        lineage_by_id[str(item["sample_id"])] = item
            except (OSError, ValueError) as exc:
                raise VLMTrainerError("Invalid held-out sample lineage.") from exc
        split_doc = json.loads(split_path.read_text(encoding="utf-8")) if is_regular_nonsymlink_file(split_path) else {}

        eval_records: list[dict[str, Any]] = []
        if is_regular_nonsymlink_file(eval_jsonl):
            for ln in eval_jsonl.read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    eval_records.append(json.loads(ln))
        if not eval_records:
            raise VLMTrainerError(
                f"Workspace '{ws_dir.name}' has no heldout_site_eval.jsonl records (requires >=2 independent sites with val_size > 0)."
            )

        ground_truth: list[dict[str, Any]] = []
        sample_meta: dict[str, dict[str, Any]] = {}
        for rec in eval_records:
            sid = str(rec.get("id") or "")
            convs = rec.get("conversations") or rec.get("messages") or []
            user_p = ""
            ans_p = ""
            for m in convs:
                r = str(m.get("from") or m.get("role") or "").casefold()
                v = str(m.get("value") or m.get("content") or "")
                if r in {"human", "user"} and not user_p:
                    user_p = v
                elif r in {"gpt", "assistant"} and not ans_p:
                    ans_p = v
            gt_cls = self._parse_predicted_class_name(ans_p)
            lin = lineage_by_id.get(sid, {})
            if gt_cls in {"unknown", "background"} and lin.get("class_name"):
                gt_cls = str(lin["class_name"])
            ground_truth.append({"sample_id": sid, "class_name": gt_cls})
            imgs = rec.get("images") or []
            img_rel = str(imgs[0]) if imgs else str(lin.get("image") or "")
            sample_meta[sid] = {
                "site_id": str(lin.get("site_id") or "unknown_site"),
                "technology": str(lin.get("module_technology") or lin.get("technology") or "unknown"),
                "gt_class": gt_cls.casefold(),
                "prompt": user_p.replace("<image>", "").strip() or "Classify this solar PV thermal crop against the 41-class SolarPV taxonomy in JSON.",
                "image_path": (ws_dir / img_rel) if img_rel else None,
            }

        complete_ground_truth_count = len(ground_truth)
        expected_ids = [row["sample_id"] for row in ground_truth]
        if not all(expected_ids) or len(set(expected_ids)) != len(expected_ids):
            raise VLMTrainerError("Held-out set contains missing or duplicate sample IDs.")
        supplied_preds = cfg.get("predictions")
        supplied = supplied_preds is not None
        if supplied and not isinstance(supplied_preds, list):
            raise VLMTrainerError("Predictions must be a list.")
        # Supplied predictions and partial runs are useful diagnostics, never deployment evidence.
        fingerprint = {}
        runtime_receipts = set()
        latencies: list[float] = list(cfg.get("latency_ms_samples") or [])
        model_evaluated = str(cfg.get("model_name") or "").strip() or None
        predictions: list[dict[str, Any]] = []

        if isinstance(supplied_preds, list):
            for row in supplied_preds:
                if isinstance(row, dict):
                    sid_p = str(row.get("sample_id") or row.get("id") or "").strip()
                    raw_lbl = str(row.get("class_name") or row.get("label") or "").strip()
                    parsed_lbl = raw_lbl if raw_lbl and "{" not in raw_lbl else self._parse_predicted_class_name(str(row.get("response") or raw_lbl))
                    if sid_p:
                        predictions.append({"sample_id": sid_p, "class_name": parsed_lbl})
        else:
            from . import ai_provider
            if not model_evaluated:
                raise VLMTrainerError("Enter the actual served fine-tuned candidate model name before evaluation.")
            fingerprint = self._evaluation_fingerprint(ws_dir)
            max_eval = max(1, min(len(ground_truth), int(cfg.get("max_eval_samples") or len(ground_truth))))
            for gt_row in ground_truth[:max_eval]:
                sid = gt_row["sample_id"]
                meta = sample_meta[sid]
                img_p = meta["image_path"]
                if img_p is None or not is_regular_nonsymlink_file(img_p):
                    raise VLMTrainerError(f"Held-out evaluation crop is missing on disk: {img_p}")
                if _candidate_chat is not None:
                    reject_linked_path_components(ws_dir, img_p, label="held-out crop")
                    resolve_within_root(ws_dir, img_p, label="held-out crop", must_exist=True)
                b64_uri = "data:image/jpeg;base64," + base64.b64encode(img_p.read_bytes()).decode("ascii")
                msgs: list[dict[str, Any]] = [
                    {"role": "system", "content": "Classify solar PV thermography anomalies using the canonical 41-class SolarPV taxonomy in JSON."},
                    {"role": "user", "content": [{"type": "text", "text": meta["prompt"]}, {"type": "image_url", "image_url": {"url": b64_uri}}]},
                ]
                try:
                    resp = (_candidate_chat or ai_provider.chat)(msgs, max_tokens=400, temperature=0.0, target="vlm_strict", model_override=model_evaluated, local_only=True)
                except ai_provider.AIProviderError as exc:
                    raise VLMTrainerError(f"Live VLM held-out evaluation failed: {exc}") from exc
                if resp.get("latency_ms") is not None:
                    latencies.append(float(resp["latency_ms"]))
                reported_model = str(resp.get("reported_model") or "")
                runtime_receipts.add((str(resp.get("provider") or ""), str(resp.get("base_url") or "").rstrip("/"), reported_model))
                if resp.get("fallback") or reported_model != model_evaluated:
                    raise VLMTrainerError("The inference server did not identify the requested candidate model; evaluation cannot qualify for promotion.")
                pred_cls = self._parse_predicted_class_name(str(resp.get("content") or ""), strict=True)
                predictions.append({"sample_id": sid, "class_name": pred_cls})
                if _on_progress is not None:
                    _on_progress(len(predictions), max_eval)
            ground_truth = ground_truth[:len(predictions)]

        base_metrics = evaluate_model_predictions(
            predictions,
            ground_truth,
            latency_ms_samples=latencies or None,
            peak_vram_mb=cfg.get("peak_vram_mb"),
        )
        pred_map = {str(r["sample_id"]): str(r["class_name"]).strip().casefold() for r in predictions if r.get("sample_id")}
        total_eval = len(ground_truth)
        exact_correct = 0
        by_tech: dict[str, dict[str, Any]] = {}
        by_site: dict[str, dict[str, Any]] = {}

        for gt_row in ground_truth:
            sid = gt_row["sample_id"]
            g_c = str(gt_row["class_name"]).strip().casefold()
            p_c = pred_map.get(sid, "unknown")
            hit = int(p_c == g_c)
            exact_correct += hit
            t_key = sample_meta[sid]["technology"]
            s_key = sample_meta[sid]["site_id"]
            tb = by_tech.setdefault(t_key, {"evaluated": 0, "correct": 0, "accuracy": 0.0})
            tb["evaluated"] += 1
            tb["correct"] += hit
            sb = by_site.setdefault(s_key, {"evaluated": 0, "correct": 0, "accuracy": 0.0})
            sb["evaluated"] += 1
            sb["correct"] += hit

        for bucket in (*by_tech.values(), *by_site.values()):
            bucket["accuracy"] = round(bucket["correct"] / max(1, bucket["evaluated"]), 5)

        overall_acc = round(exact_correct / max(1, total_eval), 5)
        import math
        min_acc_raw = cfg.get("min_accuracy")
        try:
            min_acc = float(min_acc_raw if min_acc_raw is not None else 0.50)
        except (TypeError, ValueError, OverflowError) as exc:
            raise VLMTrainerError("Minimum acceptance accuracy must be a number.") from exc
        if not math.isfinite(min_acc) or not 0.50 <= min_acc <= 1:
            raise VLMTrainerError("Minimum acceptance accuracy must be between 0.50 and 1.00.")
        gate_reasons: list[str] = []
        if supplied:
            gate_reasons.append("Externally supplied predictions are diagnostic only.")
        if total_eval != complete_ground_truth_count or len(predictions) != complete_ground_truth_count or {r["sample_id"] for r in predictions} != set(expected_ids):
            gate_reasons.append("The full held-out sample set must be evaluated exactly once.")
        train_sites = set(split_doc.get("train_site_ids") or [])
        val_sites = set(split_doc.get("val_site_ids") or [])
        if split_doc.get("leakage_verified") is not True or not train_sites or not val_sites or train_sites & val_sites or set(by_site) != val_sites:
            gate_reasons.append("Held-out site lineage is incomplete or overlaps training sites.")
        if len(runtime_receipts) != 1 or not all(next(iter(runtime_receipts), ())):
            gate_reasons.append("A single identified candidate runtime is required.")
        if fingerprint and fingerprint != self._evaluation_fingerprint(ws_dir):
            gate_reasons.append("Candidate or evaluation data changed during evaluation.")
        if overall_acc < min_acc:
            gate_reasons.append(f"Held-out classification accuracy {overall_acc:.3f} is below required min_accuracy {min_acc:.3f}.")
        gate_passed = len(gate_reasons) == 0

        report = {
            "schema_version": "1.0.0",
            "evaluated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "workspace_dir": str(ws_dir),
            "model_evaluated": model_evaluated or "supplied_predictions",
            "evaluation_source": "supplied_predictions" if supplied else "live_candidate",
            "candidate_fingerprint": fingerprint,
            "runtime_receipt": list(next(iter(runtime_receipts))) if len(runtime_receipts) == 1 else None,
            "complete_ground_truth_count": complete_ground_truth_count,
            "evaluated_count": total_eval,
            "overall_classification_accuracy": overall_acc,
            "exact_matches": exact_correct,
            **base_metrics,
            "by_technology": dict(sorted(by_tech.items())),
            "unseen_site_metrics": {
                "heldout_site_count": len(by_site),
                "leakage_verified": split_doc.get("leakage_verified") is True and bool(train_sites and val_sites and not train_sites & val_sites),
                "sites": dict(sorted(by_site.items())),
            },
            "positive_only_evaluation_policy": {
                "positive_only_corpus": not bool(base_metrics.get("clean_samples", 0)),
                "calibrated_precision_supported": False,
                "false_positive_rejection_supported": bool(base_metrics.get("clean_samples", 0) > 0),
                "clean_false_positive_rate": base_metrics.get("hallucination_rate") if base_metrics.get("clean_samples", 0) else None,
                "note": (
                    "Initial VLM SFT is positive-only; held-out unseen-site metrics establish class identification accuracy "
                    "and per-class recall on confirmed defects, without claiming false-positive specificity."
                ),
            },
            "acceptance_gate": {
                "min_accuracy": min_acc,
                "passed": gate_passed,
                "reasons": gate_reasons,
            },
        }
        atomic_write_json(ws_dir / "evaluation_report.json", report, indent=2, ensure_ascii=False, mode=0o600)

        manifest_p = ws_dir / "training_artifact_manifest.json"
        if is_regular_nonsymlink_file(manifest_p):
            try:
                m_doc = json.loads(manifest_p.read_text(encoding="utf-8"))
                m_doc["evaluation_required"] = not gate_passed
                m_doc["evaluation_passed"] = gate_passed
                m_doc["overall_classification_accuracy"] = overall_acc
                m_doc["deployment_status"] = "evaluated_ready_for_promotion" if gate_passed else "evaluation_failed_gate"
                atomic_write_json(manifest_p, m_doc, indent=2, ensure_ascii=False, mode=0o600)
                self._record_candidate_in_vlm_registry(m_doc)
            except (OSError, ValueError) as exc:
                raise VLMTrainerError("Could not persist candidate evaluation state.") from exc
        return report

    def _run_vlm_image_smoke_test(
        self,
        *,
        ws_dir: Path,
        runtime_model: str,
        provider: str,
        base_url: str,
    ) -> dict[str, Any]:
        """Run a real image-based multimodal VLM smoke test before activating candidate weights in SettingsStore."""
        import base64
        import io
        from PIL import Image
        from . import ai_provider

        sample_crop: Path | None = None
        for pattern in ("images/*.jpg", "local_yolo_source/crops/*.jpg"):
            found = sorted(p for p in ws_dir.glob(pattern) if is_regular_nonsymlink_file(p))
            if found:
                sample_crop = found[0]
                break
        if sample_crop is not None:
            img_bytes = sample_crop.read_bytes()
            img_source = sample_crop.relative_to(ws_dir).as_posix()
        else:
            buf = io.BytesIO()
            Image.new("RGB", (96, 96), (145, 85, 60)).save(buf, format="JPEG", quality=90)
            img_bytes = buf.getvalue()
            img_source = "synthetic_smoke_crop.jpg"

        data_uri = "data:image/jpeg;base64," + base64.b64encode(img_bytes).decode("ascii")
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": "You are the HelioRise SolarPV VLM Auditor. Reply in compact JSON with keys verdict and class_name."},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Smoke-test multimodal inspection: confirm you can read this thermal crop and return JSON."},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            },
        ]

        # Never mutate live settings during the smoke test.
        try:
            resp = ai_provider.chat(messages, max_tokens=256, temperature=0.0, target="vlm_strict", model_override=runtime_model, local_only=True)
            if (resp.get("fallback") or resp.get("reported_model") != runtime_model
                    or resp.get("provider") != provider or str(resp.get("base_url") or "").rstrip("/") != base_url.rstrip("/")):
                raise VLMTrainerError("Smoke test response came from a different or unidentified model runtime.")
            content = str(resp.get("content") or "").strip()
            from .vlm_service import _parse_optional_vlm_json_block
            _, parsed = _parse_optional_vlm_json_block(content)
            if not isinstance(parsed, dict) or not str(parsed.get("verdict") or "").strip() or not str(parsed.get("class_name") or "").strip():
                raise VLMTrainerError("Smoke test must return JSON with verdict and class_name.")
        except Exception as exc:
            raise VLMTrainerError(f"VLM image inference smoke test failed for '{runtime_model}': {exc}") from exc

        return {
            "passed": True,
            "tested_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "image_source": img_source,
            "provider": resp.get("provider") or provider,
            "model": resp.get("model") or runtime_model,
            "latency_ms": resp.get("latency_ms"),
            "response_excerpt": content[:280],
        }

    def promote_trained_model(self, request_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        """Validate fine-tuned VLM weights, enforce held-out evaluation gate, run real image smoke test, and promote with rollback."""
        from .core.filesystem import atomic_write_json
        from .core.hashing import sha256_file

        if self.hosted_mode and os.environ.get("SOLARPV_ALLOW_HOSTED_VLM_TRAINING") != "1":
            raise VLMTrainerError("VLM model promotion is disabled in multi-user hosted mode unless SOLARPV_ALLOW_HOSTED_VLM_TRAINING=1.")
        try:
            from .connectors.registry import get_connector_registry_for_app_home
            _vlm_reg = get_connector_registry_for_app_home(self.app_home)
            if not _vlm_reg.is_enabled("vlm_lora_studio") and "vlm_lora_studio" in getattr(_vlm_reg, "_enabled_overrides", {}):
                raise VLMTrainerError("VLM LoRA Studio module is disabled in Settings -> Modules & Connectors.")
        except VLMTrainerError:
            raise
        except Exception as exc:
            raise VLMTrainerError("Could not verify the VLM Studio module permission.") from exc

        cfg = dict(request_cfg or {})
        from .model_selection import choose_best_vlm_candidate
        explicit_workspace = cfg.get("workspace_dir") or cfg.get("workspace_name")
        if not explicit_workspace:
            with self._lock:
                reg = self._load_vlm_registry_locked()
            best = choose_best_vlm_candidate(reg)
            if not best:
                raise VLMTrainerError("No independently evaluated VLM candidate has passed the promotion gate.")
            current = (reg.get("current_model") or {}).get("evaluation_summary") or {}
            current_accuracy = current.get("overall_classification_accuracy")
            if isinstance(current_accuracy, (int, float)) and float(best["overall_classification_accuracy"]) < current_accuracy:
                raise VLMTrainerError("The recommended candidate is less accurate than the currently active VLM.")
            explicit_workspace = best["workspace_dir"]
        ws_dir = self._resolve_target_vlm_workspace(explicit_workspace)

        if ws_dir.name.startswith("ollama_") or (ws_dir / "ollama_prompt_wrapper_manifest.json").is_file():
            raise VLMTrainerError(
                "Refusing to promote a prompt-only Ollama Modelfile wrapper as fine-tuned VLM weights. "
                "Promote a workspace with actual LoRA/merged weights."
            )

        adapter_dir = ws_dir / "adapter_output"
        merged_dir = ws_dir / "merged_model"
        adapter_weights = (
            [p for p in sorted(adapter_dir.glob("*")) if is_regular_nonsymlink_file(p) and (p.name.startswith("adapter_model.") or p.name.endswith((".safetensors", ".bin")))]
            if adapter_dir.is_dir() and not is_link_or_reparse_point(adapter_dir)
            else []
        )
        merged_weights = (
            [p for p in sorted(merged_dir.glob("*.safetensors")) if is_regular_nonsymlink_file(p)]
            if merged_dir.is_dir() and not is_link_or_reparse_point(merged_dir) and is_regular_nonsymlink_file(merged_dir / "config.json")
            else []
        )
        if not merged_weights and not (adapter_weights and is_regular_nonsymlink_file(adapter_dir / "adapter_config.json")):
            raise VLMTrainerError(
                f"Workspace '{ws_dir.name}' has no verified fine-tuned weights (expected merged_model/*.safetensors + config.json or adapter_output/adapter_config.json + adapter_model.*)."
            )

        studio_cfg = (
            json.loads((ws_dir / "vlm_studio_config.json").read_text(encoding="utf-8"))
            if is_regular_nonsymlink_file(ws_dir / "vlm_studio_config.json")
            else {}
        )
        manifest_p = ws_dir / "training_artifact_manifest.json"
        manifest_doc = json.loads(manifest_p.read_text(encoding="utf-8")) if is_regular_nonsymlink_file(manifest_p) else {}
        heldout_n = int(manifest_doc.get("heldout_eval_count", studio_cfg.get("heldout_eval_count", 0)) or 0)
        eval_rep_p = ws_dir / "evaluation_report.json"
        eval_rep = json.loads(eval_rep_p.read_text(encoding="utf-8")) if is_regular_nonsymlink_file(eval_rep_p) else None

        if not heldout_n:
            raise VLMTrainerError("Promotion requires an independent held-out site evaluation set.")
        if heldout_n > 0 or bool(manifest_doc.get("evaluation_required", False)):
            if not isinstance(eval_rep, dict):
                raise VLMTrainerError(
                    "Held-out site evaluation is required before promoting this VLM candidate. Run held-out evaluation first."
                )
            if not bool((eval_rep.get("acceptance_gate") or {}).get("passed", False)):
                reasons = "; ".join((eval_rep.get("acceptance_gate") or {}).get("reasons") or ["acceptance gate did not pass"])
                raise VLMTrainerError(f"Refusing to promote VLM candidate that failed held-out acceptance gate: {reasons}")

        deploy_runtime = str(cfg.get("deploy_runtime") or "local_openai").strip().casefold()
        provider = str(cfg.get("provider") or "local").strip().casefold()
        cur_vlm_sec = (
            dict((self.settings_store.get() or {}).get("VLM") or {})
            if (self.settings_store is not None and hasattr(self.settings_store, "get"))
            else {}
        )
        default_base_url = "http://127.0.0.1:11434/v1" if deploy_runtime == "ollama_merged" else (str(cur_vlm_sec.get("BaseUrl") or "http://127.0.0.1:8000/v1").strip() or "http://127.0.0.1:8000/v1")
        base_url = str(cfg.get("base_url") or default_base_url).strip() or default_base_url
        active_artifact_dir = merged_dir if merged_weights else adapter_dir
        requested_runtime = str(cfg.get("runtime_model_name") or (f"solarpv-ft-{ws_dir.name[:24]}" if deploy_runtime == "ollama_merged" else active_artifact_dir)).strip()
        # Bind promotion to the actual candidate artifact and the same identified server/model.
        if (not isinstance(eval_rep, dict) or eval_rep.get("evaluation_source") != "live_candidate"
                or eval_rep.get("runtime_receipt") != [provider, base_url.rstrip("/"), requested_runtime]
                or eval_rep.get("candidate_fingerprint") != self._evaluation_fingerprint(ws_dir)
                or eval_rep.get("complete_ground_truth_count") != heldout_n
                or eval_rep.get("evaluated_count") != heldout_n):
            raise VLMTrainerError("Re-evaluate the complete held-out set against these exact candidate files and the selected runtime before promotion.")

        if deploy_runtime == "ollama_merged":
            if not merged_weights:
                raise VLMTrainerError(
                    "Ollama fine-tuned deployment requires merged standalone weights (merged_model/config.json + *.safetensors). "
                    "Use a local OpenAI-compatible VLM runtime (e.g. vLLM) for unmerged LoRA adapters or run LoRA merge first."
                )
            target_tag = str(cfg.get("runtime_model_name") or f"solarpv-ft-{ws_dir.name[:24]}").strip()
            if not _SAFE_OLLAMA_NAME.fullmatch(target_tag):
                raise VLMTrainerError(f"Invalid Ollama target model tag: {target_tag!r}")
            ollama_bin = shutil.which("ollama")
            if not ollama_bin:
                raise VLMTrainerError("Ollama CLI (`ollama`) is not installed on PATH; cannot import merged fine-tuned weights into Ollama.")
            tq = chr(34) * 3
            ft_modelfile = ws_dir / "Modelfile.finetuned"
            ft_modelfile.write_text(
                f"FROM {merged_dir.as_posix()}\n"
                "PARAMETER temperature 0.10\n"
                f"SYSTEM {tq}You are the fine-tuned HelioRise SolarPV Vision-Language Model Auditor trained on canonical 41-class defect taxonomy and module technology context.{tq}\n",
                encoding="utf-8",
            )
            res_ol = subprocess.run(
                [str(ollama_bin), "create", target_tag, "-f", str(ft_modelfile)],
                cwd=str(ws_dir), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
            )
            if res_ol.returncode != 0:
                err_tail = ((res_ol.stderr or "") + "\n" + (res_ol.stdout or "")).strip()[-320:]
                raise VLMTrainerError(
                    f"Ollama could not import merged fine-tuned weights (exit {res_ol.returncode}): {err_tail}. "
                    "Refusing to fall back to an unchanged base model; serve merged_model via a compatible local VLM server instead."
                )
            runtime_model = target_tag
        else:
            runtime_model = str(cfg.get("runtime_model_name") or str(active_artifact_dir)).strip()

        # Execute real image-based smoke test (restores prior VLM settings automatically on failure!)
        smoke_receipt = self._run_vlm_image_smoke_test(
            ws_dir=ws_dir,
            runtime_model=runtime_model,
            provider=provider,
            base_url=base_url,
        )

        weight_hashes = {
            p.name: sha256_file(p)
            for p in (merged_weights if merged_weights else adapter_weights)
        }
        promoted_record = {
            "vlm_model_id": f"vlm-ft-{hashlib.sha256((str(ws_dir) + '|' + json.dumps(weight_hashes, sort_keys=True)).encode('utf-8')).hexdigest()[:12]}",
            "deployment_kind": "fine_tuned_weights",
            "is_fine_tuned_weights": True,
            "deploy_runtime": deploy_runtime,
            "provider": provider,
            "runtime_model_name": runtime_model,
            "base_url": base_url,
            "workspace_dir": str(ws_dir),
            "artifact_dir": str(active_artifact_dir),
            "artifact_kind": "merged_safetensors" if merged_weights else "lora_adapter",
            "weight_sha256": weight_hashes,
            "base_model": studio_cfg.get("base_model") or manifest_doc.get("base_model"),
            "template": studio_cfg.get("template") or manifest_doc.get("template"),
            "evaluation_summary": {
                "overall_classification_accuracy": eval_rep.get("overall_classification_accuracy"),
                "evaluated_samples": eval_rep.get("evaluated_samples"),
                "heldout_site_count": (eval_rep.get("unseen_site_metrics") or {}).get("heldout_site_count"),
            } if isinstance(eval_rep, dict) else None,
            "smoke_test": smoke_receipt,
            "promoted_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }

        with self._lock:
            reg = self._load_vlm_registry_locked()
            prev_snapshot = {
                "previous_model_record": reg.get("current_model"),
                "vlm_settings": {
                    "Provider": cur_vlm_sec.get("Provider", "local"),
                    "Model": cur_vlm_sec.get("Model", ""),
                    "BaseUrl": cur_vlm_sec.get("BaseUrl", ""),
                    "BackendMode": cur_vlm_sec.get("BackendMode", "auto"),
                },
                "saved_before_promotion_utc": promoted_record["promoted_utc"],
            }
            reg["previous_model"] = prev_snapshot
            reg["current_model"] = promoted_record
            self._save_vlm_registry_locked(reg)

        if is_regular_nonsymlink_file(manifest_p) or manifest_doc:
            manifest_doc.update({
                "deployment_status": "promoted_active",
                "promoted_vlm_model_id": promoted_record["vlm_model_id"],
                "promoted_utc": promoted_record["promoted_utc"],
                "smoke_test": smoke_receipt,
            })
            atomic_write_json(manifest_p, manifest_doc, indent=2, ensure_ascii=False, mode=0o600)

        return {
            "promoted": True,
            "current_model": promoted_record,
            "rollback_available": True,
            "deployment": self.get_deployment_registry(),
        }

    def rollback_previous_model(self) -> dict[str, Any]:
        """Restore the previous validated VLM configuration and model record without touching YOLO weights."""
        if self.hosted_mode and os.environ.get("SOLARPV_ALLOW_HOSTED_VLM_TRAINING") != "1":
            raise VLMTrainerError("VLM model rollback is disabled in multi-user hosted mode unless SOLARPV_ALLOW_HOSTED_VLM_TRAINING=1.")
        with self._lock:
            reg = self._load_vlm_registry_locked()
            prev = reg.get("previous_model")
            if not isinstance(prev, dict):
                raise VLMTrainerError("No previous VLM model snapshot is available for rollback.")
            prev_settings = dict(prev.get("vlm_settings") or {})
            if self.settings_store is not None and hasattr(self.settings_store, "get") and hasattr(self.settings_store, "update"):
                cur_vlm = dict((self.settings_store.get() or {}).get("VLM") or {})
                self.settings_store.update({"VLM": {**cur_vlm, **prev_settings}})
            reg["rolled_back_model"] = reg.get("current_model")
            reg["current_model"] = prev.get("previous_model_record")
            reg["previous_model"] = None
            self._save_vlm_registry_locked(reg)
        return {
            "rolled_back": True,
            "restored_vlm_settings": prev_settings,
            "deployment": self.get_deployment_registry(),
        }

    def cancel(self) -> dict[str, Any]:
        """Safely terminate an active VLM LoRA subprocess tree and release GPU VRAM."""
        from .process_tree import terminate_process_tree
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None:
                if self._state.get("status") in {"queued", "running"} and self._state.get("kind") in {"vlm_lora_sft", "vlm_candidate_eval"}:
                    self._cancel_requested = True
                    self._state["message"] = "Cancellation requested before the next VLM subprocess starts."
                    return {**dict(self._state), "cancelled": True}
                return {**dict(self._state), "cancelled": False, "message": "No active VLM training job is running."}
            self._cancel_requested = True
            self._state["message"] = "Stopping VLM LoRA subprocess tree…"
            pid = proc.pid
        try:
            terminate_process_tree(pid, grace_seconds=3.0)
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 1133", exc_info=True)
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except OSError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 1155")
        self._persist_state()
        return {**self.get_status(), "cancelled": True}
