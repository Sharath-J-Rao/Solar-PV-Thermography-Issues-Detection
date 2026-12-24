"""Autonomous AI Copilot Sequence & Multi-Tech Training Supervisor (`HR-118`).

Automatically attaches on Sequence (`Run Scheduler`) start (`copilot_control_active=True`)
and persists session ownership, champion checkpoints, decision history, and daily Gemini
Helium / Gemini 3.5 Flash Lite RPD quotas in `run_ledger.json` so browser disconnects or
reloads never interrupt unattended AFK multi-tech (`poly` -> `thin_film`) orchestration.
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

logger = logging.getLogger(__name__)

VALID_COPILOT_ACTIONS = frozenset({
    "configure_next_run",
    "override_hyperparameters",
    "abort_current_run",
    "promote_or_revert",
    "transition_technology",
    "stop_pipeline",
})
VALID_RUN_MODES = frozenset({"standard", "sequential", "consolidation"})
VALID_FINETUNE_OPTIMIZERS = frozenset({"SGD", "AdamW"})
TECH_CANONICAL_TO_TRACK = {
    "crystalline_silicon": "poly",
    "poly": "poly",
    "thin_film": "thin_film",
    "thinfilm": "thin_film",
}
TECH_TRACK_TO_FILTER = {
    "poly": "crystalline_silicon",
    "thin_film": "thin_film",
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _utc_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _clamp_float(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        f = float(val)
        if f != f:  # NaN
            return default
        return max(lo, min(hi, f))
    except (TypeError, ValueError):
        return default


def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(round(float(val)))))
    except (TypeError, ValueError):
        return default


def normalize_tech_track(value: Any) -> str:
    raw = str(value or "poly").strip().casefold()
    return TECH_CANONICAL_TO_TRACK.get(raw, "poly")


def validate_hyperparameter_overrides(raw: dict[str, Any] | None, *, is_finetune: bool = True) -> dict[str, Any]:
    """Schema-validate and clamp Copilot hyperparameter overrides to safe production bounds."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    if "optimizer" in raw and raw["optimizer"] is not None:
        opt_raw = str(raw["optimizer"]).strip()
        opt_map = {"sgd": "SGD", "adamw": "AdamW"}
        opt_norm = opt_map.get(opt_raw.casefold())
        if opt_norm is None:
            # Never allow "auto" during fine-tuning; fail safe to AdamW
            opt_norm = "AdamW"
        out["optimizer"] = opt_norm
    elif is_finetune:
        out["optimizer"] = "AdamW"

    if "lr0" in raw and raw["lr0"] is not None:
        out["lr0"] = round(_clamp_float(raw["lr0"], 1e-5, 2e-3, 3e-4), 7)
    if "lrf" in raw and raw["lrf"] is not None:
        out["lrf"] = round(_clamp_float(raw["lrf"], 0.001, 1.0, 0.05), 5)
    if "warmup_epochs" in raw and raw["warmup_epochs"] is not None:
        out["warmup_epochs"] = round(_clamp_float(raw["warmup_epochs"], 0.0, 10.0, 1.5), 2)
    if "epochs" in raw and raw["epochs"] is not None:
        out["epochs"] = _clamp_int(raw["epochs"], 1, 300, 15)
    if "val_period" in raw and raw["val_period"] is not None:
        out["val_period"] = _clamp_int(raw["val_period"], 1, 20, 1)
    if "patience" in raw and raw["patience"] is not None:
        out["patience"] = _clamp_int(raw["patience"], 3, 100, 10)
    if "cls" in raw and raw["cls"] is not None:
        out["cls"] = round(_clamp_float(raw["cls"], 0.1, 2.0, 0.5), 4)
    if "cls_pw" in raw and raw["cls_pw"] is not None:
        out["cls_pw"] = round(_clamp_float(raw["cls_pw"], 0.25, 4.0, 1.0), 4)
    if "mosaic" in raw and raw["mosaic"] is not None:
        out["mosaic"] = round(_clamp_float(raw["mosaic"], 0.0, 1.0, 0.25), 4)
    if "close_mosaic" in raw and raw["close_mosaic"] is not None:
        out["close_mosaic"] = _clamp_int(raw["close_mosaic"], 0, 50, 5)
    if "consolidation_epochs" in raw and raw["consolidation_epochs"] is not None:
        out["consolidation_epochs"] = _clamp_int(raw["consolidation_epochs"], 0, 100, 5)
    return out


def validate_copilot_action(action: str, payload: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """Validate an autonomous Copilot lifecycle action against strict schema bounds."""
    act = str(action or "").strip()
    if act not in VALID_COPILOT_ACTIONS:
        raise ValueError(f"Unsupported autonomous Copilot action: {action!r}")
    data = dict(payload) if isinstance(payload, dict) else {}

    if act == "configure_next_run":
        run_mode = str(data.get("run_mode") or "standard").strip().lower()
        if run_mode not in VALID_RUN_MODES:
            run_mode = "standard"
        replay_f = round(_clamp_float(data.get("replay_fraction", 0.15), 0.0, 0.50, 0.15), 4)
        val_counts = data.get("val_class_counts") if isinstance(data.get("val_class_counts"), dict) else {}
        raw_focus = data.get("focus_classes") if isinstance(data.get("focus_classes"), list) else []
        kept_focus: list[int] = []
        skipped_zero_val: list[int] = []
        for raw_cid in raw_focus:
            try:
                cid = int(raw_cid)
            except (TypeError, ValueError):
                continue
            if not (0 <= cid < 41):
                continue
            vc = val_counts.get(str(cid), val_counts.get(cid))
            if vc is not None and int(vc) <= 0:
                if cid not in skipped_zero_val:
                    skipped_zero_val.append(cid)
                continue
            if cid not in kept_focus:
                kept_focus.append(cid)
        clean = {
            "base_checkpoint": str(data.get("base_checkpoint") or "").strip() or None,
            "run_mode": run_mode,
            "focus_classes": kept_focus,
            "skipped_zero_val_classes": skipped_zero_val,
            "replay_fraction": replay_f,
        }
        return act, clean

    if act == "override_hyperparameters":
        return act, validate_hyperparameter_overrides(data, is_finetune=bool(data.get("is_finetune", True)))

    if act == "abort_current_run":
        return act, {
            "reason": str(data.get("reason") or "Validation metrics degraded over consecutive epochs.")[:400],
            "consecutive_degrading_epochs": _clamp_int(data.get("consecutive_degrading_epochs", 2), 1, 50, 2),
        }

    if act == "promote_or_revert":
        return act, {
            "decision": "promote" if str(data.get("decision") or "").lower() == "promote" else "revert",
            "technology": normalize_tech_track(data.get("technology")),
            "checkpoint": str(data.get("checkpoint") or "").strip() or None,
            "map50": round(_clamp_float(data.get("map50", 0.0), 0.0, 1.0, 0.0), 5),
            "map50_95": round(_clamp_float(data.get("map50_95", 0.0), 0.0, 1.0, 0.0), 5),
            "reason": str(data.get("reason") or "")[:400],
        }

    if act == "transition_technology":
        nxt = normalize_tech_track(data.get("next_technology") or "thin_film")
        return act, {
            "from_technology": normalize_tech_track(data.get("from_technology") or "poly"),
            "next_technology": nxt,
            "reason": str(data.get("reason") or "Technology target met or plateau reached.")[:400],
        }

    return act, {
        "reason": str(data.get("reason") or "All technologies met targets or plateau limits.")[:400],
    }


def _extract_val_map_series(live_metrics: dict[str, Any] | None) -> list[tuple[int, float, float]]:
    """Extract chronological (epoch, mAP50, mAP50_95) tuples from live metrics payload."""
    if not isinstance(live_metrics, dict):
        return []
    rows = live_metrics.get("rows")
    if not isinstance(rows, list):
        nested = live_metrics.get("metrics")
        rows = nested.get("rows") if isinstance(nested, dict) and isinstance(nested.get("rows"), list) else []
    series: list[tuple[int, float, float]] = []
    for idx, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            continue
        ep = _clamp_int(row.get("epoch", idx), 1, 10000, idx)
        m50 = row.get("metrics/mAP50(B)")
        if m50 is None:
            m50 = row.get("map50", row.get("mAP50"))
        m5095 = row.get("metrics/mAP50-95(B)")
        if m5095 is None:
            m5095 = row.get("map50_95", row.get("mAP50_95"))
        if m50 is None and m5095 is None:
            continue
        series.append((
            ep,
            _clamp_float(m50 if m50 is not None else 0.0, 0.0, 1.0, 0.0),
            _clamp_float(m5095 if m5095 is not None else 0.0, 0.0, 1.0, 0.0),
        ))
    return series


class CopilotSequenceSupervisor:
    """Server-persisted Autonomous Copilot Supervisor for Sequence-tab multi-tech training (`poly` -> `thin_film`)."""

    def __init__(
        self,
        *,
        app_home: Path,
        settings: Any = None,
        min_poll_interval_seconds: float = 30.0,
        plateau_limit: int = 2,
        degrade_abort_epochs: int = 2,
        llm_advisor_fn: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.app_home = Path(app_home)
        self.settings = settings
        self.min_poll_interval_seconds = max(0.0, float(min_poll_interval_seconds))
        self.plateau_limit = max(1, int(plateau_limit))
        self.degrade_abort_epochs = max(2, int(degrade_abort_epochs))
        self.llm_advisor_fn = llm_advisor_fn
        self._clock = clock_fn
        self._lock = threading.RLock()
        self._ledger_dir = self.app_home / "cache" / "training_scheduler"
        self._ledger_file = self._ledger_dir / "run_ledger.json"
        self._last_supervisor_poll_mono: float = 0.0
        self._state: dict[str, Any] = self._load_ledger()

    def _default_quota(self) -> dict[str, Any]:
        h_lim = _clamp_int(os.environ.get("SOLARPV_COPILOT_HELIUM_RPD", "50"), 1, 10000, 50)
        f_lim = _clamp_int(os.environ.get("SOLARPV_COPILOT_FLASH_LITE_RPD", "500"), 1, 50000, 500)
        return {
            "date_utc": _utc_today(),
            "max_polls_per_minute": 2,
            "min_poll_interval_seconds": self.min_poll_interval_seconds,
            "gemini_helium_rpd_limit": h_lim,
            "gemini_helium_used": 0,
            "gemini_helium_remaining": h_lim,
            "gemini_flash_lite_rpd_limit": f_lim,
            "gemini_flash_lite_used": 0,
            "gemini_flash_lite_remaining": f_lim,
        }

    def _default_state(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0.0",
            "copilot_control_active": False,
            "status": "idle",
            "session_id": None,
            "list_id": None,
            "list_name": None,
            "technology_track": ["poly", "thin_film"],
            "active_technology": "poly",
            "completed_technologies": [],
            "target_metrics": {"map50": 0.85, "map50_95": 0.60},
            "plateau_limit": self.plateau_limit,
            "plateau_counts": {"poly": 0, "thin_film": 0},
            "champions": {
                "poly": {"champion_best_pt": None, "map50": 0.0, "map50_95": 0.0, "run_name": None, "job_id": None, "updated_utc": None},
                "thin_film": {"champion_best_pt": None, "map50": 0.0, "map50_95": 0.0, "run_name": None, "job_id": None, "updated_utc": None},
            },
            "candidate": {"technology": "poly", "map50": 0.0, "map50_95": 0.0, "checkpoint": None, "run_name": None, "job_id": None, "epoch": 0},
            "quota": self._default_quota(),
            "latest_decision": None,
            "decision_history": [],
            "human_intervened_utc": None,
            "human_intervention_reason": None,
            "updated_utc": _utc_now_iso(),
        }

    def _load_ledger(self) -> dict[str, Any]:
        base = self._default_state()
        try:
            if not is_regular_nonsymlink_file(self._ledger_file):
                return base
            loaded = json.loads(self._ledger_file.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                return base
            for k in (
                "copilot_control_active", "status", "session_id", "list_id", "list_name",
                "technology_track", "active_technology", "completed_technologies",
                "target_metrics", "plateau_limit", "plateau_counts", "champions",
                "candidate", "quota", "latest_decision", "decision_history",
                "human_intervened_utc", "human_intervention_reason", "updated_utc",
            ):
                if k in loaded and loaded[k] is not None:
                    base[k] = loaded[k]
            self._roll_quota_day_locked(base)
        except Exception:
            logger.debug("Copilot run_ledger.json load fell back to fresh defaults", exc_info=True)
        return base

    def _roll_quota_day_locked(self, st: dict[str, Any]) -> None:
        q = st.get("quota")
        if not isinstance(q, dict) or q.get("date_utc") != _utc_today():
            st["quota"] = self._default_quota()
            return
        q["min_poll_interval_seconds"] = self.min_poll_interval_seconds
        q["gemini_helium_remaining"] = max(0, int(q.get("gemini_helium_rpd_limit", 50)) - int(q.get("gemini_helium_used", 0)))
        q["gemini_flash_lite_remaining"] = max(0, int(q.get("gemini_flash_lite_rpd_limit", 500)) - int(q.get("gemini_flash_lite_used", 0)))

    def _save_ledger_locked(self) -> None:
        self._roll_quota_day_locked(self._state)
        self._state["updated_utc"] = _utc_now_iso()
        try:
            if is_link_or_reparse_point(self.app_home):
                return
            self._ledger_dir.mkdir(parents=True, exist_ok=True)
            if is_link_or_reparse_point(self._ledger_dir) or is_link_or_reparse_point(self._ledger_file):
                return
            tmp = self._ledger_dir / f".run_ledger.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
            payload = (json.dumps(self._state, indent=2) + "\n").encode("utf-8")
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            fd = os.open(str(tmp), flags, 0o600)
            try:
                os.write(fd, payload)
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(str(tmp), str(self._ledger_file))
        except OSError:
            logger.warning("Failed to persist Copilot run_ledger.json", exc_info=True)

    def _consume_quota_locked(self, tier: str = "flash_lite") -> str:
        """Reserve 1 RPD unit from Gemini Helium or Flash Lite, falling back cleanly if exhausted."""
        self._roll_quota_day_locked(self._state)
        q = self._state["quota"]
        if tier == "helium" and int(q["gemini_helium_remaining"]) > 0:
            q["gemini_helium_used"] = int(q["gemini_helium_used"]) + 1
            q["gemini_helium_remaining"] = max(0, int(q["gemini_helium_rpd_limit"]) - int(q["gemini_helium_used"]))
            return "gemini-helium"
        if int(q["gemini_flash_lite_remaining"]) > 0:
            q["gemini_flash_lite_used"] = int(q["gemini_flash_lite_used"]) + 1
            q["gemini_flash_lite_remaining"] = max(0, int(q["gemini_flash_lite_rpd_limit"]) - int(q["gemini_flash_lite_used"]))
            return "gemini-3.5-flash-lite"
        return "local-deterministic-policy"

    def _record_decision_locked(self, action: str, params: dict[str, Any], reasoning: str, *, model_used: str) -> dict[str, Any]:
        act, clean_params = validate_copilot_action(action, params)
        entry = {
            "id": f"dec-{uuid.uuid4().hex[:8]}",
            "decided_utc": _utc_now_iso(),
            "action": act,
            "technology": self._state.get("active_technology", "poly"),
            "model_used": model_used,
            "reasoning": str(reasoning)[:600],
            "params": clean_params,
        }
        self._state["latest_decision"] = entry
        hist = self._state.setdefault("decision_history", [])
        hist.append(entry)
        if len(hist) > 100:
            del hist[:-100]
        return entry

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._roll_quota_day_locked(self._state)
            return json.loads(json.dumps(self._state))

    def attach_session(
        self,
        *,
        list_id: str | None,
        list_name: str | None,
        initial_technology: str = "poly",
        initial_champion_pt: str | None = None,
        target_map50: float = 0.85,
        target_map50_95: float = 0.60,
        technology_track: list[str] | None = None,
    ) -> dict[str, Any]:
        """Automatically attach and activate Autonomous Copilot ownership on Sequence start (zero clicks)."""
        with self._lock:
            track = [normalize_tech_track(t) for t in (technology_track or ["poly", "thin_film"])]
            track = list(dict.fromkeys(track)) or ["poly", "thin_film"]
            active_tech = normalize_tech_track(initial_technology) if initial_technology else track[0]
            if active_tech not in track:
                active_tech = track[0]
            self._state["copilot_control_active"] = True
            self._state["status"] = "autonomous_active"
            self._state["session_id"] = f"cseq-{uuid.uuid4().hex[:10]}"
            self._state["list_id"] = list_id
            self._state["list_name"] = list_name or "Sequence Training Session"
            self._state["technology_track"] = track
            self._state["active_technology"] = active_tech
            self._state["completed_technologies"] = []
            self._state["target_metrics"] = {
                "map50": round(_clamp_float(target_map50, 0.1, 0.99, 0.85), 4),
                "map50_95": round(_clamp_float(target_map50_95, 0.05, 0.99, 0.60), 4),
            }
            self._state["plateau_counts"] = {t: 0 for t in track}
            self._state["human_intervened_utc"] = None
            self._state["human_intervention_reason"] = None
            for t in track:
                self._state["champions"].setdefault(
                    t,
                    {"champion_best_pt": None, "map50": 0.0, "map50_95": 0.0, "run_name": None, "job_id": None, "updated_utc": None},
                )
            if initial_champion_pt and not self._state["champions"][active_tech].get("champion_best_pt"):
                self._state["champions"][active_tech]["champion_best_pt"] = initial_champion_pt
                self._state["champions"][active_tech]["updated_utc"] = _utc_now_iso()
            self._last_supervisor_poll_mono = 0.0
            self._record_decision_locked(
                "configure_next_run",
                {
                    "base_checkpoint": self._state["champions"][active_tech].get("champion_best_pt"),
                    "run_mode": "standard",
                    "focus_classes": [],
                    "replay_fraction": 0.15,
                },
                f"Autonomous Copilot took ownership of Sequence session '{self._state['list_name']}' "
                f"(track={' -> '.join(track)}, active={active_tech}, <=2 polls/min).",
                model_used="local-deterministic-policy",
            )
            self._save_ledger_locked()
            return self.get_snapshot()

    def intervene_human(self, *, reason: str = "Operator requested manual control.") -> dict[str, Any]:
        """Explicit Human Intervention: cleanly hand ownership back to the operator immediately."""
        with self._lock:
            self._state["copilot_control_active"] = False
            self._state["status"] = "human_control"
            self._state["human_intervened_utc"] = _utc_now_iso()
            self._state["human_intervention_reason"] = str(reason or "Operator requested manual control.")[:300]
            self._save_ledger_locked()
            return self.get_snapshot()

    def resume_copilot(self) -> dict[str, Any]:
        """Allow operator to re-engage Autonomous Copilot ownership for the active session."""
        with self._lock:
            self._state["copilot_control_active"] = True
            self._state["status"] = "autonomous_active"
            self._state["human_intervention_reason"] = None
            self._save_ledger_locked()
            return self.get_snapshot()

    def can_poll_now(self) -> bool:
        """Enforce <= 2 supervisor polls per minute (>= 30s cadence)."""
        now_m = self._clock()
        if self.min_poll_interval_seconds <= 0.0:
            return True
        if self._last_supervisor_poll_mono <= 0.0:
            return True
        return (now_m - self._last_supervisor_poll_mono) >= self.min_poll_interval_seconds

    def prepare_run_overrides(
        self,
        item: dict[str, Any],
        *,
        chained_pt: str | None = None,
        val_class_counts: dict[Any, int] | None = None,
    ) -> dict[str, Any]:
        """Compute schema-validated autonomous run config + hyperparameter overrides before launching a run."""
        with self._lock:
            if not self._state.get("copilot_control_active"):
                return {"applied": False}
            item_tech = normalize_tech_track(item.get("technology_filter") or self._state.get("active_technology", "poly"))
            if str(item.get("technology_filter") or "").strip().casefold() in {"crystalline_silicon", "poly", "thin_film"}:
                self._state["active_technology"] = item_tech
            active_tech = self._state["active_technology"]
            champ_rec = self._state["champions"].get(active_tech) or {}
            chosen_pt = champ_rec.get("champion_best_pt") or item.get("base_model_override") or chained_pt

            is_seq = bool(item.get("sequential_class_finetuning"))
            raw_mode = "sequential" if is_seq else ("consolidation" if str(item.get("label") or "").lower().find("consolidat") >= 0 else "standard")
            _, cfg_clean = validate_copilot_action(
                "configure_next_run",
                {
                    "base_checkpoint": chosen_pt,
                    "run_mode": raw_mode,
                    "focus_classes": list(item.get("focus_classes") or []),
                    "val_class_counts": val_class_counts or {},
                    "replay_fraction": item.get("focus_replay_fraction", 0.15),
                },
            )
            is_finetune = bool(cfg_clean.get("base_checkpoint"))
            plateau_n = int((self._state.get("plateau_counts") or {}).get(active_tech, 0))
            default_lr0 = 0.00015 if plateau_n > 0 else (0.00025 if is_finetune else 0.0005)
            proposed_hp = {
                "is_finetune": is_finetune,
                "optimizer": item.get("optimizer") or "AdamW",
                "lr0": item.get("lr0") if item.get("lr0") is not None else default_lr0,
                "lrf": item.get("lrf", 0.05 if is_finetune else 0.01),
                "warmup_epochs": item.get("warmup_epochs", 1.5 if is_finetune else 3.0),
                "epochs": item.get("epochs", 15 if is_finetune else 60),
                "val_period": item.get("val_period", 1),
                "patience": item.get("patience", 10),
                "cls": item.get("cls", 0.5),
                "cls_pw": item.get("cls_pw", 1.0),
                "mosaic": item.get("mosaic", 0.25 if is_finetune else 0.5),
                "close_mosaic": item.get("close_mosaic", 5),
                "consolidation_epochs": item.get("sequential_consolidation_epochs") or 0,
            }
            model_used = self._consume_quota_locked("flash_lite")
            if callable(self.llm_advisor_fn) and model_used != "local-deterministic-policy":
                try:
                    advice = self.llm_advisor_fn({
                        "event": "prepare_run",
                        "technology": active_tech,
                        "champion": champ_rec,
                        "plateau_count": plateau_n,
                        "item": item,
                    })
                    if isinstance(advice, dict) and isinstance(advice.get("hyperparameters"), dict):
                        proposed_hp.update(advice["hyperparameters"])
                except Exception:
                    logger.debug("Optional LLM advisor hook fell back to bounded deterministic defaults", exc_info=True)
            _, hp_clean = validate_copilot_action("override_hyperparameters", proposed_hp)

            skip_note = (
                f" Auto-skipped 0-val focus classes {cfg_clean['skipped_zero_val_classes']}."
                if cfg_clean["skipped_zero_val_classes"]
                else ""
            )
            self._record_decision_locked(
                "override_hyperparameters",
                hp_clean,
                f"Configured {active_tech} ({cfg_clean['run_mode']}) with optimizer={hp_clean['optimizer']}, "
                f"lr0={hp_clean['lr0']}, val_period={hp_clean['val_period']}, "
                f"base={'champion' if chosen_pt else 'fresh'}.{skip_note}",
                model_used=model_used,
            )
            self._save_ledger_locked()
            return {
                "applied": True,
                "technology": active_tech,
                "technology_filter": TECH_TRACK_TO_FILTER.get(active_tech, "crystalline_silicon"),
                "config": cfg_clean,
                "hyperparameters": hp_clean,
            }

    def evaluate_live_metrics(self, live_metrics: dict[str, Any] | None, *, job_id: str | None = None, run_name: str | None = None) -> dict[str, Any]:
        """Poll live validation metrics at <= 2 polls/min and abort early on consecutive degradation/overfitting."""
        with self._lock:
            if not self._state.get("copilot_control_active"):
                return {"action": "noop", "throttled": False, "should_abort": False}
            if not self.can_poll_now():
                return {"action": "noop", "throttled": True, "should_abort": False}
            self._last_supervisor_poll_mono = self._clock()

            series = _extract_val_map_series(live_metrics)
            if not series:
                return {"action": "noop", "throttled": False, "should_abort": False}

            last_ep, last_m50, last_m5095 = series[-1]
            self._state["candidate"] = {
                "technology": self._state.get("active_technology", "poly"),
                "map50": round(last_m50, 5),
                "map50_95": round(last_m5095, 5),
                "checkpoint": None,
                "run_name": run_name,
                "job_id": job_id,
                "epoch": last_ep,
            }

            degrading_streak = 0
            for idx in range(len(series) - 1, 0, -1):
                _, cur_50, cur_95 = series[idx]
                _, prev_50, prev_95 = series[idx - 1]
                if (cur_50 + 1e-4) < prev_50 and (cur_95 + 1e-4) < prev_95:
                    degrading_streak += 1
                else:
                    break

            if degrading_streak >= self.degrade_abort_epochs:
                model_used = self._consume_quota_locked("helium")
                reason = (
                    f"Validation mAP@50 ({last_m50:.4f}) and mAP@50-95 ({last_m5095:.4f}) degraded for "
                    f"{degrading_streak} consecutive validated epochs (epoch {last_ep}); aborting early to prevent overfitting."
                )
                dec = self._record_decision_locked(
                    "abort_current_run",
                    {"reason": reason, "consecutive_degrading_epochs": degrading_streak},
                    reason,
                    model_used=model_used,
                )
                self._save_ledger_locked()
                return {"action": "abort_current_run", "throttled": False, "should_abort": True, "decision": dec}

            self._save_ledger_locked()
            return {"action": "continue", "throttled": False, "should_abort": False}

    def on_run_completed(
        self,
        *,
        technology: str | None,
        candidate_best_pt: str | None,
        map50: float | None,
        map50_95: float | None,
        run_name: str | None = None,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Promote improving candidate to champion or revert, then transition poly -> thin_film or stop pipeline."""
        with self._lock:
            if not self._state.get("copilot_control_active"):
                return {"applied": False, "action": "noop", "stop_pipeline": False}

            tech = normalize_tech_track(technology or self._state.get("active_technology", "poly"))
            self._state["active_technology"] = tech
            m50 = _clamp_float(map50 if map50 is not None else 0.0, 0.0, 1.0, 0.0)
            m95 = _clamp_float(map50_95 if map50_95 is not None else 0.0, 0.0, 1.0, 0.0)
            champ = self._state["champions"].setdefault(
                tech,
                {"champion_best_pt": None, "map50": 0.0, "map50_95": 0.0, "run_name": None, "job_id": None, "updated_utc": None},
            )
            self._state["candidate"] = {
                "technology": tech,
                "map50": round(m50, 5),
                "map50_95": round(m95, 5),
                "checkpoint": candidate_best_pt,
                "run_name": run_name,
                "job_id": job_id,
                "epoch": 0,
            }

            prev_50 = float(champ.get("map50") or 0.0)
            prev_95 = float(champ.get("map50_95") or 0.0)
            has_candidate_metrics = (map50 is not None) or (map50_95 is not None)
            seed_only_champion = (
                champ.get("job_id") is None and prev_50 <= 0.0 and prev_95 <= 0.0
            )
            improved = bool(candidate_best_pt) and (
                champ.get("champion_best_pt") is None
                or seed_only_champion
                or (not has_candidate_metrics)
                or m50 > prev_50 + 1e-4
                or (abs(m50 - prev_50) <= 1e-4 and m95 > prev_95 + 1e-4)
            )

            model_used = self._consume_quota_locked("helium")
            if improved:
                champ.update({
                    "champion_best_pt": candidate_best_pt,
                    "map50": round(m50, 5),
                    "map50_95": round(m95, 5),
                    "run_name": run_name,
                    "job_id": job_id,
                    "updated_utc": _utc_now_iso(),
                })
                self._state["plateau_counts"][tech] = 0
                promo_dec = self._record_decision_locked(
                    "promote_or_revert",
                    {
                        "decision": "promote",
                        "technology": tech,
                        "checkpoint": candidate_best_pt,
                        "map50": m50,
                        "map50_95": m95,
                        "reason": f"Promoted {tech} candidate (mAP50 {prev_50:.4f} -> {m50:.4f}, mAP50-95 {prev_95:.4f} -> {m95:.4f}).",
                    },
                    f"Promoted {tech} candidate to champion_best.pt (mAP50={m50:.4f}, mAP50-95={m95:.4f}).",
                    model_used=model_used,
                )
            else:
                self._state["plateau_counts"][tech] = int(self._state["plateau_counts"].get(tech, 0)) + 1
                promo_dec = self._record_decision_locked(
                    "promote_or_revert",
                    {
                        "decision": "revert",
                        "technology": tech,
                        "checkpoint": champ.get("champion_best_pt"),
                        "map50": m50,
                        "map50_95": m95,
                        "reason": f"Candidate did not beat {tech} champion ({m50:.4f} vs {prev_50:.4f}); reverted to champion_best.pt.",
                    },
                    f"Reverted {tech} run to champion_best.pt (plateau {self._state['plateau_counts'][tech]}/{self.plateau_limit}).",
                    model_used=model_used,
                )

            tgt = self._state.get("target_metrics") or {"map50": 0.85, "map50_95": 0.60}
            met_target = (float(champ.get("map50") or 0.0) >= float(tgt["map50"])) and (
                float(champ.get("map50_95") or 0.0) >= float(tgt["map50_95"])
            )
            hit_plateau = int(self._state["plateau_counts"].get(tech, 0)) >= int(self._state.get("plateau_limit", self.plateau_limit))
            transition_dec = None
            stop_dec = None

            if met_target or hit_plateau:
                done_techs = self._state.setdefault("completed_technologies", [])
                if tech not in done_techs:
                    done_techs.append(tech)
                track = list(self._state.get("technology_track") or ["poly", "thin_film"])
                remaining = [t for t in track if t not in done_techs]
                why = "target metrics met" if met_target else f"plateau circuit breaker ({self._state['plateau_counts'][tech]}/{self.plateau_limit})"
                if remaining:
                    nxt_tech = remaining[0]
                    self._state["active_technology"] = nxt_tech
                    transition_dec = self._record_decision_locked(
                        "transition_technology",
                        {"from_technology": tech, "next_technology": nxt_tech, "reason": f"{tech} finished ({why}); advancing to {nxt_tech}."},
                        f"Transitioning autonomously from {tech} to {nxt_tech} ({why}).",
                        model_used=self._consume_quota_locked("flash_lite"),
                    )
                else:
                    self._state["status"] = "completed"
                    stop_dec = self._record_decision_locked(
                        "stop_pipeline",
                        {"reason": f"All technologies ({', '.join(track)}) finished ({why})."},
                        f"Autonomous pipeline concluded cleanly: all technologies ({', '.join(track)}) finished.",
                        model_used=self._consume_quota_locked("flash_lite"),
                    )

            self._save_ledger_locked()
            return {
                "applied": True,
                "promoted": improved,
                "champion_best_pt": champ.get("champion_best_pt"),
                "promotion_decision": promo_dec,
                "transition_decision": transition_dec,
                "stop_decision": stop_dec,
                "next_technology": self._state.get("active_technology"),
                "stop_pipeline": stop_dec is not None,
            }
