"""Start and stop the evaluated local LoRA runtime when the desktop app runs."""
from __future__ import annotations

import atexit
import json
import logging
import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from .vlm_candidate_runtime import _workspace, _request
from .vlm_trainer import resolve_lora_trainer_command, VLMTrainerError
from .model_selection import choose_best_vlm_candidate

_LOCK = threading.Lock()
_PROC_LOCK = threading.Lock()
_PROC: subprocess.Popen[bytes] | None = None
_STATE: dict[str, object] = {"status": "not_started"}


def runtime_status() -> dict[str, object]:
    """Return bounded deployment status without credentials or private paths."""
    with _PROC_LOCK:
        return dict(_STATE)


def stop_managed_runtime(grace_seconds: float = 3.0) -> dict[str, object]:
    """Stop the tracked LoRA subprocess tree to free GPU memory."""
    global _PROC
    with _PROC_LOCK:
        proc = _PROC
        _PROC = None
    if proc is not None and proc.poll() is None:
        from .process_tree import terminate_process_tree
        try:
            terminate_process_tree(proc.pid, grace_seconds=grace_seconds)
        except OSError:
            logging.getLogger(__name__).debug('Could not terminate managed VLM runtime', exc_info=True)
    with _PROC_LOCK:
        _STATE.clear()
        _STATE["status"] = "stopped"
        return dict(_STATE)


atexit.register(stop_managed_runtime)


def _select_candidate(manager, *, activate: bool) -> dict | None:
    settings = manager.settings_store.get().get("VLM", {})
    sel_model = str(settings.get("Model") or "").strip()
    sel_base = str(settings.get("BaseUrl") or "").strip().rstrip("/")
    with manager._lock:
        registry = manager._load_vlm_registry_locked()
    if not activate and sel_model and sel_base:
        for item in registry.get("candidates") or []:
            if not isinstance(item, dict) or not item.get("workspace_dir"):
                continue
            if str(item.get("model_tag") or "").strip() == sel_model:
                return item
            try:
                ws = Path(manager.app_home) / "vlm_candidates" / Path(item["workspace_dir"]).name
                rep = json.loads((ws / "evaluation_report.json").read_text(encoding="utf-8"))
                receipt = rep.get("runtime_receipt") or []
                if len(receipt) == 3 and receipt[2] == sel_model and str(receipt[1]).rstrip("/") == sel_base:
                    return item
            except (OSError, ValueError, TypeError):
                continue
        return None
    return choose_best_vlm_candidate(registry)


def ensure_selected_runtime(manager, *, activate: bool = False) -> dict[str, object]:
    """Resume only an evaluated, hash-verified adapter in a background thread."""
    if manager.hosted_mode:
        return {"status": "disabled_hosted"}
    candidate = _select_candidate(manager, activate=activate)
    if not candidate:
        return {"status": "no_accepted_candidate" if activate else "not_selected"}
    if not _LOCK.acquire(blocking=False):
        return runtime_status()
    with _PROC_LOCK:
        _STATE.clear()
        _STATE["status"] = "starting"

    def run() -> None:
        global _PROC
        proc = None
        try:
            ws, manifest, config = _workspace(manager, Path(candidate["workspace_dir"]).name)
            report = json.loads((ws / "evaluation_report.json").read_text(encoding="utf-8"))
            receipt = report.get("runtime_receipt") or []
            if len(receipt) != 3 or report.get("evaluation_source") != "live_candidate" or not (report.get("acceptance_gate") or {}).get("passed"):
                raise VLMTrainerError("Candidate has no accepted live evaluation receipt.")
            if report.get("candidate_fingerprint") != manager._evaluation_fingerprint(ws):
                raise VLMTrainerError("Candidate weights changed after evaluation.")
            if report.get("evaluated_count") != manifest.get("heldout_eval_count") or report.get("complete_ground_truth_count") != manifest.get("heldout_eval_count"):
                raise VLMTrainerError("Candidate evaluation is incomplete.")
            provider, base, tag = receipt
            parsed = urlsplit(base)
            if provider != "local" or parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not parsed.port or parsed.path != "/v1" or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", tag):
                raise VLMTrainerError("Only a verified loopback model receipt may be auto-started.")
            settings = manager.settings_store.get().get("VLM", {})
            if not activate and (settings.get("Model") != tag or str(settings.get("BaseUrl") or "").rstrip("/") != base):
                with _PROC_LOCK:
                    _STATE.clear()
                    _STATE["status"] = "not_selected"
                return
            with _PROC_LOCK:
                _STATE.update(status="starting", model=tag, base_url=base)

            def ready() -> bool:
                try:
                    models = _request(base, "", "/models", timeout=3)
                    return any(x.get("id") == tag for x in models.get("data", []) if isinstance(x, dict))
                except (OSError, ValueError):
                    return False

            if not ready():
                # Stop any previous managed runtime so switching models frees GPU memory first.
                with _PROC_LOCK:
                    prev = _PROC
                    _PROC = None
                if prev is not None and prev.poll() is None:
                    from .process_tree import terminate_process_tree
                    try:
                        terminate_process_tree(prev.pid, grace_seconds=3.0)
                    except OSError:
                        logging.getLogger(__name__).debug('Could not terminate previous VLM runtime', exc_info=True)
                with socket.socket() as sock:
                    if sock.connect_ex(("127.0.0.1", parsed.port)) == 0:
                        raise VLMTrainerError("The evaluated port is already occupied by a different or unready runtime.")
                cli = resolve_lora_trainer_command(ws, preferred_backend="llamafactory", app_home=manager.app_home)
                if not cli.get("available") or not cli.get("cmd_prefix"):
                    raise VLMTrainerError("LLaMA-Factory is unavailable.")
                env = {**os.environ, "API_HOST": "127.0.0.1", "API_PORT": str(parsed.port), "API_MODEL_NAME": tag, "API_VERBOSE": "0", "HF_HUB_OFFLINE": "1", "DISABLE_VERSION_CHECK": "1"}
                env.pop("API_KEY", None)
                cmd = [*cli["cmd_prefix"], "api", "--model_name_or_path", config["base_model_name_or_path"], "--adapter_name_or_path", str(ws / "adapter_output"), "--template", manifest["template"], "--finetuning_type", "lora", "--infer_backend", "huggingface", "--infer_dtype", "bfloat16", "--image_max_pixels", "589824", "--trust_remote_code", "false"]
                flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) | int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)) if os.name == "nt" else 0
                with (ws / "managed-runtime.log").open("a", encoding="utf-8") as log:
                    proc = subprocess.Popen(cmd, cwd=ws, env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=flags, start_new_session=os.name != "nt")
                with _PROC_LOCK:
                    _PROC = proc
                deadline = time.monotonic() + 240
                while time.monotonic() < deadline and proc.poll() is None:
                    if ready():
                        break
                    time.sleep(2)
                else:
                    raise VLMTrainerError("Runtime did not become ready; inspect managed-runtime.log.")
            if activate:
                manager.settings_store.update({"VLM": {"Provider": "local", "BackendMode": "local", "Model": tag, "BaseUrl": base, "CompareModel": "", "AutoReviewEnabled": True, "AutoGateMode": "smart"}})
            with _PROC_LOCK:
                _STATE.update(status="ready", model=tag, base_url=base)
        except Exception as exc:
            with _PROC_LOCK:
                _STATE.update(status="failed", error=str(exc)[:300])
            if proc is not None and proc.poll() is None:
                from .process_tree import terminate_process_tree
                try:
                    terminate_process_tree(proc.pid, grace_seconds=3.0)
                except OSError:
                    logging.getLogger(__name__).debug('Could not terminate failed VLM runtime', exc_info=True)
                with _PROC_LOCK:
                    if _PROC is proc:
                        _PROC = None
        finally:
            _LOCK.release()

    threading.Thread(target=run, name="vlm-managed-runtime", daemon=True).start()
    return runtime_status()
