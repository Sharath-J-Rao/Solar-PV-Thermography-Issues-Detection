"""Start the evaluated local LoRA runtime when the desktop app is launched."""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from .vlm_candidate_runtime import _workspace, _request
from .vlm_trainer import resolve_lora_trainer_command, VLMTrainerError
from .model_selection import choose_best_vlm_candidate

_LOCK = threading.Lock()
_STATE = {"status": "not_started"}


def runtime_status():
    """Return bounded deployment status without credentials or private paths."""
    return dict(_STATE)


def ensure_selected_runtime(manager, *, activate=False):
    """Resume only an evaluated, hash-verified adapter on its original loopback endpoint."""
    if manager.hosted_mode:
        return {"status": "disabled_hosted"}
    with manager._lock:
        candidate = choose_best_vlm_candidate(manager._load_vlm_registry_locked())
    if not candidate:
        return {"status": "no_accepted_candidate"}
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
        return {"status": "not_selected"}
    if not _LOCK.acquire(blocking=False):
        return runtime_status()
    _STATE.update(status="starting", model=tag, base_url=base)

    def run():
        proc = None
        try:
            def ready():
                try:
                    models = _request(base, "", "/models", timeout=3)
                    return any(x.get("id") == tag for x in models.get("data", []) if isinstance(x, dict))
                except (OSError, ValueError):
                    return False
            if not ready():
                # Do not overwrite an existing listener or launch a duplicate runtime.
                import socket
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
                deadline = time.monotonic() + 240
                while time.monotonic() < deadline and proc.poll() is None:
                    if ready():
                        break
                    time.sleep(2)
                else:
                    raise VLMTrainerError("Runtime did not become ready; inspect managed-runtime.log.")
            if activate:
                manager.settings_store.update({"VLM": {"Provider": "local", "BackendMode": "local", "Model": tag, "BaseUrl": base, "CompareModel": "", "AutoReviewEnabled": True, "AutoGateMode": "smart"}})
            _STATE.update(status="ready", model=tag, base_url=base)
        except Exception as exc:
            _STATE.update(status="failed", error=str(exc)[:300])
            if proc is not None and proc.poll() is None:
                from .process_tree import terminate_process_tree
                try:
                    terminate_process_tree(proc.pid, grace_seconds=3.0)
                except OSError:
                    pass
        finally:
            _LOCK.release()
    threading.Thread(target=run, name="vlm-managed-runtime", daemon=True).start()
    return runtime_status()
