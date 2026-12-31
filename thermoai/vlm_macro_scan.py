"""HR-98 / HR-130: Two-Level Fast/Deep 5-Class VLM Macro Scanner with Latency Budget & Partial Status.

Implements the CP255 Section 13.6 / 13.8 two-level macro-recovery scanner:
1. Stage 1 — Deterministic vectorized thermal activity pre-screening (`score_macro_window_thermal_activity`)
   over a bounded low-resolution raster overview (`max_side=1280`), ranking active candidate regions by
   row/column band contrast, high-percentile thermal anomaly tail, and valid non-NoData coverage while
   skipping empty collar windows without invoking VLM calls.
2. Stage 2 — Targeted `vlm_strict` (`json_mode=True`) inspection of top-ranked windows under a strict
   configurable latency budget (`fast` mode default 30s target / 45s max synchronous cap; user-triggered
   `deep` mode up to 180s). When the budget expires with remaining candidate windows, the scan stops
   cleanly and reports `status="partial"` (or `"skipped_budget"`) with exact `coverage_pct` and `elapsed_ms`.
3. Stage 3 — Explicit operator approval via `VLMReviewLedger` (`add_vlm_macro_detections`) with annotated
   `preview_data_url` cards; nothing is persisted until approved.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import math
import re
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw
from shapely.geometry import Polygon

from . import ai_provider
from .config import ClassMap, inference_display_name, load_class_map
from .filesystem import (
    is_link_or_reparse_point,
    is_regular_nonsymlink_file,
    reject_linked_path_components,
    resolve_within_root,
)
from .geojson_quality import _polygon_iou
from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type
from .vlm_review import VLMReviewError, VLMReviewLedger, parse_qwen_bbox_2d, strip_vlm_thinking_blocks

logger = logging.getLogger(__name__)

MACRO_CLASS_NAMES: tuple[str, ...] = (
    "string_failure",
    "string_reverse_polarity",
    "tracker_malfunction",
    "table_disorientation",
    "combiner_box_offline",
)

VALID_MACRO_SCAN_MODES: frozenset[str] = frozenset({"fast", "deep"})
FAST_MODE_DEFAULT_BUDGET_S: float = 30.0
FAST_MODE_MAX_SYNC_BUDGET_S: float = 45.0
DEEP_MODE_MAX_BUDGET_S: float = 180.0

_MACRO_COLORS_RGB: dict[str, tuple[int, int, int]] = {
    "string_failure": (239, 68, 68),
    "string_reverse_polarity": (249, 115, 22),
    "tracker_malfunction": (234, 179, 8),
    "table_disorientation": (168, 85, 247),
    "combiner_box_offline": (6, 182, 212),
}


def resolve_allowed_macro_classes(
    *,
    class_map: ClassMap | None = None,
    module_type: str | None = None,
    requested_classes: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Resolve canonical macro class entries from ClassMap while enforcing module-technology exclusions."""
    cmap = class_map or load_class_map()
    excluded: frozenset[str] = frozenset()
    if module_type:
        try:
            norm_mt = normalize_module_type(module_type, allow_mixed=True)
            if norm_mt in {"crystalline_silicon", "thin_film"}:
                excluded = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_mt, frozenset())
        except ValueError:
            excluded = frozenset()

    req_norm = {str(c).strip().casefold() for c in (requested_classes or []) if str(c).strip()}
    allowed: dict[str, dict[str, Any]] = {}
    for m_idx, entry in cmap.model_by_index.items():
        name = str(entry.get("name") or "").strip().casefold()
        if name not in MACRO_CLASS_NAMES or name in excluded:
            continue
        if req_norm and name not in req_norm and str(inference_display_name(entry)).casefold() not in req_norm:
            continue
        allowed[name] = {
            "model_index": int(m_idx),
            "class_id": int(entry["class_id"]),
            "class_name": name,
            "class_display_name": inference_display_name(entry),
        }
    return allowed


def score_macro_window_thermal_activity(crop: Image.Image) -> dict[str, float]:
    """Compute Stage-1 vectorized thermal activity & row/block contrast score in [0.0, 1.0] for candidate ranking."""
    arr = np.asarray(crop.convert("RGB"), dtype=np.float32)
    if arr.size == 0:
        return {"valid_ratio": 0.0, "proposal_score": 0.0, "row_contrast": 0.0, "tail_delta": 0.0}
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    valid_mask = lum > 2.0
    valid_ratio = float(np.mean(valid_mask))
    if valid_ratio < 0.03:
        return {"valid_ratio": round(valid_ratio, 4), "proposal_score": 0.0, "row_contrast": 0.0, "tail_delta": 0.0}
    valid_vals = lum[valid_mask]
    p50 = float(np.percentile(valid_vals, 50.0))
    p98 = float(np.percentile(valid_vals, 98.0))
    tail_norm = min(1.0, max(0.0, (p98 - p50) / 85.0))

    row_means = np.mean(lum, axis=1)
    col_means = np.mean(lum, axis=0)
    row_contrast = float(max(np.std(row_means), np.std(col_means))) / 64.0
    row_norm = min(1.0, max(0.0, row_contrast))

    gx = float(np.mean(np.abs(np.diff(lum, axis=1)))) if lum.shape[1] > 1 else 0.0
    gy = float(np.mean(np.abs(np.diff(lum, axis=0)))) if lum.shape[0] > 1 else 0.0
    grad_norm = min(1.0, max(0.0, (gx + gy) / 40.0))

    raw_score = 0.45 * tail_norm + 0.35 * row_norm + 0.20 * grad_norm
    proposal_score = round(min(1.0, max(0.05, raw_score)), 4)
    return {
        "valid_ratio": round(valid_ratio, 4),
        "proposal_score": proposal_score,
        "row_contrast": round(row_norm, 4),
        "tail_delta": round(tail_norm, 4),
    }


def _resolve_target_asset_for_job(
    store: Any,
    job_id: str,
    *,
    asset_path: str | None = None,
    hosted_data_root: Path | None = None,
) -> dict[str, Any]:
    """Resolve the target orthomosaic/image asset for a completed inference job with run_assets JOIN assets fallback."""
    job = store.get_job(job_id)
    if not isinstance(job, dict) or job.get("kind") != "inference":
        raise VLMReviewError(f"Inference job not found: {job_id}")
    if job.get("status") != "completed" or not job.get("run_id"):
        raise VLMReviewError("VLM Macro Scanner requires a completed inference job.")

    run_id = str(job["run_id"])
    res_doc = job.get("result") if isinstance(job.get("result"), dict) else {}
    assets = [a for a in (res_doc.get("assets") or []) if isinstance(a, dict) and not a.get("detail_only")]

    req_norm = str(Path(asset_path).expanduser().resolve(strict=False)).casefold() if asset_path else ""
    chosen: dict[str, Any] | None = None
    for a in assets:
        ap = str(a.get("asset_path") or a.get("path") or "").strip()
        if not ap:
            continue
        if req_norm:
            if str(Path(ap).expanduser().resolve(strict=False)).casefold() == req_norm:
                chosen = a
                break
        elif a.get("coordinate_space") == "georeferenced":
            chosen = a
            break
    if chosen is None and assets and not req_norm:
        chosen = assets[0]

    db_row: dict[str, Any] | None = None
    if hasattr(store, "connect"):
        try:
            with closing(store.connect()) as conn:
                rows = conn.execute(
                    "SELECT a.id, a.path, a.metadata_json, ra.role "
                    "FROM run_assets ra JOIN assets a ON a.id = ra.asset_id "
                    "WHERE ra.run_id = ? AND ra.retired_at IS NULL "
                    "ORDER BY CASE WHEN ra.role = 'inference_input' THEN 0 ELSE 1 END, a.created_at ASC",
                    (run_id,),
                ).fetchall()
            for r in rows:
                r_dict = dict(r)
                r_path = str(r_dict.get("path") or "").strip()
                if not r_path:
                    continue
                if req_norm:
                    if str(Path(r_path).expanduser().resolve(strict=False)).casefold() == req_norm:
                        db_row = r_dict
                        break
                elif chosen is not None and chosen.get("asset_path"):
                    chosen_norm = str(Path(str(chosen["asset_path"])).expanduser().resolve(strict=False)).casefold()
                    if str(Path(r_path).expanduser().resolve(strict=False)).casefold() == chosen_norm:
                        db_row = r_dict
                        break
                elif db_row is None:
                    db_row = r_dict
        except Exception:
            logger.debug("run_assets JOIN assets fallback probe skipped", exc_info=True)

    resolved_path_str = str(
        (chosen.get("asset_path") or chosen.get("path") if chosen else "")
        or (db_row.get("path") if db_row else "")
        or (asset_path or "")
    ).strip()
    if not resolved_path_str:
        raise VLMReviewError("No source orthomosaic or thermal image is linked to this inference job.")

    cand = Path(resolved_path_str).expanduser()
    if hosted_data_root is not None:
        reject_linked_path_components(hosted_data_root, cand, label="VLM macro scan asset")
        cand = resolve_within_root(hosted_data_root, cand, label="VLM macro scan asset", must_exist=True)
    if is_link_or_reparse_point(cand) or not is_regular_nonsymlink_file(cand):
        raise VLMReviewError("Target orthomosaic/image file is unavailable or unsafe.")
    resolved_file = cand.resolve(strict=True)

    db_meta: dict[str, Any] = {}
    if isinstance(db_row, dict) and db_row.get("metadata_json"):
        try:
            parsed_m = json.loads(str(db_row["metadata_json"]))
            if isinstance(parsed_m, dict):
                db_meta = parsed_m
        except (TypeError, ValueError):
            db_meta = {}
    width = int((chosen or {}).get("width") or db_meta.get("width") or 0)
    height = int((chosen or {}).get("height") or db_meta.get("height") or 0)
    coord_space = str((chosen or {}).get("coordinate_space") or ("georeferenced" if db_meta.get("crs") else "image_pixels"))
    asset_id = str((chosen or {}).get("asset_id") or (db_row or {}).get("id") or "")

    return {
        "job": job,
        "run_id": run_id,
        "project_id": str(job.get("project_id") or ""),
        "asset_id": asset_id,
        "asset_path": str(resolved_file),
        "width": width,
        "height": height,
        "coordinate_space": coord_space,
        "module_type": str((job.get("request") or {}).get("module_type") or res_doc.get("module_type") or "other"),
    }


def _load_macro_overview_rgb(path: Path, *, max_side: int = 1280) -> tuple[Image.Image, int, int]:
    """Load a bounded RGB overview PIL image plus native (width, height) from GeoTIFF or standard image."""
    suf = path.suffix.lower()
    if suf in {".tif", ".tiff", ".btf"}:
        try:
            import rasterio
            from rasterio.enums import Resampling
            with rasterio.open(path) as ds:
                nat_w, nat_h = int(ds.width), int(ds.height)
                scale = min(1.0, float(max_side) / float(max(1, nat_w, nat_h)))
                out_w = max(1, int(round(nat_w * scale)))
                out_h = max(1, int(round(nat_h * scale)))
                idxs = [1, 2, 3] if ds.count >= 3 else [1]
                arr = ds.read(indexes=idxs, out_shape=(len(idxs), out_h, out_w), resampling=Resampling.bilinear, masked=True)
                raw_data = np.asarray(arr.data)
                valid = ~np.ma.getmaskarray(arr) & np.isfinite(raw_data)
                if raw_data.dtype != np.uint8:
                    data_f = raw_data.astype(np.float32)
                    vals = data_f[valid]
                    lo, hi = (np.percentile(vals, (1.0, 99.0)) if vals.size else (0.0, 1.0))
                    if not (math.isfinite(float(lo)) and math.isfinite(float(hi)) and float(hi) > float(lo)):
                        lo, hi = (float(vals.min()), float(vals.max())) if vals.size else (0.0, 1.0)
                    scaled = np.clip((data_f - float(lo)) / max(float(hi) - float(lo), 1e-6) * 255.0, 0, 255).astype(np.uint8)
                else:
                    scaled = raw_data.astype(np.uint8, copy=True)
                scaled[~valid] = 0
                rgb_arr = np.repeat(scaled[0, :, :, None], 3, axis=2) if scaled.shape[0] == 1 else np.transpose(scaled[:3], (1, 2, 0))
                return Image.fromarray(rgb_arr, mode="RGB"), nat_w, nat_h
        except ImportError:
            logger.debug("rasterio unavailable; falling back to PIL for %s", path.name)

    with Image.open(path) as src:
        nat_w, nat_h = src.size
        rgb = src.convert("RGB")
        scale = min(1.0, float(max_side) / float(max(1, nat_w, nat_h)))
        if scale < 1.0:
            rgb = rgb.resize((max(1, int(round(nat_w * scale))), max(1, int(round(nat_h * scale)))), Image.Resampling.BILINEAR)
        else:
            rgb = rgb.copy()
    return rgb, int(nat_w), int(nat_h)


def _encode_pil_jpeg_b64(img: Image.Image, *, quality: int = 86) -> str:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _parse_macro_json_response(raw: str) -> dict[str, Any]:
    """Parse strict JSON object containing a ``detections`` list from a VLM Macro Scanner response."""
    cleaned = strip_vlm_thinking_blocks(str(raw or "")).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise VLMReviewError("VLM Macro Scanner response did not contain a JSON object.")
    try:
        data = json.loads(cleaned[start : end + 1])
    except ValueError as exc:
        raise VLMReviewError(f"VLM Macro Scanner returned invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise VLMReviewError("VLM Macro Scanner response root must be a JSON object.")
    dets = data.get("detections")
    if dets is None and isinstance(data.get("items"), list):
        dets = data["items"]
    if not isinstance(dets, list):
        raise VLMReviewError("VLM Macro Scanner JSON response must contain a 'detections' array.")
    return {"detections": dets}


def _build_macro_windows(img_w: int, img_h: int, *, grid_rows: int, grid_cols: int, overlap: float = 0.15) -> list[tuple[int, int, int, int]]:
    """Build full-overview + overlapping macro crop windows in overview pixel coordinates."""
    rows = max(1, min(4, int(grid_rows)))
    cols = max(1, min(4, int(grid_cols)))
    if rows == 1 and cols == 1:
        return [(0, 0, img_w, img_h)]
    windows: list[tuple[int, int, int, int]] = [(0, 0, img_w, img_h)]
    step_x = img_w / float(cols)
    step_y = img_h / float(rows)
    pad_x = step_x * float(overlap)
    pad_y = step_y * float(overlap)
    for r in range(rows):
        for c in range(cols):
            x0 = max(0, int(math.floor(c * step_x - pad_x)))
            y0 = max(0, int(math.floor(r * step_y - pad_y)))
            x1 = min(img_w, int(math.ceil((c + 1) * step_x + pad_x)))
            y1 = min(img_h, int(math.ceil((r + 1) * step_y + pad_y)))
            if (x1 - x0) >= 64 and (y1 - y0) >= 64:
                windows.append((x0, y0, x1, y1))
    return windows


def _polygon_iou_pts(p1: list[list[float]], p2: list[list[float]]) -> float:
    try:
        g1 = Polygon([(float(x), float(y)) for x, y in p1])
        g2 = Polygon([(float(x), float(y)) for x, y in p2])
        if not (g1.is_valid and g2.is_valid and g1.area > 1e-3 and g2.area > 1e-3):
            return 0.0
        return _polygon_iou(g1, g2)
    except Exception:
        return 0.0


def _render_macro_preview_data_url(
    overview: Image.Image,
    proposals: list[dict[str, Any]],
    *,
    nat_w: int,
    nat_h: int,
) -> str:
    """Render all proposed macro polygons on the overview image as a compact JPEG data URL."""
    canvas = overview.copy().convert("RGB")
    ov_w, ov_h = canvas.size
    sx = float(ov_w) / float(max(1, nat_w))
    sy = float(ov_h) / float(max(1, nat_h))
    draw = ImageDraw.Draw(canvas)
    for idx, prop in enumerate(proposals, start=1):
        poly = prop.get("polygon") or []
        if len(poly) < 3:
            continue
        pts = [(float(pt[0]) * sx, float(pt[1]) * sy) for pt in poly]
        color = _MACRO_COLORS_RGB.get(str(prop.get("class_name") or ""), (34, 211, 238))
        draw.polygon(pts, outline=color)
        for offset in (-1, 1):
            shifted = [(x + offset, y + offset) for x, y in pts]
            draw.polygon(shifted, outline=color)
        lx = max(2, int(min(p[0] for p in pts)))
        ly = max(2, int(min(p[1] for p in pts)) - 14)
        tag = f"#{idx} {prop.get('class_display_name', prop.get('class_name', 'macro'))} {int(round(float(prop.get('confidence', 0.0)) * 100))}%"
        draw.rectangle([lx, ly, min(ov_w - 1, lx + max(60, len(tag) * 6 + 8)), min(ov_h - 1, ly + 13)], fill=(15, 23, 42))
        draw.text((lx + 3, ly + 1), tag, fill=color)
    return "data:image/jpeg;base64," + _encode_pil_jpeg_b64(canvas, quality=84)


def scan_job_for_macro_anomalies(
    *,
    store: Any,
    vlm_review_ledger: VLMReviewLedger | None,
    conversation_id: str,
    job_id: str,
    asset_path: str | None = None,
    classes: list[str] | None = None,
    mode: str = "fast",
    budget_seconds: float | None = None,
    top_k_windows: int = 4,
    grid_rows: int = 1,
    grid_cols: int = 1,
    min_confidence: float = 0.55,
    max_proposals: int = 40,
    instruction: str = "",
    hosted_data_root: Path | None = None,
    vlm_caller: Callable[..., dict[str, Any]] | None = None,
    clock_fn: Callable[[], float] = time.monotonic,
    cancel_event: Any | None = None,
    _target: dict[str, Any] | None = None,
    _existing_detections: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Two-level fast/deep VLM macro anomaly scan with deterministic window ranking, latency budget & honest partial status."""
    t_start = clock_fn()
    norm_mode = str(mode or "fast").strip().casefold()
    if norm_mode not in VALID_MACRO_SCAN_MODES:
        raise VLMReviewError(f"Unsupported macro scan mode {mode!r}; choose 'fast' or 'deep'.")

    if budget_seconds is None:
        eff_budget_s = FAST_MODE_DEFAULT_BUDGET_S if norm_mode == "fast" else DEEP_MODE_MAX_BUDGET_S
    else:
        raw_b = float(budget_seconds)
        if not math.isfinite(raw_b) or raw_b <= 0.0:
            raise VLMReviewError("budget_seconds must be a positive finite number.")
        max_cap = FAST_MODE_MAX_SYNC_BUDGET_S if norm_mode == "fast" else DEEP_MODE_MAX_BUDGET_S
        eff_budget_s = min(max_cap, raw_b)

    # Internal inference workers may supply an already validated, in-memory asset.
    target = dict(_target) if _target is not None else _resolve_target_asset_for_job(
        store, job_id, asset_path=asset_path, hosted_data_root=hosted_data_root
    )
    cmap = load_class_map()
    allowed_map = resolve_allowed_macro_classes(
        class_map=cmap,
        module_type=target["module_type"],
        requested_classes=classes,
    )
    if not allowed_map:
        raise VLMReviewError("No eligible macro PV classes remain after module-technology filtering.")

    overview_img, nat_w, nat_h = _load_macro_overview_rgb(Path(target["asset_path"]), max_side=1280)
    if target["width"] <= 0:
        target["width"] = nat_w
    if target["height"] <= 0:
        target["height"] = nat_h
    ov_w, ov_h = overview_img.size

    existing_rows = _existing_detections if _existing_detections is not None else (
        store.list_detections(target["run_id"], include_retired=False, include_excluded=False)
        if hasattr(store, "list_detections")
        else []
    )
    existing_by_cls: dict[int, list[list[list[float]]]] = {}
    for row in existing_rows:
        if row.get("excluded"):
            continue
        g = row.get("geometry") if isinstance(row.get("geometry"), dict) else {}
        poly = g.get("polygon") or row.get("polygon")
        if isinstance(poly, list) and len(poly) >= 3:
            ci = int(row.get("model_index", row.get("class_index", -1)))
            existing_by_cls.setdefault(ci, []).append([[float(p[0]), float(p[1])] for p in poly])

    eff_rows = max(2, int(grid_rows)) if (norm_mode == "deep" and int(grid_rows) == 1 and int(grid_cols) == 1) else int(grid_rows)
    eff_cols = max(2, int(grid_cols)) if (norm_mode == "deep" and int(grid_rows) == 1 and int(grid_cols) == 1) else int(grid_cols)
    all_windows = _build_macro_windows(ov_w, ov_h, grid_rows=eff_rows, grid_cols=eff_cols)

    scored_windows: list[dict[str, Any]] = []
    skipped_nodata = 0
    for idx_w, bounds_w in enumerate(all_windows):
        crop_w = overview_img.crop(bounds_w)
        act = score_macro_window_thermal_activity(crop_w)
        if act["valid_ratio"] < 0.20 and idx_w > 0:
            skipped_nodata += 1
            continue
        scored_windows.append({
            "index": idx_w,
            "bounds": bounds_w,
            "crop": crop_w,
            "is_overview": idx_w == 0,
            "proposal_score": float(act["proposal_score"]),
            "valid_ratio": float(act["valid_ratio"]),
        })

    overview_entries = [w for w in scored_windows if w["is_overview"]]
    sub_entries = sorted(
        (w for w in scored_windows if not w["is_overview"]),
        key=lambda w: w["proposal_score"],
        reverse=True,
    )
    if norm_mode == "fast":
        cap_k = max(1, min(16, int(top_k_windows)))
        selected_windows = overview_entries + sub_entries[: max(0, cap_k - len(overview_entries))]
    else:
        selected_windows = overview_entries + sub_entries

    total_eligible = len(selected_windows)
    allowed_desc = ", ".join(f"{k} ({v['class_display_name']})" for k, v in allowed_map.items())
    extra_note = f"\nOperator instruction: {instruction.strip()}" if str(instruction or "").strip() else ""
    system_prompt = (
        "You are an expert utility-scale Solar PV Thermography Macro Inspector. "
        "Inspect the thermal orthomosaic overview for large multi-module macro anomalies ONLY from this allowed list: "
        f"{allowed_desc}. "
        "Return strict JSON with schema: "
        '{"detections": [{"class_name": "<one of allowed names>", "bbox_2d": [x1, y1, x2, y2], "confidence": 0.0..1.0, "rationale": "<short visual reason>"}]}. '
        "Coordinates in bbox_2d MUST be normalized integers in [0, 1000] relative to the supplied image (top-left origin). "
        'If no macro anomalies are clearly visible, return {"detections": []}.'
    )

    caller = vlm_caller or (lambda msgs, **kw: ai_provider.chat(msgs, target="vlm_strict", json_mode=True, **kw))
    raw_proposals: list[dict[str, Any]] = []
    model_used = ""
    provider_used = ""
    windows_scanned = 0
    budget_stopped = False

    for win_pos, w_entry in enumerate(selected_windows):
        if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
            budget_stopped = True
            break
        elapsed_so_far = clock_fn() - t_start
        if elapsed_so_far >= eff_budget_s:
            budget_stopped = True
            break
        rem_timeout = max(1.0, eff_budget_s - elapsed_so_far)
        wx0, wy0, wx1, wy1 = w_entry["bounds"]
        crop = w_entry["crop"]
        b64_img = _encode_pil_jpeg_b64(crop, quality=86)
        user_text = (
            f"Macro window {win_pos + 1}/{max(1, total_eligible)} ({crop.size[0]}x{crop.size[1]}px, "
            f"thermal_activity_score={w_entry['proposal_score']:.2f}). "
            f"Identify only clear macro anomalies from [{', '.join(allowed_map.keys())}] with normalized [0..1000] bbox_2d."
            f"{extra_note}"
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}},
                ],
            },
        ]
        reply = caller(messages, max_tokens=1400, temperature=0.1, timeout=rem_timeout)
        windows_scanned += 1
        if not model_used:
            model_used = str(reply.get("model") or reply.get("reported_model") or "")
            provider_used = str(reply.get("provider") or "")
        parsed = _parse_macro_json_response(str(reply.get("content") or ""))
        dets_in = parsed.get("detections") if isinstance(parsed.get("detections"), list) else []

        win_w = float(wx1 - wx0)
        win_h = float(wy1 - wy0)
        scale_x = float(target["width"]) / float(max(1, ov_w))
        scale_y = float(target["height"]) / float(max(1, ov_h))

        for item in dets_in:
            if not isinstance(item, dict):
                continue
            raw_cls = str(item.get("class_name") or item.get("label") or "").strip().casefold()
            cls_info = allowed_map.get(raw_cls)
            if cls_info is None:
                cls_info = next((v for v in allowed_map.values() if v["class_display_name"].casefold() == raw_cls), None)
            if cls_info is None:
                continue
            bbox = parse_qwen_bbox_2d(item.get("bbox_2d") or item.get("bbox"))
            if bbox is None:
                continue
            try:
                conf = float(item.get("confidence", 0.70))
            except (TypeError, ValueError):
                conf = 0.70
            if not math.isfinite(conf) or conf < float(min_confidence):
                continue
            conf = min(0.99, max(0.05, conf))

            ax1 = max(0.0, min(float(target["width"]), (wx0 + (bbox[0] / 1000.0) * win_w) * scale_x))
            ay1 = max(0.0, min(float(target["height"]), (wy0 + (bbox[1] / 1000.0) * win_h) * scale_y))
            ax2 = max(0.0, min(float(target["width"]), (wx0 + (bbox[2] / 1000.0) * win_w) * scale_x))
            ay2 = max(0.0, min(float(target["height"]), (wy0 + (bbox[3] / 1000.0) * win_h) * scale_y))
            if (ax2 - ax1) < 8.0 or (ay2 - ay1) < 8.0:
                continue
            poly_px = [
                [round(ax1, 2), round(ay1, 2)],
                [round(ax2, 2), round(ay1, 2)],
                [round(ax2, 2), round(ay2, 2)],
                [round(ax1, 2), round(ay2, 2)],
            ]
            if any(_polygon_iou_pts(poly_px, ep) >= 0.45 for ep in existing_by_cls.get(cls_info["model_index"], ())):
                continue
            raw_proposals.append({
                "model_index": cls_info["model_index"],
                "class_index": cls_info["model_index"],
                "class_id": cls_info["class_id"],
                "class_name": cls_info["class_name"],
                "class_display_name": cls_info["class_display_name"],
                "confidence": round(conf, 4),
                "proposal_score": float(w_entry["proposal_score"]),
                "polygon": poly_px,
                "bbox_2d_window": bbox,
                "rationale": str(item.get("rationale") or item.get("reason") or "Detected by VLM Macro Scanner")[:500],
                "vlm_model": model_used,
            })

    elapsed_ms = round(max(0.0, (clock_fn() - t_start) * 1000.0), 2)
    if total_eligible == 0:
        scan_status = "completed"
        coverage_pct = 100.0
    elif budget_stopped and windows_scanned == 0:
        scan_status = "skipped_budget"
        coverage_pct = 0.0
    elif budget_stopped and windows_scanned < total_eligible:
        scan_status = "partial"
        coverage_pct = round(100.0 * float(windows_scanned) / float(total_eligible), 2)
    else:
        scan_status = "completed"
        coverage_pct = 100.0
    is_partial = scan_status in {"partial", "skipped_budget"}

    raw_proposals.sort(key=lambda d: (float(d["confidence"]), float(d.get("proposal_score", 0.0))), reverse=True)
    deduped: list[dict[str, Any]] = []
    for cand_p in raw_proposals:
        if any(
            d["model_index"] == cand_p["model_index"] and _polygon_iou_pts(d["polygon"], cand_p["polygon"]) >= 0.45
            for d in deduped
        ):
            continue
        seed = f"{job_id}|{cand_p['model_index']}|{cand_p['polygon'][0]}|{cand_p['polygon'][2]}"
        cand_p["id"] = "vlm-macro-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
        cand_p["macro_scan_mode"] = norm_mode
        cand_p["macro_scan_status"] = scan_status
        cand_p["macro_scan_coverage_pct"] = coverage_pct
        cand_p["macro_scan_elapsed_ms"] = elapsed_ms
        deduped.append(cand_p)
        if len(deduped) >= max(1, min(100, int(max_proposals))):
            break

    preview_url = _render_macro_preview_data_url(
        overview_img, deduped, nat_w=target["width"], nat_h=target["height"]
    ) if _target is None else ""
    pending_actions: list[dict[str, Any]] = []
    if deduped and vlm_review_ledger is not None:
        from .vlm_service import stage_vlm_pending_action
        cls_counts: dict[str, int] = {}
        for item in deduped:
            dn = str(item["class_display_name"])
            cls_counts[dn] = cls_counts.get(dn, 0) + 1
        cls_summary = ", ".join(f"{cnt}x {nm}" for nm, cnt in sorted(cls_counts.items()))
        cov_tag = f" [PARTIAL {coverage_pct:.0f}% coverage]" if is_partial else ""
        staged = stage_vlm_pending_action(
            vlm_review_ledger.path,
            conversation_id=conversation_id,
            tool="add_vlm_macro_detections",
            summary=f"Add {len(deduped)} VLM macro anomaly detection(s) ({cls_summary}){cov_tag} as needs_review",
            arguments={
                "job_id": job_id,
                "asset_id": target["asset_id"],
                "asset_path": target["asset_path"],
                "scan_mode": norm_mode,
                "scan_status": scan_status,
                "coverage_pct": coverage_pct,
                "elapsed_ms": elapsed_ms,
                "detections": deduped,
            },
        )
        staged["title"] = f"VLM Macro Scan Proposal ({len(deduped)} anomaly · {norm_mode})"
        staged["preview_data_url"] = preview_url
        pending_actions.append(staged)

    status_note = (
        f" [Status: {scan_status} · {coverage_pct:.1f}% coverage in {elapsed_ms:.0f} ms — budget {eff_budget_s:g}s reached]"
        if is_partial
        else f" [Status: completed · 100% coverage in {elapsed_ms:.0f} ms]"
    )
    reply_text = (
        f"VLM Macro Scanner ({norm_mode} mode) inspected {windows_scanned}/{total_eligible} ranked window(s) "
        f"(skipped {skipped_nodata} empty/NoData collar window(s)) across {len(allowed_map)} macro class(es) "
        f"and proposed {len(deduped)} candidate anomaly box(es).{status_note} "
        + ("Review the annotated preview and click Approve to persist them." if deduped else "")
    ).strip()

    return {
        "ok": True,
        "status": scan_status,
        "partial": is_partial,
        "mode": norm_mode,
        "budget_seconds": eff_budget_s,
        "elapsed_ms": elapsed_ms,
        "coverage_pct": coverage_pct,
        "job_id": job_id,
        "asset_id": target["asset_id"],
        "asset_path": target["asset_path"],
        "windows_total": len(all_windows),
        "windows_eligible": total_eligible,
        "windows_scanned": windows_scanned,
        "windows_skipped_nodata": skipped_nodata,
        "allowed_classes": list(allowed_map.keys()),
        "proposal_count": len(deduped),
        "proposals": deduped,
        "preview_data_url": preview_url,
        "provider": provider_used,
        "model": model_used,
        "reply": reply_text,
        "pending_actions": pending_actions,
    }


class VLMMacroScannerConnector:
    """Plug-and-Play ``VerifierConnector`` adapter for the HR-98 / HR-130 VLM Macro Scanner."""

    module_id: str = "vlm_macro_scanner"

    def verify_detections(self, candidates: list[dict[str, Any]], context: dict[str, Any]) -> list[dict[str, Any]]:
        """Execute macro anomaly scan via the standard ``VerifierConnector`` protocol."""
        store = context.get("store")
        job_id = str(context.get("job_id") or "").strip()
        if store is None or not job_id:
            return list(candidates or [])
        res = scan_job_for_macro_anomalies(
            store=store,
            vlm_review_ledger=context.get("vlm_review_ledger"),
            conversation_id=str(context.get("conversation_id") or "00000000-0000-4000-8000-000000000098"),
            job_id=job_id,
            mode=str(context.get("mode") or "fast"),
            budget_seconds=context.get("budget_seconds"),
            hosted_data_root=context.get("hosted_data_root"),
            vlm_caller=context.get("vlm_caller"),
        )
        return list(candidates or []) + list(res.get("proposals") or [])

    @staticmethod
    def healthcheck() -> dict[str, Any]:
        """Report distinct ``ready`` vs ``not_configured`` state without invoking network calls."""
        provs = ai_provider.configured_providers(target="vlm_strict")
        if not provs:
            return {"ok": True, "status": "not_configured", "provider_count": 0}
        return {"ok": True, "status": "ready", "provider_count": len(provs), "primary_provider": provs[0].name}
