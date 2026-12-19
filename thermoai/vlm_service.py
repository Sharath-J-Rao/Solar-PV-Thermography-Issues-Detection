"""Standalone Vision-Language Model (VLM) Detection Auditor, Pattern Memory & RAG Service.

Completely independent from AI Co-Pilot:
- Uses dedicated VLM provider settings (`target="vlm_strict"`) with zero Co-Pilot tool-schema coupling.
- Persists VLM conversations and approval-bound VLM actions in `vlm_review_proposals.sqlite3`.
- Sends 20%-padded thermal crops + calibrated °C telemetry + saved project reference patterns + IEC/Site RAG rules
  directly to multimodal vision models (including local Ollama `qwen2.5vl:7b`) without requiring OpenAI function calling.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import json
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
from .vlm_review import VLMReviewError, VLMReviewLedger, analyze_detection_patterns, encode_crop_jpeg_bytes


def _ensure_vlm_tables(db_path: Path) -> None:
    if is_link_or_reparse_point(db_path):
        raise VLMReviewError("VLM database path cannot be a symbolic link.")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists() and not is_regular_nonsymlink_file(db_path):
        raise VLMReviewError("VLM database must be a regular file.")
    conn = sqlite3.connect(db_path, timeout=10.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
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
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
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
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    clean_role = str(role or "").strip().lower()
    clean_text = str(content or "").strip()
    if clean_role not in {"user", "assistant"} or not clean_text:
        return
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = sqlite3.connect(db_path, timeout=10.0)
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
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    conn = sqlite3.connect(db_path, timeout=10.0)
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
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    token = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=max(120, int(ttl_seconds)))
    conn = sqlite3.connect(db_path, timeout=10.0)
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
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    clean_tok = str(token or "").strip()
    if not re.fullmatch(r"[0-9a-f]{32}", clean_tok):
        return None
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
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


def decline_vlm_pending_action(db_path: Path, *, token: str, conversation_id: str) -> bool:
    _ensure_vlm_tables(db_path)
    cid = _canon_uuid(conversation_id)
    clean_tok = str(token or "").strip()
    conn = sqlite3.connect(db_path, timeout=10.0)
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


def _parse_optional_vlm_json_block(raw_text: str) -> tuple[str, dict[str, Any]]:
    """Extract optional trailing ```json ... ``` audit block while keeping clean readable prose."""
    text = str(raw_text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        try:
            obj = json.loads(fenced.group(1))
            clean_prose = (text[:fenced.start()] + text[fenced.end():]).strip()
            if isinstance(obj, dict):
                return clean_prose or str(obj.get("analysis") or obj.get("explanation") or text), obj
        except Exception:
            pass
    if text.startswith("{") and text.endswith("}"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                prose = str(obj.get("analysis") or obj.get("reply") or obj.get("explanation") or "").strip()
                return prose or text, obj
        except Exception:
            pass
    return text, {}


def _lookup_detections_by_ids(store: Any, run_id: str, det_ids: list[str]) -> list[dict[str, Any]]:
    if hasattr(store, "list_detections_by_ids"):
        return list(store.list_detections_by_ids(run_id, det_ids))
    want = set(det_ids)
    return [r for r in store.list_detections(run_id, limit=5000, include_excluded=True) if str(r.get("id")) in want]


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
    cmap = load_class_map()
    assoc_cb = refresh_detection_module_association or (lambda *_: None)

    if name == "reclassify_detection":
        from .routes.detection_actions import edit_detection_action

        job_id = str(arguments.get("job_id") or "")
        detection_id = str(arguments.get("detection_id") or "")
        class_index = int(arguments.get("class_index", 0))
        class_item = cmap.model_by_index.get(class_index)
        if not class_item:
            raise VLMReviewError(f"Class index {class_index} is outside the 41-class taxonomy.")
        job = store.get_job(job_id) or store.get_job_summary(job_id)
        if not job or not job.get("run_id"):
            raise VLMReviewError("Inference job not found.")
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
        job_id = str(arguments.get("job_id") or "")
        detection_id = str(arguments.get("detection_id") or "")
        status = str(arguments.get("status") or "confirmed")
        notes = str(arguments.get("notes") or "").strip()[:1000]
        exclude = bool(arguments.get("exclude", False))
        res = store.review_detection(detection_id, {"status": status, "notes": notes})
        if exclude:
            store.set_detection_excluded(detection_id, True)
        if exclude or status == "rejected":
            try:
                from .annotation import remove_confirmed_positive_feedback_for_detection
                j_meta = store.get_job_summary(job_id) or {}
                if j_meta.get("project_id"):
                    remove_confirmed_positive_feedback_for_detection(
                        app_home / "reviewed_confirmed_positives" / str(j_meta["project_id"]),
                        job_id=job_id,
                        detection_id=detection_id,
                    )
            except Exception:
                pass
        return {**res, "job_id": job_id, "status": status, "excluded": exclude}

    if name == "batch_review_detections":
        job_id = str(arguments.get("job_id") or "")
        decisions = arguments.get("decisions") or []
        confirmed = rejected = excluded = updated = 0
        for item in decisions:
            did = str(item.get("detection_id") or "")
            st = str(item.get("status") or "needs_review")
            nt = str(item.get("notes") or "").strip()
            ex = bool(item.get("exclude", False))
            if not did:
                continue
            store.review_detection(did, {"status": st, "notes": nt[:1000]})
            if ex:
                store.set_detection_excluded(did, True)
                excluded += 1
            if ex or st == "rejected":
                try:
                    from .annotation import remove_confirmed_positive_feedback_for_detection
                    j_meta = store.get_job_summary(job_id) or {}
                    if j_meta.get("project_id"):
                        remove_confirmed_positive_feedback_for_detection(
                            app_home / "reviewed_confirmed_positives" / str(j_meta["project_id"]),
                            job_id=job_id,
                            detection_id=did,
                        )
                except Exception:
                    pass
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
        job_id = str(arguments.get("job_id") or "")
        proposal_id = str(arguments.get("proposal_id") or "")
        changes = list(arguments.get("changes") or [])
        rationale = str(arguments.get("rationale") or "VLM batch reclassification")
        vlm_review_ledger.consume(conversation_id=conversation_id, job_id=job_id, proposal_id=proposal_id, changes=changes)
        try:
            enriched = []
            for ch in changes:
                ci = int(ch["class_index"])
                entry = cmap.model_by_index[ci]
                enriched.append({
                    "detection_id": str(ch["detection_id"]),
                    "class_index": ci,
                    "class_id": int(entry["class_id"]),
                    "expected_class_index": int(ch["expected_class_index"]),
                })
            return store.batch_reclassify_detections(job_id, enriched, notes=rationale)
        except Exception:
            vlm_review_ledger.release_consumed(proposal_id)
            raise

    if name == "save_visual_pattern":
        job_id = str(arguments.get("job_id") or "")
        job = store.get_job(job_id) or store.get_job_summary(job_id)
        if not job or not job.get("run_id"):
            raise VLMReviewError("Select a completed inference job before saving a visual pattern.")
        project_id = str(job.get("project_id") or (store.ensure_default_project() or {}).get("id") or "default")
        det_ids = [str(x) for x in (arguments.get("detection_ids") or []) if str(x).strip()]
        rows = _lookup_detections_by_ids(store, str(job["run_id"]), det_ids)
        if not rows:
            raise VLMReviewError("The selected detection crop could not be loaded for pattern saving.")
        t_idx = arguments.get("target_class_index")
        t_name = None
        if t_idx is not None and int(t_idx) in cmap.model_by_index:
            t_idx = int(t_idx)
            t_name = str(cmap.model_by_index[t_idx]["name"])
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
                pass
        return saved_pat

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
            pass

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
            continue

    if len(panels) <= 1:
        return ortho_crop_bytes

    target_h = 280
    header_h = 22
    gap = 6
    resized: list[tuple[str, Image.Image]] = []
    for title, pim in panels:
        w, h = pim.size
        scale = target_h / float(max(1, h))
        nw = max(96, min(420, int(round(w * scale))))
        resized.append((title, pim.resize((nw, target_h), Image.Resampling.LANCZOS)))

    total_w = sum(im.size[0] for _, im in resized) + gap * (len(resized) - 1)
    canvas = Image.new("RGB", (total_w, target_h + header_h), (14, 18, 30))
    draw = ImageDraw.Draw(canvas)
    x_cur = 0
    for title, pim in resized:
        pw = pim.size[0]
        draw.rectangle([x_cur, 0, x_cur + pw - 1, header_h - 1], fill=(22, 33, 62))
        draw.text((x_cur + 6, 4), title, fill=(0, 212, 221))
        canvas.paste(pim, (x_cur, header_h))
        x_cur += pw + gap

    out = BytesIO()
    canvas.save(out, format="JPEG", quality=84, optimize=True)
    return out.getvalue()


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
        work.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        buf = BytesIO()
        work.save(buf, format="JPEG", quality=82, optimize=True)
        raw_jpg = buf.getvalue()
        if len(raw_jpg) > 450_000:
            buf = BytesIO()
            work.save(buf, format="JPEG", quality=66, optimize=True)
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
    job = (store.get_job(job_id) or store.get_job_summary(job_id)) if job_id else None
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
    if norm_mode == "triage_queue":
        if not job_id or not run_id:
            raise VLMReviewError("Open or run a completed detection job before triaging the review queue.")
        page = store.list_detections_page(run_id, limit=32, review_status="needs_review")
        candidates = list(page.get("items") or [])
        display_user_msg = user_msg or f"Triage unreviewed (needs_review) detections in job {job_id[:10]}."
        append_vlm_conversation_message(db_path, cid, "user", display_user_msg)
        if not candidates:
            reply_txt = "There are 0 detections with status `needs_review` remaining in this run."
            append_vlm_conversation_message(db_path, cid, "assistant", reply_txt)
            return {
                "conversation_id": cid,
                "reply": reply_txt,
                "provider": providers[0].name,
                "model": providers[0].model,
                "pending_actions": [],
                "tool_results": [],
            }
        saved_patterns = vlm_review_ledger.list_patterns(project_id, limit=6)
        ref_mem = vlm_review_ledger.get_pattern_with_examples(project_id, saved_patterns[0]["pattern_id"]) if saved_patterns else None
        analysis = analyze_detection_patterns(
            job_id=job_id,
            detections=candidates[:16],
            instruction="Verify whether each needs_review thermal crop is a genuine PV defect, a misclassified defect (give canonical suggested_class), or a sun-glare/background false positive.",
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
        if analysis.get("suggested_changes"):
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
        lines_out = [f"Analysed **{analysis['analysed_count']}** `needs_review` thermal crop(s):"]
        for f in (analysis.get("findings") or [])[:16]:
            did = str(f["detection_id"])
            expl = str(f.get("explanation") or "").strip()
            sug = f.get("suggested_class")
            pat_low = (str(f.get("pattern") or "") + " " + expl).casefold()
            if not f.get("uncertain") and ("false positive" in pat_low or "sun glare" in pat_low or "reflection" in pat_low):
                review_decisions.append({"detection_id": did, "status": "rejected", "exclude": True, "notes": f"[VLM] {expl}"[:240]})
                lines_out.append(f"- `{did}`: **False positive / glare** — {expl}")
            elif not f.get("uncertain") and f.get("matches_pattern"):
                review_decisions.append({"detection_id": did, "status": "confirmed", "exclude": False, "notes": f"[VLM] {expl}"[:240]})
                cls_tag = f" → **{sug['display_name']}**" if sug else f" (**{f['current_class_name']}**)"
                lines_out.append(f"- `{did}`:{cls_tag} ({f['confidence']:.0%}) — {expl}")
            else:
                lines_out.append(f"- `{did}`: *Uncertain* — {expl}")
        if review_decisions:
            pending_actions.append(stage_vlm_pending_action(
                db_path,
                conversation_id=cid,
                tool="batch_review_detections",
                summary=f"Apply {len(review_decisions)} VLM confirm/reject audit decision(s)",
                arguments={"job_id": job_id, "decisions": review_decisions, "rationale": "VLM queue triage"},
            ))
        reply_full = "\n".join(lines_out)
        append_vlm_conversation_message(db_path, cid, "assistant", reply_full)
        return {
            "conversation_id": cid,
            "reply": reply_full,
            "provider": providers[0].name,
            "model": providers[0].model,
            "pending_actions": pending_actions,
            "tool_results": [],
        }

    focused_row: dict[str, Any] | None = None
    if run_id and focused_detection_id:
        found = _lookup_detections_by_ids(store, run_id, [str(focused_detection_id)])
        focused_row = found[0] if found else None

    if norm_mode == "audit_focused" and not user_msg:
        user_msg = f"Audit focused detection {focused_detection_id or ''}: inspect its 20%-padded thermal crop, describe the thermal anomaly pattern, and verify whether its current class is accurate or misclassified."
    elif norm_mode == "fix_label" and not user_msg:
        user_msg = f"Inspect focused detection {focused_detection_id or ''} and suggest the exact corrected defect class if misclassified, or flag if false positive."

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

    crop_data_uri: str | None = None
    crop_meta_line = "No single detection is currently focused on the canvas."
    cur_cls_idx = -1
    cur_cls_name = ""
    cur_disp_name = ""
    if focused_row is not None:
        cur_cls_idx = int(focused_row.get("model_index", focused_row.get("class_index", 0)))
        c_entry = cmap.model_by_index.get(cur_cls_idx, {})
        cur_cls_name = str(c_entry.get("name") or focused_row.get("class_name") or f"class_{cur_cls_idx}")
        cur_disp_name = inference_display_name(c_entry) if c_entry else cur_cls_name
        geom = focused_row.get("geometry") if isinstance(focused_row.get("geometry"), dict) else {}
        poly = geom.get("polygon") or focused_row.get("polygon") or []
        ap = str(focused_row.get("asset_path") or "").strip()
        raw_markers_focus = focused_row.get("raw_image_markers") if isinstance(focused_row.get("raw_image_markers"), list) else []
        if ap and Path(ap).is_file() and len(poly) >= 3:
            try:
                jpg_bytes, _bounds = encode_crop_jpeg_bytes(Path(ap), {"polygon": poly})
                merged_jpg = build_multiview_vlm_composite_jpeg(jpg_bytes, raw_markers_focus) or jpg_bytes
                crop_data_uri = "data:image/jpeg;base64," + base64.b64encode(merged_jpg).decode("ascii")
            except Exception:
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
    system_prompt = (
        "You are the dedicated SolarPV Vision-Language Model (VLM) Detection Auditor (separate from AI Co-Pilot). "
        "You visually inspect 20%-padded solar PV thermal crops alongside calibrated °C Delta-T telemetry, saved site visual patterns, and IEC TS 62446-3 / Site SOP rules.\n"
        "Give a concise, grounded visual assessment of the thermal pattern (uniform table/tracker heating, string heating, single-module heating, localized hotspot/cell heating, or sun-glare reflection). "
        "At the end of your reply, include a short fenced ```json block with keys: "
        '{"verdict": "accurate"|"reclassify"|"false_positive"|"uncertain", "suggested_class": "<canonical_class_name_or_empty>", "pattern_summary": "<1-sentence reusable visual description>", "confidence": 0.0-1.0}.\n'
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

    pending_actions = []
    if job_id and focused_row is not None:
        det_id = str(focused_row["id"])
        vlm_suggested_entry = resolve_mentioned_class(str(audit_json.get("suggested_class") or ""), module_type=module_type or None)
        vlm_verdict = str(audit_json.get("verdict") or "").strip().casefold()
        pattern_desc = str(audit_json.get("pattern_summary") or prose_reply or user_msg).strip()[:500]

        effective_target_entry = taught_class_entry
        if effective_target_entry is None and norm_mode in {"fix_label", "audit_focused"} and vlm_verdict == "reclassify":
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
        elif wants_reject or (norm_mode == "fix_label" and vlm_verdict == "false_positive"):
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
        "pending_actions": pending_actions,
        "tool_results": [],
    }
