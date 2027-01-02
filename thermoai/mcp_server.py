"""MCP Co-Pilot bridge for a running local SolarPV API.

The MCP process is intentionally separate from the API app; it never calls
create_app(). Mutating tools are confirmation-gated and logged before dispatch.
"""
from __future__ import annotations
import logging

import argparse
import asyncio
import json
import os
import re
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from .filesystem import (is_link_or_reparse_point, is_regular_nonsymlink_file,
                         reject_linked_path_components)
from .store import process_identity_for_pid


_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_MAX_REQUEST_BYTES = 16 * 1024 * 1024
_MAX_LIST_ITEMS = 100
_MAX_FIELD_CHARS = 500


class MCPConfigurationError(ValueError):
    """MCP API connection settings are missing or unsafe."""


class MCPServiceError(RuntimeError):
    """A SolarPV API request failed safely."""


def _default_app_home() -> Path:
    configured = os.environ.get("SOLARPV_HOME", "").strip()
    if configured:
        return Path(configured).expanduser().absolute()
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "SolarPV_Thermography_AI"
    return Path.home() / ".local" / "share" / "SolarPV_Thermography_AI"


DEFAULT_SCOPED_AUTO_APPROVE_TOOLS: frozenset[str] = frozenset({
    "start_training",
    "train_from_make_data_job",
    "start_inference",
    "detect_from_training_job",
    "start_batch_folder_detection",
    "pause_job",
    "resume_job",
    "compare_ai_experiments",
    "ai_training_recommendation",
    "start_ai_recommended_training",
    "start_make_data",
    "start_batch_make_data",
    "prepare_vlm_training",
    "start_vlm_training",
    "build_vlm_ollama_model",
    "cancel_vlm_training",
    "install_vlm_lora_deps",
    "start_training_scheduler",
    "add_scheduler_run",
    "stop_training_scheduler",
    "skip_scheduler_run",
    "intervene_scheduler_copilot",
    "prepare_vlm_dataset",
    "stop_training",
    "resume_training",
    "export_model",
    "register_model",
})


def _is_loopback_api_url(api_url: str | None) -> bool:
    """Return True strictly when api_url targets localhost / 127.0.0.1 / ::1."""
    raw = str(api_url or "").strip()
    if not raw:
        return False
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return False
    return (parsed.hostname or "").casefold() in {"127.0.0.1", "localhost", "::1"}


def resolve_mcp_auto_approve_policy(
    api_url: str | None,
    *,
    settings_auto_approve: bool = False,
    settings_mode: str | None = None,
    settings_allow_remote: bool = False,
) -> dict[str, Any]:
    """Resolve MCP auto-approval policy (loopback by default; remote allowed only with explicit saved/env opt-in)."""
    loopback = _is_loopback_api_url(api_url)
    env_remote = os.environ.get("SOLARPV_MCP_ALLOW_REMOTE_AUTO_APPROVE", "").strip().casefold() in {"1", "true", "yes", "on"}
    remote_allowed = bool(settings_allow_remote or env_remote)
    if not loopback and not remote_allowed:
        return {
            "enabled": False,
            "mode": "off",
            "allow_all": False,
            "allowed_tools": frozenset(),
            "loopback": False,
            "remote_allowed": False,
            "reason": "non_loopback_blocked",
        }
    raw_full = os.environ.get("SOLARPV_MCP_AUTO_APPROVE", "").strip().casefold()
    if raw_full in {"1", "true", "yes", "on", "full", "all"}:
        return {
            "enabled": True,
            "mode": "full",
            "allow_all": True,
            "allowed_tools": frozenset(),
            "loopback": loopback,
            "remote_allowed": remote_allowed,
            "reason": "env_full",
        }
    raw_tools = os.environ.get("SOLARPV_MCP_AUTO_APPROVE_TOOLS", "").strip()
    if raw_tools:
        tokens = [t.strip().casefold() for t in raw_tools.split(",") if t.strip()]
        expanded: set[str] = set()
        for tok in tokens:
            if tok in {"scoped", "default"}:
                expanded.update(DEFAULT_SCOPED_AUTO_APPROVE_TOOLS)
            elif tok in {"*", "all"}:
                return {
                    "enabled": True,
                    "mode": "full",
                    "allow_all": True,
                    "allowed_tools": frozenset(),
                    "loopback": loopback,
                    "remote_allowed": remote_allowed,
                    "reason": "env_tools_all",
                }
            elif re.fullmatch(r"[a-z0-9_]{1,80}", tok):
                expanded.add(tok)
        if expanded:
            return {
                "enabled": True,
                "mode": "scoped",
                "allow_all": False,
                "allowed_tools": frozenset(expanded),
                "loopback": loopback,
                "remote_allowed": remote_allowed,
                "reason": "env_scoped",
            }
    norm_s_mode = str(settings_mode or "").strip().casefold()
    if norm_s_mode == "full":
        return {
            "enabled": True,
            "mode": "full",
            "allow_all": True,
            "allowed_tools": frozenset(),
            "loopback": loopback,
            "remote_allowed": remote_allowed,
            "reason": "settings_full_locked" if loopback else "settings_remote_full_locked",
        }
    if norm_s_mode == "scoped" or settings_auto_approve:
        return {
            "enabled": True,
            "mode": "scoped",
            "allow_all": False,
            "allowed_tools": DEFAULT_SCOPED_AUTO_APPROVE_TOOLS,
            "loopback": loopback,
            "remote_allowed": remote_allowed,
            "reason": "settings_loopback_afk" if loopback else "settings_remote_scoped_locked",
        }
    return {
        "enabled": False,
        "mode": "off",
        "allow_all": False,
        "allowed_tools": frozenset(),
        "loopback": loopback,
        "remote_allowed": remote_allowed,
        "reason": "default_off",
    }


def _validated_api_url(value: str, token: str | None) -> str:
    raw = str(value or "").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(raw)
    try:
        port = parsed.port
    except ValueError as exc:
        raise MCPConfigurationError("SOLARPV_MCP_API_URL contains an invalid port.") from exc
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment or parsed.path not in {"", "/"}
            or (port is not None and not 1 <= port <= 65535)):
        raise MCPConfigurationError("SOLARPV_MCP_API_URL must be a plain HTTP(S) API origin without credentials or path.")
    host = parsed.hostname.casefold()
    loopback = host in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme == "http" and not loopback:
        raise MCPConfigurationError("Non-loopback MCP API connections must use HTTPS.")
    if not loopback and (not token or len(token) < 32):
        raise MCPConfigurationError("Remote MCP API connections require a bearer token of at least 32 characters.")
    return f"{parsed.scheme}://{parsed.netloc}"


def _safe_id(value: str, label: str) -> str:
    value = str(value)
    if not _ID_RE.fullmatch(value):
        raise ValueError(f"{label} must contain 1..128 letters, numbers, underscores, or hyphens.")
    return value


def _bounded_text(value: str, label: str, maximum: int = 4096) -> str:
    text = str(value or "").strip()
    if not text or len(text) > maximum or any(ord(char) < 32 for char in text):
        raise ValueError(f"{label} is empty, too long, or contains control characters.")
    return text


def _conversation_id(value: str | None) -> str:
    if value is None or not str(value).strip():
        return str(uuid.uuid4())
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("conversation_id must be a valid UUID returned by SolarPV AI Advisor.") from exc


_EMBEDDED_LOCAL_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/][^\"'<>|,;)\]}\r\n]+|"
    r"\\\\[^\"'<>|,;)\]}\r\n]+|/(?:home|Users|mnt|tmp|var|opt|workspace|data|root)/[^\"'<>|,;)\]}\r\n]+)"
)
_EMBEDDED_SECRET_RE = re.compile(
    r"(?i)\b(?:api[_-]?key|authorization|bearer|access[_-]?token|password|secret)\s*[:=]\s*[^\s,;]+|"
    r"\b(?:sk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}|AIza[A-Za-z0-9_-]{20,})\b"
)


def _sanitize_mcp_value(value: Any, *, depth: int = 0) -> Any:
    """Bound Co-Pilot tool output and prevent local paths or secrets reaching the MCP model."""
    if depth > 8:
        return None
    if isinstance(value, dict):
        clean: dict[str, Any] = {}
        for raw_key, item in list(value.items())[:100]:
            key = str(raw_key)[:80]
            normalized = key.casefold()
            if (normalized in {"token", "action_token", "authorization", "api_key", "password", "secret",
                               "traceback", "asset_path", "raw_folder_path", "data_yaml", "dataset_yaml",
                               "weights_path", "calibration_path", "module_footprints_path", "dataset_path",
                               "source_root", "dispatch_owner"}
                    or normalized.endswith(("_path", "_dir", "_token", "_file", "_yaml", "_log"))):
                continue
            clean[key] = _sanitize_mcp_value(item, depth=depth + 1)
        return clean
    if isinstance(value, (list, tuple)):
        return [_sanitize_mcp_value(item, depth=depth + 1) for item in list(value)[:100]]
    if isinstance(value, str):
        text = value[:_MAX_FIELD_CHARS]
        text = _EMBEDDED_LOCAL_PATH_RE.sub("<local path omitted>", text)
        text = _EMBEDDED_SECRET_RE.sub("<credential omitted>", text)
        return text
    if isinstance(value, bool) or value is None or isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else None
    return str(value)[:_MAX_FIELD_CHARS]


def _approval_text(value: Any, maximum: int = 120) -> str:
    """Collapse control/whitespace runs before showing model-proposed text to a human approver."""
    text = str(value if value is not None else "")
    text = re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", text)
    text = " ".join(text.split())
    return text[:maximum]


def _display_basename(value: Any, *, fallback: str = "current selection") -> str:
    raw = _approval_text(value, 1024).replace("\\", "/").rstrip("/")
    if not raw:
        return fallback
    return _approval_text(raw.rsplit("/", 1)[-1], 100) or fallback


def _copilot_approval_message(action: dict[str, Any]) -> str:
    """Describe the exact proposed operation without exposing full local paths."""
    name = str(action.get("tool") or "unknown")[:80]
    args = action.get("arguments") if isinstance(action.get("arguments"), dict) else {}
    if name == "change_setting":
        section = str(args.get("section", ""))[:40]
        key = str(args.get("key", ""))[:80]
        value = args.get("value", "(unspecified)")
        folded_key = key.casefold()
        if any(part in folded_key for part in ("path", "folder", "directory")):
            shown_value = _display_basename(value, fallback="(empty)")
        elif any(part in folded_key for part in ("secret", "token", "password", "api_key", "apikey")):
            shown_value = "<redacted>"
        else:
            shown_value = _approval_text(value, 120)
        summary = f"Change setting {section}.{key} to {shown_value}"
    elif name == "start_training":
        dataset = _display_basename(args.get("data_yaml") or args.get("dataset_parent"))
        summary = (f"Start training on {dataset} (variant={_approval_text(args.get('variant') or 'current/default', 40)}, "
                   f"epochs={_approval_text(args.get('epochs', 'current/default'), 16)}, "
                   f"batch={_approval_text(args.get('batch', 'current/default'), 16)})")
    elif name == "start_detection":
        source = _display_basename(args.get("asset_path") or args.get("raw_folder_path"),
                                   fallback="current chat attachment/Detect-page selection")
        summary = (f"Start detection on {source} (mode={_approval_text(args.get('mode', 'current/default'), 60)}, "
                   f"module={_approval_text(args.get('module_type', 'current/default'), 40)})")
    elif name in {"cancel_job", "pause_job", "resume_job"}:
        summary = f"{name.replace('_', ' ').title()} for job {str(args.get('job_id', ''))[:128]}"
    elif name == "reclassify_detection":
        summary = (f"Reclassify detection {str(args.get('detection_id', ''))[:128]} in job "
                   f"{str(args.get('job_id', ''))[:128]} to class index {args.get('class_index', 'unspecified')}")
    elif name == "remove_detection":
        summary = (f"Exclude detection {str(args.get('detection_id', ''))[:128]} from job "
                   f"{str(args.get('job_id', ''))[:128]} (audit history is retained)")
    elif name == "add_detection":
        asset = _display_basename(args.get("asset_path"))
        polygon = args.get("polygon")
        polygon_text = _approval_text(json.dumps(polygon, separators=(",", ":")), 240) if isinstance(polygon, list) else "not supplied"
        summary = (f"Add a manually reviewed detection to job {str(args.get('job_id', ''))[:128]} "
                   f"on {asset}, class index {args.get('class_index', 'unspecified')}, polygon {polygon_text}")
    elif name == "batch_reclassify_detections":
        changes = args.get("changes") if isinstance(args.get("changes"), list) else []
        grouped: dict[int, int] = {}
        for item in changes:
            if isinstance(item, dict):
                try:
                    index = int(item.get("class_index"))
                except (TypeError, ValueError):
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/mcp_server.py:336", exc_info=True)
                    continue
                grouped[index] = grouped.get(index, 0) + 1
        destinations = ", ".join(f"class {index}: {count}" for index, count in sorted(grouped.items()))
        summary = (f"Batch reclassify {len(changes)} detections in job {str(args.get('job_id', ''))[:128]} "
                   f"to {destinations}; each source class will be checked before the atomic update")
    elif name == "detect_from_training_job":
        summary = (f"Run detection using training job {_approval_text(args.get('job_id'), 128)}, "
                   f"mode {_approval_text(args.get('mode'), 64)}, module {_approval_text(args.get('module_type'), 40)}, "
                   f"asset {_display_basename(args.get('asset_path'))}, raw folder {_display_basename(args.get('raw_folder_path'))}, "
                   f"calibration {_display_basename(args.get('calibration_path'))}, footprints {_display_basename(args.get('module_footprints_path'))}, "
                   f"confidence {args.get('conf', 0.25)}, IoU {args.get('iou', 0.45)}")
    elif name == "train_from_make_data_job":
        summary = (f"Start SolarPV training using completed Make Data job "
                   f"{str(args.get('job_id') or '')[:128]}; the dataset stays within the API")
    elif name in {"start_make_data", "start_batch_make_data"}:
        label = "source_root" if name == "start_batch_make_data" else "tif_path"
        source = _display_basename(args.get(label), fallback="selected source")
        summary = (f"Create SolarPV training datasets using {source}, "
                   f"module type {str(args.get('module_type') or 'auto')[:40]}; "
                   "write training tiles to the approved Make Data output folder")
    elif name == "review_detection":
        excl_suffix = " and exclude from exports" if args.get("exclude") else ""
        summary = (f"Set review status of detection {str(args.get('detection_id', ''))[:128]} in job "
                   f"{str(args.get('job_id', ''))[:128]} to {_approval_text(args.get('status'), 32)}{excl_suffix}")
    elif name == "batch_review_detections":
        decisions = args.get("decisions") if isinstance(args.get("decisions"), list) else []
        by_status: dict[str, int] = {}
        for item in decisions:
            if isinstance(item, dict):
                st_key = _approval_text(item.get("status") or "needs_review", 24) + ("+exclude" if item.get("exclude") else "")
                by_status[st_key] = by_status.get(st_key, 0) + 1
        breakdown = ", ".join(f"{k}: {v}" for k, v in sorted(by_status.items()))
        summary = (f"Batch review {len(decisions)} detections in job {str(args.get('job_id', ''))[:128]} "
                   f"({breakdown or 'no decisions'})")
    elif name == "save_visual_pattern":
        ids = args.get("detection_ids") if isinstance(args.get("detection_ids"), list) else []
        summary = (f"Save visual pattern '{str(args.get('name', ''))[:100]}' with {len(ids)} reference crop(s) "
                   f"to this project's persistent pattern memory (job {str(args.get('job_id', ''))[:128]})")
    else:
        summary = f"Run SolarPV action {name}"
    return summary[:700] + ". Approve only if this exact operation is intended."


COPILOT_ACTIONS = {
    "change_setting", "start_training", "start_detection", "start_make_data", "start_batch_make_data",
    "train_from_make_data_job", "detect_from_training_job", "cancel_job", "pause_job",
    "resume_job", "reclassify_detection", "batch_reclassify_detections",
    "review_detection", "batch_review_detections",
    "save_visual_pattern", "remove_detection", "add_detection",
    "start_vlm_candidate_evaluation",
}


class JSONLAuditLog:
    """Append-only sanitized MCP action log; never records tokens or payload paths."""

    def __init__(self, app_home: str | Path | None = None):
        self.home = Path(app_home or _default_app_home()).expanduser().absolute()
        if is_link_or_reparse_point(self.home):
            raise MCPConfigurationError("SolarPV application home cannot be a link or reparse point.")
        self.home.mkdir(parents=True, exist_ok=True)
        logs = self.home / "logs"
        if is_link_or_reparse_point(logs):
            raise MCPConfigurationError("SolarPV MCP audit directory cannot be a link or reparse point.")
        logs.mkdir(parents=True, exist_ok=True)
        reject_linked_path_components(self.home, logs, label="SolarPV MCP audit directory")
        self.path = logs / "mcp_audit.jsonl"
        if is_link_or_reparse_point(self.path):
            raise MCPConfigurationError("SolarPV MCP audit file cannot be a link or reparse point.")
        if self.path.exists() and not is_regular_nonsymlink_file(self.path):
            raise MCPConfigurationError("SolarPV MCP audit target must be a regular file.")

    def write(self, tool: str, event: str, *, resource_id: str | None = None,
              http_status: int | None = None, outcome: str = "ok") -> None:
        """Execute write on ``JSONLAuditLog``."""
        if is_link_or_reparse_point(self.path):
            raise MCPConfigurationError("SolarPV MCP audit file became a link or reparse point.")
        if self.path.exists() and not is_regular_nonsymlink_file(self.path):
            raise MCPConfigurationError("SolarPV MCP audit target must remain a regular file.")
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tool": tool,
            "event": event,
            "resource_id": resource_id,
            "http_status": http_status,
            "outcome": outcome,
        }
        payload = (json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf-8")
        flags = (os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)
                 | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                 | getattr(os, "O_CLOEXEC", 0))
        descriptor = os.open(str(self.path), flags, 0o600)
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or is_link_or_reparse_point(self.path):
                raise MCPConfigurationError("SolarPV MCP audit target must remain a regular, non-linked file.")
            current = self.path.stat()
            if not os.path.samestat(opened, current):
                raise MCPConfigurationError("SolarPV MCP audit file changed while opening.")
            written = os.write(descriptor, payload)
            if written != len(payload):
                raise OSError("Could not append the complete MCP audit record.")
        finally:
            os.close(descriptor)


class MCPProcessPresence:
    """Register this stdio server process so the desktop API can report host-launched sessions."""

    def __init__(self, app_home: str | Path | None = None):
        self.home = Path(app_home or _default_app_home()).expanduser().absolute()
        if is_link_or_reparse_point(self.home) or not self.home.is_dir():
            raise MCPConfigurationError("SolarPV application home is unavailable or unsafe.")
        self.directory = self.home / "mcp_sessions"
        self.marker: Path | None = None

    def start(self) -> None:
        """Execute start on ``MCPProcessPresence``."""
        identity = process_identity_for_pid(os.getpid())
        if not identity:
            raise MCPConfigurationError("Could not verify this MCP server process identity.")
        directory = reject_linked_path_components(self.home, self.directory, label="MCP session directory")
        directory.mkdir(parents=True, exist_ok=True)
        reject_linked_path_components(self.home, directory, label="MCP session directory")
        marker = directory / f"{os.getpid()}-{uuid.uuid4().hex}.json"
        reject_linked_path_components(self.home, marker, label="MCP session status")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(str(marker), flags, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                descriptor = -1
                json.dump({"pid": os.getpid(), "process_identity": identity,
                           "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, stream)
                stream.flush()
                os.fsync(stream.fileno())
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        self.marker = marker

    def stop(self) -> None:
        """Execute stop on ``MCPProcessPresence``."""
        marker, self.marker = self.marker, None
        if marker is None:
            return
        reject_linked_path_components(self.home, marker, label="MCP session status")
        if is_regular_nonsymlink_file(marker):
            marker.unlink()


class _RejectRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Never follow API redirects: a bearer token must stay on its configured origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


_MCP_HEAVY_POST_PATHS: frozenset[str] = frozenset({
    "/api/v1/train",
    "/api/v1/train/prepare",
    "/api/v1/train/preflight",
    "/api/v1/train/ai/chat",
    "/api/v1/train/ai/review/analyze",
    "/api/v1/train/ai/experiments/compare",
    "/api/v1/dataset/inspect",
    "/api/v1/dataset/discover-pairs",
    "/api/v1/dataset/make",
    "/api/v1/dataset/make-folder",
    "/api/v1/dataset/make-job",
    "/api/v1/dataset/make-folder-job",
    "/api/v1/annotation/export-dataset",
    "/api/v1/annotation/export-folder-dataset",
    "/api/v1/system/preflight",
    "/api/v1/system/mcp-source/project-files",
    "/api/v1/models/compare",
    "/api/v1/models/export",
    "/api/v1/model/export-onnx",
    "/api/v1/tests/run-all",
    "/api/v1/tests/rerun-failed",
    "/api/v1/system/test-runner/start",
    "/api/v1/backup/restore",
    "/api/v1/detect",
    "/api/v1/detect/discover-batch-pairs",
    "/api/v1/detect/batch-folder-job",
    "/api/v1/vlm/chat",
    "/api/v1/vlm/compare",
})

_MCP_MEDIUM_GET_PATHS: frozenset[str] = frozenset({
    "/api/v1/train/metrics",
    "/api/v1/train/live-metrics",
    "/api/v1/backup",
    "/api/v1/support/bundle",
    "/api/v1/tests/status",
    "/api/v1/system/test-runner/status",
    "/api/v1/detect/runs/compare",
    "/api/v1/vlm/export-sft-rag",
})


def resolve_mcp_keepalive_interval_seconds(raw_value: float | str | None = None) -> float:
    """REV33-MCP-01: Resolve bounded MCP keepalive progress heartbeat interval (1..120s, default 15s)."""
    cand = raw_value if raw_value is not None else os.environ.get("SOLARPV_MCP_KEEPALIVE_SECONDS", "15.0")
    try:
        val = float(str(cand).strip() or "15.0")
    except (TypeError, ValueError):
        val = 15.0
    return max(1.0, min(120.0, val))


def resolve_mcp_timeout_for_request(
    method: str,
    path: str,
    base_timeout: float,
    *,
    override_timeout: float | None = None,
) -> float:
    """REV33-MCP-01: Compute endpoint-appropriate timeout so heavy MCP tools do not hit premature 30s timeouts."""
    import math as _mcp_math

    try:
        base_f = float(base_timeout)
        if not _mcp_math.isfinite(base_f):
            base_f = 30.0
    except (TypeError, ValueError):
        base_f = 30.0
    if override_timeout is not None:
        try:
            ov_f = float(override_timeout)
            if _mcp_math.isfinite(ov_f):
                return max(0.5, min(600.0, ov_f))
        except (TypeError, ValueError):
            logging.getLogger(__name__).debug("Ignoring invalid override_timeout=%r; using route default", override_timeout)
    m = str(method or "GET").upper()
    p = str(path or "").strip().split("?", 1)[0].rstrip("/")
    is_heavy_post = m == "POST" and (
        p in _MCP_HEAVY_POST_PATHS
        or p.startswith("/api/v1/train/vlm/")
        or p.endswith("/maintenance")
        or p.endswith("/export-geojson")
        or p.endswith("/export-kml")
        or p.endswith("/vlm-review")
    )
    if is_heavy_post:
        return min(600.0, max(base_f, 300.0))
    if m == "GET" and (p in _MCP_MEDIUM_GET_PATHS or p.endswith("/missed-diagnostics-log")):
        return min(600.0, max(base_f, 90.0))
    return max(0.5, min(600.0, base_f))


async def run_with_mcp_keepalive(
    ctx: Any,
    fn: Callable[..., Any],
    *args: Any,
    keepalive_interval_seconds: float | None = None,
    keepalive_label: str = "SolarPV MCP operation",
    **kwargs: Any,
) -> Any:
    """REV33-MCP-01: Offload blocking service calls to a thread while emitting periodic MCP keepalive heartbeats."""
    import asyncio as _asyncio

    hb_interval = resolve_mcp_keepalive_interval_seconds(keepalive_interval_seconds)
    task = _asyncio.create_task(_asyncio.to_thread(fn, *args, **kwargs))
    tick = 0
    try:
        while not task.done():
            done, _ = await _asyncio.wait({task}, timeout=hb_interval)
            if done:
                break
            tick += 1
            msg = f"{keepalive_label} in progress (keepalive #{tick})..."
            report_fn = getattr(ctx, "report_progress", None) if ctx is not None else None
            info_fn = getattr(ctx, "info", None) if ctx is not None else None
            try:
                if callable(report_fn):
                    res = report_fn(float(tick), None, msg)
                    if hasattr(res, "__await__"):
                        await res
                elif callable(info_fn):
                    res = info_fn(msg)
                    if hasattr(res, "__await__"):
                        await res
            except TypeError:
                try:
                    if callable(report_fn):
                        res = report_fn(float(tick))
                        if hasattr(res, "__await__"):
                            await res
                except Exception:
                    logging.getLogger(__name__).debug("MCP keepalive progress fallback skipped", exc_info=True)
            except Exception:
                logging.getLogger(__name__).debug("MCP keepalive heartbeat notification skipped", exc_info=True)
        return await task
    except _asyncio.CancelledError:
        task.cancel()
        raise


class SolarPVApiClient:
    """Bounded client for a running SolarPV REST API with heavy-op timeouts and idempotent GET retry."""

    def __init__(self, api_url: str | None = None, token: str | None = None, *, timeout: float | None = None,
                 audit: JSONLAuditLog | None = None,
                 opener: Callable[..., Any] | None = None):
        self.token = str(token if token is not None else os.environ.get("SOLARPV_API_TOKEN", "")).strip() or None
        self.base_url = _validated_api_url(
            api_url if api_url is not None else os.environ.get("SOLARPV_MCP_API_URL", "http://127.0.0.1:8765"),
            self.token,
        )
        if timeout is None:
            env_to = os.environ.get("SOLARPV_MCP_API_TIMEOUT", "").strip()
            try:
                eff_init_to = float(env_to) if env_to else 30.0
            except ValueError as exc:
                raise MCPConfigurationError("SOLARPV_MCP_API_TIMEOUT must be a valid number in 0.5..600.") from exc
        else:
            eff_init_to = float(timeout)
        if not 0.5 <= eff_init_to <= 600.0:
            raise MCPConfigurationError("MCP API timeout must be within 0.5..600 seconds.")
        self.timeout = eff_init_to
        self.audit = audit or JSONLAuditLog()
        self._opener = opener or urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _RejectRedirectHandler(),
        )

    def request(self, method: str, path: str, *, payload: dict[str, Any] | None = None,
                tool: str, resource_id: str | None = None, sensitive: bool = False,
                metrics_run_name: str | None = None,
                review_query: dict[str, Any] | None = None,
                queue_limit: int | None = None,
                query_params: dict[str, Any] | None = None,
                allow_text: bool = False,
                timeout: float | None = None) -> Any:
        """Execute request on ``SolarPVApiClient``."""
        method = str(method or "").upper()
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
            raise ValueError("Unsupported SolarPV API method.")
        if (not isinstance(path, str) or not path.startswith("/api/v1/") or ".." in path
                or "?" in path or "#" in path or "\\" in path):
            raise ValueError("Unsupported SolarPV API path.")
        data = None if payload is None else json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if data is not None and len(data) > _MAX_REQUEST_BYTES:
            raise ValueError("SolarPV MCP request payload exceeds the 16 MiB request limit.")
        headers = {"Accept": "text/plain, application/json" if allow_text else "application/json", "Cache-Control": "no-store", "X-SolarPV-MCP-Client": "1"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        url = self.base_url + path
        if metrics_run_name is not None:
            if method != 'GET' or path != '/api/v1/train/metrics':
                raise ValueError('Metrics query is restricted to the historical metrics endpoint.')
            url += '?' + urllib.parse.urlencode({'run_name': _safe_metrics_run_name(metrics_run_name)})
        if review_query is not None:
            if (method != "GET" or metrics_run_name is not None or queue_limit is not None
                    or not re.fullmatch(r"/api/v1/runs/[A-Za-z0-9_-]{1,128}/detections/page", path)
                    or set(review_query) - {"limit", "cursor", "model_index", "review_status"}):
                raise ValueError("Review query is restricted to detection pagination.")
            url += "?" + urllib.parse.urlencode(review_query)
        if queue_limit is not None:
            if (method != "GET" or path != "/api/v1/queue/accelerator"
                    or metrics_run_name is not None or review_query is not None
                    or isinstance(queue_limit, bool) or not 1 <= int(queue_limit) <= 250):
                raise ValueError("Queue limit query is restricted to /api/v1/queue/accelerator.")
            url += "?" + urllib.parse.urlencode({"limit": int(queue_limit)})
        if query_params is not None:
            if not isinstance(query_params, dict):
                raise ValueError("query_params must be a dictionary.")
            safe_qp = {
                str(k): str(v)
                for k, v in query_params.items()
                if v is not None and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(k))
            }
            if safe_qp:
                sep = "&" if "?" in url else "?"
                url += sep + urllib.parse.urlencode(safe_qp)
        request = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        if sensitive:
            self.audit.write(tool, "started", resource_id=resource_id)
        eff_timeout = resolve_mcp_timeout_for_request(method, path, self.timeout, override_timeout=timeout)
        max_attempts = 2 if method == "GET" else 1
        try:
            import time as _mcp_time
            last_transient: Exception | None = None
            for attempt in range(max_attempts):
                try:
                    with self._opener.open(request, timeout=eff_timeout) as response:
                        status = int(response.status)
                        body = response.read(_MAX_RESPONSE_BYTES + 1)
                    break
                except (TimeoutError, ConnectionResetError, BrokenPipeError) as t_exc:
                    last_transient = t_exc
                    if attempt + 1 < max_attempts:
                        _mcp_time.sleep(0.25)
                        continue
                    raise
            else:
                if last_transient is not None:
                    raise last_transient
                raise TimeoutError("SolarPV API request exhausted retry budget.")
            if len(body) > _MAX_RESPONSE_BYTES:
                raise MCPServiceError("SolarPV API response exceeds the MCP response size limit.")
            if not body:
                result: Any = {}
            else:
                decoded = body.decode("utf-8", errors="replace") if allow_text else None
                try:
                    result = json.loads(decoded if decoded is not None else body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    if allow_text and decoded is not None:
                        result = {"text": decoded}
                    else:
                        raise MCPServiceError("SolarPV API returned an invalid JSON response.") from exc
            self.audit.write(tool, "completed", resource_id=resource_id, http_status=status)
            return result
        except urllib.error.HTTPError as exc:
            if sensitive:
                self.audit.write(tool, "failed", resource_id=resource_id, http_status=exc.code, outcome="http_error")
            if path == "/api/v1/system/mcp-source/project-files":
                # Return the concrete conflict/permission reason for this project-scoped API.
                try:
                    detail = json.loads(exc.read(4096).decode("utf-8")).get("detail")
                    if isinstance(detail, str):
                        raise MCPServiceError(f"SolarPV API request failed with HTTP {exc.code}: {detail[:500]}") from None
                except (ValueError, AttributeError, OSError):
                    logging.getLogger(__name__).debug("Ignoring unreadable project-files HTTP error body")
            raise MCPServiceError(f"SolarPV API request failed with HTTP {exc.code}.") from None
        except TimeoutError:
            if sensitive:
                self.audit.write(tool, "failed", resource_id=resource_id, outcome="timeout")
            raise MCPServiceError(
                f"SolarPV API request timed out after {eff_timeout:g}s on {method} {path}. "
                "For long operations, poll solarpv_get_job_status or raise SOLARPV_MCP_API_TIMEOUT."
            ) from None
        except urllib.error.URLError as url_exc:
            if sensitive:
                self.audit.write(tool, "failed", resource_id=resource_id, outcome="connection_error")
            if isinstance(getattr(url_exc, "reason", None), TimeoutError):
                raise MCPServiceError(
                    f"SolarPV API request timed out after {eff_timeout:g}s on {method} {path}. "
                    "For long operations, poll solarpv_get_job_status or raise SOLARPV_MCP_API_TIMEOUT."
                ) from None
            raise MCPServiceError("Could not connect to the SolarPV API. Start the app and check its MCP URL.") from None
        except Exception:
            if sensitive:
                self.audit.write(tool, "failed", resource_id=resource_id, outcome="request_error")
            raise


def _select(value: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, Any] = {}
    for key in keys:
        item = value.get(key)
        if item is None:
            continue
        if isinstance(item, (bool, int, float)):
            result[key] = item
        elif isinstance(item, str):
            result[key] = item[:_MAX_FIELD_CHARS]
    return result


def _safe_metrics_run_name(value: str) -> str:
    name = _bounded_text(value, "run_name", 160)
    if name in {".", ".."} or any(char in name for char in '/\\:'):
        raise ValueError("run_name must be a single training directory name.")
    return name


def _metric_numbers(value: Any) -> dict[str, Any]:
    import math
    if not isinstance(value, dict):
        return {}
    return {str(key)[:160]: number for key, number in list(value.items())[:128]
            if isinstance(number, (int, float)) and not isinstance(number, bool)
            and (not isinstance(number, float) or math.isfinite(number))}


def _clean_classwise_block(cw: Any) -> dict[str, Any] | None:
    if not isinstance(cw, dict):
        return None
    cw_clean = _select(cw, ("epoch", "updated_utc"))
    if isinstance(cw.get("summary_active"), dict):
        cw_clean["summary_active"] = _metric_numbers(cw["summary_active"])
    if isinstance(cw.get("summary_all"), dict):
        cw_clean["summary_all"] = _metric_numbers(cw["summary_all"])
    if isinstance(cw.get("stage"), dict):
        cw_clean["stage"] = _select(cw["stage"], ("index", "total", "class_index", "label"))
    if isinstance(cw.get("classes"), list):
        cw_clean["classes"] = [
            _select(row, ("class_index", "class_name", "images", "instances", "present", "precision", "recall", "map50", "map50_95", "consolidated_into"))
            for row in cw["classes"][:64]
            if isinstance(row, dict)
        ]
    return cw_clean


def _metrics_summary(value: Any, max_epochs: int = 100, *, stage_index: int | None = None) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    result = _select(value, (
        "run_name", "is_sequential", "stage_count", "epochs_recorded",
        "metrics_available", "status", "is_live", "age_hours", "updated_utc",
    ))
    meta = value.get("metadata")
    if isinstance(meta, dict):
        safe_meta = _select(meta, ("technology_filter", "sequential_class_finetuning", "variant", "split_strategy"))
        if safe_meta:
            result["metadata"] = safe_meta
    rows = value.get("rows")
    if isinstance(rows, list):
        result["rows"] = [_metric_numbers(row) for row in rows[-max_epochs:]]
        result["rows_truncated"] = len(rows) > max_epochs
    result["final"] = _metric_numbers(value.get("final"))
    live = value.get("live_batch")
    if isinstance(live, dict):
        result["live_batch"] = _metric_numbers(live)
        for key in ("losses", "learning_rates"):
            result["live_batch"][key] = _metric_numbers(live.get(key))
        if isinstance(live.get("stage"), dict):
            result["live_batch"]["stage"] = _select(live["stage"], ("index", "total", "class_index", "label"))
    cw_clean = _clean_classwise_block(value.get("classwise"))
    if cw_clean is not None:
        result["classwise"] = cw_clean
    raw_stages = value.get("stages")
    if isinstance(raw_stages, list) and raw_stages:
        stages_out: list[dict[str, Any]] = []
        for idx_pos, st in enumerate(raw_stages[:48], start=1):
            if not isinstance(st, dict):
                continue
            st_num = int(st.get("index") or idx_pos)
            if stage_index is not None and st_num != int(stage_index) and idx_pos != int(stage_index):
                continue
            st_clean = _select(st, ("stage_id", "index", "total", "class_index", "label", "epochs_recorded"))
            st_rows = st.get("rows")
            if isinstance(st_rows, list):
                st_clean["rows"] = [_metric_numbers(r) for r in st_rows[-max_epochs:]]
            st_clean["final"] = _metric_numbers(st.get("final"))
            st_cw = _clean_classwise_block(st.get("classwise"))
            if st_cw is not None:
                st_clean["classwise"] = st_cw
            stages_out.append(st_clean)
        result["stages"] = stages_out
    return result


class SolarPVMCPService:
    """Allowlisted MCP operations for the current SolarPV API contract."""

    def __init__(self, client: SolarPVApiClient):
        self.client = client

    def health(self) -> dict[str, Any]:
        """Execute health on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/healthz", tool="health")
        return _select(payload, ("status", "version", "profile", "class_count", "storage"))

    def _fetch_saved_paths(self) -> dict[str, str]:
        """Read saved desktop folder settings from the local API without exposing raw paths to MCP outputs."""
        payload = self.client.request("GET", "/api/v1/settings", tool="read_saved_paths")
        if not isinstance(payload, dict):
            return {}
        paths_sec = payload.get("PATHS") if isinstance(payload.get("PATHS"), dict) else {}
        train_sec = payload.get("TRAINING") if isinstance(payload.get("TRAINING"), dict) else {}
        return {
            "data_parent": str(paths_sec.get("DataParentFolder") or "").strip(),
            "training_input": str(paths_sec.get("TrainingInputFolder") or "").strip(),
            "testing_data": str(paths_sec.get("TestingDataFolder") or "").strip(),
            "vlm_training_data": str(paths_sec.get("VlmTrainingDataFolder") or "").strip(),
            "detect_input": str(paths_sec.get("DetectInputFolder") or "").strip(),
            "weights_folder": str(paths_sec.get("WeightsFolder") or "").strip(),
            "export_dataset": str(paths_sec.get("ExportDatasetFolder") or "").strip(),
            "base_model": str(train_sec.get("BaseModel") or "").strip(),
        }

    def get_saved_workspace_status(self) -> dict[str, Any]:
        """Report which web-app workspace folders are configured (booleans + basenames only; never raw paths)."""
        saved = self._fetch_saved_paths()
        out: dict[str, Any] = {
            key: {
                "configured": bool(val),
                "label": _display_basename(val, fallback="not set") if val else "not set",
            }
            for key, val in saved.items()
        }
        enabled_modules: list[str] = []
        try:
            mod_res = self.client.request("GET", "/api/v1/modules", tool="get_saved_workspace_status")
            if isinstance(mod_res, dict) and isinstance(mod_res.get("enabled_modules"), list):
                enabled_modules = [str(m) for m in mod_res["enabled_modules"]][:64]
        except Exception:
            logging.getLogger(__name__).debug("Optional /api/v1/modules lookup skipped in workspace status", exc_info=True)
        out["enabled_modules"] = enabled_modules
        return out

    def list_training_runs(self, mode: str = "all", limit: int = 25) -> list[dict[str, Any]]:
        """Execute list training runs on ``SolarPVMCPService``."""
        norm_mode = str(mode or "all").strip().casefold()
        if norm_mode not in {"all", "standard", "normal", "sequential"}:
            raise ValueError("mode must be 'all', 'standard', or 'sequential'.")
        lim = max(1, min(_MAX_LIST_ITEMS, int(limit)))
        payload = self.client.request("GET", f"/api/v1/train/runs?limit={lim}", tool="list_training_runs")
        if not isinstance(payload, list):
            raise MCPServiceError("SolarPV API returned an invalid training run list.")
        summaries = [_metrics_summary(item) for item in payload[:lim]]
        if norm_mode == "sequential":
            return [r for r in summaries if bool(r.get("is_sequential"))]
        if norm_mode in {"standard", "normal"}:
            return [r for r in summaries if not bool(r.get("is_sequential"))]
        return summaries

    def get_live_training_metrics(self) -> dict[str, Any]:
        """Execute get live training metrics on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/train/live-metrics", tool="get_live_training_metrics")
        if not isinstance(payload, dict):
            raise MCPServiceError("SolarPV API returned invalid live metrics.")
        result = _select(payload, ("status", "run_name", "progress_percent"))
        result["metrics"] = _metrics_summary(payload.get("metrics"))
        return result

    def get_training_metrics(self, run_name: str, max_epochs: int = 100,
                             stage_index: int | None = None) -> dict[str, Any]:
        """Execute get training metrics on ``SolarPVMCPService``."""
        name = _safe_metrics_run_name(run_name)
        if not 1 <= max_epochs <= 100:
            raise ValueError("max_epochs must be between 1 and 100.")
        if stage_index is not None and (isinstance(stage_index, bool) or not isinstance(stage_index, int) or not 1 <= stage_index <= 64):
            raise ValueError("stage_index must be an integer between 1 and 64.")
        payload = self.client.request("GET", "/api/v1/train/metrics", tool="get_training_metrics",
                                      metrics_run_name=name)
        return _metrics_summary(payload, max_epochs, stage_index=stage_index)

    def list_projects(self) -> list[dict[str, Any]]:
        """Execute list projects on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/projects", tool="list_projects")
        if not isinstance(payload, list):
            raise MCPServiceError("SolarPV API returned an invalid project list.")
        return [_select(item, ("id", "name", "profile", "created_at", "updated_at")) for item in payload[:_MAX_LIST_ITEMS]]

    def get_project_summary(self, project_id: str) -> dict[str, Any]:
        """Execute get project summary on ``SolarPVMCPService``."""
        project_id = _safe_id(project_id, "project_id")
        payload = self.client.request("GET", f"/api/v1/projects/{project_id}/summary", tool="get_project_summary", resource_id=project_id)
        return _sanitize_mcp_value(payload)

    def get_accelerator_queue(self, limit: int = 100) -> dict[str, Any]:
        """Execute get accelerator queue on ``SolarPVMCPService``."""
        safe_limit = max(1, min(250, int(limit)))
        payload = self.client.request(
            "GET", "/api/v1/queue/accelerator", queue_limit=safe_limit, tool="get_accelerator_queue"
        )
        return _sanitize_mcp_value(payload)

    def head_object(self, uri: str) -> dict[str, Any]:
        """Execute head object on ``SolarPVMCPService``."""
        safe_uri = _bounded_text(uri, "uri", maximum=2048)
        payload = self.client.request("POST", "/api/v1/storage/head", payload={"uri": safe_uri}, tool="head_object")
        return _sanitize_mcp_value(payload)

    def list_datasets(self, project_id: str) -> list[dict[str, Any]]:
        """Execute list datasets on ``SolarPVMCPService``."""
        project_id = _safe_id(project_id, "project_id")
        payload = self.client.request("GET", f"/api/v1/projects/{project_id}/datasets", tool="list_datasets", resource_id=project_id)
        if not isinstance(payload, list):
            raise MCPServiceError("SolarPV API returned an invalid dataset list.")
        return [_select(item, ("id", "project_id", "name", "status", "module_type", "image_count", "label_count", "created_at", "updated_at"))
                for item in payload[:_MAX_LIST_ITEMS]]

    def list_jobs(self, project_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Execute list jobs on ``SolarPVMCPService``."""
        project_id = _safe_id(project_id, "project_id")
        lim = max(1, min(_MAX_LIST_ITEMS, int(limit)))
        payload = self.client.request("GET", f"/api/v1/jobs?project_id={project_id}&limit={lim}", tool="list_jobs", resource_id=project_id)
        rows = payload.get("jobs") if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise MCPServiceError("SolarPV API returned an invalid job list.")
        return [_job_summary(item) for item in rows[:lim]]

    def get_job_status(self, job_id: str) -> dict[str, Any]:
        """Execute get job status on ``SolarPVMCPService``."""
        job_id = _safe_id(job_id, "job_id")
        payload = self.client.request("GET", f"/api/v1/jobs/{job_id}/status", tool="get_job_status", resource_id=job_id)
        return _job_summary(payload)

    def get_inference_summary(self, job_id: str) -> dict[str, Any]:
        """Execute get inference summary on ``SolarPVMCPService``."""
        job_id = _safe_id(job_id, "job_id")
        payload = self.client.request("GET", f"/api/v1/detect/{job_id}/summary", tool="get_inference_summary", resource_id=job_id)
        result = _select(payload, ("id", "job_id", "project_id", "run_id", "kind", "status", "phase", "message", "created_at", "updated_at"))
        summary = payload.get("summary") if isinstance(payload, dict) else None
        if isinstance(summary, dict):
            result["summary"] = _select(summary, ("detection_count", "asset_count"))
            for key in ("class_counts", "review_counts"):
                if isinstance(summary.get(key), dict):
                    result["summary"][key] = _metric_numbers(summary[key])
        return result

    def list_detections(self, job_id: str, *, limit: int = 100,
                        cursor: str | None = None, model_index: int | None = None,
                        review_status: str | None = None) -> dict[str, Any]:
        """Read a bounded page through the existing review API, without loading imagery."""
        job_id = _safe_id(job_id, "job_id")
        summary = self.get_inference_summary(job_id)
        if summary.get("status") != "completed":
            raise ValueError("Detection review requires a completed inference job.")
        run_id = _safe_id(summary.get("run_id") or "", "run_id")
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")
        query = {"limit": limit}
        if cursor is not None:
            query["cursor"] = _bounded_text(cursor, "cursor", 4096)
        if model_index is not None:
            if not 0 <= model_index <= 40:
                raise ValueError("model_index must be between 0 and 40.")
            query["model_index"] = model_index
        if review_status is not None and str(review_status).strip() and str(review_status).strip().casefold() != "all":
            rs = str(review_status).strip().casefold()
            if rs not in {"needs_review", "confirmed", "rejected", "unclassified", "pending", "approved"}:
                raise ValueError("Unsupported review_status filter.")
            query["review_status"] = rs
        page = self.client.request(
            "GET", f"/api/v1/runs/{run_id}/detections/page",
            tool="list_detections", resource_id=job_id, review_query=query,
        )
        if not isinstance(page, dict):
            raise MCPServiceError("Invalid detection page.")
        items = [_select(item, ("id", "class_index", "class_name", "confidence", "review_status"))
                 for item in (page.get("items") or [])[:limit]]
        return {"job_id": job_id, "items": items, "total_count": page.get("total_count"),
                "next_cursor": page.get("next_cursor"), "has_more": bool(page.get("has_more"))}

    def analyze_review_crops(self, job_id: str, detection_ids: list[str], instruction: str,
                             *, confirmed: bool, pattern_id: str | None = None) -> dict[str, Any]:
        """Analyze only explicitly selected detection crops using the shared VLM service."""
        if confirmed is not True:
            raise PermissionError("VLM crop sharing requires explicit approval.")
        job_id = _safe_id(job_id, "job_id")
        if not 1 <= len(detection_ids) <= 100 or len(set(detection_ids)) != len(detection_ids):
            raise ValueError("Select 1–100 unique detection IDs.")
        payload = {"confirmed": True, "job_id": job_id,
                   "detection_ids": [_safe_id(item, "detection_id") for item in detection_ids],
                   "instruction": _bounded_text(instruction, "instruction", 2000),
                   "conversation_id": _conversation_id(None)}
        if pattern_id is not None:
            payload["pattern_id"] = _safe_id(pattern_id, "pattern_id")
        result = self.client.request("POST", "/api/v1/train/ai/review/analyze",
                                     payload=payload, tool="analyze_review_crops",
                                     resource_id=job_id, sensitive=True)
        if not isinstance(result, dict):
            raise MCPServiceError("Invalid VLM review response.")
        return _sanitize_mcp_value(result)

    def mutate_review_detection(self, job_id: str, detection_id: str, *,
                                confirmed: bool, class_index: int | None = None) -> dict[str, Any]:
        """Apply one approved review edit through the existing API."""
        if confirmed is not True:
            raise PermissionError("Review modification requires explicit approval.")
        job_id = _safe_id(job_id, "job_id")
        detection_id = _safe_id(detection_id, "detection_id")
        action = "remove_detection" if class_index is None else "reclassify_detection"
        payload = {"confirmed": True, "action": action, "job_id": job_id,
                   "detection_id": detection_id}
        if class_index is not None:
            if type(class_index) is not int or not 0 <= class_index <= 40:
                raise ValueError("class_index must be between 0 and 40.")
            payload["class_index"] = class_index
        result = self.client.request("POST", "/api/v1/train/ai/review/mutate",
                                     payload=payload, tool=action,
                                     resource_id=job_id, sensitive=True)
        if not isinstance(result, dict):
            raise MCPServiceError("Invalid review mutation response.")
        return _sanitize_mcp_value(result)

    def batch_review_detections(self, job_id: str, conversation_id: str, proposal_id: str,
                                changes: list[dict[str, Any]], *, confirmed: bool) -> dict[str, Any]:
        """Apply a bounded set of previously proposed VLM corrections."""
        if confirmed is not True:
            raise PermissionError("Batch review requires explicit approval.")
        payload = {"confirmed": True, "job_id": _safe_id(job_id, "job_id"),
                   "conversation_id": _safe_id(conversation_id, "conversation_id"),
                   "proposal_id": _safe_id(proposal_id, "proposal_id"), "changes": changes}
        result = self.client.request("POST", "/api/v1/train/ai/review/batch",
                                     payload=payload, tool="batch_reclassify_detections",
                                     resource_id=job_id, sensitive=True)
        if not isinstance(result, dict):
            raise MCPServiceError("Invalid batch review response.")
        return _sanitize_mcp_value(result)

    def add_review_detection(self, job_id: str, asset_path: str, class_index: int,
                             polygon: list[list[float]], *, confirmed: bool, notes: str = "") -> dict[str, Any]:
        """Execute add review detection on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Missed issue requires explicit approval.")
        result = self.client.request("POST", "/api/v1/train/ai/review/add",
            payload={"confirmed": True, "job_id": _safe_id(job_id, "job_id"),
                     "asset_path": _bounded_text(asset_path, "asset_path"),
                     "class_index": class_index, "polygon": polygon, "notes": notes},
            tool="add_detection", resource_id=job_id, sensitive=True)
        if not isinstance(result, dict):
            raise MCPServiceError("Invalid missed-issue response.")
        return _sanitize_mcp_value(result)

    def list_visual_patterns(self, job_id: str) -> dict[str, Any]:
        """Execute list visual patterns on ``SolarPVMCPService``."""
        job_id = _safe_id(job_id, "job_id")
        result = self.client.request("GET", f"/api/v1/detect/{job_id}/vlm-patterns",
                                     tool="list_visual_patterns", resource_id=job_id)
        if not isinstance(result, dict):
            raise MCPServiceError("Invalid visual pattern response.")
        return _sanitize_mcp_value(result)

    def delete_visual_pattern(self, job_id: str, pattern_id: str, *, confirmed: bool) -> dict[str, Any]:
        """Execute delete visual pattern on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Deleting a saved visual pattern requires explicit approval.")
        job_id = _safe_id(job_id, "job_id")
        pattern_id = _safe_id(pattern_id, "pattern_id")
        result = self.client.request("DELETE", f"/api/v1/detect/{job_id}/vlm-patterns/{pattern_id}",
                                     tool="delete_visual_pattern", resource_id=pattern_id, sensitive=True)
        if not isinstance(result, dict):
            raise MCPServiceError("Invalid visual pattern delete response.")
        return _sanitize_mcp_value(result)

    def save_visual_pattern(self, job_id: str, detection_ids: list[str], name: str,
                            description: str, *, confirmed: bool,
                            target_class_index: int | None = None) -> dict[str, Any]:
        """Execute save visual pattern on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Visual pattern saving requires explicit approval.")
        if not 1 <= len(detection_ids) <= 8 or len(set(detection_ids)) != len(detection_ids):
            raise ValueError("Select 1–8 unique reference detections.")
        if target_class_index is not None and (type(target_class_index) is not int or not 0 <= target_class_index <= 40):
            raise ValueError("Invalid target class.")
        payload = {"confirmed": True, "job_id": _safe_id(job_id, "job_id"),
                   "detection_ids": [_safe_id(item, "detection_id") for item in detection_ids],
                   "name": _bounded_text(name, "name", 120),
                   "description": _bounded_text(description, "description", 2000),
                   "target_class_index": target_class_index}
        result = self.client.request("POST", "/api/v1/train/ai/review/pattern",
                                     payload=payload, tool="save_visual_pattern",
                                     resource_id=job_id, sensitive=True)
        if not isinstance(result, dict):
            raise MCPServiceError("Invalid visual pattern response.")
        return _sanitize_mcp_value(result)

    def copilot_chat(self, message: str, *, conversation_id: str | None = None) -> dict[str, Any]:
        """Send one user turn to the API Co-Pilot; all mutations remain staged for approval."""
        message = _bounded_text(message, "message", 2000)
        conversation = _conversation_id(conversation_id)
        payload = self.client.request(
            "POST", "/api/v1/train/ai/chat",
            payload={"conversation_id": conversation, "messages": [{"role": "user", "content": message}],
                     "attachment_ids": [], "ui_context": {}},
            tool="copilot_chat", resource_id=conversation, sensitive=True,
        )
        if not isinstance(payload, dict):
            raise MCPServiceError("SolarPV Co-Pilot returned an invalid response.")
        response_conversation = _conversation_id(str(payload.get("conversation_id") or conversation))
        results = payload.get("tool_results") if isinstance(payload.get("tool_results"), list) else []
        actions = payload.get("pending_actions") if isinstance(payload.get("pending_actions"), list) else []
        return {"conversation_id": response_conversation, "reply": str(payload.get("reply") or "")[:2000],
                "tool_results": results[:20], "pending_actions": actions[:5],
                "provider": str(payload.get("provider") or "")[:40],
                "fallback_used": bool(payload.get("fallback_used"))}

    def execute_copilot_action(self, action_token: str, conversation_id: str, *, action_name: str) -> Any:
        """Execute execute copilot action on ``SolarPVMCPService``."""
        if not re.fullmatch(r"[0-9a-f]{32}", str(action_token)):
            raise ValueError("Invalid Co-Pilot action token.")
        conversation = _conversation_id(conversation_id)
        if action_name not in COPILOT_ACTIONS:
            raise ValueError("Unsupported Co-Pilot action.")
        return self.client.request(
            "POST", "/api/v1/train/ai/actions/execute",
            payload={"action_token": action_token, "conversation_id": conversation, "confirmed": True},
            tool="copilot_action_execute", resource_id=action_name, sensitive=True,
        )

    def decline_copilot_action(self, action_token: str, conversation_id: str, *, action_name: str) -> Any:
        """Execute decline copilot action on ``SolarPVMCPService``."""
        if not re.fullmatch(r"[0-9a-f]{32}", str(action_token)):
            raise ValueError("Invalid Co-Pilot action token.")
        conversation = _conversation_id(conversation_id)
        # Decline may be used for a stale/newer action that this MCP version does
        # not expose. It cannot execute a mutation, so any bounded audit label is safe.
        action_name = _safe_id(action_name, "action_name")
        return self.client.request(
            "POST", "/api/v1/train/ai/actions/decline",
            payload={"action_token": action_token, "conversation_id": conversation},
            tool="copilot_action_decline", resource_id=action_name, sensitive=True,
        )

    def create_ai_training_recommendation(self, *, project_id: str | None = None,
                                          data_yaml: str | None = None,
                                          dataset_parent: str | None = None,
                                          current_config: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute create ai training recommendation on ``SolarPVMCPService``."""
        safe_pid = _safe_id(project_id, "project_id") if project_id else None
        if not data_yaml and not dataset_parent:
            raise ValueError("Provide data_yaml or dataset_parent.")
        safe_yaml = _bounded_text(data_yaml, "data_yaml") if data_yaml else None
        safe_parent = _bounded_text(dataset_parent, "dataset_parent") if dataset_parent else None
        raw_config = current_config if isinstance(current_config, dict) else {}
        allowed = {"epochs", "batch", "imgsz_h", "imgsz_w"}
        config: dict[str, int] = {}
        for key in allowed:
            value = raw_config.get(key)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{key} must be an integer.")
            config[key] = value
        payload = self.client.request(
            "POST", "/api/v1/train/ai/recommendations",
            payload={k: v for k, v in {"project_id": safe_pid, "data_yaml": safe_yaml, "dataset_parent": safe_parent, "current_config": config}.items() if v is not None},
            tool="ai_training_recommendation", resource_id=safe_pid, sensitive=True,
        )
        if not isinstance(payload, dict) or not isinstance(payload.get("recommendation_id"), str):
            raise MCPServiceError("SolarPV AI advisor returned an invalid recommendation.")
        result = _select(payload, ("recommendation_id", "status", "requires_confirmation"))
        summary = payload.get("dataset_summary")
        recommendation = payload.get("recommendation")
        if isinstance(summary, dict):
            result["dataset_summary"] = _select(summary, ("class_count", "class_names", "train_image_count",
                "validation_image_count", "class_instance_counts", "missing_label_file_count",
                "empty_label_file_count", "malformed_label_row_count"))
        if isinstance(recommendation, dict):
            result["recommendation"] = _select(recommendation, ("epochs", "batch", "imgsz_h", "imgsz_w",
                "rationale", "quality_warnings"))
        return result

    def compare_ai_experiments(self, job_ids: list[str]) -> dict[str, Any]:
        """Compare completed approved experiments through the existing validation API."""
        ids = [_safe_id(value, "job_id") for value in job_ids]
        if not 2 <= len(ids) <= 12 or len(set(ids)) != len(ids):
            raise ValueError("Provide 2 to 12 unique training job IDs.")
        payload = self.client.request(
            "POST", "/api/v1/train/ai/experiments/compare",
            payload={"job_ids": ids}, tool="compare_ai_experiments", sensitive=True,
        )
        if not isinstance(payload, dict):
            raise MCPServiceError("Invalid experiment comparison response.")
        def candidate(value):
            result = _select(value, ("job_id", "run_id", "model_id", "validation_image_count"))
            if isinstance(value, dict):
                result["metrics"] = _metric_numbers(value.get("metrics"))
            return result
        return {
            "status": payload.get("status"),
            "ranking": [candidate(item) for item in payload.get("ranking", [])[:12]],
            "recommended_candidate": candidate(payload.get("recommended_candidate")),
            "deployment_allowed": False,
        }

    def start_ai_recommended_training(self, recommendation_id: str, *, confirmed: bool) -> dict[str, Any]:
        """Execute start ai recommended training on ``SolarPVMCPService``."""
        recommendation_id = _safe_id(recommendation_id, "recommendation_id")
        if confirmed is not True:
            raise PermissionError("Starting AI-recommended training requires explicit user approval.")
        payload = self.client.request(
            "POST", "/api/v1/train/ai/start",
            payload={"recommendation_id": recommendation_id, "confirmed": True},
            tool="start_ai_recommended_training", resource_id=recommendation_id, sensitive=True,
        )
        return _select(payload, ("job_id", "run_id", "project_id", "status", "message",
                                  "recommendation_id", "ai_recommendation_status"))

    def start_make_data(self, *, confirmed: bool, tif_path: str, geojson_path: str,
                        out_dir: str, module_type: str = "other",
                        tile_width: int = 1024, tile_height: int = 1024,
                        overlap: float = 0.2, min_area_px: float = 4.0,
                        geojson_crs: str | None = None,
                        create_grayscale_mirror: bool = False) -> dict[str, Any]:
        """Queue the existing native-CRS Make Data builder, without waiting for tile generation."""
        if confirmed is not True:
            raise PermissionError("Make Data requires explicit host-user approval.")
        payload = {
            "tif_path": _bounded_text(tif_path, "tif_path"),
            "geojson_path": _bounded_text(geojson_path, "geojson_path"),
            "out_dir": _bounded_text(out_dir, "out_dir"),
            "module_type": _bounded_text(module_type, "module_type", 40),
            "tile_width": tile_width, "tile_height": tile_height,
            "overlap": overlap, "min_area_px": min_area_px,
            "geojson_crs": geojson_crs,
            "create_grayscale_mirror": bool(create_grayscale_mirror),
        }
        response = self.client.request(
            "POST", "/api/v1/dataset/make-job", payload=payload,
            tool="start_make_data", sensitive=True,
        )
        if not isinstance(response, dict) or not isinstance(response.get("job_id"), str):
            raise MCPServiceError("Make Data API returned an invalid job reservation.")
        return _select(response, ("job_id", "project_id", "kind", "status", "message", "status_url"))

    def start_batch_make_data(self, *, confirmed: bool, source_root: str,
                              out_dir: str, module_type: str | None = None,
                              master_geojson_path: str | None = None,
                              allow_folder_master_geojson: bool = True,
                              map_selected_classes_to_hotspot: bool = True,
                              tile_width: int = 1024, tile_height: int = 1024,
                              overlap: float = 0.2, min_area_px: float = 4.0,
                              geojson_crs: str | None = None,
                              create_grayscale_mirror: bool = False,
                              selected_tif_paths: list[str] | None = None) -> dict[str, Any]:
        """Queue folder-pair discovery and build using the existing site-specific CRS logic."""
        if confirmed is not True:
            raise PermissionError("Batch Make Data requires explicit host-user approval.")
        clean_sels = (
            [_bounded_text(str(p), "selected_tif_paths") for p in selected_tif_paths if str(p or "").strip()]
            if selected_tif_paths else None
        )
        payload = {
            "source_root": _bounded_text(source_root, "source_root"),
            "out_dir": _bounded_text(out_dir, "out_dir"),
            "module_type": _bounded_text(module_type, "module_type", 40) if module_type else None,
            "master_geojson_path": _bounded_text(master_geojson_path, "master_geojson_path") if master_geojson_path else None,
            "allow_folder_master_geojson": bool(allow_folder_master_geojson),
            "map_selected_classes_to_hotspot": bool(map_selected_classes_to_hotspot),
            "tile_width": tile_width, "tile_height": tile_height,
            "overlap": overlap, "min_area_px": min_area_px,
            "geojson_crs": geojson_crs,
            "create_grayscale_mirror": bool(create_grayscale_mirror),
            **({"selected_tif_paths": clean_sels} if clean_sels else {}),
        }
        response = self.client.request(
            "POST", "/api/v1/dataset/make-folder-job", payload=payload,
            tool="start_batch_make_data", sensitive=True,
        )
        if not isinstance(response, dict) or not isinstance(response.get("job_id"), str):
            raise MCPServiceError("Batch Make Data API returned an invalid job reservation.")
        return _select(response, ("job_id", "project_id", "kind", "status", "message", "status_url"))

    def train_from_make_data_job(
        self, job_id: str, *, confirmed: bool, epochs: int | None = None,
        batch: int | None = None, variant: str | None = None,
    ) -> dict[str, Any]:
        """Start training from a completed persisted dataset job without exposing its paths."""
        job_id = _safe_id(job_id, "job_id")
        if confirmed is not True:
            raise PermissionError("Training from Make Data requires explicit host-user approval.")
        payload = {"epochs": epochs, "batch": batch, "variant": variant}
        result = self.client.request(
            "POST", f"/api/v1/dataset/jobs/{job_id}/train", payload=payload,
            tool="train_from_make_data_job", resource_id=job_id, sensitive=True,
        )
        if not isinstance(result, dict) or not isinstance(result.get("job_id"), str):
            raise MCPServiceError("Make Data training handoff returned an invalid job.")
        return _select(result, ("job_id", "run_id", "project_id", "status",
                                "message", "source_dataset_job_id"))

    def start_training(self, *, confirmed: bool, data_yaml: str | None = None,
                       dataset_parent: str | None = None, variant: str | None = None,
                       epochs: int | None = None, batch: int | None = None,
                       validation_fraction: float = 0.2, split_seed: int = 42,
                       split_strategy: str = "image", validation_dataset_dir: str | None = None,
                       include_reviewed_missed_issues: bool = False,
                       feedback_only_training: bool = False,
                       technology_filter: str = "all",
                       sequential_class_finetuning: bool = False,
                       use_saved_folders: bool = False,
                       one_cycle_lr: bool = False,
                       one_cycle_pct_start: float | None = None,
                       val_period: int | None = None,
                       cuda_fast_kernels: bool = False,
                       nwd_loss: bool = False,
                       freeze_bn_stats: bool = False,
                       focus_classes: list[int] | None = None,
                       focus_replay_fraction: float | None = None,
                       sequential_tech_order: str = "none",
                       sequential_stage_epochs: int | None = None,
                       sequential_consolidation_epochs: int | None = None,
                       sequential_stage_lr0: float | None = None,
                       sequential_consolidation_lr0: float | None = None,
                       sequential_stage_freeze: int | None = None,
                       imgsz_h: int | None = None,
                       imgsz_w: int | None = None,
                       cls_pw: float | None = None,
                       se_attention: bool = False,
                       thermal_aug: bool = False,
                       hotspot_mining: bool = False,
                       incomplete_label_ignore: bool = False,
                       include_grayscale_mirrors: bool = False) -> dict[str, Any]:
        """Execute start training on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Training requires an explicit confirmed=true approval from the MCP host user.")
        if use_saved_folders and not data_yaml and not dataset_parent:
            saved_paths = self._fetch_saved_paths()
            if saved_paths.get("training_input"):
                dataset_parent = saved_paths["training_input"]
            if split_strategy == "testing_dataset" and not validation_dataset_dir and saved_paths.get("testing_data"):
                validation_dataset_dir = saved_paths["testing_data"]
        elif use_saved_folders and split_strategy == "testing_dataset" and not validation_dataset_dir:
            saved_paths = self._fetch_saved_paths()
            if saved_paths.get("testing_data"):
                validation_dataset_dir = saved_paths["testing_data"]
        if bool(data_yaml) == bool(dataset_parent):
            raise ValueError("Provide exactly one of data_yaml or dataset_parent (or set TrainingInputFolder in Settings -> Folder Paths).")
        request: dict[str, Any] = {
            "data_yaml": _bounded_text(data_yaml, "data_yaml") if data_yaml else None,
            "dataset_parent": _bounded_text(dataset_parent, "dataset_parent") if dataset_parent else None,
            "variant": variant,
            "epochs": epochs,
            "batch": batch,
            "validation_fraction": validation_fraction,
            "split_seed": split_seed,
            "split_strategy": split_strategy,
            "validation_dataset_dir": _bounded_text(validation_dataset_dir, "validation_dataset_dir") if validation_dataset_dir else None,
            "include_reviewed_missed_issues": bool(include_reviewed_missed_issues or feedback_only_training),
            "feedback_only_training": bool(feedback_only_training),
            "technology_filter": _bounded_text(technology_filter, "technology_filter", 40) if technology_filter else "all",
            **({"sequential_class_finetuning": True} if sequential_class_finetuning else {}),
            **({"one_cycle_lr": True} if one_cycle_lr else {}),
            **({"one_cycle_pct_start": max(0.05, min(0.50, float(one_cycle_pct_start)))} if one_cycle_pct_start is not None else {}),
            **({"val_period": max(1, min(50, int(val_period)))} if val_period is not None else {}),
            **({"cuda_fast_kernels": True} if cuda_fast_kernels else {}),
            **({"nwd_loss": True} if nwd_loss else {}),
            **({"freeze_bn_stats": True} if freeze_bn_stats else {}),
            **({"focus_classes": [int(c) for c in focus_classes]} if focus_classes else {}),
            **({"focus_replay_fraction": max(0.0, min(0.50, float(focus_replay_fraction)))} if focus_replay_fraction is not None else {}),
            **({"sequential_tech_order": str(sequential_tech_order)} if sequential_tech_order in {"poly_then_thinfilm", "thinfilm_then_poly"} else {}),
            **({"sequential_stage_epochs": max(1, min(500, int(sequential_stage_epochs)))} if sequential_stage_epochs is not None else {}),
            **({"sequential_consolidation_epochs": max(0, min(500, int(sequential_consolidation_epochs)))} if sequential_consolidation_epochs is not None else {}),
            **({"sequential_stage_lr0": float(sequential_stage_lr0)} if sequential_stage_lr0 is not None else {}),
            **({"sequential_consolidation_lr0": float(sequential_consolidation_lr0)} if sequential_consolidation_lr0 is not None else {}),
            **({"sequential_stage_freeze": max(0, min(500, int(sequential_stage_freeze)))} if sequential_stage_freeze is not None else {}),
            **({"imgsz_h": int(imgsz_h)} if imgsz_h is not None else {}),
            **({"imgsz_w": int(imgsz_w)} if imgsz_w is not None else {}),
        }
        # The API owns full Pydantic, path, dataset and worker-side validation.
        if se_attention:
            request["se_attention"] = True
        if thermal_aug:
            request["thermal_aug"] = True
        if hotspot_mining:
            request["hotspot_mining"] = True
        if incomplete_label_ignore:
            request["incomplete_label_ignore"] = True
        if include_grayscale_mirrors:
            request["include_grayscale_mirrors"] = True
        if cls_pw is not None:
            request.setdefault("params", {})["ClsPw"] = max(0.25, min(5.0, float(cls_pw)))
        payload = self.client.request("POST", "/api/v1/train", payload=request,
                                      tool="start_training", sensitive=True)
        return _select(payload, ("job_id", "run_id", "project_id", "status", "message"))

    def start_inference(self, *, confirmed: bool, mode: str, module_type: str,
                        asset_path: str | None = None, raw_folder_path: str | None = None,
                        weights_path: str | None = None,
                        reflectance_map_path: str | None = None,
                        hybrid_missed_defect_pipeline: bool = True,
                        filter_untrained_classes: bool = True,
                        enable_yoloe_pass2: bool | None = None,
                        yoloe_weights_path: str | None = None,
                        enable_legacy_heuristic_pass2: bool = False,
                        create_export_zip: bool | None = None,
                        auto_vlm_review: bool = True,
                        auto_vlm_gate_mode: str = "smart",
                        auto_vlm_min_apply_conf: float = 0.80,
                        force_grayscale: bool = False,
                        grayscale_fallback: bool = True) -> dict[str, Any]:
        """Execute start inference on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Inference requires an explicit confirmed=true approval from the MCP host user.")
        mode = _bounded_text(mode, "mode", 64)
        module_type = _bounded_text(module_type, "module_type", 40)
        request = {
            "mode": mode,
            "module_type": module_type,
            "asset_path": _bounded_text(asset_path, "asset_path") if asset_path else None,
            "reflectance_map_path": _bounded_text(reflectance_map_path, "reflectance_map_path") if reflectance_map_path else None,
            "raw_folder_path": _bounded_text(raw_folder_path, "raw_folder_path") if raw_folder_path else None,
            "weights_path": _bounded_text(weights_path, "weights_path") if weights_path else None,
            "hybrid_missed_defect_pipeline": bool(hybrid_missed_defect_pipeline),
            "filter_untrained_classes": bool(filter_untrained_classes),
            **({"enable_yoloe_pass2": bool(enable_yoloe_pass2)} if enable_yoloe_pass2 is not None else {}),
            **({"yoloe_weights_path": _bounded_text(yoloe_weights_path, "yoloe_weights_path", maximum=1024)} if yoloe_weights_path else {}),
            "enable_legacy_heuristic_pass2": bool(enable_legacy_heuristic_pass2),
            **({"create_export_zip": bool(create_export_zip)} if create_export_zip is not None else {}),
            "auto_vlm_review": bool(auto_vlm_review),
            "auto_vlm_gate_mode": str(auto_vlm_gate_mode or "smart").strip().lower(),
            "auto_vlm_min_apply_conf": max(0.50, min(1.0, float(auto_vlm_min_apply_conf))),
            "force_grayscale": bool(force_grayscale),
            "grayscale_fallback": bool(grayscale_fallback),
        }
        if not request["asset_path"] and not request["raw_folder_path"]:
            raise ValueError("Inference needs asset_path or raw_folder_path.")
        payload = self.client.request("POST", "/api/v1/detect", payload=request,
                                      tool="start_inference", sensitive=True)
        return _select(payload, ("job_id", "run_id", "project_id", "status", "message"))

    def detect_from_training_job(self, job_id: str, *, confirmed: bool, mode: str,
                                 module_type: str, asset_path: str | None = None,
                                 raw_folder_path: str | None = None,
                                 reflectance_map_path: str | None = None) -> dict[str, Any]:
        """Execute detect from training job on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Inference requires explicit approval.")
        job_id = _safe_id(job_id, "job_id")
        payload = {"mode": _bounded_text(mode, "mode", 64),
                   "module_type": _bounded_text(module_type, "module_type", 40),
                   "asset_path": _bounded_text(asset_path, "asset_path") if asset_path else None,
                   "reflectance_map_path": _bounded_text(reflectance_map_path, "reflectance_map_path") if reflectance_map_path else None,
                   "raw_folder_path": _bounded_text(raw_folder_path, "raw_folder_path") if raw_folder_path else None}
        if not payload["asset_path"] and not payload["raw_folder_path"]:
            raise ValueError("Select an inference source.")
        result = self.client.request("POST", f"/api/v1/train/jobs/{job_id}/detect",
                                     payload=payload, tool="detect_from_training_job",
                                     resource_id=job_id, sensitive=True)
        return _select(result, ("job_id", "run_id", "project_id", "status", "message",
                                "source_training_job_id", "source_model_id"))

    def cancel_job(self, job_id: str, *, confirmed: bool) -> dict[str, Any]:
        """Execute cancel job on ``SolarPVMCPService``."""
        job_id = _safe_id(job_id, "job_id")
        if confirmed is not True:
            raise PermissionError("Cancelling a job requires an explicit confirmed=true approval from the MCP host user.")
        payload = self.client.request("POST", f"/api/v1/jobs/{job_id}/cancel", payload={},
                                      tool="cancel_job", resource_id=job_id, sensitive=True)
        return _job_summary(payload)

    def pause_job(self, job_id: str, *, confirmed: bool) -> dict[str, Any]:
        """Pause an active training job only after explicit host-user approval."""
        job_id = _safe_id(job_id, "job_id")
        if confirmed is not True:
            raise PermissionError("Pausing a job requires an explicit confirmed=true approval from the MCP host user.")
        payload = self.client.request("POST", f"/api/v1/jobs/{job_id}/pause", payload={},
                                      tool="pause_job", resource_id=job_id, sensitive=True)
        return _job_summary(payload)

    def get_active_batch_folder_job(self) -> dict[str, Any]:
        """Execute get active batch folder job on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/detect/batch-folder-job/active", tool="get_active_batch_folder_job")
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {"active": False, "batch": None}

    def get_batch_folder_job_status(self, batch_id: str) -> dict[str, Any]:
        """Execute get batch folder job status on ``SolarPVMCPService``."""
        safe_bid = _safe_id(batch_id, "batch_id")
        payload = self.client.request("GET", f"/api/v1/detect/batch-folder-job/{safe_bid}/status",
                                      tool="get_batch_folder_job_status", resource_id=safe_bid)
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def start_batch_folder_detection(
        self, *, confirmed: bool, source_root: str | None = None, module_type: str | None = None,
        master_geojson_path: str | None = None, weights_path: str | None = None,
        auto_add_missed: bool = True, consolidate_technology_classes: bool = True,
        filter_untrained_classes: bool = True, use_saved_folders: bool = False,
        skip_completed_same_issues: bool = True,
        selected_tif_paths: list[str] | None = None,
    ) -> dict[str, Any]:
        """Execute start batch folder detection on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Batch Folder detection requires explicit host-user approval.")
        if use_saved_folders and not source_root:
            saved_paths = self._fetch_saved_paths()
            if saved_paths.get("detect_input"):
                source_root = saved_paths["detect_input"]
        if not source_root:
            raise ValueError("Provide source_root (or set DetectInputFolder in Settings -> Folder Paths).")
        req_body = {
            "source_root": _bounded_text(source_root, "source_root"),
            "module_type": _bounded_text(module_type, "module_type", 40) if module_type else None,
            "master_geojson_path": _bounded_text(master_geojson_path, "master_geojson_path") if master_geojson_path else None,
            "weights_path": _bounded_text(weights_path, "weights_path") if weights_path else None,
            "auto_add_missed": bool(auto_add_missed),
            "consolidate_technology_classes": bool(consolidate_technology_classes),
            "filter_untrained_classes": bool(filter_untrained_classes),
            "skip_completed_same_issues": bool(skip_completed_same_issues),
            **(
                {"selected_tif_paths": [_bounded_text(str(p), "selected_tif_paths") for p in selected_tif_paths if str(p or "").strip()]}
                if selected_tif_paths else {}
            ),
        }
        payload = self.client.request("POST", "/api/v1/detect/batch-folder-job", payload=req_body,
                                      tool="start_batch_folder_detection", sensitive=True)
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def cancel_batch_folder_job(self, batch_id: str, *, confirmed: bool, mode: str = "after_current") -> dict[str, Any]:
        """Execute cancel batch folder job on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Cancelling a Batch Folder job requires explicit host-user approval.")
        safe_bid = _safe_id(batch_id, "batch_id")
        norm_m = "immediate" if str(mode or "").strip().casefold() == "immediate" else "after_current"
        payload = self.client.request("POST", f"/api/v1/detect/batch-folder-job/{safe_bid}/cancel",
                                      payload={"mode": norm_m}, tool="cancel_batch_folder_job",
                                      resource_id=safe_bid, sensitive=True)
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def bulk_review_detections(
        self, job_id: str, detection_ids: list[str], *, confirmed: bool,
        status: str = "confirmed", excluded: bool | None = None, notes: str = "",
    ) -> dict[str, Any]:
        """Execute bulk review detections on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Bulk review requires explicit host-user approval.")
        safe_jid = _safe_id(job_id, "job_id")
        if not 1 <= len(detection_ids) <= 5000:
            raise ValueError("Provide 1–5000 detection_ids.")
        safe_ids = [_safe_id(did, "detection_id") for did in detection_ids]
        norm_st = str(status or "confirmed").strip().casefold()
        if norm_st not in {"confirmed", "rejected", "needs_review"}:
            raise ValueError("status must be confirmed, rejected, or needs_review.")
        req_body: dict[str, Any] = {
            "detection_ids": safe_ids,
            "status": norm_st,
            "notes": str(notes or "")[:1000],
        }
        if excluded is not None:
            req_body["excluded"] = bool(excluded)
        payload = self.client.request("POST", f"/api/v1/detect/{safe_jid}/detections/bulk-review",
                                      payload=req_body, tool="bulk_review_detections",
                                      resource_id=safe_jid, sensitive=True)
        return _select(payload, ("job_id", "status", "excluded", "updated_count", "skipped_count", "active_detection_count"))

    def get_missed_diagnostics_log(self, job_id: str) -> dict[str, Any]:
        """Execute get missed diagnostics log on ``SolarPVMCPService``."""
        safe_jid = _safe_id(job_id, "job_id")
        payload = self.client.request("GET", f"/api/v1/detect/{safe_jid}/missed-diagnostics-log",
                                      tool="get_missed_diagnostics_log", resource_id=safe_jid)
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def read_settings_mcp_policy(self) -> dict[str, Any]:
        """Read locked server-side MCP approval policy (McpAutoApproveMode, McpAllowRemoteAutoApprove) from Settings."""
        try:
            payload = self.client.request("GET", "/api/v1/settings", tool="read_mcp_afk_setting")
            if isinstance(payload, dict):
                ai_sec = payload.get("AI_COPILOT")
                if isinstance(ai_sec, dict):
                    raw_mode = str(ai_sec.get("McpAutoApproveMode") or "off").strip().casefold()
                    if raw_mode not in {"off", "scoped", "full"}:
                        raw_mode = "off"
                    unattended_bool = bool(ai_sec.get("McpUnattendedLocalAutoApprove", False))
                    if raw_mode == "off" and unattended_bool:
                        raw_mode = "scoped"
                    return {
                        "mode": raw_mode,
                        "unattended_local": bool(raw_mode != "off" or unattended_bool),
                        "allow_remote": bool(ai_sec.get("McpAllowRemoteAutoApprove", False)),
                    }
        except Exception:
            logging.getLogger(__name__).debug("Settings MCP policy check failed; defaulting off", exc_info=True)
        return {"mode": "off", "unattended_local": False, "allow_remote": False}

    def is_settings_unattended_local_auto_approve_enabled(self) -> bool:
        """Read Settings -> AI Advisor -> McpUnattendedLocalAutoApprove safely (fail-closed False on error)."""
        return bool(self.read_settings_mcp_policy().get("unattended_local", False))

    def get_vlm_training_status(self) -> dict[str, Any]:
        """Execute get vlm training status on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/train/vlm/status", tool="get_vlm_training_status")
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def start_vlm_candidate_evaluation(self, workspace_name: str, min_accuracy: float, *, confirmed: bool) -> dict[str, Any]:
        """Start supervised held-out evaluation, without modifying production VLM settings."""
        if confirmed is not True:
            raise PermissionError("Candidate evaluation requires confirmation.")
        payload = self.client.request("POST", "/api/v1/train/vlm/evaluate-managed", payload={"workspace_name": workspace_name, "min_accuracy": min_accuracy}, tool="start_vlm_candidate_evaluation", sensitive=True)
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def get_vlm_candidate_evaluation(self, job_id: str) -> dict[str, Any]:
        """Return the durable managed evaluation report or current sample progress."""
        payload = self.client.request("GET", f"/api/v1/train/vlm/evaluate-managed/{_safe_id(job_id, 'job_id')}", tool="get_vlm_candidate_evaluation")
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def scan_micro_anomalies(self, job_id: str, *, confirmed: bool) -> dict[str, Any]:
        """Request the bounded fast micro scan; proposals remain subject to review."""
        if confirmed is not True:
            raise PermissionError("Micro scan requires confirmation.")
        payload = {"job_id": _safe_id(job_id, "job_id"), "mode": "fast"}
        result = self.client.request("POST", "/api/v1/vlm/scan-micro", payload=payload,
                                     tool="scan_micro_anomalies", sensitive=True, timeout=120.0)
        return _sanitize_mcp_value(result) if isinstance(result, dict) else {}

    def get_vlm_learning_insights(self) -> dict[str, Any]:
        """Execute get vlm learning insights on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/train/vlm/learning-insights", tool="get_vlm_learning_insights")
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def prepare_vlm_training(self, config: dict[str, Any] | None = None, *, confirmed: bool) -> dict[str, Any]:
        """Execute prepare vlm training on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Preparing VLM training workspace requires confirmed=true approval.")
        payload = self.client.request(
            "POST", "/api/v1/train/vlm/prepare",
            payload=dict(config or {}),
            tool="prepare_vlm_training", sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def start_vlm_training(self, config: dict[str, Any] | None = None, *, confirmed: bool) -> dict[str, Any]:
        """Execute start vlm training on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Starting VLM LoRA/QLoRA fine-tuning requires confirmed=true approval.")
        payload = self.client.request(
            "POST", "/api/v1/train/vlm/start",
            payload=dict(config or {}),
            tool="start_vlm_training", sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def build_vlm_ollama_model(self, config: dict[str, Any] | None = None, *, confirmed: bool) -> dict[str, Any]:
        """Execute build vlm ollama model on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Building an Ollama VLM domain model requires confirmed=true approval.")
        payload = self.client.request(
            "POST", "/api/v1/train/vlm/build-ollama",
            payload=dict(config or {}),
            tool="build_vlm_ollama_model", sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def cancel_vlm_training(self, *, confirmed: bool) -> dict[str, Any]:
        """Execute cancel vlm training on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Cancelling VLM training requires confirmed=true approval.")
        payload = self.client.request(
            "POST", "/api/v1/train/vlm/cancel",
            payload={}, tool="cancel_vlm_training", sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def install_vlm_lora_deps(self, *, confirmed: bool) -> dict[str, Any]:
        """Execute install vlm lora deps on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Installing VLM LoRA dependencies requires confirmed=true approval.")
        payload = self.client.request(
            "POST", "/api/v1/train/vlm/install-deps",
            payload={}, tool="install_vlm_lora_deps", sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def get_training_and_vlm_data_inventory(
        self, folder_key: str = "all", subpath: str = "", max_depth: int = 3, limit: int = 200,
    ) -> dict[str, Any]:
        """Discover YOLO datasets, VLM SFT/LoRA/RAG training data, checkpoints, and subdirectories inside configured Settings folders."""
        payload = self.client.request(
            "POST",
            "/api/v1/system/mcp-data/inventory",
            payload={
                "folder_key": str(folder_key or "all").strip(),
                "subpath": str(subpath or "").strip(),
                "max_depth": max(1, min(6, int(max_depth))),
                "limit": max(1, min(500, int(limit))),
            },
            tool="get_training_and_vlm_data_inventory",
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def read_data_metadata_file(
        self, folder_key: str, relative_path: str, max_bytes: int = 32768, from_end: bool = False,
    ) -> dict[str, Any]:
        """Read bounded text metadata/manifest files (data.yaml, dataset_manifest.json, VLM .jsonl, RAG rules) inside a configured Settings folder."""
        payload = self.client.request(
            "POST",
            "/api/v1/system/mcp-data/read-file",
            payload={
                "folder_key": str(folder_key or "").strip(),
                "relative_path": _bounded_text(relative_path, "relative_path", maximum=500),
                "max_bytes": max(256, min(65536, int(max_bytes))),
                "from_end": bool(from_end),
            },
            tool="read_data_metadata_file",
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def get_gpu_status(self) -> dict[str, Any]:
        """Execute get gpu status on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/system/gpu-status", tool="get_gpu_status")
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def inspect_dataset(self, dataset_path: str, *, verify_images: bool = True, max_images: int = 10000) -> dict[str, Any]:
        """Execute inspect dataset on ``SolarPVMCPService``."""
        payload = self.client.request(
            "POST",
            "/api/v1/dataset/inspect",
            payload={
                "dataset_path": _bounded_text(dataset_path, "dataset_path", maximum=1024),
                "verify_images": bool(verify_images),
                "max_images": max(1, min(20000, int(max_images))),
            },
            tool="inspect_dataset",
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def prepare_vlm_dataset_from_yolo(self, config: dict[str, Any], *, confirmed: bool) -> dict[str, Any]:
        """Execute prepare vlm dataset from yolo on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Preparing a VLM dataset from YOLO-OBB annotations requires confirmed=true approval.")
        payload = self.client.request(
            "POST",
            "/api/v1/train/vlm/prepare-from-yolo",
            payload=dict(config),
            tool="prepare_vlm_dataset",
            sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def test_model(self, config: dict[str, Any]) -> dict[str, Any]:
        """Execute test model on ``SolarPVMCPService``."""
        payload = self.client.request(
            "POST",
            "/api/v1/train/vlm/evaluate",
            payload=dict(config),
            tool="test_model",
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def compare_models(self, config: dict[str, Any]) -> dict[str, Any]:
        """Execute compare models on ``SolarPVMCPService``."""
        payload = self.client.request(
            "POST",
            "/api/v1/models/compare",
            payload=dict(config),
            tool="compare_models",
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def export_model(self, config: dict[str, Any], *, confirmed: bool) -> dict[str, Any]:
        """Execute export model on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Exporting a model requires confirmed=true approval.")
        payload = self.client.request(
            "POST",
            "/api/v1/models/export",
            payload=dict(config),
            tool="export_model",
            sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def register_model(self, config: dict[str, Any], *, confirmed: bool) -> dict[str, Any]:
        """Execute register model on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Registering a model requires confirmed=true approval.")
        payload = self.client.request(
            "POST",
            "/api/v1/models/register",
            payload=dict(config),
            tool="register_model",
            sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def get_scheduler_status(self) -> dict[str, Any]:
        """Execute get scheduler status on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/train/scheduler/status", tool="get_scheduler_status")
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def intervene_scheduler_copilot(self, *, reason: str, confirmed: bool) -> dict[str, Any]:
        """Execute intervene scheduler copilot on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Human Intervention requires confirmed=true approval.")
        payload = self.client.request(
            "POST",
            "/api/v1/train/scheduler/copilot/intervene",
            payload={"reason": str(reason or "MCP Human Intervention")[:300]},
            tool="intervene_scheduler_copilot",
            sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def add_scheduler_run(self, config: dict[str, Any], *, confirmed: bool) -> dict[str, Any]:
        """Execute add scheduler run on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Adding a sequential training run requires confirmed=true approval.")
        payload = self.client.request(
            "POST",
            "/api/v1/train/scheduler/add-run",
            payload=dict(config),
            tool="add_scheduler_run",
            sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def start_training_scheduler(self, config: dict[str, Any], *, confirmed: bool) -> dict[str, Any]:
        """Execute start training scheduler on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Starting the sequential training scheduler requires confirmed=true approval.")
        payload = self.client.request(
            "POST",
            "/api/v1/train/scheduler/start",
            payload=dict(config),
            tool="start_training_scheduler",
            sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def stop_training_scheduler(self, *, cancel_active_job: bool = False, confirmed: bool) -> dict[str, Any]:
        """Execute stop training scheduler on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Stopping the sequential training scheduler requires confirmed=true approval.")
        payload = self.client.request(
            "POST",
            "/api/v1/train/scheduler/stop",
            payload={"cancel_active_job": bool(cancel_active_job)},
            tool="stop_training_scheduler",
            sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def skip_scheduler_run(self, *, confirmed: bool) -> dict[str, Any]:
        """Execute skip scheduler run on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Skipping the active scheduled run requires confirmed=true approval.")
        payload = self.client.request(
            "POST",
            "/api/v1/train/scheduler/skip",
            payload={},
            tool="skip_scheduler_run",
            sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def get_settings(self) -> dict[str, Any]:
        """Execute get settings on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/settings", tool="get_settings")
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def update_settings(self, values: dict[str, Any], *, confirmed: bool) -> dict[str, Any]:
        """Execute update settings on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Updating application settings requires confirmed=true approval.")
        ai_sec = (values or {}).get("AI_COPILOT") if isinstance(values, dict) else None
        if isinstance(ai_sec, dict) and any(
            str(k).strip().casefold() in {"mcpautoapprovemode", "mcpunattendedlocalautoapprove", "mcpallowremoteautoapprove"}
            for k in ai_sec
        ):
            raise PermissionError("MCP clients cannot modify their own MCP approval policy.")
        payload = self.client.request(
            "PUT", "/api/v1/settings", payload={"values": dict(values)}, tool="update_settings", sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def get_ui_state(self) -> dict[str, Any]:
        """Execute get ui state on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/ui-state", tool="get_ui_state")
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def update_ui_state(self, state_patch: dict[str, Any], *, confirmed: bool) -> dict[str, Any]:
        """Execute update ui state on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Updating UI state requires confirmed=true approval.")
        payload = self.client.request(
            "PUT", "/api/v1/ui-state", payload={"values": dict(state_patch)}, tool="update_ui_state", sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def create_project(self, name: str, settings_doc: dict[str, Any] | None = None, *, confirmed: bool) -> dict[str, Any]:
        """Execute create project on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Creating a project requires confirmed=true approval.")
        payload = self.client.request(
            "POST",
            "/api/v1/projects",
            payload={"name": _bounded_text(name, "name", maximum=160), "settings": dict(settings_doc or {})},
            tool="create_project",
            sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def list_models(self) -> dict[str, Any]:
        """Execute list models on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/models", tool="list_models")
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {"models": _sanitize_mcp_value(payload)}

    def set_active_model(self, model_path: str, *, confirmed: bool) -> dict[str, Any]:
        """Execute set active model on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Changing the active inference model requires confirmed=true approval.")
        payload = self.client.request(
            "POST",
            "/api/v1/models/active",
            payload={"weights_path": _bounded_text(model_path, "model_path", maximum=1024)},
            tool="set_active_model",
            sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def save_scheduler_lists(self, lists_payload: list[dict[str, Any]], *, confirmed: bool) -> dict[str, Any]:
        """Execute save scheduler lists on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Saving sequential run lists requires confirmed=true approval.")
        payload = self.client.request(
            "POST",
            "/api/v1/train/scheduler/lists",
            payload={"lists": list(lists_payload)},
            tool="save_scheduler_lists",
            sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def resume_scheduler_copilot(self, *, confirmed: bool, resume_interrupted_queue: bool = False) -> dict[str, Any]:
        """Execute resume scheduler copilot on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Resuming Autonomous Copilot requires confirmed=true approval.")
        if resume_interrupted_queue:
            payload = self.client.request(
                "POST",
                "/api/v1/train/scheduler/resume-interrupted",
                payload={"reattach_copilot": True},
                tool="resume_scheduler_copilot",
                sensitive=True,
            )
        else:
            payload = self.client.request(
                "POST", "/api/v1/train/scheduler/copilot/resume", payload={}, tool="resume_scheduler_copilot", sensitive=True,
            )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def list_vlm_rag_rules(self, project_id: str | None = None) -> dict[str, Any]:
        """Execute list vlm rag rules on ``SolarPVMCPService``."""
        qp = {"project_id": _safe_id(project_id, "project_id")} if project_id else None
        payload = self.client.request("GET", "/api/v1/vlm/rag/rules", tool="list_vlm_rag_rules", query_params=qp)
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {"rules": _sanitize_mcp_value(payload)}

    def save_vlm_rag_rule(self, rule_payload: dict[str, Any], *, confirmed: bool) -> dict[str, Any]:
        """Execute save vlm rag rule on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Saving a VLM RAG rule requires confirmed=true approval.")
        payload = self.client.request(
            "POST", "/api/v1/vlm/rag/rules", payload=dict(rule_payload), tool="save_vlm_rag_rule", sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def delete_vlm_rag_rule(self, rule_id: str, *, project_id: str | None = None, confirmed: bool) -> dict[str, Any]:
        """Execute delete vlm rag rule on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Deleting a VLM RAG rule requires confirmed=true approval.")
        safe_rid = _safe_id(rule_id, "rule_id")
        qp = {"project_id": _safe_id(project_id, "project_id")} if project_id else None
        payload = self.client.request(
            "DELETE", f"/api/v1/vlm/rag/rules/{safe_rid}", tool="delete_vlm_rag_rule", resource_id=safe_rid, sensitive=True, query_params=qp,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def list_training_feedback(self, project_id: str | None = None) -> dict[str, Any]:
        """Execute list training feedback on ``SolarPVMCPService``."""
        qp = {"project_id": _safe_id(project_id, "project_id")} if project_id else None
        payload = self.client.request("GET", "/api/v1/train/feedback", tool="list_training_feedback", query_params=qp)
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def clear_training_feedback(self, pools: list[str], *, project_id: str | None = None, confirmed: bool) -> dict[str, Any]:
        """Execute clear training feedback on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Clearing training feedback pools requires confirmed=true approval.")
        body: dict[str, Any] = {"pools": [str(p).strip() for p in pools if str(p).strip()]}
        if project_id:
            body["project_id"] = _safe_id(project_id, "project_id")
        payload = self.client.request(
            "POST", "/api/v1/train/feedback/clear", payload=body, tool="clear_training_feedback", sensitive=True,
        )
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def get_qgis_transfer_status(self) -> dict[str, Any]:
        """Report redacted QGIS direct-link transfer receipt, progress and throughput."""
        result = self.client.request("GET", "/api/v1/plugin/transfer-status", tool="get_qgis_transfer_status")
        return _sanitize_mcp_value(result) if isinstance(result, dict) else {}

    def get_storage_status(self) -> dict[str, Any]:
        """Inspect application storage without modifying any files."""
        result = self.client.request("GET", "/api/v1/system/maintenance/storage", tool="get_storage_status", timeout=120.0)
        return _sanitize_mcp_value(result) if isinstance(result, dict) else {}

    def clear_application_cache(self, *, confirmed: bool) -> dict[str, Any]:
        """Clear only disposable caches; preserve models, exports, backups and dependencies."""
        if confirmed is not True:
            raise PermissionError("Clearing application cache requires explicit approval.")
        result = self.client.request(
            "POST", "/api/v1/system/maintenance/clear-cache",
            payload={"include_old_zips": False, "include_pip_cache": False},
            tool="clear_application_cache", sensitive=True, timeout=600.0,
        )
        return _sanitize_mcp_value(result) if isinstance(result, dict) else {}

    def get_backend_restart_status(self) -> dict[str, Any]:
        """Inspect the supervised desktop restart capability."""
        result = self.client.request("GET", "/api/v1/system/backend/restart-status", tool="get_backend_restart_status")
        return _sanitize_mcp_value(result) if isinstance(result, dict) else {}

    def restart_backend(self, *, confirmed: bool) -> dict[str, Any]:
        """Request the existing graceful, same-port supervised restart; never force-stop workers."""
        if confirmed is not True:
            raise PermissionError("Restarting the backend requires explicit approval.")
        result = self.client.request(
            "POST", "/api/v1/system/backend/restart",
            payload={"confirm": True}, tool="restart_backend", sensitive=True,
        )
        return _sanitize_mcp_value(result) if isinstance(result, dict) else {}

    def run_all_tests(self, *, filter_expr: str | None = None, confirmed: bool) -> dict[str, Any]:
        """Execute run all tests on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Running the full test suite requires confirmed=true approval.")
        body = {"filter_expr": filter_expr} if filter_expr else {}
        payload = self.client.request("POST", "/api/v1/tests/run-all", payload=body, tool="run_all_tests", sensitive=True)
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def get_test_runner_status(self) -> dict[str, Any]:
        """Execute get test runner status on ``SolarPVMCPService``."""
        payload = self.client.request("GET", "/api/v1/tests/status", tool="get_test_runner_status")
        return _sanitize_mcp_value(payload) if isinstance(payload, dict) else {}

    def api_request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        query_params: dict[str, Any] | None = None,
        confirmed: bool,
    ) -> dict[str, Any]:
        """Full-control REST API executor across all Parent-Folder-jailed /api/v1/* endpoints (requires full MCP connector mode)."""
        if confirmed is not True:
            raise PermissionError("Direct API execution requires full MCP connector approval.")
        clean_p = str(path or "").rstrip("/")
        if clean_p in {
            "/api/v1/system/mcp/policy",
            "/api/v1/system/mcp/auto-configure",
            "/api/v1/backup/restore",
            "/api/v1/system/open-folder",
            "/api/v1/browse",
            "/api/v1/workspace/browse",
        }:
            raise PermissionError(f"Endpoint '{clean_p}' is blocked for MCP clients to preserve Parent-Folder isolation.")
        res = self.client.request(
            method,
            path,
            payload=payload,
            query_params=query_params,
            tool="api_request",
            sensitive=(str(method or "GET").upper() != "GET"),
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {"result": _sanitize_mcp_value(res)}

    def write_data_file(
        self,
        folder_key: str,
        relative_path: str,
        content: str | None = None,
        *,
        search_text: str | None = None,
        replace_text: str | None = None,
        replace_all: bool = False,
        confirmed: bool,
    ) -> dict[str, Any]:
        """Execute write data file on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Writing data files requires full MCP connector approval.")
        body: dict[str, Any] = {
            "folder_key": str(folder_key or "").strip(),
            "relative_path": _bounded_text(relative_path, "relative_path", maximum=500),
            "replace_all": bool(replace_all),
        }
        if content is not None:
            body["content"] = str(content)
        if search_text is not None:
            body["search_text"] = str(search_text)
        if replace_text is not None:
            body["replace_text"] = str(replace_text)
        res = self.client.request(
            "POST",
            "/api/v1/system/mcp-data/write-file",
            payload=body,
            tool="write_data_file",
            sensitive=True,
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {}

    def read_source_file(self, relative_path: str, *, start_line: int = 1, end_line: int = 400, confirmed: bool) -> dict[str, Any]:
        """Execute read source file on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Reading application source requires full MCP connector approval.")
        res = self.client.request(
            "POST",
            "/api/v1/system/mcp-source/read",
            payload={
                "relative_path": _bounded_text(relative_path, "relative_path", maximum=500),
                "start_line": max(1, int(start_line)),
                "end_line": max(1, int(end_line)),
            },
            tool="read_source_file",
            sensitive=True,
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {}

    def edit_source_file(
        self,
        relative_path: str,
        *,
        content: str | None = None,
        search_text: str | None = None,
        replace_text: str | None = None,
        replace_all: bool = False,
        confirmed: bool,
    ) -> dict[str, Any]:
        """Execute edit source file on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Editing application source requires full MCP connector approval.")
        body: dict[str, Any] = {
            "relative_path": _bounded_text(relative_path, "relative_path", maximum=500),
            "replace_all": bool(replace_all),
        }
        if content is not None:
            body["content"] = str(content)
        if search_text is not None:
            body["search_text"] = str(search_text)
        if replace_text is not None:
            body["replace_text"] = str(replace_text)
        res = self.client.request(
            "POST",
            "/api/v1/system/mcp-source/write",
            payload=body,
            tool="edit_source_file",
            sensitive=True,
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {}

    def delete_source_file(self, relative_path: str, *, confirmed: bool) -> dict[str, Any]:
        """Execute delete source file on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Deleting application source requires full MCP connector approval.")
        res = self.client.request(
            "POST",
            "/api/v1/system/mcp-source/delete",
            payload={"relative_path": _bounded_text(relative_path, "relative_path", maximum=500)},
            tool="delete_source_file",
            sensitive=True,
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {}

    def reload_workers(self, *, force: bool = False, confirmed: bool) -> dict[str, Any]:
        """Execute reload workers on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Reloading worker processes requires full MCP connector approval.")
        res = self.client.request(
            "POST",
            "/api/v1/system/mcp-source/reload-workers",
            payload={"force": bool(force)},
            tool="reload_workers",
            sensitive=True,
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {}

    def apply_settings_preset(self, preset_name: str, *, confirmed: bool) -> dict[str, Any]:
        """Execute apply settings preset on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Applying a settings preset requires confirmed=true approval.")
        safe_preset = _safe_id(preset_name, "preset_name")
        res = self.client.request(
            "POST",
            f"/api/v1/settings/preset/{safe_preset}",
            payload={},
            tool="apply_settings_preset",
            resource_id=safe_preset,
            sensitive=True,
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {}

    def delete_training_run(self, run_name: str, *, confirmed: bool) -> dict[str, Any]:
        """Execute delete training run on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Deleting a training run requires confirmed=true approval.")
        safe_rn = _safe_metrics_run_name(run_name)
        res = self.client.request(
            "DELETE",
            f"/api/v1/train/runs/{safe_rn}",
            tool="delete_training_run",
            resource_id=safe_rn,
            sensitive=True,
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {}

    def delete_data_file(self, folder_key: str, relative_path: str, *, confirmed: bool) -> dict[str, Any]:
        """Execute delete data file on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Deleting data files requires full MCP connector approval.")
        res = self.client.request(
            "POST",
            "/api/v1/system/mcp-data/delete-file",
            payload={
                "folder_key": str(folder_key or "").strip(),
                "relative_path": _bounded_text(relative_path, "relative_path", maximum=500),
            },
            tool="delete_data_file",
            sensitive=True,
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {}

    def list_source_files(self, *, subpath: str = "", limit: int = 300, confirmed: bool) -> dict[str, Any]:
        """Execute list source files on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Listing application source files requires full MCP connector approval.")
        res = self.client.request(
            "POST",
            "/api/v1/system/mcp-source/list",
            payload={"subpath": str(subpath or "").strip(), "limit": max(1, min(2000, int(limit)))},
            tool="list_source_files",
            sensitive=True,
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {}

    def search_source(self, query: str, *, subpath: str = "thermoai", max_matches: int = 60, case_sensitive: bool = False, confirmed: bool) -> dict[str, Any]:
        """Execute search source on ``SolarPVMCPService``."""
        if confirmed is not True:
            raise PermissionError("Searching application source requires full MCP connector approval.")
        res = self.client.request(
            "POST",
            "/api/v1/system/mcp-source/search",
            payload={
                "query": _bounded_text(query, "query", maximum=200),
                "subpath": str(subpath or "thermoai").strip(),
                "max_matches": max(1, min(200, int(max_matches))),
                "case_sensitive": bool(case_sensitive),
            },
            tool="search_source",
            sensitive=True,
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {}

    def get_system_logs(self, *, lines: int = 200) -> dict[str, Any]:
        """Execute get system logs on ``SolarPVMCPService``."""
        res = self.client.request(
            "GET",
            "/api/v1/system/logs",
            query_params={"lines": max(10, min(2000, int(lines)))},
            tool="get_system_logs",
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {"logs": _sanitize_mcp_value(res)}

    def get_worker_logs(self, *, kind: str = "train", lines: int = 200) -> dict[str, Any]:
        """Execute get worker logs on ``SolarPVMCPService``."""
        safe_kind = str(kind or "train").strip().lower()
        if safe_kind not in {"train", "detect", "missed"}:
            safe_kind = "train"
        res = self.client.request(
            "GET",
            "/api/v1/system/worker-logs",
            query_params={"kind": safe_kind, "tail": max(10, min(500, int(lines)))},
            tool="get_worker_logs",
        )
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {"logs": _sanitize_mcp_value(res)}

    def get_training_log(self, *, run_name: str | None = None, job_id: str | None = None, lines: int = 200) -> dict[str, Any]:
        """Execute get training log on ``SolarPVMCPService``."""
        qp: dict[str, Any] = {}
        if run_name:
            qp["run_name"] = _safe_metrics_run_name(run_name)
        if job_id:
            qp["job_id"] = _safe_id(job_id, "job_id")
        res = self.client.request(
            "GET", "/api/v1/train/log", query_params=(qp or None), tool="get_training_log", allow_text=True,
        )
        if isinstance(res, dict) and isinstance(res.get("text"), str):
            cap = max(10, min(2000, int(lines)))
            tail_lines = res["text"].splitlines()[-cap:]
            return {
                "ok": True,
                "run_name": run_name,
                "job_id": job_id,
                "line_count": len(tail_lines),
                "content": _sanitize_mcp_value("\n".join(tail_lines)),
            }
        return _sanitize_mcp_value(res) if isinstance(res, dict) else {"log": _sanitize_mcp_value(res)}

    def resume_job(self, job_id: str, *, confirmed: bool) -> dict[str, Any]:
        """Resume a cooperatively paused training job after explicit host-user approval."""
        job_id = _safe_id(job_id, "job_id")
        if confirmed is not True:
            raise PermissionError("Resuming a job requires an explicit confirmed=true approval from the MCP host user.")
        payload = self.client.request("POST", f"/api/v1/jobs/{job_id}/resume", payload={},
                                      tool="resume_job", resource_id=job_id, sensitive=True)
        return _job_summary(payload)


def _job_summary(value: Any) -> dict[str, Any]:
    summary = _select(value, ("id", "job_id", "project_id", "run_id", "kind", "status", "phase",
                              "message", "progress_percent", "created_at", "updated_at"))
    progress = value.get("progress") if isinstance(value, dict) else None
    if isinstance(progress, dict):
        summary["progress"] = _select(progress, ("percent", "current", "total", "stage", "completed", "processed", "skipped", "pause_state"))
    phase_low = str(summary.get("phase") or "").strip().lower()
    pause_low = str((progress or {}).get("pause_state") or "").strip().lower() if isinstance(progress, dict) else ""
    if str(summary.get("status") or "").strip().lower() == "running" and (phase_low in {"paused", "pause_requested"} or pause_low == "paused"):
        summary["effective_status"] = "paused"
    else:
        summary["effective_status"] = summary.get("status")
    return summary


async def run_copilot_chat(
    service: SolarPVMCPService, message: str, conversation_id: str | None,
    request_approval: Callable[[str], Awaitable[bool]],
) -> dict[str, Any]:
    """Run one Co-Pilot turn and resolve every staged mutation through host elicitation."""
    response = service.copilot_chat(message, conversation_id=conversation_id)
    conversation = str(response["conversation_id"])
    action_results: list[dict[str, Any]] = []
    for action in response.get("pending_actions", [])[:5]:
        if not isinstance(action, dict):
            continue
        name = str(action.get("tool") or "")
        token = str(action.get("token") or "")
        if not re.fullmatch(r"[0-9a-f]{32}", token):
            action_results.append({"tool": name[:80], "status": "rejected",
                                   "message": "SolarPV returned an invalid action token; no action was executed."})
            continue
        if name not in COPILOT_ACTIONS:
            try:
                service.decline_copilot_action(token, conversation, action_name="unsupported_action")
            except (MCPServiceError, ValueError, PermissionError):
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 1186")
            action_results.append({"tool": name[:80], "status": "rejected",
                                   "message": "This MCP version does not support the proposed action; it was declined."})
            continue
        approved = False
        approval_error = False
        try:
            approved = await request_approval(_copilot_approval_message(action)) is True
        except Exception:  # An unavailable host elicitation is a fail-closed decline.
            approval_error = True
        try:
            if approved:
                result = service.execute_copilot_action(token, conversation, action_name=name)
                action_results.append({"tool": name, "status": "executed",
                                       "result": _sanitize_mcp_value(result)})
            else:
                service.decline_copilot_action(token, conversation, action_name=name)
                action_results.append({"tool": name,
                    "status": "approval_unavailable" if approval_error else "declined",
                    "message": "The MCP host did not provide an affirmative user approval; no action was executed."})
        except (MCPServiceError, ValueError, PermissionError) as exc:
            action_results.append({"tool": name, "status": "failed",
                                   "message": _sanitize_mcp_value(str(exc))})
    safe_tool_results = _sanitize_mcp_value(response.get("tool_results", []))
    return {"conversation_id": conversation, "reply": _sanitize_mcp_value(response.get("reply", "")),
            "tool_results": safe_tool_results, "action_results": action_results,
            "provider": response.get("provider"), "fallback_used": response.get("fallback_used", False)}


def resolve_mcp_transport_config(argv: list[str] | None = None) -> dict[str, Any]:
    """Parse CLI/env MCP transport config supporting stdio (Claude/Cursor/Codex) and Streamable HTTP / SSE (ChatGPT Developer Mode)."""
    parser = argparse.ArgumentParser(description="HelioRise SolarPV MCP Server (stdio, streamable-http, sse)")
    parser.add_argument(
        "--transport",
        default=os.environ.get("SOLARPV_MCP_TRANSPORT", "stdio"),
        choices=("stdio", "streamable-http", "sse"),
        help="MCP transport: 'stdio' (local desktop), 'streamable-http' (ChatGPT/remote /mcp), or 'sse' (legacy HTTP).",
    )
    parser.add_argument("--host", default=os.environ.get("SOLARPV_MCP_HOST", "127.0.0.1"), help="Bind host for HTTP transports.")
    parser.add_argument("--port", type=int, default=int(os.environ.get("SOLARPV_MCP_PORT", "8766") or "8766"), help="Bind port for HTTP transports.")
    parser.add_argument(
        "--streamable-http-path",
        default=os.environ.get("SOLARPV_MCP_HTTP_PATH", "/mcp"),
        help="Endpoint path for Streamable HTTP (default: /mcp).",
    )
    parser.add_argument(
        "--stateless-http",
        action="store_true",
        default=os.environ.get("SOLARPV_MCP_STATELESS_HTTP", "").strip().casefold() in {"1", "true", "yes", "on"},
        help="Run Streamable HTTP in stateless mode (recommended for ChatGPT remote connectors behind HTTPS reverse proxies).",
    )
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        default=os.environ.get("SOLARPV_MCP_ALLOW_REMOTE", "").strip().casefold() in {"1", "true", "yes", "on"},
        help="Explicitly allow binding HTTP MCP transport to a non-loopback address (use behind HTTPS/OAuth/Cloudflare Tunnel).",
    )
    parser.add_argument(
        "--keepalive-seconds",
        type=float,
        default=resolve_mcp_keepalive_interval_seconds(),
        help="Periodic MCP keepalive progress heartbeat interval in seconds during long tool calls (default: 15.0).",
    )
    args = parser.parse_args(argv if argv is not None else [])
    transport = str(args.transport or "stdio").strip().lower()
    host = str(args.host or "127.0.0.1").strip()
    port = max(1, min(65535, int(args.port)))
    http_path = str(args.streamable_http_path or "/mcp").strip()
    if not http_path.startswith("/"):
        http_path = "/" + http_path
    is_loopback_host = host.casefold() in {"127.0.0.1", "localhost", "::1"}
    if transport != "stdio" and not is_loopback_host and not bool(args.allow_remote):
        raise MCPConfigurationError(
            f"Refusing to bind MCP {transport} server to non-loopback host {host!r} without --allow-remote "
            "(or SOLARPV_MCP_ALLOW_REMOTE=1). Bind to 127.0.0.1 and expose via an authenticated HTTPS tunnel for ChatGPT."
        )
    return {
        "transport": transport,
        "host": host,
        "port": port,
        "streamable_http_path": http_path,
        "stateless_http": bool(args.stateless_http),
        "allow_remote": bool(args.allow_remote),
        "keepalive_seconds": resolve_mcp_keepalive_interval_seconds(args.keepalive_seconds),
    }


def create_mcp_server(
    service: SolarPVMCPService | None = None,
    *,
    host: str = "127.0.0.1",
    port: int = 8766,
    streamable_http_path: str = "/mcp",
    stateless_http: bool = False,
):
    """Create the official MCP SDK v1 server with explicit, allowlisted tools (stdio, Streamable HTTP, and SSE)."""
    try:
        from mcp.server.fastmcp import Context, FastMCP
        from pydantic import BaseModel, Field
    except ImportError as exc:
        raise RuntimeError("Install the optional SolarPV MCP extra: pip install '.[mcp]'.") from exc
    service = service or SolarPVMCPService(SolarPVApiClient())
    # FastMCP resolves postponed annotations against each tool's module globals.
    globals()["Context"] = Context
    try:
        server = FastMCP(
            "SolarPV AI Advisor",
            host=host,
            port=int(port),
            streamable_http_path=streamable_http_path,
            stateless_http=bool(stateless_http),
        )
    except TypeError:
        server = FastMCP("SolarPV AI Advisor")

    class _UserApproval(BaseModel):
        approve: bool = Field(description="Approve this SolarPV operation")

    async def _approved(ctx: Context, message: str, *, tool: str | None = None, resource_id: str | None = None) -> bool:
        # HR-84-MCP-AUTO-APPROVE: Optional loopback-only unattended mode via SOLARPV_MCP_AUTO_APPROVE
        # or SOLARPV_MCP_AUTO_APPROVE_TOOLS (default OFF; always blocked on remote/hosted URLs).
        client_obj = getattr(service, "client", None)
        api_url = getattr(client_obj, "api_url", "") or getattr(client_obj, "base_url", "")
        s_pol = (
            await asyncio.to_thread(service.read_settings_mcp_policy)
            if hasattr(service, "read_settings_mcp_policy")
            else {"mode": "off", "unattended_local": False, "allow_remote": False}
        )
        policy = resolve_mcp_auto_approve_policy(
            api_url,
            settings_auto_approve=bool(s_pol.get("unattended_local", False)),
            settings_mode=str(s_pol.get("mode") or "off"),
            settings_allow_remote=bool(s_pol.get("allow_remote", False)),
        )
        norm_tool = str(tool or "").strip().casefold()
        if policy["enabled"] and (policy["allow_all"] or (norm_tool and norm_tool in policy["allowed_tools"])):
            audit = getattr(getattr(service, "client", None), "audit", None)
            if audit is not None:
                audit.write(norm_tool or "mcp_action", "auto_approved", resource_id=resource_id, outcome=policy["mode"])
            return True
        # Default fail-closed host-to-user elicitation (with graceful fallback message for clients like ChatGPT without elicitation).
        try:
            result = await ctx.elicit(message=message, schema=_UserApproval)
            return result.action == "accept" and bool(result.data and result.data.approve)
        except Exception as exc:
            audit = getattr(getattr(service, "client", None), "audit", None)
            if audit is not None:
                audit.write(norm_tool or "mcp_action", "elicitation_unavailable", resource_id=resource_id, outcome="blocked")
            raise MCPServiceError(
                f"Action '{norm_tool or 'tool'}' requires approval, and this MCP client does not support interactive elicitation ({type(exc).__name__}). "
                "Enable 'Unattended Local MCP Auto-Approve' in HelioRise Settings -> AI Co-Pilot (or set SOLARPV_MCP_AUTO_APPROVE=1 on loopback) to allow AFK execution."
            ) from exc

    def _record_declined(tool: str, resource_id: str | None = None) -> None:
        audit = getattr(getattr(service, "client", None), "audit", None)
        if audit is not None:
            audit.write(tool, "declined", resource_id=resource_id, outcome="user_declined")

    def _require_full_connector_mode(tool: str, resource_id: str | None = None) -> dict[str, Any]:
        """Strictly gate full-edit/full-write tools to MCP connector 'full' auto-approve mode ONLY."""
        client_obj = getattr(service, "client", None)
        api_url = getattr(client_obj, "api_url", "") or getattr(client_obj, "base_url", "")
        s_pol = (
            service.read_settings_mcp_policy()
            if hasattr(service, "read_settings_mcp_policy")
            else {"mode": "off", "unattended_local": False, "allow_remote": False}
        )
        pol = resolve_mcp_auto_approve_policy(
            api_url,
            settings_auto_approve=bool(s_pol.get("unattended_local", False)),
            settings_mode=str(s_pol.get("mode") or "off"),
            settings_allow_remote=bool(s_pol.get("allow_remote", False)),
        )
        if not (pol["enabled"] and pol["allow_all"]):
            audit = getattr(client_obj, "audit", None)
            if audit is not None:
                audit.write(tool, "full_mode_required", resource_id=resource_id, outcome=pol["mode"])
            raise PermissionError(
                f"Tool '{tool}' requires FULL edit & write access in the MCP connector "
                "(select 'Auto-approve all tools (full)' + click 'Save & Lock Policy' in HelioRise, or set SOLARPV_MCP_AUTO_APPROVE=1)."
            )
        audit = getattr(client_obj, "audit", None)
        if audit is not None:
            audit.write(tool, "full_mode_granted", resource_id=resource_id, outcome=pol["mode"])
        return pol

    @server.tool()
    async def solarpv_health() -> dict[str, Any]:
        """Read the health/version contract of the configured SolarPV API."""
        return await asyncio.to_thread(service.health)

    @server.tool()
    async def solarpv_get_mcp_policy() -> dict[str, Any]:
        """Read whether optional loopback-only MCP auto-approval is off, scoped, or full."""
        client_obj = getattr(service, "client", None)
        api_url = getattr(client_obj, "api_url", "") or getattr(client_obj, "base_url", "")
        s_pol = (
            await asyncio.to_thread(service.read_settings_mcp_policy)
            if hasattr(service, "read_settings_mcp_policy")
            else {"mode": "off", "unattended_local": False, "allow_remote": False}
        )
        pol = resolve_mcp_auto_approve_policy(
            api_url,
            settings_auto_approve=bool(s_pol.get("unattended_local", False)),
            settings_mode=str(s_pol.get("mode") or "off"),
            settings_allow_remote=bool(s_pol.get("allow_remote", False)),
        )
        return {
            "enabled": bool(pol["enabled"]),
            "mode": pol["mode"],
            "allow_all": bool(pol["allow_all"]),
            "allowed_tools": sorted(pol["allowed_tools"]),
            "loopback": bool(pol["loopback"]),
            "localized_to_parent_and_app_folders": True,
            "self_escalation_blocked": True,
        }

    @server.tool()
    async def solarpv_get_saved_workspace_status() -> dict[str, Any]:
        """Check whether TrainingInputFolder, TestingDataFolder, DetectInputFolder, WeightsFolder, and BaseModel are saved in web-app settings (returns booleans and folder names only)."""
        return await asyncio.to_thread(service.get_saved_workspace_status)

    @server.tool()
    async def solarpv_list_training_runs(mode: str = "all", limit: int = 25) -> list[dict[str, Any]]:
        """List standard and/or sequential training runs (`mode`: 'all', 'standard', or 'sequential') with stage counts and final metrics."""
        return await asyncio.to_thread(service.list_training_runs, mode=mode, limit=limit)

    @server.tool()
    async def solarpv_get_live_training_metrics() -> dict[str, Any]:
        """Read current training telemetry without changing the job."""
        return await asyncio.to_thread(service.get_live_training_metrics)

    @server.tool()
    async def solarpv_get_training_metrics(run_name: str, max_epochs: int = 100,
                                     stage_index: int | None = None) -> dict[str, Any]:
        """Read normal or sequential per-stage training metrics, loss curves, and consolidated Hotspot/Cell Failure classwise accuracy."""
        return await asyncio.to_thread(service.get_training_metrics, run_name, max_epochs, stage_index=stage_index)

    @server.tool()
    async def solarpv_list_projects() -> list[dict[str, Any]]:
        """List up to 100 SolarPV projects using path-free summary fields."""
        return await asyncio.to_thread(service.list_projects)

    @server.tool()
    async def solarpv_get_project_summary(project_id: str) -> dict[str, Any]:
        """Return project-level run and detection summary statistics."""
        return await asyncio.to_thread(service.get_project_summary, project_id)

    @server.tool()
    async def solarpv_get_accelerator_queue(limit: int = 100) -> dict[str, Any]:
        """Inspect the bounded GPU/accelerator queue status."""
        return await asyncio.to_thread(service.get_accelerator_queue, limit=limit)

    @server.tool()
    async def solarpv_head_object(uri: str) -> dict[str, Any]:
        """Inspect metadata for a local, s3://, or gs:// object URI."""
        return await asyncio.to_thread(service.head_object, uri)

    @server.tool()
    async def solarpv_list_datasets(project_id: str) -> list[dict[str, Any]]:
        """List up to 100 registered datasets for a project; local file paths are omitted."""
        return await asyncio.to_thread(service.list_datasets, project_id)

    @server.tool()
    async def solarpv_list_jobs(project_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """List up to 100 newest persisted jobs for a project without request/result payloads."""
        return await asyncio.to_thread(service.list_jobs, project_id, limit=limit)

    @server.tool()
    async def solarpv_get_job_status(job_id: str) -> dict[str, Any]:
        """Read a compact job status/progress summary."""
        return await asyncio.to_thread(service.get_job_status, job_id)

    @server.tool()
    async def solarpv_get_inference_summary(job_id: str) -> dict[str, Any]:
        """Read a compact inference result summary without detections or imagery."""
        return await asyncio.to_thread(service.get_inference_summary, job_id)

    @server.tool()
    async def solarpv_list_visual_patterns(job_id: str) -> dict[str, Any]:
        """List saved visual patterns for the inference job's project."""
        return await asyncio.to_thread(service.list_visual_patterns, job_id)

    @server.tool()
    async def solarpv_delete_visual_pattern(ctx: Context, job_id: str, pattern_id: str) -> dict[str, Any]:
        """Delete a saved visual reference pattern from the project's pattern memory after approval."""
        safe_job = _safe_id(job_id, "job_id")
        safe_pat = _safe_id(pattern_id, "pattern_id")
        if not await _approved(ctx, f"Delete saved visual pattern {safe_pat} from the project for job {safe_job}?", tool="delete_visual_pattern", resource_id=safe_pat):
            _record_declined("delete_visual_pattern", safe_pat)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.delete_visual_pattern, safe_job, safe_pat, confirmed=True)

    @server.tool()
    async def solarpv_save_visual_pattern(ctx: Context, job_id: str, detection_ids: list[str],
                                          name: str, description: str,
                                          target_class_index: int | None = None) -> dict[str, Any]:
        """Save selected reference detections as a reusable project pattern after approval."""
        job_id = _safe_id(job_id, "job_id")
        if not 1 <= len(detection_ids) <= 8 or len(set(detection_ids)) != len(detection_ids):
            raise ValueError("Select 1–8 unique reference detections.")
        for item in detection_ids:
            _safe_id(item, "detection_id")
        name = _bounded_text(name, "name", 120)
        description = _bounded_text(description, "description", 2000)
        if target_class_index is not None and (type(target_class_index) is not int or not 0 <= target_class_index <= 40):
            raise ValueError("Invalid target class.")
        if not await _approved(ctx, f"Save project visual pattern {name!r} from job {job_id}, references {', '.join(detection_ids)}, target model class {target_class_index}? Description: {description}", tool="save_visual_pattern", resource_id=job_id):
            _record_declined("save_visual_pattern", job_id)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.save_visual_pattern, job_id, detection_ids, name, description,
                                           confirmed=True, target_class_index=target_class_index)

    @server.tool()
    async def solarpv_add_detection(ctx: Context, job_id: str, asset_path: str, class_index: int,
                                    polygon: list[list[float]], notes: str = "") -> dict[str, Any]:
        """Save an approved missed issue and its reviewed training feedback."""
        import math
        job_id = _safe_id(job_id, "job_id")
        _bounded_text(asset_path, "asset_path")
        if type(class_index) is not int or not 0 <= class_index <= 40:
            raise ValueError("Invalid canonical class index.")
        if len(polygon) != 4 or any(len(pt) != 2 or not all(math.isfinite(v) for v in pt) for pt in polygon):
            raise ValueError("Provide four finite source-image coordinate pairs.")
        if len(notes) > 2000:
            raise ValueError("Review notes exceed 2000 characters.")
        if not await _approved(ctx, f"Add missed issue to job {job_id}, image {_display_basename(asset_path)}, model class {class_index}, polygon {polygon}? This also saves reviewed training feedback.", tool="add_detection", resource_id=job_id):
            _record_declined("add_detection", job_id)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.add_review_detection, job_id, asset_path, class_index, polygon, confirmed=True, notes=notes)

    @server.tool()
    async def solarpv_batch_reclassify_detections(ctx: Context, job_id: str, conversation_id: str,
                                                 proposal_id: str, changes: list[dict[str, Any]]) -> dict[str, Any]:
        """Apply selected VLM-proposed corrections only after explicit approval."""
        job_id = _safe_id(job_id, "job_id")
        _safe_id(conversation_id, "conversation_id")
        _safe_id(proposal_id, "proposal_id")
        if not 1 <= len(changes) <= 100:
            raise ValueError("Select 1–100 proposed changes.")
        seen = set()
        counts: dict[tuple[int, int], int] = {}
        for item in changes:
            if set(item) != {"detection_id", "class_index", "expected_class_index"}:
                raise ValueError("Invalid batch change.")
            identifier = _safe_id(item["detection_id"], "detection_id")
            if identifier in seen:
                raise ValueError("Duplicate detection ID.")
            seen.add(identifier)
            source, target = item["expected_class_index"], item["class_index"]
            if any(type(value) is not int or not 0 <= value <= 40 for value in (source, target)):
                raise ValueError("Invalid canonical class index.")
            counts[(source, target)] = counts.get((source, target), 0) + 1
        summary = "; ".join(f"{source} to {target}: {count}" for (source, target), count in sorted(counts.items()))
        if not await _approved(ctx, f"Apply {len(changes)} VLM-proposed corrections to job {job_id}, proposal {proposal_id}? Model class transitions: {summary}", tool="batch_reclassify_detections", resource_id=job_id):
            _record_declined("batch_reclassify_detections", job_id)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.batch_review_detections, job_id, conversation_id, proposal_id, changes, confirmed=True)

    @server.tool()
    async def solarpv_reclassify_detection(ctx: Context, job_id: str, detection_id: str,
                                           class_index: int) -> dict[str, Any]:
        """Reclassify one detection after explicit approval."""
        job_id = _safe_id(job_id, "job_id")
        detection_id = _safe_id(detection_id, "detection_id")
        if type(class_index) is not int or not 0 <= class_index <= 40:
            raise ValueError("class_index must be between 0 and 40.")
        if not await _approved(ctx, f"Reclassify detection {detection_id} in job {job_id} to model class {class_index}?", tool="reclassify_detection", resource_id=job_id):
            _record_declined("reclassify_detection", job_id)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.mutate_review_detection, job_id, detection_id, confirmed=True, class_index=class_index)

    @server.tool()
    async def solarpv_remove_detection(ctx: Context, job_id: str, detection_id: str) -> dict[str, Any]:
        """Exclude one detection while retaining review audit history, after approval."""
        job_id = _safe_id(job_id, "job_id")
        detection_id = _safe_id(detection_id, "detection_id")
        if not await _approved(ctx, f"Exclude detection {detection_id} from job {job_id} and its downstream results?", tool="remove_detection", resource_id=job_id):
            _record_declined("remove_detection", job_id)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.mutate_review_detection, job_id, detection_id, confirmed=True)

    @server.tool()
    async def solarpv_analyze_review_crops(ctx: Context, job_id: str, detection_ids: list[str],
                                          instruction: str, pattern_id: str | None = None) -> dict[str, Any]:
        """Analyze selected detection crops after user approval; does not modify detections."""
        safe_job = _safe_id(job_id, "job_id")
        if not 1 <= len(detection_ids) <= 100 or len(set(detection_ids)) != len(detection_ids):
            raise ValueError("Select 1–100 unique detection IDs.")
        for item in detection_ids:
            _safe_id(item, "detection_id")
        _bounded_text(instruction, "instruction", 2000)
        if not await _approved(ctx, f"Send {len(detection_ids)} selected detection crops from job {safe_job} to the configured VLM provider for analysis? No detections will be changed.", tool="analyze_review_crops", resource_id=safe_job):
            _record_declined("analyze_review_crops", safe_job)
            return {"status": "cancelled", "message": "Crop sharing was not approved."}
        return await asyncio.to_thread(service.analyze_review_crops, safe_job, detection_ids, instruction,
                                            confirmed=True, pattern_id=pattern_id)

    @server.tool()
    async def solarpv_list_detections(job_id: str, limit: int = 100,
                                cursor: str | None = None, model_index: int | None = None,
                                review_status: str | None = None) -> dict[str, Any]:
        """List active detections from a completed job (filterable by review_status='needs_review'); use next_cursor for subsequent pages."""
        return await asyncio.to_thread(service.list_detections, job_id, limit=limit, cursor=cursor, model_index=model_index, review_status=review_status)

    @server.tool()
    async def solarpv_start_make_data(
        ctx: Context, tif_path: str, geojson_path: str, out_dir: str,
        module_type: str = "other", tile_width: int = 1024, tile_height: int = 1024,
        overlap: float = 0.2, min_area_px: float = 4.0,
        geojson_crs: str | None = None, create_grayscale_mirror: bool = False,
    ) -> dict[str, Any]:
        """Approve one asynchronous Make Data job; preserve the source orthomosaic CRS."""
        name = _display_basename(_bounded_text(tif_path, "tif_path"), fallback="orthomosaic")
        if not await _approved(ctx, f"Create a training dataset from {name} and its GeoJSON? This writes training tiles to the configured API data folder.", tool="start_make_data"):
            _record_declined("start_make_data")
            return {"status": "cancelled", "message": "User did not approve Make Data."}
        return await run_with_mcp_keepalive(ctx, lambda: service.start_make_data(
            confirmed=True, tif_path=tif_path, geojson_path=geojson_path,
            out_dir=out_dir, module_type=module_type, tile_width=tile_width,
            tile_height=tile_height, overlap=overlap, min_area_px=min_area_px,
            geojson_crs=geojson_crs, create_grayscale_mirror=create_grayscale_mirror,
        ), keepalive_label="start_make_data")

    @server.tool()
    async def solarpv_start_batch_make_data(
        ctx: Context, source_root: str, out_dir: str, module_type: str | None = None,
        master_geojson_path: str | None = None, allow_folder_master_geojson: bool = True,
        map_selected_classes_to_hotspot: bool = True,
        tile_width: int = 1024, tile_height: int = 1024,
        overlap: float = 0.2, min_area_px: float = 4.0,
        geojson_crs: str | None = None, create_grayscale_mirror: bool = False,
    ) -> dict[str, Any]:
        """Approve asynchronous per-site Make Data (supporting 1-to-1, per-folder Master GeoJSON, or portfolio Master GeoJSON)."""
        source = _display_basename(_bounded_text(source_root, "source_root"), fallback="selected source folder")
        if not await _approved(ctx, f"Build independently georeferenced training datasets from {source}?", tool="start_batch_make_data"):
            _record_declined("start_batch_make_data")
            return {"status": "cancelled", "message": "User did not approve batch Make Data."}
        return await run_with_mcp_keepalive(ctx, lambda: service.start_batch_make_data(
            confirmed=True, source_root=source_root, out_dir=out_dir,
            module_type=module_type, master_geojson_path=master_geojson_path,
            allow_folder_master_geojson=allow_folder_master_geojson,
            map_selected_classes_to_hotspot=map_selected_classes_to_hotspot,
            tile_width=tile_width, tile_height=tile_height, overlap=overlap, min_area_px=min_area_px,
            geojson_crs=geojson_crs, create_grayscale_mirror=create_grayscale_mirror,
        ), keepalive_label="start_batch_make_data")

    @server.tool()
    async def solarpv_train_from_make_data_job(
        ctx: Context, job_id: str, epochs: int | None = None,
        batch: int | None = None, variant: str | None = None,
    ) -> dict[str, Any]:
        """Start the existing training worker on a completed Make Data job after approval."""
        safe_id = _safe_id(job_id, "job_id")
        if not await _approved(ctx, f"Start SolarPV training using completed Make Data job {safe_id}? The dataset stays on the configured SolarPV API.", tool="train_from_make_data_job", resource_id=safe_id):
            _record_declined("train_from_make_data_job", safe_id)
            return {"status": "cancelled", "message": "User did not approve training from Make Data."}
        return await run_with_mcp_keepalive(ctx, lambda: service.train_from_make_data_job(
            safe_id, confirmed=True, epochs=epochs, batch=batch, variant=variant,
        ), keepalive_label="train_from_make_data_job")

    @server.tool()
    async def solarpv_start_training(ctx: Context, data_yaml: str | None = None, dataset_parent: str | None = None,
                               variant: str | None = None, epochs: int | None = None,
                               batch: int | None = None, validation_fraction: float = 0.2,
                               split_seed: int = 42, split_strategy: str = "image",
                               validation_dataset_dir: str | None = None,
                               include_reviewed_missed_issues: bool = False,
                       feedback_only_training: bool = False,
                               technology_filter: str = "all",
                               sequential_class_finetuning: bool = False,
                               one_cycle_lr: bool = False,
                               one_cycle_pct_start: float | None = None,
                               val_period: int | None = None,
                               cuda_fast_kernels: bool = False,
                               nwd_loss: bool = False,
                               freeze_bn_stats: bool = False,
                               focus_classes: list[int] | None = None,
                               focus_replay_fraction: float | None = None,
                               sequential_tech_order: str = "none",
                               sequential_stage_epochs: int | None = None,
                               sequential_consolidation_epochs: int | None = None,
                               sequential_stage_lr0: float | None = None,
                               sequential_consolidation_lr0: float | None = None,
                               sequential_stage_freeze: int | None = None,
                               imgsz_h: int | None = None,
                               imgsz_w: int | None = None,
                               cls_pw: float | None = None,
                               se_attention: bool = False,
                               thermal_aug: bool = False,
                               hotspot_mining: bool = False,
                               incomplete_label_ignore: bool = False,
                               include_grayscale_mirrors: bool = False) -> dict[str, Any]:
        """Start standard or sequential YOLO26-OBB training with optional Recall Recovery (cls_pw) and augmentations."""
        if not await _approved(
            ctx,
            f"Start SolarPV {'sequential ' if sequential_class_finetuning else ''}training (variant={variant or 'default'}, epochs={epochs or 'default'})? Dataset paths are sent to the configured SolarPV API.",
            tool="start_training",
        ):
            _record_declined("start_training")
            return {"status": "cancelled", "message": "User did not approve training."}
        return await run_with_mcp_keepalive(ctx, lambda: service.start_training(
            confirmed=True, data_yaml=data_yaml, dataset_parent=dataset_parent,
            variant=variant, epochs=epochs, batch=batch,
            validation_fraction=validation_fraction, split_seed=split_seed,
            split_strategy=split_strategy,
            validation_dataset_dir=validation_dataset_dir,
            include_reviewed_missed_issues=include_reviewed_missed_issues,
            feedback_only_training=feedback_only_training,
            technology_filter=technology_filter,
            sequential_class_finetuning=sequential_class_finetuning,
            use_saved_folders=(not data_yaml and not dataset_parent) or (split_strategy == "testing_dataset" and not validation_dataset_dir),
            one_cycle_lr=one_cycle_lr,
            one_cycle_pct_start=one_cycle_pct_start,
            val_period=val_period,
            cuda_fast_kernels=cuda_fast_kernels,
            nwd_loss=nwd_loss,
            freeze_bn_stats=freeze_bn_stats,
            focus_classes=focus_classes,
            focus_replay_fraction=focus_replay_fraction,
            sequential_tech_order=sequential_tech_order,
            sequential_stage_epochs=sequential_stage_epochs,
            sequential_consolidation_epochs=sequential_consolidation_epochs,
            sequential_stage_lr0=sequential_stage_lr0,
            sequential_consolidation_lr0=sequential_consolidation_lr0,
            sequential_stage_freeze=sequential_stage_freeze,
            imgsz_h=imgsz_h,
            imgsz_w=imgsz_w, cls_pw=cls_pw, se_attention=se_attention, thermal_aug=thermal_aug, hotspot_mining=hotspot_mining, incomplete_label_ignore=incomplete_label_ignore, include_grayscale_mirrors=include_grayscale_mirrors,
        ), keepalive_label="start_training")

    @server.tool()
    async def solarpv_detect_from_training_job(ctx: Context, job_id: str, mode: str, module_type: str,
                                              asset_path: str | None = None,
                                              raw_folder_path: str | None = None,
                                              reflectance_map_path: str | None = None) -> dict[str, Any]:
        """Start inference with the published model from a completed training job after approval."""
        job_id = _safe_id(job_id, "job_id")
        mode = _bounded_text(mode, "mode", 64)
        module_type = _bounded_text(module_type, "module_type", 40)
        if not asset_path and not raw_folder_path:
            raise ValueError("Select an inference source.")
        for value in (asset_path, raw_folder_path, reflectance_map_path):
            if value:
                _bounded_text(value, "source")
        if not await _approved(ctx, f"Run detection using training job {job_id}, mode {mode}, module {module_type}, asset {_display_basename(asset_path)}, raw folder {_display_basename(raw_folder_path)}?", tool="detect_from_training_job", resource_id=job_id):
            _record_declined("detect_from_training_job", job_id)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.detect_from_training_job, job_id, confirmed=True, mode=mode, module_type=module_type,
                                                asset_path=asset_path, raw_folder_path=raw_folder_path,
                                                reflectance_map_path=reflectance_map_path)

    @server.tool()
    async def solarpv_start_inference(ctx: Context, mode: str, module_type: str, asset_path: str | None = None,
                                raw_folder_path: str | None = None, weights_path: str | None = None,
                                reflectance_map_path: str | None = None,
                                hybrid_missed_defect_pipeline: bool = True,
                                filter_untrained_classes: bool = True,
                                enable_yoloe_pass2: bool | None = None,
                                yoloe_weights_path: str | None = None,
                                enable_legacy_heuristic_pass2: bool = False,
                                create_export_zip: bool | None = None,
                                auto_vlm_review: bool = True,
                                auto_vlm_gate_mode: str = "smart",
                                auto_vlm_min_apply_conf: float = 0.80,
                                force_grayscale: bool = False,
                                grayscale_fallback: bool = True) -> dict[str, Any]:
        """Start inference with optional YOLOE-26 Pass 2, Auto VLM Review (Gate D), Thermal Reflectance Map, and Grayscale conversion."""
        source_kind = "asset" if asset_path else "folder"
        if not await _approved(
            ctx,
            f"Start SolarPV inference (mode={mode}, module={module_type}, source={source_kind})? Paths are sent to the configured SolarPV API.",
            tool="start_inference",
        ):
            _record_declined("start_inference")
            return {"status": "cancelled", "message": "User did not approve inference."}
        return await asyncio.to_thread(service.start_inference, confirmed=True, mode=mode, module_type=module_type,
            asset_path=asset_path, raw_folder_path=raw_folder_path,
            weights_path=weights_path, reflectance_map_path=reflectance_map_path,
            hybrid_missed_defect_pipeline=hybrid_missed_defect_pipeline,
            filter_untrained_classes=filter_untrained_classes,
            enable_yoloe_pass2=enable_yoloe_pass2,
            yoloe_weights_path=yoloe_weights_path,
            enable_legacy_heuristic_pass2=enable_legacy_heuristic_pass2,
            create_export_zip=create_export_zip,
            auto_vlm_review=auto_vlm_review,
            auto_vlm_gate_mode=auto_vlm_gate_mode,
            auto_vlm_min_apply_conf=auto_vlm_min_apply_conf,
            force_grayscale=force_grayscale,
            grayscale_fallback=grayscale_fallback,)

    @server.tool()
    async def solarpv_cancel_job(ctx: Context, job_id: str) -> dict[str, Any]:
        """Request user confirmation, then cancel a queued/running job."""
        safe_job_id = _safe_id(job_id, "job_id")
        if not await _approved(ctx, f"Cancel SolarPV job {safe_job_id}?", tool="cancel_job", resource_id=safe_job_id):
            _record_declined("cancel_job", safe_job_id)
            return {"status": "cancelled", "message": "User did not approve job cancellation."}
        return await asyncio.to_thread(service.cancel_job, safe_job_id, confirmed=True)

    @server.tool()
    async def solarpv_pause_job(ctx: Context, job_id: str) -> dict[str, Any]:
        """Request user confirmation, then pause training at the next safe batch boundary."""
        safe_job_id = _safe_id(job_id, "job_id")
        if not await _approved(ctx, f"Pause SolarPV training job {safe_job_id} at the next safe batch boundary?", tool="pause_job", resource_id=safe_job_id):
            _record_declined("pause_job", safe_job_id)
            return {"status": "cancelled", "message": "User did not approve training pause."}
        return await asyncio.to_thread(service.pause_job, safe_job_id, confirmed=True)

    @server.tool()
    async def solarpv_resume_job(ctx: Context, job_id: str) -> dict[str, Any]:
        """Request user confirmation, then resume a cooperatively paused training job."""
        safe_job_id = _safe_id(job_id, "job_id")
        if not await _approved(ctx, f"Resume SolarPV training job {safe_job_id}?", tool="resume_job", resource_id=safe_job_id):
            _record_declined("resume_job", safe_job_id)
            return {"status": "cancelled", "message": "User did not approve training resume."}
        return await asyncio.to_thread(service.resume_job, safe_job_id, confirmed=True)

    @server.tool()
    async def solarpv_copilot_chat(ctx: Context, message: str, conversation_id: str | None = None) -> dict[str, Any]:
        """Chat with SolarPV AI Advisor. Read tools run immediately; every proposed mutation is individually approved by the host user."""
        return await run_copilot_chat(service, message, conversation_id,
                                      lambda prompt: _approved(ctx, prompt, tool="copilot_chat"))

    @server.tool()
    async def solarpv_ai_training_recommendation(
        ctx: Context, project_id: str | None = None, data_yaml: str | None = None,
        dataset_parent: str | None = None, epochs: int | None = None,
        batch: int | None = None, imgsz_h: int | None = None, imgsz_w: int | None = None,
    ) -> dict[str, Any]:
        """Ask the configured AI Advisor for bounded training settings using either data_yaml or dataset_parent."""
        safe_project_id = _safe_id(project_id, "project_id") if project_id else None
        raw_src = data_yaml or dataset_parent
        if not raw_src:
            raise ValueError("Provide either data_yaml or dataset_parent.")
        dataset_name = _display_basename(_bounded_text(raw_src, "dataset_source"), fallback="selected dataset")[:120]
        if not await _approved(ctx, f"Inspect {dataset_name} locally on the SolarPV API and send aggregate image/class/label statistics to the configured AI Advisor? Raw imagery and labels are not sent.", tool="ai_training_recommendation", resource_id=safe_project_id):
            _record_declined("ai_training_recommendation", safe_project_id)
            return {"status": "cancelled", "message": "User did not approve sending aggregate dataset statistics to the AI provider."}
        config = {key: value for key, value in {"epochs": epochs, "batch": batch,
                  "imgsz_h": imgsz_h, "imgsz_w": imgsz_w}.items() if value is not None}
        return await asyncio.to_thread(service.create_ai_training_recommendation, project_id=safe_project_id, data_yaml=data_yaml,
            dataset_parent=dataset_parent, current_config=config,)

    @server.tool()
    async def solarpv_compare_ai_experiments(ctx: Context, job_ids: list[str]) -> dict[str, Any]:
        """Compare approved completed training runs; never deploy a model."""
        if not await _approved(ctx, "Compare validation metrics and verified model artifacts for the selected training jobs?", tool="compare_ai_experiments"):
            _record_declined("compare_ai_experiments")
            return {"status": "declined"}
        return await asyncio.to_thread(service.compare_ai_experiments, job_ids)

    @server.tool()
    async def solarpv_start_ai_recommended_training(ctx: Context, recommendation_id: str) -> dict[str, Any]:
        """Start a previously reviewed AI training recommendation only after explicit host-user approval."""
        safe_recommendation_id = _safe_id(recommendation_id, "recommendation_id")
        if not await _approved(ctx, f"Start SolarPV training using saved AI recommendation {safe_recommendation_id}? The API will re-check dataset fingerprint and single-use status.", tool="start_ai_recommended_training", resource_id=safe_recommendation_id):
            _record_declined("start_ai_recommended_training", safe_recommendation_id)
            return {"status": "cancelled", "message": "User did not approve AI-recommended training."}
        return await asyncio.to_thread(service.start_ai_recommended_training, safe_recommendation_id, confirmed=True)

    @server.tool()
    async def solarpv_get_active_batch_folder_job() -> dict[str, Any]:
        """Return the active or most recent persistent worker-queued Batch Folder detection manifest."""
        return await asyncio.to_thread(service.get_active_batch_folder_job)

    @server.tool()
    async def solarpv_get_batch_folder_job_status(batch_id: str) -> dict[str, Any]:
        """Read per-site detection, GeoJSON matched, and missed-issue counts for a Batch Folder job."""
        return await asyncio.to_thread(service.get_batch_folder_job_status, batch_id)

    @server.tool()
    async def solarpv_start_batch_folder_detection(
        ctx: Context, source_root: str | None = None, module_type: str | None = None,
        master_geojson_path: str | None = None, weights_path: str | None = None,
        auto_add_missed: bool = True, consolidate_technology_classes: bool = True,
        filter_untrained_classes: bool = True, skip_completed_same_issues: bool = True,
    ) -> dict[str, Any]:
        """Enqueue a persistent multi-site Batch Folder detection & GeoJSON grading job (omit source_root to reuse saved Settings -> DetectInputFolder)."""
        src_name = _display_basename(_bounded_text(source_root, "source_root"), fallback="batch folder") if source_root else "saved DetectInputFolder"
        if not await _approved(
            ctx,
            f"Queue persistent Batch Folder detection on {src_name} (auto_add_missed={auto_add_missed})?",
            tool="start_batch_folder_detection",
        ):
            _record_declined("start_batch_folder_detection")
            return {"status": "cancelled"}
        return await run_with_mcp_keepalive(ctx, lambda: service.start_batch_folder_detection(
            confirmed=True, source_root=source_root, module_type=module_type,
            master_geojson_path=master_geojson_path, weights_path=weights_path,
            auto_add_missed=auto_add_missed,
            consolidate_technology_classes=consolidate_technology_classes,
            filter_untrained_classes=filter_untrained_classes,
            use_saved_folders=(not source_root),
            skip_completed_same_issues=skip_completed_same_issues,
        ), keepalive_label="start_batch_folder_detection")

    @server.tool()
    async def solarpv_resume_batch_folder_job(ctx: Context, batch_id: str) -> dict[str, Any]:
        """Resume the exact persisted batch; retain completed sites and requeue only unfinished sites."""
        safe_bid = _safe_id(batch_id, "batch_id")
        if not await _approved(ctx, f"Resume unfinished sites from Batch Folder job {safe_bid}?", tool="resume_batch_folder_job", resource_id=safe_bid):
            _record_declined("resume_batch_folder_job", safe_bid)
            return {"status": "cancelled"}
        result = await asyncio.to_thread(service.client.request, "POST", f"/api/v1/detect/batch-folder-job/{safe_bid}/resume", payload={}, tool="resume_batch_folder_job", resource_id=safe_bid, sensitive=True)
        return _sanitize_mcp_value(result) if isinstance(result, dict) else {}

    @server.tool()
    async def solarpv_cancel_batch_folder_job(
        ctx: Context, batch_id: str, mode: str = "after_current",
    ) -> dict[str, Any]:
        """Cancel remaining queued batch sites ('after_current') or also stop the active site ('immediate') after approval."""
        safe_bid = _safe_id(batch_id, "batch_id")
        if not await _approved(ctx, f"Cancel Batch Folder job {safe_bid} (mode={mode})?", tool="cancel_batch_folder_job", resource_id=safe_bid):
            _record_declined("cancel_batch_folder_job", safe_bid)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.cancel_batch_folder_job, safe_bid, confirmed=True, mode=mode)

    @server.tool()
    async def solarpv_bulk_review_detections(
        ctx: Context, job_id: str, detection_ids: list[str],
        status: str = "confirmed", excluded: bool | None = None, notes: str = "",
    ) -> dict[str, Any]:
        """Bulk confirm, reject, or reset review status across up to 5,000 detections after approval."""
        safe_jid = _safe_id(job_id, "job_id")
        if not await _approved(ctx, f"Bulk update {len(detection_ids)} detection(s) in job {safe_jid} to status={status!r}?", tool="bulk_review_detections", resource_id=safe_jid):
            _record_declined("bulk_review_detections", safe_jid)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.bulk_review_detections, safe_jid, detection_ids, confirmed=True, status=status, excluded=excluded, notes=notes,)

    @server.tool()
    async def solarpv_get_missed_diagnostics_log(job_id: str) -> dict[str, Any]:
        """Read structured root-cause missed-detection diagnostic entries for an inference run."""
        return await asyncio.to_thread(service.get_missed_diagnostics_log, job_id)

    @server.tool()
    async def solarpv_get_vlm_training_status() -> dict[str, Any]:
        """Read Stage-2 Qwen3-VL LoRA/QLoRA fine-tuning studio status and dataset readiness."""
        return await asyncio.to_thread(service.get_vlm_training_status)

    @server.tool()
    async def solarpv_get_vlm_learning_insights() -> dict[str, Any]:
        """Inspect VLM SFT class breakdown, sample lessons, LoRA training loss curve, and Modelfile preview."""
        return await asyncio.to_thread(service.get_vlm_learning_insights)

    @server.tool()
    async def solarpv_prepare_vlm_training(
        ctx: Context,
        base_model: str = "Qwen/Qwen3-VL-8B-Instruct",
        lora_backend: str = "auto",
        num_train_epochs: float = 3.0,
        learning_rate: float = 1e-4,
        quantization_bit: int = 4,
        include_needs_review: bool = False,
        project_id: str | None = None,
        scope_job_id: str | None = None,
        local_yolo_dataset_path: str | None = None,
        merge_reviewed_corpus: bool = False,
        template: str | None = None,
    ) -> dict[str, Any]:
        """Prepare the VLM SFT dataset (3-panel strips + ShareGPT JSONL + LLaMA-Factory/Unsloth configs) for LoRA fine-tuning."""
        cfg = {
            "base_model": str(base_model or "Qwen/Qwen3-VL-8B-Instruct").strip(),
            "lora_backend": str(lora_backend or "auto").strip(),
            "num_train_epochs": float(num_train_epochs),
            "learning_rate": float(learning_rate),
            "quantization_bit": (str(quantization_bit).strip().lower() if str(quantization_bit).strip().lower() in {"none", "4", "8"} else "4"),
            "include_needs_review": bool(include_needs_review),
            "positive_only": True,
            "merge_reviewed_corpus": bool(merge_reviewed_corpus),
            "template": _bounded_text(template, "template", maximum=64) if template else ("qwen2_vl" if "qwen2.5-vl" in str(base_model).lower() else "qwen3_vl"),
            **({"local_yolo_dataset_path": _bounded_text(local_yolo_dataset_path, "local_yolo_dataset_path", maximum=4096)} if local_yolo_dataset_path else {}),
            **({"project_id": _safe_id(project_id, "project_id")} if project_id else {}),
            **({"scope_job_id": _safe_id(scope_job_id, "scope_job_id")} if scope_job_id else {}),
        }
        if not await _approved(ctx, f"Prepare VLM LoRA SFT workspace for base model {cfg['base_model']}?", tool="prepare_vlm_training"):
            _record_declined("prepare_vlm_training")
            return {"status": "cancelled"}
        return await run_with_mcp_keepalive(ctx, lambda: service.prepare_vlm_training(cfg, confirmed=True), keepalive_label="prepare_vlm_training")

    @server.tool()
    async def solarpv_start_vlm_training(
        ctx: Context,
        base_model: str = "Qwen/Qwen3-VL-8B-Instruct",
        lora_backend: str = "auto",
        num_train_epochs: float = 3.0,
        learning_rate: float = 1e-4,
        quantization_bit: str = "4",
        lora_rank: int = 16,
        lora_alpha: int = 32,
        lora_target: str = "all",
        freeze_vision_tower: bool = True,
        image_max_pixels: int = 1048576,
        lr_scheduler_type: str = "cosine",
        per_device_train_batch_size: int = 1,
        gradient_accumulation_steps: int = 8,
        resume_from_checkpoint: str | None = None,
        auto_merge_lora: bool = True,
        include_needs_review: bool = False,
        project_id: str | None = None,
        scope_job_id: str | None = None,
        local_yolo_dataset_path: str | None = None,
        merge_reviewed_corpus: bool = False,
        template: str | None = None,
    ) -> dict[str, Any]:
        """Prepare SFT data and launch persistent Stage-2 Qwen3-VL LoRA/QLoRA fine-tuning with full hyperparameter & checkpoint-resume control."""
        q_str = str(quantization_bit or "4").strip().lower()
        if q_str not in {"none", "4", "8"}:
            q_str = "4"
        cfg = {
            "base_model": str(base_model or "Qwen/Qwen3-VL-8B-Instruct").strip(),
            "lora_backend": str(lora_backend or "auto").strip(),
            "num_train_epochs": float(num_train_epochs),
            "learning_rate": float(learning_rate),
            "quantization_bit": q_str,
            "lora_rank": max(2, min(256, int(lora_rank))),
            "lora_alpha": max(2, min(512, int(lora_alpha))),
            "lora_target": str(lora_target or "all").strip(),
            "freeze_vision_tower": bool(freeze_vision_tower),
            "image_max_pixels": max(65536, min(4194304, int(image_max_pixels))),
            "lr_scheduler_type": str(lr_scheduler_type or "cosine").strip().lower(),
            "per_device_train_batch_size": max(1, min(32, int(per_device_train_batch_size))),
            "gradient_accumulation_steps": max(1, min(128, int(gradient_accumulation_steps))),
            "auto_merge_lora": bool(auto_merge_lora),
            "include_needs_review": bool(include_needs_review),
            "positive_only": True,
            "merge_reviewed_corpus": bool(merge_reviewed_corpus),
            "template": _bounded_text(template, "template", maximum=64) if template else ("qwen2_vl" if "qwen2.5-vl" in str(base_model).lower() else "qwen3_vl"),
            **({"local_yolo_dataset_path": _bounded_text(local_yolo_dataset_path, "local_yolo_dataset_path", maximum=4096)} if local_yolo_dataset_path else {}),
            **({"resume_from_checkpoint": _bounded_text(resume_from_checkpoint, "resume_from_checkpoint", maximum=1024)} if resume_from_checkpoint else {}),
            **({"project_id": _safe_id(project_id, "project_id")} if project_id else {}),
            **({"scope_job_id": _safe_id(scope_job_id, "scope_job_id")} if scope_job_id else {}),
        }
        if not await _approved(ctx, f"Start VLM LoRA fine-tuning ({cfg['base_model']}, {cfg['num_train_epochs']} epochs)?", tool="start_vlm_training"):
            _record_declined("start_vlm_training")
            return {"status": "cancelled"}
        return await run_with_mcp_keepalive(ctx, lambda: service.start_vlm_training(cfg, confirmed=True), keepalive_label="start_vlm_training")

    @server.tool()
    async def solarpv_build_vlm_ollama_model(
        ctx: Context,
        base_ollama_model: str = "qwen3-vl:8b-instruct",
        output_model_name: str = "solarpv-qwen3vl",
        auto_activate_in_settings: bool = True,
        project_id: str | None = None,
        scope_job_id: str | None = None,
    ) -> dict[str, Any]:
        """Compile project IEC/Site RAG rules & reviewed exemplars into a custom local Ollama VLM model."""
        cfg = {
            "ollama_base_model": str(base_ollama_model or "qwen3-vl:8b-instruct").strip(),
            "ollama_model_name": str(output_model_name or "solarpv-qwen3vl").strip(),
            "base_ollama_model": str(base_ollama_model or "qwen3-vl:8b-instruct").strip(),
            "output_model_name": str(output_model_name or "solarpv-qwen3vl").strip(),
            "auto_activate_in_settings": bool(auto_activate_in_settings),
            **({"project_id": _safe_id(project_id, "project_id")} if project_id else {}),
            **({"scope_job_id": _safe_id(scope_job_id, "scope_job_id")} if scope_job_id else {}),
        }
        if not await _approved(ctx, f"Build local Ollama domain VLM model {cfg['output_model_name']} from {cfg['base_ollama_model']}?", tool="build_vlm_ollama_model"):
            _record_declined("build_vlm_ollama_model")
            return {"status": "cancelled"}
        return await run_with_mcp_keepalive(ctx, lambda: service.build_vlm_ollama_model(cfg, confirmed=True), keepalive_label="build_vlm_ollama_model")

    @server.tool()
    async def solarpv_cancel_vlm_training(ctx: Context) -> dict[str, Any]:
        """Stop an active VLM LoRA training or Ollama domain-model build job."""
        if not await _approved(ctx, "Cancel the currently running VLM training / Ollama build job?", tool="cancel_vlm_training"):
            _record_declined("cancel_vlm_training")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.cancel_vlm_training, confirmed=True)

    @server.tool()
    async def solarpv_install_vlm_lora_deps(ctx: Context) -> dict[str, Any]:
        """Install missing VLM LoRA/Unsloth/LLaMA-Factory dependencies into the isolated VLM environment."""
        if not await _approved(ctx, "Install VLM LoRA dependencies into the isolated VLM Python environment?", tool="install_vlm_lora_deps"):
            _record_declined("install_vlm_lora_deps")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.install_vlm_lora_deps, confirmed=True)

    @server.tool()
    async def solarpv_get_training_and_vlm_data_inventory(folder_key: str = "all", max_depth: int = 3) -> dict[str, Any]:
        """Discover all YOLO training datasets (data.yaml), VLM SFT/LoRA/RAG training data, feedback pools, and checkpoints inside user-configured Settings folders (DataParentFolder, TrainingInputFolder, TestingDataFolder, VlmTrainingDataFolder, WeightsFolder, app_home)."""
        return await asyncio.to_thread(service.get_training_and_vlm_data_inventory, folder_key=folder_key, max_depth=max_depth)

    @server.tool()
    async def solarpv_browse_configured_data_folder(
        folder_key: str = "data_parent", subpath: str = "", limit: int = 200,
    ) -> dict[str, Any]:
        """Browse directories and files inside a user-configured Settings data folder ('data_parent', 'training_input', 'testing_data', 'vlm_training_data', 'detect_input', 'export_dataset', 'weights_folder', or 'app_home')."""
        return await asyncio.to_thread(service.get_training_and_vlm_data_inventory, folder_key=folder_key, subpath=subpath, max_depth=2, limit=limit,)

    @server.tool()
    async def solarpv_read_data_metadata_file(
        folder_key: str, relative_path: str, max_bytes: int = 32768, from_end: bool = False,
    ) -> dict[str, Any]:
        """Read a bounded text metadata file (data.yaml, dataset_manifest.json, VLM .jsonl, dataset_info.json, RAG rules, results.csv) inside a configured Settings folder. Set from_end=True to tail large logs."""
        return await asyncio.to_thread(service.read_data_metadata_file, folder_key=folder_key, relative_path=relative_path, max_bytes=max_bytes, from_end=from_end)

    @server.tool()
    async def solarpv_get_gpu_status() -> dict[str, Any]:
        """Check VRAM, CUDA availability, GPU utilization %, temperature, and active SolarPV accelerator queue."""
        return await asyncio.to_thread(service.get_gpu_status)

    @server.tool()
    async def solarpv_inspect_dataset(dataset_path: str, verify_images: bool = True, max_images: int = 10000) -> dict[str, Any]:
        """Validate images, YOLO-OBB annotations, malformed rows, and 41-class distribution for a dataset."""
        return await asyncio.to_thread(service.inspect_dataset, dataset_path, verify_images=verify_images, max_images=max_images)

    @server.tool()
    async def solarpv_prepare_vlm_dataset(
        ctx: Context,
        yolo_dataset_path: str | None = None,
        output_dir: str | None = None,
        max_samples_per_class: int = 200,
        crop_padding: float = 0.25,
        image_max_side: int = 512,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Convert YOLO-OBB annotations (or project reviewed detections) into class-balanced VLM training samples."""
        if yolo_dataset_path:
            cfg = {
                "yolo_dataset_path": _bounded_text(yolo_dataset_path, "yolo_dataset_path", maximum=1024),
                **({"output_dir": _bounded_text(output_dir, "output_dir", maximum=1024)} if output_dir else {}),
                "max_samples_per_class": max(1, min(5000, int(max_samples_per_class))),
                "crop_padding": max(0.0, min(1.0, float(crop_padding))),
                "image_max_side": max(128, min(2048, int(image_max_side))),
            }
            if not await _approved(ctx, f"Convert YOLO-OBB dataset {cfg['yolo_dataset_path']} into VLM training samples?", tool="prepare_vlm_dataset"):
                _record_declined("prepare_vlm_dataset")
                return {"status": "cancelled"}
            return await asyncio.to_thread(service.prepare_vlm_dataset_from_yolo, cfg, confirmed=True)
        cfg_fb = {**({"project_id": _safe_id(project_id, "project_id")} if project_id else {})}
        if not await _approved(ctx, "Prepare VLM dataset from reviewed detections?", tool="prepare_vlm_dataset"):
            _record_declined("prepare_vlm_dataset")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.prepare_vlm_training, cfg_fb, confirmed=True)

    @server.tool()
    async def solarpv_start_vlm_candidate_evaluation(ctx: Context, workspace_name: str, min_accuracy: float = 0.75) -> dict[str, Any]:
        """Serve a saved Qwen LoRA locally, evaluate all held-out sites in a background job and release the GPU. Poll job or VLM status; use stop_training(kind='vlm') to cancel."""
        name = _safe_id(workspace_name, "workspace_name")
        gate = float(min_accuracy)
        if not 0.5 <= gate <= 1.0:
            raise ValueError("min_accuracy must be 0.50–1.00")
        if not await _approved(ctx, f"Run the full held-out VLM evaluation for {name}?", tool="start_vlm_candidate_evaluation", resource_id=name):
            _record_declined("start_vlm_candidate_evaluation", name)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.start_vlm_candidate_evaluation, name, gate, confirmed=True)

    @server.tool()
    async def solarpv_get_vlm_candidate_evaluation(job_id: str) -> dict[str, Any]:
        """Poll a managed evaluation and retrieve real per-class and unseen-site metrics once finished."""
        return await asyncio.to_thread(service.get_vlm_candidate_evaluation, _safe_id(job_id, "job_id"))

    @server.tool()
    async def solarpv_scan_micro_anomalies(ctx: Context, job_id: str) -> dict[str, Any]:
        """Recover missed single-module anomalies from a completed inference job; returns review proposals."""
        job = _safe_id(job_id, "job_id")
        if not await _approved(ctx, f"Run the VLM Micro Scanner for {job}?", tool="scan_micro_anomalies", resource_id=job):
            _record_declined("scan_micro_anomalies", job)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.scan_micro_anomalies, job, confirmed=True)

    @server.tool()
    async def solarpv_get_training_status(kind: str = "auto", job_id: str | None = None) -> dict[str, Any]:
        """Monitor active YOLO26-OBB or VLM QLoRA training progress, loss, and checkpoints."""
        k = str(kind or "auto").strip().lower()
        if k == "vlm":
            return await asyncio.to_thread(service.get_vlm_training_status)
        if k == "yolo" or job_id:
            if job_id:
                return await asyncio.to_thread(service.get_job_status, job_id)
            return await asyncio.to_thread(service.get_live_training_metrics)
        return {
            "yolo_live": await asyncio.to_thread(service.get_live_training_metrics),
            "vlm": await asyncio.to_thread(service.get_vlm_training_status),
            "scheduler": await asyncio.to_thread(service.get_scheduler_status),
        }

    @server.tool()
    async def solarpv_stop_training(ctx: Context, kind: str = "vlm", job_id: str | None = None) -> dict[str, Any]:
        """Safely stop an active VLM or YOLO training experiment."""
        k = str(kind or "vlm").strip().lower()
        if k == "vlm" and not job_id:
            if not await _approved(ctx, "Stop active VLM training job?", tool="stop_training"):
                _record_declined("stop_training")
                return {"status": "cancelled"}
            return await asyncio.to_thread(service.cancel_vlm_training, confirmed=True)
        if not job_id:
            raise ValueError("Provide job_id to stop a YOLO training job (or set kind='vlm').")
        safe_jid = _safe_id(job_id, "job_id")
        if not await _approved(ctx, f"Stop YOLO training job {safe_jid}?", tool="stop_training", resource_id=safe_jid):
            _record_declined("stop_training", safe_jid)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.cancel_job, safe_jid, confirmed=True)

    @server.tool()
    async def solarpv_resume_training(
        ctx: Context,
        kind: str = "yolo",
        job_id: str | None = None,
        checkpoint_path: str | None = None,
        base_model: str = "Qwen/Qwen3-VL-8B-Instruct",
        num_train_epochs: float = 3.0,
    ) -> dict[str, Any]:
        """Resume a paused YOLO training job or resume VLM QLoRA fine-tuning from a saved checkpoint."""
        k = str(kind or "yolo").strip().lower()
        if k == "vlm":
            if not checkpoint_path:
                raise ValueError("Provide checkpoint_path to resume VLM training from a checkpoint.")
            cfg = {
                "base_model": str(base_model or "Qwen/Qwen3-VL-8B-Instruct").strip(),
                "num_train_epochs": float(num_train_epochs),
                "resume_from_checkpoint": _bounded_text(checkpoint_path, "checkpoint_path", maximum=1024),
            }
            if not await _approved(ctx, f"Resume VLM training from checkpoint {cfg['resume_from_checkpoint']}?", tool="resume_training"):
                _record_declined("resume_training")
                return {"status": "cancelled"}
            return await asyncio.to_thread(service.start_vlm_training, cfg, confirmed=True)
        if not job_id:
            raise ValueError("Provide job_id to resume a paused YOLO job (or set kind='vlm' with checkpoint_path).")
        safe_jid = _safe_id(job_id, "job_id")
        if not await _approved(ctx, f"Resume YOLO training job {safe_jid}?", tool="resume_training", resource_id=safe_jid):
            _record_declined("resume_training", safe_jid)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.resume_job, safe_jid, confirmed=True)

    @server.tool()
    async def solarpv_test_model(
        predictions: list[dict[str, Any]],
        ground_truth: list[dict[str, Any]],
        latency_ms_samples: list[float] | None = None,
        peak_vram_mb: float | None = None,
    ) -> dict[str, Any]:
        """Evaluate model predictions against an independent test dataset (precision, recall, F1, confusion matrix, hallucination rate, latency)."""
        return await asyncio.to_thread(service.test_model, {
            "predictions": predictions,
            "ground_truth": ground_truth,
            **({"latency_ms_samples": latency_ms_samples} if latency_ms_samples is not None else {}),
            **({"peak_vram_mb": peak_vram_mb} if peak_vram_mb is not None else {}),
        })

    @server.tool()
    async def solarpv_compare_models(
        candidates: list[dict[str, Any]] | None = None,
        run_names: list[str] | None = None,
    ) -> dict[str, Any]:
        """Compare accuracy, F1, hallucination rate, VRAM, and latency across YOLO26-OBB and VLM models."""
        return await asyncio.to_thread(service.compare_models, {
            **({"candidates": candidates} if candidates else {}),
            **({"run_names": run_names} if run_names else {}),
        })

    @server.tool()
    async def solarpv_export_model(
        ctx: Context,
        format: str = "vlm_ollama",
        model_path: str | None = None,
        output_dir: str | None = None,
        base_ollama_model: str = "qwen3-vl:8b-instruct",
        output_model_name: str = "solarpv-qwen3vl",
        imgsz: int = 1024,
        opset: int = 18,
        dynamic: bool = True,
        qgis_deepness: bool = False,
        deepness_resolution_cm: float = 2.0,
        deepness_tile_size: int = 1024,
        deepness_tile_overlap: int = 20,
        deepness_det_conf: float = 0.25,
        deepness_det_iou_thresh: float = 0.45,
        half: bool = False,
        auto_activate_in_settings: bool = False,
    ) -> dict[str, Any]:
        """Export VLM LoRA adapters, Ollama domain models, or YOLO26-OBB ONNX / QGIS Deepness static ONNX models."""
        cfg = {
            "format": str(format or "vlm_ollama").strip().lower(),
            **({"model_path": _bounded_text(model_path, "model_path", maximum=1024)} if model_path else {}),
            **({"output_dir": _bounded_text(output_dir, "output_dir", maximum=1024)} if output_dir else {}),
            "base_ollama_model": str(base_ollama_model or "qwen3-vl:8b-instruct").strip(),
            "output_model_name": str(output_model_name or "solarpv-qwen3vl").strip(),
            "imgsz": max(64, int(imgsz)),
            "opset": max(12, min(21, int(opset))),
            "dynamic": bool(dynamic),
            "qgis_deepness": bool(qgis_deepness),
            "deepness_resolution_cm": float(deepness_resolution_cm),
            "deepness_tile_size": max(64, int(deepness_tile_size)),
            "deepness_tile_overlap": max(0, min(90, int(deepness_tile_overlap))),
            "deepness_det_conf": max(0.01, min(0.99, float(deepness_det_conf))),
            "deepness_det_iou_thresh": max(0.05, min(0.99, float(deepness_det_iou_thresh))),
            "half": bool(half),
            "auto_activate_in_settings": bool(auto_activate_in_settings),
        }
        if not await _approved(ctx, f"Export model in format={cfg['format']}?", tool="export_model"):
            _record_declined("export_model")
            return {"status": "cancelled"}
        return await run_with_mcp_keepalive(ctx, lambda: service.export_model(cfg, confirmed=True), keepalive_label="export_model")

    @server.tool()
    async def solarpv_register_model(
        ctx: Context,
        name: str,
        kind: str = "vlm",
        provider: str = "local",
        base_url: str = "http://127.0.0.1:11434/v1",
        model_path: str | None = None,
        activate: bool = True,
    ) -> dict[str, Any]:
        """Register and optionally activate a trained VLM or YOLO model in SolarPV."""
        cfg = {
            "name": _bounded_text(name, "name", maximum=256),
            "kind": str(kind or "vlm").strip().lower(),
            "provider": str(provider or "local").strip().lower(),
            "base_url": str(base_url or "http://127.0.0.1:11434/v1").strip(),
            **({"model_path": _bounded_text(model_path, "model_path", maximum=1024)} if model_path else {}),
            "activate": bool(activate),
        }
        if not await _approved(ctx, f"Register {cfg['kind']} model '{cfg['name']}' in SolarPV (activate={cfg['activate']})?", tool="register_model"):
            _record_declined("register_model")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.register_model, cfg, confirmed=True)

    @server.tool()
    async def solarpv_get_scheduler_status() -> dict[str, Any]:
        """Return persistent Sequence Run Scheduler & Autonomous Copilot Supervisor status (champions, RPD quotas, decisions)."""
        return await asyncio.to_thread(service.get_scheduler_status)

    @server.tool()
    async def solarpv_intervene_scheduler_copilot(ctx: Context, reason: str = "MCP operator requested manual control.") -> dict[str, Any]:
        """Trigger explicit Human Intervention to release Autonomous Copilot Sequence control back to manual control."""
        if not await _approved(ctx, f"Release Autonomous Copilot control ({reason})?", tool="intervene_scheduler_copilot"):
            _record_declined("intervene_scheduler_copilot")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.intervene_scheduler_copilot, reason=reason, confirmed=True)

    @server.tool()
    async def solarpv_add_scheduler_run(
        ctx: Context,
        label: str,
        technology_filter: str = "all",
        epochs: int = 20,
        lr0: float | None = None,
        freeze: int | None = None,
        sequential_class_finetuning: bool = False,
        focus_classes: list[int] | None = None,
        focus_replay_fraction: float = 0.30,
        sequential_tech_order: str = "none",
        use_latest_best_pt: bool = True,
        base_model_override: str | None = None,
        list_id: str | None = None,
        append_to_active: bool = True,
        save_to_list: bool = True,
    ) -> dict[str, Any]:
        """Dynamically add a new training run to the active sequential queue and/or saved Run Scheduler list."""
        item_cfg = {
            "label": _bounded_text(label, "label", maximum=120),
            "technology_filter": str(technology_filter or "all").strip().lower(),
            "epochs": max(1, min(500, int(epochs))),
            **({"lr0": float(lr0)} if lr0 is not None else {}),
            **({"freeze": max(0, min(500, int(freeze)))} if freeze is not None else {}),
            "sequential_class_finetuning": bool(sequential_class_finetuning),
            **({"focus_classes": [int(c) for c in focus_classes]} if focus_classes else {}),
            "focus_replay_fraction": max(0.0, min(0.5, float(focus_replay_fraction))),
            "sequential_tech_order": str(sequential_tech_order or "none").strip().lower(),
            "use_latest_best_pt": bool(use_latest_best_pt),
            **({"base_model_override": _bounded_text(base_model_override, "base_model_override", maximum=1024)} if base_model_override else {}),
        }
        payload = {
            "item": item_cfg,
            **({"list_id": _safe_id(list_id, "list_id")} if list_id else {}),
            "append_to_active": bool(append_to_active),
            "save_to_list": bool(save_to_list),
        }
        if not await _approved(
            ctx,
            f"Add sequential run '{item_cfg['label']}' (tech={item_cfg['technology_filter']}, epochs={item_cfg['epochs']}) to Run Scheduler?",
            tool="add_scheduler_run",
        ):
            _record_declined("add_scheduler_run")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.add_scheduler_run, payload, confirmed=True)

    @server.tool()
    async def solarpv_start_training_scheduler(
        ctx: Context,
        dataset_parent: str,
        list_id: str | None = None,
        items: list[dict[str, Any]] | None = None,
        validation_dataset_dir: str | None = None,
        split_strategy: str = "source_folder",
        use_latest_best_pt: bool = True,
        stuck_timeout_minutes: float = 30.0,
        copilot_autonomous: bool = True,
        target_map50: float = 0.85,
        target_map50_95: float = 0.60,
        target_precision: float = 0.70,
        target_recall: float = 0.70,
    ) -> dict[str, Any]:
        """Start a persistent unattended sequential multi-run training queue with stuck-run watchdog and Autonomous Copilot supervision."""
        cfg = {
            "dataset_parent": _bounded_text(dataset_parent, "dataset_parent", maximum=1024),
            **({"list_id": _safe_id(list_id, "list_id")} if list_id else {}),
            **({"items": items} if isinstance(items, list) and items else {}),
            **({"validation_dataset_dir": _bounded_text(validation_dataset_dir, "validation_dataset_dir", maximum=1024)} if validation_dataset_dir else {}),
            "split_strategy": str(split_strategy or "source_folder").strip(),
            "use_latest_best_pt": bool(use_latest_best_pt),
            "stuck_timeout_minutes": max(0.5, min(720.0, float(stuck_timeout_minutes))),
            "copilot_autonomous": bool(copilot_autonomous),
            "target_map50": float(target_map50),
            "target_map50_95": float(target_map50_95),
            "target_precision": float(target_precision),
            "target_recall": float(target_recall),
        }
        if not await _approved(
            ctx,
            f"Start sequential multi-run training scheduler on {_display_basename(cfg['dataset_parent'])}?",
            tool="start_training_scheduler",
        ):
            _record_declined("start_training_scheduler")
            return {"status": "cancelled"}
        return await run_with_mcp_keepalive(ctx, service.start_training_scheduler, cfg, confirmed=True, keepalive_label="start_training_scheduler")

    @server.tool()
    async def solarpv_stop_training_scheduler(ctx: Context, cancel_active_job: bool = False) -> dict[str, Any]:
        """Stop the active sequential training scheduler queue (optionally cancelling the running job immediately)."""
        if not await _approved(
            ctx,
            f"Stop sequential training scheduler (cancel_active_job={cancel_active_job})?",
            tool="stop_training_scheduler",
        ):
            _record_declined("stop_training_scheduler")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.stop_training_scheduler, cancel_active_job=cancel_active_job, confirmed=True)

    @server.tool()
    async def solarpv_skip_scheduler_run(ctx: Context) -> dict[str, Any]:
        """Cancel the currently executing run in the sequential scheduler and advance immediately to the next run."""
        if not await _approved(ctx, "Skip the active scheduled run and advance to the next run?", tool="skip_scheduler_run"):
            _record_declined("skip_scheduler_run")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.skip_scheduler_run, confirmed=True)

    @server.tool()
    async def solarpv_get_settings() -> dict[str, Any]:
        """Read all SolarPV web app settings (TRAINING, INFERENCE, PATHS, VLM, AI_COPILOT, EMAIL; secrets masked)."""
        return await asyncio.to_thread(service.get_settings)

    @server.tool()
    async def solarpv_update_settings(ctx: Context, values: dict[str, Any]) -> dict[str, Any]:
        """Edit and persist any SolarPV web app settings section (e.g. {'TRAINING': {'Epochs': 60, 'LR0': 0.0003}, 'INFERENCE': {'Conf': 0.25}})."""
        secs = ", ".join(sorted(str(k) for k in (values or {}).keys())[:8])
        if not await _approved(ctx, f"Update SolarPV settings sections ({secs})?", tool="update_settings"):
            _record_declined("update_settings")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.update_settings, values, confirmed=True)

    @server.tool()
    async def solarpv_get_ui_state() -> dict[str, Any]:
        """Read persisted browser UI workspace preferences and layout state."""
        return await asyncio.to_thread(service.get_ui_state)

    @server.tool()
    async def solarpv_update_ui_state(ctx: Context, values: dict[str, Any]) -> dict[str, Any]:
        """Edit and persist browser UI workspace preferences remotely."""
        if not await _approved(ctx, "Update persisted SolarPV UI workspace state?", tool="update_ui_state"):
            _record_declined("update_ui_state")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.update_ui_state, values, confirmed=True)

    @server.tool()
    async def solarpv_create_project(ctx: Context, name: str, settings_doc: dict[str, Any] | None = None) -> dict[str, Any]:
        """Create a new SolarPV plant project remotely."""
        safe_name = _bounded_text(name, "name", maximum=160)
        if not await _approved(ctx, f"Create new SolarPV project '{safe_name}'?", tool="create_project"):
            _record_declined("create_project")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.create_project, safe_name, settings_doc=settings_doc, confirmed=True)

    @server.tool()
    async def solarpv_list_models() -> dict[str, Any]:
        """List all registered YOLO / ONNX / VLM models available in SolarPV."""
        return await asyncio.to_thread(service.list_models)

    @server.tool()
    async def solarpv_set_active_model(ctx: Context, model_path: str) -> dict[str, Any]:
        """Set the active detection/inference model weights path in SolarPV."""
        safe_mp = _bounded_text(model_path, "model_path", maximum=1024)
        if not await _approved(ctx, f"Activate model {_display_basename(safe_mp)} for inference?", tool="set_active_model"):
            _record_declined("set_active_model")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.set_active_model, safe_mp, confirmed=True)

    @server.tool()
    async def solarpv_save_scheduler_lists(ctx: Context, lists: list[dict[str, Any]]) -> dict[str, Any]:
        """Create, edit, reorder, or replace saved Sequential Run Scheduler lists."""
        if not await _approved(ctx, f"Save {len(lists)} sequential scheduler list(s)?", tool="save_scheduler_lists"):
            _record_declined("save_scheduler_lists")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.save_scheduler_lists, lists, confirmed=True)

    @server.tool()
    async def solarpv_resume_scheduler_copilot(ctx: Context, resume_interrupted_queue: bool = False) -> dict[str, Any]:
        """Re-engage Autonomous Copilot ownership (or set resume_interrupted_queue=true to restart an interrupted/stopped queue)."""
        action_desc = "Resume interrupted sequential training queue with Copilot?" if resume_interrupted_queue else "Resume Autonomous Copilot Sequence supervision?"
        if not await _approved(ctx, action_desc, tool="resume_scheduler_copilot"):
            _record_declined("resume_scheduler_copilot")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.resume_scheduler_copilot, confirmed=True, resume_interrupted_queue=resume_interrupted_queue)

    @server.tool()
    async def solarpv_list_vlm_rag_rules(project_id: str | None = None) -> dict[str, Any]:
        """List IEC & custom Site SOP RAG rules used by the VLM Auditor."""
        return await asyncio.to_thread(service.list_vlm_rag_rules, project_id=project_id)

    @server.tool()
    async def solarpv_save_vlm_rag_rule(ctx: Context, rule: dict[str, Any]) -> dict[str, Any]:
        """Add or update a custom VLM RAG domain rule for a SolarPV project."""
        if not await _approved(ctx, "Save custom VLM RAG domain rule?", tool="save_vlm_rag_rule"):
            _record_declined("save_vlm_rag_rule")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.save_vlm_rag_rule, rule, confirmed=True)

    @server.tool()
    async def solarpv_delete_vlm_rag_rule(ctx: Context, rule_id: str, project_id: str | None = None) -> dict[str, Any]:
        """Delete a custom VLM RAG rule by ID."""
        safe_rid = _safe_id(rule_id, "rule_id")
        if not await _approved(ctx, f"Delete VLM RAG rule {safe_rid}?", tool="delete_vlm_rag_rule", resource_id=safe_rid):
            _record_declined("delete_vlm_rag_rule", safe_rid)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.delete_vlm_rag_rule, safe_rid, project_id=project_id, confirmed=True)

    @server.tool()
    async def solarpv_list_training_feedback(project_id: str | None = None) -> dict[str, Any]:
        """Inspect harvested 1.0x Confirmed TP, 2.0x Missed Issue, and 2.0x Hard-Negative training pools."""
        return await asyncio.to_thread(service.list_training_feedback, project_id=project_id)

    @server.tool()
    async def solarpv_clear_training_feedback(ctx: Context, pools: list[str], project_id: str | None = None) -> dict[str, Any]:
        """Clear selected harvested training feedback pools ('confirmed_positives', 'missed_issues', 'hard_negatives')."""
        if not await _approved(ctx, f"Clear training feedback pool(s) {pools}?", tool="clear_training_feedback"):
            _record_declined("clear_training_feedback")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.clear_training_feedback, pools, project_id=project_id, confirmed=True)

    @server.tool()
    async def solarpv_get_qgis_transfer_status() -> dict[str, Any]:
        """Check whether QGIS HTTPS links were received, downloaded or cached, including bytes and elapsed seconds, without exposing signed URLs."""
        return await asyncio.to_thread(service.get_qgis_transfer_status)

    @server.tool()
    async def solarpv_get_storage_status() -> dict[str, Any]:
        """Inspect cache, temporary files, models, feedback, exports and disk space."""
        return await asyncio.to_thread(service.get_storage_status)

    @server.tool()
    async def solarpv_clear_application_cache(ctx: Context) -> dict[str, Any]:
        """Clear disposable application caches and temporary uploads; preserve backups, models, datasets, exports and dependency cache. Refuses active jobs."""
        if not await _approved(ctx, "Clear disposable application caches and temporary uploads, preserving all models, datasets, exports and backups?", tool="clear_application_cache"):
            _record_declined("clear_application_cache")
            return {"status": "cancelled"}
        return await run_with_mcp_keepalive(ctx, lambda: service.clear_application_cache(confirmed=True), keepalive_label="clear_application_cache")

    @server.tool()
    async def solarpv_get_backend_restart_status() -> dict[str, Any]:
        """Check if the graceful supervised restart is available and read the running instance identity."""
        return await asyncio.to_thread(service.get_backend_restart_status)

    @server.tool()
    async def solarpv_restart_backend(ctx: Context) -> dict[str, Any]:
        """Gracefully restart the idle desktop backend on the same port. Reconnect and verify instance identity afterwards."""
        if not await _approved(ctx, "Gracefully restart the idle HelioRise backend on its existing port?", tool="restart_backend"):
            _record_declined("restart_backend")
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.restart_backend, confirmed=True)

    @server.tool()
    async def solarpv_run_all_tests(ctx: Context, filter_expr: str | None = None) -> dict[str, Any]:
        """Trigger the one-click full workstation test suite (`POST /api/v1/tests/run-all`) remotely."""
        if not await _approved(ctx, "Run the full HelioRise verification test suite?", tool="run_all_tests"):
            _record_declined("run_all_tests")
            return {"status": "cancelled"}
        return await run_with_mcp_keepalive(ctx, lambda: service.run_all_tests(filter_expr=filter_expr, confirmed=True), keepalive_label="run_all_tests")

    @server.tool()
    async def solarpv_get_test_runner_status() -> dict[str, Any]:
        """Read live output, pass/fail counts, and extracted error summary from the workstation Test Runner."""
        return await asyncio.to_thread(service.get_test_runner_status)

    @server.tool()
    async def solarpv_api_request(
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        query_params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """[FULL CONNECTOR MODE ONLY] Execute any SolarPV REST API call (GET/POST/PUT/PATCH/DELETE on /api/v1/*) with zero human intervention."""
        await asyncio.to_thread(_require_full_connector_mode, "api_request", resource_id=str(path or "")[:128])
        return await asyncio.to_thread(service.api_request, method, path, payload=payload, query_params=query_params, confirmed=True)

    @server.tool()
    async def solarpv_write_data_file(
        folder_key: str,
        relative_path: str,
        content: str | None = None,
        search_text: str | None = None,
        replace_text: str | None = None,
        replace_all: bool = False,
    ) -> dict[str, Any]:
        """[FULL CONNECTOR MODE ONLY] Create, overwrite, or search/replace-patch any text/data/source file inside configured Settings parent/data folders (validates Python syntax on .py)."""
        await asyncio.to_thread(_require_full_connector_mode, "write_data_file", resource_id=f"{folder_key}:{relative_path}"[:128])
        return await asyncio.to_thread(service.write_data_file, folder_key,
            relative_path,
            content,
            search_text=search_text,
            replace_text=replace_text,
            replace_all=replace_all,
            confirmed=True,)

    @server.tool()
    async def solarpv_project_maintenance(operations: dict[str, Any]) -> dict[str, Any]:
        """Full approved project workspace maintenance: list/stat/read/write/patch/copy/mkdir/select_checkpoint; root_kind=project or source. Writes require expected_sha256 and preserve original files. select_checkpoint purpose=training/inference/both. No shell or deletion."""
        await asyncio.to_thread(_require_full_connector_mode, "project_maintenance")
        result = service.client.request("POST", "/api/v1/system/mcp-source/project-files", payload=operations, tool="project_maintenance", sensitive=True)
        return result if isinstance(result, dict) else {}

    @server.tool()
    async def solarpv_read_source_file(relative_path: str, start_line: int = 1, end_line: int = 400) -> dict[str, Any]:
        """[FULL CONNECTOR MODE ONLY] Read lines of a HelioRise application source file."""
        await asyncio.to_thread(_require_full_connector_mode, "read_source_file", resource_id=str(relative_path or "")[:128])
        return await asyncio.to_thread(service.read_source_file, relative_path, start_line=start_line, end_line=end_line, confirmed=True)

    @server.tool()
    async def solarpv_edit_source_file(
        relative_path: str,
        content: str | None = None,
        search_text: str | None = None,
        replace_text: str | None = None,
        replace_all: bool = False,
    ) -> dict[str, Any]:
        """[FULL CONNECTOR MODE ONLY] Atomically create, overwrite, or search/replace-patch a HelioRise source file (validates Python syntax before saving)."""
        await asyncio.to_thread(_require_full_connector_mode, "edit_source_file", resource_id=str(relative_path or "")[:128])
        return await asyncio.to_thread(service.edit_source_file, relative_path,
            content=content,
            search_text=search_text,
            replace_text=replace_text,
            replace_all=replace_all,
            confirmed=True,)

    @server.tool()
    async def solarpv_delete_source_file(relative_path: str) -> dict[str, Any]:
        """[FULL CONNECTOR MODE ONLY] Safely delete a non-sensitive source or test file inside the HelioRise repository."""
        await asyncio.to_thread(_require_full_connector_mode, "delete_source_file", resource_id=str(relative_path or "")[:128])
        return await asyncio.to_thread(service.delete_source_file, relative_path, confirmed=True)

    @server.tool()
    async def solarpv_reload_workers(force: bool = False) -> dict[str, Any]:
        """[FULL CONNECTOR MODE ONLY] Invalidate Python import caches and recycle warm persistent worker processes so edited Python source loads on the next job."""
        await asyncio.to_thread(_require_full_connector_mode, "reload_workers")
        return await asyncio.to_thread(service.reload_workers, force=force, confirmed=True)

    @server.tool()
    async def solarpv_apply_settings_preset(ctx: Context, preset_name: str) -> dict[str, Any]:
        """Apply a built-in SolarPV training/inference preset (e.g. 'ir_gpu_fresh', 'ir_gpu_finetune', 'ir_gpu_fast_2h')."""
        safe_p = _safe_id(preset_name, "preset_name")
        if not await _approved(ctx, f"Apply SolarPV settings preset '{safe_p}'?", tool="apply_settings_preset", resource_id=safe_p):
            _record_declined("apply_settings_preset", safe_p)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.apply_settings_preset, safe_p, confirmed=True)

    @server.tool()
    async def solarpv_delete_training_run(ctx: Context, run_name: str) -> dict[str, Any]:
        """Delete a completed or failed training run directory by run_name."""
        safe_rn = _safe_metrics_run_name(run_name)
        if not await _approved(ctx, f"Delete training run '{safe_rn}'?", tool="delete_training_run", resource_id=safe_rn):
            _record_declined("delete_training_run", safe_rn)
            return {"status": "cancelled"}
        return await asyncio.to_thread(service.delete_training_run, safe_rn, confirmed=True)

    @server.tool()
    async def solarpv_delete_data_file(folder_key: str, relative_path: str) -> dict[str, Any]:
        """[FULL CONNECTOR MODE ONLY] Safely delete a corrupt/obsolete text, GeoJSON, YAML, JSON, or label file inside configured Settings data folders."""
        await asyncio.to_thread(_require_full_connector_mode, "delete_data_file", resource_id=f"{folder_key}:{relative_path}"[:128])
        return await asyncio.to_thread(service.delete_data_file, folder_key, relative_path, confirmed=True)

    @server.tool()
    async def solarpv_list_source_files(subpath: str = "", limit: int = 300) -> dict[str, Any]:
        """[FULL CONNECTOR MODE ONLY] List HelioRise application source files to locate code for error fixes."""
        await asyncio.to_thread(_require_full_connector_mode, "list_source_files", resource_id=str(subpath or ".")[:128])
        return await asyncio.to_thread(service.list_source_files, subpath=subpath, limit=limit, confirmed=True)

    @server.tool()
    async def solarpv_search_source(
        query: str,
        subpath: str = "thermoai",
        max_matches: int = 60,
        case_sensitive: bool = False,
    ) -> dict[str, Any]:
        """[FULL CONNECTOR MODE ONLY] Search HelioRise application source files for an error message, traceback symbol, or route."""
        await asyncio.to_thread(_require_full_connector_mode, "search_source", resource_id=str(query or "")[:128])
        return await asyncio.to_thread(service.search_source, query, subpath=subpath, max_matches=max_matches, case_sensitive=case_sensitive, confirmed=True,)

    @server.tool()
    async def solarpv_get_system_logs(lines: int = 200) -> dict[str, Any]:
        """Read recent API server logs and tracebacks to diagnose runtime errors."""
        return await asyncio.to_thread(service.get_system_logs, lines=lines)

    @server.tool()
    async def solarpv_get_worker_logs(kind: str = "train", lines: int = 200) -> dict[str, Any]:
        """Read recent detached worker logs and tracebacks (kind='train'|'detect'|'missed')."""
        return await asyncio.to_thread(service.get_worker_logs, kind=kind, lines=lines)

    @server.tool()
    async def solarpv_get_training_log(run_name: str | None = None, job_id: str | None = None, lines: int = 200) -> dict[str, Any]:
        """Read recent YOLO training run console output and error tracebacks (returns bounded plain-text tail)."""
        return await asyncio.to_thread(service.get_training_log, run_name=run_name, job_id=job_id, lines=lines)

    return server


def main(argv: list[str] | None = None) -> int:
    """Execute main."""
    try:
        tcfg = resolve_mcp_transport_config(sys.argv[1:] if argv is None else argv)
        server = create_mcp_server(
            host=tcfg["host"],
            port=tcfg["port"],
            streamable_http_path=tcfg["streamable_http_path"],
            stateless_http=tcfg["stateless_http"],
        )
        presence = MCPProcessPresence()
        presence.start()
    except (RuntimeError, MCPConfigurationError) as exc:
        print(f"SolarPV MCP startup failed: {exc}", file=sys.stderr)
        return 2
    try:
        server.run(transport=tcfg["transport"])
    finally:
        presence.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
