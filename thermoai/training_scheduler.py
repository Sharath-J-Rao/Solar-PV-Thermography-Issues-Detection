"""One-time multi-run training scheduler with automatic best.pt chaining and stuck-run recovery.

Runs a configured sequential list of training runs one after another until every
run/epoch target in the list finishes:
- Supports multiple named run lists (per-issue focus lists + Poly -> Thin-Film curriculum).
- Automatically chains the most recent completed run's ``best.pt`` into each subsequent run
  (``FineTune=True, BaseModel=<best.pt>, ResumeFromLast=False``) unless overridden.
- Monitors active training job progress and live epoch heartbeats; if a run stalls
  without advancing past ``stuck_timeout_minutes`` (and is not paused), automatically
  cancels the stuck job and moves on to the next run in the list.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable
import uuid

from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
from .copilot_sequence_supervisor import CopilotSequenceSupervisor, _extract_val_map_series
from .training_models import TrainRequest

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def default_scheduler_lists() -> list[dict[str, Any]]:
    """Pre-built editable sequential run lists for Poly -> Thin-Film and per-issue fine-tuning."""
    return [
        {
            "id": "poly_then_thinfilm_curriculum",
            "name": "Poly → Thin-Film Curriculum",
            "description": "Train Poly/Crystalline-Si first, chain best.pt into Thin-Film, then run a joint consolidation pass.",
            "items": [
                {
                    "id": "cur-1",
                    "label": "Stage 1 · Poly / Crystalline-Si",
                    "technology_filter": "crystalline_silicon",
                    "epochs": 30,
                    "focus_classes": [],
                    "sequential_class_finetuning": False,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.25,
                    "use_latest_best_pt": True,
                },
                {
                    "id": "cur-2",
                    "label": "Stage 2 · Thin-Film (from Poly best.pt)",
                    "technology_filter": "thin_film",
                    "epochs": 30,
                    "focus_classes": [],
                    "sequential_class_finetuning": False,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.30,
                    "use_latest_best_pt": True,
                },
                {
                    "id": "cur-3",
                    "label": "Stage 3 · Joint Consolidation (Poly + Thin-Film)",
                    "technology_filter": "all",
                    "epochs": 20,
                    "focus_classes": [],
                    "sequential_class_finetuning": False,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.35,
                    "use_latest_best_pt": True,
                },
            ],
        },
        {
            "id": "issue_hotspot_sequence",
            "name": "Issue List · Hotspot Focus",
            "description": "Two-pass Hotspot sequential training with replay retention and automatic best.pt chaining.",
            "items": [
                {
                    "id": "hs-1",
                    "label": "Hotspot · Main Focus Pass",
                    "technology_filter": "crystalline_silicon",
                    "epochs": 25,
                    "focus_classes": [1],
                    "sequential_class_finetuning": True,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.30,
                    "use_latest_best_pt": True,
                },
                {
                    "id": "hs-2",
                    "label": "Hotspot · Low-LR Refinement",
                    "technology_filter": "crystalline_silicon",
                    "epochs": 15,
                    "focus_classes": [1],
                    "sequential_class_finetuning": True,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.35,
                    "lr0": 0.00015,
                    "use_latest_best_pt": True,
                },
            ],
        },
        {
            "id": "issue_diode_module_sequence",
            "name": "Issue List · Bypass Diode & Module Hot",
            "description": "Sequential focus list covering Bypass Diode Active, Module Hot, and Module Short Circuit.",
            "items": [
                {
                    "id": "dm-1",
                    "label": "Bypass Diode Active (Class 2)",
                    "technology_filter": "crystalline_silicon",
                    "epochs": 20,
                    "focus_classes": [2],
                    "sequential_class_finetuning": True,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.30,
                    "use_latest_best_pt": True,
                },
                {
                    "id": "dm-2",
                    "label": "Module Hot (Class 3)",
                    "technology_filter": "crystalline_silicon",
                    "epochs": 20,
                    "focus_classes": [3],
                    "sequential_class_finetuning": True,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.30,
                    "use_latest_best_pt": True,
                },
                {
                    "id": "dm-3",
                    "label": "Module Short Circuit (Class 4)",
                    "technology_filter": "crystalline_silicon",
                    "epochs": 20,
                    "focus_classes": [4],
                    "sequential_class_finetuning": True,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.30,
                    "use_latest_best_pt": True,
                },
            ],
        },
        {
            "id": "issue_string_tracker_sequence",
            "name": "Issue List · String, Tracker & Missing Module",
            "description": "Sequential focus list for String Hot, Tracker Malfunction, and Missing Module.",
            "items": [
                {
                    "id": "st-1",
                    "label": "String Hot (Class 5)",
                    "technology_filter": "all",
                    "epochs": 20,
                    "focus_classes": [5],
                    "sequential_class_finetuning": True,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.30,
                    "use_latest_best_pt": True,
                },
                {
                    "id": "st-2",
                    "label": "Tracker Malfunction (Class 10)",
                    "technology_filter": "all",
                    "epochs": 20,
                    "focus_classes": [10],
                    "sequential_class_finetuning": True,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.30,
                    "use_latest_best_pt": True,
                },
                {
                    "id": "st-3",
                    "label": "Missing Module (Class 19)",
                    "technology_filter": "all",
                    "epochs": 20,
                    "focus_classes": [19],
                    "sequential_class_finetuning": True,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.30,
                    "use_latest_best_pt": True,
                },
            ],
        },
        {
            "id": "issue_thinfilm_cell_hot_sequence",
            "name": "Issue List · Thin-Film Cell Hot & Braces",
            "description": "Sequential Thin-Film focus runs for Cell Hot (21) followed by Central/End Brace Hot (24, 25).",
            "items": [
                {
                    "id": "tf-1",
                    "label": "Thin-Film Cell Hot (Class 21)",
                    "technology_filter": "thin_film",
                    "epochs": 25,
                    "focus_classes": [21],
                    "sequential_class_finetuning": True,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.30,
                    "use_latest_best_pt": True,
                },
                {
                    "id": "tf-2",
                    "label": "Thin-Film Central & End Brace Hot (24, 25)",
                    "technology_filter": "thin_film",
                    "epochs": 20,
                    "focus_classes": [24, 25],
                    "sequential_class_finetuning": True,
                    "sequential_tech_order": "none",
                    "focus_replay_fraction": 0.30,
                    "use_latest_best_pt": True,
                },
            ],
        },
    ]


def _sanitize_run_item(raw: Any, index: int) -> dict[str, Any]:
    doc = raw if isinstance(raw, dict) else {}
    item_id = str(doc.get("id") or f"run-{index + 1}-{uuid.uuid4().hex[:6]}").strip()[:64]
    label = str(doc.get("label") or f"Scheduled Run #{index + 1}").strip()[:140]
    raw_tech = str(doc.get("technology_filter") or "all").strip().lower()
    if raw_tech in {"crystalline_silicon", "poly", "mono", "c_si", "silicon"}:
        tech = "crystalline_silicon"
    elif raw_tech in {"thin_film", "thinfilm", "tf"}:
        tech = "thin_film"
    else:
        tech = "all"
    try:
        epochs = max(1, min(2000, int(doc.get("epochs") or 20)))
    except (TypeError, ValueError):
        epochs = 20
    raw_focus = doc.get("focus_classes")
    focus_classes: list[int] = []
    if isinstance(raw_focus, list):
        for val in raw_focus:
            try:
                ci = int(val)
                if 0 <= ci <= 40 and ci not in focus_classes:
                    focus_classes.append(ci)
            except (TypeError, ValueError):
                continue
    seq_cls = bool(doc.get("sequential_class_finetuning", bool(focus_classes)))
    if not focus_classes:
        seq_cls = False
    seq_tech = str(doc.get("sequential_tech_order") or "none").strip().lower()
    if seq_tech not in {"none", "poly_then_thinfilm", "thinfilm_then_poly"}:
        seq_tech = "none"
    try:
        replay_f = max(0.0, min(0.5, float(doc.get("focus_replay_fraction", 0.30))))
    except (TypeError, ValueError):
        replay_f = 0.30
    lr0_val: float | None = None
    if doc.get("lr0") not in (None, ""):
        try:
            cand_lr = float(doc["lr0"])
            if 1e-6 <= cand_lr <= 1.0:
                lr0_val = cand_lr
        except (TypeError, ValueError):
            lr0_val = None
    freeze_val: int | None = None
    if doc.get("freeze") not in (None, ""):
        try:
            freeze_val = max(0, min(500, int(doc["freeze"])))
        except (TypeError, ValueError):
            freeze_val = None
    base_override = str(doc.get("base_model_override") or "").strip()[:1024] or None
    return {
        "id": item_id,
        "label": label,
        "technology_filter": tech,
        "epochs": epochs,
        "focus_classes": focus_classes,
        "sequential_class_finetuning": seq_cls,
        "sequential_tech_order": seq_tech,
        "focus_replay_fraction": replay_f,
        "lr0": lr0_val,
        "freeze": freeze_val,
        "use_latest_best_pt": bool(doc.get("use_latest_best_pt", True)),
        "base_model_override": base_override,
    }


def _sanitize_run_lists(raw_lists: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_lists, list) or not raw_lists:
        return default_scheduler_lists()
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw_lists[:32]):
        if not isinstance(entry, dict):
            continue
        lid = str(entry.get("id") or f"list-{idx + 1}-{uuid.uuid4().hex[:6]}").strip()[:64]
        if lid in seen_ids:
            lid = f"{lid}-{idx + 1}"
        seen_ids.add(lid)
        name = str(entry.get("name") or f"Sequential List #{idx + 1}").strip()[:120]
        desc = str(entry.get("description") or "").strip()[:300]
        raw_items = entry.get("items") if isinstance(entry.get("items"), list) else []
        items = [_sanitize_run_item(it, i) for i, it in enumerate(raw_items[:50])]
        out.append({"id": lid, "name": name, "description": desc, "items": items})
    return out or default_scheduler_lists()


def _extract_best_pt_from_job(job: dict[str, Any] | None) -> str | None:
    if not isinstance(job, dict):
        return None
    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    candidates: list[str] = []
    for key in ("best_weights", "best_model_path", "weights_path", "model_path"):
        val = result.get(key)
        if isinstance(val, str) and val.strip():
            candidates.append(val.strip())
    run_dir = result.get("run_dir") or job.get("run_dir")
    if isinstance(run_dir, str) and run_dir.strip():
        candidates.append(str(Path(run_dir.strip()) / "weights" / "best.pt"))
        candidates.append(str(Path(run_dir.strip()) / "best.pt"))
    for raw_c in candidates:
        cand = Path(raw_c).expanduser()
        if cand.suffix.lower() == ".pt" and is_regular_nonsymlink_file(cand) and cand.stat().st_size > 0:
            return str(cand.resolve())
    return None


class TrainingSchedulerService:
    """Persistent one-time sequential training queue with auto best.pt chaining & stuck watchdog."""

    def __init__(
        self,
        *,
        app_home: Path,
        store: Any,
        settings: Any,
        start_training_fn: Callable[[TrainRequest], dict[str, Any]],
        cancel_job_fn: Callable[[str], dict[str, Any]],
        get_live_metrics_fn: Callable[[], dict[str, Any]] | None = None,
        poll_interval_seconds: float = 2.0,
    ) -> None:
        self.app_home = Path(app_home).expanduser().resolve()
        self.state_path = self.app_home / "training_scheduler_state.json"
        self.store = store
        self.settings = settings
        self.start_training_fn = start_training_fn
        self.cancel_job_fn = cancel_job_fn
        self.get_live_metrics_fn = get_live_metrics_fn
        self.poll_interval_seconds = max(0.02, min(30.0, float(poll_interval_seconds)))

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._shutdown_event = threading.Event()
        self._skip_requested = False
        self._thread: threading.Thread | None = None
        self.copilot_supervisor = CopilotSequenceSupervisor(
            app_home=self.app_home,
            settings=self.settings,
            min_poll_interval_seconds=(0.0 if poll_interval_seconds < 1.0 else 30.0),
        )
        self._state = self._load_state()

    def _empty_active_state(self) -> dict[str, Any]:
        return {
            "status": "idle",
            "list_id": None,
            "list_name": None,
            "stop_requested": False,
            "current_index": -1,
            "current_job_id": None,
            "started_utc": None,
            "finished_utc": None,
            "last_completed_best_pt": None,
            "use_latest_best_pt": True,
            "stuck_timeout_minutes": 30.0,
            "shared_config": {},
            "items": [],
            "log": [],
        }

    def _load_state(self) -> dict[str, Any]:
        default_doc = {
            "lists": default_scheduler_lists(),
            "active": self._empty_active_state(),
        }
        if not self.state_path.exists() or is_link_or_reparse_point(self.state_path):
            return default_doc
        try:
            loaded = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                return default_doc
            lists = _sanitize_run_lists(loaded.get("lists"))
            active = loaded.get("active") if isinstance(loaded.get("active"), dict) else self._empty_active_state()
            # If the server restarted mid-queue, mark prior active queue interrupted rather than falsely running.
            if active.get("status") == "running":
                active["status"] = "interrupted"
                active["finished_utc"] = _utc_now_iso()
            return {"lists": lists, "active": {**self._empty_active_state(), **active}}
        except (OSError, ValueError):
            logger.debug("Could not load scheduler state; restoring defaults", exc_info=True)
            return default_doc

    def _save_state_locked(self) -> None:
        if is_link_or_reparse_point(self.state_path.parent) or is_link_or_reparse_point(self.state_path):
            return
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_name(f".{self.state_path.name}.{uuid.uuid4().hex}.tmp")
        try:
            tmp.write_text(json.dumps(self._state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.state_path)
        except OSError:
            logger.debug("Failed to persist training scheduler state", exc_info=True)
        finally:
            tmp.unlink(missing_ok=True)

    def _append_log_locked(self, message: str) -> None:
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        logs = self._state["active"].setdefault("log", [])
        logs.append(line)
        if len(logs) > 200:
            del logs[:-200]

    def find_latest_completed_best_pt(self) -> str | None:
        """Resolve the newest valid best.pt across the scheduler, SQLite completed jobs, and training output dir."""
        with self._lock:
            chained = self._state["active"].get("last_completed_best_pt")
            if isinstance(chained, str) and chained.strip():
                p_ch = Path(chained.strip())
                if is_regular_nonsymlink_file(p_ch) and p_ch.stat().st_size > 0:
                    return str(p_ch.resolve())
        try:
            proj = self.store.ensure_default_project() if hasattr(self.store, "ensure_default_project") else None
            pid = str(proj["id"]) if isinstance(proj, dict) and proj.get("id") else None
            if pid and hasattr(self.store, "list_jobs"):
                jobs = self.store.list_jobs(pid, limit=40, include_large_results=False)
                for j in jobs:
                    if not isinstance(j, dict) or j.get("kind") != "training" or j.get("status") != "completed":
                        continue
                    full_j = self.store.get_job(str(j["id"])) if hasattr(self.store, "get_job") else j
                    found = _extract_best_pt_from_job(full_j)
                    if found:
                        return found
        except Exception:
            logger.debug("SQLite latest best.pt lookup skipped", exc_info=True)

        # Fallback scan of configured TrainingOutputFolder (runs/obb), training_runs, and models/*_best.pt
        search_roots: list[Path] = []
        try:
            all_cfg = self.settings.get() if self.settings is not None else {}
            tr_cfg = all_cfg.get("TRAINING") if isinstance(all_cfg, dict) else {}
            paths_cfg = all_cfg.get("PATHS") if isinstance(all_cfg, dict) else {}
            for raw_dir in (
                (tr_cfg.get("Project") if isinstance(tr_cfg, dict) else None),
                (paths_cfg.get("TrainingOutputFolder") if isinstance(paths_cfg, dict) else None),
                (paths_cfg.get("RunsFolder") if isinstance(paths_cfg, dict) else None),
            ):
                if isinstance(raw_dir, str) and raw_dir.strip():
                    p_r = Path(raw_dir.strip()).expanduser()
                    search_roots.append(p_r)
                    search_roots.append(p_r / "obb")
                    search_roots.append(p_r / "runs" / "obb")
        except Exception:
            logger.debug("Settings TrainingOutputFolder lookup skipped", exc_info=True)
        search_roots.extend([
            self.app_home / "runs" / "obb",
            self.app_home / "Files" / "runs" / "obb",
            self.app_home / "training_runs",
        ])

        newest_pt: tuple[int, str] | None = None
        seen_roots: set[str] = set()
        for root_dir in search_roots:
            rk = os.path.normcase(str(root_dir))
            if rk in seen_roots or not root_dir.is_dir() or is_link_or_reparse_point(root_dir):
                continue
            seen_roots.add(rk)
            try:
                for run_entry in root_dir.iterdir():
                    if not run_entry.is_dir() or is_link_or_reparse_point(run_entry):
                        continue
                    # Do not promote a cancelled/failed/in-progress run's incidental weights.
                    run_metadata = run_entry / "run_metadata.json"
                    if run_metadata.exists():
                        try:
                            if not is_regular_nonsymlink_file(run_metadata):
                                continue
                            metadata = json.loads(run_metadata.read_text(encoding="utf-8"))
                            if not isinstance(metadata, dict) or metadata.get("status") != "completed":
                                continue
                        except (OSError, ValueError):
                            continue
                    cands = [run_entry / "weights" / "best.pt", run_entry / "best.pt"]
                    for cand in cands:
                        if is_regular_nonsymlink_file(cand) and cand.stat().st_size > 0:
                            mtime_ns = int(cand.stat().st_mtime_ns)
                            if newest_pt is None or mtime_ns > newest_pt[0]:
                                newest_pt = (mtime_ns, str(cand.resolve()))
            except OSError:
                continue

        models_dir = self.app_home / "models"
        if models_dir.is_dir() and not is_link_or_reparse_point(models_dir):
            try:
                for mf in models_dir.iterdir():
                    if is_regular_nonsymlink_file(mf) and mf.name.lower().endswith("_best.pt") and mf.stat().st_size > 0:
                        mtime_ns = int(mf.stat().st_mtime_ns)
                        if newest_pt is None or mtime_ns > newest_pt[0]:
                            newest_pt = (mtime_ns, str(mf.resolve()))
            except OSError:
                logger.debug("Models directory best.pt scan skipped", exc_info=True)
        return newest_pt[1] if newest_pt is not None else None

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            lists_copy = json.loads(json.dumps(self._state["lists"]))
            active_copy = json.loads(json.dumps(self._state["active"]))
        latest_pt = self.find_latest_completed_best_pt()
        return {
            "lists": lists_copy,
            "active": active_copy,
            "latest_best_pt": latest_pt,
            "copilot": self.copilot_supervisor.get_snapshot(),
        }

    def intervene_copilot(self, *, reason: str = "Operator requested manual control.") -> dict[str, Any]:
        """Explicit Human Intervention: hand Sequence control back from Copilot to operator."""
        with self._lock:
            self._append_log_locked(f"[HUMAN INTERVENTION] {reason} Copilot autonomous control released.")
            self._save_state_locked()
        self.copilot_supervisor.intervene_human(reason=reason)
        return self.get_status()

    def resume_copilot(self) -> dict[str, Any]:
        """Re-engage Autonomous Copilot ownership on the active Sequence session."""
        with self._lock:
            self._append_log_locked("[COPILOT] Autonomous Copilot control re-engaged.")
            self._save_state_locked()
        self.copilot_supervisor.resume_copilot()
        return self.get_status()

    def save_lists(self, lists_payload: list[dict[str, Any]]) -> dict[str, Any]:
        clean = _sanitize_run_lists(lists_payload)
        with self._lock:
            self._state["lists"] = clean
            self._save_state_locked()
        return self.get_status()

    def add_run(
        self,
        item_payload: dict[str, Any],
        *,
        list_id: str | None = None,
        append_to_active: bool = True,
        save_to_list: bool = True,
    ) -> dict[str, Any]:
        """Dynamically append a run to the active running sequence queue and/or a saved sequential list."""
        if not isinstance(item_payload, dict):
            raise ValueError("Provide a run item dictionary to add to the sequential scheduler.")
        with self._lock:
            act = self._state["active"]
            is_active_running = act.get("status") == "running"
            next_idx = len(act.get("items") or []) if is_active_running else 0
            sanitized = _sanitize_run_item(item_payload, next_idx)
            appended_active = False
            saved_list_id: str | None = None

            if append_to_active and is_active_running:
                if len(act["items"]) >= 50:
                    raise ValueError("Active sequential queue has reached the maximum of 50 runs.")
                active_entry = {
                    **sanitized,
                    "status": "pending",
                    "job_id": None,
                    "run_name": None,
                    "best_pt": None,
                    "chained_from_pt": None,
                    "started_utc": None,
                    "ended_utc": None,
                    "error": None,
                }
                act["items"].append(active_entry)
                appended_active = True
                self._append_log_locked(
                    f"[QUEUE] Dynamically added Run #{len(act['items'])} '{sanitized['label']}' "
                    f"(tech={sanitized['technology_filter']}, epochs={sanitized['epochs']}) to active sequence."
                )

            if save_to_list:
                target_lid = str(list_id or (act.get("list_id") if is_active_running else "") or "").strip()
                target_list = next((lst for lst in self._state["lists"] if lst.get("id") == target_lid), None)
                if target_list is None and self._state["lists"]:
                    target_list = self._state["lists"][0]
                if target_list is not None:
                    cur_items = list(target_list.get("items") or [])
                    if len(cur_items) < 50:
                        cur_items.append(sanitized)
                        target_list["items"] = cur_items
                        saved_list_id = str(target_list.get("id") or "")

            if not appended_active and saved_list_id is None:
                raise ValueError("No active sequential queue or saved run list available to append run.")
            self._save_state_locked()

        snap = self.get_status()
        snap["added_item"] = sanitized
        snap["appended_to_active"] = appended_active
        snap["saved_to_list_id"] = saved_list_id
        return snap

    def start(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("Invalid scheduler start payload.")
        dataset_parent = str(payload.get("dataset_parent") or "").strip()
        if not dataset_parent:
            raise ValueError("Select a Dataset parent folder before starting the Run Scheduler.")
        ds_path = Path(dataset_parent).expanduser()
        if is_link_or_reparse_point(ds_path) or not ds_path.is_dir():
            raise ValueError(f"Dataset parent folder does not exist or is not a regular directory: {dataset_parent}")
        dataset_parent = str(ds_path.resolve())
        raw_items = payload.get("items")
        list_id = str(payload.get("list_id") or "").strip() or None
        list_name = str(payload.get("list_name") or "").strip() or None

        with self._lock:
            if self._thread is not None and self._thread.is_alive() and self._state["active"].get("status") == "running":
                raise RuntimeError("A scheduled multi-run training queue is already running.")
            if not isinstance(raw_items, list) or not raw_items:
                matched = next((lst for lst in self._state["lists"] if lst["id"] == list_id), None)
                if matched is None:
                    raise ValueError("Provide at least one training run in the scheduler list.")
                raw_items = matched.get("items") or []
                list_name = list_name or matched.get("name")
            if not raw_items:
                raise ValueError("The selected scheduler list has no runs.")

            sanitized_items = [_sanitize_run_item(it, i) for i, it in enumerate(raw_items[:50])]
            try:
                stuck_mins = max(0.01, min(720.0, float(payload.get("stuck_timeout_minutes", 30.0))))
            except (TypeError, ValueError):
                stuck_mins = 30.0
            use_latest = bool(payload.get("use_latest_best_pt", True))
            try:
                val_frac = max(0.05, min(0.50, float(payload.get("validation_fraction", 0.2))))
            except (TypeError, ValueError):
                val_frac = 0.2
            try:
                val_period = max(1, min(50, int(payload.get("val_period") or 1)))
            except (TypeError, ValueError):
                val_period = 1
            try:
                imgsz_w = max(64, int(payload["imgsz_w"])) if payload.get("imgsz_w") not in (None, "") else None
            except (TypeError, ValueError):
                imgsz_w = None
            try:
                imgsz_h = max(64, int(payload["imgsz_h"])) if payload.get("imgsz_h") not in (None, "") else None
            except (TypeError, ValueError):
                imgsz_h = None
            shared_cfg = {
                "dataset_parent": dataset_parent,
                "validation_dataset_dir": str(payload.get("validation_dataset_dir") or "").strip() or None,
                "split_strategy": str(payload.get("split_strategy") or "source_folder").strip(),
                "validation_fraction": val_frac,
                "include_reviewed_missed_issues": bool(payload.get("include_reviewed_missed_issues", False)),
                "include_grayscale_mirrors": bool(payload.get("include_grayscale_mirrors", False)),
                "se_attention": bool(payload.get("se_attention", False)),
                "nwd_loss": bool(payload.get("nwd_loss", False)),
                "thermal_aug": bool(payload.get("thermal_aug", False)),
                "hotspot_mining": bool(payload.get("hotspot_mining", False)),
                "incomplete_label_ignore": bool(payload.get("incomplete_label_ignore", False)),
                "freeze_bn_stats": bool(payload.get("freeze_bn_stats", False)),
                "cuda_fast_kernels": bool(payload.get("cuda_fast_kernels", False)),
                "one_cycle_lr": bool(payload.get("one_cycle_lr", False)),
                "val_period": val_period,
                "imgsz_w": imgsz_w,
                "imgsz_h": imgsz_h,
            }
            if shared_cfg["split_strategy"] not in {"image", "source_folder", "testing_dataset"}:
                shared_cfg["split_strategy"] = "source_folder"

            queue_items = [
                {
                    **it,
                    "status": "pending",
                    "job_id": None,
                    "run_name": None,
                    "best_pt": None,
                    "chained_from_pt": None,
                    "started_utc": None,
                    "ended_utc": None,
                    "error": None,
                }
                for it in sanitized_items
            ]
            self._stop_event.clear()
            self._shutdown_event.clear()
            self._skip_requested = False
            self._state["active"] = {
                "status": "running",
                "list_id": list_id or f"adhoc-{uuid.uuid4().hex[:8]}",
                "list_name": list_name or "Scheduled Sequential Queue",
                "stop_requested": False,
                "current_index": 0,
                "current_job_id": None,
                "started_utc": _utc_now_iso(),
                "finished_utc": None,
                "last_completed_best_pt": self.find_latest_completed_best_pt() if use_latest else None,
                "use_latest_best_pt": use_latest,
                "stuck_timeout_minutes": stuck_mins,
                "shared_config": shared_cfg,
                "items": queue_items,
                "log": [],
            }
            copilot_auto = bool(payload.get("copilot_autonomous", True))
            if copilot_auto:
                first_tech = str(queue_items[0].get("technology_filter") or "poly")
                self.copilot_supervisor.attach_session(
                    list_id=self._state["active"]["list_id"],
                    list_name=self._state["active"]["list_name"],
                    initial_technology=first_tech,
                    initial_champion_pt=self._state["active"].get("last_completed_best_pt"),
                    target_map50=float(payload.get("target_map50", 0.85) or 0.85),
                    target_map50_95=float(payload.get("target_map50_95", 0.60) or 0.60),
                    technology_track=payload.get("technology_track") if isinstance(payload.get("technology_track"), list) else ["poly", "thin_film"],
                )
            self._append_log_locked(
                f"Started one-time Run Scheduler '{self._state['active']['list_name']}' "
                f"({len(queue_items)} run(s), auto-best.pt={'ON' if use_latest else 'OFF'}, "
                f"stuck watchdog={stuck_mins:g} min)."
            )
            self._save_state_locked()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="heliorise-training-scheduler",
                daemon=True,
            )
            self._thread.start()
        return self.get_status()

    def stop(self, *, cancel_active_job: bool = False) -> dict[str, Any]:
        active_job_to_cancel: str | None = None
        with self._lock:
            act = self._state["active"]
            if act.get("status") != "running":
                return self.get_status()
            act["stop_requested"] = True
            self._stop_event.set()
            if cancel_active_job and act.get("current_job_id"):
                active_job_to_cancel = str(act["current_job_id"])
                self._append_log_locked(f"Stop requested: cancelling active job {active_job_to_cancel[:10]} and halting queue.")
            else:
                self._append_log_locked("Stop requested: queue will stop after the current run finishes.")
            self._save_state_locked()
        if active_job_to_cancel:
            try:
                self.cancel_job_fn(active_job_to_cancel)
            except Exception as exc:
                logger.warning("Scheduler stop cancel_job failed for %s: %s", active_job_to_cancel, exc)
        return self.get_status()

    def skip_current(self) -> dict[str, Any]:
        active_job_to_cancel: str | None = None
        with self._lock:
            act = self._state["active"]
            if act.get("status") != "running":
                return self.get_status()
            self._skip_requested = True
            if act.get("current_job_id"):
                active_job_to_cancel = str(act["current_job_id"])
                self._append_log_locked(f"Skip requested: stopping current job {active_job_to_cancel[:10]} and advancing to next run.")
                self._save_state_locked()
        if active_job_to_cancel:
            try:
                self.cancel_job_fn(active_job_to_cancel)
            except Exception as exc:
                logger.warning("Scheduler skip cancel_job failed for %s: %s", active_job_to_cancel, exc)
        return self.get_status()

    def shutdown(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        self._shutdown_event.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)

    def _build_train_request(self, item: dict[str, Any], shared: dict[str, Any], chained_pt: str | None) -> TrainRequest:
        params: dict[str, Any] = {}
        eff_base = item.get("base_model_override") or chained_pt
        if eff_base:
            params["FineTune"] = True
            params["BaseModel"] = str(eff_base)
            params["ResumeFromLast"] = False
        if item.get("lr0") is not None:
            params["LR0"] = float(item["lr0"])
        if item.get("freeze") is not None:
            params["Freeze"] = int(item["freeze"])
        if item.get("optimizer"):
            params["Optimizer"] = str(item["optimizer"])
        if item.get("lrf") is not None:
            params["LR_Final"] = float(item["lrf"])
        if item.get("warmup_epochs") is not None:
            params["Warmup_Epochs"] = float(item["warmup_epochs"])
        if item.get("patience") is not None:
            params["Patience"] = int(item["patience"])
        if item.get("cls") is not None:
            params["Cls"] = float(item["cls"])
        if item.get("mosaic") is not None:
            params["Mosaic"] = float(item["mosaic"])
        if item.get("close_mosaic") is not None:
            params["Close_Mosaic"] = int(item["close_mosaic"])

        focus_cls = list(item.get("focus_classes") or [])
        seq_cls = bool(item.get("sequential_class_finetuning") and focus_cls)
        req_kwargs: dict[str, Any] = {
            "dataset_parent": shared["dataset_parent"],
            "validation_dataset_dir": shared.get("validation_dataset_dir"),
            "split_strategy": shared.get("split_strategy") or "source_folder",
            "validation_fraction": float(shared.get("validation_fraction", 0.2)),
            "technology_filter": (
                "crystalline_silicon" if str(item.get("technology_filter") or "").strip().casefold() in {"crystalline_silicon", "poly", "mono", "c_si"}
                else ("thin_film" if str(item.get("technology_filter") or "").strip().casefold() in {"thin_film", "thinfilm", "tf"} else "all")
            ),
            "epochs": int(item.get("epochs") or 20),
            "focus_classes": focus_cls if seq_cls else None,
            "sequential_class_finetuning": seq_cls,
            "sequential_tech_order": item.get("sequential_tech_order") or "none",
            "sequential_stage_epochs": int(item.get("epochs") or 20) if seq_cls else None,
            "sequential_consolidation_epochs": 0 if seq_cls else None,
            "sequential_stage_lr0": float(item["lr0"]) if (seq_cls and item.get("lr0") is not None) else None,
            "sequential_stage_freeze": int(item["freeze"]) if (seq_cls and item.get("freeze") is not None) else None,
            "focus_replay_fraction": float(item.get("focus_replay_fraction", 0.30)),
            "include_reviewed_missed_issues": bool(shared.get("include_reviewed_missed_issues", False)),
            "include_grayscale_mirrors": bool(shared.get("include_grayscale_mirrors", False)),
            "se_attention": bool(shared.get("se_attention", False)),
            "nwd_loss": bool(shared.get("nwd_loss", False)),
            "thermal_aug": bool(shared.get("thermal_aug", False)),
            "hotspot_mining": bool(shared.get("hotspot_mining", False)),
            "incomplete_label_ignore": bool(shared.get("incomplete_label_ignore", False)),
            "freeze_bn_stats": bool(shared.get("freeze_bn_stats", False)),
            "cuda_fast_kernels": bool(shared.get("cuda_fast_kernels", False)),
            "one_cycle_lr": bool(shared.get("one_cycle_lr", False)),
            "val_period": int(shared.get("val_period") or 1),
            "imgsz_w": shared.get("imgsz_w"),
            "imgsz_h": shared.get("imgsz_h"),
            "params": params or None,
        }
        return TrainRequest.model_validate(req_kwargs)

    def _progress_signature(self, job_doc: dict[str, Any]) -> tuple[Any, ...]:
        pr = job_doc.get("progress") if isinstance(job_doc.get("progress"), dict) else {}
        live_ep = None
        live_stage = None
        batch_progress = None
        # The worker's atomic telemetry advances within epochs even when the DB snapshot does not.
        run_dir = pr.get("run_dir")
        if isinstance(run_dir, str) and run_dir:
            try:
                folder = Path(run_dir)
                telemetry = folder / "live_metrics.json"
                if not is_link_or_reparse_point(folder) and is_regular_nonsymlink_file(telemetry) and telemetry.stat().st_size <= 1024 * 1024:
                    live = json.loads(telemetry.read_text(encoding="utf-8"))
                    if isinstance(live, dict):
                        stage = live.get("stage")
                        batch_progress = (live.get("epoch"), live.get("batch"), stage.get("index") if isinstance(stage, dict) else None)
            except (OSError, ValueError, TypeError):
                logger.debug("Scheduler batch telemetry unavailable", exc_info=True)
        if callable(self.get_live_metrics_fn):
            try:
                lm = self.get_live_metrics_fn() or {}
                if lm.get("job_id") in (None, job_doc.get("id"), job_doc.get("job_id")):
                    live_ep = lm.get("current_epoch") or lm.get("epoch")
                    live_stage = lm.get("stage_index") or lm.get("current_stage")
            except Exception:
                logger.debug("Scheduler live metrics probe skipped", exc_info=True)
        return (
            str(job_doc.get("status") or ""),
            str(job_doc.get("phase") or ""),
            str(job_doc.get("message") or ""),
            str(job_doc.get("updated_at") or ""),
            pr.get("epoch"),
            pr.get("percent"),
            pr.get("current"),
            live_ep,
            live_stage,
            batch_progress,
        )

    def _run_loop(self) -> None:
        try:
            idx = 0
            while True:
                with self._lock:
                    act = self._state["active"]
                    total_runs = len(act["items"])
                    if idx >= total_runs:
                        break
                    if act.get("stop_requested") or self._stop_event.is_set():
                        for rem_i in range(idx, total_runs):
                            if act["items"][rem_i]["status"] == "pending":
                                act["items"][rem_i]["status"] = "skipped"
                        act["status"] = "stopped"
                        act["current_job_id"] = None
                        act["finished_utc"] = _utc_now_iso()
                        self._append_log_locked("Scheduler stopped by user request.")
                        self._save_state_locked()
                        return
                    self._skip_requested = False
                    act["current_index"] = idx
                    item = dict(act["items"][idx])
                    shared = dict(act["shared_config"])
                    stuck_timeout_sec = max(0.5, float(act.get("stuck_timeout_minutes", 30.0)) * 60.0)
                    use_latest_global = bool(act.get("use_latest_best_pt", True))

                chained_pt: str | None = None
                if use_latest_global and item.get("use_latest_best_pt", True) and not item.get("base_model_override"):
                    chained_pt = self.find_latest_completed_best_pt()
                copilot_prep = self.copilot_supervisor.prepare_run_overrides(item, chained_pt=chained_pt)
                if copilot_prep.get("applied"):
                    c_cfg = copilot_prep.get("config") or {}
                    c_hp = copilot_prep.get("hyperparameters") or {}
                    if c_cfg.get("base_checkpoint"):
                        chained_pt = str(c_cfg["base_checkpoint"])
                    if c_hp.get("epochs"):
                        item["epochs"] = int(c_hp["epochs"])
                    if c_hp.get("lr0"):
                        item["lr0"] = float(c_hp["lr0"])
                    if c_hp.get("optimizer"):
                        item["optimizer"] = str(c_hp["optimizer"])
                    if c_hp.get("lrf") is not None:
                        item["lrf"] = float(c_hp["lrf"])
                    if c_hp.get("warmup_epochs") is not None:
                        item["warmup_epochs"] = float(c_hp["warmup_epochs"])
                    if c_hp.get("patience") is not None:
                        item["patience"] = int(c_hp["patience"])
                    if c_hp.get("cls") is not None:
                        item["cls"] = float(c_hp["cls"])
                    if c_hp.get("mosaic") is not None:
                        item["mosaic"] = float(c_hp["mosaic"])
                    if c_hp.get("close_mosaic") is not None:
                        item["close_mosaic"] = int(c_hp["close_mosaic"])
                    if c_hp.get("val_period"):
                        shared["val_period"] = int(c_hp["val_period"])
                    if c_cfg.get("focus_classes"):
                        item["focus_classes"] = list(c_cfg["focus_classes"])

                with self._lock:
                    cur_it = self._state["active"]["items"][idx]
                    cur_it["status"] = "running"
                    cur_it["started_utc"] = _utc_now_iso()
                    cur_it["chained_from_pt"] = item.get("base_model_override") or chained_pt
                    self._append_log_locked(
                        f"Run {idx + 1}/{total_runs} '{item['label']}' starting "
                        f"(tech={item['technology_filter']}, epochs={item['epochs']}"
                        + (f", focus={item['focus_classes']}" if item.get("focus_classes") else "")
                        + (f", weights={Path(cur_it['chained_from_pt']).name}" if cur_it.get("chained_from_pt") else ", fresh weights")
                        + ")…"
                    )
                    self._save_state_locked()

                # Dispatch with brief retry if previous worker is still releasing GPU lock
                launch_res: dict[str, Any] | None = None
                launch_err: str | None = None
                deadline_busy = time.monotonic() + min(120.0, max(5.0, stuck_timeout_sec))
                while not self._stop_event.is_set():
                    try:
                        req_obj = self._build_train_request(item, shared, chained_pt)
                        launch_res = self.start_training_fn(req_obj)
                        launch_err = None
                        break
                    except Exception as exc:
                        status_code = getattr(exc, "status_code", None)
                        detail = str(getattr(exc, "detail", exc))
                        if status_code == 409 and time.monotonic() < deadline_busy:
                            time.sleep(min(1.0, self.poll_interval_seconds))
                            continue
                        launch_err = detail
                        break

                if launch_err is not None or not isinstance(launch_res, dict) or not launch_res.get("job_id"):
                    with self._lock:
                        cur_it = self._state["active"]["items"][idx]
                        cur_it["status"] = "failed"
                        cur_it["error"] = launch_err or "Training launch returned no job_id."
                        cur_it["ended_utc"] = _utc_now_iso()
                        self._append_log_locked(f"Run {idx + 1}/{total_runs} failed to launch ({cur_it['error']}); advancing to next run.")
                        self._save_state_locked()
                    idx += 1
                    continue

                job_id = str(launch_res["job_id"])
                run_name = str(launch_res.get("run_name") or "") or None
                with self._lock:
                    self._state["active"]["current_job_id"] = job_id
                    self._state["active"]["items"][idx]["job_id"] = job_id
                    self._state["active"]["items"][idx]["run_name"] = run_name
                    self._append_log_locked(f"Run {idx + 1}/{total_runs} active: job {job_id[:10]}.")
                    self._save_state_locked()

                # Poll active job until terminal state OR stuck-run timeout triggers auto-stop & advance
                last_sig: tuple[Any, ...] | None = None
                last_advance_mono = time.monotonic()
                stuck_triggered = False

                while True:
                    job_doc = (
                        self.store.get_job_status(job_id)
                        if hasattr(self.store, "get_job_status")
                        else self.store.get_job(job_id)
                    )
                    if not isinstance(job_doc, dict):
                        with self._lock:
                            cur_it = self._state["active"]["items"][idx]
                            cur_it["status"] = "failed"
                            cur_it["error"] = "Training job record disappeared."
                            cur_it["ended_utc"] = _utc_now_iso()
                            self._state["active"]["current_job_id"] = None
                            self._save_state_locked()
                        break

                    j_status = str(job_doc.get("status") or "").strip().lower()
                    j_phase = str(job_doc.get("phase") or "").strip().lower()
                    if j_status in {"completed", "failed", "cancelled", "interrupted"}:
                        full_job = self.store.get_job(job_id) if hasattr(self.store, "get_job") else job_doc
                        best_pt = _extract_best_pt_from_job(full_job) if j_status == "completed" else None
                        with self._lock:
                            cur_it = self._state["active"]["items"][idx]
                            if stuck_triggered:
                                cur_it["status"] = "stuck_stopped"
                                cur_it["error"] = f"Auto-stopped after stalling for {self._state['active']['stuck_timeout_minutes']:g} min."
                            elif self._skip_requested:
                                cur_it["status"] = "skipped"
                                cur_it["error"] = "Skipped by user."
                            else:
                                cur_it["status"] = j_status
                                if j_status != "completed":
                                    cur_it["error"] = str(job_doc.get("error") or job_doc.get("message") or j_status)
                            cur_it["best_pt"] = best_pt
                            cur_it["ended_utc"] = _utc_now_iso()
                            self._state["active"]["current_job_id"] = None
                            if best_pt:
                                self._state["active"]["last_completed_best_pt"] = best_pt
                            self._append_log_locked(
                                f"Run {idx + 1}/{total_runs} finished with status '{cur_it['status']}'"
                                + (f" · saved best.pt -> {Path(best_pt).name}" if best_pt else "")
                                + "."
                            )
                            self._save_state_locked()
                        if j_status == "completed":
                            full_res = (full_job or {}).get("result") if isinstance((full_job or {}).get("result"), dict) else {}
                            m_series = _extract_val_map_series(full_res.get("metrics") if isinstance(full_res, dict) else None)
                            cand_m50 = m_series[-1][1] if m_series else None
                            cand_m95 = m_series[-1][2] if m_series else None
                            c_out = self.copilot_supervisor.on_run_completed(
                                technology=item.get("technology_filter"),
                                candidate_best_pt=best_pt,
                                map50=cand_m50,
                                map50_95=cand_m95,
                                run_name=run_name,
                                job_id=job_id,
                            )
                            if c_out.get("applied"):
                                with self._lock:
                                    if c_out.get("champion_best_pt"):
                                        self._state["active"]["last_completed_best_pt"] = c_out["champion_best_pt"]
                                    if c_out.get("transition_decision"):
                                        self._append_log_locked(f"[COPILOT] {c_out['transition_decision']['reasoning']}")
                                    if c_out.get("stop_pipeline"):
                                        self._state["active"]["stop_requested"] = True
                                        self._append_log_locked(f"[COPILOT] {c_out['stop_decision']['reasoning']}")
                                    self._save_state_locked()
                        break

                    # Check progress advancement for stuck watchdog (never trigger while explicitly paused!)
                    is_paused = j_phase in {"paused", "pause_requested"} or str(
                        (job_doc.get("progress") or {}).get("pause_state") or ""
                    ).strip().lower() == "paused"
                    sig = self._progress_signature(job_doc)
                    now_m = time.monotonic()
                    if is_paused or last_sig is None or sig != last_sig:
                        last_sig = sig
                        last_advance_mono = now_m
                    elif not stuck_triggered and (now_m - last_advance_mono) >= stuck_timeout_sec:
                        stuck_triggered = True
                        with self._lock:
                            self._append_log_locked(
                                f"[WATCHDOG] Run {idx + 1}/{total_runs} (job {job_id[:10]}) stuck with no progress for "
                                f"{self._state['active']['stuck_timeout_minutes']:g} min — auto-stopping and advancing to next run."
                            )
                            self._save_state_locked()
                        try:
                            self.cancel_job_fn(job_id)
                        except Exception as exc:
                            logger.warning("Watchdog cancel_job failed for %s: %s", job_id, exc)
                            # Break cleanly so scheduler still advances even if cancel raises
                            with self._lock:
                                cur_it = self._state["active"]["items"][idx]
                                cur_it["status"] = "stuck_stopped"
                                cur_it["error"] = f"Stuck auto-stop error: {exc}"
                                cur_it["ended_utc"] = _utc_now_iso()
                                self._state["active"]["current_job_id"] = None
                                self._save_state_locked()
                            break

                    if not stuck_triggered and callable(self.get_live_metrics_fn):
                        try:
                            live_snap = self.get_live_metrics_fn()
                            c_eval = self.copilot_supervisor.evaluate_live_metrics(live_snap, job_id=job_id, run_name=run_name)
                            if c_eval.get("should_abort"):
                                stuck_triggered = True
                                with self._lock:
                                    self._append_log_locked(f"[COPILOT ABORT] {c_eval['decision']['reasoning']}")
                                    self._save_state_locked()
                                self.cancel_job_fn(job_id)
                        except Exception as exc:
                            logger.debug("Copilot live metrics check skipped: %s", exc)
                    if self._shutdown_event.wait(self.poll_interval_seconds):
                        return
                idx += 1

            with self._lock:
                act = self._state["active"]
                if act.get("status") == "running":
                    act["status"] = "completed"
                    act["current_job_id"] = None
                    act["finished_utc"] = _utc_now_iso()
                    done_ok = sum(1 for it in act["items"] if it["status"] == "completed")
                    self._append_log_locked(
                        f"One-time Run Scheduler complete: {done_ok}/{len(act['items'])} run(s) completed."
                    )
                    self._save_state_locked()
        except Exception as exc:
            logger.exception("TrainingSchedulerService loop encountered unexpected error")
            with self._lock:
                act = self._state["active"]
                act["status"] = "failed"
                act["current_job_id"] = None
                act["finished_utc"] = _utc_now_iso()
                self._append_log_locked(f"Scheduler halted with error: {exc}")
                self._save_state_locked()
