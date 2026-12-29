"""Structured, secret-redacted live log aggregator for Single/Hybrid Detection and Batch Folder processes."""
from __future__ import annotations
import logging

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

from .diagnostics import _read_log_tail
from .filesystem import (
    is_real_directory,
    is_regular_nonsymlink_file,
    reject_linked_path_components,
)

_SAFE_BATCH_ID = re.compile(r"^[A-Za-z0-9._-]{3,80}$")
_RAW_FRAME_PHASES = frozenset({
    "processing_images",
    "raw_batch_start",
    "raw_batch_prepared",
    "raw_batch_inferred",
    "raw_image_complete",
    "registering_raw_images",
    "multiview_verification",
    "hybrid_triangulation",
    "fusing_option2_results",
    "option2_start",
    "option2_raw_pass",
    "option2_fallback",
})


def _short_ts(raw_ts: Any) -> str:
    txt = str(raw_ts or "").strip()
    if "T" in txt:
        time_part = txt.split("T", 1)[1]
        for sep in ("+", "Z", "."):
            if sep in time_part:
                time_part = time_part.split(sep, 1)[0]
        if len(time_part) >= 8:
            return time_part[:8]
    return txt[:19] if txt else "--:--:--"


def _ts_epoch_seconds(raw_ts: Any) -> float | None:
    txt = str(raw_ts or "").strip()
    if not txt:
        return None
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _is_after_since(raw_ts: Any, since_ts: float | None) -> bool:
    if since_ts is None:
        return True
    ev_ts = _ts_epoch_seconds(raw_ts)
    if ev_ts is None:
        return False
    return ev_ts > since_ts


def _iter_batch_manifest_files(app_home: Path) -> list[Path]:
    candidates: list[Path] = []
    proj_root = app_home / "projects"
    if is_real_directory(proj_root):
        for pdir in proj_root.iterdir():
            if not is_real_directory(pdir):
                continue
            for sub_name in ("batch_jobs", "batches"):
                bdir = pdir / sub_name
                if is_real_directory(bdir):
                    for mf in bdir.glob("*.json"):
                        if is_regular_nonsymlink_file(mf):
                            candidates.append(mf)
    for top_sub in ("batch_jobs", "batches"):
        tdir = app_home / top_sub
        if is_real_directory(tdir):
            for mf in tdir.glob("*.json"):
                if is_regular_nonsymlink_file(mf):
                    candidates.append(mf)
    candidates.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)
    return candidates


def _load_target_batch_manifest(app_home: Path, batch_id: str | None) -> dict[str, Any] | None:
    files = _iter_batch_manifest_files(app_home)
    want = str(batch_id or "").strip()
    if want and not _SAFE_BATCH_ID.fullmatch(want):
        return None
    for fp in files:
        if want and fp.stem != want:
            continue
        try:
            doc = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and doc.get("batch_id"):
                if not want or str(doc.get("batch_id")) == want:
                    return doc
        except (OSError, json.JSONDecodeError):
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/live_process_log.py:106", exc_info=True)
            continue
    if want:
        for fp in files:
            try:
                doc = json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(doc, dict) and str(doc.get("batch_id") or "") == want:
                    return doc
            except (OSError, json.JSONDecodeError):
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/live_process_log.py:114", exc_info=True)
                continue
    return None


def _extract_progress_payload(ev: dict[str, Any]) -> dict[str, Any]:
    raw_p = ev.get("payload")
    if not isinstance(raw_p, dict):
        return {}
    nested = raw_p.get("progress")
    if isinstance(nested, dict):
        merged = dict(raw_p)
        merged.update(nested)
        return merged
    return raw_p


def _format_event_line(ev: dict[str, Any], prefix: str = "") -> str:
    ts = _short_ts(ev.get("created_at"))
    phase = str(ev.get("phase") or ev.get("status") or ev.get("event_type") or "info").strip()
    msg = str(ev.get("message") or "").strip()
    payload = _extract_progress_payload(ev)
    t_cur = payload.get("tile_current")
    t_tot = payload.get("tile_total")
    a_cur = payload.get("asset_current")
    a_tot = payload.get("asset_total")
    b_cur = payload.get("batch_current")
    b_tot = payload.get("batch_total")
    extra = ""
    if phase in _RAW_FRAME_PHASES:
        if a_tot and int(a_tot) > 0:
            extra += f" [frame {a_cur or 0}/{a_tot}]"
        elif b_tot and int(b_tot) > 0:
            extra += f" [batch {b_cur or 0}/{b_tot}]"
    elif t_tot:
        extra += f" [tile {t_cur or 0}/{t_tot}]"
    elif a_tot and int(a_tot) > 0:
        extra += f" [frame {a_cur or 0}/{a_tot}]"
    tag = f"{prefix} " if prefix else ""
    return f"[{ts}] {tag}[{phase}] {msg or ev.get('status') or 'updated'}{extra}".rstrip()


def _format_telemetry_suffix(pr: dict[str, Any]) -> str:
    el_s = pr.get("elapsed_seconds")
    el_str = f" · elapsed {int(el_s // 60):02d}:{int(el_s % 60):02d}" if isinstance(el_s, (int, float)) else ""
    sys_t = pr.get("system_telemetry") if isinstance(pr.get("system_telemetry"), dict) else {}
    res_parts = []
    if sys_t.get("cpu_percent") is not None:
        res_parts.append(f"CPU {sys_t['cpu_percent']}%")
    if sys_t.get("ram_used_gb") is not None and sys_t.get("ram_total_gb"):
        res_parts.append(f"RAM {sys_t['ram_used_gb']}/{sys_t['ram_total_gb']}GB")
    if sys_t.get("vram_used_gb") is not None and sys_t.get("vram_total_gb"):
        res_parts.append(f"VRAM {sys_t['vram_used_gb']}/{sys_t['vram_total_gb']}GB")
    res_str = f" | {' · '.join(res_parts)}" if res_parts else ""
    return f"{el_str}{res_str}"


def _format_batch_events(
    store: Any,
    manifest: dict[str, Any],
    max_lines: int,
    *,
    since_ts: float | None = None,
) -> tuple[list[str], bool, str | None]:
    sites = [s for s in (manifest.get("sites") or []) if isinstance(s, dict)]
    total_sites = len(sites)
    bid = str(manifest.get("batch_id") or "batch")
    completed_n = running_n = queued_n = failed_n = cancelled_n = 0
    det_sum = matched_sum = missed_sum = 0
    chronological: list[tuple[str, int, str]] = []
    site_summaries: list[str] = []
    max_ev_ts: str | None = None

    for idx, site in enumerate(sites, start=1):
        jid = str(site.get("job_id") or "").strip()
        label = str(site.get("tif_name") or site.get("site_label") or f"Site {idx}")
        prefix = f"[Site {idx}/{total_sites} {label}]"
        jdoc: dict[str, Any] = {}
        if jid:
            if hasattr(store, "get_job_status"):
                jdoc = store.get_job_status(jid) or {}
            elif hasattr(store, "get_job"):
                jdoc = store.get_job(jid) or {}
        st = str(jdoc.get("status") or site.get("status") or "queued").lower()
        res_doc = jdoc.get("result") if isinstance(jdoc.get("result"), dict) else {}
        if (
            st == "completed"
            and not res_doc
            and jid
            and site.get("detection_count") is None
            and hasattr(store, "get_job_summary")
        ):
            sum_doc = store.get_job_summary(jid) or {}
            if isinstance(sum_doc.get("result"), dict):
                res_doc = sum_doc["result"]
        cmp_doc = res_doc.get("batch_geojson_compare_summary") if isinstance(res_doc.get("batch_geojson_compare_summary"), dict) else {}

        if st == "completed":
            completed_n += 1
            d_n = int(site.get("detection_count") or res_doc.get("detection_count") or 0)
            m_n = int(site.get("matched_count") or cmp_doc.get("matched_count") or 0)
            mis_n = int(site.get("imported_missed_count") or site.get("missed_count") or cmp_doc.get("imported_missed_count") or 0)
            det_sum += d_n
            matched_sum += m_n
            missed_sum += mis_n
        elif st == "running":
            running_n += 1
        elif st == "queued":
            queued_n += 1
        elif st in {"cancelled", "interrupted"}:
            cancelled_n += 1
        else:
            failed_n += 1

        if jid and hasattr(store, "get_job_events"):
            try:
                evs = store.get_job_events(jid, limit=40)
            except Exception:
                evs = []
            for seq_i, ev in enumerate(evs):
                raw_t = str(ev.get("created_at") or "")
                if raw_t and (max_ev_ts is None or raw_t > max_ev_ts):
                    max_ev_ts = raw_t
                if not _is_after_since(raw_t, since_ts):
                    continue
                if total_sites > 8 and str(ev.get("event_type") or "") == "created" and st == "queued":
                    continue
                chronological.append((raw_t, idx * 1000 + seq_i, _format_event_line(ev, prefix=prefix)))

        if st == "running":
            pr = jdoc.get("progress") if isinstance(jdoc.get("progress"), dict) else {}
            p_msg = str(pr.get("message") or jdoc.get("message") or jdoc.get("phase") or "Running inference")
            ph_cur = str(jdoc.get("phase") or pr.get("phase") or "")
            t_tot = pr.get("tile_total")
            a_tot = pr.get("asset_total")
            if ph_cur in _RAW_FRAME_PHASES and a_tot:
                unit_str = f" · frame {pr.get('asset_current') or 0}/{a_tot}"
            elif t_tot:
                unit_str = f" · tile {pr.get('tile_current') or 0}/{t_tot}"
            elif a_tot:
                unit_str = f" · frame {pr.get('asset_current') or 0}/{a_tot}"
            else:
                unit_str = ""
            temp_tot = pr.get("temp_total")
            temp_str = f" · temp {pr.get('temp_current') or 0}/{temp_tot}" if temp_tot else ""
            site_summaries.append(f"  ▶ {prefix} RUNNING: {p_msg}{unit_str}{temp_str}{_format_telemetry_suffix(pr)}")
        elif st == "failed":
            err = jdoc.get("error")
            err_txt = (err.get("message") if isinstance(err, dict) else str(err or "failed"))
            site_summaries.append(f"  ✖ {prefix} FAILED: {err_txt}")

    is_active = (running_n + queued_n) > 0
    chronological.sort(key=lambda item: (item[0], item[1]))
    tail_events = [ln for _, _, ln in chronological[-max(20, max_lines):]]

    if since_ts is not None and not tail_events and not is_active:
        return [], False, max_ev_ts

    header = [
        f"=== Batch Process {bid} ({'RUNNING' if is_active else 'FINISHED'}) ===",
        f"Progress : {completed_n}/{total_sites} completed · {running_n} running · {queued_n} queued · {failed_n} failed"
        + (f" · {cancelled_n} cancelled" if cancelled_n else ""),
        f"Totals   : {det_sum} active detections · {matched_sum} GeoJSON matched · +{missed_sum} missed auto-added",
    ]
    if manifest.get("stop_requested"):
        header.append(f"Control  : Stop requested ({manifest['stop_requested']})")
    header.extend(site_summaries)
    header.append("-" * 72)

    if not tail_events:
        if since_ts is not None:
            tail_events = ["(Console cleared — streaming new batch events as they arrive…)"]
        else:
            tail_events = ["(Batch sites queued — waiting for first worker event…)"]
    return [*header, *tail_events], is_active, max_ev_ts


def _format_single_job_events(
    store: Any,
    job_id: str,
    max_lines: int,
    *,
    since_ts: float | None = None,
) -> tuple[list[str], bool, str | None]:
    jdoc = (store.get_job_status(job_id) if hasattr(store, "get_job_status") else None) or (
        store.get_job_summary(job_id) if hasattr(store, "get_job_summary") else None
    )
    if not isinstance(jdoc, dict):
        return [f"(Detection job {job_id} not found in active project store.)"], False, None
    st = str(jdoc.get("status") or "unknown").lower()
    ph = str(jdoc.get("phase") or st)
    pr = jdoc.get("progress") if isinstance(jdoc.get("progress"), dict) else {}
    is_active = st in {"queued", "running"}

    evs: list[dict[str, Any]] = []
    if hasattr(store, "get_job_events"):
        try:
            evs = store.get_job_events(job_id, limit=max(max_lines, 200))
        except Exception:
            evs = []
    max_ev_ts: str | None = None
    filtered_evs: list[dict[str, Any]] = []
    for ev in evs:
        raw_t = str(ev.get("created_at") or "")
        if raw_t and (max_ev_ts is None or raw_t > max_ev_ts):
            max_ev_ts = raw_t
        if _is_after_since(raw_t, since_ts):
            filtered_evs.append(ev)

    lines = [_format_event_line(ev) for ev in filtered_evs[-max_lines:]]
    if since_ts is not None and not lines and not is_active:
        return [], False, max_ev_ts

    mode_str = str(pr.get("mode") or "")
    mode_tag = f" · mode={mode_str}" if mode_str else ""
    header = [
        f"=== Detection Job {job_id[:12]} ({st.upper()} · phase={ph}{mode_tag}) ===",
    ]
    if pr.get("message") or jdoc.get("message"):
        t_tot = pr.get("tile_total")
        a_tot = pr.get("asset_total")
        if ph in _RAW_FRAME_PHASES and a_tot:
            u_str = f" · frame {pr.get('asset_current') or 0}/{a_tot}"
        elif t_tot:
            u_str = f" · tile {pr.get('tile_current') or 0}/{t_tot}"
        elif a_tot and int(a_tot) > 0:
            u_str = f" · frame {pr.get('asset_current') or 0}/{a_tot}"
        else:
            u_str = ""
        header.append(f"Current  : {pr.get('message') or jdoc.get('message')}{u_str}{_format_telemetry_suffix(pr)}")
    if jdoc.get("error"):
        err = jdoc["error"]
        err_s = err.get("message") if isinstance(err, dict) else str(err)
        header.append(f"Error    : {err_s}")
    header.append("-" * 72)

    if not lines:
        lines = [
            "(Console cleared — streaming new detection events as they arrive…)"
            if since_ts is not None
            else "(No job lifecycle events recorded yet.)"
        ]
    return [*header, *lines], is_active, max_ev_ts


def _read_disk_worker_tail(
    app_home: Path,
    kind: str,
    max_lines: int,
    *,
    after_bytes: int | None = None,
) -> tuple[str, list[str], int]:
    log_root = app_home / "logs"
    if log_root.exists():
        reject_linked_path_components(app_home, log_root, label="Worker log directory")
    target: Path | None = None
    if kind == "missed":
        missed_p = log_root / "missed_detections_diagnostics.log"
        if is_regular_nonsymlink_file(missed_p):
            target = missed_p
        else:
            return "missed_detections_diagnostics.log", [], 0
    else:
        inf_dir = log_root / "inference_workers"
        cands: list[Path] = []
        if is_real_directory(inf_dir):
            cands = sorted(
                (p for p in inf_dir.glob("*.log") if is_regular_nonsymlink_file(p)),
                key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
                reverse=True,
            )
        if not cands and is_real_directory(log_root):
            cands = sorted(
                (p for p in log_root.glob("*inference*.log") if is_regular_nonsymlink_file(p)),
                key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
                reverse=True,
            )
        if not cands:
            return "", [], 0
        target = cands[0]

    try:
        file_size = int(target.stat().st_size)
    except OSError:
        return target.name, [], 0

    if after_bytes is not None and int(after_bytes) >= 0:
        offset = int(after_bytes)
        if offset >= file_size:
            return target.name, [], file_size
        read_start = max(offset, file_size - 262144)
        try:
            with target.open("rb") as fh:
                fh.seek(read_start)
                chunk = fh.read(file_size - read_start)
            txt = chunk.decode("utf-8", errors="replace")
            return target.name, txt.splitlines()[-max_lines:], file_size
        except OSError:
            return target.name, [], file_size

    txt = _read_log_tail(target, app_home).decode("utf-8", errors="replace")
    return target.name, txt.splitlines()[-max_lines:], file_size


def build_live_detection_and_batch_log(
    *,
    store: Any,
    app_home: Path,
    job_id: str | None = None,
    batch_id: str | None = None,
    scope: str = "auto",
    source: str = "all",
    tail: int = 160,
    since_utc: str | None = None,
    after_worker_bytes: int | None = None,
    after_missed_bytes: int | None = None,
) -> dict[str, Any]:
    """Assemble live structured events and/or redacted worker log tail for Detection & Batch views."""
    safe_tail = max(20, min(500, int(tail or 160)))
    norm_scope = str(scope or "auto").strip().lower()
    norm_source = str(source or "all").strip().lower()
    if norm_source not in {"all", "events", "worker", "missed"}:
        norm_source = "all"

    clean_jid = str(job_id or "").strip() or None
    clean_bid = str(batch_id or "").strip() or None
    since_ts = _ts_epoch_seconds(since_utc)
    server_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")

    if norm_source == "missed":
        fname, m_lines, m_bytes = _read_disk_worker_tail(app_home, "missed", safe_tail, after_bytes=after_missed_bytes)
        cleared_empty = after_missed_bytes is not None and not m_lines
        body = (
            "(Console cleared — waiting for new missed-issue diagnostics…)"
            if cleared_empty
            else ("\n".join(m_lines) or "(No missed-issue diagnostic entries recorded on disk yet.)")
        )
        return {
            "ok": True,
            "scope": norm_scope,
            "source": "missed",
            "active": False,
            "log_file": fname,
            "line_count": len(m_lines),
            "content": body,
            "cursor": {
                "server_utc": server_utc,
                "max_event_ts": since_utc,
                "worker_log_bytes": after_worker_bytes or 0,
                "missed_log_bytes": m_bytes,
            },
        }

    if norm_source == "worker":
        fname, w_lines, w_bytes = _read_disk_worker_tail(app_home, "detect", safe_tail, after_bytes=after_worker_bytes)
        cleared_empty = after_worker_bytes is not None and not w_lines
        if w_lines:
            body = "\n".join(w_lines)
        elif cleared_empty:
            body = "(Console cleared — waiting for new worker output…)"
        else:
            fb_lines: list[str] = []
            if clean_jid:
                fb_lines, _, _ = _format_single_job_events(store, clean_jid, safe_tail, since_ts=since_ts)
            body = (
                "\n".join(fb_lines)
                if fb_lines
                else "(No persistent inference worker console log file written yet; run an inference or batch job to populate.)"
            )
        return {
            "ok": True,
            "scope": norm_scope,
            "source": "worker",
            "active": False,
            "log_file": fname,
            "line_count": len(w_lines),
            "content": body,
            "cursor": {
                "server_utc": server_utc,
                "max_event_ts": since_utc,
                "worker_log_bytes": w_bytes,
                "missed_log_bytes": after_missed_bytes or 0,
            },
        }

    event_lines: list[str] = []
    is_active = False
    resolved_scope = norm_scope
    max_ev_ts: str | None = None

    if norm_scope == "batch" or (norm_scope == "auto" and clean_bid and not clean_jid):
        manifest = _load_target_batch_manifest(app_home, clean_bid)
        resolved_scope = "batch"
        if manifest is not None:
            event_lines, is_active, max_ev_ts = _format_batch_events(store, manifest, safe_tail, since_ts=since_ts)
        elif since_ts is None:
            event_lines = ["(No active or recent Batch Folder run recorded yet. Scan pairs and click 'Run Batch & Add Missed' to stream live site logs.)"]
    else:
        resolved_scope = "detect"
        target_jid = clean_jid
        if not target_jid and hasattr(store, "get_accelerator_queue"):
            try:
                q = store.get_accelerator_queue(limit=10)
                inf_entries = [e for e in (q.get("entries") or []) if isinstance(e, dict) and e.get("kind") == "inference"]
                if inf_entries:
                    target_jid = str(inf_entries[0].get("job_id") or "") or None
            except Exception:
                target_jid = None
        if target_jid:
            event_lines, is_active, max_ev_ts = _format_single_job_events(store, target_jid, safe_tail, since_ts=since_ts)
        elif norm_scope == "auto" and clean_bid:
            manifest_fallback = _load_target_batch_manifest(app_home, clean_bid)
            if manifest_fallback is not None:
                event_lines, is_active, max_ev_ts = _format_batch_events(store, manifest_fallback, safe_tail, since_ts=since_ts)
                resolved_scope = "batch"
        if not target_jid and not event_lines and since_ts is None:
            event_lines = ["(No active detection job selected yet. Click 'Run detection' to stream live tiling, registration, and post-processing logs.)"]

    log_file = ""
    worker_bytes = after_worker_bytes or 0
    if norm_source == "all":
        fname, w_lines, worker_bytes = _read_disk_worker_tail(
            app_home, "detect", max(25, safe_tail // 3), after_bytes=after_worker_bytes
        )
        log_file = fname
        if w_lines:
            if event_lines:
                event_lines.append("")
            event_lines.append(f"=== Worker Console Tail ({fname}) ===")
            event_lines.extend(w_lines[-max(25, safe_tail // 3):])
    else:
        _, _, worker_bytes = _read_disk_worker_tail(app_home, "detect", 1, after_bytes=0)

    _, _, missed_bytes = _read_disk_worker_tail(app_home, "missed", 1, after_bytes=0)

    if not event_lines and since_ts is not None:
        content = "(Console cleared — waiting for new log entries…)"
    else:
        content = "\n".join(event_lines)
    return {
        "ok": True,
        "scope": resolved_scope,
        "source": norm_source,
        "active": is_active,
        "log_file": log_file,
        "line_count": len(event_lines),
        "content": content,
        "cursor": {
            "server_utc": server_utc,
            "max_event_ts": max_ev_ts or since_utc or server_utc,
            "worker_log_bytes": worker_bytes,
            "missed_log_bytes": missed_bytes,
        },
    }
