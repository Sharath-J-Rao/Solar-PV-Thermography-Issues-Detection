"""Read-only inference status, result and project-pattern endpoints."""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import Response


def build_router(*, store: Any, app_home: Path, vlm_review_ledger: Any) -> APIRouter:
    """Provide the existing detection status contracts without API-local closures."""
    router = APIRouter()

    @router.get("/api/v1/detect/live-log")
    def get_detect_or_batch_live_log(
        job_id: str | None = None,
        batch_id: str | None = None,
        scope: str = "auto",
        source: str = "all",
        tail: int = 160,
        since_utc: str | None = None,
        after_worker_bytes: int | None = None,
        after_missed_bytes: int | None = None,
    ) -> dict[str, Any]:
        """Return live timestamped progress events and redacted worker output for Detection & Batch views."""
        # HR-61-LIVE-DETECT-BATCH-LOG + HR-91: Support clear-watermark cursors so Clear stays cleared.
        from ..filesystem import PathBoundaryError
        from ..live_process_log import build_live_detection_and_batch_log
        try:
            return build_live_detection_and_batch_log(
                store=store,
                app_home=app_home,
                job_id=job_id,
                batch_id=batch_id,
                scope=scope,
                source=source,
                tail=tail,
                since_utc=since_utc,
                after_worker_bytes=after_worker_bytes,
                after_missed_bytes=after_missed_bytes,
            )
        except PathBoundaryError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/api/v1/detect/live-log/download", response_model=None)
    def download_detect_or_batch_live_log(
        job_id: str | None = None,
        batch_id: str | None = None,
        scope: str = "auto",
        source: str = "all",
        tail: int = 400,
        since_utc: str | None = None,
        after_worker_bytes: int | None = None,
        after_missed_bytes: int | None = None,
    ) -> Response:
        """Download the formatted Detection or Batch live log window content as a .log file."""
        from ..filesystem import PathBoundaryError
        from ..live_process_log import build_live_detection_and_batch_log
        try:
            payload = build_live_detection_and_batch_log(
                store=store,
                app_home=app_home,
                job_id=job_id,
                batch_id=batch_id,
                scope=scope,
                source=source,
                tail=tail,
                since_utc=since_utc,
                after_worker_bytes=after_worker_bytes,
                after_missed_bytes=after_missed_bytes,
            )
        except PathBoundaryError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        tag = str(batch_id or job_id or scope or "detect")[:24]
        safe_tag = re.sub(r"[^A-Za-z0-9._-]+", "_", tag).strip("._-") or "detect"
        fname = f"heliorise_{safe_tag}_{payload.get('source', 'live')}.log"
        return Response(
            content=(str(payload.get("content") or "") + "\n").encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{fname}"'},
        )

    @router.get("/api/v1/detect/history/classwise-summary")
    def get_detection_history_classwise_summary(
        max_age_hours: float | None = None,
        limit_runs: int = 120,
    ) -> dict[str, Any]:
        """Aggregate classwise detection counts and confidence stats across recent completed inference jobs."""
        from datetime import datetime, timezone
        import logging as _logging
        from ..config import inference_display_name, load_class_map

        cap = max(1, min(300, int(limit_runs or 120)))
        cutoff_ts: float | None = None
        if max_age_hours is not None and float(max_age_hours) > 0:
            cutoff_ts = datetime.now(timezone.utc).timestamp() - float(max_age_hours) * 3600.0

        projects = store.list_projects() if hasattr(store, "list_projects") else []
        run_meta: dict[str, dict[str, Any]] = {}
        ordered_run_ids: list[str] = []
        for proj in projects[:8]:
            pid = str(proj.get("id") or "")
            if not pid:
                continue
            for job in store.list_jobs(pid, limit=cap, include_large_results=False):
                if job.get("kind") != "inference" or job.get("status") != "completed":
                    continue
                rid = str(job.get("run_id") or "")
                jid = str(job.get("job_id") or job.get("id") or "")
                if not rid or rid in run_meta:
                    continue
                created_raw = str(job.get("created_at") or job.get("updated_at") or "")
                if cutoff_ts is not None and created_raw:
                    try:
                        ts = datetime.fromisoformat(created_raw.replace("Z", "+00:00")).timestamp()
                        if ts < cutoff_ts:
                            continue
                    except ValueError:
                        _logging.getLogger(__name__).debug("Unparseable job timestamp %r skipped", created_raw)
                req = job.get("request") if isinstance(job.get("request"), dict) else {}
                res = job.get("result") if isinstance(job.get("result"), dict) else {}
                raw_ap = str(req.get("asset_path") or req.get("raw_folder_path") or "")
                if not raw_ap and isinstance(res.get("assets"), list) and res["assets"]:
                    raw_ap = str((res["assets"][0] or {}).get("asset_path") or "")
                asset_name = Path(raw_ap).name if raw_ap else (str(req.get("batch_site_label") or "") or jid[:12])
                run_meta[rid] = {
                    "job_id": jid,
                    "run_id": rid,
                    "asset_name": asset_name,
                    "asset_path": raw_ap,
                    "module_type": str(req.get("module_type") or res.get("module_type") or ""),
                    "app_version": res.get("app_version") or None,
                    "created_at": created_raw,
                }
                ordered_run_ids.append(rid)
                if len(ordered_run_ids) >= cap:
                    break
            if len(ordered_run_ids) >= cap:
                break

        cmap = load_class_map()
        agg = store.get_multi_run_classwise_summary(ordered_run_ids) if ordered_run_ids else {"class_counts": [], "by_run": {}}
        classes_out: list[dict[str, Any]] = []
        total_dets = 0
        for c_row in agg.get("class_counts") or []:
            midx = int(c_row["model_index"])
            c_info = cmap.model_by_index.get(midx) or {}
            cnt = int(c_row["count"] or 0)
            total_dets += cnt
            runs_list = []
            for r_it in c_row.get("runs") or []:
                rm = run_meta.get(str(r_it["run_id"]))
                if not rm:
                    continue
                runs_list.append({
                    **rm,
                    "count": int(r_it["count"]),
                    "confirmed_count": int(r_it.get("confirmed_count") or 0),
                    "needs_review_count": int(r_it.get("needs_review_count") or 0),
                    "rejected_count": int(r_it.get("rejected_count") or 0),
                    "avg_confidence": r_it.get("avg_confidence"),
                })
            classes_out.append({
                "model_index": midx,
                "class_id": int(c_row["class_id"]),
                "class_name": str(c_info.get("name") or f"class_{midx}"),
                "class_display_name": inference_display_name(c_info) if c_info else f"Class {midx}",
                "color": str(c_info.get("color") or "#f97316"),
                "count": cnt,
                "run_count": len(runs_list),
                "confirmed_count": int(c_row.get("confirmed_count") or 0),
                "needs_review_count": int(c_row.get("needs_review_count") or 0),
                "rejected_count": int(c_row.get("rejected_count") or 0),
                "min_confidence": c_row.get("min_confidence"),
                "avg_confidence": c_row.get("avg_confidence"),
                "max_confidence": c_row.get("max_confidence"),
                "confidence_buckets": c_row.get("confidence_buckets") or {},
                "runs": runs_list,
            })
        return {
            "total_runs": len(ordered_run_ids),
            "total_detections": total_dets,
            "classes": classes_out,
        }

    @router.get("/api/v1/detect/runs/compare")
    def compare_detection_runs(job_a: str, job_b: str) -> dict[str, Any]:
        """Compare any two completed detection jobs side-by-side (metadata, app_version, total & classwise deltas)."""
        from ..config import inference_display_name, load_class_map

        ja = str(job_a or "").strip()
        jb = str(job_b or "").strip()
        if not ja or not jb:
            raise HTTPException(status_code=422, detail="Provide both job_a and job_b.")
        if ja == jb:
            raise HTTPException(status_code=422, detail="Select two different detection jobs to compare.")

        doc_a = store.get_job_summary(ja)
        doc_b = store.get_job_summary(jb)
        if not doc_a or doc_a.get("kind") != "inference":
            raise HTTPException(status_code=404, detail=f"Detection job not found: {ja}")
        if not doc_b or doc_b.get("kind") != "inference":
            raise HTTPException(status_code=404, detail=f"Detection job not found: {jb}")

        rid_a = str(doc_a.get("run_id") or "")
        rid_b = str(doc_b.get("run_id") or "")
        sum_a = store.get_detection_summary(rid_a) if rid_a else {"active_count": 0, "class_counts": []}
        sum_b = store.get_detection_summary(rid_b) if rid_b else {"active_count": 0, "class_counts": []}

        def _meta(doc: dict[str, Any], summary: dict[str, Any]) -> dict[str, Any]:
            req = doc.get("request") if isinstance(doc.get("request"), dict) else {}
            res = doc.get("result") if isinstance(doc.get("result"), dict) else {}
            ap = str(req.get("asset_path") or req.get("raw_folder_path") or "")
            if not ap and isinstance(res.get("assets"), list) and res["assets"]:
                ap = str((res["assets"][0] or {}).get("asset_path") or "")
            wp = str(req.get("weights_path") or "")
            return {
                "job_id": doc.get("job_id"),
                "run_id": doc.get("run_id"),
                "asset_name": Path(ap).name if ap else str(doc.get("job_id") or "")[:12],
                "asset_path": ap or None,
                "app_version": res.get("app_version") or None,
                "status": doc.get("status"),
                "mode": res.get("mode") or req.get("mode"),
                "module_type": req.get("module_type") or res.get("module_type"),
                "weights_name": Path(wp).name if wp else None,
                "conf": req.get("conf"),
                "iou": req.get("iou"),
                "created_at": doc.get("created_at"),
                "active_count": int(summary.get("active_count") or 0),
                "excluded_count": int(summary.get("excluded_count") or 0),
                "status_counts": summary.get("status_counts") or {},
            }

        meta_a = _meta(doc_a, sum_a)
        meta_b = _meta(doc_b, sum_b)
        map_a = {int(c["model_index"]): c for c in (sum_a.get("class_counts") or [])}
        map_b = {int(c["model_index"]): c for c in (sum_b.get("class_counts") or [])}
        cmap = load_class_map()

        class_diffs: list[dict[str, Any]] = []
        for midx in sorted(set(map_a.keys()) | set(map_b.keys())):
            ca = map_a.get(midx)
            cb = map_b.get(midx)
            cnt_a = int(ca["count"]) if ca else 0
            cnt_b = int(cb["count"]) if cb else 0
            avg_a = ca.get("avg_confidence") if ca else None
            avg_b = cb.get("avg_confidence") if cb else None
            delta_avg = round(float(avg_b) - float(avg_a), 4) if (avg_a is not None and avg_b is not None) else None
            c_info = cmap.model_by_index.get(midx) or {}
            class_diffs.append({
                "model_index": midx,
                "class_name": str(c_info.get("name") or f"class_{midx}"),
                "class_display_name": inference_display_name(c_info) if c_info else f"Class {midx}",
                "color": str(c_info.get("color") or "#f97316"),
                "count_a": cnt_a,
                "count_b": cnt_b,
                "delta_count": cnt_b - cnt_a,
                "avg_conf_a": avg_a,
                "avg_conf_b": avg_b,
                "delta_avg_conf": delta_avg,
                "confirmed_a": int(ca.get("confirmed_count") or 0) if ca else 0,
                "confirmed_b": int(cb.get("confirmed_count") or 0) if cb else 0,
            })
        class_diffs.sort(key=lambda r: (-abs(int(r["delta_count"])), -max(int(r["count_a"]), int(r["count_b"])), int(r["model_index"])))
        return {
            "run_a": meta_a,
            "run_b": meta_b,
            "delta_active_count": int(meta_b["active_count"]) - int(meta_a["active_count"]),
            "class_comparison": class_diffs,
        }

    @router.get("/api/v1/detect/{job_id}/summary")
    def get_detection_job_summary(job_id: str) -> dict[str, Any]:
        """Return a compact review bootstrap payload without detection polygons."""
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        return persisted

    @router.get("/api/v1/detect/{job_id}/vlm-patterns")
    def list_project_vlm_patterns(job_id: str) -> dict[str, Any]:
        """Return saved visual reference patterns for this run's project/site."""
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference" or persisted.get("status") != "completed":
            raise HTTPException(status_code=404, detail="Completed inference job not found.")
        try:
            patterns = vlm_review_ledger.list_patterns(str(persisted.get("project_id") or ""), limit=100)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Project visual pattern memory is unavailable: {exc}") from exc
        return {"job_id": job_id, "project_id": persisted.get("project_id"),
                "pattern_count": len(patterns), "patterns": patterns}

    @router.delete("/api/v1/detect/{job_id}/vlm-patterns/{pattern_id}")
    def delete_project_vlm_pattern(job_id: str, pattern_id: str) -> dict[str, Any]:
        """Remove a saved visual reference pattern from this run's project library."""
        from ..vlm_review import VLMReviewError
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        try:
            removed = vlm_review_ledger.delete_pattern(str(persisted.get("project_id") or ""), pattern_id)
        except VLMReviewError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not removed:
            raise HTTPException(status_code=404, detail="Visual pattern not found in this project.")
        return {"deleted": True, "job_id": job_id, "pattern_id": pattern_id}


    @router.get("/api/v1/detect/{job_id}")
    def get_detection_job(job_id: str) -> dict[str, Any]:
        persisted = store.get_job(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        result = persisted.get("result")
        if isinstance(result, dict) and result.get("image_detection_evidence_ref") and not result.get("image_detection_assets"):
            try:
                from ..inference_evidence import read_image_detection_evidence
                result["image_detection_assets"] = read_image_detection_evidence(
                    app_home, str(persisted.get("project_id") or ""), job_id,
                    str(result["image_detection_evidence_ref"]),
                )
            except Exception as evidence_exc:
                raise HTTPException(status_code=409, detail=f"Source-image evidence could not be restored: {evidence_exc}") from evidence_exc
        return persisted

    @router.get("/api/v1/detect/{job_id}/detections/{detection_id}/crop")
    def get_detection_crop(job_id: str, detection_id: str) -> Response:
        """Return a 20%-padded JPEG crop of a single detection for linked VLM inspection."""
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        run_id = str((persisted.get("result") or {}).get("run_id") or persisted.get("run_id") or "")
        if not run_id:
            raise HTTPException(status_code=404, detail="Inference run not found for this job.")
        rows = store.list_detections_by_ids(run_id, [detection_id])
        if not rows:
            raise HTTPException(status_code=404, detail="Detection not found.")
        row = rows[0]
        asset_path = str(row.get("asset_path") or "")
        geometry = row.get("geometry") if isinstance(row.get("geometry"), dict) else {"polygon": row.get("polygon")}
        try:
            from ..vlm_review import VLMReviewError, encode_crop_jpeg_bytes
            jpeg_bytes, _bounds = encode_crop_jpeg_bytes(asset_path, geometry)
        except VLMReviewError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return Response(content=jpeg_bytes, media_type="image/jpeg")

    @router.get("/api/v1/detect/{job_id}/detections/{detection_id}/issue-ortho-strip")
    def get_detection_ortho_marked_strip(job_id: str, detection_id: str) -> Response:
        """Return a 512x512 center-focused JPEG strip with a single GPS bullseye marker for Option 1 review."""
        persisted = store.get_job_summary(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        run_id = str((persisted.get("result") or {}).get("run_id") or persisted.get("run_id") or "")
        if not run_id:
            raise HTTPException(status_code=404, detail="Inference run not found for this job.")
        rows = store.list_detections_by_ids(run_id, [detection_id])
        if not rows:
            raise HTTPException(status_code=404, detail="Detection not found.")
        row = rows[0]
        asset_str = str(row.get("asset_path") or "").strip()
        asset_p = Path(asset_str).expanduser() if asset_str else None
        if asset_p is None or not asset_p.is_file():
            raise HTTPException(status_code=404, detail="Source orthomosaic is unavailable on disk.")
        geom = row.get("geometry") if isinstance(row.get("geometry"), dict) else {}
        poly = geom.get("polygon") or row.get("polygon") or []
        try:
            from ..config import load_class_map
            from ..export import ExportError, render_single_issue_marked_jpeg
            # HR-60-HTML-STRIP: Windowed 512x512 GeoTIFF read keeps defect & bullseye marker centered without full-raster decode.
            jpeg_bytes = render_single_issue_marked_jpeg(
                asset_p,
                {
                    "detection_id": detection_id,
                    "class_index": row.get("model_index", row.get("class_index", 0)),
                    "polygon_px": poly,
                    "marker_px": row.get("marker_px") or geom.get("marker_px"),
                    "t_max_c": row.get("t_max_c"),
                    "delta_t_c": row.get("delta_t_c"),
                },
                load_class_map(),
                crop_to_strip=True,
                strip_size=512,
            )
        except (ExportError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return Response(content=jpeg_bytes, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @router.get("/api/v1/detect/{job_id}/status")
    def get_detection_job_status(job_id: str) -> dict[str, Any]:
        """Return progress without parsing the potentially large result payload."""
        persisted = store.get_job_status(job_id)
        if persisted is None or persisted.get("kind") != "inference":
            raise HTTPException(status_code=404, detail="Inference job not found.")
        return persisted

    @router.post("/api/v1/detect/history/prune")
    def prune_detection_history(payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        """Clear stale finished inference job history while preserving active and annotated runs."""
        body = payload or {}
        clear_all = bool(body.get("clear_all", False))
        raw_older = body.get("older_than_hours", None if clear_all else 12.0)
        older_than_hours: float | None = None
        if raw_older is not None:
            try:
                older_than_hours = float(raw_older)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail="older_than_hours must be numeric.") from exc
            if older_than_hours < 0 or older_than_hours > 87600:
                raise HTTPException(status_code=422, detail="older_than_hours must be between 0 and 87600.")
        keep_ids = {str(x).strip() for x in (body.get("keep_job_ids") or []) if str(x).strip()}
        project = store.ensure_default_project()
        try:
            return store.prune_inference_jobs(
                project["id"],
                older_than_hours=older_than_hours,
                clear_all=clear_all,
                keep_job_ids=keep_ids,
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
