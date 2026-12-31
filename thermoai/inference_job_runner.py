"""Framework-independent execution of persisted Solar PV inference jobs.

This module owns the detector pipeline execution path. It deliberately does not
import the API composition module or an ASGI framework; desktop/hosted API routes
and persistent workers inject their persistence, settings, and model-cache
services here.
"""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty

from .config import inference_display_name

import logging
import math
import os
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .auto_vlm_review import (
    _VALID_VLM_ACTIONS as _VALID_VLM_ACTIONS,
    _VLM_HIGH_CONFUSION_CLASSES as _VLM_HIGH_CONFUSION_CLASSES,
    _encode_auto_vlm_crop_data_uris as _encode_auto_vlm_crop_data_uris,
    build_default_auto_vlm_verifier as build_default_auto_vlm_verifier,
    run_automated_vlm_review_on_assets as run_automated_vlm_review_on_assets,
)
from .inference_adapter_cache import InferenceAdapterCache
from .telemetry import PhaseTelemetry
from .store import process_identity_for_pid


def resolve_vram_aware_batch_size(
    configured_batch: int,
    device: Any,
    *,
    total_vram_bytes: int | None = None,
    max_batch: int | None = None,
) -> int:
    """Scale untouched default batch sizes ({8, 24, 32}) safely to CUDA VRAM (24 on >=20 GiB, 16 on 11-19 GiB, 8 on <11 GiB)."""
    val = int(configured_batch)
    # HR-66-TILE-BATCH-24 / HR-79-OPT23-RAW-BATCH-16: Scale untouched defaults safely; honor custom overrides.
    if val not in {8, 24, 32} or os.environ.get("SOLARPV_DISABLE_AUTO_VRAM_BATCH", "0").strip() == "1":
        return val
    dev_str = str(device).strip().lower()
    if not (dev_str.startswith("cuda") or (dev_str and dev_str.split(",")[0].strip().isdigit())):
        return val
    try:
        total_bytes = total_vram_bytes
        if total_bytes is None:
            import torch
            if torch.cuda.is_available():
                dev_idx = int(dev_str.split(":")[1]) if ":" in dev_str and dev_str.split(":")[1].isdigit() else (
                    int(dev_str.split(",")[0]) if dev_str.split(",")[0].isdigit() else 0
                )
                total_bytes = int(torch.cuda.get_device_properties(dev_idx).total_memory)
        if total_bytes is not None:
            if total_bytes >= 20 * (1024 ** 3):
                scaled = 24
            elif total_bytes >= 11 * (1024 ** 3):
                scaled = 16
            else:
                scaled = 8
            return min(scaled, int(max_batch)) if (max_batch is not None and int(max_batch) >= 1) else scaled
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal fallback in resolve_vram_aware_batch_size", exc_info=True)
    return val


def _persisted_inference_job_identity(job_record: dict[str, Any]) -> tuple[str, str]:
    """Resolve required project/run ownership before optional result-export branches execute."""
    if not isinstance(job_record, dict) or job_record.get("kind") != "inference":
        raise ValueError("The persisted job is not an inference job.")
    project_id = str(job_record.get("project_id") or "").strip()
    run_id = str(job_record.get("run_id") or "").strip()
    if not project_id:
        raise ValueError("The inference job has no persistent project association.")
    if not run_id:
        raise ValueError("The inference job has no persistent run association.")
    return project_id, run_id


def _asset_result_payload(asset_number: int, result: Any, class_entries: list[dict[str, Any]], job_id: str) -> dict[str, Any]:
    detections = []
    for det_number, detection in enumerate(result.detections, start=1):
        index = int(detection.class_index)
        if index < 0 or index >= len(class_entries):
            raise ValueError(f"Model emitted class index outside the canonical taxonomy: {index}")
        entry = class_entries[index]
        # Leave non-model proposals without invented model provenance.
        raw_index = getattr(detection, "raw_yolo_class_index", None)
        raw_lineage = ({"raw_yolo_class_index": raw_index,
                        "raw_yolo_class_name": class_entries[raw_index]["name"]}
                       if isinstance(raw_index, int) and 0 <= raw_index < len(class_entries) else {})
        source_detection_id = getattr(detection, "source_detection_id", None)
        detection_id = (
            f"det-{job_id[:12]}-src-{source_detection_id}"
            if source_detection_id else f"det-{job_id[:12]}-{asset_number:03d}-{det_number:05d}"
        )
        # Full source paths can exceed the persistence identifier limit. Keep the
        # original observation and aliases as provenance, but use a bounded stable key.
        if len(detection_id) > 200:
            import hashlib
            digest = hashlib.sha256(f"{job_id}\0{source_detection_id}".encode("utf-8")).hexdigest()
            detection_id = f"det-{job_id[:12]}-src-{digest}"
        detections.append({
            "id": detection_id,
            "source_detection_id": source_detection_id,
            "source_detection_aliases": list(getattr(detection, "source_detection_aliases", ()) or ()),
            "source_frame_id": getattr(detection, "source_frame_id", None),
            "source_frame_aliases": list(getattr(detection, "source_frame_aliases", ()) or ()),
            "logical_defect_id": getattr(detection, "logical_defect_id", None),  # v68 tile stitching
            "stitched_fragment_count": int(getattr(detection, "stitched_fragment_count", 1)),
            "stitched_source_ids": list(getattr(detection, "stitched_source_ids", ()) or ()),
            "stitch_method": getattr(detection, "stitch_method", None),
            "consensus_frame_count": int(getattr(detection, "consensus_frame_count", 0)),
            "consensus_promoted": bool(getattr(detection, "consensus_promoted", False)),
            "t_max_c": getattr(detection, "t_max_c", None),
            "t_min_c": getattr(detection, "t_min_c", None),
            "t_mean_c": getattr(detection, "t_mean_c", None),
            "t_hot_statistic_c": getattr(detection, "t_hot_statistic_c", None),
            "t_ref_c": getattr(detection, "t_ref_c", None),
            "delta_t_c": getattr(detection, "delta_t_c", None),
            "measurement_state": getattr(detection, "measurement_state", None),
            "measurement_quality": getattr(detection, "measurement_quality", None),
            "nearest_raw_images": list(getattr(detection, "nearest_raw_images", ()) or ()),
            "raw_image_markers": list(getattr(detection, "raw_image_markers", ()) or ()),
            **({"radiometric_traceability": detection.radiometric_traceability} if getattr(detection, "radiometric_traceability", None) else {}),
            **raw_lineage,
            "class_index": index,
            "class_name": entry["name"],
            "class_display_name": inference_display_name(entry),
            "class_id": int(entry["class_id"]),
            "confidence": round(float(detection.confidence), 4),
            "polygon": [[float(x), float(y)] for x, y in detection.polygon],
            "review_status": ("confirmed" if int(getattr(detection, "consensus_frame_count", 0)) >= 3 else "needs_review"),
            "notes": (
                f"[Triangulated across {int(getattr(detection, 'consensus_frame_count', 0))} frames — auto-marked]"
                if int(getattr(detection, "consensus_frame_count", 0)) >= 3
                else ("[Flagged in 2 frames — verify]" if int(getattr(detection, "consensus_frame_count", 0)) == 2 else "")
            ),
            "source_id": getattr(detection, "source_id", None),
            "detection_source": (
                "raw_image" if str(getattr(detection, "source_id", "") or "").startswith("raw:")
                else "orthomosaic_gap_fill" if getattr(detection, "source_id", None) == "orthomosaic_gap_fill"
                else ("raw_image" if str(result.source_type).startswith("raw_image") else "orthomosaic")
            ),
            "source_image": (str(getattr(detection, "source_id", "")).split("raw:", 1)[1]
                             if str(getattr(detection, "source_id", "") or "").startswith("raw:")
                             else (Path(result.asset_path).name if str(result.source_type).startswith("raw_image") else None)),
        })
    return {
        "asset_id": f"asset-{asset_number:03d}",
        "asset_path": result.asset_path,
        "asset_name": Path(result.asset_path).name,
        "label": result.display_name or Path(result.asset_path).name,
        "source_type": result.source_type,
        "detail_only": bool(result.detail_only),
        "registration_status": result.registration_status,
        "registration_method": result.registration_method,
        "registration_inliers": int(result.registration_inliers),
        "registration_matches": int(result.registration_matches),
        "registration_inlier_ratio": result.registration_inlier_ratio,
        "registration_error": result.registration_error,
        "registration_message": result.registration_message,
        "mapped_detection_count": int(result.mapped_detection_count),
        "thermal_contrast_profile": __import__("thermoai.thermal_contrast", fromlist=["active_profile_name"]).active_profile_name(),
        "coordinate_space": result.coordinate_space,
        "status": result.status,
        "tile_count": int(result.tile_count),
        "processed_tile_count": int(result.processed_tile_count),
        "failed_tile_count": int(result.failed_tile_count),
        "skipped_nodata_tile_count": int(result.skipped_nodata_tile_count),
        "processing_unit": result.processing_unit,
        "anomaly_copy_path": result.anomaly_copy_path,
        "anomaly_copy_error": result.anomaly_copy_error,
        "width": result.width,
        "height": result.height,
        "crs": result.crs,
        "crs_wkt": result.crs_wkt,
        "transform": list(result.transform) if result.transform else None,
        "sha256": result.sha256,
        "error": result.error,
        "detection_count": len(detections),
        "detections": detections,
    }



def _sample_inference_system_telemetry_stage(
    now_m: float,
    last_telemetry_sample: list[Any],
) -> dict[str, Any]:
    """Rate-limited CPU/RAM/VRAM telemetry probe (at most 1 Hz) for inference progress updates."""
    if last_telemetry_sample[1] and (now_m - float(last_telemetry_sample[0])) < 1.0:
        return dict(last_telemetry_sample[1])
    snap: dict[str, Any] = {}
    try:
        import psutil as _ps
        snap["cpu_percent"] = round(float(_ps.cpu_percent(interval=None)), 1)
        vm = _ps.virtual_memory()
        snap["ram_used_gb"] = round(float(vm.used) / (1024 ** 3), 2)
        snap["ram_total_gb"] = round(float(vm.total) / (1024 ** 3), 2)
    except Exception:
        logging.getLogger(__name__).debug("RAM telemetry sampling unavailable", exc_info=True)
    try:
        import torch as _tc
        if _tc.cuda.is_available():
            snap["vram_used_gb"] = round(float(_tc.cuda.memory_allocated()) / (1024 ** 3), 2)
            snap["vram_reserved_gb"] = round(float(_tc.cuda.memory_reserved()) / (1024 ** 3), 2)
            snap["vram_total_gb"] = round(float(_tc.cuda.get_device_properties(0).total_memory) / (1024 ** 3), 2)
    except Exception:
        logging.getLogger(__name__).debug("VRAM telemetry sampling unavailable", exc_info=True)
    last_telemetry_sample[0] = now_m
    last_telemetry_sample[1] = snap
    return dict(snap)


def _report_inference_progress_stage(
    event: dict[str, Any],
    *,
    job_id: str,
    mode: Any,
    worker_progress: dict[str, Any],
    stage_order: tuple[str, ...],
    stage_states: dict[str, str],
    raw_frame_phases: set[str] | frozenset[str],
    phase_telemetry: Any,
    job_t0: float,
    last_actual_progress: list[float],
    last_telemetry_sample: list[Any],
    cached_wpid: int,
    cached_wident: Any,
    cancel_path: Path,
    job_update_fn: Any,
) -> None:
    """Update live worker progress state, stage telemetry, and worker console output."""
    msg_txt = str(event.get("message") or "Processing…")
    ph_now = str(event.get("phase") or "processing")
    now_m = time.monotonic()
    last_actual_progress[0] = now_m
    if ph_now in stage_states:
        idx_cur = stage_order.index(ph_now)
        for prev_st in stage_order[:idx_cur]:
            if stage_states[prev_st] in {"pending", "running"}:
                stage_states[prev_st] = "completed"
        stage_states[ph_now] = "running"
    if ph_now in raw_frame_phases and "tile_total" not in event:
        worker_progress.pop("tile_current", None)
        worker_progress.pop("tile_total", None)
    worker_progress.update(event)
    worker_progress["mode"] = str(mode.value if hasattr(mode, "value") else mode)
    worker_progress["stage_telemetry"] = phase_telemetry.observe(ph_now)
    worker_progress["stages"] = dict(stage_states)
    worker_progress["elapsed_seconds"] = round(now_m - job_t0, 1)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    worker_progress["last_progress_utc"] = now_iso
    worker_progress["system_telemetry"] = _sample_inference_system_telemetry_stage(now_m, last_telemetry_sample)
    worker_progress.update({
        "worker_type": "inference_process",
        "worker_pid": cached_wpid,
        "worker_identity": cached_wident,
        "cancel_file": str(cancel_path),
    })
    job_update_fn(job_id, phase=ph_now, message=msg_txt, progress=dict(worker_progress))
    # HR-91-WORKER-CONSOLE-LIVE: Flush concise line to persistent_worker.log so Worker Console never looks empty!
    try:
        print(f"[{now_iso[11:19]}] [job:{job_id[:8]}] [{ph_now}] {msg_txt}", flush=True)
    except OSError:
        logging.getLogger(__name__).debug("Worker console progress print skipped", exc_info=True)


def _run_yoloe_pass2_on_assets_stage(
    assets: list[dict[str, Any]],
    *,
    job_id: str,
    app_home: Path,
    yoloe_eff_weights: str | None,
    yoloe_auto_dl: bool,
    module_type: str | None,
    cancel_path: Path,
    cancellation_requested_fn: Any,
    job_update_fn: Any,
    max_prompts_per_class: Any = 5,
) -> list[dict[str, Any]]:
    """Execute full-orthomosaic YOLOE-26 Pass-2 & FP Gates A-C across georeferenced assets."""
    from .gsd import estimate_gsd_from_transform
    from .inference import InferenceCancelled, get_cached_in_memory_orthomosaic
    from .yoloe_pass2 import YOLOEPass2Config, YOLOEPass2Connector

    job_update_fn(job_id, phase="yoloe_pass2", message="Preparing/running full-orthomosaic YOLOE-26 Pass-2 & FP Gates A–C…")
    y_cfg = YOLOEPass2Config(
        enabled=True,
        weights_path=yoloe_eff_weights,
        app_home=app_home,
        auto_download=yoloe_auto_dl,
        conf_thresh=0.50,  # Conservative secondary candidates; OBB thresholds remain unchanged.
        max_prompts_per_class=max(1, min(12, int(max_prompts_per_class or 5))),
        module_type=str(module_type or "other"),
    )
    y_conn = YOLOEPass2Connector(y_cfg)
    y_summaries: list[dict[str, Any]] = []
    for asset_rec in assets:
        if not isinstance(asset_rec, dict) or asset_rec.get("coordinate_space") != "georeferenced":
            continue
        a_path = asset_rec.get("asset_path") or asset_rec.get("path")
        cached_pair = get_cached_in_memory_orthomosaic(a_path) if a_path else None
        a_rgb = cached_pair[0] if cached_pair is not None else None
        a_gsd = None
        if asset_rec.get("transform") and (asset_rec.get("crs_wkt") or asset_rec.get("crs")):
            gsd_doc = estimate_gsd_from_transform(
                asset_rec["transform"],
                asset_rec.get("crs_wkt") or asset_rec.get("crs"),
                int(asset_rec.get("width") or 0),
                int(asset_rec.get("height") or 0),
            )
            a_gsd = gsd_doc.get("mean_m_per_px")
        yoloe_started = time.perf_counter()
        y_res = y_conn.run_on_orthomosaic(
            pass1_detections=list(asset_rec.get("detections") or []),
            image_rgb=a_rgb,
            asset_path=a_path,
            gsd_m_per_px=a_gsd,
            width=asset_rec.get("width"),
            height=asset_rec.get("height"),
            cancel_check=lambda _cp=cancel_path: _cp.exists(),
        )
        pass1_count = len(asset_rec.get("detections") or [])
        asset_rec["pass1_detection_count"] = pass1_count
        if y_res.recoveries:
            # Namespace recovered detections by job, asset and ordinal before review/export/persistence.
            import hashlib
            for recovery_index, recovery in enumerate(y_res.recoveries):
                identity = f"{job_id}:{len(y_summaries)}:{recovery_index}"
                recovery["id"] = "det-yoloe-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()
            asset_rec.setdefault("detections", []).extend(y_res.recoveries)
        # Priority 5: Keep per-asset detection counters synchronized after YOLOE Pass-2 recoveries.
        asset_rec["yoloe_recovered_count"] = len(y_res.recoveries)
        asset_rec["detection_count"] = len(asset_rec.get("detections") or [])
        y_summaries.append({
            "asset_id": asset_rec.get("asset_id"),
            "skipped": y_res.skipped,
            "skip_reason": y_res.skip_reason,
            "pass1_count": pass1_count,
            "recovered_count": len(y_res.recoveries),
            "raw_proposals": y_res.raw_proposals,
            "pass1_dedup_rejected": y_res.pass1_dedup_rejected,
            "cross_tile_dedup_rejected": y_res.cross_tile_dedup_rejected,
            "dedup_rejected": y_res.dedup_rejected,
            "gate_a_rejected": y_res.gate_a_rejected,
            "gate_b_rejected": y_res.gate_b_rejected,
            "gate_c_rejected": y_res.gate_c_rejected,
            "geometry_rejected_count": y_res.geometry_rejected_count,
            "warnings": list(y_res.warnings),
            "prompts_retained_count": y_res.prompts_retained_count,
            "prompts_dropped_count": y_res.prompts_dropped_count,
            "resolved_weights_path": y_res.resolved_weights_path,
            "model_inference_calls": y_res.model_inference_calls,
            "elapsed_seconds": round(time.perf_counter() - yoloe_started, 3),
            "auto_downloaded": y_res.auto_downloaded,
        })
    if cancellation_requested_fn():
        raise InferenceCancelled("Inference job cancelled during YOLOE-26 Pass-2.")
    return y_summaries


def _sync_post_yoloe_detection_counters(
    assets: list[dict[str, Any]],
    completed_result: dict[str, Any],
    *,
    is_hybrid_raw_mode: bool,
    unmapped_raw_count: int | None = None,
) -> int:
    """Priority 5: Synchronize asset and job detection counters after YOLOE Pass-2 recoveries."""
    eff_unmapped = int(completed_result.get("unmapped_raw_detection_count") or 0) if unmapped_raw_count is None else int(unmapped_raw_count)
    for item in assets:
        if isinstance(item, dict) and isinstance(item.get("detections"), list):
            item["detection_count"] = len(item["detections"])
    if is_hybrid_raw_mode:
        new_total = sum(
            int(item.get("detection_count") or 0)
            for item in assets
            if isinstance(item, dict) and item.get("coordinate_space") == "georeferenced"
        ) + eff_unmapped
    else:
        new_total = sum(
            int(item.get("detection_count") or 0)
            for item in assets
            if isinstance(item, dict) and not item.get("detail_only")
        )
    yoloe_rec_total = sum(
        int(s.get("recovered_count") or 0)
        for s in (completed_result.get("yoloe_pass2_summary") or [])
        if isinstance(s, dict)
    )
    completed_result["detection_count"] = int(new_total)
    completed_result["yoloe_recovered_count"] = int(yoloe_rec_total)
    completed_result["pass1_detection_count"] = max(0, int(new_total) - int(yoloe_rec_total))
    return int(new_total)


def _build_site_reference_callback(
    store: Any,
    *,
    project_id: str,
    job_id: str,
    module_type: str | None,
    conn_reg: Any,
):
    """Build fault-isolated historical site-memory retrieval callback when site_vlm_collector is enabled."""
    if conn_reg is not None and not conn_reg.is_enabled("site_vlm_collector"):
        return None
    from .vlm_corpus_collector import retrieve_trusted_site_references
    return lambda asset, det: retrieve_trusted_site_references(
        store, asset, det, project_id=project_id, job_id=job_id, module_type=module_type
    )


def _run_optional_vlm_macro_stage(
    store: Any,
    *,
    job_id: str,
    request: Any,
    completed_result: dict[str, Any],
    conn_reg: Any = None,
) -> None:
    """Execute optional non-blocking budgeted HR-98 macro proposal stage without delaying or failing primary results."""
    if not bool(getattr(request, "enable_vlm_macro_scan", False)):
        completed_result["macro_recovery"] = {"status": "not_requested", "enabled": False}
        return
    if conn_reg is not None and hasattr(conn_reg, "is_enabled") and not conn_reg.is_enabled("vlm_macro_scanner"):
        completed_result["macro_recovery"] = {"status": "disabled", "enabled": False}
        return
    req_mode = str(getattr(request, "vlm_macro_scan_mode", "fast") or "fast").strip().casefold()
    req_budget = getattr(request, "vlm_macro_scan_budget_seconds", None)
    try:
        from .vlm_macro_scan import FAST_MODE_DEFAULT_BUDGET_S, DEEP_MODE_MAX_BUDGET_S, scan_job_for_macro_anomalies
        eff_b = float(req_budget) if req_budget is not None else (
            FAST_MODE_DEFAULT_BUDGET_S if req_mode == "fast" else DEEP_MODE_MAX_BUDGET_S
        )

        def _call_macro(cancel_event: Any = None) -> dict[str, Any]:
            return scan_job_for_macro_anomalies(
                store=store,
                vlm_review_ledger=None,
                conversation_id=f"job-macro-{job_id[:16]}",
                job_id=job_id,
                mode=req_mode,
                budget_seconds=eff_b,
                cancel_event=cancel_event,
            )

        if conn_reg is not None and hasattr(conn_reg, "invoke_sandboxed"):
            s_res = conn_reg.invoke_sandboxed("vlm_macro_scanner", _call_macro, timeout_seconds=eff_b + 5.0)
            if not s_res.ok or not isinstance(s_res.value, dict):
                completed_result["macro_recovery"] = {
                    "status": "failed",
                    "enabled": True,
                    "mode": req_mode,
                    "error": str(s_res.error or "Macro stage failed"),
                }
                return
            m_out = s_res.value
        else:
            m_out = _call_macro()

        completed_result["macro_recovery"] = {
            "status": str(m_out.get("status") or "completed"),
            "partial": bool(m_out.get("partial", False)),
            "enabled": True,
            "mode": str(m_out.get("mode") or req_mode),
            "elapsed_ms": float(m_out.get("elapsed_ms", 0.0) or 0.0),
            "coverage_pct": float(m_out.get("coverage_pct", 0.0) or 0.0),
            "windows_scanned": int(m_out.get("windows_scanned", 0) or 0),
            "windows_eligible": int(m_out.get("windows_eligible", 0) or 0),
            "proposal_count": int(m_out.get("proposal_count", 0) or 0),
            "proposals": list(m_out.get("proposals") or []),
        }
    except Exception as exc:
        logging.getLogger(__name__).warning("Optional VLM macro stage skipped for %s: %s", job_id, exc)
        completed_result["macro_recovery"] = {"status": "failed", "enabled": True, "mode": req_mode, "error": str(exc)}


def _run_optional_multiscan_reconciliation_stage(
    store: Any,
    *,
    job_id: str,
    request: Any,
    completed_result: dict[str, Any],
    dispatch_owner: str | None = None,
) -> None:
    """Execute optional previous-scan issue-vector reconciliation across all 3 modes without raising."""
    if not bool(getattr(request, "reconcile_previous_scan", False)):
        return
    try:
        from .multiscan_reconciliation import reconcile_job_with_previous_scan
        rec_sum = reconcile_job_with_previous_scan(
            store,
            job_id,
            mode_policy=str(getattr(request, "previous_scan_reconciliation_mode", "conservative_retain") or "conservative_retain"),
            previous_job_id=getattr(request, "previous_scan_job_id", None),
            previous_geojson_path=getattr(request, "previous_scan_geojson_path", None),
            persist=True,
            result_override=completed_result,
            dispatch_owner=dispatch_owner,
        )
        completed_result["previous_scan_reconciliation"] = rec_sum
    except Exception as exc:
        logging.getLogger(__name__).warning("Optional previous-scan reconciliation skipped for %s: %s", job_id, exc)
        completed_result["previous_scan_reconciliation"] = {"applied": False, "error": str(exc)}


def _build_calibrated_inference_geojson(
    georef_assets: list[dict[str, Any]],
    *,
    app_home: Path,
    project_id: str,
) -> dict[str, Any]:
    """Build reviewed GeoJSON attaching project isotonic calibration when available."""
    from .batch_feedback import load_calibration
    from .export import build_inference_geojson

    cal = load_calibration(app_home, project_id)
    meta = {"confidence_calibration": cal} if cal else None
    return build_inference_geojson(georef_assets, metadata=meta, include_excluded=False)


def _record_auto_vlm_audit_events_stage(
    store: Any,
    job_id: str,
    assets: list[dict[str, Any]],
    completed_result: dict[str, Any],
) -> None:
    """VLM-02: Persist 1-click-undoable review_events audit rows for Gate-D Auto-VLM decisions."""
    if not hasattr(store, "record_auto_vlm_review_events"):
        return
    try:
        vlm_events_n = store.record_auto_vlm_review_events(job_id, assets)
        if isinstance(completed_result.get("vlm_review_summary"), dict):
            completed_result["vlm_review_summary"]["review_events_recorded"] = int(vlm_events_n)
    except Exception:
        logging.getLogger(__name__).debug("Auto-VLM review_events audit write skipped", exc_info=True)


def _record_batch_feedback_stage(
    *,
    app_home: Path,
    project_id: str,
    site_label: str,
    tif_path: str | Path,
    geojson_path: str | Path | None,
    strict_metrics: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Persist per-site batch accuracy feedback & confidence calibration from worker-queued Batch Folder jobs."""
    if not isinstance(strict_metrics, dict) or not strict_metrics.get("classes"):
        return None
    try:
        from .batch_feedback import write_batch_feedback
        return write_batch_feedback(
            app_home,
            project_id,
            [{
                "site_label": site_label,
                "tif_path": str(tif_path),
                "geojson_path": str(geojson_path) if geojson_path else None,
                "metrics": strict_metrics,
            }],
        )
    except Exception:
        logging.getLogger(__name__).warning("Worker batch accuracy feedback update skipped non-fatally", exc_info=True)
        return None


def _collect_batch_vlm_corpus_stage(
    assets: list[dict[str, Any]],
    *,
    app_home: Path,
    project_id: str | None,
    job_id: str,
    module_type: str | None,
    conn_reg: Any,
) -> dict[str, Any] | None:
    """CP255-P1-U2 (AUD-25): Fault-isolated incremental positive-only VLM corpus capture via ConnectorRegistry."""
    if conn_reg is not None and not conn_reg.is_enabled("site_vlm_collector"):
        return None
    try:
        from .vlm_corpus_collector import SiteVLMCorpusCollector
        collector = SiteVLMCorpusCollector(app_home)
        return collector.collect_from_assets(
            assets,
            project_id=str(project_id or ""),
            job_id=str(job_id or ""),
            module_type=module_type,
            positive_only=True,
        )
    except Exception:
        logging.getLogger(__name__).debug("Incremental positive-only VLM corpus capture skipped", exc_info=True)
        return None


class InferenceJobRunner:
    """Execute detector jobs using injected application-domain services."""

    def __init__(
        self,
        *,
        store: Any,
        settings: Any,
        app_home: str | Path,
        adapter_cache: InferenceAdapterCache | None = None,
        detection_run_lock: Any | None = None,
        get_module_catalog=None,
    ) -> None:
        self.store = store
        self.settings = settings
        self.app_home = Path(app_home)
        self.adapter_cache = adapter_cache or InferenceAdapterCache()
        self.detection_run_lock = detection_run_lock or threading.Lock()
        self.get_module_catalog = get_module_catalog or self._load_module_catalog
        self._job_persist_clock: dict[str, float] = {}
        self._job_persist_phase: dict[str, str] = {}
        self.progress_heartbeat_seconds: float = 10.0
        self._module_catalog_cache: dict[tuple[Any, ...], Any] = {}
        self._module_catalog_cache_lock = threading.RLock()

    def _job_update(self, job_id: str, *, dispatch_owner: str | None = None, **updates: Any) -> None:
        now = time.time()
        next_phase = str(updates.get("phase") or "")
        phase_changed = bool(next_phase and next_phase != self._job_persist_phase.get(job_id))
        terminal_or_transition = phase_changed or any(k in updates for k in ("status", "result", "error"))
        last_saved = self._job_persist_clock.get(job_id, 0.0)
        if terminal_or_transition or now - last_saved >= self.progress_heartbeat_seconds:
            persistent = {k: v for k, v in updates.items()
                          if k in {"status", "phase", "message", "progress", "result", "error"}}
            if persistent:
                try:
                    self.store.update_job(job_id, dispatch_owner=dispatch_owner, **persistent) if dispatch_owner else self.store.update_job(job_id, **persistent)
                    if updates.get("status") in {"completed", "failed", "cancelled", "interrupted"}:
                        self._job_persist_clock.pop(job_id, None)
                        self._job_persist_phase.pop(job_id, None)
                        term_st = str(updates.get("status") or "")
                        if term_st in {"failed", "cancelled"}:
                            from . import email_delivery as _mail
                            if _mail.enabled(self.app_home):
                                saved = self.store.get_job_status(job_id) if hasattr(self.store, "get_job_status") else (self.store.get_job(job_id) or {})
                                saved = saved or {}
                                if term_st == "failed" and _mail.failure_notifications_enabled(self.app_home):
                                    if saved.get("status") == "failed":
                                        _mail.enqueue_failure(self.app_home, job_id)
                                elif _mail.configured(self.app_home) and saved.get("status") == term_st:
                                    _mail.enqueue_run_stopped(
                                        self.app_home,
                                        job_id,
                                        kind="inference",
                                        status=term_st,
                                        run_name=str((saved.get("progress") or {}).get("run_name") or ""),
                                        message=str(updates.get("message") or saved.get("message") or ""),
                                    )
                    else:
                        self._job_persist_clock[job_id] = now
                        if next_phase:
                            self._job_persist_phase[job_id] = next_phase
                except Exception:
                    logging.exception("Could not persist inference job %s", job_id)

    def _load_module_catalog(self, source_path: str | Path, target_crs: str):
        from .module_association import load_module_catalog
        candidate = Path(source_path).expanduser()
        if candidate.is_symlink():
            raise ValueError("Module-footprint source cannot be a symbolic link.")
        resolved = candidate.resolve(strict=True)
        fingerprint_paths = [resolved]
        if resolved.suffix.lower() == ".shp":
            fingerprint_paths.extend(resolved.with_suffix(ext) for ext in (".shx", ".dbf", ".prj", ".cpg")
                                     if resolved.with_suffix(ext).exists())
        fingerprints = []
        for item in fingerprint_paths:
            if item.is_symlink() or not item.is_file():
                raise ValueError(f"Module-footprint source component is not a regular file: {item.name}")
            stat = item.stat()
            fingerprints.append((str(item), int(stat.st_size), int(stat.st_mtime_ns)))
        key = (str(resolved), str(target_crs), tuple(fingerprints))
        cache = self._module_catalog_cache
        with self._module_catalog_cache_lock:
            cached = cache.get(key)
            if cached is not None:
                return cached
        catalog = load_module_catalog(resolved, target_crs)
        with self._module_catalog_cache_lock:
            cache[key] = catalog
            while len(cache) > 2:
                cache.pop(next(iter(cache)))
        return catalog

    def run_detection_job(self, job_id: str, request: Any, mode: Any, raw_paths: list[Path], *, dispatch_owner: str | None = None) -> None:
        """Run one detector job. This method is also the persistent-worker callback."""
        app_home = self.app_home
        store = self.store
        settings = self.settings
        def _job_update(target_job_id: str, **updates: Any) -> Any:
            return self._job_update(target_job_id, dispatch_owner=dispatch_owner, **updates)
        # Call the module-level _asset_result_payload helper directly.
        get_module_catalog = self.get_module_catalog
        # Only one GPU inference run at a time; avoids simultaneous model loads and VRAM spikes.
        with self.detection_run_lock:
            try:
                from .module_types import module_type_warning, normalize_module_type
                module_type = normalize_module_type(request.module_type)
                module_warning = module_type_warning(module_type)
                from .inference import InferenceCancelled
                existing_job = store.get_job(job_id) or {}
                persisted_owner = str((existing_job.get("progress") or {}).get("dispatch_owner") or "")
                if dispatch_owner and (persisted_owner != dispatch_owner or existing_job.get("status") != "running"):
                    raise RuntimeError("Inference dispatch ownership was lost before execution.")
                if persisted_owner and not dispatch_owner:
                    raise RuntimeError("Inference job is reserved by an independent worker.")
                # Resolve persisted ownership once, before raw-image ZIP creation is
                # considered. Orthomosaic-only jobs do not enter that optional branch,
                # but evidence compaction still requires the project identifier.
                project_id, run_id = _persisted_inference_job_identity(existing_job)
                worker_progress = dict(existing_job.get("progress") or {})
                worker_progress.update({"worker_type": "inference_process", "worker_pid": os.getpid(),
                                        "worker_identity": process_identity_for_pid(os.getpid()),
                                        "worker_started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                        "module_type": module_type})
                if module_warning:
                    worker_progress["module_type_warning"] = module_warning
                _job_update(job_id, status="running", phase="validating_input", message="Inference child process started; validating inputs…", progress=worker_progress)
                from .config import load_class_map
                from .inference import InferenceConfig, InferenceMode, InferencePipeline
                from .settings import resolve_device
                from .yolo26_obb import YOLO26OBBAdapter, YOLO26OBBConfig

                orthomosaic_info = None
                orthomosaic_error = None
                if mode != InferenceMode.STANDALONE_THERMAL_BATCH:
                    _job_update(job_id, phase="inspecting_orthomosaic", message="Inspecting orthomosaic metadata…")
                    from .ingest import inspect_asset
                    try:
                        from .inference_paths import resolve_orthomosaic_or_zip_path
                        request.asset_path = str(resolve_orthomosaic_or_zip_path(request.asset_path))
                        # Hashing multi-gigabyte rasters is not required for inference.
                        from .inference_worker import pop_prefetched_asset_info
                        orthomosaic_info = pop_prefetched_asset_info(request.asset_path)
                        if orthomosaic_info is None:
                            orthomosaic_info = inspect_asset(request.asset_path, calculate_hash=False)
                        if orthomosaic_info.kind != "raster":
                            raise ValueError("The selected orthomosaic is not a readable GeoTIFF raster.")
                        if not orthomosaic_info.crs or not orthomosaic_info.transform:
                            raise ValueError("The selected GeoTIFF has no valid CRS/affine transform.")
                    except Exception as exc:
                        if mode == InferenceMode.ORTHOMOSAIC_ONLY:
                            raise ValueError(f"Orthomosaic validation failed: {exc}") from exc
                        orthomosaic_error = f"Orthomosaic could not be used; raw-folder fallback will run: {exc}"
                        # Keep any readable raster dimensions for the result preview.
                        # No CRS is claimed when this validation failed.

                _job_update(job_id, phase="loading_model", message="Loading selected model on configured device…")
                general = settings.get().get("GENERAL", {})
                detection_settings = settings.get().get("DETECTION", {})
                profile = str(request.tile_profile or general.get("TileProfile", "1024x1024"))
                try:
                    tile_width, tile_height = (int(value) for value in profile.split("x", 1))
                except (TypeError, ValueError):
                    raise ValueError(f"Invalid saved tile profile: {profile!r}")
                if tile_width < 64 or tile_height < 64:
                    raise ValueError(f"Invalid inference tile dimensions: {tile_width}×{tile_height}")
                overlap = (float(request.overlap_pct) if request.overlap_pct is not None else float(general.get("TileOverlapPct", 20))) / 100.0
                if not math.isfinite(overlap) or not 0.0 <= overlap <= 0.85:
                    raise ValueError("Tile overlap percentage must be between 0% and 85%.")
                device = resolve_device(str(detection_settings.get("Device", "auto")))
                max_det = int(detection_settings.get("MaxDetections", 1000))
                # HR-91-OPT23-SPEED-PARITY: Match Option 1 GPU batch throughput (up to 24 on >=20 GB GPUs;
                # adaptive CUDA OOM halving protects smaller GPUs automatically).
                raw_batch_size = resolve_vram_aware_batch_size(
                    int(detection_settings.get("RawBatchSize", 8)), device, max_batch=24
                )
                cfg_raw_workers = int(detection_settings.get("RawLoadWorkers", 4))
                # HR-64-PARALLEL-TILE-POST: Auto-scale untouched RawLoadWorkers=4 on multi-core workstations for Option 2 & 3 raw batches.
                raw_workers = (
                    min(12, max(4, (os.cpu_count() or 8) // 2))
                    if cfg_raw_workers == 4
                    else cfg_raw_workers
                )
                tile_batch_size = resolve_vram_aware_batch_size(int(detection_settings.get("TileBatchSize", 24)), device)
                req_hybrid_ram = getattr(request, "hybrid_in_memory_loader", None)
                eff_hybrid_ram = (
                    bool(detection_settings.get("HybridInMemoryLoader", False))
                    if req_hybrid_ram is None
                    else bool(req_hybrid_ram)
                )
                req_hybrid_mb = getattr(request, "hybrid_max_ram_mb", None)
                eff_hybrid_mb = max(128, min(16384, int(req_hybrid_mb if req_hybrid_mb is not None else detection_settings.get("HybridMaxRamMB", 2048))))
                req_fast_batch = getattr(request, "fast_batch_export", None)
                eff_fast_batch = (
                    bool(detection_settings.get("FastBatchLightweightZip", True))
                    if req_fast_batch is None
                    else bool(req_fast_batch)
                )
                onnx_provider = str(detection_settings.get("Provider", "auto"))
                if max_det < 1:
                    raise ValueError("Maximum detections per tile must be at least 1")
                if not 1 <= raw_batch_size <= 64:
                    raise ValueError("Raw-image GPU batch size must be between 1 and 64")
                if not 1 <= raw_workers <= 16:
                    raise ValueError("Raw-image loading workers must be between 1 and 16")
                if not 1 <= tile_batch_size <= 64:
                    raise ValueError("Orthomosaic tile batch size must be between 1 and 64")
                weights_value = str(getattr(request, "weights_path", None) or "").strip()
                if not weights_value:
                    raise ValueError(
                        "A trained .pt checkpoint or validated .onnx model is required; "
                        "randomly initialized model weights are never valid for inference."
                    )
                model_path = Path(weights_value).expanduser()
                if model_path.is_symlink() or not model_path.is_file():
                    raise ValueError("The selected inference model must be an existing regular, non-linked file.")
                if model_path.suffix.lower() not in {".pt", ".onnx"}:
                    raise ValueError("Select a trained YOLO26-OBB .pt checkpoint or validated .onnx model.")
                model_path = model_path.resolve(strict=True)
                cmap = load_class_map()
                model_stat = model_path.stat()
                adapter_key = (
                    str(model_path),
                    (model_stat.st_mtime_ns, model_stat.st_size),
                    str(device), tile_height, tile_width, max_det, onnx_provider,
                )
                provider_report = None

                def create_model_adapter():
                    model_suffix = model_path.suffix.lower()
                    if model_suffix == ".onnx":
                        from .onnx_detector import ONNXRuntimeOBBAdapter
                        created = ONNXRuntimeOBBAdapter(
                            str(model_path), class_map=cmap,
                            prefer_cuda=str(device).lower() not in {"cpu", "mps"},
                            execution_provider=onnx_provider,
                            max_det=max_det,
                            max_batch_size=tile_batch_size,
                        )
                        provider_selection = created.load()
                        return created, f"ONNX Runtime / {provider_selection.provider}"
                    if model_suffix == ".pt":
                        created = YOLO26OBBAdapter(
                            YOLO26OBBConfig(device=device, max_det=max_det),
                            class_map=cmap,
                            model_yaml_dir=app_home / "cache" / "model_yamls",
                        )
                        created.build_model(weights=str(model_path), strict_variant=False)
                        return created, f"PyTorch / Ultralytics ({device})"
                    raise ValueError("Unsupported model file. Select a YOLO26-OBB .pt checkpoint or a validated 41-class .onnx export.")

                adapter, backend_label = self.adapter_cache.get_or_create(
                    adapter_key, create_model_adapter
                )
                # Record the validated checkpoint identity before any detections are persisted.
                from .config import load_legacy_v1_class_map
                verified_map = (
                    load_legacy_v1_class_map()
                    if getattr(adapter, "_legacy_unused_index", False) else cmap
                )
                verified_model_id = store.register_model_version(
                    project_id, model_path.stem, model_path,
                    framework=("onnxruntime-yolo26-obb" if model_path.suffix.lower() == ".onnx"
                               else "ultralytics-yolo26-obb"),
                    taxonomy_profile=verified_map.profile, class_map_sha256=verified_map.hash,
                    metadata={"taxonomy_validation": "verified", "taxonomy_profile": verified_map.profile,
                              "class_map_sha256": verified_map.hash},
                )
                store.link_run_model(run_id, verified_model_id)
                if str(model_path.suffix.lower()) == ".onnx":
                    selection = getattr(adapter, "provider_selection", None)
                    if selection is not None:
                        provider_report = {
                            "requested_provider": selection.requested_provider,
                            "selected_provider": selection.provider,
                            "available_providers": list(selection.available),
                            "session_providers": list(selection.session_providers),
                            "fallback_reason": selection.fallback_reason,
                        }

                # Preserve process identity, start time and module metadata written
                # before model construction; replacing this with {} breaks orphan
                # recovery and safe process-tree cancellation during model startup.
                worker_progress = dict(worker_progress)
                worker_progress["runtime_provider"] = backend_label
                phase_telemetry = PhaseTelemetry()
                if provider_report is not None:
                    worker_progress["onnx_provider"] = provider_report
                _job_update(
                    job_id,
                    progress=dict(worker_progress),
                    phase="model_ready",
                    message=(
                        f"Model ready via {backend_label}; orthomosaic tiles {tile_width}×{tile_height}; "
                        f"model input {(adapter.predict_imgsz[1] if isinstance(getattr(adapter, 'predict_imgsz', None), (list, tuple)) and len(adapter.predict_imgsz) >= 2 else tile_width)}×{(adapter.predict_imgsz[0] if isinstance(getattr(adapter, 'predict_imgsz', None), (list, tuple)) and len(adapter.predict_imgsz) >= 2 else tile_height)}; "
                        f"orthomosaic tile batches {tile_batch_size}; raw-image batches {raw_batch_size} with {raw_workers} CPU loading workers; "
                        f"module technology {module_type}."
                        + (f" {module_warning}" if module_warning else "")
                    ),
                )

                cancel_path = (app_home / "cache" / "inference_workers" / f"{job_id}.cancel").resolve()

                def cancellation_requested() -> bool:
                    return cancel_path.is_file()

                # HR-66-STAGE-PROGRESS: Track real stage-level progress, elapsed time, time since last actual progress,
                # and real host/GPU resource telemetry (CPU/RAM/VRAM) with 10s heartbeat & immediate stage transitions.
                _cached_wpid = os.getpid()
                _cached_wident = process_identity_for_pid(_cached_wpid)
                _job_t0 = time.monotonic()
                _last_actual_progress = [_job_t0]
                _last_telemetry_sample = [0.0, {}]
                _raw_frame_phases = frozenset({
                    "processing_images", "option2_raw_pass", "raw_batch_start", "raw_batch_prepared",
                    "raw_batch_inferred", "raw_image_complete", "registering_raw_images",
                    "multiview_verification", "hybrid_triangulation", "fusing_option2_results",
                })
                _stage_order = (
                    "tiling", "detecting_tiles", "processing_images", "raw_batch_start",
                    "raw_batch_inferred", "registering_raw_images", "multiview_verification",
                    "hybrid_triangulation", "fusing_option2_results", "anomaly_coalescing",
                    "deduplicating", "cross_tile_stitching", "geospatial_nms",
                    "temperature_measurements", "persistence", "export",
                )
                _stage_states: dict[str, str] = {st_k: "pending" for st_k in _stage_order}

                def _sample_system_telemetry(now_m: float) -> dict[str, Any]:
                    return _sample_inference_system_telemetry_stage(now_m, _last_telemetry_sample)

                def report_progress(event: dict[str, Any]) -> None:
                    _report_inference_progress_stage(
                        event,
                        job_id=job_id,
                        mode=mode,
                        worker_progress=worker_progress,
                        stage_order=_stage_order,
                        stage_states=_stage_states,
                        raw_frame_phases=_raw_frame_phases,
                        phase_telemetry=phase_telemetry,
                        job_t0=_job_t0,
                        last_actual_progress=_last_actual_progress,
                        last_telemetry_sample=_last_telemetry_sample,
                        cached_wpid=_cached_wpid,
                        cached_wident=_cached_wident,
                        cancel_path=cancel_path,
                        job_update_fn=_job_update,
                    )

                from .inference import resolve_allowed_output_classes, select_model_detections
                from .yolo26_obb import resolve_trained_classes_for_checkpoint

                do_consolidate = bool(getattr(request, "consolidate_technology_classes", True))
                do_filter_untrained = bool(getattr(request, "filter_untrained_classes", True))
                trained_class_set: frozenset[int] | None = None
                if do_filter_untrained:
                    raw_trained = resolve_trained_classes_for_checkpoint(weights_value, getattr(adapter, "model", None))
                    if raw_trained:
                        trained_class_set = frozenset(raw_trained)
                selected = getattr(request, "model_classes", None)
                # HR-88-UNTRAINED-LAYOUT-CLASSES-UI-AND-INFERENCE-GUARD:
                # Propagate trained_class_set into BOTH model output filtering (allowed) AND
                # Pass-2 synthetic proposals (allowed_output_cls) even when model_classes is None!
                allowed, allowed_output_cls = resolve_allowed_output_classes(
                    selected,
                    trained_class_set,
                    cmap,
                    module_type,
                    consolidate=do_consolidate,
                )

                from .recall_recovery import load_class_conf_thresholds_for_weights
                loaded_class_thresholds = load_class_conf_thresholds_for_weights(weights_value)
                _finite_cls_thresh = [
                    float(v) for v in (loaded_class_thresholds or {}).values()
                    if isinstance(v, (int, float)) and 0.0 < float(v) <= 1.0
                ]
                eff_model_conf = (
                    max(0.10, min(float(request.conf), min(_finite_cls_thresh)))
                    if _finite_cls_thresh
                    else float(request.conf)
                )

                def _post_model_filter(raw_dets):
                    return select_model_detections(
                        raw_dets, cmap, module_type, consolidate=do_consolidate, allowed=allowed,
                    )

                def predict_for_module(tile):
                    return _post_model_filter(adapter.predict(tile, conf=eff_model_conf, iou=request.iou))

                def predict_batch_for_module(images):
                    return [
                        _post_model_filter(detections)
                        for detections in adapter.predict_batch(images, conf=eff_model_conf, iou=request.iou)
                    ]

                def predict_raw_batch_for_module(images, confidence):
                    return [
                        _post_model_filter(detections)
                        for detections in adapter.predict_batch(images, conf=confidence, iou=request.iou)
                    ]

                pipeline = InferencePipeline(
                    predict_for_module,
                    InferenceConfig(mode=mode, tile_width=tile_width, tile_height=tile_height,
                                    overlap_fraction=overlap, conf_thresh=request.conf,
                                    iou_thresh=request.iou, class_agnostic_nms=request.class_agnostic_nms,
                                    use_module_dimensions=bool(request.use_module_dimensions),
                                    module_dimensions=(
                                        tuple(item.normalized_dimensions() for item in request.module_dimensions)
                                        if request.use_module_dimensions else ()
                                    ),
                                    raw_batch_size=raw_batch_size,
                                    raw_workers=raw_workers, tile_batch_size=tile_batch_size,
                                    thermal_contrast_normalization=bool(request.thermal_contrast_normalization),
                                    thermal_contrast_method=str(getattr(request, "thermal_contrast_method", "none") or "none"),
                                    thermal_contrast_tables_only=bool(getattr(request, "thermal_contrast_tables_only", False)),
                                    tile_raw_images=bool(request.tile_raw_images),
                                    multi_view_verification=bool(getattr(request, "multi_view_verification", True)),
                                    multi_view_consensus_min_frames=int(getattr(request, "multi_view_min_frames", 3) or 3),
                                    force_grayscale=bool(getattr(request, "force_grayscale", False)),
                                    grayscale_fallback=bool(getattr(request, "grayscale_fallback", True)),
                                    hybrid_missed_defect_pipeline=bool(getattr(request, "hybrid_missed_defect_pipeline", True)),
                                    enable_yoloe_pass2=bool(getattr(request, "enable_yoloe_pass2", False)),
                                    enable_legacy_heuristic_pass2=bool(getattr(request, "enable_legacy_heuristic_pass2", False)),
                                    yoloe_weights_path=getattr(request, "yoloe_weights_path", None),
                                    class_conf_thresholds=loaded_class_thresholds,
                                    pass2_conf_floor=float(getattr(request, "pass2_conf_floor", 0.12) or 0.12),
                                    pass2_min_delta_t_c=float(getattr(request, "pass2_min_delta_t_c", 2.5) or 2.5),
                                    reflectance_map_path=(
                                        str(resolve_orthomosaic_or_zip_path(request.reflectance_map_path))
                                        if getattr(request, "reflectance_map_path", None)
                                        else None
                                    ),
                                    module_type=str(module_type or "other"),
                                    hybrid_in_memory_loader=eff_hybrid_ram,
                                    hybrid_max_ram_mb=eff_hybrid_mb,
                                    allowed_output_classes=allowed_output_cls),
                    progress_callback=report_progress,
                    batch_detector_fn=predict_batch_for_module,
                    cancel_check=cancellation_requested,
                    raw_batch_detector_fn=predict_raw_batch_for_module,
                    multiband_profile=getattr(adapter, "multiband_profile", None),
                )
                results = []
                image_source_results = []
                raw_source_root = Path(request.raw_folder_path).expanduser().resolve() if request.raw_folder_path else None
                if raw_source_root is not None and raw_source_root.is_file() and raw_source_root.suffix.lower() == ".zip":
                    raw_source_root = (raw_source_root.parent / f"{raw_source_root.stem}_extracted").resolve()
                anomaly_mode = str(detection_settings.get("AnomalyOutputMode", "sibling"))
                if anomaly_mode not in {"sibling", "application"}:
                    raise ValueError("Invalid anomaly output mode in saved settings.")
                anomaly_output_folder = (raw_source_root.parent / "images detected with anomaly") if raw_source_root else None
                managed_anomaly_root = None
                if raw_source_root and anomaly_mode == "application":
                    from .filesystem import reject_linked_path_components
                    managed_anomaly_root = app_home / "projects" / project_id / "anomaly_images" / "images detected with anomaly"
                    reject_linked_path_components(app_home, managed_anomaly_root, label="Managed anomaly output")
                    anomaly_output_folder = managed_anomaly_root
                raw_manifest = None
                if mode == InferenceMode.ORTHOMOSAIC_ONLY:
                    # Preflight above has already confirmed raster, CRS and affine transform.
                    results = [pipeline.run_orthomosaic(request.asset_path, inspection=orthomosaic_info)]
                elif mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK:
                    _raw_loc_enabled = True
                    try:
                        from .connectors.registry import get_connector_registry_for_app_home
                        _raw_loc_enabled = get_connector_registry_for_app_home(app_home).is_enabled("raw_frame_localization")
                    except Exception:
                        logging.getLogger(__name__).debug("ConnectorRegistry raw_frame_localization lookup skipped", exc_info=True)
                    if not _raw_loc_enabled:
                        if orthomosaic_info is not None and orthomosaic_error is None:
                            report_progress({
                                "phase": "option2_fallback",
                                "message": "Raw-Frame Localization module is disabled in Settings -> Modules & Connectors; running Option 1 (orthomosaic-only).",
                            })
                            results = [pipeline.run_orthomosaic(request.asset_path, inspection=orthomosaic_info)]
                        elif raw_paths:
                            report_progress({
                                "phase": "option2_fallback",
                                "message": "Raw-Frame Localization module is disabled in Settings -> Modules & Connectors; running Option 3 (standalone raw batch).",
                            })
                            raw_results, raw_manifest = pipeline.run_standalone_batch(
                                raw_paths, batch_id=uuid.uuid4().hex[:12],
                                source_root=raw_source_root,
                                anomaly_output_folder=anomaly_output_folder,
                                allowed_anomaly_output_root=managed_anomaly_root,
                            )
                            results = list(raw_results)
                            image_source_results = list(raw_results)
                        else:
                            raise ValueError("Raw-Frame Localization module is disabled and no valid orthomosaic or raw frames were provided.")
                    else:
                        report_progress({
                            "phase": "option2_start",
                            "asset_current": 0,
                            "asset_total": len(raw_paths),
                            "message": f"Starting Option 2 (Orthomosaic + {len(raw_paths)} raw thermal frames)…",
                        })
                        try:
                            fallback = pipeline.run_orthomosaic_with_raw_fallback(
                                request.asset_path, raw_paths, batch_id=uuid.uuid4().hex[:12],
                                orthomosaic_inspection=orthomosaic_info,
                                orthomosaic_error=orthomosaic_error,
                                raw_source_root=raw_source_root,
                                anomaly_output_folder=anomaly_output_folder,
                                allowed_anomaly_output_root=managed_anomaly_root,
                                calibration_path=request.calibration_path,
                                calibration_crs=request.calibration_crs,
                            )
                            results = ([fallback["primary_map"]] if fallback.get("primary_map") is not None
                                       else [fallback["orthomosaic"]])
                            if fallback.get("raw_batch"):
                                results.extend(fallback["raw_batch"]["results"])
                                image_source_results = list(fallback["raw_batch"].get("image_results") or [])
                                raw_manifest = fallback["raw_batch"]["manifest"]
                        except InferenceCancelled:
                            raise
                        except Exception as opt2_exc:
                            if orthomosaic_info is not None and orthomosaic_error is None:
                                report_progress({"phase": "option2_fallback", "message": f"Option 2 failed ({opt2_exc}); falling back to Option 1 (orthomosaic-only)."})
                                results = [pipeline.run_orthomosaic(request.asset_path, inspection=orthomosaic_info)]
                            elif raw_paths:
                                report_progress({"phase": "option2_fallback", "message": f"Option 2 failed ({opt2_exc}); falling back to Option 3 (raw images batch)."})
                                raw_results, raw_manifest = pipeline.run_standalone_batch(
                                    raw_paths, batch_id=uuid.uuid4().hex[:12],
                                    source_root=raw_source_root,
                                    anomaly_output_folder=anomaly_output_folder,
                                    allowed_anomaly_output_root=managed_anomaly_root,
                                )
                                results = list(raw_results)
                                image_source_results = list(raw_results)
                            else:
                                raise
                elif mode == InferenceMode.STANDALONE_THERMAL_BATCH:
                    report_progress({"phase": "processing_images", "message": f"Processing {len(raw_paths)} raw images…", "asset_current": 0, "asset_total": len(raw_paths)})
                    results, raw_manifest = pipeline.run_standalone_batch(
                        raw_paths, batch_id=uuid.uuid4().hex[:12],
                        source_root=raw_source_root,
                        anomaly_output_folder=anomaly_output_folder,
                        allowed_anomaly_output_root=managed_anomaly_root,
                    )
                    image_source_results = list(results)
                else:
                    raise ValueError(f"Unsupported inference mode: {mode}")

                stage_telemetry = phase_telemetry.finish()
                worker_progress["stage_telemetry"] = stage_telemetry
                _job_update(job_id, progress=dict(worker_progress))

                class_entries = [cmap.model_by_index[i] for i in sorted(cmap.model_by_index)]
                assets = [_asset_result_payload(i, result, class_entries, job_id) for i, result in enumerate(results, start=1)]
                # Keep the source-image coordinate records separately from the
                # fused orthomosaic review layer so the ZIP contains the original
                # pixel-space polygons even after successful geographic mapping.
                image_detection_assets = [
                    _asset_result_payload(100000 + index, result, class_entries, job_id)
                    for index, result in enumerate(image_source_results, start=1)
                    if result.detections
                ]
                # Map every raw-frame observation identity (including detections
                # absorbed during cross-frame deduplication) to the canonical
                # persisted review detection ID. This keeps image ZIP and map
                # review records traceable to one detection decision.
                detection_id_by_source_observation: dict[str, str] = {}
                for map_asset in assets:
                    for map_detection in map_asset.get("detections") or []:
                        canonical_id = str(map_detection.get("id") or "")
                        if not canonical_id:
                            continue
                        for observation_id in [map_detection.get("source_detection_id"),
                                                *(map_detection.get("source_detection_aliases") or [])]:
                            if observation_id:
                                detection_id_by_source_observation.setdefault(str(observation_id), canonical_id)
                for image_asset in image_detection_assets:
                    for image_detection in image_asset.get("detections") or []:
                        observation_id = str(image_detection.get("source_detection_id") or "")
                        canonical_id = detection_id_by_source_observation.get(observation_id)
                        if canonical_id:
                            image_detection["id"] = canonical_id
                            image_detection["canonical_review_detection_id"] = canonical_id
                        else:
                            image_detection["canonical_review_detection_id"] = image_detection.get("id")

                # Associate detections only against real module polygons supplied by
                # the operator. Physical dimensions are never used to fabricate a
                # footprint or stretch a detector polygon. Raw-frame records inherit
                # the matched module ID from their canonical map detection.
                module_association_summaries = []
                if request.module_footprints_path:
                    from .module_association import associate_asset_detections
                    catalog_cache = {}
                    canonical_module_associations = {}
                    for map_asset in assets:
                        if map_asset.get("coordinate_space") != "georeferenced":
                            continue
                        target_crs = str(map_asset.get("crs") or "")
                        if not target_crs:
                            association_summary = {
                                "status": "skipped", "reason": "georeferenced_asset_has_no_crs",
                                "matched": 0, "unmatched": 0, "ambiguous": 0,
                                "errors": len(map_asset.get("detections") or []),
                            }
                            for map_detection in map_asset.get("detections") or []:
                                map_detection["module_association"] = {
                                    "state": "error", "reason": "georeferenced_asset_has_no_crs",
                                    "module_id": None,
                                }
                                map_detection["module_id"] = None
                        else:
                            try:
                                if target_crs not in catalog_cache:
                                    catalog_cache[target_crs] = get_module_catalog(request.module_footprints_path, target_crs)
                                association_summary = associate_asset_detections(map_asset, catalog_cache[target_crs])
                            except Exception as association_exc:
                                # Association is optional and must never discard valid detector results.
                                reason = f"module_footprint_association_failed: {type(association_exc).__name__}: {association_exc}"
                                association_summary = {
                                    "status": "error", "reason": reason,
                                    "matched": 0, "unmatched": 0, "ambiguous": 0,
                                    "errors": len(map_asset.get("detections") or []),
                                    "footprint_source": Path(request.module_footprints_path).name,
                                    "analysis_crs": target_crs,
                                }
                                for map_detection in map_asset.get("detections") or []:
                                    map_detection["module_association"] = {
                                        "state": "error", "reason": reason, "module_id": None,
                                        "footprint_crs": target_crs,
                                    }
                                    map_detection["module_id"] = None
                        association_summary["asset_id"] = map_asset.get("asset_id")
                        map_asset["module_association"] = association_summary
                        module_association_summaries.append(association_summary)
                        for map_detection in map_asset.get("detections") or []:
                            detection_id = str(map_detection.get("id") or "")
                            if detection_id:
                                canonical_module_associations[detection_id] = map_detection.get("module_association")
                    for image_asset in image_detection_assets:
                        for image_detection in image_asset.get("detections") or []:
                            canonical_id = str(image_detection.get("canonical_review_detection_id") or "")
                            association = canonical_module_associations.get(canonical_id)
                            if association is not None:
                                image_detection["module_association"] = dict(association)
                                image_detection["module_id"] = association.get("module_id")
                            else:
                                # An unregistered/raw-only frame has no defensible map-space
                                # polygon, so explicitly leave its module identity unmatched.
                                image_detection["module_association"] = {
                                    "state": "unmatched",
                                    "reason": "raw_image_has_no_registered_map_detection",
                                    "module_id": None,
                                }
                                image_detection["module_id"] = None
                    if not module_association_summaries:
                        module_association_summaries.append({
                            "status": "skipped", "reason": "no_georeferenced_detection_assets"
                        })
                module_dimensions_enabled = bool(request.use_module_dimensions)
                module_dimension_payload = ([item.normalized_dimensions() for item in request.module_dimensions]
                                             if module_dimensions_enabled else [])
                for asset_result in assets:
                    asset_result["module_dimensions_enabled"] = module_dimensions_enabled
                    asset_result["module_dimensions"] = module_dimension_payload
                total_detections = sum(item["detection_count"] for item in assets if not item.get("detail_only"))
                if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals():
                    # The fused map layer already contains all successfully mapped image detections.
                    # Count only image detections that could not be mapped in addition to that layer.
                    primary_map_result = fallback.get("primary_map")
                    total_detections = (
                        len(primary_map_result.detections) if primary_map_result is not None else 0
                    ) + int(fallback.get("unmapped_raw_detection_count", 0))
                total_tiles = sum(item["tile_count"] for item in assets)
                errors = [f"{item['asset_name']}: {item['error']}" for item in assets if item.get("error")]
                coordinate_spaces = sorted({item["coordinate_space"] for item in assets})
                classes = [{"index": i, "name": entry["name"], "display_name": inference_display_name(entry),
                            "class_id": entry["class_id"], "group": entry.get("group", "issues"),
                            "color": entry.get("color", "#f97316")}
                           for i, entry in enumerate(class_entries)]
                from . import __version__ as _heliorise_app_version
                completed_result = {"mode": mode.value, "app_version": _heliorise_app_version, "assets": assets, "classes": classes,
                                    "model_classes": sorted(allowed) if allowed is not None else None,
                                    "training_class_metadata_missing": do_filter_untrained and trained_class_set is None,
                                    "module_dimensions_enabled": module_dimensions_enabled,
                                    "multiple_module_dimensions": bool(request.multiple_module_dimensions),
                                    "module_dimensions": module_dimension_payload,
                                    "module_footprints_path": request.module_footprints_path,
                                    "module_association": module_association_summaries,
                                    "asset_count": len(assets), "tile_count": total_tiles,
                                    "detection_count": total_detections,
                                    "coordinate_space": coordinate_spaces[0] if len(coordinate_spaces) == 1 else "mixed",
                                    "anomaly_output_folder": raw_manifest.get("anomaly_output_folder") if raw_manifest else None,
                                    "anomaly_image_count": int(raw_manifest.get("anomaly_image_count", 0)) if raw_manifest else 0,
                                    "anomaly_copy_errors": int(raw_manifest.get("anomaly_copy_errors", 0)) if raw_manifest else 0,
                                    "raw_image_count": int(raw_manifest.get("raw_image_count", 0)) if raw_manifest else 0,
                                    "registration": fallback.get("registration") if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals() else None,
                                    "mapped_raw_detection_count": int(fallback.get("mapped_raw_detection_count", 0)) if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals() else 0,
                                    "orthomosaic_gap_fill_count": int(fallback.get("orthomosaic_gap_fill_count", 0)) if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals() else 0,
                                    "orthomosaic_duplicates_suppressed": int(fallback.get("orthomosaic_duplicates_suppressed", 0)) if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals() else 0,
                                    "unmapped_raw_detection_count": int(fallback.get("unmapped_raw_detection_count", 0)) if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals() else 0,
                                    "hybrid_triangulation": fallback.get("hybrid_triangulation") if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and 'fallback' in locals() else None,
                                    "stage_telemetry": stage_telemetry,
                                    "error": "; ".join(errors) if errors else None}
                # NEW-03: Load persisted Settings -> Modules & Connectors switchboard (ASGI-free, zero heavy imports)
                _conn_reg = None
                try:
                    from .connectors.registry import get_connector_registry_for_app_home
                    _conn_reg = get_connector_registry_for_app_home(app_home)
                except Exception:
                    logging.getLogger(__name__).debug("ConnectorRegistry load skipped in inference worker", exc_info=True)
                _det_cfg_sec = (settings.get().get("DETECTION") or {}) if settings is not None else {}
                _yoloe_fields_set = getattr(request, "model_fields_set", None) or getattr(request, "__fields_set__", set()) or set()
                _yoloe_explicit_false = ("enable_yoloe_pass2" in _yoloe_fields_set) and (not bool(getattr(request, "enable_yoloe_pass2", False)))
                _yoloe_req = bool(getattr(request, "enable_yoloe_pass2", False))
                _yoloe_mod_overrides = getattr(_conn_reg, "_enabled_overrides", {}) if _conn_reg is not None else {}
                _yoloe_mod_explicit_off = ("yoloe_pass2" in _yoloe_mod_overrides) and (not bool(_yoloe_mod_overrides.get("yoloe_pass2")))
                _yoloe_mod_on = bool(_conn_reg is not None and _conn_reg.is_enabled("yoloe_pass2"))
                _yoloe_settings_auto = bool(_det_cfg_sec.get("AutoYoloePass2", True))
                _yoloe_auto_dl = bool(_det_cfg_sec.get("YoloeAutoDownload", True))
                _yoloe_eff_weights = (
                    str(getattr(request, "yoloe_weights_path", None) or "").strip()
                    or str(_det_cfg_sec.get("YoloeWeights") or "yoloe-26s-seg.pt").strip()
                    or "yoloe-26s-seg.pt"
                )
                # Preserve lightweight prediction snapshots only for annotated batch scoring.
                def _batch_snapshot():
                    return [
                        {"polygon": [list(p) for p in (d.get("polygon") or (d.get("geometry") or {}).get("polygon") or [])],
                         "class_index": d.get("class_index", d.get("model_index", 0)), "confidence": d.get("confidence", 0.0)}
                        for a in assets if a.get("coordinate_space") == "georeferenced"
                        for d in (a.get("detections") or [])
                        if not d.get("excluded") and d.get("review_status") != "rejected"
                    ]
                _batch_stages = {}
                if dict_or_empty(existing_job.get("request")).get("batch_geojson_compare"):
                    _batch_stages["yolo_obb"] = _batch_snapshot()
                # Phase 2/3 (YOLOE-AUTO-01): Automatically download & run YOLOE-26 Pass-2 unless explicitly disabled per-job, in Settings, or in Modules & Connectors.
                if (not _yoloe_explicit_false) and (not _yoloe_mod_explicit_off) and (_yoloe_req or _yoloe_mod_on or _yoloe_settings_auto):
                    try:
                        completed_result["yoloe_pass2_summary"] = _run_yoloe_pass2_on_assets_stage(
                            assets,
                            job_id=job_id,
                            app_home=app_home,
                            yoloe_eff_weights=_yoloe_eff_weights,
                            yoloe_auto_dl=_yoloe_auto_dl,
                            module_type=module_type,
                            cancel_path=cancel_path,
                            cancellation_requested_fn=cancellation_requested,
                            job_update_fn=_job_update,
                            max_prompts_per_class=_det_cfg_sec.get("YoloeMaxPromptsPerClass", 5),
                        )
                        total_detections = _sync_post_yoloe_detection_counters(
                            assets,
                            completed_result,
                            is_hybrid_raw_mode=(mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK),
                        )
                    except InferenceCancelled:
                        raise
                    except Exception as y_exc:
                        logging.warning("YOLOE-26 Pass-2 skipped non-fatally for job %s: %s", job_id, y_exc)
                        completed_result["yoloe_pass2_summary"] = [{"skipped": True, "skip_reason": f"error:{type(y_exc).__name__}"}]
                if "yoloe_pass2_summary" not in completed_result:
                    completed_result["yoloe_pass2_summary"] = [{"skipped": True, "skip_reason": "disabled_by_request_or_connector"}]
                if "yolo_obb" in _batch_stages:
                    _batch_stages["after_yoloe"] = _batch_snapshot()
                # VLM-02: Run guarded automated VLM review phase before export & persistence.
                try:
                    _job_update(job_id, phase="vlm_review", message="Checking automated VLM verification gate…")
                    raw_req_vlm = dict_or_empty(existing_job.get("request"))
                    vlm_cfg_sec = (settings.get().get("VLM") or {}) if settings is not None else {}
                    eff_auto_vlm = (
                        bool(raw_req_vlm["auto_vlm_review"])
                        if "auto_vlm_review" in raw_req_vlm
                        else bool(vlm_cfg_sec.get("AutoReviewEnabled", getattr(request, "auto_vlm_review", True)))
                    )
                    if _conn_reg is not None and not _conn_reg.is_enabled("vlm_auto_review"):
                        eff_auto_vlm = False
                    eff_gate_mode = (
                        str(raw_req_vlm["auto_vlm_gate_mode"])
                        if raw_req_vlm.get("auto_vlm_gate_mode")
                        else str(vlm_cfg_sec.get("AutoGateMode") or getattr(request, "auto_vlm_gate_mode", "smart") or "smart")
                    )
                    # Resolve historical examples from authoritative human-reviewed SQLite records.
                    site_reference_fn = _build_site_reference_callback(
                        store,
                        project_id=project_id,
                        job_id=job_id,
                        module_type=getattr(request, "module_type", None),
                        conn_reg=_conn_reg,
                    )
                    from .vlm_recovery_stage import scan_independent_candidates
                    if eff_auto_vlm:
                        _job_update(job_id, phase="vlm_recovery", message="Scanning independent micro and macro defect candidates.")
                        completed_result["vlm_recovery_summary"] = scan_independent_candidates(
                            assets, store=store, job_id=job_id, module_type=module_type,
                            conn_reg=_conn_reg, cancel_check=cancellation_requested,
                        )
                    _job_update(job_id, phase="vlm_review", message="Verifying recovery candidates with the configured VLM.")
                    vlm_started = time.perf_counter()
                    vlm_rev_summary = run_automated_vlm_review_on_assets(
                        assets,
                        auto_vlm_review=eff_auto_vlm,
                        gate_mode=eff_gate_mode,
                        min_apply_conf=float(getattr(request, "auto_vlm_min_apply_conf", 0.80) or 0.80),
                        module_type=getattr(request, "module_type", None),
                        cancel_check=lambda _cp=cancel_path: _cp.exists(),
                        site_reference_fn=site_reference_fn,
                        max_candidates=24, budget_seconds=25.0,
                    )
                    vlm_rev_summary["elapsed_seconds"] = round(time.perf_counter() - vlm_started, 3)
                    completed_result["vlm_review_summary"] = vlm_rev_summary
                    if cancellation_requested():
                        raise InferenceCancelled("Inference job cancelled during automated VLM review.")
                except InferenceCancelled:
                    raise
                except Exception as vlm_exc:
                    logging.warning("Automated VLM review phase skipped non-fatally for job %s: %s", job_id, vlm_exc)
                    completed_result["vlm_review_summary"] = {"enabled": True, "skipped_reason": f"error:{type(vlm_exc).__name__}"}
                # Only a genuinely verified secondary proposal reaches the final detection set.
                from .vlm_recovery_stage import retain_verified_recoveries
                completed_result["recovery_verification"] = retain_verified_recoveries(assets)
                if isinstance(completed_result.get("vlm_review_summary"), dict):
                    completed_result["vlm_review_summary"]["recovery_verification"] = completed_result["recovery_verification"]
                if "yolo_obb" in _batch_stages:
                    _batch_stages["after_vlm"] = _batch_snapshot()
                # Rectify exported module boxes separately from model recovery metrics.
                try:
                    from .module_box_normalization import normalize_module_boxes
                    completed_result["module_box_normalization"] = normalize_module_boxes(assets, module_dimension_payload)
                except Exception as box_exc:
                    logging.warning("Module box normalization skipped for job %s: %s", job_id, box_exc)
                _saved_pass1_count = completed_result.get("pass1_detection_count")
                total_detections = _sync_post_yoloe_detection_counters(
                    assets, completed_result,
                    is_hybrid_raw_mode=(mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK),
                )
                if _saved_pass1_count is not None:
                    completed_result["pass1_detection_count"] = _saved_pass1_count
                raw_req_dict = dict_or_empty(existing_job.get("request"))
                batch_geo_cfg = raw_req_dict.get("batch_geojson_compare")
                compare_requested = bool(
                    isinstance(batch_geo_cfg, dict)
                    and bool(batch_geo_cfg.get("auto_add_missed"))
                    and batch_geo_cfg.get("geojson_path")
                    and request.asset_path
                )
                _det_zip_sec = (settings.get().get("DETECTION") or {}) if settings is not None else {}
                eff_create_zip = (
                    bool(request.create_export_zip)
                    if getattr(request, "create_export_zip", None) is not None
                    else bool(_det_zip_sec.get("AutoCreateExportZip", False))
                )
                image_zip_descriptor = None
                image_zip_error = None
                image_zip_metadata = {}
                if image_detection_assets and raw_source_root is not None and eff_create_zip:
                    try:
                        from .export import create_image_detection_zip
                        from .config import load_class_map

                        requested_base = (Path(request.asset_path).stem if request.asset_path
                                          else Path(request.raw_folder_path or "thermal_images").name)
                        safe_base = re.sub(r"[^A-Za-z0-9._ -]+", "_", str(requested_base)).strip(" ._-")[:100]
                        if not safe_base:
                            safe_base = "image_detections"
                        if safe_base.upper() in {"CON", "PRN", "AUX", "NUL",
                                                  *(f"COM{i}" for i in range(1, 10)),
                                                  *(f"LPT{i}" for i in range(1, 10))}:
                            safe_base = "_" + safe_base
                        export_dir = app_home / "projects" / project_id / "exports"
                        export_dir.mkdir(parents=True, exist_ok=True)
                        storage_name = f"{safe_base}_{job_id[:8]}_image_detections.zip"
                        archive_path = export_dir / storage_name
                        image_zip_metadata = {
                            "job_id": job_id, "run_id": run_id, "project_id": project_id,
                            "app_version": _heliorise_app_version,
                            "archive_root_name": safe_base,
                            "inference_mode": mode.value,
                            "source_orthomosaic": Path(request.asset_path).name if request.asset_path else None,
                            "source_images_folder": raw_source_root.name,
                            "module_dimensions_enabled": module_dimensions_enabled,
                            "module_dimensions": module_dimension_payload,
                            "module_dimension_unit": "m",
                            "module_footprints_source": Path(request.module_footprints_path).name if request.module_footprints_path else None,
                            "module_association_enabled": bool(request.module_footprints_path),
                            "option2_policy": ("raw_image_pixel_detections_preserved; mapped detections also represented in primary map; orthomosaic is gap-fill only"
                                               if mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK else "standalone raw-image batch"),
                        }
                        image_zip_result = create_image_detection_zip(
                            image_detection_assets, source_root=raw_source_root,
                            anomaly_output_folder=(raw_manifest or {}).get("anomaly_output_folder"),
                            output_path=archive_path, archive_root_name=safe_base,
                            metadata=image_zip_metadata, class_map=load_class_map(),
                            allowed_anomaly_output_root=self.app_home / "projects" / project_id / "anomaly_images",
                        )
                        export_id = store.register_export(
                            project_id, "image_detection_zip", archive_path, run_id=run_id,
                            job_id=job_id, sha256=image_zip_result["sha256"],
                            metadata={"file_name": f"{safe_base}.zip",
                                      "image_count": image_zip_result["image_count"],
                                      "annotated_image_count": image_zip_result.get("annotated_image_count", 0),
                                      "metadata_inventory_count": image_zip_result.get("metadata_inventory_count", 0),
                                      "detection_count": image_zip_result["detection_count"],
                                      "omitted_image_count": image_zip_result["omitted_image_count"],
                                      "coordinate_space": "image_pixels", **image_zip_metadata},
                        )
                        image_zip_descriptor = {
                            "export_id": export_id, "file_name": f"{safe_base}.zip",
                            "storage_name": storage_name,
                            "download_url": f"/api/v1/detect/{job_id}/export-image-zip",
                            "image_count": image_zip_result["image_count"],
                            "annotated_image_count": image_zip_result.get("annotated_image_count", 0),
                            "metadata_inventory_count": image_zip_result.get("metadata_inventory_count", 0),
                            "detection_count": image_zip_result["detection_count"],
                            "omitted_image_count": image_zip_result["omitted_image_count"],
                            "sha256": image_zip_result["sha256"],
                            "file_size_bytes": image_zip_result["file_size_bytes"],
                        }
                    except Exception as archive_exc:
                        image_zip_error = f"Image-detection ZIP could not be prepared: {type(archive_exc).__name__}: {archive_exc}"
                        logging.exception("Could not create image-detection ZIP for inference job %s", job_id)
                elif image_detection_assets and raw_source_root is not None:
                    requested_base = (Path(request.asset_path).stem if request.asset_path
                                      else Path(request.raw_folder_path or "thermal_images").name)
                    safe_base = re.sub(r"[^A-Za-z0-9._ -]+", "_", str(requested_base)).strip(" ._-")[:100] or "image_detections"
                    image_zip_metadata = {
                        "job_id": job_id, "run_id": run_id, "project_id": project_id,
                        "app_version": _heliorise_app_version,
                        "archive_root_name": safe_base,
                        "inference_mode": mode.value,
                        "source_orthomosaic": Path(request.asset_path).name if request.asset_path else None,
                        "source_images_folder": raw_source_root.name,
                        "module_dimensions_enabled": module_dimensions_enabled,
                        "module_dimensions": module_dimension_payload,
                        "module_dimension_unit": "m",
                        "module_footprints_source": Path(request.module_footprints_path).name if request.module_footprints_path else None,
                        "module_association_enabled": bool(request.module_footprints_path),
                    }
                    image_zip_descriptor = {
                        "on_demand": True,
                        "file_name": f"{safe_base}.zip",
                        "storage_name": None,
                        "download_url": f"/api/v1/detect/{job_id}/export-image-zip",
                        "image_count": len(image_detection_assets),
                        "detection_count": int(total_detections),
                    }
                elif assets and not compare_requested and eff_create_zip:
                    try:
                        from .export import create_orthomosaic_detection_zip
                        from .config import load_class_map

                        if cancellation_requested():
                            raise InferenceCancelled("Inference job cancelled before export.")
                        _job_update(job_id, phase="export", message="Preparing orthomosaic detection export package…")
                        requested_base = Path(request.asset_path).stem if request.asset_path else "orthomosaic_detections"
                        safe_base = re.sub(r"[^A-Za-z0-9._ -]+", "_", str(requested_base)).strip(" ._-")[:100] or "orthomosaic_detections"
                        if safe_base.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
                            safe_base = "_" + safe_base
                        export_dir = app_home / "projects" / project_id / "exports"
                        export_dir.mkdir(parents=True, exist_ok=True)
                        storage_name = f"{safe_base}_{job_id[:8]}_ortho_detections.zip"
                        archive_path = export_dir / storage_name
                        image_zip_metadata = {
                            "job_id": job_id, "run_id": run_id, "project_id": project_id,
                            "app_version": _heliorise_app_version,
                            "archive_root_name": safe_base,
                            "inference_mode": mode.value,
                            "source_orthomosaic": Path(request.asset_path).name if request.asset_path else None,
                            "archive_kind": "orthomosaic_detection_package",
                            "lightweight_batch_export": bool(eff_fast_batch),
                        }
                        def _check_export_cancel() -> None:
                            if cancellation_requested():
                                raise InferenceCancelled("Inference job cancelled during export.")
                        ortho_zip_res = create_orthomosaic_detection_zip(
                            assets,
                            output_path=archive_path,
                            archive_root_name=safe_base,
                            metadata=image_zip_metadata,
                            class_map=load_class_map(),
                            max_crops=(0 if eff_fast_batch else None),
                            include_overview=False,
                            cancel_check=_check_export_cancel,
                        )
                        export_id = store.register_export(
                            project_id, "image_detection_zip", archive_path, run_id=run_id,
                            job_id=job_id, sha256=ortho_zip_res["sha256"],
                            metadata={
                                "file_name": f"{safe_base}.zip",
                                "image_count": ortho_zip_res["image_count"],
                                "annotated_image_count": ortho_zip_res["annotated_image_count"],
                                "detection_count": ortho_zip_res["detection_count"],
                                "coordinate_space": "georeferenced",
                                **image_zip_metadata,
                            },
                        )
                        image_zip_descriptor = {
                            "export_id": export_id,
                            "file_name": f"{safe_base}.zip",
                            "storage_name": storage_name,
                            "download_url": f"/api/v1/detect/{job_id}/export-image-zip",
                            "image_count": ortho_zip_res["image_count"],
                            "annotated_image_count": ortho_zip_res["annotated_image_count"],
                            "metadata_inventory_count": ortho_zip_res["metadata_inventory_count"],
                            "detection_count": ortho_zip_res["detection_count"],
                            "omitted_image_count": ortho_zip_res["omitted_image_count"],
                            "sha256": ortho_zip_res["sha256"],
                            "file_size_bytes": ortho_zip_res["file_size_bytes"],
                            "lightweight_batch_export": bool(eff_fast_batch),
                        }
                    except InferenceCancelled:
                        raise
                    except Exception as archive_exc:
                        image_zip_error = f"Orthomosaic detection ZIP could not be prepared: {type(archive_exc).__name__}: {archive_exc}"
                        logging.exception("Could not create orthomosaic detection ZIP for inference job %s", job_id)
                elif assets and not compare_requested:
                    requested_base = Path(request.asset_path).stem if request.asset_path else "orthomosaic_detections"
                    safe_base = re.sub(r"[^A-Za-z0-9._ -]+", "_", str(requested_base)).strip(" ._-")[:100] or "orthomosaic_detections"
                    image_zip_metadata = {
                        "job_id": job_id, "run_id": run_id, "project_id": project_id,
                        "app_version": _heliorise_app_version,
                        "archive_root_name": safe_base,
                        "inference_mode": mode.value,
                        "source_orthomosaic": Path(request.asset_path).name if request.asset_path else None,
                        "archive_kind": "orthomosaic_detection_package",
                    }
                    image_zip_descriptor = {
                        "on_demand": True,
                        "file_name": f"{safe_base}.zip",
                        "storage_name": None,
                        "download_url": f"/api/v1/detect/{job_id}/export-image-zip",
                        "image_count": len(assets),
                        "detection_count": int(total_detections),
                    }
                if image_detection_assets and raw_source_root is not None:
                    # Keep pixel-space evidence and the source root so review edits can
                    # rebuild the annotated JPEG ZIP instead of leaving a stale first-run archive.
                    completed_result["image_detection_assets"] = image_detection_assets
                    completed_result["image_zip_source_root"] = str(raw_source_root)
                    completed_result["image_zip_metadata"] = image_zip_metadata
                if image_zip_descriptor is not None:
                    completed_result["image_detection_zip"] = image_zip_descriptor
                if image_zip_error:
                    completed_result["image_detection_zip_error"] = image_zip_error
                # Save normalized detections before exposing the run as completed.
                # If persistence fails, the job is marked failed rather than reporting
                # a completed but unrecorded inference run.
                persisted_count = store.persist_inference_result(job_id, completed_result, dispatch_owner=dispatch_owner) if dispatch_owner else store.persist_inference_result(job_id, completed_result)
                completed_result["persisted_detection_count"] = persisted_count
                # CP255-P1-U2 (AUD-25): Non-blocking incremental positive-only VLM corpus capture (Plug-and-Play guarded).
                completed_result["vlm_corpus_collection"] = None if compare_requested else _collect_batch_vlm_corpus_stage(
                    assets,
                    app_home=app_home,
                    project_id=project_id,
                    job_id=job_id,
                    module_type=getattr(request, "module_type", None),
                    conn_reg=_conn_reg,
                )
                # VLM-02: Write 1-click-undoable review_events audit rows for Gate-D Auto-VLM reclassifications & FP rejections.
                _record_auto_vlm_audit_events_stage(store, job_id, assets, completed_result)
                _run_optional_multiscan_reconciliation_stage(
                    store, job_id=job_id, request=request, completed_result=completed_result, dispatch_owner=dispatch_owner
                )
                _run_optional_vlm_macro_stage(
                    store, job_id=job_id, request=request, completed_result=completed_result, conn_reg=_conn_reg
                )
                assets = list(completed_result.get("assets") or assets)
                # VLM-03: Write standalone <site>_reviewed.geojson directly & register as a "geojson" export record.
                georef_assets_for_gj = [a for a in assets if isinstance(a, dict) and a.get("coordinate_space") == "georeferenced"]
                if georef_assets_for_gj:
                    try:
                        from .core.filesystem import atomic_write_json
                        from .core.hashing import sha256_file
                        gj_base_raw = Path(request.asset_path).stem if request.asset_path else f"site_{job_id[:8]}"
                        gj_safe = re.sub(r"[^A-Za-z0-9._ -]+", "_", str(gj_base_raw)).strip(" ._-")[:100] or f"site_{job_id[:8]}"
                        gj_dir = app_home / "projects" / project_id / "exports"
                        gj_dir.mkdir(parents=True, exist_ok=True)
                        gj_path = gj_dir / f"{gj_safe}_{job_id[:8]}_reviewed.geojson"
                        gj_doc = _build_calibrated_inference_geojson(
                            georef_assets_for_gj, app_home=app_home, project_id=project_id
                        )
                        atomic_write_json(gj_path, gj_doc, indent=2, ensure_ascii=False)
                        gj_sha = sha256_file(gj_path)
                        gj_exp_id = store.register_export(
                            project_id,
                            "geojson",
                            gj_path,
                            run_id=run_id,
                            job_id=job_id,
                            sha256=gj_sha,
                            metadata={
                                "file_name": f"{gj_safe}_reviewed.geojson",
                                "feature_count": len(gj_doc.get("features") or []),
                                "excluded_omitted": True,
                                "auto_vlm_reviewed": bool((completed_result.get("vlm_review_summary") or {}).get("reviewed", 0) > 0),
                            },
                        )
                        completed_result["reviewed_geojson_export"] = {
                            "export_id": gj_exp_id,
                            "file_name": f"{gj_safe}_reviewed.geojson",
                            "path": str(gj_path),
                            "sha256": gj_sha,
                            "feature_count": len(gj_doc.get("features") or []),
                        }
                    except Exception:
                        logging.getLogger(__name__).debug("Direct standalone reviewed GeoJSON export registration skipped", exc_info=True)

                # Compact only after successful SQLite persistence. Map-space geometry
                # remains queryable from indexed detection rows; raw-frame polygons move
                # to an atomic sidecar with an inline fallback on write failure.
                from .inference_evidence import compact_inference_result
                completed_result = compact_inference_result(
                    completed_result, app_home, str(project_id), job_id
                )
                # Resource cleanup (RAM cache + gc + CUDA cache) runs strictly in the outer `finally:` after all
                # post-processing, GeoJSON comparison, and final export steps finish.
                failures = [item for item in assets if item.get("status") in {"inference_error", "decode_error", "partial_error"}]
                completed_result["failed_asset_count"] = len(failures)
                if failures and len(failures) == len(assets) and not total_detections:
                    _job_update(job_id, status="failed", phase="failed", message="No asset completed successfully.", result=completed_result, error={"type": "InferenceError", "message": "; ".join(errors) or "All assets failed"})
                    cancel_path.unlink(missing_ok=True)
                    return
                if failures:
                    completed_result["partial_error"] = True
                    _job_update(job_id, status="completed", phase="completed",
                                message="Review required: incomplete inference coverage.", result=completed_result)
                    cancel_path.unlink(missing_ok=True)
                    return
                # HR-78-NONFATAL-ZIP-EXPORT & HR-99-INFER-ZIP-WARN-FIX:
                # Never discard finished, persisted detections or skip batch supersede / email delivery
                # when an optional auto-ZIP export emits a warning.
                if compare_requested:
                    phase = "geojson_compare"
                    try:
                        _job_update(job_id, status="running", phase="geojson_compare",
                                    message="Post-processing complete; comparing GeoJSON annotations.", result=completed_result)
                        from .batch_detect_compare import _filter_geojson_to_raster_bounds, export_batch_site
                        from .missed_geojson_import import import_missed_issues_from_geojson

                        raw_geo_p = Path(str(batch_geo_cfg["geojson_path"]))
                        tif_p = Path(str(request.asset_path))
                        eff_geo_p = (
                            _filter_geojson_to_raster_bounds(
                                raw_geo_p,
                                tif_p,
                                app_home / "cache" / "batch_detect",
                                geojson_crs=batch_geo_cfg.get("geojson_crs"),
                            )
                            if bool(batch_geo_cfg.get("master_geojson"))
                            else raw_geo_p
                        )
                        if eff_geo_p is None:
                            raise RuntimeError(f"Master GeoJSON clipping returned no file path for {tif_p.name}.")
                        cmp_rep = import_missed_issues_from_geojson(
                            _batch_in_progress=True,
                            store=store,
                            app_home=app_home,
                            job_id=job_id,
                            asset_path=str(tif_p),
                            reflectance_map_path=request.reflectance_map_path or None,
                            geojson_path=str(eff_geo_p),
                            geojson_crs=batch_geo_cfg.get("geojson_crs") or None,
                            # HR-60-SAME-CLS: Enforce same-class default & suppress unmatched hard-negative penalty on persistent worker.
                            match_same_class_only=bool(batch_geo_cfg.get("match_same_class_only", True)),
                            include_layout_features=bool(batch_geo_cfg.get("include_layout_features", False)),
                            replace_existing=False,
                            review_geojson_only=bool(batch_geo_cfg.get("review_geojson_only", False)),
                            reward_matched_positives=bool(batch_geo_cfg.get("reward_matched_positives", True)),
                            penalize_unmatched_false_positives=(
                                False
                                if bool(batch_geo_cfg.get("match_same_class_only", True))
                                else bool(batch_geo_cfg.get("penalize_unmatched_false_positives", False))
                            ),
                            exclude_hotspots_from_2x_weight=bool(batch_geo_cfg.get("exclude_hotspots_from_2x_weight", True)),
                            stage_predictions=_batch_stages,
                        )
                        # Batch annotations are authoritative; collect after GeoJSON grading, not before.
                        if _conn_reg is None or _conn_reg.is_enabled("site_vlm_collector"):
                            try:
                                from .vlm_corpus_collector import SiteVLMCorpusCollector
                                collector = SiteVLMCorpusCollector(app_home)
                                cursor = None
                                while True:
                                    page = store.list_detections_page(run_id, limit=500, cursor=cursor, include_retired=False, include_excluded=True)
                                    rows = page.get("items") or []
                                    if rows:
                                        completed_result["vlm_corpus_collection"] = collector.collect_from_assets(
                                            [{"asset_path": str(tif_p), "detections": rows}],
                                            project_id=project_id, job_id=job_id, module_type=getattr(request, "module_type", None), positive_only=True,
                                        )
                                    next_cursor = page.get("next_cursor")
                                    if not page.get("has_more") or not next_cursor or next_cursor == cursor:
                                        break
                                    cursor = next_cursor
                            except Exception:
                                logging.getLogger(__name__).warning("Post-GeoJSON VLM corpus capture failed", exc_info=True)
                        try:
                            from .annotation import deduplicate_reviewed_feedback_keep_latest
                            deduplicate_reviewed_feedback_keep_latest(app_home / "reviewed_missed_issues" / project_id)
                            deduplicate_reviewed_feedback_keep_latest(app_home / "reviewed_confirmed_positives" / project_id)
                        except Exception:
                            logging.getLogger(__name__).debug("Post-compare keep-latest feedback dedup skipped", exc_info=True)
                        phase = "export"
                        _job_update(job_id, status="running", phase=phase, message="Exporting reviewed detections.")
                        site_asset = completed_result["assets"][0]
                        if eff_create_zip:
                            archive = export_batch_site(
                                store, app_home, project_id, str(run_id), job_id, site_asset, tif_p.name,
                                fast_batch_export=eff_fast_batch,
                                issues_sha256=cmp_rep.get("issues_sha256"),
                            )
                            completed_result["image_detection_zip"] = archive
                            active_count = archive["detection_count"]
                        else:
                            live_active_rows = store.list_detections(str(run_id), limit=-1, include_retired=False, include_excluded=False)
                            active_count = len(live_active_rows)
                            safe_site = re.sub(r"[^A-Za-z0-9._ -]+", "_", tif_p.stem).strip(" ._-")[:80] or "site_detections"
                            completed_result["image_detection_zip"] = {
                                "on_demand": True,
                                "file_name": f"{safe_site}.zip",
                                "storage_name": None,
                                "download_url": f"/api/v1/detect/{job_id}/export-image-zip",
                                "detection_count": active_count,
                                "archive_kind": "orthomosaic_detection_package",
                            }
                            if hasattr(store, "supersede_prior_batch_runs_for_asset"):
                                try:
                                    store.supersede_prior_batch_runs_for_asset(
                                        project_id,
                                        str(tif_p),
                                        keep_run_id=str(run_id),
                                        keep_job_id=str(job_id),
                                        exports_dir=app_home / "projects" / project_id / "exports",
                                        keep_export_path=None,
                                        issues_sha256=cmp_rep.get("issues_sha256"),
                                    )
                                except Exception:
                                    logging.getLogger(__name__).debug("Non-fatal supersede cleanup skip", exc_info=True)
                        site_asset["detection_count"] = active_count
                        missed_n = int(cmp_rep.get("imported_missed_count") or 0)
                        matched_n = int(cmp_rep.get("matched_geojson_imported_count") or cmp_rep.get("already_detected_skipped") or 0)
                        completed_result["detection_count"] = completed_result["persisted_detection_count"] = active_count
                        completed_result["batch_geojson_compare_summary"] = {
                            "geojson_path": str(raw_geo_p),
                            "issues_sha256": cmp_rep.get("issues_sha256"),
                            "imported_missed_count": missed_n,
                            "matched_count": matched_n,
                            "strict_detection_metrics": cmp_rep.get("strict_detection_metrics"),
                            "stage_detection_metrics": cmp_rep.get("stage_detection_metrics"),
                            "yoloe_recovery_metrics": cmp_rep.get("yoloe_recovery_metrics"),
                            "already_detected_skipped": int(cmp_rep.get("already_detected_skipped") or 0),
                            "matched_geojson_imported_count": int(cmp_rep.get("matched_geojson_imported_count") or 0),
                            "missed_hotspots_1x_count": int(cmp_rep.get("missed_hotspots_1x_count") or 0),
                            "missed_2x_count": int(cmp_rep.get("missed_2x_count") or 0),
                            "confirmed_true_positive_count": int(cmp_rep.get("confirmed_true_positive_count") or 0),
                            "penalized_false_positive_count": int(cmp_rep.get("penalized_false_positive_count") or 0),
                            "retired_raw_model_detections_count": int(cmp_rep.get("retired_raw_model_detections_count") or 0),
                        }
                        completed_result["batch_feedback"] = _record_batch_feedback_stage(
                            app_home=app_home,
                            project_id=project_id,
                            site_label=Path(tif_p).stem,
                            tif_path=tif_p,
                            geojson_path=raw_geo_p,
                            strict_metrics=cmp_rep.get("strict_detection_metrics"),
                        )
                        _job_update(
                            job_id,
                            status="completed",
                            phase="completed",
                            message=f"Inference & GeoJSON compare completed ({active_count} active · {matched_n} matched · +{missed_n} missed).",
                            result=completed_result,
                        )
                    except Exception as geo_exc:
                        logging.exception("Batch %s failed for job %s", phase, job_id)
                        error_key = "batch_geojson_compare_error" if phase == "geojson_compare" else "image_detection_zip_error"
                        completed_result[error_key] = f"{type(geo_exc).__name__}: {geo_exc}"
                        _job_update(job_id, status="failed", phase=phase,
                                    message=f"Inference finished but {phase} failed.",
                                    error={"type": type(geo_exc).__name__, "message": str(geo_exc)},
                                    result=completed_result)
                        cancel_path.unlink(missing_ok=True)
                        return
                else:
                    if raw_req_dict.get("batch_id") and request.asset_path and hasattr(store, "supersede_prior_batch_runs_for_asset"):
                        try:
                            store.supersede_prior_batch_runs_for_asset(
                                project_id,
                                str(request.asset_path),
                                keep_run_id=str(run_id),
                                keep_job_id=str(job_id),
                                exports_dir=app_home / "projects" / project_id / "exports",
                            )
                        except Exception:
                            logging.getLogger(__name__).debug("Non-fatal batch supersede skip", exc_info=True)
                    done_msg = (
                        f"Inference completed with export warning: {image_zip_error}"
                        if image_zip_error
                        else "Inference completed."
                    )
                    _job_update(job_id, status="completed", phase="completed",
                                message=done_msg, result=completed_result)
                cancel_path.unlink(missing_ok=True)
                try:
                    from . import email_delivery as _mail
                    if _mail.enabled(app_home):
                        queued_full_email = False
                        _email_mod_on = True if _conn_reg is None else _conn_reg.is_enabled("email_delivery")
                        if _email_mod_on and _mail.auto_enabled(app_home):
                            saved = store.get_job(job_id) or {}
                            if saved.get("status") == "completed":
                                _mail.enqueue(
                                    app_home,
                                    job_id,
                                    saved.get("result") or completed_result,
                                    project_id=str(project_id),
                                    store=store,
                                    run_id=str(saved.get("run_id") or run_id),
                                )
                                queued_full_email = True
                        if _email_mod_on and not queued_full_email and _mail.configured(app_home):
                            st_doc = store.get_job_status(job_id) if hasattr(store, "get_job_status") else (store.get_job(job_id) or {})
                            if (st_doc or {}).get("status") == "completed":
                                _mail.enqueue_run_stopped(
                                    app_home,
                                    job_id,
                                    kind="inference",
                                    status="completed",
                                    run_name=Path(str(request.asset_path or "inference")).name,
                                    message=str((st_doc or {}).get("message") or "Inference completed."),
                                )
                except Exception:
                    logging.exception("Could not queue email for completed inference job %s", job_id)
                if _conn_reg is not None:
                    try:
                        _conn_reg.dispatch_event(
                            "detection.completed",
                            {
                                "job_id": str(job_id),
                                "run_id": str(run_id),
                                "project_id": str(project_id),
                                "detection_count": int(total_detections),
                                "asset_count": len(assets),
                            },
                        )
                    except Exception:
                        logging.getLogger(__name__).debug("Connector detection.completed dispatch skipped", exc_info=True)
            except InferenceCancelled as exc:
                cancel_file = app_home / "cache" / "inference_workers" / f"{job_id}.cancel"
                cancel_file.unlink(missing_ok=True)
                _job_update(job_id, status="cancelled", phase="cancelled", message=str(exc),
                            error={"type": "cancelled", "message": str(exc)})
            except Exception as exc:
                _job_update(job_id, status="failed", phase="failed", message="Inference failed.",
                            error={"type": type(exc).__name__, "message": str(exc)})
            finally:
                # HR-66-NO-UNCONDITIONAL-GC: Shut down persistent worker pool & release RAM cache without full GC pauses per site.
                try:
                    _pl = locals().get("pipeline")
                    if _pl is not None and callable(getattr(_pl, "close", None)):
                        _pl.close()
                except Exception:
                    logging.getLogger(__name__).debug("InferencePipeline cleanup skipped", exc_info=True)
                try:
                    from .inference import clear_cached_in_memory_orthomosaic
                    clear_cached_in_memory_orthomosaic()
                except Exception:
                    logging.getLogger(__name__).debug("In-memory orthomosaic cache release skipped", exc_info=True)
