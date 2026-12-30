"""Standalone Vision-Language Model (VLM) Detection Auditor, Pattern Memory & RAG Service.

Completely independent from AI Co-Pilot:
- Uses dedicated VLM provider settings (`target="vlm_strict"`) with zero Co-Pilot tool-schema coupling.
- Persists VLM conversations and approval-bound VLM actions in `vlm_review_proposals.sqlite3`.
- Sends 20%-padded thermal crops + calibrated °C telemetry + saved project reference patterns + IEC/Site RAG rules
  directly to multimodal vision models (including local Ollama `qwen2.5vl:7b`) without requiring OpenAI function calling.
"""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty, list_or_empty
import logging

import base64
from datetime import datetime, timedelta, timezone
import json
import math
import re
import sqlite3
from typing import Any, Callable
import uuid
from pathlib import Path

from .ai_provider import AIProviderError, chat, configured_vlm_only_providers
from .config import canonical_class_entries, inference_display_name, load_class_map
from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
from .hybrid_pipeline import HybridRAGStore
from .module_types import resolve_technology_class_consolidation
from .schemas import DetectionEditRequest
from .vlm_review import DEFAULT_VLM_MAX_PIXELS, VLMReviewError, VLMReviewLedger, analyze_detection_patterns, encode_crop_jpeg_bytes, parse_qwen_bbox_2d, qwen_bbox_2d_to_asset_geometry, resize_pil_dynamic_qwen_vl, resolve_qwen_patch_multiple, strip_vlm_thinking_blocks


def _ensure_vlm_tables(db_path: Path) -> None:
    if is_link_or_reparse_point(db_path):
        raise VLMReviewError("VLM database path cannot be a symbolic link.")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists() and not is_regular_nonsymlink_file(db_path):
        raise VLMReviewError("VLM database must be a regular file.")
    from .core.sqlite import open_tuned_sqlite
    conn = open_tuned_sqlite(db_path, busy_timeout_ms=30000, wal=True, row_factory=None)
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS vlm_conversations(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_vlm_conv_id ON vlm_conversations(conversation_id, id)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS vlm_pending_actions(
                token TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                tool TEXT NOT NULL,
                summary TEXT NOT NULL,
                arguments_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                consumed_at TEXT
            )"""
        )
    finally:
        conn.commit()
        conn.close()


def _canon_uuid(raw_id: str | None) -> str:
    if not raw_id:
        return str(uuid.uuid4())
    try:
        return str(uuid.UUID(str(raw_id).strip()))
    except (TypeError, ValueError, AttributeError) as exc:
        raise VLMReviewError("Invalid VLM conversation UUID.") from exc


def get_vlm_conversation_messages(db_path: Path, conversation_id: str, *, limit: int = 48) -> list[dict[str, Any]]:
    """Execute get vlm conversation messages."""
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    from .core.sqlite import open_tuned_sqlite
    conn = open_tuned_sqlite(db_path, busy_timeout_ms=30000, wal=True, row_factory=sqlite3.Row)
    try:
        rows = conn.execute(
            "SELECT role, content, created_at FROM ("
            "  SELECT id, role, content, created_at FROM vlm_conversations WHERE conversation_id=? ORDER BY id DESC LIMIT ?"
            ") ORDER BY id ASC",
            (cid, max(1, min(100, int(limit)))),
        ).fetchall()
        return [{"role": str(r["role"]), "content": str(r["content"]), "created_at": str(r["created_at"])} for r in rows]
    finally:
        conn.close()


def append_vlm_conversation_message(db_path: Path, conversation_id: str, role: str, content: str) -> None:
    """Execute append vlm conversation message."""
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    clean_role = str(role or "").strip().lower()
    clean_text = str(content or "").strip()
    if clean_role not in {"user", "assistant"} or not clean_text:
        return
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    from .core.sqlite import open_tuned_sqlite
    conn = open_tuned_sqlite(db_path, busy_timeout_ms=30000, wal=True, row_factory=None)
    try:
        conn.execute(
            "INSERT INTO vlm_conversations(conversation_id, role, content, created_at) VALUES(?,?,?,?)",
            (cid, clean_role, clean_text[:10000], now),
        )
        conn.execute(
            "DELETE FROM vlm_conversations WHERE conversation_id=? AND id NOT IN "
            "(SELECT id FROM vlm_conversations WHERE conversation_id=? ORDER BY id DESC LIMIT 100)",
            (cid, cid),
        )
        conn.commit()
    finally:
        conn.close()


def clear_vlm_conversation(db_path: Path, conversation_id: str) -> dict[str, Any]:
    """Execute clear vlm conversation."""
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    from .core.sqlite import open_tuned_sqlite
    conn = open_tuned_sqlite(db_path, busy_timeout_ms=30000, wal=True, row_factory=None)
    try:
        cur = conn.execute("DELETE FROM vlm_conversations WHERE conversation_id=?", (cid,))
        conn.execute("DELETE FROM vlm_pending_actions WHERE conversation_id=?", (cid,))
        conn.commit()
        return {"cleared": True, "conversation_id": cid, "removed_messages": int(cur.rowcount or 0)}
    finally:
        conn.close()


def stage_vlm_pending_action(
    db_path: Path,
    *,
    conversation_id: str,
    tool: str,
    summary: str,
    arguments: dict[str, Any],
    ttl_seconds: int = 1800,
) -> dict[str, Any]:
    """Execute stage vlm pending action."""
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    token = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=max(120, int(ttl_seconds)))
    from .core.sqlite import open_tuned_sqlite
    conn = open_tuned_sqlite(db_path, busy_timeout_ms=30000, wal=True, row_factory=None)
    try:
        conn.execute("DELETE FROM vlm_pending_actions WHERE expires_at<=?", (now.isoformat(timespec="seconds"),))
        conn.execute(
            "INSERT INTO vlm_pending_actions(token, conversation_id, tool, summary, arguments_json, created_at, expires_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                token,
                cid,
                str(tool),
                str(summary)[:400],
                json.dumps(arguments, ensure_ascii=False),
                now.isoformat(timespec="seconds"),
                expires.isoformat(timespec="seconds"),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "token": token,
        "tool": tool,
        "summary": summary,
        "arguments": arguments,
        "scope": "vlm",
    }


def consume_vlm_pending_action(db_path: Path, *, token: str, conversation_id: str) -> tuple[str, dict[str, Any]] | None:
    """Execute consume vlm pending action."""
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    clean_tok = str(token or "").strip()
    if not re.fullmatch(r"[0-9a-f]{32}", clean_tok):
        return None
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    from .core.sqlite import open_tuned_sqlite
    conn = open_tuned_sqlite(db_path, busy_timeout_ms=30000, wal=True, row_factory=sqlite3.Row)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT tool, arguments_json, expires_at, consumed_at FROM vlm_pending_actions WHERE token=? AND conversation_id=?",
            (clean_tok, cid),
        ).fetchone()
        if row is None or row["consumed_at"] is not None or str(row["expires_at"]) <= now_iso:
            conn.rollback()
            return None
        conn.execute("UPDATE vlm_pending_actions SET consumed_at=? WHERE token=?", (now_iso, clean_tok))
        conn.commit()
        return str(row["tool"]), json.loads(str(row["arguments_json"]))
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def release_vlm_pending_action(db_path: Path, *, token: str, conversation_id: str) -> bool:
    """Clear consumed_at when an approved VLM action fails execution so the operator can fix and retry."""
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    clean_tok = str(token or "").strip()
    if not re.fullmatch(r"[0-9a-f]{32}", clean_tok):
        return False
    from .core.sqlite import open_tuned_sqlite
    conn = open_tuned_sqlite(db_path, busy_timeout_ms=30000, wal=True, row_factory=None)
    try:
        cur = conn.execute(
            "UPDATE vlm_pending_actions SET consumed_at=NULL WHERE token=? AND conversation_id=? AND consumed_at IS NOT NULL",
            (clean_tok, cid),
        )
        conn.commit()
        return bool(cur.rowcount)
    finally:
        conn.close()


def decline_vlm_pending_action(db_path: Path, *, token: str, conversation_id: str) -> bool:
    """Execute decline vlm pending action."""
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    clean_tok = str(token or "").strip()
    from .core.sqlite import open_tuned_sqlite
    conn = open_tuned_sqlite(db_path, busy_timeout_ms=30000, wal=True, row_factory=None)
    try:
        cur = conn.execute("DELETE FROM vlm_pending_actions WHERE token=? AND conversation_id=?", (clean_tok, cid))
        conn.commit()
        return bool(cur.rowcount)
    finally:
        conn.close()


_CLASS_SYNONYMS: dict[str, str] = {
    "tracker malfunction": "tracker_malfunction",
    "tracker stuck": "tracker_malfunction",
    "tracker issue": "tracker_malfunction",
    "table disorientation": "table_disorientation",
    "disoriented table": "table_disorientation",
    "bypass diode": "diode_failure",
    "bypass diode active": "diode_failure",
    "diode failure": "diode_failure",
    "diode hot": "diode_failure",
    "substring short circuit": "substring_short_circuit",
    "substring in short circuit": "substring_short_circuit",
    "module short circuit": "module_reverse_polarity",
    "module short ckt": "module_reverse_polarity",
    "module shortckt": "module_reverse_polarity",
    "module reverse polarity": "module_reverse_polarity",
    "module hot": "module_failure",
    "module failure": "module_failure",
    "open circuit module": "module_failure",
    "string hot": "string_failure",
    "string failure": "string_failure",
    "open circuit string": "string_failure",
    "string short circuit": "string_reverse_polarity",
    "string short ckt": "string_reverse_polarity",
    "string reverse polarity": "string_reverse_polarity",
    "combiner box offline": "combiner_box_offline",
    "combiner offline": "combiner_box_offline",
    "combiner box hot": "combiner_boxes",
    "cell failure": "cell_failure",
    "single cell hotspot": "single_cell_hotspot",
    "multicell hotspot": "multicell_hotspot",
    "multi cell hotspot": "multicell_hotspot",
    "junction box hot": "junction_box_hot",
    "pid": "potential_induced_degradation",
    "suspected crack": "potential_induced_degradation",
    "suspected crack module": "potential_induced_degradation",
    "cracked module": "cracked_modules",
    "suspected soiling": "suspected_soiling",
    "soiling": "dirt",
    "vegetation": "vegetation",
    "shadow": "shadow",
    "shading": "shadow",
    "coldspot": "coldspot",
    "missing module": "missing_module",
    "centre brace hot": "centre_brace_hot",
    "center brace hot": "centre_brace_hot",
    "end brace hot": "end_brace_hot",
    "central harness hot": "central_harness_hot",
    "central busbar hot": "central_busbar_hot",
    "hotspot": "hotspot",
    "hot spot": "hotspot",
}


def resolve_mentioned_class(text: str, module_type: str | None = None) -> dict[str, Any] | None:
    """Match an operator-mentioned or VLM-suggested defect class name/display name."""
    norm = re.sub(r"[_-]+", " ", str(text or "").casefold())
    norm = re.sub(r"\s+", " ", norm).strip()
    if not norm:
        return None
    cmap = load_class_map()
    by_name = {str(entry["name"]).casefold(): entry for entry in cmap.model_by_index.values()}

    matched_entry: dict[str, Any] | None = None
    for phrase in sorted(_CLASS_SYNONYMS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(phrase)}\b", norm):
            matched_entry = by_name.get(_CLASS_SYNONYMS[phrase])
            if matched_entry is not None:
                break
    if matched_entry is None:
        candidates = sorted(
            cmap.model_by_index.values(),
            key=lambda c: max(len(str(c.get("name") or "")), len(str(c.get("display_name") or ""))),
            reverse=True,
        )
        for entry in candidates:
            c_name = re.sub(r"[_-]+", " ", str(entry.get("name") or "").casefold()).strip()
            d_name = re.sub(r"[_-]+", " ", str(entry.get("display_name") or "").casefold()).strip()
            if (len(c_name) >= 4 and re.search(rf"\b{re.escape(c_name)}\b", norm)) or (
                len(d_name) >= 4 and re.search(rf"\b{re.escape(d_name)}\b", norm)
            ):
                matched_entry = entry
                break
    if matched_entry is None:
        return None
    if module_type:
        target_name, remap_names = resolve_technology_class_consolidation(module_type)
        if target_name and str(matched_entry["name"]).casefold() in remap_names and target_name in by_name:
            matched_entry = by_name[target_name]
    return matched_entry




def _active_vlm_vision_prefs() -> tuple[bool, int, bool, str]:
    from . import ai_provider as _ap
    st = getattr(_ap, "_SETTINGS_STORE", None)
    if st is None:
        return True, DEFAULT_VLM_MAX_PIXELS, True, ""
    try:
        vsec = (st.get() or {}).get("VLM") or {}
        return (
            bool(vsec.get("DynamicResolution", True)),
            max(131072, min(4_194_304, int(vsec.get("MaxPixels") or DEFAULT_VLM_MAX_PIXELS))),
            bool(vsec.get("EnableBBox2D", True)),
            str(vsec.get("CompareModel") or "").strip(),
        )
    except Exception:
        logging.getLogger(__name__).debug("Could not read VLM dynamic resolution settings; using defaults", exc_info=True)
        return True, DEFAULT_VLM_MAX_PIXELS, True, ""


def _extract_balanced_json_dict(candidate: str) -> dict[str, Any] | None:
    """Parse a JSON dict even when nested braces or trailing text appear inside a fenced block."""
    start = candidate.find("{")
    if start == -1:
        return None
    depth = 0
    in_str = False
    esc = False
    for idx in range(start, len(candidate)):
        ch = candidate[idx]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    parsed = json.loads(candidate[start:idx + 1])
                    if isinstance(parsed, dict):
                        return parsed
                except json.JSONDecodeError:
                    return None
    return None


def _parse_optional_vlm_json_block(raw_text: str) -> tuple[str, dict[str, Any]]:
    """Extract optional trailing ```json ... ``` audit block while stripping Qwen3-VL <think> blocks."""
    # HR-60-VLM: Match full fenced block and use balanced-brace extraction so nested JSON dicts/arrays never truncate.
    text = strip_vlm_thinking_blocks(raw_text)
    fenced_matches = list(re.finditer(r"```(?:json)?\s*([\s\S]*?)\s*```", text, flags=re.IGNORECASE))
    for fenced in reversed(fenced_matches):
        obj = _extract_balanced_json_dict(fenced.group(1))
        if isinstance(obj, dict):
            clean_prose = (text[:fenced.start()] + text[fenced.end():]).strip()
            return clean_prose or str(obj.get("analysis") or obj.get("explanation") or text), obj
    if text.startswith("{") and text.endswith("}"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                prose = str(obj.get("analysis") or obj.get("reply") or obj.get("explanation") or "").strip()
                return prose or text, obj
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 342", exc_info=True)
    return text, {}


_VALID_VLM_REVIEW_STATUSES = frozenset({"confirmed", "rejected", "needs_review"})


def _fast_job_meta(store: Any, job_id: str) -> dict[str, Any] | None:
    if not job_id:
        return None
    if hasattr(store, "get_job_summary"):
        doc = store.get_job_summary(job_id)
        if doc:
            return doc
    return store.get_job(job_id) if hasattr(store, "get_job") else None


def _lookup_detections_by_ids(store: Any, run_id: str, det_ids: list[str]) -> list[dict[str, Any]]:
    """Deduplicate, strip, and chunk detection IDs (<=250) so store.list_detections_by_ids never raises StoreError on duplicates/>250 IDs."""
    ordered_unique = list(dict.fromkeys(str(x).strip() for x in det_ids if str(x or "").strip()))
    if not ordered_unique:
        return []
    if hasattr(store, "list_detections_by_ids"):
        found: list[dict[str, Any]] = []
        for offset in range(0, len(ordered_unique), 250):
            found.extend(store.list_detections_by_ids(run_id, ordered_unique[offset : offset + 250]))
        return found
    want = set(ordered_unique)
    return [r for r in store.list_detections(run_id, limit=50000, include_excluded=True) if str(r.get("id")) in want]


def _job_excluded_classes(job_meta: dict[str, Any] | None) -> tuple[str, frozenset[str]]:
    from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type
    j_req = ((job_meta or {}).get("request") or {}) if isinstance((job_meta or {}).get("request"), dict) else {}
    j_res = ((job_meta or {}).get("result") or {}) if isinstance((job_meta or {}).get("result"), dict) else {}
    raw_mt = str(j_req.get("module_type") or j_res.get("module_type") or "").strip()
    norm_mt = "other"
    if raw_mt:
        try:
            norm_mt = normalize_module_type(raw_mt, allow_mixed=True)
        except ValueError:
            norm_mt = "other"
    excl = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_mt, frozenset()) if norm_mt in {"crystalline_silicon", "thin_film"} else frozenset()
    return norm_mt, excl


def _parse_strict_int(raw: Any, label: str) -> int:
    if isinstance(raw, bool):
        raise VLMReviewError(f"{label} must be an integer, not a boolean.")
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise VLMReviewError(f"{label} must be a valid integer.") from exc


def _validate_vlm_polygon_points(raw_poly: Any) -> list[list[float]]:
    if not isinstance(raw_poly, list) or len(raw_poly) < 3 or len(raw_poly) > 256:
        raise VLMReviewError("Valid bbox_2d polygon with 3..256 vertices is required for box refinement.")
    cleaned: list[list[float]] = []
    for pt in raw_poly:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise VLMReviewError("Each polygon vertex must be a 2-element [x, y] coordinate pair.")
        if isinstance(pt[0], bool) or isinstance(pt[1], bool):
            raise VLMReviewError("Polygon coordinates must be finite numbers, not booleans.")
        try:
            x_v, y_v = float(pt[0]), float(pt[1])
        except (TypeError, ValueError) as exc:
            raise VLMReviewError("Polygon coordinates must be finite numbers.") from exc
        if not (math.isfinite(x_v) and math.isfinite(y_v)):
            raise VLMReviewError("Polygon coordinates must be finite numbers.")
        cleaned.append([x_v, y_v])
    return cleaned


def execute_vlm_approved_action(
    *,
    name: str,
    arguments: dict[str, Any],
    conversation_id: str,
    store: Any,
    app_home: Path,
    vlm_review_ledger: VLMReviewLedger,
    refresh_detection_module_association: Callable[[str, str], Any] | None = None,
) -> dict[str, Any]:
    """Execute an operator-approved VLM Review mutation against the active run or VLM memory."""
    if not isinstance(arguments, dict):
        raise VLMReviewError("VLM action arguments must be a JSON object.")
    cmap = load_class_map()
    assoc_cb = refresh_detection_module_association or (lambda *_: None)

    if name == "refine_detection_bbox":
        job_id = str(arguments.get("job_id") or "")
        detection_id = str(arguments.get("detection_id") or "")
        new_poly = _validate_vlm_polygon_points(arguments.get("polygon"))
        job = _fast_job_meta(store, job_id)
        if not job or not job.get("run_id"):
            raise VLMReviewError("Inference job not found.")
        rows = _lookup_detections_by_ids(store, str(job["run_id"]), [detection_id])
        if not rows:
            raise VLMReviewError(f"Detection {detection_id} is no longer available.")
        row = rows[0]
        class_index = _parse_strict_int(arguments.get("class_index", row.get("model_index", row.get("class_index", 0))), "class_index")
        class_item = cmap.model_by_index.get(class_index)
        if not class_item:
            raise VLMReviewError(f"Class index {class_index} is outside the 41-class taxonomy.")
        norm_mt_ref, excl_ref = _job_excluded_classes(job)
        if str(class_item["name"]) in excl_ref:
            raise VLMReviewError(f"Class '{class_item['display_name']}' is not applicable to {norm_mt_ref} PV modules.")
        from .routes.detection_actions import edit_detection_action
        edited = edit_detection_action(
            store, job_id, detection_id,
            DetectionEditRequest(asset_path=str(row.get("asset_path") or ""), class_index=class_index, polygon=new_poly),
            assoc_cb,
        )
        notes = str(arguments.get("notes") or "").strip()
        status = str(arguments.get("review_status") or "").strip()
        if status in {"confirmed", "rejected", "needs_review"} or notes:
            store.review_detection(detection_id, {"status": status or str(row.get("review_status") or "confirmed"), "notes": notes[:1000]})
        return {"job_id": job_id, "detection_id": detection_id, "class_index": class_index, "class_name": class_item["name"], "polygon": new_poly, "bbox_2d": arguments.get("bbox_2d"), "review_status": status or edited.get("review_status")}

    if name == "reclassify_detection":
        job_id = str(arguments.get("job_id") or "")
        detection_id = str(arguments.get("detection_id") or "")
        class_index = _parse_strict_int(arguments.get("class_index", 0), "class_index")
        class_item = cmap.model_by_index.get(class_index)
        if not class_item:
            raise VLMReviewError(f"Class index {class_index} is outside the 41-class taxonomy.")
        job = _fast_job_meta(store, job_id)
        if not job or not job.get("run_id"):
            raise VLMReviewError("Inference job not found.")
        norm_mt_rec, excl_rec = _job_excluded_classes(job)
        if str(class_item["name"]) in excl_rec:
            raise VLMReviewError(f"Class '{class_item['display_name']}' is not applicable to {norm_mt_rec} PV modules.")
        from .routes.detection_actions import edit_detection_action
        rows = _lookup_detections_by_ids(store, str(job["run_id"]), [detection_id])
        if not rows:
            raise VLMReviewError(f"Detection {detection_id} is no longer available.")
        row = rows[0]
        poly = ((row.get("geometry") or {}).get("polygon") if isinstance(row.get("geometry"), dict) else None) or row.get("polygon")
        asset_path = str(row.get("asset_path") or "")
        edited = edit_detection_action(
            store,
            job_id,
            detection_id,
            DetectionEditRequest(asset_path=asset_path, class_index=class_index, polygon=poly),
            assoc_cb,
        )
        status = str(arguments.get("review_status") or "").strip()
        notes = str(arguments.get("notes") or "").strip()
        if status in {"confirmed", "rejected", "needs_review"}:
            store.review_detection(detection_id, {"status": status, "notes": notes[:1000]})
        return {
            "job_id": job_id,
            "detection_id": detection_id,
            "class_index": class_index,
            "class_name": class_item["name"],
            "class_display_name": inference_display_name(class_item),
            "review_status": status or edited.get("review_status"),
        }

    if name == "review_detection":
        job_id = str(arguments.get("job_id") or "").strip()
        detection_id = str(arguments.get("detection_id") or "").strip()
        status = str(arguments.get("status") or "confirmed").strip().casefold()
        if status not in _VALID_VLM_REVIEW_STATUSES:
            raise VLMReviewError(f"Unsupported review status {status!r}; expected confirmed, rejected, or needs_review.")
        j_meta = _fast_job_meta(store, job_id)
        if not j_meta or not j_meta.get("run_id"):
            raise VLMReviewError("Inference job not found.")
        owned = _lookup_detections_by_ids(store, str(j_meta["run_id"]), [detection_id])
        if not owned:
            raise VLMReviewError(f"Detection {detection_id} does not belong to inference job {job_id}.")
        owned_row = owned[0]
        notes = str(arguments.get("notes") or "").strip()[:1000]
        exclude = bool(arguments.get("exclude", False))
        res = store.review_detection(detection_id, {"status": status, "notes": notes})
        if exclude:
            store.set_detection_excluded(detection_id, True)
        elif "exclude" in arguments and arguments.get("exclude") is False and owned_row.get("excluded"):
            store.set_detection_excluded(detection_id, False)
        if exclude or status == "rejected":
            try:
                from .annotation import remove_confirmed_positive_feedback_for_detection
                if j_meta.get("project_id"):
                    remove_confirmed_positive_feedback_for_detection(
                        app_home / "reviewed_confirmed_positives" / str(j_meta["project_id"]),
                        job_id=job_id,
                        detection_id=detection_id,
                        asset_path=owned_row.get("asset_path"),
                    )
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal TP feedback cleanup skipped", exc_info=True)
            try:
                from .negative_samples import sync_reviewer_hard_negative_crop
                sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=job_id, detection_id=detection_id)
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal hard-negative sync skipped", exc_info=True)
        elif status in {"confirmed", "needs_review"} and not exclude:
            try:
                from .negative_samples import remove_reviewer_hard_negative_crop
                remove_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=job_id, detection_id=detection_id)
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal hard-negative cleanup skipped", exc_info=True)
        return {**res, "job_id": job_id, "status": status, "excluded": exclude}

    if name == "batch_review_detections":
        job_id = str(arguments.get("job_id") or "").strip()
        decisions = arguments.get("decisions")
        if not isinstance(decisions, list) or not decisions:
            raise VLMReviewError("Batch review requires a non-empty decisions list.")
        if len(decisions) > 2000:
            raise VLMReviewError("Batch review exceeds the maximum 2,000 decisions per approved VLM action.")
        j_meta = _fast_job_meta(store, job_id)
        if not j_meta or not j_meta.get("run_id"):
            raise VLMReviewError("Inference job not found.")
        run_id_chk = str(j_meta["run_id"])
        cand_dids = [str(item.get("detection_id") or "").strip() for item in decisions if isinstance(item, dict) and str(item.get("detection_id") or "").strip()]
        owned_by_id = {str(r.get("id")): r for r in _lookup_detections_by_ids(store, run_id_chk, cand_dids)} if cand_dids else {}
        # Preflight all decisions before mutating anything, including duplicate or stale rows.
        if len(cand_dids) != len(decisions) or len(set(cand_dids)) != len(cand_dids):
            raise VLMReviewError("Invalid or duplicate detection IDs in batch proposal.")
        for item in decisions:
            row = owned_by_id.get(str(item["detection_id"]).strip())
            if row is None or str(item.get("status") or "needs_review").casefold() not in _VALID_VLM_REVIEW_STATUSES:
                raise VLMReviewError("Invalid detection or status in batch proposal.")
            for key, actual in (("expected_review_status", row.get("review_status")), ("expected_class_index", row.get("model_index", row.get("class_index"))), ("expected_excluded", bool(row.get("excluded"))), ("expected_polygon", row.get("polygon"))):
                if key in item and item[key] != actual:
                    raise VLMReviewError("Detection changed since VLM review. Run the pattern review again.")
        confirmed = rejected = excluded = updated = 0
        for item in decisions:
            if not isinstance(item, dict):
                continue
            did = str(item.get("detection_id") or "").strip()
            st = str(item.get("status") or "needs_review").strip().casefold()
            nt = str(item.get("notes") or "").strip()
            ex = bool(item.get("exclude", False))
            if not did:
                continue
            if st not in _VALID_VLM_REVIEW_STATUSES:
                raise VLMReviewError(f"Unsupported batch review status {st!r} for detection {did}.")
            owned_row = owned_by_id.get(did)
            if owned_row is None:
                raise VLMReviewError(f"Detection {did} does not belong to inference job {job_id}.")
            # Export preferences are not human-verified defect labels.
            if arguments.get("pattern_only") is True:
                if ex and st == "rejected":
                    store.set_detection_excluded(did, True)
                    excluded += 1
                    updated += 1
                continue
            store.review_detection(did, {"status": st, "notes": nt[:1000]})
            if ex:
                store.set_detection_excluded(did, True)
                excluded += 1
            elif "exclude" in item and item.get("exclude") is False and owned_row.get("excluded"):
                store.set_detection_excluded(did, False)
            if ex or st == "rejected":
                try:
                    from .annotation import remove_confirmed_positive_feedback_for_detection
                    if j_meta.get("project_id"):
                        remove_confirmed_positive_feedback_for_detection(
                            app_home / "reviewed_confirmed_positives" / str(j_meta["project_id"]),
                            job_id=job_id,
                            detection_id=did,
                            asset_path=owned_row.get("asset_path"),
                        )
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal batch TP feedback cleanup skipped", exc_info=True)
                try:
                    from .negative_samples import sync_reviewer_hard_negative_crop
                    sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=job_id, detection_id=did)
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal batch hard-negative sync skipped", exc_info=True)
            elif st in {"confirmed", "needs_review"} and not ex:
                try:
                    from .negative_samples import remove_reviewer_hard_negative_crop
                    remove_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=job_id, detection_id=did)
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal batch hard-negative cleanup skipped", exc_info=True)
            if st == "confirmed":
                confirmed += 1
            elif st == "rejected":
                rejected += 1
            updated += 1
        return {
            "job_id": job_id,
            "updated_count": updated,
            "confirmed": confirmed,
            "rejected": rejected,
            "excluded": excluded,
        }

    if name == "batch_reclassify_detections":
        from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, consolidate_class_index_for_technology, normalize_module_type

        job_id = str(arguments.get("job_id") or "")
        proposal_id = str(arguments.get("proposal_id") or "")
        raw_changes = arguments.get("changes")
        if not isinstance(raw_changes, list) or not raw_changes:
            raise VLMReviewError("Batch reclassification requires a non-empty changes list.")
        if len(raw_changes) > 2000:
            raise VLMReviewError("Batch reclassification exceeds the maximum 2,000 changes per approved VLM action.")
        changes = list(raw_changes)
        rationale = str(arguments.get("rationale") or "VLM batch reclassification")[:1000]
        j_meta = _fast_job_meta(store, job_id)
        if not j_meta or not j_meta.get("run_id"):
            raise VLMReviewError("Inference job not found.")
        j_req = (j_meta.get("request") or {}) if isinstance(j_meta.get("request"), dict) else {}
        j_res = (j_meta.get("result") or {}) if isinstance(j_meta.get("result"), dict) else {}
        raw_mt = str(j_req.get("module_type") or j_res.get("module_type") or "").strip()
        do_cons = bool(j_req.get("consolidate_technology_classes", True))
        norm_mt = "other"
        if raw_mt:
            try:
                norm_mt = normalize_module_type(raw_mt, allow_mixed=True)
            except ValueError:
                norm_mt = "other"
        excl_names = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_mt, frozenset()) if norm_mt in {"crystalline_silicon", "thin_film"} else frozenset()

        vlm_review_ledger.consume(conversation_id=conversation_id, job_id=job_id, proposal_id=proposal_id, changes=changes)
        try:
            enriched = []
            for ch in changes:
                if not isinstance(ch, dict) or not str(ch.get("detection_id") or "").strip():
                    raise VLMReviewError("Each batch reclassification entry must include a valid detection_id.")
                if "class_index" not in ch or "expected_class_index" not in ch:
                    raise VLMReviewError("Each batch reclassification entry must include class_index and expected_class_index.")
                raw_ci = _parse_strict_int(ch["class_index"], "class_index")
                exp_ci = _parse_strict_int(ch["expected_class_index"], "expected_class_index")
                if raw_ci not in cmap.model_by_index:
                    raise VLMReviewError(f"Class index {raw_ci} is outside the 41-class taxonomy.")
                raw_entry = cmap.model_by_index[raw_ci]
                if str(raw_entry["name"]) in excl_names:
                    raise VLMReviewError(f"Class '{raw_entry['display_name']}' is not applicable to {norm_mt} PV modules.")
                ci = consolidate_class_index_for_technology(raw_ci, norm_mt, consolidate=do_cons, class_map=cmap)
                entry = cmap.model_by_index[ci]
                enriched.append({
                    "detection_id": str(ch["detection_id"]).strip(),
                    "class_index": ci,
                    "class_id": int(entry["class_id"]),
                    "class_name": str(entry["name"]),
                    "class_display_name": inference_display_name(entry),
                    "expected_class_index": exp_ci,
                })
            return store.batch_reclassify_detections(job_id, enriched, rationale=rationale)
        except Exception:
            vlm_review_ledger.release_consumed(proposal_id, conversation_id=conversation_id, job_id=job_id)
            raise

    if name == "save_visual_pattern":
        job_id = str(arguments.get("job_id") or "")
        job = _fast_job_meta(store, job_id)
        if not job or not job.get("run_id"):
            raise VLMReviewError("Select a completed inference job before saving a visual pattern.")
        project_id = str(job.get("project_id") or (store.ensure_default_project() or {}).get("id") or "default")
        det_ids = [str(x).strip() for x in (arguments.get("detection_ids") or []) if str(x).strip()][:100]
        rows = _lookup_detections_by_ids(store, str(job["run_id"]), det_ids)
        if not rows:
            raise VLMReviewError("The selected detection crop could not be loaded for pattern saving.")
        raw_t_idx = arguments.get("target_class_index")
        t_idx: int | None = None
        t_name = None
        if raw_t_idx is not None:
            cand_t_idx = _parse_strict_int(raw_t_idx, "target_class_index")
            if cand_t_idx not in cmap.model_by_index:
                raise VLMReviewError(f"Target class index {cand_t_idx} is outside the 41-class taxonomy.")
            norm_mt_pat, excl_pat = _job_excluded_classes(job)
            cand_pat_entry = cmap.model_by_index[cand_t_idx]
            if str(cand_pat_entry["name"]) in excl_pat:
                raise VLMReviewError(f"Class '{cand_pat_entry['display_name']}' is not applicable to {norm_mt_pat} PV modules.")
            t_idx = cand_t_idx
            t_name = str(cand_pat_entry["name"])
        saved_pat = vlm_review_ledger.save_pattern(
            project_id=project_id,
            job_id=job_id,
            name=str(arguments.get("name") or "Operator Visual Pattern")[:100],
            description=str(arguments.get("description") or "Saved from VLM Review.")[:2000],
            target_class_index=t_idx,
            target_class_name=t_name,
            detections=rows,
        )
        if arguments.get("also_save_rag_rule", True):
            try:
                rag_title = f"Learned Visual Pattern: {saved_pat['name']}"
                rag_guidance = str(arguments.get("description") or "")
                if t_name:
                    rag_guidance = f"Target class '{t_name}': {rag_guidance}"
                HybridRAGStore(app_home).upsert_rule(
                    project_id,
                    title=rag_title[:140],
                    guidance=rag_guidance[:1200],
                    classes=[t_name] if t_name else [],
                    standard="VLM Memory",
                )
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback path at line 557", exc_info=True)
        return saved_pat

    if name in {"add_vlm_macro_detections", "add_vlm_micro_detections"}:
        import math as _math
        from .vlm_macro_scan import resolve_allowed_macro_classes

        job_id = str(arguments.get("job_id") or "").strip()
        asset_id = str(arguments.get("asset_id") or "").strip()
        raw_dets = arguments.get("detections")
        if not job_id or not isinstance(raw_dets, list) or not raw_dets:
            raise VLMReviewError("Macro detection approval requires job_id and a non-empty detections list.")
        job = _fast_job_meta(store, job_id)
        if not job or job.get("kind") != "inference" or job.get("status") != "completed" or not job.get("run_id"):
            raise VLMReviewError("Completed inference job not found.")
        norm_mt_m, _excl_m = _job_excluded_classes(job)
        is_micro = name == "add_vlm_micro_detections"
        if is_micro:
            from .vlm_micro_scan import resolve_allowed_micro_classes
            allowed_m = resolve_allowed_micro_classes(class_map=cmap, module_type=norm_mt_m)
        else:
            allowed_m = resolve_allowed_macro_classes(class_map=cmap, module_type=norm_mt_m)
        validated: list[dict[str, Any]] = []
        for item in raw_dets[:100]:
            if not isinstance(item, dict):
                continue
            cname = str(item.get("class_name") or "").strip().casefold()
            cinfo = allowed_m.get(cname)
            if cinfo is None:
                raise VLMReviewError(f"Macro class {cname!r} is not permitted for {norm_mt_m} modules.")
            poly = _validate_vlm_polygon_points(item.get("polygon"))
            try:
                conf_v = float(item.get("confidence", 0.70))
            except (TypeError, ValueError) as exc:
                raise VLMReviewError("Macro detection confidence must be numeric.") from exc
            if not _math.isfinite(conf_v) or not (0.0 <= conf_v <= 1.0):
                raise VLMReviewError("Macro detection confidence must be finite and within [0, 1].")
            validated.append({
                "id": item.get("id"),
                "model_index": cinfo["model_index"],
                "class_id": cinfo["class_id"],
                "class_name": cinfo["class_name"],
                "class_display_name": cinfo["class_display_name"],
                "confidence": conf_v,
                "proposal_score": float(item.get("proposal_score", 0.0) or 0.0),
                "macro_scan_mode": str(item.get("macro_scan_mode") or arguments.get("scan_mode") or "fast"),
                "macro_scan_status": str(item.get("macro_scan_status") or arguments.get("scan_status") or "completed"),
                "macro_scan_coverage_pct": float(item.get("macro_scan_coverage_pct", arguments.get("coverage_pct", 100.0)) or 100.0),
                "macro_scan_elapsed_ms": float(item.get("macro_scan_elapsed_ms", arguments.get("elapsed_ms", 0.0)) or 0.0),
                "polygon": poly,
                "rationale": str(item.get("rationale") or "Approved VLM Macro Scanner detection")[:500],
                "vlm_model": str(item.get("vlm_model") or ""),
                "review_status": str(item.get("review_status") or "needs_review"),
            })
        if not validated:
            raise VLMReviewError("No valid macro detections remained after validation.")
        recorded = store.record_vlm_macro_detections(
            source="vlm_micro_scanner" if is_micro else "vlm_macro_scanner",
            job_id=job_id,
            asset_id=asset_id,
            detections=validated,
            notes=str(arguments.get("notes") or ""),
        )
        for did in recorded.get("detection_ids") or []:
            try:
                assoc_cb(job_id, str(did))
            except Exception:
                logging.getLogger(__name__).debug("Module association refresh skipped for macro detection %s", did, exc_info=True)
        return recorded

    raise VLMReviewError(f"Unsupported VLM action: {name}")


def build_multiview_vlm_composite_jpeg(
    ortho_crop_bytes: bytes | None,
    raw_markers: list[dict[str, Any]] | None,
) -> bytes | None:
    """Stitch `[ORTHO | RAW #1 | RAW #2]` 20%-padded crops side-by-side so VLM compares multi-angle views vs glare."""
    from io import BytesIO
    from PIL import Image, ImageDraw

    panels: list[tuple[str, Image.Image]] = []
    if ortho_crop_bytes:
        try:
            with Image.open(BytesIO(ortho_crop_bytes)) as im_o:
                panels.append(("ORTHO CROP", im_o.convert("RGB")))
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 577", exc_info=True)

    for idx_m, m in enumerate(list(raw_markers or [])[:2], start=1):
        if not isinstance(m, dict):
            continue
        rp_str = str(m.get("image_path") or "").strip()
        if not rp_str:
            continue
        rp = Path(rp_str).expanduser()
        if not rp.is_file():
            continue
        poly_px = m.get("polygon_px")
        if not (isinstance(poly_px, list) and len(poly_px) >= 3):
            mk = m.get("marker_px")
            if isinstance(mk, (list, tuple)) and len(mk) == 2:
                mx, my = float(mk[0]), float(mk[1])
                poly_px = [[mx - 18.0, my - 18.0], [mx + 18.0, my - 18.0], [mx + 18.0, my + 18.0], [mx - 18.0, my + 18.0]]
        if not (isinstance(poly_px, list) and len(poly_px) >= 3):
            continue
        try:
            raw_jpg, _ = encode_crop_jpeg_bytes(rp, {"polygon": poly_px})
            with Image.open(BytesIO(raw_jpg)) as im_r:
                panels.append((f"RAW VIEW #{idx_m} ({rp.name[:18]})", im_r.convert("RGB")))
        except Exception:
            logging.getLogger(__name__).debug("Raw view crop omitted in VLM composite", exc_info=True)
            continue

    if len(panels) <= 1:
        return ortho_crop_bytes

    header_h = 24
    footer_h = 22
    target_h = 384
    gap = 8
    resized: list[tuple[str, Image.Image]] = []
    for title, pim in panels:
        w, h = pim.size
        scale = target_h / float(max(1, h))
        nw = max(32, int(round(w * scale)))
        resized.append((title, pim.resize((nw, target_h), Image.Resampling.LANCZOS)))

    total_w = max(500, sum(im.size[0] for _, im in resized) + gap * (len(resized) - 1))
    canvas = Image.new("RGB", (total_w, header_h + target_h + footer_h), (14, 18, 30))
    draw = ImageDraw.Draw(canvas)
    x_cur = 0
    for idx_p, (title, pim) in enumerate(resized):
        pw = pim.size[0]
        hdr_fill = (16, 48, 68) if idx_p == 0 else (38, 28, 64)
        hdr_text_col = (56, 239, 255) if idx_p == 0 else (216, 180, 254)
        draw.rectangle([x_cur, 0, x_cur + pw - 1, header_h - 1], fill=hdr_fill)
        draw.text((x_cur + 6, 5), title, fill=hdr_text_col)
        canvas.paste(pim, (x_cur, header_h))
        draw.rectangle([x_cur, header_h, x_cur + pw - 1, header_h + target_h - 1], outline=hdr_text_col, width=1)
        x_cur += pw + gap

    fy0 = header_h + target_h
    draw.rectangle([0, fy0, total_w - 1, fy0 + footer_h - 1], fill=(19, 25, 40))
    draw.text(
        (8, fy0 + 4),
        "VISUAL CUE: Hot in ALL views = True PV Fault | Hot in ONLY 1 angle & vanishes in others = Sun Glare (Reject)",
        fill=(251, 191, 36),
    )

    out = BytesIO()
    canvas.save(out, format="JPEG", quality=85, optimize=True)
    return out.getvalue()


def _iec_severity_cue_label(delta_t_c: Any) -> tuple[str, tuple[int, int, int]]:
    """Return beginner-readable IEC TS 62446-3 severity visual cue label and RGB badge color."""
    try:
        if delta_t_c is None or delta_t_c == "":
            return ("Delta-T: Uncalibrated (Visual Pattern Check)", (148, 163, 184))
        dt = float(delta_t_c)
        if not math.isfinite(dt):
            return ("Delta-T: Uncalibrated (Visual Pattern Check)", (148, 163, 184))
        if dt >= 40.0:
            return (f"Delta-T {dt:+.1f}C -> IEC Sev 3 (URGENT >40C)", (239, 68, 68))
        if dt >= 10.0:
            return (f"Delta-T {dt:+.1f}C -> IEC Sev 2 (Action 10-40C)", (245, 158, 11))
        return (f"Delta-T {dt:+.1f}C -> IEC Sev 1 (Monitor <10C)", (16, 185, 129))
    except (TypeError, ValueError):
        return ("Delta-T: Uncalibrated", (148, 163, 184))


def render_vlm_visual_cue_crop_jpeg(
    *,
    store: Any,
    job_id: str,
    detection_id: str,
    include_multiview: bool = True,
    hosted_data_root: Path | None = None,
) -> bytes:
    """Render an annotated visual-cue JPEG crop with OBB outline, corner L-brackets, reticle, and IEC ΔT HUD."""
    from io import BytesIO
    from PIL import Image, ImageDraw
    from .filesystem import reject_linked_path_components, resolve_within_root

    j_meta = _fast_job_meta(store, job_id)
    if not j_meta or not j_meta.get("run_id"):
        raise VLMReviewError("Inference job not found.")
    rows = _lookup_detections_by_ids(store, str(j_meta["run_id"]), [detection_id])
    if not rows:
        raise VLMReviewError(f"Detection {detection_id} not found in job {job_id}.")
    row = rows[0]
    ap_raw = str(row.get("asset_path") or "").strip()
    if not ap_raw:
        raise VLMReviewError("Detection source image path is unavailable.")
    ap = Path(ap_raw).expanduser()
    if hosted_data_root is not None:
        reject_linked_path_components(hosted_data_root, ap, label="VLM preview asset")
        ap = resolve_within_root(hosted_data_root, ap, label="VLM preview asset", must_exist=True)
    if not ap.is_file():
        raise VLMReviewError("Detection source image is not accessible on disk.")

    geom = dict_or_empty(row.get("geometry"))
    poly = geom.get("polygon") or row.get("polygon") or []
    if not isinstance(poly, list) or len(poly) < 3:
        raise VLMReviewError("Detection has no valid polygon geometry.")

    jpg_bytes, c_bounds = encode_crop_jpeg_bytes(ap, {"polygon": poly}, dynamic_resolution=False)
    with Image.open(BytesIO(jpg_bytes)) as base_im:
        im = base_im.convert("RGB")

    # Map asset polygon into the rendered crop image coordinates
    el, et, er, eb = c_bounds.effective_window
    ew = max(1.0, float(er - el))
    eh = max(1.0, float(eb - et))
    iw, ih = im.size
    if max(iw, ih) < 240:
        scale_up = min(3.0, 280.0 / float(max(1, max(iw, ih))))
        im = im.resize((max(64, int(round(iw * scale_up))), max(64, int(round(ih * scale_up)))), Image.Resampling.NEAREST)
        iw, ih = im.size

    pts_crop = [
        (
            max(1.0, min(float(iw - 2), ((float(pt[0]) - el) / ew) * iw)),
            max(1.0, min(float(ih - 2), ((float(pt[1]) - et) / eh) * ih)),
        )
        for pt in poly if isinstance(pt, (list, tuple)) and len(pt) >= 2
    ]
    draw = ImageDraw.Draw(im)
    if len(pts_crop) >= 3:
        # Draw target OBB outline + bright corner L-ticks + subtle center crosshair
        closed_pts = [*pts_crop, pts_crop[0]]
        draw.line(closed_pts, fill=(0, 240, 255), width=2)
        bx0 = min(p[0] for p in pts_crop)
        by0 = min(p[1] for p in pts_crop)
        bx1 = max(p[0] for p in pts_crop)
        by1 = max(p[1] for p in pts_crop)
        tick = max(5, int(round(min(iw, ih) * 0.05)))
        for cx_t, cy_t, dx_t, dy_t in ((bx0, by0, 1, 1), (bx1, by0, -1, 1), (bx1, by1, -1, -1), (bx0, by1, 1, -1)):
            draw.line([(cx_t, cy_t), (cx_t + dx_t * tick, cy_t)], fill=(250, 204, 21), width=2)
            draw.line([(cx_t, cy_t), (cx_t, cy_t + dy_t * tick)], fill=(250, 204, 21), width=2)
        mcx = sum(p[0] for p in pts_crop) / len(pts_crop)
        mcy = sum(p[1] for p in pts_crop) / len(pts_crop)
        draw.ellipse([mcx - 2, mcy - 2, mcx + 2, mcy + 2], fill=(250, 204, 21))

    cmap = load_class_map()
    c_idx = int(row.get("model_index", row.get("class_index", 0)) or 0)
    c_entry = cmap.model_by_index.get(c_idx, {})
    disp_cls = inference_display_name(c_entry) if c_entry else str(row.get("class_name") or f"Class {c_idx}")
    conf_pct = f"{round(float(row.get('confidence') or 0.0) * 100)}%"
    sev_txt, sev_rgb = _iec_severity_cue_label(row.get("delta_t_c"))

    hud_top_h = 24
    hud_bot_h = 22
    hud_w = max(iw, 300)
    framed = Image.new("RGB", (hud_w, ih + hud_top_h + hud_bot_h), (13, 18, 30))
    fdraw = ImageDraw.Draw(framed)
    fdraw.rectangle([0, 0, hud_w - 1, hud_top_h - 1], fill=(20, 30, 52))
    fdraw.text((6, 5), f"{disp_cls} ({conf_pct})", fill=(56, 239, 255))
    framed.paste(im, ((hud_w - iw) // 2, hud_top_h))
    by_bar = hud_top_h + ih
    fdraw.rectangle([0, by_bar, hud_w - 1, by_bar + hud_bot_h - 1], fill=(20, 26, 42))
    fdraw.ellipse([6, by_bar + 6, 14, by_bar + 14], fill=sev_rgb)
    fdraw.text((19, by_bar + 4), sev_txt[:46], fill=sev_rgb)

    out_b = BytesIO()
    framed.save(out_b, format="JPEG", quality=86, optimize=True)
    cue_single_jpg = out_b.getvalue()

    raw_markers = list_or_empty(row.get("raw_image_markers"))
    if include_multiview and raw_markers:
        mv = build_multiview_vlm_composite_jpeg(cue_single_jpg, raw_markers)
        if mv:
            return mv
    return cue_single_jpg


def _normalize_uploaded_vlm_images(
    app_home: Path,
    image_data_urls: list[str] | None,
    attachment_ids: list[str] | None,
) -> list[str]:
    """Validate and bound up to 4 uploaded/pasted images as safe <=1024px JPEG data URIs for VLM vision."""
    from io import BytesIO
    from PIL import Image

    normalized: list[str] = []

    def _pil_to_data_uri(im: Any) -> str:
        work = im.copy()
        if work.mode in {"I", "F"} or str(work.mode).startswith("I;16"):
            import numpy as np
            arr = np.asarray(work, dtype=np.float32)
            fin = arr[np.isfinite(arr)]
            if fin.size:
                lo, hi = float(np.percentile(fin, 2.0)), float(np.percentile(fin, 98.0))
                span = max(1e-3, hi - lo)
                u8 = np.clip((arr - lo) * (255.0 / span), 0, 255).astype(np.uint8)
            else:
                u8 = np.zeros(arr.shape[:2], dtype=np.uint8)
            work = Image.fromarray(u8, mode="L").convert("RGB")
        else:
            work = work.convert("RGB")
        dyn_res, max_px, _bb, _cm = _active_vlm_vision_prefs()
        work = resize_pil_dynamic_qwen_vl(work, dynamic_resolution=dyn_res, max_pixels=max_px)
        buf = BytesIO()
        work.save(buf, format="JPEG", quality=86, optimize=True)
        raw_jpg = buf.getvalue()
        if len(raw_jpg) > 1_800_000:
            buf = BytesIO()
            work.save(buf, format="JPEG", quality=72, optimize=True)
            raw_jpg = buf.getvalue()
        return "data:image/jpeg;base64," + base64.b64encode(raw_jpg).decode("ascii")

    for raw_uri in list(image_data_urls or [])[:4]:
        s = str(raw_uri or "").strip()
        if not s.startswith("data:image/") or ";base64," not in s:
            raise VLMReviewError("Uploaded VLM image must be a base64 data:image/* URI.")
        b64_part = s.split(";base64,", 1)[1]
        if len(b64_part) > 16 * 1024 * 1024:
            raise VLMReviewError("Uploaded VLM image exceeds the 12 MiB size limit.")
        try:
            raw_bytes = base64.b64decode(b64_part, validate=False)
            with Image.open(BytesIO(raw_bytes)) as im:
                normalized.append(_pil_to_data_uri(im))
        except Exception as exc:
            raise VLMReviewError(f"Could not decode uploaded VLM image: {exc}") from exc

    att_root = Path(app_home) / "cache" / "ai_attachments"
    for att_id in list(attachment_ids or [])[:4]:
        if len(normalized) >= 4:
            break
        clean_id = str(att_id or "").strip()
        if not re.fullmatch(r"[0-9a-f]{32}", clean_id):
            raise VLMReviewError("Invalid VLM image attachment ID.")
        meta_p = att_root / f"{clean_id}.json"
        if not is_regular_nonsymlink_file(meta_p):
            raise VLMReviewError(f"Uploaded VLM attachment not found: {clean_id}")
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        ext = str(meta.get("suffix") or "").casefold()
        img_p = att_root / f"{clean_id}{ext}"
        if not is_regular_nonsymlink_file(img_p):
            raise VLMReviewError(f"Uploaded VLM image file missing: {clean_id}")
        try:
            if ext in {".tif", ".tiff", ".btf"}:
                import numpy as np
                import tifffile
                arr = tifffile.imread(str(img_p))
                if arr.ndim == 3 and arr.shape[0] in (1, 3, 4) and arr.shape[2] not in (1, 3, 4):
                    arr = np.moveaxis(arr, 0, 2)
                if arr.ndim == 3 and arr.shape[2] >= 3 and arr.dtype == np.uint8:
                    with Image.fromarray(arr[:, :, :3], mode="RGB") as im_t:
                        normalized.append(_pil_to_data_uri(im_t))
                else:
                    ch0 = arr[:, :, 0] if arr.ndim == 3 else arr
                    with Image.fromarray(np.asarray(ch0, dtype=np.float32), mode="F") as im_f:
                        normalized.append(_pil_to_data_uri(im_f))
            else:
                with Image.open(img_p) as im_f:
                    normalized.append(_pil_to_data_uri(im_f))
        except Exception as exc:
            raise VLMReviewError(f"Could not read uploaded VLM image attachment: {exc}") from exc

    return normalized


def _handle_vlm_triage_queue_stage(
    *,
    store: Any,
    vlm_review_ledger: Any,
    app_home: Path,
    db_path: Path,
    cid: str,
    project_id: str,
    job_id: str | None,
    run_id: str | None,
    user_msg: str,
    module_type: str | None,
    providers: list[Any],
    pattern_review: bool = False,
    review_cursor: str | None = None,
) -> dict[str, Any]:
    """Triage unreviewed needs_review detections via VLM pattern analysis and stage batch actions."""
    if not job_id or not run_id:
        raise VLMReviewError("Open or run a completed detection job before triaging the review queue.")
    job_meta = _fast_job_meta(store, job_id)
    if not job_meta or str(job_meta.get("status") or "").casefold() not in {"completed", "succeeded", "success"}:
        raise VLMReviewError("Pattern review requires a completed detection job.")
    if pattern_review and not 1 <= len(user_msg) <= 1600:
        raise VLMReviewError("Enter a keep/reject pattern instruction of 1-1600 characters.")
    # Use keyset pagination over all non-excluded candidates in explicit pattern mode.
    page = store.list_detections_page(run_id, limit=16, cursor=review_cursor, review_status=None if pattern_review else "needs_review")
    candidates = [row for row in (page.get("items") or []) if str(row.get("review_status") or "").casefold() != "rejected"]
    next_cursor = page.get("next_cursor")
    display_user_msg = user_msg or f"Triage unreviewed (needs_review) detections in job {job_id[:10]}."
    append_vlm_conversation_message(db_path, cid, "user", display_user_msg)
    if not candidates:
        reply_txt = "No eligible detections on this page." if pattern_review else "There are 0 detections with status `needs_review` remaining in this run."
        append_vlm_conversation_message(db_path, cid, "assistant", reply_txt)
        return {
            "conversation_id": cid,
            "reply": reply_txt,
            "next_review_cursor": next_cursor,
            "provider": providers[0].name,
            "model": providers[0].model,
            "pending_actions": [],
            "tool_results": [],
        }
    saved_patterns = [] if pattern_review else vlm_review_ledger.list_patterns(project_id, limit=6)
    ref_mem = vlm_review_ledger.get_pattern_with_examples(project_id, saved_patterns[0]["pattern_id"]) if saved_patterns else None
    analysis = analyze_detection_patterns(
        job_id=job_id,
        detections=candidates[:16],
        instruction=("Apply the operator keep/reject rule to each crop independently: " + user_msg if pattern_review else "Verify whether each needs_review thermal crop is a genuine PV defect, a misclassified defect, or a false positive. " + user_msg[:1600]),
        class_taxonomy=canonical_class_entries(),
        provider=lambda msgs, max_tokens=2200, temperature=0.1: chat(
            msgs, tools=None, max_tokens=max_tokens, temperature=temperature, target="vlm_strict"
        ),
        pattern_memory=ref_mem,
        project_id=project_id,
        app_home=app_home,
        module_type=module_type,
    )
    pending_actions: list[dict[str, Any]] = []
    if not pattern_review and analysis.get("suggested_changes"):
        prop_id = vlm_review_ledger.create(
            conversation_id=cid, job_id=job_id, changes=analysis["suggested_changes"]
        )
        if prop_id:
            pending_actions.append(stage_vlm_pending_action(
                db_path,
                conversation_id=cid,
                tool="batch_reclassify_detections",
                summary=f"Apply {len(analysis['suggested_changes'])} VLM-verified class correction(s)",
                arguments={
                    "job_id": job_id,
                    "proposal_id": prop_id,
                    "changes": analysis["suggested_changes"],
                    "rationale": "VLM + IEC TS 62446-3 RAG queue triage",
                },
            ))
    review_decisions: list[dict[str, Any]] = []
    lines_out = [f"Analysed **{analysis['analysed_count']}** thermal crop(s). Proposals require approval:"]
    candidate_by_id = {str(row.get("id")): row for row in candidates}
    for f in (analysis.get("findings") or [])[:16]:
        did = str(f["detection_id"])
        expl = str(f.get("explanation") or "").strip()
        sug = f.get("suggested_class")
        decision = f.get("review_decision")
        if not f.get("uncertain") and decision == "reject":
            review_decisions.append({"detection_id": did, "status": "rejected", "exclude": True, "notes": f"[VLM] {expl}"[:240]})
            lines_out.append(f"- `{did}`: **Proposed exclusion** — {expl}")
        elif not f.get("uncertain") and decision == "keep":
            if not pattern_review:
                review_decisions.append({"detection_id": did, "status": "confirmed", "exclude": False, "notes": f"[VLM] {expl}"[:240]})
            cls_tag = f" → **{sug['display_name']}**" if sug else f" (**{f['current_class_name']}**)"
            lines_out.append(f"- `{did}`:{cls_tag} ({f['confidence']:.0%}) — {expl}")
        else:
            lines_out.append(f"- `{did}`: *Uncertain* — {expl}")
    if review_decisions:
        # Bind proposals to the reviewed snapshot; stale edits require a fresh review.
        for item in review_decisions:
            row = candidate_by_id[item["detection_id"]]
            item["expected_review_status"] = row.get("review_status")
            item["expected_class_index"] = row.get("model_index", row.get("class_index"))
            item["expected_excluded"] = bool(row.get("excluded"))
            item["expected_polygon"] = row.get("polygon")
        pending_actions.append(stage_vlm_pending_action(
            db_path,
            conversation_id=cid,
            tool="batch_review_detections",
            summary=f"Exclude {len(review_decisions)} detection(s) from output only (reversible; not false-positive training)" if pattern_review else f"Apply {len(review_decisions)} VLM confirm/reject audit decision(s)",
            arguments={"job_id": job_id, "decisions": review_decisions, "rationale": user_msg[:1000] if pattern_review else "VLM queue triage", "pattern_only": pattern_review},
        ))
    reply_full = "\n".join(lines_out)
    append_vlm_conversation_message(db_path, cid, "assistant", reply_full)
    return {
        "conversation_id": cid,
        "reply": reply_full,
        "next_review_cursor": next_cursor,
        "provider": providers[0].name,
        "model": providers[0].model,
        "pending_actions": pending_actions,
        "tool_results": [],
    }


def _stage_focused_vlm_chat_actions_stage(
    *,
    db_path: Path,
    cid: str,
    project_id: str,
    job_id: str | None,
    focused_row: dict[str, Any] | None,
    audit_json: dict[str, Any],
    prose_reply: str,
    user_msg: str,
    norm_mode: str,
    module_type: str | None,
    taught_class_entry: dict[str, Any] | None,
    cur_cls_idx: int,
    cur_disp_name: str,
    wants_reject: bool,
    wants_confirm_only: bool,
    is_teaching_assertion: bool,
    bbox2d_grounding: dict[str, Any] | None,
    wants_bbox_refine: bool,
    wants_save_memory: bool,
    cmap: Any,
    rag_store: Any,
) -> tuple[list[dict[str, Any]], str]:
    """Stage approval-gated VLM reclassify/review/bbox/memory actions for a focused chat turn."""
    pending_actions = []
    if job_id and focused_row is not None:
        det_id = str(focused_row["id"])
        vlm_suggested_entry = resolve_mentioned_class(str(audit_json.get("suggested_class") or ""), module_type=module_type or None)
        vlm_verdict = str(audit_json.get("verdict") or "").strip().casefold()
        pattern_desc = str(audit_json.get("pattern_summary") or prose_reply or user_msg).strip()[:500]

        effective_target_entry = taught_class_entry
        if effective_target_entry is None and norm_mode in {"fix_label", "audit_focused", "review", "chat"} and vlm_verdict == "reclassify":
            effective_target_entry = vlm_suggested_entry

        if effective_target_entry is not None and int(effective_target_entry["model_index"]) != cur_cls_idx:
            t_disp = inference_display_name(effective_target_entry)
            pending_actions.append(stage_vlm_pending_action(
                db_path,
                conversation_id=cid,
                tool="reclassify_detection",
                summary=f"Reclassify {det_id} from {cur_disp_name} → {t_disp} & confirm",
                arguments={
                    "job_id": job_id,
                    "detection_id": det_id,
                    "class_index": int(effective_target_entry["model_index"]),
                    "review_status": "confirmed",
                    "notes": f"[VLM] Reclassified to {t_disp}: {pattern_desc}"[:300],
                },
            ))
        elif wants_reject or (norm_mode in {"fix_label", "audit_focused", "review"} and vlm_verdict == "false_positive"):
            pending_actions.append(stage_vlm_pending_action(
                db_path,
                conversation_id=cid,
                tool="review_detection",
                summary=f"Reject & exclude false-positive detection {det_id}",
                arguments={
                    "job_id": job_id,
                    "detection_id": det_id,
                    "status": "rejected",
                    "exclude": True,
                    "notes": f"[VLM] Rejected false positive: {pattern_desc}"[:300],
                },
            ))
        elif wants_confirm_only or (is_teaching_assertion and effective_target_entry is not None and int(effective_target_entry["model_index"]) == cur_cls_idx):
            pending_actions.append(stage_vlm_pending_action(
                db_path,
                conversation_id=cid,
                tool="review_detection",
                summary=f"Confirm detection {det_id} ({cur_disp_name})",
                arguments={
                    "job_id": job_id,
                    "detection_id": det_id,
                    "status": "confirmed",
                    "exclude": False,
                    "notes": f"[VLM] Confirmed {cur_disp_name}"[:240],
                },
            ))

        if bbox2d_grounding is not None and wants_bbox_refine and str(audit_json.get("verdict") or "").casefold() != "false_positive":
            ref_entry = effective_target_entry or vlm_suggested_entry or cmap.model_by_index.get(cur_cls_idx, {})
            ref_c_idx = int(ref_entry.get("model_index", cur_cls_idx)) if ref_entry else cur_cls_idx
            ref_disp = inference_display_name(ref_entry) if ref_entry else cur_disp_name
            pending_actions.append(stage_vlm_pending_action(
                db_path, conversation_id=cid, tool="refine_detection_bbox",
                summary=f"Apply Qwen3-VL bbox_2d {bbox2d_grounding['bbox_2d']} → {det_id} ({ref_disp})",
                arguments={"job_id": job_id, "detection_id": det_id, "class_index": ref_c_idx, "polygon": bbox2d_grounding["polygon"], "bbox_2d": bbox2d_grounding["bbox_2d"], "review_status": "confirmed", "notes": f"[Qwen3-VL bbox_2d={bbox2d_grounding['bbox_2d']}] {pattern_desc}"[:300]},
            ))

        if wants_save_memory:
            mem_entry = taught_class_entry or vlm_suggested_entry or cmap.model_by_index.get(cur_cls_idx, {})
            mem_idx = int(mem_entry.get("model_index", cur_cls_idx)) if mem_entry else cur_cls_idx
            mem_disp = inference_display_name(mem_entry) if mem_entry else (cur_disp_name or "Visual Pattern")
            pat_name = f"{mem_disp} ({det_id[-9:]})"
            pending_actions.append(stage_vlm_pending_action(
                db_path,
                conversation_id=cid,
                tool="save_visual_pattern",
                summary=f"Save '{pat_name}' reference crop & rule to VLM Pattern Memory",
                arguments={
                    "job_id": job_id,
                    "detection_ids": [det_id],
                    "name": pat_name[:100],
                    "description": (f"Operator-verified {mem_disp}: {pattern_desc}")[:1000],
                    "target_class_index": mem_idx if 0 <= mem_idx <= 40 else None,
                    "also_save_rag_rule": True,
                },
            ))
    elif wants_save_memory and not focused_row:
        rag_rule = rag_store.upsert_rule(
            project_id,
            title=(f"Operator VLM Memory: {taught_class_entry['display_name']}" if taught_class_entry else "Operator VLM Site Rule")[:120],
            guidance=user_msg[:1000],
            classes=[str(taught_class_entry["name"])] if taught_class_entry else [],
            standard="VLM Memory",
        )
        prose_reply = (prose_reply + f"\n\nSaved rule **{rag_rule['title']}** to VLM RAG memory (`vlm_rag/custom_site_rules.json`). Select a detection box on the map if you also want to save its 20%-padded reference crop.").strip()
    return pending_actions, prose_reply


def handle_standalone_vlm_chat(
    *,
    store: Any,
    app_home: Path,
    vlm_review_ledger: VLMReviewLedger,
    conversation_id: str | None,
    message: str,
    job_id: str | None = None,
    focused_detection_id: str | None = None,
    mode: str = "chat",
    image_data_urls: list[str] | None = None,
    attachment_ids: list[str] | None = None,
    review_cursor: str | None = None,
) -> dict[str, Any]:
    """Process a VLM Review turn directly with multimodal vision crops and zero Co-Pilot coupling."""
    db_path = vlm_review_ledger.path
    cid = _canon_uuid(conversation_id)
    user_msg = str(message or "").strip()

    if user_msg.casefold() in {"/clear", "clear", "/reset"}:
        clear_vlm_conversation(db_path, cid)
        return {
            "conversation_id": cid,
            "cleared": True,
            "reply": "Cleared VLM Review conversation history.",
            "provider": "system",
            "model": None,
            "pending_actions": [],
            "tool_results": [],
        }

    uploaded_vlm_uris = _normalize_uploaded_vlm_images(app_home, image_data_urls, attachment_ids)
    if not user_msg and uploaded_vlm_uris:
        user_msg = "Inspect the uploaded solar PV thermal image(s), identify any visible module/string/tracker/hotspot anomaly or glare artifact, and recommend the canonical SolarPV defect class."
    if not user_msg and mode == "chat":
        raise VLMReviewError("Enter an audit instruction, upload an image, or select a detection to inspect.")

    providers = configured_vlm_only_providers()
    if not providers:
        raise AIProviderError(
            "VLM Review is separate from AI Co-Pilot and has no VLM model configured yet. "
            "Open Settings → Vision-Language Model (VLM), set Provider (e.g. 'local' for Ollama or 'openai'/'gemini'/'anthropic') "
            "and Model (e.g. 'qwen2.5vl:7b'), then click Test."
        )

    project = store.ensure_default_project()
    project_id = str(project.get("id") or "default")
    job = (_fast_job_meta(store, job_id)) if job_id else None
    run_id = str(job["run_id"]) if (job and job.get("run_id")) else ""
    if job and job.get("project_id"):
        project_id = str(job["project_id"])
    module_type = str(
        ((job or {}).get("request") or {}).get("module_type")
        or ((job or {}).get("result") or {}).get("module_type")
        or ""
    )

    cmap = load_class_map()
    rag_store = HybridRAGStore(app_home)

    norm_mode = str(mode or "chat").strip().casefold()
    if norm_mode in {"triage_queue", "pattern_review"}:
        return _handle_vlm_triage_queue_stage(
            store=store,
            vlm_review_ledger=vlm_review_ledger,
            app_home=app_home,
            db_path=db_path,
            cid=cid,
            project_id=project_id,
            job_id=job_id,
            run_id=run_id,
            user_msg=user_msg,
            module_type=module_type,
            providers=providers,
            pattern_review=norm_mode == "pattern_review",
            review_cursor=review_cursor,
        )

    focused_row: dict[str, Any] | None = None
    if run_id and focused_detection_id:
        found = _lookup_detections_by_ids(store, run_id, [str(focused_detection_id)])
        focused_row = found[0] if found else None

    if norm_mode == "audit_focused" and not user_msg:
        user_msg = f"Audit focused detection {focused_detection_id or ''}: inspect its 20%-padded thermal crop, describe the thermal anomaly pattern, and verify whether its current class is accurate or misclassified."
    elif norm_mode == "fix_label" and not user_msg:
        user_msg = f"Inspect focused detection {focused_detection_id or ''} and suggest the exact corrected defect class if misclassified, or flag if false positive."
    elif norm_mode == "refine_bbox" and not user_msg:
        user_msg = f"Localize the exact solar PV defect boundary inside focused crop {focused_detection_id or ''} and return tight Qwen3-VL bbox_2d [x1, y1, x2, y2] coordinates scaled 0-1000."

    append_vlm_conversation_message(db_path, cid, "user", user_msg)

    low_msg = user_msg.casefold()
    wants_save_memory = any(
        phrase in low_msg
        for phrase in (
            "save it to your memory", "save to your memory", "save to memory",
            "save in memory", "remember this", "save pattern", "save this pattern",
            "learn this", "store in memory",
        )
    )
    is_teaching_assertion = bool(
        re.search(r"\b(this is|it is|reclassify(?: it)? (?:to|as)|change(?: class| label)? to|label(?: it)? as|mark(?: it)? as|class is)\b", low_msg)
    )
    wants_reject = bool(
        re.search(r"\b(reject|false positive|not a defect|exclude this|glare artifact)\b", low_msg)
    ) and not is_teaching_assertion
    wants_confirm_only = bool(
        re.search(r"\b(confirm this|confirm detection|looks accurate confirm)\b", low_msg)
    ) and not is_teaching_assertion

    taught_class_entry = resolve_mentioned_class(user_msg, module_type=module_type or None) if (is_teaching_assertion or wants_save_memory) else None

    dyn_res_pref, max_px_pref, enable_bbox2d_pref, _cmp_pref = _active_vlm_vision_prefs()
    active_patch_mult = resolve_qwen_patch_multiple(providers[0].model if providers else None)
    crop_data_uri: str | None = None
    focused_crop_bounds = None
    focused_poly_ref: list[list[float]] | None = None
    is_multiview_composite = False
    crop_meta_line = "No single detection is currently focused on the canvas."
    cur_cls_idx = -1
    cur_cls_name = ""
    cur_disp_name = ""
    if focused_row is not None:
        cur_cls_idx = int(focused_row.get("model_index", focused_row.get("class_index", 0)))
        c_entry = cmap.model_by_index.get(cur_cls_idx, {})
        cur_cls_name = str(c_entry.get("name") or focused_row.get("class_name") or f"class_{cur_cls_idx}")
        cur_disp_name = inference_display_name(c_entry) if c_entry else cur_cls_name
        geom = dict_or_empty(focused_row.get("geometry"))
        poly = geom.get("polygon") or focused_row.get("polygon") or []
        ap = str(focused_row.get("asset_path") or "").strip()
        raw_markers_focus = list_or_empty(focused_row.get("raw_image_markers"))
        if ap and Path(ap).is_file() and len(poly) >= 3:
            focused_poly_ref = [[float(p[0]), float(p[1])] for p in poly if isinstance(p, (list, tuple)) and len(p) >= 2]
            try:
                jpg_bytes, focused_crop_bounds = encode_crop_jpeg_bytes(
                    Path(ap),
                    {"polygon": poly},
                    dynamic_resolution=dyn_res_pref,
                    max_pixels=max_px_pref,
                    patch_multiple=active_patch_mult,
                )
                if norm_mode == "refine_bbox":
                    merged_jpg = jpg_bytes
                    is_multiview_composite = False
                else:
                    mv_jpg = build_multiview_vlm_composite_jpeg(jpg_bytes, raw_markers_focus)
                    is_multiview_composite = bool(mv_jpg is not None and mv_jpg is not jpg_bytes)
                    merged_jpg = mv_jpg or jpg_bytes
                crop_data_uri = "data:image/jpeg;base64," + base64.b64encode(merged_jpg).decode("ascii")
            except Exception:
                logging.getLogger(__name__).debug("Focused VLM crop encoding skipped", exc_info=True)
                crop_data_uri = None
        dt_v = focused_row.get("delta_t_c")
        tmax_v = focused_row.get("t_max_c")
        tmin_v = focused_row.get("t_min_c")
        conf_v = focused_row.get("confidence")
        t_bits = [
            f"id={focused_row.get('id')}",
            f"current_class={cur_cls_name} ({cur_disp_name})",
            f"review_status={focused_row.get('review_status') or 'needs_review'}",
        ]
        if conf_v is not None:
            t_bits.append(f"yolo_conf={float(conf_v):.3f}")
        if tmax_v is not None:
            t_bits.append(f"T_max={float(tmax_v):.1f}°C")
        if tmin_v is not None:
            t_bits.append(f"T_min={float(tmin_v):.1f}°C")
        if dt_v is not None:
            t_bits.append(f"Delta_T={float(dt_v):+.1f}°C")
        if module_type:
            t_bits.append(f"site_module_technology={module_type}")
        crop_meta_line = "Focused detection telemetry: " + ", ".join(t_bits) + "."

    rag_rules = rag_store.retrieve_context(
        project_id=project_id,
        query=user_msg,
        class_names=[s for s in (cur_cls_name, (taught_class_entry or {}).get("name", "")) if s],
        delta_t_values=[focused_row["delta_t_c"]] if (focused_row and focused_row.get("delta_t_c") is not None) else (),
        module_type=module_type,
        top_k=4,
    )
    rag_text = (
        "Relevant IEC TS 62446-3 & Site RAG rules:\n"
        + "\n".join(f"- [{r.get('standard', 'IEC')}] {r.get('title', '')}: {r.get('guidance', '')}" for r in rag_rules)
    ) if rag_rules else ""
    saved_patterns = vlm_review_ledger.list_patterns(project_id, limit=8)
    mem_lines = [
        f"- {p['name']} (target_class={p.get('target_class_name') or 'advisory'}, {p.get('example_count', 1)} crop(s)): {p.get('description', '')}"
        for p in saved_patterns
    ]
    mem_block = ("Saved project visual pattern memories:\n" + "\n".join(mem_lines)) if mem_lines else "Saved project visual pattern memories: none yet."

    allowed_class_names = [f"{int(c['model_index'])}:{c['name']} ({c['display_name']})" for c in sorted(canonical_class_entries(), key=lambda x: int(x["model_index"]))]
    bbox_schema_hint = (
        '{"verdict": "accurate"|"reclassify"|"false_positive"|"uncertain", "suggested_class": "<canonical_class_name_or_empty>", "bbox_2d": [x1, y1, x2, y2]|null, "pattern_summary": "<1-sentence reusable visual description>", "confidence": 0.0-1.0} (where bbox_2d is tight [x1, y1, x2, y2] integer coordinates scaled 0-1000 around the defect in the crop, or null if false_positive).'
        if enable_bbox2d_pref
        else '{"verdict": "accurate"|"reclassify"|"false_positive"|"uncertain", "suggested_class": "<canonical_class_name_or_empty>", "pattern_summary": "<1-sentence reusable visual description>", "confidence": 0.0-1.0}.'
    )
    system_prompt = (
        "You are the dedicated SolarPV Stage-2 Vision-Language Model (VLM) Detection Auditor (separate from AI Co-Pilot). "
        "You visually inspect 20%-padded solar PV thermal/RGB crops alongside calibrated °C Delta-T telemetry, saved site visual patterns, and IEC TS 62446-3 / Site SOP rules.\n"
        "Give a concise, grounded visual assessment of the anomaly pattern (uniform table/tracker heating, string heating, single-module heating, localized hotspot/cell crack, or sun-glare reflection). "
        f"At the end of your reply, include a short fenced ```json block with keys: {bbox_schema_hint}\n"
        f"Canonical classes: {', '.join(allowed_class_names[:41])}."
    )

    prior_turns = get_vlm_conversation_messages(db_path, cid, limit=10)
    history_msgs = [{"role": m["role"], "content": m["content"]} for m in prior_turns[:-1][-8:]]

    user_context_text = (
        f"{crop_meta_line}\n{mem_block}\n{rag_text}\n\n"
        f"Operator message: {user_msg}"
    )
    all_vision_uris: list[str] = []
    if crop_data_uri:
        all_vision_uris.append(crop_data_uri)
    all_vision_uris.extend(uploaded_vlm_uris)
    if uploaded_vlm_uris:
        user_context_text += f"\n({len(uploaded_vlm_uris)} operator-uploaded thermal/inspection image(s) attached.)"
    if all_vision_uris:
        final_user_content: Any = [
            {"type": "text", "text": user_context_text},
            *[{"type": "image_url", "image_url": {"url": u}} for u in all_vision_uris],
        ]
    else:
        final_user_content = user_context_text

    llm_res = chat(
        [{"role": "system", "content": system_prompt}, *history_msgs, {"role": "user", "content": final_user_content}],
        tools=None,
        max_tokens=900,
        temperature=0.1,
        target="vlm_strict",
    )
    prose_reply, audit_json = _parse_optional_vlm_json_block(str(llm_res.get("content") or ""))
    parsed_bbox2d = parse_qwen_bbox_2d(audit_json.get("bbox_2d")) if isinstance(audit_json, dict) else None
    bbox2d_grounding = None
    if parsed_bbox2d is not None:
        audit_json["bbox_2d"] = parsed_bbox2d
        audit_json["bbox_2d_coordinate_space"] = "multiview_3panel_composite" if is_multiview_composite else "single_crop_0_1000"
        if focused_crop_bounds is not None and not is_multiview_composite:
            try:
                bbox2d_grounding = qwen_bbox_2d_to_asset_geometry(
                    parsed_bbox2d,
                    focused_crop_bounds,
                    dynamic_resolution=dyn_res_pref,
                    max_pixels=max_px_pref,
                    patch_multiple=active_patch_mult,
                    reference_polygon=focused_poly_ref,
                )
                audit_json["asset_polygon"] = bbox2d_grounding["polygon"]
            except Exception:
                logging.getLogger(__name__).debug("VLM bbox_2d grounding fallback", exc_info=True)
                bbox2d_grounding = None
    wants_bbox_refine = norm_mode == "refine_bbox" or any(tok in low_msg for tok in ("bbox_2d", "tighten box", "refine box", "localize", "bounding box"))
    pending_actions, prose_reply = _stage_focused_vlm_chat_actions_stage(
        db_path=db_path,
        cid=cid,
        project_id=project_id,
        job_id=job_id,
        focused_row=focused_row,
        audit_json=audit_json,
        prose_reply=prose_reply,
        user_msg=user_msg,
        norm_mode=norm_mode,
        module_type=module_type,
        taught_class_entry=taught_class_entry,
        cur_cls_idx=cur_cls_idx,
        cur_disp_name=cur_disp_name,
        wants_reject=wants_reject,
        wants_confirm_only=wants_confirm_only,
        is_teaching_assertion=is_teaching_assertion,
        bbox2d_grounding=bbox2d_grounding,
        wants_bbox_refine=wants_bbox_refine,
        wants_save_memory=wants_save_memory,
        cmap=cmap,
        rag_store=rag_store,
    )

    if not prose_reply:
        prose_reply = "Inspected the focused thermal crop. Review any staged action card(s) below."

    append_vlm_conversation_message(db_path, cid, "assistant", prose_reply)
    return {
        "conversation_id": cid,
        "reply": prose_reply,
        "audit": audit_json,
        "provider": llm_res.get("provider"),
        "model": llm_res.get("model"),
        "fallback_used": bool(llm_res.get("fallback")),
        "latency_ms": llm_res.get("latency_ms"),
        "usage": llm_res.get("usage") or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "pending_actions": pending_actions,
        "tool_results": [],
    }



def compare_vlm_models_on_target(
    *,
    store: Any,
    app_home: Path,
    model_a: str | None = None,
    model_b: str | None = None,
    job_id: str | None = None,
    focused_detection_id: str | None = None,
    sample_limit: int = 4,
    instruction: str = "",
) -> dict[str, Any]:
    """Run an A/B side-by-side benchmark (model-first order to prevent Ollama VRAM thrashing)."""
    import time as _time

    providers = configured_vlm_only_providers()
    if not providers:
        raise AIProviderError("Configure your VLM endpoint in Settings → Vision-Language Model (VLM) first.")
    dyn_res, max_px, _bb, saved_cmp = _active_vlm_vision_prefs()
    eff_a = str(model_a or providers[0].model or "qwen3-vl:8b-instruct").strip()
    eff_b = str(model_b or saved_cmp or ("qwen3-vl:32b-instruct" if "8b" in eff_a.casefold() else "qwen3-vl:8b-instruct")).strip()
    if eff_a == eff_b:
        raise VLMReviewError(f"Select two distinct VLM model tags to compare (both are {eff_a!r}).")

    cmap = load_class_map()
    targets: list[dict[str, Any]] = []
    module_type = "crystalline_silicon"
    if job_id:
        job = _fast_job_meta(store, job_id)
        if job and job.get("run_id"):
            module_type = str(((job.get("request") or {}).get("module_type")) or ((job.get("result") or {}).get("module_type")) or "crystalline_silicon")
            run_id = str(job["run_id"])
            if focused_detection_id:
                targets = _lookup_detections_by_ids(store, run_id, [str(focused_detection_id)])
            if not targets:
                all_rows = store.list_detections(run_id, limit=max(1, min(16, int(sample_limit) * 3)), include_retired=False, include_excluded=True)
                targets = [r for r in all_rows if r.get("asset_path") and Path(str(r["asset_path"])).is_file()][:max(1, min(8, int(sample_limit)))]
    if not targets:
        proj = store.ensure_default_project() or {}
        pid = str(proj.get("id") or "default")
        recent_jobs = store.list_jobs(pid, limit=15) if hasattr(store, "list_jobs") else store.list_project_records(pid, "jobs")[:15]
        for jm in recent_jobs:
            if isinstance(jm, dict) and jm.get("kind") == "inference" and jm.get("status") == "completed" and jm.get("run_id"):
                module_type = str(((jm.get("request") or {}).get("module_type")) or "crystalline_silicon")
                cand_rows = store.list_detections(str(jm["run_id"]), limit=16, include_retired=False, include_excluded=True)
                targets = [r for r in cand_rows if r.get("asset_path") and Path(str(r["asset_path"])).is_file()][:max(1, min(8, int(sample_limit)))]
                if targets:
                    job_id = str(jm["id"])
                    break
    if not targets:
        raise VLMReviewError("Open or run at least one detection job with accessible source imagery to compare VLM models.")

    allowed_names = [f"{int(c['model_index'])}:{c['name']}" for c in sorted(canonical_class_entries(), key=lambda x: int(x["model_index"]))]
    sys_prompt = (
        "You are a solar PV thermography & EL VLM auditor. Inspect the 20%-padded crop and return concise reasoning followed by a fenced ```json block: "
        '{"verdict":"accurate"|"reclassify"|"false_positive"|"uncertain","suggested_class":"<canonical_class_name>","bbox_2d":[x1,y1,x2,y2]|null,"confidence":0.0-1.0,"pattern_summary":"<1 sentence>"}. '
        f"Canonical 41 classes: {', '.join(allowed_names)}."
    )

    # Pre-encode all crops once before invoking models
    prepared_crops: list[dict[str, Any]] = []
    for row in targets:
        did = str(row.get("id") or "")
        c_idx = int(row.get("model_index", row.get("class_index", 0)))
        c_entry = cmap.model_by_index.get(c_idx, {})
        cur_name = str(c_entry.get("name") or f"class_{c_idx}")
        geom = dict_or_empty(row.get("geometry"))
        poly = geom.get("polygon") or row.get("polygon") or []
        if len(poly) < 3:
            continue
        jpg_bytes, _c_bounds = encode_crop_jpeg_bytes(Path(str(row["asset_path"])), {"polygon": poly}, dynamic_resolution=dyn_res, max_pixels=max_px)
        data_uri = "data:image/jpeg;base64," + base64.b64encode(jpg_bytes).decode("ascii")
        dt_s = f", Delta_T={float(row['delta_t_c']):+.1f}C" if row.get("delta_t_c") is not None else ""
        u_prompt = f"Detection {did}: current YOLO class='{cur_name}', module_type='{module_type}'{dt_s}. " + (instruction.strip() or "Audit this crop against the 41-class taxonomy and output tight bbox_2d [0-1000].")
        human_st = str(row.get("review_status") or "needs_review")
        is_human_fp = bool(row.get("excluded")) or human_st == "rejected"
        is_human_tp = (not is_human_fp) and human_st == "confirmed"
        prepared_crops.append({
            "did": did, "cur_name": cur_name, "data_uri": data_uri, "u_prompt": u_prompt,
            "human_st": human_st, "is_human_fp": is_human_fp, "is_human_tp": is_human_tp,
            "results": {},
        })

    totals: dict[str, dict[str, Any]] = {
        eff_a: {"latency_ms_sum": 0, "calls": 0, "errors": 0, "human_agreements": 0, "human_labeled": 0, "bbox_emitted": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        eff_b: {"latency_ms_sum": 0, "calls": 0, "errors": 0, "human_agreements": 0, "human_labeled": 0, "bbox_emitted": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }

    # Model-first outer loop: evaluate ALL crops on Model A, then ALL crops on Model B (at most 1 VRAM swap!)
    for m_tag in (eff_a, eff_b):
        for item in prepared_crops:
            t_start = _time.monotonic()
            try:
                res = chat(
                    [{"role": "system", "content": sys_prompt}, {"role": "user", "content": [{"type": "text", "text": item["u_prompt"]}, {"type": "image_url", "image_url": {"url": item["data_uri"]}}]}],
                    tools=None, max_tokens=700, temperature=0.1, target="vlm_strict", model_override=m_tag,
                )
                lat_ms = int((_time.monotonic() - t_start) * 1000)
                prose, aj = _parse_optional_vlm_json_block(str(res.get("content") or ""))
                bb = parse_qwen_bbox_2d(aj.get("bbox_2d"))
                verdict = str(aj.get("verdict") or "uncertain").strip().casefold()
                sug_cls = str(aj.get("suggested_class") or item["cur_name"]).strip()
                resolved_sug = resolve_mentioned_class(sug_cls, module_type=module_type)
                canon_sug = str(resolved_sug["name"]) if resolved_sug else (item["cur_name"] if verdict == "accurate" else sug_cls)
                u_doc = dict_or_empty(res.get("usage"))
                p_tok = int(u_doc.get("prompt_tokens") or 0)
                c_tok = int(u_doc.get("completion_tokens") or 0)
                t_tok = int(u_doc.get("total_tokens") or (p_tok + c_tok))
                totals[m_tag]["latency_ms_sum"] += lat_ms
                totals[m_tag]["calls"] += 1
                totals[m_tag]["prompt_tokens"] += p_tok
                totals[m_tag]["completion_tokens"] += c_tok
                totals[m_tag]["total_tokens"] += t_tok
                if bb is not None:
                    totals[m_tag]["bbox_emitted"] += 1
                if item["is_human_fp"] or item["is_human_tp"]:
                    totals[m_tag]["human_labeled"] += 1
                    if (item["is_human_fp"] and verdict == "false_positive") or (item["is_human_tp"] and verdict in {"accurate", "reclassify"} and canon_sug == item["cur_name"]):
                        totals[m_tag]["human_agreements"] += 1
                item["results"][m_tag] = {
                    "ok": True, "latency_ms": lat_ms, "verdict": verdict, "suggested_class": canon_sug,
                    "confidence": aj.get("confidence"), "bbox_2d": bb,
                    "usage": {"prompt_tokens": p_tok, "completion_tokens": c_tok, "total_tokens": t_tok},
                    "summary": str(aj.get("pattern_summary") or prose)[:260],
                }
            except Exception as exc:
                lat_ms = int((_time.monotonic() - t_start) * 1000)
                totals[m_tag]["errors"] += 1
                item["results"][m_tag] = {"ok": False, "latency_ms": lat_ms, "error": str(exc)[:240]}

    comparisons: list[dict[str, Any]] = []
    agree_count = 0
    for item in prepared_crops:
        ma = item["results"].get(eff_a, {})
        mb = item["results"].get(eff_b, {})
        models_agree = bool(ma.get("ok") and mb.get("ok") and ma.get("verdict") == mb.get("verdict") and ma.get("suggested_class") == mb.get("suggested_class"))
        if models_agree:
            agree_count += 1
        comparisons.append({
            "detection_id": item["did"],
            "current_class": item["cur_name"],
            "human_review_status": "rejected_fp" if item["is_human_fp"] else item["human_st"],
            "models_agree": models_agree,
            "model_a": ma,
            "model_b": mb,
        })

    def _sum_m(tag: str) -> dict[str, Any]:
        t = totals[tag]
        calls = max(1, int(t["calls"]))
        hl = int(t["human_labeled"])
        return {
            "model": tag, "completed_crops": int(t["calls"]), "errors": int(t["errors"]),
            "avg_latency_ms": round(t["latency_ms_sum"] / calls) if t["calls"] else None,
            "prompt_tokens": int(t["prompt_tokens"]),
            "completion_tokens": int(t["completion_tokens"]),
            "total_tokens": int(t["total_tokens"]),
            "avg_tokens_per_crop": round(t["total_tokens"] / calls, 1) if t["calls"] else 0.0,
            "bbox_2d_emission_rate": round(t["bbox_emitted"] / calls, 3) if t["calls"] else 0.0,
            "human_qa_agreement": (f"{t['human_agreements']}/{hl} ({round(100.0 * t['human_agreements'] / hl, 1)}%)" if hl > 0 else "Unreviewed sample"),
        }

    return {
        "job_id": job_id,
        "execution_order": "model_first_no_vram_thrash",
        "model_a": _sum_m(eff_a),
        "model_b": _sum_m(eff_b),
        "crop_count": len(comparisons),
        "inter_model_agreement_count": agree_count,
        "comparisons": comparisons,
    }
