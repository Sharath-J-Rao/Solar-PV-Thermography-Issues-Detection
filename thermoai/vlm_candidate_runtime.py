"""Supervise a private, temporary LoRA inference runtime for held-out evaluation."""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .filesystem import is_regular_nonsymlink_file, reject_linked_path_components, resolve_within_root

LOG = logging.getLogger(__name__)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never send evaluation material or credentials to a redirected endpoint."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request(base: str, token: str, path: str, payload: dict | None = None, timeout: float = 10) -> dict:
    """Call only the internally allocated loopback endpoint, without proxies."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    data = None if payload is None else json.dumps(payload, allow_nan=False).encode()
    req = urllib.request.Request(base + path, data=data, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with opener.open(req, timeout=timeout) as response:
        raw = response.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("Candidate API response exceeded its limit.")
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("Invalid candidate API response.")
    return obj


def _workspace(manager: Any, workspace_name: str) -> tuple[Path, dict, dict]:
    """Accept only a registered local workspace with intact LoRA weights."""
    from .vlm_trainer import VLMTrainerError
    from .core.hashing import sha256_file

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", workspace_name):
        raise VLMTrainerError("Use a saved VLM workspace name, not a path.")
    root = manager.app_home / "models" / "vlm_lora"
    ws = resolve_within_root(root, workspace_name, label="candidate workspace", must_exist=True)
    reject_linked_path_components(root, ws, label="candidate workspace")
    manifest_path = ws / "training_artifact_manifest.json"
    adapter = ws / "adapter_output"
    config_path = adapter / "adapter_config.json"
    reject_linked_path_components(root, config_path, label="candidate adapter")
    for p in (manifest_path, config_path, ws / "heldout_site_eval.jsonl"):
        if not is_regular_nonsymlink_file(p):
            raise VLMTrainerError(f"Required candidate artifact missing: {p.name}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    config = json.loads(config_path.read_text(encoding="utf-8"))
    hashes = manifest.get("adapter_sha256") or {}
    weight = adapter / "adapter_model.safetensors"
    if not manifest.get("is_fine_tuned_weights") or not is_regular_nonsymlink_file(weight) or hashes.get(weight.name) != sha256_file(weight):
        raise VLMTrainerError("Candidate adapter does not match its trained-weight manifest.")
    if manifest.get("template") not in {"qwen2_vl", "qwen3_vl"}:
        raise VLMTrainerError("Managed evaluation currently supports Qwen2.5-VL and Qwen3-VL LoRA checkpoints.")
    # Do not accept user-supplied executable, API URL, model tag or remote custom code.
    model = str(config.get("base_model_name_or_path") or "")
    if not re.fullmatch(r"Qwen/Qwen(?:2\.5|3)-VL-[A-Za-z0-9._-]+", model):
        raise VLMTrainerError("Managed evaluation requires a cached official Qwen VL base model.")
    return ws, manifest, config


def start_candidate_evaluation(manager: Any, workspace_name: str, min_accuracy: float = 0.75) -> dict:
    """Reserve the GPU, then evaluate asynchronously without altering live VLM settings."""
    from .vlm_trainer import VLMTrainerError, resolve_lora_trainer_command
    from .process_tree import terminate_process_tree

    if manager.hosted_mode:
        raise VLMTrainerError("Managed candidate runtime is available only on the desktop host.")
    if not 0.5 <= float(min_accuracy) <= 1.0:
        raise VLMTrainerError("Minimum accuracy must be between 0.50 and 1.00.")
    ws, manifest, config = _workspace(manager, workspace_name)
    original = manager.store.get_job_status(str(manifest.get("job_id") or "")) or {}
    project_id = str(original.get("project_id") or "")
    if not project_id:
        raise VLMTrainerError("Original training job/project was not found; candidate cannot reserve the GPU safely.")
    cli = resolve_lora_trainer_command(ws, preferred_backend="llamafactory", app_home=manager.app_home)
    if not cli.get("available") or not cli.get("cmd_prefix"):
        raise VLMTrainerError("LLaMA-Factory is unavailable in the application environment.")
    job_id = f"vlm-eval-{uuid.uuid4().hex[:10]}"
    total = sum(bool(line.strip()) for line in (ws / "heldout_site_eval.jsonl").read_text(encoding="utf-8").splitlines())
    if not total:
        raise VLMTrainerError("The held-out set is empty.")
    with manager._lock:
        if manager._state.get("status") in {"queued", "running", "detached"} or (manager._proc is not None and manager._proc.poll() is None):
            raise VLMTrainerError("A VLM job is already active or detached.")
        try:
            with manager._accelerator_guard():
                manager.store.reserve_vlm_accelerator(job_id, project_id, queue_if_busy=False)
        except Exception as exc:
            raise VLMTrainerError(str(exc)) from exc
        manager._cancel_requested = False
        manager._logs.clear()
        manager._state.update(job_id=job_id, kind="vlm_candidate_eval", status="running", message="Starting private candidate runtime.", workspace_dir=str(ws), sample_count=total, started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), finished_at=None, return_code=None, evaluation_progress={"completed": 0, "total": total})

    def runner() -> None:
        proc = None
        report = None
        terminal = "failed"
        message = "Candidate evaluation failed."
        try:
            # Bind privately; unique tag and secret verify that the child owns the selected endpoint.
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            base = f"http://127.0.0.1:{port}/v1"
            token = secrets.token_urlsafe(32)
            tag = f"heliorise-{job_id}"
            env = {**os.environ, "API_HOST": "127.0.0.1", "API_PORT": str(port), "API_MODEL_NAME": tag, "API_KEY": token, "API_VERBOSE": "0", "HF_HUB_OFFLINE": "1", "DISABLE_VERSION_CHECK": "1"}
            # BF16 avoids an undeclared bitsandbytes dependency; a large model fails cleanly if VRAM is insufficient.
            cmd = [*cli["cmd_prefix"], "api", "--model_name_or_path", config["base_model_name_or_path"], "--adapter_name_or_path", str(ws / "adapter_output"), "--template", manifest["template"], "--finetuning_type", "lora", "--infer_backend", "huggingface", "--infer_dtype", "bfloat16", "--image_max_pixels", "262144", "--trust_remote_code", "false"]
            flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) | int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)) if os.name == "nt" else 0
            if manager._cancel_requested:
                raise VLMTrainerError("Cancelled before candidate launch.")
            log_path = ws / f"{job_id}.log"
            with log_path.open("x", encoding="utf-8") as log:
                proc = subprocess.Popen(cmd, cwd=ws, env=env, stdout=log, stderr=subprocess.STDOUT, text=True, creationflags=flags, start_new_session=os.name != "nt")
                manager._publish_vlm_training_child(job_id, proc)
                deadline = time.monotonic() + 300
                while not manager._cancel_requested and proc.poll() is None and time.monotonic() < deadline:
                    try:
                        models = _request(base, token, "/models", timeout=3)
                        if any(row.get("id") == tag for row in models.get("data", []) if isinstance(row, dict)):
                            break
                    except (OSError, ValueError, urllib.error.URLError):
                        time.sleep(1)
                else:
                    raise VLMTrainerError("Candidate runtime failed to become ready; inspect its workspace log.")

                def chat(messages, **_kwargs):
                    if manager._cancel_requested or proc.poll() is not None:
                        raise VLMTrainerError("Candidate evaluation cancelled or runtime exited.")
                    begun = time.monotonic()
                    response = _request(base, token, "/chat/completions", {"model": tag, "messages": messages, "temperature": 0.0, "max_tokens": 400}, timeout=180)
                    return {"reported_model": response.get("model"), "provider": "local", "base_url": base, "content": response["choices"][0]["message"]["content"], "latency_ms": (time.monotonic()-begun)*1000}

                def progress(completed, count):
                    with manager._lock:
                        manager._state["evaluation_progress"] = {"completed": completed, "total": count}
                        manager._state["message"] = f"Evaluating held-out samples: {completed}/{count}"
                    if completed % 5 == 0 or completed == count:
                        manager._persist_state()

                report = manager.evaluate_heldout_workspace({"workspace_name": workspace_name, "model_name": tag, "min_accuracy": min_accuracy}, _candidate_chat=chat, _on_progress=progress)
                try:
                    import base64
                    from .solarvqa_bench import load_heldout_records, run_solarvqa_benchmark
                    sample_rows = load_heldout_records(ws / "heldout_site_eval.jsonl", limit=25)
                    lineage_path = ws / "site_sample_lineage.json"
                    lineage_by_id = {}
                    if is_regular_nonsymlink_file(lineage_path):
                        for item in json.loads(lineage_path.read_text(encoding="utf-8")):
                            if isinstance(item, dict) and item.get("sample_id"):
                                lineage_by_id[str(item["sample_id"])] = item
                    for r in sample_rows:
                        lin = lineage_by_id.get(str(r.get("id") or ""), {})
                        if not r.get("images") and lin.get("image"):
                            r["images"] = [str(lin["image"])]
                        if not r.get("class_name") and lin.get("class_name"):
                            r["class_name"] = str(lin["class_name"])
                        if not r.get("module_technology") and (lin.get("module_technology") or lin.get("technology")):
                            r["module_technology"] = str(lin.get("module_technology") or lin.get("technology"))

                    def _svqa_predict(row):
                        imgs = row.get("images") or []
                        img_rel = str(imgs[0]) if imgs else str(row.get("image") or row.get("image_path") or "")
                        if not img_rel:
                            raise VLMTrainerError("SOLARVQA row is missing an image path.")
                        img_p = ws / img_rel
                        reject_linked_path_components(ws, img_p, label="SOLARVQA crop")
                        resolve_within_root(ws, img_p, label="SOLARVQA crop", must_exist=True)
                        mime = "image/png" if img_p.suffix.lower() == ".png" else "image/jpeg"
                        b64_uri = f"data:{mime};base64," + base64.b64encode(img_p.read_bytes()).decode("ascii")
                        prompt = ""
                        for m in row.get("conversations") or row.get("messages") or []:
                            if isinstance(m, dict) and str(m.get("from") or m.get("role") or "").casefold() in {"human", "user"}:
                                prompt = str(m.get("value") or m.get("content") or "")
                                break
                        prompt = prompt.replace("<image>", "").strip() or str(row.get("prompt") or 'Classify this solar PV thermal crop against the 41-class SolarPV taxonomy in JSON.')
                        msgs = [
                            {"role": "system", "content": "Classify solar PV thermography anomalies using the canonical 41-class SolarPV taxonomy in JSON."},
                            {"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": b64_uri}}]},
                        ]
                        return str(chat(msgs).get("content") or "")

                    if isinstance(report, dict) and sample_rows:
                        report["solarvqa_grounding"] = run_solarvqa_benchmark(sample_rows, _svqa_predict, run_shuffled_control=True)
                except Exception:
                    LOG.warning("Optional SOLARVQA grounding check skipped for %s", job_id, exc_info=True)
                terminal, message = "completed", "Held-out evaluation completed; consult report and acceptance gate."
        except Exception as exc:
            terminal = "cancelled" if manager._cancel_requested else "failed"
            message = str(exc)
            LOG.exception("Managed VLM candidate evaluation ended: %s", job_id)
        finally:
            # Persist any completed report BEFORE shutdown so a slow process exit never loses eval metrics.
            if report is not None:
                try:
                    manager.store.update_job(job_id, status=terminal, phase=terminal, message=message, result=report)
                except Exception:
                    LOG.exception("Could not persist candidate evaluation report before shutdown")
            # Never release the durable reservation before this exact process tree exits.
            if proc is not None and proc.poll() is None:
                try:
                    terminate_process_tree(proc.pid, grace_seconds=3.0)
                    proc.wait(timeout=10)
                except Exception:
                    LOG.warning("Graceful candidate shutdown failed; attempting force kill for pid=%s", proc.pid, exc_info=True)
                    try:
                        proc.kill()
                        proc.wait(timeout=10)
                    except Exception:
                        LOG.exception("Candidate runtime termination failed; retaining GPU reservation")
                        with manager._lock:
                            manager._state.update(status="detached", message="Candidate runtime shutdown failed; GPU reservation retained.")
                        manager._persist_state()
                        return
            with manager._lock:
                manager._proc = None
                manager._state.update(status=terminal, message=message, finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), return_code=0 if terminal == "completed" else -1)
            manager.store.update_job(job_id, status=terminal, phase=terminal, message=message, **({"result": report} if report is not None else {}))
            manager._persist_state()

    try:
        manager._persist_state()
        threading.Thread(target=runner, name=job_id, daemon=True).start()
    except Exception as exc:
        manager.store.update_job(job_id, status="failed", phase="failed", message=str(exc))
        with manager._lock:
            manager._state.update(status="failed", message=str(exc))
        manager._persist_state()
        raise
    return {"job_id": job_id, "status": "running", "workspace_name": workspace_name, "sample_count": total}
