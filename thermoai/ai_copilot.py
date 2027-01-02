"""Allowlisted AI Co-Pilot tools and short-lived, user-confirmed actions."""
from __future__ import annotations
import logging

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
from .schemas import ModuleDimensionSet
from .settings import FIELDS


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "additionalProperties": False,
                       "properties": properties, "required": required or []},
    }}


_SETTING_SECTIONS = list(FIELDS.keys())  # ["TRAINING", "DETECTION", "AI_COPILOT", "VLM", "GENERAL", "PATHS", "UI"]

TOOLS = [
    _tool("list_jobs", "List recent SolarPV training and inference jobs.", {}, []),
    _tool("list_training_runs",
          "List SolarPV training runs with final mAP/loss metrics and sequential stage counts. Filterable by mode ('all', 'standard', or 'sequential').",
          {"mode": {"type": "string", "enum": ["all", "standard", "sequential"]},
           "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, []),
    _tool("get_training_metrics",
          "Read detailed epoch metrics, consolidated Hotspot / Cell Failure classwise validation accuracy, and per-stage sequential training metrics for a selected run_name.",
          {"run_name": {"type": "string", "minLength": 1, "maxLength": 160},
           "stage_index": {"type": "integer", "minimum": 1, "maximum": 64},
           "max_epochs": {"type": "integer", "minimum": 1, "maximum": 100}}, ["run_name"]),
    _tool("get_live_training_metrics",
          "Read live in-progress training batch/epoch telemetry, active sequential stage, and latest validation metrics.",
          {}, []),
    _tool("recommend_training_settings",
          "Inspect the prepared or parent training dataset, class balance, image resolution, GPU VRAM, and recent standard/sequential run metrics to recommend concrete settings (Variant, Epochs, Batch, ImgSz, LR0, Optimizer, SplitStrategy, Sequential_Class_Finetuning) for the next training run.",
          {"dataset_parent": {"type": "string", "maxLength": 4096},
           "data_yaml": {"type": "string", "maxLength": 4096},
           "run_goal": {"type": "string", "enum": ["fresh_model", "fine_tune", "sequential_rare_classes"]}}, []),
    _tool("get_job", "Get a job's status, progress and sanitized error details.",
          {"job_id": {"type": "string"}}, ["job_id"]),
    _tool("list_settings",
          "Read all non-secret SolarPV settings, optionally filtered to one section (TRAINING, DETECTION, AI_COPILOT, VLM, GENERAL, PATHS, UI).",
          {"section": {"type": "string", "description": "Optional section ID: TRAINING, DETECTION, AI_COPILOT, VLM, GENERAL, PATHS, or UI."}},
          []),
    _tool("get_setting",
          "Read SolarPV settings by section (TRAINING, DETECTION, AI_COPILOT, VLM, GENERAL, PATHS, UI) and optional key. Omit key (or pass '*') to read every setting in that section.",
          {"section": {"type": "string", "description": "Section ID: TRAINING, DETECTION, AI_COPILOT, VLM, GENERAL, PATHS, or UI."},
           "key": {"type": "string", "description": "Optional setting key (e.g. Epochs, Batch, LR0, Variant, Conf, NMS_IOU). Omit to read the entire section."}},
          ["section"]),
    _tool("change_setting",
          "Change one validated SolarPV setting (cannot modify encrypted secrets); requires user approval.",
          {"section": {"type": "string", "description": "Section ID: TRAINING, DETECTION, AI_COPILOT, VLM, GENERAL, PATHS, or UI."},
           "key": {"type": "string", "description": "Setting key within the section (e.g. Epochs, Batch, LR0, Conf, NMS_IOU)."},
           "value": {"type": ["string", "number", "integer", "boolean"], "description": "New value for the setting."}},
          ["section", "key", "value"]),
    _tool("start_make_data", "Create one training dataset from an orthomosaic and issue GeoJSON. Persists a background job; requires approval.",
          {"tif_path": {"type": "string", "maxLength": 4096},
           "geojson_path": {"type": "string", "maxLength": 4096},
           "out_dir": {"type": "string", "maxLength": 4096},
           "module_type": {"type": "string", "enum": ["crystalline_silicon", "thin_film", "other"]},
           "tile_width": {"type": "integer", "minimum": 64, "maximum": 8192},
           "tile_height": {"type": "integer", "minimum": 64, "maximum": 8192},
           "overlap": {"type": "number", "minimum": 0, "maximum": 0.8},
           "create_grayscale_mirror": {"type": "boolean"}},
          ["tif_path", "geojson_path", "out_dir"]),
    _tool("start_batch_make_data", "Create separate datasets from paired site folders, preserving each source orthomosaic CRS. Requires approval.",
          {"source_root": {"type": "string", "maxLength": 4096},
           "out_dir": {"type": "string", "maxLength": 4096},
           "module_type": {"type": "string", "enum": ["crystalline_silicon", "thin_film", "other"]},
           "tile_width": {"type": "integer", "minimum": 64, "maximum": 8192},
           "tile_height": {"type": "integer", "minimum": 64, "maximum": 8192},
           "overlap": {"type": "number", "minimum": 0, "maximum": 0.8},
           "create_grayscale_mirror": {"type": "boolean"}},
          ["source_root", "out_dir"]),
    _tool("train_from_make_data_job", "Train using a completed Make Data job without exposing its source paths. Requires approval.",
          {"job_id": {"type": "string", "minLength": 1, "maxLength": 128},
           "epochs": {"type": "integer", "minimum": 1, "maximum": 2000},
           "batch": {"type": "integer", "minimum": 1, "maximum": 512}},
          ["job_id"]),
    _tool("detect_from_training_job", "Run inference using the published checkpoint of a completed training job; requires approval and explicit source selection.",
          {"job_id": {"type": "string", "maxLength": 128},
           "mode": {"type": "string", "enum": ["orthomosaic_only", "orthomosaic_with_raw_fallback", "standalone_thermal_batch"]},
           "module_type": {"type": "string", "enum": ["crystalline_silicon", "thin_film", "mixed", "other"]},
           "asset_path": {"type": "string"}, "reflectance_map_path": {"type": "string"},
           "raw_folder_path": {"type": "string"},
           "calibration_path": {"type": "string"}, "calibration_crs": {"type": "string"},
           "module_footprints_path": {"type": "string"},
           "conf": {"type": "number", "minimum": 0.01, "maximum": 1.0},
           "iou": {"type": "number", "minimum": 0.05, "maximum": 1.0}},
          ["job_id", "mode", "module_type"]),
    _tool("start_training", "Start training on a selected dataset; requires user approval. Omit dataset_parent to use the operator's current Train/Dataset page selection.",
          {"dataset_parent": {"type": "string"}, "epochs": {"type": "integer", "minimum": 1, "maximum": 2000},
           "batch": {"type": "integer", "minimum": 1, "maximum": 512},
           "include_reviewed_missed_issues": {"type": "boolean"},
           "technology_filter": {"type": "string", "enum": ["all", "crystalline_silicon", "thin_film"]}}, []),
    _tool("start_detection", "Run SolarPV detection on the current chat attachments or an explicit local path; requires approval. Omit weights_path, module_type, mode, thresholds and paths to use the operator's current Detect-page selections.",
          {"module_type": {"type": "string", "enum": ["crystalline_silicon", "thin_film", "mixed", "other"]},
           "mode": {"type": "string", "enum": ["orthomosaic_only", "orthomosaic_with_raw_fallback", "standalone_thermal_batch"]},
           "asset_path": {"type": "string"}, "reflectance_map_path": {"type": "string"},
           "raw_folder_path": {"type": "string"},
           "weights_path": {"type": "string"},
           "conf": {"type": "number", "minimum": 0.01, "maximum": 1.0},
           "iou": {"type": "number", "minimum": 0.05, "maximum": 1.0},
           "hybrid_missed_defect_pipeline": {"type": "boolean"},
           "pass2_conf_floor": {"type": "number", "minimum": 0.05, "maximum": 0.45},
           "pass2_min_delta_t_c": {"type": "number", "minimum": 0.5, "maximum": 25.0},
           "attachment_ids": {"type": "array", "items": {"type": "string"}}}, []),
    _tool("cancel_job", "Stop a running or queued SolarPV job safely; requires approval.",
          {"job_id": {"type": "string"}}, ["job_id"]),
    _tool("pause_job", "Pause an active training job at the next safe batch boundary; requires approval.",
          {"job_id": {"type": "string"}}, ["job_id"]),
    _tool("resume_job", "Resume a cooperatively paused training job at the next safe batch boundary; requires approval.",
          {"job_id": {"type": "string"}}, ["job_id"]),
    _tool("list_detections", "List a stable, paginated page of detections in a completed inference job. In VLM Review mode, defaults to review_status='needs_review' so only unreviewed flagged detections are queued (pass review_status='all' only when explicitly asked to re-audit confirmed/rejected items). Returns detection IDs, Delta-T/T_max metrics, triangulated frame counts, and review_status.",
          {"job_id": {"type": "string", "minLength": 1, "maxLength": 128},
           "limit": {"type": "integer", "minimum": 1, "maximum": 100},
           "cursor": {"type": "string", "maxLength": 4096},
           "model_index": {"type": "integer", "minimum": 0, "maximum": 40},
           "review_status": {"type": "string", "enum": ["needs_review", "confirmed", "rejected", "unclassified", "all"]}}, ["job_id"]),
    _tool("analyze_detection_patterns",
          "Compare a user-described visual issue pattern across selected detections using VLM-only, 20%-padded thermal crops + calibrated Delta-T & Site RAG rules. Read-only; returns findings and safe class suggestions. Multi-detection batches automatically skip already confirmed/rejected items unless include_already_reviewed=true.",
          {"job_id": {"type": "string", "minLength": 1, "maxLength": 128},
           "detection_ids": {"type": "array", "minItems": 1, "maxItems": 100, "items": {"type": "string", "minLength": 1, "maxLength": 128}},
           "instruction": {"type": "string", "minLength": 1, "maxLength": 2000},
           "pattern_id": {"type": "string", "minLength": 32, "maxLength": 32},
           "include_already_reviewed": {"type": "boolean"}},
          ["job_id", "detection_ids", "instruction"]),
    _tool("list_visual_patterns",
          "List saved, operator-approved visual reference patterns for the same SolarPV project/site. Use the current completed inference job ID to scope the project. These memories persist across orthomosaics belonging to the same project.",
          {"job_id": {"type": "string", "minLength": 1, "maxLength": 128},
           "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, ["job_id"]),
    _tool("save_visual_pattern",
          "Save a reusable visual pattern from 1–8 representative detection crops into the current project's persistent pattern library. Requires explicit operator approval; only save patterns the operator explicitly asks to remember or reuse.",
          {"job_id": {"type": "string", "minLength": 1, "maxLength": 128},
           "detection_ids": {"type": "array", "minItems": 1, "maxItems": 8, "items": {"type": "string", "minLength": 1, "maxLength": 128}},
           "name": {"type": "string", "minLength": 2, "maxLength": 100},
           "description": {"type": "string", "minLength": 8, "maxLength": 2000},
           "target_class_index": {"type": "integer", "minimum": 0, "maximum": 40}},
          ["job_id", "detection_ids", "name", "description"]),
    _tool("reclassify_detection", "Change the class of one detection in a completed job; requires approval.",
          {"job_id": {"type": "string"}, "detection_id": {"type": "string"},
           "class_index": {"type": "integer", "minimum": 0, "maximum": 40}}, ["job_id", "detection_id", "class_index"]),
    _tool("batch_reclassify_detections",
          "Reclassify a bounded set of detections in one completed inference run. Every detection must have an explicit canonical target class and match a saved VLM proposal from this conversation. This state-changing batch requires operator approval.",
          {"job_id": {"type": "string", "minLength": 1, "maxLength": 128},
           "proposal_id": {"type": "string", "minLength": 32, "maxLength": 32},
           "changes": {"type": "array", "minItems": 1, "maxItems": 250, "items": {
             "type": "object", "additionalProperties": False,
             "properties": {"detection_id": {"type": "string", "minLength": 1, "maxLength": 128},
                            "class_index": {"type": "integer", "minimum": 0, "maximum": 40},
                            "expected_class_index": {"type": "integer", "minimum": 0, "maximum": 40}},
             "required": ["detection_id", "class_index", "expected_class_index"]}},
           "rationale": {"type": "string", "maxLength": 1000}},
          ["job_id", "proposal_id", "changes"]),
    _tool("remove_detection", "Exclude one detection from downstream results without deleting audit history; requires approval.",
          {"job_id": {"type": "string"}, "detection_id": {"type": "string"}}, ["job_id", "detection_id"]),
    _tool("review_detection", "Set the review status (confirmed, rejected, or needs_review) and optional audit notes for one detection in a completed job; requires approval.",
          {"job_id": {"type": "string", "minLength": 1, "maxLength": 128},
           "detection_id": {"type": "string", "minLength": 1, "maxLength": 128},
           "status": {"type": "string", "enum": ["confirmed", "rejected", "needs_review"]},
           "notes": {"type": "string", "maxLength": 1000},
           "exclude": {"type": "boolean"}},
          ["job_id", "detection_id", "status"]),
    _tool("batch_review_detections", "Apply operator-instructed audit review decisions (confirm, reject, needs_review, and optional exclusion/notes) to 1–250 detections in a completed inference job; requires approval.",
          {"job_id": {"type": "string", "minLength": 1, "maxLength": 128},
           "decisions": {"type": "array", "minItems": 1, "maxItems": 250, "items": {
             "type": "object", "additionalProperties": False,
             "properties": {
               "detection_id": {"type": "string", "minLength": 1, "maxLength": 128},
               "status": {"type": "string", "enum": ["confirmed", "rejected", "needs_review"]},
               "notes": {"type": "string", "maxLength": 1000},
               "exclude": {"type": "boolean"}},
             "required": ["detection_id", "status"]}},
           "rationale": {"type": "string", "maxLength": 1000}},
          ["job_id", "decisions"]),
    _tool("add_detection", "Add a manually reviewed oriented box to a completed result and training feedback; requires approval.",
          {"job_id": {"type": "string"}, "asset_path": {"type": "string"},
           "class_index": {"type": "integer", "minimum": 0, "maximum": 40},
           "polygon": {"type": "array", "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}, "minItems": 4, "maxItems": 4},
           "notes": {"type": "string", "maxLength": 1000}}, ["job_id", "asset_path", "class_index", "polygon"]),
]

TOOLS.append(_tool("audit_folder_labels_for_ground", "Inspect YOLO-OBB labels in a dataset folder (using VLM vision crops + thermal boundary checks) to flag any boxes covering bare ground or inter-row soil.", {"root": {"type": "string", "minLength": 1, "maxLength": 4096}, "max_images": {"type": "integer", "minimum": 1, "maximum": 120}}, ["root"]))
TOOLS.extend([
    _tool("get_vlm_status", "Read current VLM training, evaluation progress, and candidate acceptance metrics (desktop only).", {}, []),
    _tool("start_vlm_candidate_evaluation", "Evaluate a saved local fine-tuned VLM on all held-out samples; requires approval. Does not promote weights.",
          {"workspace_name": {"type": "string", "maxLength": 160}, "min_accuracy": {"type": "number", "minimum": 0.5, "maximum": 1.0}}, ["workspace_name"]),
])
READ_ONLY_TOOLS = {
    "list_training_runs", "get_training_metrics", "get_live_training_metrics", "recommend_training_settings","audit_folder_labels_for_ground", "list_jobs", "get_job", "list_settings", "get_setting", "list_detections", "analyze_detection_patterns", "list_visual_patterns", "get_vlm_status"}
_PENDING: dict[str, tuple[float, str, dict[str, Any]]] = {}
_PENDING_LOCK = threading.Lock()

_SECTION_ALIASES: dict[str, str] = {
    "train": "TRAINING",
    "training": "TRAINING",
    "trainingparameters": "TRAINING",
    "detect": "DETECTION",
    "detection": "DETECTION",
    "inference": "DETECTION",
    "ai": "AI_COPILOT",
    "copilot": "AI_COPILOT",
    "aicopilot": "AI_COPILOT",
    "vlm": "VLM",
    "vision": "VLM",
    "vlmreview": "VLM",
    "general": "GENERAL",
    "tiling": "GENERAL",
    "tilingdefaults": "GENERAL",
    "path": "PATHS",
    "paths": "PATHS",
    "folders": "PATHS",
    "folderpaths": "PATHS",
    "ui": "UI",
    "appearance": "UI",
    "uiappearance": "UI",
}


def _compact_token(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).casefold())


def resolve_setting_section(raw_section: Any) -> str:
    """Resolve a section name or common alias to a canonical ``FIELDS`` section ID."""
    text = str(raw_section or "").strip()
    upper = text.upper()
    if upper in FIELDS:
        return upper
    alias = _SECTION_ALIASES.get(_compact_token(text))
    if alias and alias in FIELDS:
        return alias
    valid = ", ".join(_SETTING_SECTIONS)
    raise ValueError(f"Unknown settings section {text!r}. Valid sections are: {valid}.")


def resolve_setting_key(section: str, raw_key: Any, *, allow_secret: bool = False) -> str:
    """Resolve a setting key within ``section`` (matching exact, case-insensitive, snake_case, or ``arg`` alias)."""
    sec_fields = FIELDS[section]
    text = str(raw_key or "").strip()
    # Strip redundant section prefix such as "TRAINING.Epochs"
    if "." in text:
        prefix, rest = text.split(".", 1)
        if _compact_token(prefix) in (_compact_token(section), *_SECTION_ALIASES.keys()):
            text = rest.strip()
    compact = _compact_token(text)
    matched: str | None = None
    if text in sec_fields:
        matched = text
    else:
        for candidate, meta in sec_fields.items():
            if (_compact_token(candidate) == compact
                    or (meta.get("arg") and _compact_token(str(meta["arg"])) == compact)
                    or _compact_token(str(meta.get("label", ""))) == compact):
                matched = candidate
                break
    if matched is None:
        valid_keys = ", ".join(k for k, m in sec_fields.items() if m.get("type") != "secret")
        raise ValueError(f"Unknown key {text!r} in section {section}. Available keys in {section}: {valid_keys}.")
    if not allow_secret and sec_fields[matched].get("type") == "secret":
        raise ValueError(f"Setting {section}.{matched} is an encrypted secret and cannot be read or modified via Co-Pilot tools.")
    return matched


def sanitize_settings_section_values(section: str, values: dict[str, Any], *, has_secret_key: bool = False) -> dict[str, Any]:
    """Return all settings for ``section`` with any ``secret`` field redacted."""
    sec_fields = FIELDS.get(section, {})
    clean: dict[str, Any] = {}
    for key, meta in sec_fields.items():
        if meta.get("type") == "secret":
            clean[key] = ("********" if has_secret_key else "")
        else:
            clean[key] = values.get(key, meta.get("default"))
    return clean


def tool_name(call: dict[str, Any]) -> str:
    """Execute tool name."""
    return str((call.get("function") or {}).get("name") or "")


def tool_arguments(call: dict[str, Any]) -> dict[str, Any]:
    """Execute tool arguments."""
    raw = (call.get("function") or {}).get("arguments", "{}")
    if isinstance(raw, dict):
        value = raw
    else:
        try:
            value = json.loads(str(raw))
        except json.JSONDecodeError as exc:
            raise ValueError("AI returned invalid action arguments") from exc
    if not isinstance(value, dict):
        raise ValueError("AI action arguments must be an object")
    return value


class PendingActionLedger:
    """Small persistent, atomic ledger for short-lived Co-Pilot approval tokens.

    Only a SHA-256 token digest is stored. The ledger is separate from the core
    application schema because pending approvals are ephemeral operational state,
    not durable project or detection data. SQLite transactions make token consume
    single-use across API processes sharing this application directory.
    """

    def __init__(self, path: str | Path, *, max_pending: int = 100):
        self.path = Path(path).expanduser().absolute()
        if is_link_or_reparse_point(self.path.parent):
            raise RuntimeError("Co-Pilot action ledger parent directory cannot be a symbolic link or reparse point.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if is_link_or_reparse_point(self.path) or (self.path.exists() and not is_regular_nonsymlink_file(self.path)):
            raise RuntimeError("Co-Pilot action ledger must be a regular, non-linked file.")
        if isinstance(max_pending, bool) or not 1 <= int(max_pending) <= 1000:
            raise ValueError("Pending Co-Pilot action limit must be between 1 and 1000.")
        self.max_pending = int(max_pending)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("""CREATE TABLE IF NOT EXISTS pending_actions (
                token_hash TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                action_name TEXT NOT NULL,
                arguments_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                consumed_at TEXT
            )""")
            columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info(pending_actions)").fetchall()}
            if "conversation_id" not in columns:
                # Previously staged approvals had no conversation binding. They
                # are ephemeral and must not survive this security migration.
                conn.execute("ALTER TABLE pending_actions ADD COLUMN conversation_id TEXT NOT NULL DEFAULT ''")
            if "consumed_at" not in columns:
                conn.execute("ALTER TABLE pending_actions ADD COLUMN consumed_at TEXT")
            conn.execute("DELETE FROM pending_actions WHERE conversation_id='' ")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_pending_actions_expiry ON pending_actions(expires_at)")
            conn.execute(
                "DELETE FROM pending_actions WHERE expires_at<=?",
                (datetime.now(timezone.utc).isoformat(timespec="seconds"),),
            )
        if os.name != "nt":
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 344")

    @contextmanager
    def _connect(self):
        if is_link_or_reparse_point(self.path.parent) or is_link_or_reparse_point(self.path) or (self.path.exists() and not is_regular_nonsymlink_file(self.path)):
            raise RuntimeError("Co-Pilot action ledger path changed to a linked or non-regular file.")
        from .core.sqlite import open_tuned_sqlite
        conn = open_tuned_sqlite(self.path, busy_timeout_ms=30000, wal=True, row_factory=sqlite3.Row)
        try:
            yield conn
            if conn.in_transaction:
                conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def create(self, token_hash: str, name: str, arguments: dict[str, Any], *,
               conversation_id: str, ttl_seconds: int = 600) -> None:
        """Execute create on ``PendingActionLedger``."""
        if not re.fullmatch(r"[0-9a-f]{64}", str(token_hash)):
            raise ValueError("Invalid approval token digest.")
        conversation_key = _normalized_conversation_id(conversation_id)
        if conversation_key is None:
            raise ValueError("A valid Co-Pilot conversation is required for action approval.")
        action_name = str(name).strip()
        if not action_name or len(action_name) > 80 or not isinstance(arguments, dict):
            raise ValueError("Invalid pending Co-Pilot action.")
        arguments_json = json.dumps(arguments, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if len(arguments_json.encode("utf-8")) > 64 * 1024:
            raise ValueError("Pending Co-Pilot action exceeds the 64 KiB limit.")
        if isinstance(ttl_seconds, bool) or not 30 <= int(ttl_seconds) <= 900:
            raise ValueError("Pending Co-Pilot action lifetime must be between 30 and 900 seconds.")
        now = datetime.now(timezone.utc)
        created_at = now.isoformat(timespec="seconds")
        expires_at = (now + timedelta(seconds=int(ttl_seconds))).isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM pending_actions WHERE expires_at<=?", (created_at,))
            conn.execute(
                "DELETE FROM pending_actions WHERE token_hash IN (SELECT token_hash FROM pending_actions "
                "ORDER BY created_at ASC LIMIT MAX(0,(SELECT COUNT(*) FROM pending_actions)-?+1))",
                (self.max_pending,),
            )
            conn.execute(
                "INSERT INTO pending_actions(token_hash,conversation_id,action_name,arguments_json,created_at,expires_at) "
                "VALUES(?,?,?,?,?,?)",
                (token_hash, conversation_key, action_name, arguments_json, created_at, expires_at),
            )

    def consume(self, token_hash: str, *, conversation_id: str) -> tuple[str, dict[str, Any]] | None:
        """Execute consume on ``PendingActionLedger``."""
        conversation_key = _normalized_conversation_id(conversation_id)
        if conversation_key is None:
            return None
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM pending_actions WHERE expires_at<=?", (now,))
            row = conn.execute(
                "SELECT conversation_id,action_name,arguments_json,consumed_at FROM pending_actions "
                "WHERE token_hash=? AND expires_at>?",
                (token_hash, now),
            ).fetchone()
            if row is None or row["consumed_at"] is not None:
                return None
            # A mismatched conversation must not consume the legitimate token;
            # the correct conversation can still approve or decline it.
            if str(row["conversation_id"]) != conversation_key:
                return None
            cur = conn.execute(
                "UPDATE pending_actions SET consumed_at=? WHERE token_hash=? AND consumed_at IS NULL",
                (now, token_hash),
            )
            if cur.rowcount != 1:
                return None
            try:
                arguments = json.loads(row["arguments_json"])
            except (TypeError, ValueError, json.JSONDecodeError):
                conn.execute("DELETE FROM pending_actions WHERE token_hash=?", (token_hash,))
                return None
            if not isinstance(arguments, dict):
                conn.execute("DELETE FROM pending_actions WHERE token_hash=?", (token_hash,))
                return None
            return str(row["action_name"]), arguments

    def release(self, token_hash: str, *, conversation_id: str) -> bool:
        """Restore a claimed Co-Pilot token if downstream execution fails before completion."""
        conversation_key = _normalized_conversation_id(conversation_id)
        if conversation_key is None:
            return False
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "UPDATE pending_actions SET consumed_at=NULL WHERE token_hash=? AND conversation_id=? "
                "AND expires_at>? AND consumed_at IS NOT NULL",
                (token_hash, conversation_key, now),
            )
            return cur.rowcount > 0

    def finalize(self, token_hash: str, *, conversation_id: str) -> None:
        """Permanently remove a claimed Co-Pilot token after successful execution."""
        conversation_key = _normalized_conversation_id(conversation_id)
        if conversation_key is None:
            return
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "DELETE FROM pending_actions WHERE token_hash=? AND conversation_id=?",
                (token_hash, conversation_key),
            )

    def discard(self, token_hash: str, *, conversation_id: str) -> bool:
        """Execute discard on ``PendingActionLedger``."""
        conversation_key = _normalized_conversation_id(conversation_id)
        if conversation_key is None:
            return False
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                "DELETE FROM pending_actions WHERE token_hash=? AND conversation_id=? AND consumed_at IS NULL",
                (token_hash, conversation_key),
            )
            return cursor.rowcount > 0

    def clear_conversation(self, *, conversation_id: str) -> int:
        """Execute clear conversation on ``PendingActionLedger``."""
        conversation_key = _normalized_conversation_id(conversation_id)
        if conversation_key is None:
            return 0
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                "DELETE FROM pending_actions WHERE conversation_id=?",
                (conversation_key,),
            )
            return int(cursor.rowcount or 0)

    def protected_attachment_ids(self) -> set[str]:
        """Execute protected attachment ids on ``PendingActionLedger``."""
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        found: set[str] = set()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM pending_actions WHERE expires_at<=?", (now,))
            rows = conn.execute("SELECT arguments_json FROM pending_actions WHERE expires_at>? AND consumed_at IS NULL", (now,)).fetchall()
            for row in rows:
                try:
                    arguments = json.loads(row["arguments_json"])
                except (TypeError, ValueError, json.JSONDecodeError):
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/ai_copilot.py:499", exc_info=True)
                    continue
                ids = arguments.get("attachment_ids") if isinstance(arguments, dict) else None
                if isinstance(ids, list):
                    found.update(str(value) for value in ids if re.fullmatch(r"[0-9a-f]{32}", str(value)))
        return found


def _normalized_conversation_id(value: str | None) -> str | None:
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        return None


def _token_digest(token: str) -> str:
    return hashlib.sha256(str(token).encode("ascii", errors="strict")).hexdigest()


def create_pending_action(name: str, arguments: dict[str, Any], *,
                          ledger: PendingActionLedger | None = None,
                          conversation_id: str | None = None) -> str:
    """Execute create pending action."""
    token = uuid.uuid4().hex
    if ledger is not None:
        ledger.create(_token_digest(token), name, dict(arguments), conversation_id=str(conversation_id or ""))
        return token
    # Backward-compatible in-memory fallback is used by isolated helper tests.
    with _PENDING_LOCK:
        now = time.monotonic()
        for old in [key for key, item in _PENDING.items() if item[0] <= now]:
            _PENDING.pop(old, None)
        _PENDING[token] = (now + 600.0, name, dict(arguments))
    return token


def pending_attachment_ids(*, ledger: PendingActionLedger | None = None) -> set[str]:
    """Attachment IDs referenced by not-yet-expired staged actions (protected from cleanup)."""
    if ledger is not None:
        return ledger.protected_attachment_ids()
    now = time.monotonic()
    found: set[str] = set()
    with _PENDING_LOCK:
        for key, (expires, _name, arguments) in list(_PENDING.items()):
            if expires <= now:
                _PENDING.pop(key, None)
                continue
            if isinstance(arguments.get("attachment_ids"), list):
                found.update(str(item) for item in arguments["attachment_ids"])
    return found


def discard_pending_action(token: str, *, ledger: PendingActionLedger | None = None,
                           conversation_id: str | None = None) -> bool:
    """Drop a declined pending action only from the conversation that created it."""
    if ledger is not None:
        try:
            return ledger.discard(_token_digest(token), conversation_id=str(conversation_id or ""))
        except (UnicodeEncodeError, ValueError):
            return False
    with _PENDING_LOCK:
        return _PENDING.pop(str(token), None) is not None


def clear_pending_actions_for_conversation(
    conversation_id: str | None, *, ledger: PendingActionLedger | None = None
) -> int:
    """Drop all staged pending actions belonging to a cleared AI Advisor conversation."""
    if ledger is not None:
        try:
            return ledger.clear_conversation(conversation_id=str(conversation_id or ""))
        except (UnicodeEncodeError, ValueError):
            return 0
    return 0


def consume_pending_action(token: str, *, ledger: PendingActionLedger | None = None,
                           conversation_id: str | None = None) -> tuple[str, dict[str, Any]] | None:
    """Execute consume pending action."""
    if ledger is not None:
        try:
            return ledger.consume(_token_digest(token), conversation_id=str(conversation_id or ""))
        except (UnicodeEncodeError, ValueError):
            return None
    with _PENDING_LOCK:
        item = _PENDING.pop(str(token), None)
    if item is None or item[0] <= time.monotonic():
        return None
    return item[1], item[2]


def release_pending_action(token: str, *, ledger: PendingActionLedger | None = None,
                           conversation_id: str | None = None) -> bool:
    """Restore a claimed Co-Pilot approval token when downstream action execution fails."""
    if ledger is not None:
        try:
            return ledger.release(_token_digest(token), conversation_id=str(conversation_id or ""))
        except (UnicodeEncodeError, ValueError):
            return False
    return False


def finalize_pending_action(token: str, *, ledger: PendingActionLedger | None = None,
                            conversation_id: str | None = None) -> None:
    """Execute finalize pending action."""
    if ledger is not None:
        try:
            ledger.finalize(_token_digest(token), conversation_id=str(conversation_id or ""))
        except (UnicodeEncodeError, ValueError):
            return


# --------------------------------------------------------------------------- UI context
UI_CONTEXT_KEYS = (
    "active_tab", "subtab", "vlm_sidebar", "weights_path", "module_type", "mode", "asset_path", "reflectance_map_path", "raw_folder_path",
    "calibration_path", "calibration_crs", "module_footprints_path", "conf", "iou",
    "dataset_parent", "include_reviewed_missed_issues", "technology_filter", "hybrid_missed_defect_pipeline", "use_module_dimensions", "multiple_module_dimensions", "module_dimensions_json",
    "selected_detection_id", "selected_class_name", "selected_confidence", "selected_review_status",
)
_MODULE_TYPES = {"crystalline_silicon", "thin_film", "mixed", "other"}
_MODES = {"orthomosaic_only", "orthomosaic_with_raw_fallback", "standalone_thermal_batch"}
_MAX_CONTEXT_VALUE = 2048


def sanitize_ui_context(raw: Any) -> dict[str, str]:
    """Return only allowlisted, bounded, control-character-free string values."""
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, str] = {}
    for key in UI_CONTEXT_KEYS:
        value = raw.get(key)
        if not isinstance(value, str):
            continue
        value = value.strip()
        if not value or len(value) > _MAX_CONTEXT_VALUE or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
            continue
        clean[key] = value
    return clean


def describe_ui_context(context: dict[str, str]) -> str:
    """Short, path-free description for the system prompt (file names only, never full paths)."""
    if not context:
        return "No Detect-page selections were provided."

    def name(value: str) -> str:
        return value.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1][:120]

    parts = []
    for key in ("weights_path", "asset_path", "reflectance_map_path", "raw_folder_path", "calibration_path",
                "module_footprints_path", "dataset_parent"):
        if context.get(key):
            parts.append(f"{key.replace('_path', '')}: {name(context[key])}")
    for key in ("module_type", "mode", "conf", "iou", "calibration_crs", "use_module_dimensions", "active_tab",
                "selected_detection_id", "selected_class_name", "selected_confidence", "selected_review_status"):
        if context.get(key):
            parts.append(f"{key}: {context[key][:60]}")
    return ("Operator's current UI selections (full paths are applied automatically by the server; "
            "omit them from start_detection/start_training unless the user names different ones): " + "; ".join(parts))


def _normalized(text: str) -> str:
    return " ".join(str(text).casefold().replace("_", " ").replace("-", " ").replace("\\", "/").split())


def _user_named(value: str, user_text: str) -> bool:
    """True when the user's message mentions this non-numeric value (not a model invention)."""
    needle = _normalized(value)
    if not needle:
        return False
    haystack = _normalized(user_text)
    pattern = r"(?<![a-z0-9/])" + re.escape(needle) + r"(?![a-z0-9/])"
    return bool(re.search(pattern, haystack))


def _user_named_number(num_value: float, raw_repr: Any, user_text: str) -> bool:
    """True when the user's message explicitly mentions ``num_value`` as a standalone number (or percentage)."""
    candidates = {str(raw_repr).strip(), f"{num_value:g}", f"{num_value:.2f}".rstrip("0").rstrip(".")}
    pct = num_value * 100.0
    if 1.0 <= pct <= 100.0 and abs(pct - round(pct)) < 1e-6:
        candidates.add(f"{int(round(pct))}%")
    text = str(user_text)
    for token in candidates:
        if not token:
            continue
        if token.endswith("%"):
            pattern = r"(?<![0-9.])" + re.escape(token)
        else:
            pattern = r"(?<![0-9.])" + re.escape(token) + r"(?![0-9.])"
        if re.search(pattern, text):
            return True
    return False


def _parse_ui_module_dimensions(context: dict[str, str], *, allow_truncate_single: bool = False) -> tuple[bool, list[dict[str, Any]]] | None:
    if context.get("use_module_dimensions", "").casefold() != "true":
        return None
    multiple = context.get("multiple_module_dimensions", "").casefold() == "true"
    raw_json = context.get("module_dimensions_json", "")
    if not raw_json:
        return None
    try:
        items = json.loads(raw_json)
    except json.JSONDecodeError:
        return None
    if not isinstance(items, list) or not (1 <= len(items) <= 20):
        return None
    if multiple and len(items) < 2:
        return None
    if not multiple and len(items) != 1:
        if not allow_truncate_single:
            return None
        items = items[:1]
    normalized: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            return None
        try:
            dim = ModuleDimensionSet(**item).normalized_dimensions()
        except Exception as exc:
            logging.getLogger(__name__).debug("Skipped invalid module dimension item: %s", exc)
            return None
        lowered = dim["name"].casefold()
        if not lowered or lowered in seen_names:
            return None
        seen_names.add(lowered)
        normalized.append(dim)
    return multiple, normalized


def apply_training_context(arguments: dict[str, Any], context: dict[str, str], user_text: str) -> dict[str, Any]:
    """Fill ``start_training`` dataset_parent from the operator's UI selection when omitted."""
    args = {key: value for key, value in arguments.items() if key != "_inherited"}
    inherited: list[str] = []
    ui_dataset = context.get("dataset_parent", "")
    model_dataset = str(args.get("dataset_parent") or "").strip()
    if ui_dataset and (not model_dataset or (model_dataset != ui_dataset and not _user_named(model_dataset, user_text))):
        args["dataset_parent"] = ui_dataset
        inherited.append("dataset_parent")
    if not str(args.get("dataset_parent") or "").strip():
        raise ValueError("No dataset folder selected. Choose one on the Train page or tell the Co-Pilot its path.")
    if "include_reviewed_missed_issues" not in args and context.get("include_reviewed_missed_issues") in {"true", "false"}:
        args["include_reviewed_missed_issues"] = context["include_reviewed_missed_issues"] == "true"
        inherited.append("include_reviewed_missed_issues")
    if not args.get("technology_filter") and context.get("technology_filter") in {"all", "crystalline_silicon", "thin_film"}:
        args["technology_filter"] = context["technology_filter"]
        inherited.append("technology_filter")
    if inherited:
        args["_inherited"] = inherited
    return args


def apply_detection_context(arguments: dict[str, Any], context: dict[str, str], user_text: str,
                            *, has_attachments: bool) -> dict[str, Any]:
    """Fill ``start_detection`` arguments from the operator's UI selections."""
    args = {key: value for key, value in arguments.items() if key != "_inherited"}
    inherited: list[str] = []

    def resolve(key: str, *, valid: set[str] | None = None) -> None:
        ui_value = context.get(key, "")
        if valid is not None and ui_value not in valid:
            ui_value = ""
        model_value = str(args.get(key) or "").strip()
        if not ui_value:
            return
        if not model_value or (model_value != ui_value and not _user_named(model_value, user_text)):
            args[key] = ui_value
            inherited.append(key)

    resolve("weights_path")
    resolve("module_type", valid=_MODULE_TYPES)
    resolve("mode", valid=_MODES)
    if not has_attachments:
        resolve("asset_path")
        resolve("raw_folder_path")
    if "hybrid_missed_defect_pipeline" not in args and context.get("hybrid_missed_defect_pipeline") in {"true", "false"}:
        args["hybrid_missed_defect_pipeline"] = context["hybrid_missed_defect_pipeline"] == "true"
        inherited.append("hybrid_missed_defect_pipeline")
    for key in ("reflectance_map_path", "calibration_path", "calibration_crs", "module_footprints_path"):
        if not has_attachments and context.get(key) and not args.get(key):
            args[key] = context[key]
            inherited.append(key)

    for num_key, low, high in (("conf", 0.01, 1.0), ("iou", 0.05, 1.0)):
        if context.get(num_key):
            try:
                ui_num = float(context[num_key])
            except ValueError:
                ui_num = -1.0
            if low <= ui_num <= high:
                if num_key not in args or args.get(num_key) is None:
                    args[num_key] = ui_num
                    inherited.append(num_key)
                else:
                    try:
                        model_num = float(args[num_key])
                    except (TypeError, ValueError):
                        model_num = -1.0
                    if (not (low <= model_num <= high)
                            or (abs(model_num - ui_num) > 1e-6 and not _user_named_number(model_num, args[num_key], user_text))):
                        args[num_key] = ui_num
                        inherited.append(num_key)

    if "use_module_dimensions" not in args:
        parsed_dims = _parse_ui_module_dimensions(context)
        if parsed_dims is not None:
            multiple, dims = parsed_dims
            args["use_module_dimensions"] = True
            args["multiple_module_dimensions"] = multiple
            args["module_dimensions"] = dims
            inherited.append("module_dimensions")

    if args.get("module_type") not in _MODULE_TYPES:
        raise ValueError("Choose the PV module type on the Detect page (or tell the Co-Pilot which one) before starting detection.")
    if not str(args.get("weights_path") or "").strip():
        raise ValueError("No model weights selected. Choose a .pt/.onnx model on the Detect page or give the Co-Pilot a weights path.")
    if not has_attachments:
        mode = str(args.get("mode") or ("standalone_thermal_batch" if args.get("raw_folder_path") and not args.get("asset_path")
                                       else "orthomosaic_only"))
        if mode not in _MODES:
            raise ValueError("Unknown detection mode.")
        args["mode"] = mode
        if mode != "standalone_thermal_batch" and not str(args.get("asset_path") or "").strip():
            raise ValueError("No orthomosaic selected. Choose one on the Detect page, attach it, or give its path.")
        if mode != "orthomosaic_only" and not str(args.get("raw_folder_path") or "").strip():
            raise ValueError("No raw thermal image folder selected. Choose one on the Detect page or give its path.")
    if inherited:
        args["_inherited"] = inherited
    return args
