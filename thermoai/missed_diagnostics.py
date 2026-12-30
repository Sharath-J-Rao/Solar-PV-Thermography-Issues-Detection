"""Root-cause diagnostics and raw-image presence verification for missed detections."""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty
import logging

from datetime import datetime, timezone
import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np
from shapely.geometry import Polygon, box

from .config import inference_display_name, load_class_map
from .filesystem import is_link_or_reparse_point, reject_linked_path_components
from .tiling import make_tile_windows

MISSED_DIAGNOSTICS_LOG_NAME = "missed_detections_diagnostics.log"
MISSED_DIAGNOSTICS_JSONL_NAME = "missed_detections_diagnostics.jsonl"


def missed_diagnostics_log_paths(app_home: Path) -> tuple[Path, Path]:
    """Execute missed diagnostics log paths."""
    log_dir = Path(app_home) / "logs"
    return log_dir / MISSED_DIAGNOSTICS_LOG_NAME, log_dir / MISSED_DIAGNOSTICS_JSONL_NAME


def append_missed_diagnostic_logs_batch(app_home: Path, entries: list[dict[str, Any]]) -> str:
    """Durably append a batch of missed-issue diagnostic records in a single file open."""
    if not entries:
        txt_p, _ = missed_diagnostics_log_paths(Path(app_home).expanduser().resolve())
        return str(txt_p)
    home = Path(app_home).expanduser().resolve()
    txt_path, jsonl_path = missed_diagnostics_log_paths(home)
    txt_path.parent.mkdir(parents=True, exist_ok=True)
    if is_link_or_reparse_point(txt_path.parent) or is_link_or_reparse_point(txt_path) or is_link_or_reparse_point(jsonl_path):
        return ""
    jsonl_chunks: list[str] = []
    txt_chunks: list[str] = []
    for entry in entries:
        jsonl_chunks.append(json.dumps(entry, ensure_ascii=False) + "\n")
        ts = entry.get("diagnosed_at_utc") or datetime.now(timezone.utc).isoformat(timespec="seconds")
        det_id = entry.get("detection_id") or "manual"
        cls_disp = entry.get("class_display_name") or entry.get("class_name") or f"class_{entry.get('class_index')}"
        origin = entry.get("origin") or "manual_added"
        reason_code = entry.get("reason_code") or "undetermined"
        summary = entry.get("summary") or ""
        asset_name = Path(str(entry.get("asset_path") or "")).name or "unknown_asset"
        txt_chunks.append(
            f"[{ts}] job={entry.get('job_id')} | asset={asset_name} | id={det_id} | "
            f"origin={origin} | class={cls_disp} | reason={reason_code} | {summary}\n"
        )
    try:
        with jsonl_path.open("a", encoding="utf-8") as jf:
            jf.writelines(jsonl_chunks)
        with txt_path.open("a", encoding="utf-8") as tf:
            tf.writelines(txt_chunks)
    except OSError:
        logging.getLogger(__name__).debug("Non-fatal diagnostic batch log write skip", exc_info=True)
    return str(txt_path)


def append_missed_diagnostic_log(app_home: Path, entry: dict[str, Any]) -> str:
    """Durably append one missed-issue diagnostic record to logs/missed_detections_diagnostics.{log,jsonl}."""
    home = Path(app_home)
    log_dir = home / "logs"
    if is_link_or_reparse_point(home) or (log_dir.exists() and is_link_or_reparse_point(log_dir)):
        return ""
    log_dir.mkdir(parents=True, exist_ok=True)
    reject_linked_path_components(home, log_dir, label="Missed diagnostics log directory")
    txt_path, jsonl_path = missed_diagnostics_log_paths(home)
    if is_link_or_reparse_point(txt_path) or is_link_or_reparse_point(jsonl_path):
        return ""

    ts = str(entry.get("recorded_utc") or entry.get("diagnosed_at_utc") or datetime.now(timezone.utc).isoformat(timespec="seconds"))
    job_id = str(entry.get("job_id") or "-")
    det_id = str(entry.get("detection_id") or "-")
    cls_name = str(entry.get("class_name") or "-")
    src_kind = str(entry.get("origin") or "manual")
    code = str(entry.get("reason_code") or "unknown")
    summary = str(entry.get("reason_summary") or entry.get("summary") or "")
    entry = {**entry, "diagnosed_at_utc": ts, "recorded_utc": ts, "summary": summary, "reason_summary": summary}
    raw_verdict = str(((entry.get("factors") or {}).get("raw_image_check") or {}).get("verdict_summary") or "")
    human_line = (
        f"[{ts}] job={job_id} id={det_id} origin={src_kind} class={cls_name} "
        f"reason={code} | {summary}"
        + (f" | raw_check: {raw_verdict}" if raw_verdict else "")
        + "\n"
    )
    jsonl_line = json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n"
    try:
        with txt_path.open("a", encoding="utf-8") as fh:
            fh.write(human_line)
            fh.flush()
        with jsonl_path.open("a", encoding="utf-8") as jfh:
            jfh.write(jsonl_line)
            jfh.flush()
    except OSError:
        return ""
    return str(txt_path)


def _local_window_contrast(
    asset_path: Path,
    poly_pts: list[list[float]],
    *,
    preopened_reader: tuple[Any, Any, Any] | None = None,
) -> dict[str, Any]:
    """Measure local valid-pixel coverage and luminance/thermal contrast around a polygon."""
    pts = np.asarray(poly_pts, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 3 or not np.isfinite(pts).all():
        return {}
    x0, y0 = float(np.min(pts[:, 0])), float(np.min(pts[:, 1]))
    x1, y1 = float(np.max(pts[:, 0])), float(np.max(pts[:, 1]))
    bw, bh = max(4.0, x1 - x0), max(4.0, y1 - y0)
    pad = max(16, int(round(max(bw, bh) * 1.25)))

    rgb_patch: np.ndarray | None = None
    valid_fraction = 1.0
    wx0, wy0 = max(0, int(math.floor(x0 - pad))), max(0, int(math.floor(y0 - pad)))
    ww, wh = int(math.ceil(x1 + pad)) - wx0, int(math.ceil(y1 + pad)) - wy0

    try:
        from .ingest import inspect_asset
        from .inference import _open_asset_window_reader, _to_rgb_uint8

        if preopened_reader is not None:
            info, read_window, value_range = preopened_reader
            img_w, img_h = int(info.width or 0), int(info.height or 0)
            if img_w > 0 and img_h > 0:
                wx0 = max(0, min(img_w - 1, wx0))
                wy0 = max(0, min(img_h - 1, wy0))
                ww = max(1, min(img_w - wx0, ww))
                wh = max(1, min(img_h - wy0, wh))
                arr, valid = read_window(wx0, wy0, ww, wh)
                valid_arr = np.asarray(valid, dtype=bool)
                valid_fraction = float(np.mean(valid_arr)) if valid_arr.size > 0 else 1.0
                rgb_patch = _to_rgb_uint8(arr, valid, value_range=value_range, channel_first=(info.kind == "raster"))
        else:
            info = inspect_asset(asset_path, calculate_hash=False)
            img_w, img_h = int(info.width or 0), int(info.height or 0)
            if img_w > 0 and img_h > 0:
                wx0 = max(0, min(img_w - 1, wx0))
                wy0 = max(0, min(img_h - 1, wy0))
                ww = max(1, min(img_w - wx0, ww))
                wh = max(1, min(img_h - wy0, wh))
                with _open_asset_window_reader(asset_path, info) as (read_window, value_range):
                    arr, valid = read_window(wx0, wy0, ww, wh)
                    valid_arr = np.asarray(valid, dtype=bool)
                    valid_fraction = float(np.mean(valid_arr)) if valid_arr.size > 0 else 1.0
                    rgb_patch = _to_rgb_uint8(arr, valid, value_range=value_range, channel_first=(info.kind == "raster"))
    except Exception:
        try:
            from PIL import Image
            with Image.open(asset_path) as im:
                img_w, img_h = im.size
                wx0 = max(0, min(img_w - 1, wx0))
                wy0 = max(0, min(img_h - 1, wy0))
                ww = max(1, min(img_w - wx0, ww))
                wh = max(1, min(img_h - wy0, wh))
                raw_crop = im.crop((wx0, wy0, wx0 + ww, wy0 + wh))
                if raw_crop.mode in {"I", "F"} or raw_crop.mode.startswith("I;16"):
                    f_arr = np.asarray(raw_crop, dtype=np.float32)
                    fin_c = f_arr[np.isfinite(f_arr)]
                    if fin_c.size >= 4:
                        lo_v, hi_v = float(np.percentile(fin_c, 2.0)), float(np.percentile(fin_c, 98.0))
                        span_v = max(1e-3, hi_v - lo_v)
                        u8 = np.clip((f_arr - lo_v) * (255.0 / span_v), 0.0, 255.0).astype(np.uint8)
                    else:
                        u8 = np.zeros(f_arr.shape[:2], dtype=np.uint8)
                    rgb_patch = np.stack([u8, u8, u8], axis=-1)
                else:
                    rgb_patch = np.asarray(raw_crop.convert("RGB"), dtype=np.uint8)
        except Exception:
            rgb_patch = None

    if rgb_patch is None or rgb_patch.size < 16:
        return {"valid_fraction": round(valid_fraction, 4)}

    from .radiometry import polygon_mask
    ph, pw = int(rgb_patch.shape[0]), int(rgb_patch.shape[1])
    local_poly = np.column_stack([pts[:, 0] - wx0, pts[:, 1] - wy0])
    try:
        inside_mask = polygon_mask((ph, pw), local_poly)
    except Exception:
        return {"valid_fraction": round(valid_fraction, 4)}

    luma = (
        0.299 * rgb_patch[:, :, 0].astype(np.float32)
        + 0.587 * rgb_patch[:, :, 1].astype(np.float32)
        + 0.114 * rgb_patch[:, :, 2].astype(np.float32)
    ) if rgb_patch.ndim == 3 else rgb_patch.astype(np.float32)
    in_vals = luma[inside_mask]
    out_vals = luma[~inside_mask]
    if in_vals.size < 2 or out_vals.size < 8:
        return {"valid_fraction": round(valid_fraction, 4)}

    in_p92 = float(np.percentile(in_vals, 92.0))
    in_p08 = float(np.percentile(in_vals, 8.0))
    bg_med = float(np.median(out_vals))
    bg_iqr = max(2.5, float(np.percentile(out_vals, 75.0) - np.percentile(out_vals, 25.0)))
    contrast_delta = max(abs(in_p92 - bg_med), abs(bg_med - in_p08))
    snr = contrast_delta / bg_iqr
    return {
        "valid_fraction": round(valid_fraction, 4),
        "contrast_delta_u8": round(contrast_delta, 2),
        "background_iqr_u8": round(bg_iqr, 2),
        "local_snr": round(snr, 2),
        "patch_rgb": rgb_patch,
        "patch_origin": (wx0, wy0),
    }


def _optional_low_conf_model_probe(
    weights_path: str | None,
    patch_rgb: np.ndarray | None,
    patch_origin: tuple[int, int],
    target_poly: Polygon,
    module_type: str,
) -> dict[str, Any] | None:
    """Best-effort low-confidence (0.02) model probe on a local crop when runtime & weights exist."""
    if not weights_path or patch_rgb is None or patch_rgb.ndim != 3:
        return None
    wp = Path(str(weights_path)).expanduser()
    if not wp.is_file():
        return None
    try:
        from .yolo26_obb import YOLO26OBBAdapter, YOLO26OBBConfig
        from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type

        cmap = load_class_map()
        ph, pw = int(patch_rgb.shape[0]), int(patch_rgb.shape[1])
        side = max(320, min(1024, ((max(ph, pw) + 31) // 32) * 32))
        canvas = np.zeros((side, side, 3), dtype=np.uint8)
        ch, cw = min(side, ph), min(side, pw)
        canvas[:ch, :cw] = patch_rgb[:ch, :cw]

        adapter = YOLO26OBBAdapter(YOLO26OBBConfig(imgsz=(side, side), device="cpu"))
        try:
            adapter.build_model(wp, strict_variant=False)
            raw_preds = adapter.predict(canvas, conf=0.02, iou=0.60)
        finally:
            try:
                adapter.close()
            except Exception:
                logging.getLogger(__name__).debug("Low-conf probe adapter cleanup skipped", exc_info=True)
        wx0, wy0 = patch_origin
        norm_mod = normalize_module_type(module_type, allow_mixed=True)
        excluded_names = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_mod, frozenset())

        best_hit: dict[str, Any] | None = None
        for det in raw_preds:
            pts_global = [(float(x) + wx0, float(y) + wy0) for x, y in det.polygon]
            p_det = Polygon(pts_global)
            if not p_det.is_valid or p_det.area <= 0:
                continue
            inter = float(p_det.intersection(target_poly).area)
            if inter <= 0:
                continue
            iou = inter / max(1e-9, float(p_det.area + target_poly.area - inter))
            cont = inter / max(1e-9, min(float(p_det.area), float(target_poly.area)))
            if iou >= 0.12 or cont >= 0.35:
                c_entry = cmap.model_by_index.get(int(det.class_index), {})
                c_name = str(c_entry.get("name") or f"class_{det.class_index}")
                cand = {
                    "probe_class_index": int(det.class_index),
                    "probe_class_name": c_name,
                    "probe_class_display_name": inference_display_name(c_entry) if c_entry else c_name,
                    "probe_confidence": round(float(det.confidence), 4),
                    "probe_iou": round(iou, 3),
                    "excluded_by_module_type": c_name in excluded_names,
                }
                if best_hit is None or cand["probe_confidence"] > best_hit["probe_confidence"]:
                    best_hit = cand
        return best_hit
    except Exception as exc:
        logging.getLogger(__name__).warning("Optional low-confidence model probe failed for %s: %s", wp, exc, exc_info=True)
        return None


def diagnose_missed_issue(
    *,
    app_home: Path,
    store: Any,
    job_id: str,
    detection_id: str,
    asset_path: str | Path,
    polygon: list[list[float]],
    class_index: int,
    class_name: str = "",
    origin: str = "manual_added",
    near_markers: list[dict[str, Any]] | None = None,
    raw_image_check: dict[str, Any] | None = None,
    probe_model: bool = False,
    _batch_ctx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Determine and log why a user-added or GeoJSON-imported defect was missed during inference."""
    now_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cmap = (_batch_ctx.get("cmap") if isinstance(_batch_ctx, dict) else None) or load_class_map()
    cls_entry = cmap.model_by_index.get(int(class_index), {})
    resolved_cls_name = str(class_name or cls_entry.get("name") or f"class_{class_index}")
    resolved_disp_name = inference_display_name(cls_entry) if cls_entry else resolved_cls_name

    job = (_batch_ctx.get("job") if isinstance(_batch_ctx, dict) and _batch_ctx.get("job") is not None else None) or (store.get_job_summary(job_id) or {})
    req = dict_or_empty(job.get("request"))
    res = dict_or_empty(job.get("result"))
    run_id = str(job.get("run_id") or "")

    conf_thresh = float(req.get("conf") if req.get("conf") is not None else 0.25)
    iou_thresh = float(req.get("iou") if req.get("iou") is not None else 0.45)
    module_type = str(req.get("module_type") or res.get("module_type") or "other")
    tile_profile = str(req.get("tile_profile") or "1024x1024")
    try:
        tw_s, th_s = tile_profile.lower().split("x", 1)
        tw, th = max(64, int(tw_s)), max(64, int(th_s))
    except Exception:
        tw, th = 1024, 1024
    overlap = float(req.get("overlap") if req.get("overlap") is not None else 0.20)
    if overlap > 1.0:
        overlap = overlap / 100.0
    nodata_skip = float(req.get("nodata_skip_fraction") if req.get("nodata_skip_fraction") is not None else 0.01)

    source_p = Path(asset_path).expanduser().resolve(strict=False)
    matched_asset: dict[str, Any] = {}
    for a in (res.get("assets") or []):
        if isinstance(a, dict) and str(a.get("asset_path") or ""):
            if Path(str(a["asset_path"])).expanduser().resolve(strict=False) == source_p:
                matched_asset = a
                break
    if not matched_asset and (res.get("assets") or []):
        first_a = res["assets"][0]
        if isinstance(first_a, dict):
            matched_asset = first_a

    width = int(matched_asset.get("width") or 0)
    height = int(matched_asset.get("height") or 0)
    coord_space = str(matched_asset.get("coordinate_space") or "georeferenced")

    poly_obj = Polygon(polygon)
    if not poly_obj.is_valid:
        poly_obj = poly_obj.buffer(0)

    factors: dict[str, Any] = {
        "run_conf_threshold": round(conf_thresh, 3),
        "run_iou_threshold": round(iou_thresh, 3),
        "module_type": module_type,
        "tile_size": [tw, th],
        "tile_overlap": round(overlap, 3),
    }

    crosses_tile_seam = False
    containing_tiles: list[str] = []
    intersecting_tiles: list[str] = []
    if width > tw or height > th:
        try:
            windows = (
                _batch_ctx["windows"]
                if (isinstance(_batch_ctx, dict) and _batch_ctx.get("windows") is not None)
                else make_tile_windows(width, height, overlap_fraction=overlap, tile_width=tw, tile_height=th)
            )
            bx0, by0, bx1, by1 = poly_obj.bounds
            for w in windows:
                if w.x_off > bx1 or (w.x_off + w.width) < bx0 or w.y_off > by1 or (w.y_off + w.height) < by0:
                    continue
                t_box = box(float(w.x_off), float(w.y_off), float(w.x_off + w.width), float(w.y_off + w.height))
                if t_box.intersects(poly_obj):
                    intersecting_tiles.append(w.tile_id)
                    inner_box = box(float(w.x_off + 3), float(w.y_off + 3), float(w.x_off + w.width - 3), float(w.y_off + w.height - 3))
                    if inner_box.covers(poly_obj):
                        containing_tiles.append(w.tile_id)
            crosses_tile_seam = bool(intersecting_tiles and not containing_tiles)
            factors["intersecting_tiles"] = intersecting_tiles[:6]
            factors["fully_containing_tiles"] = containing_tiles[:4]
            factors["crosses_tile_seam"] = crosses_tile_seam
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 309", exc_info=True)

    filtered_by_dims = False
    dims_detail = ""
    if bool(req.get("use_module_dimensions")) and req.get("module_dimensions") and coord_space == "georeferenced":
        try:
            from .inference import _NON_MODULE_SIZED_CLASS_INDICES, _pixel_to_local_metres_matrix
            if int(class_index) not in _NON_MODULE_SIZED_CLASS_INDICES:
                mat = _pixel_to_local_metres_matrix(
                    matched_asset.get("transform"),
                    matched_asset.get("crs_wkt") or matched_asset.get("crs"),
                    width, height,
                )
                if mat is not None:
                    pts_m = np.asarray(polygon, dtype=np.float64) @ mat.T
                    pm = Polygon(pts_m)
                    rect = pm.minimum_rotated_rectangle
                    rc = list(rect.exterior.coords)[:-1]
                    edges = [math.hypot(rc[(k + 1) % len(rc)][0] - rc[k][0], rc[(k + 1) % len(rc)][1] - rc[k][1]) for k in range(len(rc))]
                    edges = [e for e in edges if e > 1e-9]
                    if edges:
                        d_long, d_short, d_area = max(edges), min(edges), float(pm.area)
                        min_ratio = float(req.get("module_min_size_ratio") or 0.60)
                        raw_specs = req.get("module_dimensions") or []
                        specs = []
                        for sp_item in raw_specs:
                            if isinstance(sp_item, dict):
                                wm = float(sp_item.get("width_m") or (float(sp_item.get("length_mm") or 0) / 1000.0))
                                hm = float(sp_item.get("height_m") or (float(sp_item.get("height_mm") or 0) / 1000.0))
                                if wm > 0 and hm > 0:
                                    specs.append((max(wm, hm), min(wm, hm), wm * hm))
                        if specs:
                            meets = any(
                                d_area >= min_ratio * s_area and d_long >= min_ratio * s_long and d_short >= min_ratio * s_short
                                for s_long, s_short, s_area in specs
                            )
                            factors["physical_size_m"] = [round(d_long, 3), round(d_short, 3)]
                            factors["physical_area_m2"] = round(d_area, 3)
                            if not meets:
                                filtered_by_dims = True
                                s0 = specs[0]
                                dims_detail = (
                                    f"Physical footprint ({d_long:.2f}m × {d_short:.2f}m, {d_area:.2f}m²) is smaller than "
                                    f"{min_ratio:.0%} of configured module size ({s0[0]:.2f}m × {s0[1]:.2f}m)."
                                )
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 355", exc_info=True)

    nms_suppressed_by: dict[str, Any] | None = None
    if isinstance(_batch_ctx, dict) and _batch_ctx.get("model_det_entries") is not None:
        entries = _batch_ctx["model_det_entries"]
        if entries:
            # HR-67-DIAG-STRTREE: Use STRtree spatial index (built once per batch) so each missed issue checks O(log N) boxes.
            from .obb import _spatial_candidates, _spatial_index
            spatial = _batch_ctx.get("model_det_spatial")
            if spatial is None:
                spatial = _spatial_index([e[2] for e in entries])
                _batch_ctx["model_det_spatial"] = spatial
            s_tree, s_id_map, s_wkb_map, s_tree_idx = spatial
            cand_positions = (
                sorted(_spatial_candidates(s_tree, s_id_map, s_wkb_map, s_tree_idx, poly_obj, len(entries)))
                if s_tree is not None or (isinstance(s_wkb_map, dict) and "__grid_fallback__" in s_wkb_map)
                else range(len(entries))
            )
            bx0, by0, bx1, by1 = poly_obj.bounds
            for pos_e in cand_positions:
                rid, row, rp, r_bounds, r_area = entries[pos_e]
                if rid == str(detection_id):
                    continue
                if r_bounds[2] < bx0 or r_bounds[0] > bx1 or r_bounds[3] < by0 or r_bounds[1] > by1:
                    continue
                if not rp.intersects(poly_obj):
                    continue
                inter = float(rp.intersection(poly_obj).area)
                iou = inter / max(1e-9, float(r_area + poly_obj.area - inter))
                cont = inter / max(1e-9, min(float(r_area), float(poly_obj.area)))
                if iou >= 0.22 or cont >= 0.50:
                    nms_suppressed_by = {
                        "overlapping_detection_id": rid,
                        "overlapping_class": row.get("class_display_name") or row.get("class_name"),
                        "overlapping_status": "excluded" if row.get("excluded") else row.get("review_status"),
                        "iou": round(iou, 3),
                        "containment": round(cont, 3),
                    }
                    factors["overlapping_model_detection"] = nms_suppressed_by
                    break
    elif run_id and hasattr(store, "list_detections"):
        try:
            all_rows = store.list_detections(run_id, include_retired=True, include_excluded=True)
            for row in all_rows:
                rid = str(row.get("id") or "")
                if not rid or rid == str(detection_id) or rid.startswith("man-"):
                    continue
                r_poly_pts = ((row.get("geometry") or {}).get("polygon") if isinstance(row.get("geometry"), dict) else None) or row.get("polygon")
                if not isinstance(r_poly_pts, list) or len(r_poly_pts) < 3:
                    continue
                rp = Polygon(r_poly_pts)
                if not rp.is_valid or rp.area <= 0 or not rp.intersects(poly_obj):
                    continue
                inter = float(rp.intersection(poly_obj).area)
                iou = inter / max(1e-9, float(rp.area + poly_obj.area - inter))
                cont = inter / max(1e-9, min(float(rp.area), float(poly_obj.area)))
                if iou >= 0.22 or cont >= 0.50:
                    nms_suppressed_by = {
                        "overlapping_detection_id": rid,
                        "overlapping_class": row.get("class_display_name") or row.get("class_name"),
                        "overlapping_status": "excluded" if row.get("excluded") else row.get("review_status"),
                        "iou": round(iou, 3),
                        "containment": round(cont, 3),
                    }
                    factors["overlapping_model_detection"] = nms_suppressed_by
                    break
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 385", exc_info=True)

    _pre_reader = _batch_ctx.get("preopened_reader") if isinstance(_batch_ctx, dict) else None
    contrast_info = _local_window_contrast(source_p, polygon, preopened_reader=_pre_reader) if (_pre_reader is not None or source_p.is_file()) else {}
    patch_rgb = contrast_info.pop("patch_rgb", None)
    patch_origin = contrast_info.pop("patch_origin", (0, 0))
    factors.update(contrast_info)

    probe_hit = None
    if probe_model and patch_rgb is not None:
        weights_p = str(req.get("weights_path") or res.get("weights_path") or "").strip()
        probe_hit = _optional_low_conf_model_probe(weights_p, patch_rgb, patch_origin, poly_obj, module_type)
        if probe_hit:
            factors["model_probe"] = probe_hit

    if raw_image_check:
        factors["raw_image_check"] = {
            "checked_frame_count": raw_image_check.get("checked_frame_count", 0),
            "present_in_raw_images": raw_image_check.get("present_in_raw_images"),
            "max_raw_delta_t_c": raw_image_check.get("max_raw_delta_t_c"),
            "max_raw_detector_conf": raw_image_check.get("max_raw_detector_conf"),
            "verdict_summary": raw_image_check.get("verdict_summary"),
        }

    valid_frac = float(contrast_info.get("valid_fraction", 1.0))
    c_delta = contrast_info.get("contrast_delta_u8")
    c_snr = contrast_info.get("local_snr")

    if valid_frac < max(0.25, nodata_skip * 5.0):
        reason_code = "tile_low_valid_pixel_coverage"
        reason_label = "NoData / Mask Boundary Attenuation"
        summary = f"Local window has low valid-pixel coverage ({valid_frac:.0%} valid) near NoData/orthomosaic edge."
    elif filtered_by_dims:
        reason_code = "filtered_by_module_dimensions"
        reason_label = "Filtered by Module Dimensions"
        summary = dims_detail
    elif probe_hit and probe_hit.get("excluded_by_module_type"):
        reason_code = "suppressed_by_module_technology"
        reason_label = "Suppressed by Module Technology Filter"
        summary = (
            f"Detector predicted '{probe_hit['probe_class_display_name']}' ({probe_hit['probe_confidence']:.1%}), "
            f"which is excluded for {module_type} modules."
        )
    elif probe_hit and float(probe_hit.get("probe_confidence") or 0.0) < conf_thresh:
        reason_code = "low_confidence_below_threshold"
        reason_label = "Below Confidence Threshold"
        summary = (
            f"Detector scored {probe_hit['probe_confidence']:.1%} ({probe_hit['probe_class_display_name']}), "
            f"below the run's {conf_thresh:.1%} confidence threshold."
        )
    elif nms_suppressed_by is not None:
        reason_code = "suppressed_by_nms_or_adjacent_box"
        reason_label = "Overlapped / Merged by NMS"
        summary = (
            f"Overlaps model detection {nms_suppressed_by['overlapping_detection_id']} "
            f"({nms_suppressed_by['overlapping_class']}, status={nms_suppressed_by['overlapping_status']}, "
            f"IoU={nms_suppressed_by['iou']:.2f}, containment={nms_suppressed_by['containment']:.2f})."
        )
    elif crosses_tile_seam:
        reason_code = "tile_boundary_split"
        reason_label = "Split Across Tile Seam"
        t_str = ", ".join(intersecting_tiles[:3])
        summary = f"Issue straddles orthomosaic tile boundary ({t_str}) without full single-tile interior margin."
    elif raw_image_check and raw_image_check.get("checked_frame_count", 0) > 0 and raw_image_check.get("present_in_raw_images") is False:
        reason_code = "not_present_in_covering_raw_images"
        reason_label = "Not Present in Covering Raw Images"
        summary = str(raw_image_check.get("verdict_summary") or "Not thermally elevated in covering raw drone frames (likely orthomosaic seam/reflection artifact).")
    elif raw_image_check and raw_image_check.get("present_in_raw_images") is True and c_delta is not None and float(c_delta) < 11.0:
        reason_code = "raw_frame_present_ortho_attenuated"
        reason_label = "Attenuated by Orthomosaic Blending (Present in Raw)"
        summary = (
            f"Confirmed present in raw drone frame(s) ({raw_image_check.get('verdict_summary')}), "
            f"but attenuated on orthomosaic (Δluma {float(c_delta):.1f}, SNR {float(c_snr or 0):.2f})."
        )
    elif c_delta is not None and (float(c_delta) < 9.5 or float(c_snr or 0.0) < 1.35):
        reason_code = "low_orthomosaic_thermal_contrast"
        reason_label = "Low Orthomosaic Thermal Contrast"
        summary = (
            f"Weak local thermal contrast on orthomosaic (Δluma {float(c_delta):.1f}/255, SNR {float(c_snr or 0):.2f} vs peer ring) "
            "— mosaic blending or subtle ΔT; use 'Check in raw image' to verify raw frames."
        )
    else:
        reason_code = "model_false_negative_queued_for_training"
        reason_label = "Model False Negative (Queued for 2× Retraining)"
        c_note = f" (local Δluma {float(c_delta):.1f}, SNR {float(c_snr or 0):.2f})" if c_delta is not None else ""
        summary = (
            f"Interior tile anomaly{c_note} did not exceed the {conf_thresh:.0%} detector threshold — "
            "synced to Reviewed Missed Issues (2.0× sampling weight) for model retraining."
        )

    log_entry = {
        "diagnosed_at_utc": now_utc,
        "job_id": job_id,
        "run_id": run_id,
        "detection_id": detection_id,
        "origin": origin,
        "asset_path": str(source_p),
        "class_index": int(class_index),
        "class_name": resolved_cls_name,
        "class_display_name": resolved_disp_name,
        "reason_code": reason_code,
        "reason_label": reason_label,
        "summary": summary,
        "factors": factors,
    }
    if isinstance(_batch_ctx, dict) and isinstance(_batch_ctx.get("deferred_logs"), list):
        _batch_ctx["deferred_logs"].append(log_entry)
        log_file = MISSED_DIAGNOSTICS_LOG_NAME
    else:
        log_file = append_missed_diagnostic_log(app_home, log_entry)
    return {
        "reason_code": reason_code,
        "reason_label": reason_label,
        "summary": summary,
        "factors": factors,
        "diagnosed_at_utc": now_utc,
        "log_file": Path(log_file).name if log_file else MISSED_DIAGNOSTICS_LOG_NAME,
    }


def check_issue_in_raw_images(
    *,
    app_home: Path,
    store: Any,
    job_id: str,
    polygon: list[list[float]],
    class_index: int = 1,
    detection_id: str | None = None,
    asset_path: str | None = None,
    raw_folder_path: str | None = None,
    calibration_path: str | None = None,
    calibration_crs: str | None = None,
    probe_model: bool = True,
) -> dict[str, Any]:
    """Verify whether an orthomosaic issue is physically present across covering raw drone images."""
    from .inference import project_ortho_box_to_nearest_raw_frames
    from .inference_paths import discover_raw_image_paths
    from .radiometry import (
        is_mechanical_zero_class,
        measure_raw_frame_temperatures,
        reconcile_multiframe_glare_temperatures,
    )

    job = store.get_job(job_id) or store.get_job_summary(job_id)
    if not job or job.get("kind") != "inference":
        raise ValueError("Select a completed inference job first.")
    req = dict_or_empty(job.get("request"))
    res = dict_or_empty(job.get("result"))

    assets = [a for a in (res.get("assets") or []) if isinstance(a, dict)]
    ortho_asset = None
    if asset_path and str(asset_path).strip():
        tp = Path(str(asset_path)).expanduser().resolve(strict=False)
        for a in assets:
            if str(a.get("asset_path") or "") and Path(str(a["asset_path"])).expanduser().resolve(strict=False) == tp:
                ortho_asset = a
                break
    if ortho_asset is None:
        ortho_asset = next((a for a in assets if a.get("coordinate_space") == "georeferenced"), None)
    if ortho_asset is None:
        raise ValueError("Checking an orthomosaic issue in raw images requires a georeferenced orthomosaic asset.")

    ortho_p = Path(str(ortho_asset["asset_path"])).expanduser().resolve(strict=True)
    reg_attempts = (
        ((res.get("raw_manifest") or {}).get("image_registration") or {}).get("registration_attempts")
        or ((res.get("registration") or {}).get("registration_attempts"))
        or []
    )
    registered_frames = [
        row for row in reg_attempts
        if isinstance(row, dict) and row.get("homography") and row.get("width") and row.get("height")
    ]

    eff_raw_folder = str(raw_folder_path or req.get("raw_folder_path") or res.get("raw_folder_path") or "").strip()
    eff_cal_path = str(calibration_path or req.get("calibration_path") or "").strip() or None
    eff_cal_crs = str(calibration_crs or req.get("calibration_crs") or "").strip() or None

    _near_paths: tuple[str, ...] = ()
    near_markers: tuple[dict[str, Any], ...] = ()
    if registered_frames:
        _near_paths, near_markers = project_ortho_box_to_nearest_raw_frames(polygon, registered_frames, top_k=4, ortho_transform=ortho_asset.get("transform"), ortho_crs=str(ortho_asset.get("crs_wkt") or ortho_asset.get("crs") or "") or None)
        near_markers = tuple(m for m in near_markers if m.get("inside_frame") and m.get("image_path"))

    newly_registered_count = 0
    candidate_raw_total = 0
    if not near_markers and eff_raw_folder:
        raw_files = discover_raw_image_paths(eff_raw_folder)
        candidate_raw_total = len(raw_files)
        if raw_files:
            # HR-61-OPT2-REG-IMPORT: Use OrthomosaicRegistrar with required target_crs and context-manager cleanup
            # to prevent GeoTIFF file-handle leaks on Windows NTFS during on-demand raw-frame checks.
            from .obb import polygon_geometric_centroid
            from .plugins.raw_frame_registration import OrthomosaicRegistrar, embedded_photo_pose, serialize_camera_pose_metadata
            cx_px, cy_px = polygon_geometric_centroid(polygon)
            a, b, c, d_t, e, f = (float(v) for v in ortho_asset["transform"][:6])
            target_mx = a * cx_px + b * cy_px + c
            target_my = d_t * cx_px + e * cy_px + f
            ortho_crs = str(ortho_asset.get("crs_wkt") or ortho_asset.get("crs") or "")

            dynamic_regs: list[dict[str, Any]] = []
            if ortho_crs:
                with OrthomosaicRegistrar(
                    ortho_p,
                    target_crs=ortho_crs,
                    calibration_path=eff_cal_path,
                    calibration_crs=eff_cal_crs,
                    support_image_paths=raw_files[:24],
                ) as registrar:
                    ranked_files: list[tuple[float, Path]] = []
                    unposed_files: list[Path] = []
                    for rf in raw_files:
                        pose = registrar.camera_pose_for(rf) or embedded_photo_pose(rf, ortho_crs)
                        if pose is not None and math.isfinite(float(pose.x)) and math.isfinite(float(pose.y)):
                            ranked_files.append((math.hypot(float(pose.x) - target_mx, float(pose.y) - target_my), rf))
                        else:
                            unposed_files.append(rf)
                    ranked_files.sort(key=lambda item: item[0])
                    shortlist = [rf for _, rf in ranked_files[:12]] + unposed_files[: max(0, 12 - len(ranked_files[:12]))]

                    for rf in shortlist:
                        reg = registrar.register(rf)
                        if reg.status == "registered" and reg.homography and reg.absolute_anchor_verified:
                            iw, ih = 640, 512
                            try:
                                from PIL import Image
                                with Image.open(rf) as im_r:
                                    iw, ih = im_r.size
                            except Exception:
                                logging.getLogger(__name__).debug("Non-fatal fallback reading raw size", exc_info=True)
                            _dyn_pose = registrar.camera_pose_for(rf) or embedded_photo_pose(rf, ortho_crs)
                            dynamic_regs.append({
                                "image": str(rf),
                                "image_path": str(rf),
                                "image_name": rf.name,
                                "ortho_crs": ortho_crs,
                                "ortho_transform": list(ortho_asset["transform"][:6]),
                                **serialize_camera_pose_metadata(_dyn_pose),
                                "status": "registered",
                                "method": reg.method,
                                "homography": [list(r_row) for r_row in reg.homography],
                                "support_polygon": [list(pt) for pt in reg.support_polygon] if reg.support_polygon else None,
                                "absolute_anchor_verified": bool(reg.absolute_anchor_verified),
                                "width": iw,
                                "height": ih,
                                "inliers": reg.inliers,
                                "inlier_ratio": float(reg.inlier_ratio),
                                "median_reprojection_error_px": reg.median_reprojection_error,
                            })
                            newly_registered_count += 1
            if dynamic_regs:
                registered_frames = registered_frames + dynamic_regs
                _near_paths, near_markers = project_ortho_box_to_nearest_raw_frames(polygon, registered_frames, top_k=4, ortho_transform=ortho_asset.get("transform"), ortho_crs=str(ortho_asset.get("crs_wkt") or ortho_asset.get("crs") or "") or None)
                near_markers = tuple(m for m in near_markers if m.get("inside_frame") and m.get("image_path"))

    if not near_markers:
        hint = (
            "Enter or browse to the drone Raw Thermal Images folder in Run Setup (or when prompted) to check raw frames."
            if not eff_raw_folder and not registered_frames
            else f"No covering registered raw drone frame matched this orthomosaic polygon (inspected {candidate_raw_total or len(reg_attempts)} raw image(s))."
        )
        raw_summary = {
            "checked_frame_count": 0,
            "present_in_raw_images": None,
            "newly_registered_frames": newly_registered_count,
            "frame_checks": [],
            "nearest_raw_images": [],
            "raw_image_markers": [],
            "verdict_summary": hint,
        }
        diag = diagnose_missed_issue(
            app_home=app_home, store=store, job_id=job_id,
            detection_id=str(detection_id or "adhoc-check"),
            asset_path=ortho_p, polygon=polygon, class_index=class_index,
            origin="raw_image_verification", raw_image_check=raw_summary, probe_model=probe_model,
        )
        if detection_id and hasattr(store, "update_detection_diagnostics"):
            store.update_detection_diagnostics(job_id, detection_id, {"missed_diagnosis": diag, "raw_image_check": raw_summary})
        return {**raw_summary, "missed_diagnosis": diag}

    weights_p = str(req.get("weights_path") or res.get("weights_path") or "").strip()
    module_type = str(req.get("module_type") or res.get("module_type") or "other")
    is_mech = is_mechanical_zero_class(class_index)

    frame_checks: list[dict[str, Any]] = []
    valid_tm_views: list[dict[str, Any]] = []
    max_dt: float | None = None
    max_det_conf: float | None = None

    for marker in near_markers[:4]:
        r_path = Path(str(marker["image_path"]))
        poly_px = marker.get("polygon_px")
        if not r_path.is_file() or not isinstance(poly_px, list) or len(poly_px) < 3:
            continue
        tm_one: dict[str, Any] = {}
        if not is_mech:
            try:
                tm_res = measure_raw_frame_temperatures(r_path, [{"class_index": class_index, "polygon_px": poly_px}])
                if tm_res and tm_res[0]:
                    tm_one = dict(tm_res[0])
                    if tm_one.get("t_max_c") is not None:
                        valid_tm_views.append(tm_one)
                    if tm_one.get("delta_t_c") is not None:
                        dt_v = float(tm_one["delta_t_c"])
                        max_dt = dt_v if max_dt is None else max(max_dt, dt_v)
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 672", exc_info=True)

        raw_contrast = _local_window_contrast(r_path, poly_px)
        r_patch = raw_contrast.pop("patch_rgb", None)
        r_origin = raw_contrast.pop("patch_origin", (0, 0))
        r_probe = None
        if probe_model and r_patch is not None:
            r_probe = _optional_low_conf_model_probe(weights_p, r_patch, r_origin, Polygon(poly_px), module_type)
            if r_probe and r_probe.get("probe_confidence") is not None:
                pc = float(r_probe["probe_confidence"])
                max_det_conf = pc if max_det_conf is None else max(max_det_conf, pc)

        dt_val = float(tm_one["delta_t_c"]) if tm_one.get("delta_t_c") is not None else None
        p_conf = float(r_probe["probe_confidence"]) if (r_probe and r_probe.get("probe_confidence") is not None) else None
        r_snr = float(raw_contrast.get("local_snr") or 0.0)
        r_du8 = float(raw_contrast.get("contrast_delta_u8") or 0.0)

        present = bool(
            (dt_val is not None and dt_val >= 2.0)
            or (p_conf is not None and p_conf >= 0.08)
            or (r_snr >= 1.75 and r_du8 >= 12.0)
        )
        evidence_bits: list[str] = []
        if dt_val is not None:
            evidence_bits.append(f"ΔT {dt_val:+.1f}°C (Max {float(tm_one.get('t_max_c') or 0):.1f}°C)")
        if p_conf is not None:
            evidence_bits.append(f"detector {p_conf:.0%} ({r_probe['probe_class_display_name']})")
        if not evidence_bits:
            evidence_bits.append(f"visual Δluma {r_du8:.1f}, SNR {r_snr:.2f}")

        frame_checks.append({
            "image_name": r_path.name,
            "image_path": str(r_path),
            "inside_frame": True,
            "marker_px": marker.get("marker_px"),
            "polygon_px": poly_px,
            "present_in_frame": present,
            "t_max_c": tm_one.get("t_max_c"),
            "t_min_c": tm_one.get("t_min_c"),
            "delta_t_c": dt_val,
            "raw_contrast_delta_u8": r_du8,
            "raw_local_snr": r_snr,
            "raw_detector_confidence": p_conf,
            "raw_detector_class": r_probe.get("probe_class_display_name") if r_probe else None,
            "detail": f"{r_path.name}: {'PRESENT' if present else 'no strong thermal signal'} — " + ", ".join(evidence_bits),
        })

    present_frames = [fc for fc in frame_checks if fc["present_in_frame"]]
    overall_present = len(present_frames) > 0
    if overall_present:
        verdict_summary = (
            f"PRESENT in {len(present_frames)}/{len(frame_checks)} covering raw image(s): "
            + " · ".join(fc["detail"] for fc in present_frames[:2])
        )
    else:
        verdict_summary = (
            f"Not thermally elevated across {len(frame_checks)} covering raw image(s) ("
            + ", ".join(fc["image_name"] for fc in frame_checks[:3])
            + ") — likely transient reflection or orthomosaic stitching artifact."
        )

    top4_markers = list(near_markers[:4])
    top4_paths = [str(m["image_path"]) for m in top4_markers if m.get("image_path")]
    reconciled_tm = reconcile_multiframe_glare_temperatures(valid_tm_views) if valid_tm_views else {}

    raw_summary = {
        "checked_frame_count": len(frame_checks),
        "present_frame_count": len(present_frames),
        "present_in_raw_images": overall_present,
        "newly_registered_frames": newly_registered_count,
        "max_raw_delta_t_c": round(max_dt, 2) if max_dt is not None else None,
        "max_raw_detector_conf": round(max_det_conf, 4) if max_det_conf is not None else None,
        "frame_checks": frame_checks,
        "nearest_raw_images": top4_paths,
        "raw_image_markers": top4_markers,
        "verdict_summary": verdict_summary,
        **reconciled_tm,
    }

    diag = diagnose_missed_issue(
        app_home=app_home, store=store, job_id=job_id,
        detection_id=str(detection_id or "adhoc-check"),
        asset_path=ortho_p, polygon=polygon, class_index=class_index,
        origin="raw_image_verification", near_markers=top4_markers,
        raw_image_check=raw_summary, probe_model=probe_model,
    )

    # HR-60-OPT2-WIRE: Record explicit raw-frame miss provenance & marked raw crop whenever covering raw frames
    # fail to detect the verified defect at operational confidence.
    op_conf_thresh = float(req.get("conf") or 0.25)
    if frame_checks and (max_det_conf is None or max_det_conf < op_conf_thresh):
        try:
            from .config import load_class_map as _load_cm_opt2
            from .export import render_single_issue_marked_jpeg as _render_opt2_raw
            from .feedback_manager import record_option2_raw_miss_routing

            chosen_fc = present_frames[0] if present_frames else frame_checks[0]
            raw_src_p = Path(str(chosen_fc["image_path"]))
            cmap_opt2 = _load_cm_opt2()
            cls_info_opt2 = cmap_opt2.model_by_index.get(int(class_index), {})
            cls_name_opt2 = str(cls_info_opt2.get("name") or f"class_{int(class_index)}")
            proj_id_opt2 = str((job or {}).get("project_id") or (store.ensure_default_project() or {}).get("id") or "default")
            det_id_opt2 = str(detection_id or "adhoc-check")
            safe_det_opt2 = re.sub(r"[^A-Za-z0-9._-]+", "_", det_id_opt2)[:64] or "det"
            crop_out_p: Path | None = None
            if raw_src_p.is_file():
                crop_dir = Path(app_home).expanduser().resolve() / "logs" / "option2_raw_miss_crops" / proj_id_opt2
                crop_out_p = crop_dir / f"{safe_det_opt2}__{raw_src_p.stem}_marked_crop.jpg"
                _render_opt2_raw(
                    raw_src_p,
                    {
                        "detection_id": det_id_opt2,
                        "class_index": int(class_index),
                        "polygon_px": chosen_fc.get("polygon_px"),
                        "marker_px": chosen_fc.get("marker_px"),
                        "t_max_c": chosen_fc.get("t_max_c"),
                        "delta_t_c": chosen_fc.get("delta_t_c"),
                    },
                    cmap_opt2,
                    output_path=crop_out_p,
                    crop_to_strip=True,
                    strip_size=512,
                )
            routing_rec = record_option2_raw_miss_routing(
                app_home=Path(app_home),
                project_id=proj_id_opt2,
                detection_id=det_id_opt2,
                raw_image_path=str(raw_src_p),
                class_name=cls_name_opt2,
                crop_path=str(crop_out_p) if crop_out_p is not None else None,
            )
            raw_summary["option2_raw_miss_routing"] = routing_rec
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal Option 2 raw-miss routing skip", exc_info=True)

    if detection_id and hasattr(store, "update_detection_diagnostics"):
        persist_payload: dict[str, Any] = {
            "missed_diagnosis": diag,
            "raw_image_check": {
                "checked_frame_count": len(frame_checks),
                "present_frame_count": len(present_frames),
                "present_in_raw_images": overall_present,
                "verdict_summary": verdict_summary,
                "frame_checks": frame_checks,
            },
            "nearest_raw_images": top4_paths,
            "raw_image_markers": top4_markers,
            **reconciled_tm,
        }
        store.update_detection_diagnostics(job_id, detection_id, persist_payload)

    return {**raw_summary, "missed_diagnosis": diag}
