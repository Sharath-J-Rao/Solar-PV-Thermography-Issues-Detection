"""Allowlisted AI Co-Pilot tools and short-lived, user-confirmed actions."""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from typing import Any

from .schemas import ModuleDimensionSet
from .settings import FIELDS


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "additionalProperties": False,
                       "properties": properties, "required": required or []},
    }}


_SETTING_SECTIONS = list(FIELDS.keys())  # ["TRAINING", "DETECTION", "AI_COPILOT", "GENERAL", "PATHS", "UI"]

TOOLS = [
    _tool("list_jobs", "List recent SolarPV training and inference jobs.", {}, []),
    _tool("get_job", "Get a job's status, progress and sanitized error details.",
          {"job_id": {"type": "string"}}, ["job_id"]),
    _tool("list_settings",
          "Read all non-secret SolarPV settings, optionally filtered to one section (TRAINING, DETECTION, AI_COPILOT, GENERAL, PATHS, UI).",
          {"section": {"type": "string", "description": "Optional section ID: TRAINING, DETECTION, AI_COPILOT, GENERAL, PATHS, or UI."}},
          []),
    _tool("get_setting",
          "Read SolarPV settings by section (TRAINING, DETECTION, AI_COPILOT, GENERAL, PATHS, UI) and optional key. Omit key (or pass '*') to read every setting in that section.",
          {"section": {"type": "string", "description": "Section ID: TRAINING, DETECTION, AI_COPILOT, GENERAL, PATHS, or UI."},
           "key": {"type": "string", "description": "Optional setting key (e.g. Epochs, Batch, LR0, Variant, Conf, NMS_IOU). Omit to read the entire section."}},
          ["section"]),
    _tool("change_setting",
          "Change one validated SolarPV setting (cannot modify encrypted secrets); requires user approval.",
          {"section": {"type": "string", "description": "Section ID: TRAINING, DETECTION, AI_COPILOT, GENERAL, PATHS, or UI."},
           "key": {"type": "string", "description": "Setting key within the section (e.g. Epochs, Batch, LR0, Conf, NMS_IOU)."},
           "value": {"anyOf": [{"type": "string"}, {"type": "number"}, {"type": "integer"}, {"type": "boolean"}]}},
          ["section", "key", "value"]),
    _tool("start_training", "Start training on a selected dataset; requires user approval. Omit dataset_parent to use the operator's current Train/Dataset page selection.",
          {"dataset_parent": {"type": "string"}, "epochs": {"type": "integer", "minimum": 1, "maximum": 2000},
           "batch": {"type": "integer", "minimum": 1, "maximum": 512}}, []),
    _tool("start_detection", "Run SolarPV detection on the current chat attachments or an explicit local path; requires approval. Omit weights_path, module_type, mode, thresholds and paths to use the operator's current Detect-page selections.",
          {"module_type": {"type": "string", "enum": ["crystalline_silicon", "thin_film", "mixed", "other"]},
           "mode": {"type": "string", "enum": ["orthomosaic_only", "orthomosaic_with_raw_fallback", "standalone_thermal_batch"]},
           "asset_path": {"type": "string"}, "raw_folder_path": {"type": "string"},
           "weights_path": {"type": "string"},
           "conf": {"type": "number", "minimum": 0.01, "maximum": 1.0},
           "iou": {"type": "number", "minimum": 0.05, "maximum": 1.0},
           "attachment_ids": {"type": "array", "items": {"type": "string"}}}, []),
    _tool("cancel_job", "Stop a running or queued SolarPV job safely; requires approval.",
          {"job_id": {"type": "string"}}, ["job_id"]),
    _tool("pause_job", "Pause an active training job at the next safe batch boundary; requires approval.",
          {"job_id": {"type": "string"}}, ["job_id"]),
    _tool("resume_job", "Resume a cooperatively paused training job at the next safe batch boundary; requires approval.",
          {"job_id": {"type": "string"}}, ["job_id"]),
    _tool("list_detections", "List detections and pixel-space boxes for a completed inference job.",
          {"job_id": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, ["job_id"]),
    _tool("reclassify_detection", "Change the class of one detection in a completed job; requires approval.",
          {"job_id": {"type": "string"}, "detection_id": {"type": "string"},
           "class_index": {"type": "integer", "minimum": 0, "maximum": 40}}, ["job_id", "detection_id", "class_index"]),
    _tool("remove_detection", "Exclude one detection from downstream results without deleting audit history; requires approval.",
          {"job_id": {"type": "string"}, "detection_id": {"type": "string"}}, ["job_id", "detection_id"]),
    _tool("add_detection", "Add a manually reviewed oriented box to a completed result and training feedback; requires approval.",
          {"job_id": {"type": "string"}, "asset_path": {"type": "string"},
           "class_index": {"type": "integer", "minimum": 0, "maximum": 40},
           "polygon": {"type": "array", "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}, "minItems": 4, "maxItems": 4},
           "notes": {"type": "string", "maxLength": 1000}}, ["job_id", "asset_path", "class_index", "polygon"]),
]

READ_ONLY_TOOLS = {"list_jobs", "get_job", "list_settings", "get_setting", "list_detections"}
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
    return str((call.get("function") or {}).get("name") or "")


def tool_arguments(call: dict[str, Any]) -> dict[str, Any]:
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


def create_pending_action(name: str, arguments: dict[str, Any]) -> str:
    token = uuid.uuid4().hex
    with _PENDING_LOCK:
        now = time.monotonic()
        for old in [key for key, item in _PENDING.items() if item[0] <= now]:
            _PENDING.pop(old, None)
        _PENDING[token] = (now + 600.0, name, dict(arguments))
    return token


def pending_attachment_ids() -> set[str]:
    """Attachment IDs referenced by not-yet-expired staged actions (protected from cleanup)."""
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


def discard_pending_action(token: str) -> bool:
    """Drop a declined pending action immediately so any attachment protection is released."""
    with _PENDING_LOCK:
        return _PENDING.pop(str(token), None) is not None


def consume_pending_action(token: str) -> tuple[str, dict[str, Any]] | None:
    with _PENDING_LOCK:
        item = _PENDING.pop(str(token), None)
    if item is None or item[0] <= time.monotonic():
        return None
    return item[1], item[2]


# --------------------------------------------------------------------------- UI context
UI_CONTEXT_KEYS = (
    "active_tab", "weights_path", "module_type", "mode", "asset_path", "raw_folder_path",
    "calibration_path", "calibration_crs", "module_footprints_path", "conf", "iou",
    "dataset_parent", "use_module_dimensions", "multiple_module_dimensions", "module_dimensions_json",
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
    for key in ("weights_path", "asset_path", "raw_folder_path", "calibration_path",
                "module_footprints_path", "dataset_parent"):
        if context.get(key):
            parts.append(f"{key.replace('_path', '')}: {name(context[key])}")
    for key in ("module_type", "mode", "conf", "iou", "calibration_crs", "use_module_dimensions", "active_tab"):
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
        except Exception:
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
    for key in ("calibration_path", "calibration_crs", "module_footprints_path"):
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
