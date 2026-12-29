"""In-app VLM Fine-Tuning (LLaMA-Factory LoRA / QLoRA) & Local Ollama Domain-Model Studio."""
from __future__ import annotations
import logging

from collections import deque
from contextlib import nullcontext
from datetime import datetime, timezone
import importlib.util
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

from .filesystem import is_link_or_reparse_point, reject_linked_path_components, resolve_within_root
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
        elif isinstance(val, (int, float)):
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
        raw_jobs = (
            store.list_jobs(pid, limit=50)
            if hasattr(store, "list_jobs")
            else store.list_project_records(pid, "jobs")[:50]
        )
        for j_meta in raw_jobs:
            if isinstance(j_meta, dict) and j_meta.get("kind") == "inference" and j_meta.get("status") == "completed" and j_meta.get("run_id"):
                full_j = store.get_job(j_meta["id"])
                if full_j:
                    jobs_to_scan.append(full_j)

    confirmed_count = 0
    rejected_fp_count = 0
    needs_review_count = 0
    multiview_3panel_count = 0
    per_class_confirmed: dict[int, int] = {}

    for j_rec in jobs_to_scan:
        run_id = str(j_rec["run_id"])
        rows = store.list_detections(run_id, limit=10000, include_retired=False, include_excluded=True)
        for row in rows:
            ap = str(row.get("asset_path") or "").strip()
            geom = row.get("geometry") if isinstance(row.get("geometry"), dict) else {}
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
            elif st == "confirmed":
                confirmed_count += 1
                c_i = int(row.get("model_index", row.get("class_index", 0)) or 0)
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
        }
        self._logs: deque[str] = deque(maxlen=200)
        self._state_file = self.app_home / "models" / "vlm_lora" / "vlm_trainer_state.json"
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
        if local_dataset:
            source = Path(local_dataset).expanduser()
            if self.hosted_data_root is not None:
                reject_linked_path_components(self.hosted_data_root, source, label="Local VLM YOLO dataset")
                source = resolve_within_root(self.hosted_data_root, source, label="Local VLM YOLO dataset", must_exist=True)
            if is_link_or_reparse_point(source) or not source.exists():
                raise VLMTrainerError("Local YOLO dataset path is unavailable or linked.")
            if scope_jid:
                raise VLMTrainerError("Choose either a local YOLO dataset or a reviewed inference job, not both.")
            normalized_cfg["positive_only"] = True


        zip_path = export_vlm_sft_and_rag_package(
            store=self.store,
            app_home=self.app_home,
            project_id=pid,
            job_id="__local_yolo_source_only__" if local_dataset else scope_jid,
            include_needs_review=bool(config.get("include_needs_review", False)),
            vlm_train_params=normalized_cfg,
            positive_only=bool(config.get("positive_only", False)),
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

        if local_dataset:
            from .mcp_vlm_eval import prepare_vlm_dataset_from_yolo_obb
            converted = prepare_vlm_dataset_from_yolo_obb(source, workspace_dir / "local_yolo_source",
                max_samples_per_class=0, val_fraction=float(config.get("val_size", 0.1)), image_max_side=max(128, min(2048, int(float(config.get("image_max_pixels") or 1048576) ** 0.5))))
            local_root = Path(converted["output_dir"])
            train_name, eval_name = "qwen3_vl_sharegpt_sft.jsonl", "heldout_site_eval.jsonl"
            for source_name, dest_name in (("vlm_yolo_train.jsonl", train_name), ("vlm_yolo_eval.jsonl", eval_name)):
                with (local_root / source_name).open(encoding="utf-8") as src, (workspace_dir / dest_name).open("w", encoding="utf-8") as dest:
                    for line in src:
                        record = json.loads(line)
                        user = next(m["content"] for m in record["messages"] if m["role"] == "user")
                        assistant = next(m["content"] for m in record["messages"] if m["role"] == "assistant")
                        paths = [Path(path).relative_to(workspace_dir).as_posix() for path in record["images"]]
                        dest.write(json.dumps({"id":record["metadata"]["sample_id"],"images":paths,
                            "conversations":[{"from":"human","value":user},{"from":"gpt","value":assistant}]},ensure_ascii=False)+"\n")
            shutil.copyfile(workspace_dir / train_name, workspace_dir / "qwen2_5_vl_sharegpt_sft.jsonl")
            shutil.copyfile(local_root / "site_split.json", workspace_dir / "site_split.json")
            dataset_info_path = workspace_dir / "dataset_info.json"
            dataset_info = json.loads(dataset_info_path.read_text(encoding="utf-8"))
            if converted["site_split"]["eval_count"]:
                dataset_info["solarpv_heldout_site_eval"] = {**dataset_info["solarpv_thermal_vlm_sft"],"file_name":eval_name}
            dataset_info_path.write_text(json.dumps(dataset_info,indent=2),encoding="utf-8")
            # The download must contain converted crops, not only the empty template package.
            local_package = Path(zip_path).with_name(Path(zip_path).stem + "_local.zip")
            with zipfile.ZipFile(local_package,"w",zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
                for name in (train_name,"qwen2_5_vl_sharegpt_sft.jsonl",eval_name,"dataset_info.json","site_split.json","train_vlm_lora.py"):
                    member = workspace_dir / name
                    if member.is_file(): archive.write(member,name)
                for crop in (local_root / "crops").glob("*.jpg"):
                    if crop.is_file() and not is_link_or_reparse_point(crop):
                        archive.write(crop,crop.relative_to(workspace_dir).as_posix())
                archive.write(local_root / "vlm_yolo_sft.jsonl","local_yolo_source/source_lineage.jsonl")
            zip_path = local_package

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
            "bf16": prec_raw == "bf16",
            "fp16": prec_raw == "fp16",
        })
        if ft_type == "lora" and qbit_raw in {"4", "8"}:
            train_yaml_dict["quantization_bit"] = int(qbit_raw)
        if has_site_eval:
            train_yaml_dict.update(eval_dataset="solarpv_heldout_site_eval", eval_strategy="steps", eval_steps=50, per_device_eval_batch_size=1, load_best_model_at_end=True, metric_for_best_model="eval_loss", greater_is_better=False, save_total_limit=3)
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
                    atomic_write_json(ws_dir / "training_artifact_manifest.json", {
                        "job_id":job_id,"backend":lora_res["engine"],"template":prepared["template"],
                        "adapter_output_dir":str(adapter_dir),"adapter_weight_files":[p.name for p in weight_files],
                        "merged_output_dir":str(merged_dir) if merged_ready else None,
                        "heldout_eval_count":int(prepared.get("heldout_eval_count",0)),
                        "deployment_status":"candidate_not_promoted",
                        "evaluation_required":True,
                    },mode=0o600)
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
            f"- [{r.get('standard', 'IEC TS 62446-3')}] {r.get('title', '')}: {r.get('guidance', '')}"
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
            "Apply these IEC TS 62446-3 & Site SOP RAG rules:\n"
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
        self._persist_state()
        return {**self.get_status(project_id=pid), "modelfile_path": str(modelfile_path), "activated_in_settings": activated}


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

    def cancel(self) -> dict[str, Any]:
        """Safely terminate an active VLM LoRA subprocess tree and release GPU VRAM."""
        from .process_tree import terminate_process_tree
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None:
                if self._state.get("status") in {"queued", "running"} and self._state.get("kind") == "vlm_lora_sft":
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
