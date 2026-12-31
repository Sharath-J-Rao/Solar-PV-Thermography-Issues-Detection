"""Independent, budgeted native-resolution VLM missed-module proposals."""
from __future__ import annotations

import hashlib
import json
import uuid
from contextlib import closing
import math
import time
from pathlib import Path

import numpy as np
from PIL import Image

from . import ai_provider
from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type
from .vlm_macro_scan import (
    _resolve_target_asset_for_job, _load_macro_overview_rgb, _encode_pil_jpeg_b64,
    _parse_macro_json_response, _polygon_iou_pts, _render_macro_preview_data_url,
    load_class_map, inference_display_name, parse_qwen_bbox_2d, VLMReviewError,
    score_macro_window_thermal_activity,
)

MICRO_CLASSES = frozenset({
    "hotspot", "diode_failure", "module_failure", "module_reverse_polarity",
    "potential_induced_degradation", "cracked_modules", "single_cell_hotspot",
    "multicell_hotspot", "cell_failure", "shade_induced_module_short_circuit",
    "coldspot", "suspected_hotspot", "junction_box_hot", "full_interior_cell_hot",
    "partial_interior_cell_hot", "full_edge_cell_hot", "partial_edge_cell_hot",
    "substring_short_circuit",
})


def resolve_allowed_micro_classes(*, class_map=None, module_type=None, requested_classes=None):
    """Use canonical classes and exclude technology-incompatible issues."""
    cmap = class_map or load_class_map()
    try:
        technology = normalize_module_type(module_type or "other", allow_mixed=True)
    except ValueError as exc:
        raise VLMReviewError("Unsupported module technology.") from exc
    excluded = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(technology, frozenset())
    requested = {str(c).casefold() for c in (requested_classes or [])}
    result = {}
    for index, entry in cmap.model_by_index.items():
        name = str(entry["name"]).casefold()
        display = inference_display_name(entry)
        if name in MICRO_CLASSES and name not in excluded and (not requested or name in requested or display.casefold() in requested):
            result[name] = dict(model_index=int(index), class_index=int(index), class_id=int(entry["class_id"]),
                                class_name=name, class_display_name=display)
    return result


def _windows(width, height, size=1024, overlap=0.2):
    """Return native-pixel windows, including the outer raster edges."""
    step = max(1, int(size * (1 - overlap)))
    def starts(n):
        return list(range(0, max(0, n - size), step)) + [max(0, n - size)]
    xs, ys = starts(width), starts(height)
    return [(x, y, min(width, x + size), min(height, y + size)) for y in ys for x in xs]


def _raster_crop(ds, bounds):
    """Read only native-resolution pixels and retain nodata masking."""
    from rasterio.windows import Window
    x, y, x2, y2 = bounds
    bands = [1, 2, 3] if ds.count >= 3 else [1]
    arr = ds.read(bands, window=Window(x, y, x2 - x, y2 - y), masked=True)
    data = np.asarray(arr.data)
    valid = ~np.ma.getmaskarray(arr) & np.isfinite(data)
    if float(valid.mean()) < 0.2:
        return None
    if data.dtype != np.uint8:
        lo, hi = np.percentile(data[valid], (1, 99))
        data = np.clip((np.where(valid, data, lo).astype(np.float32) - lo) * 255 / max(float(hi - lo), 1e-6), 0, 255).astype(np.uint8)
    data = np.where(valid, data, 0).astype(np.uint8)
    rgb = np.repeat(data[0, :, :, None], 3, axis=2) if len(bands) == 1 else data.transpose(1, 2, 0)
    return Image.fromarray(rgb)


# Layout containers are not defects. Never suppress a missed defect simply because it lies inside a mapped module.
_LAYOUT_CLASSES = frozenset({0, 12, 13, 14, 15, 29, 34})


class DefectIndex:
    """Spatial grid with bounded insertion for very large polygons and precise overlap checks."""
    def __init__(self, cell_size=512):
        self.cell_size = cell_size
        self.cells = {}
        self.large = []
        self.polygons = []

    def _keys(self, poly):
        try:
            xs, ys = zip(*[(float(p[0]), float(p[1])) for p in poly])
        except (ValueError, TypeError, IndexError):
            return None
        if len(xs) < 3 or not all(map(math.isfinite, (*xs, *ys))):
            return None
        a,b,c,d = (math.floor(v/self.cell_size) for v in (min(xs),min(ys),max(xs),max(ys)))
        if (c-a+1)*(d-b+1)>64:
            return []
        return [(x,y) for x in range(a,c+1) for y in range(b,d+1)]

    def add(self, poly):
        keys = self._keys(poly)
        if keys is None:
            return
        idx = len(self.polygons)
        self.polygons.append(poly)
        if not keys:
            self.large.append(idx)
        for key in keys:
            self.cells.setdefault(key,[]).append(idx)

    def overlaps(self, poly, threshold=.35):
        keys = self._keys(poly)
        if keys is None:
            return False
        ids = range(len(self.polygons)) if not keys else set(self.large).union(*(self.cells.get(k,()) for k in keys))
        return any(_polygon_iou_pts(poly,self.polygons[idx]) >= threshold for idx in ids)


def active_defect_index(conn, run_id, asset_id):
    """Stream only the selected asset's active defect geometry, without a 50k-row result cap."""
    index = DefectIndex()
    rows = conn.execute(
        "SELECT model_index,geometry_json FROM detections WHERE run_id=? AND asset_id=? "
        "AND retired_at IS NULL AND excluded_at IS NULL AND COALESCE(review_status,'') != 'rejected'",
        (run_id,asset_id))
    for cls, geometry in rows:
        if int(cls) not in _LAYOUT_CLASSES:
            try:
                index.add(json.loads(geometry).get("polygon") or [])
            except (ValueError,TypeError,AttributeError):
                continue
    return index


def scan_job_for_micro_anomalies(*, store, vlm_review_ledger, conversation_id, job_id, asset_path=None,
        classes=None, mode="fast", budget_seconds=None, top_k_windows=4, grid_rows=1, grid_cols=1,
        min_confidence=0.55, max_proposals=40, instruction="", hosted_data_root=None,
        vlm_caller=None, clock_fn=time.monotonic, cancel_event=None, _target=None, _existing_detections=None):
    """Scan selected full-resolution tiles, stage review proposals and report actual coverage."""
    start = clock_fn()
    # Direct connector invocations must obey the same training guard as the HTTP route.
    active = getattr(store, "get_latest_active_job_status", None)
    if active and any(active(kind) for kind in ("vlm_training", "training")):
        raise VLMReviewError("Training is active; wait until it completes before recovering missed issues.")
    if not 1 <= int(max_proposals) <= 100 or not math.isfinite(float(min_confidence)) or not 0 <= min_confidence <= 1:
        raise VLMReviewError("Invalid proposal limit or confidence.")
    if mode not in {"fast", "deep"}:
        raise VLMReviewError("Invalid micro scan mode.")
    limit = 45 if mode == "fast" else 180
    budget = min(float(budget_seconds or (30 if mode == "fast" else 180)), limit)
    if not math.isfinite(budget) or budget <= 0:
        raise VLMReviewError("Invalid micro scan budget.")
    # Internal inference workers may supply an already validated, in-memory asset.
    target = dict(_target) if _target is not None else _resolve_target_asset_for_job(store, job_id, asset_path=asset_path, hosted_data_root=hosted_data_root)
    if not target["asset_id"]:
        raise VLMReviewError("Micro scanner requires an asset linked to this completed run.")
    allowed = resolve_allowed_micro_classes(module_type=target["module_type"], requested_classes=classes)
    if not allowed:
        raise VLMReviewError("No eligible single-module classes.")
    def expired():
        return clock_fn() - start >= budget or (cancel_event is not None and cancel_event.is_set())
    path = Path(target["asset_path"])
    from contextlib import ExitStack
    with ExitStack() as stack:
        if path.suffix.lower() in {".tif", ".tiff", ".btf"}:
            import rasterio
            source = stack.enter_context(rasterio.open(path))
            w, h = source.width, source.height
            def crop(bounds):
                return _raster_crop(source, bounds)
        else:
            source = stack.enter_context(Image.open(path))
            w, h = source.size
            def crop(bounds):
                return source.crop(bounds).convert("RGB")
        if target["width"] not in (0, w) or target["height"] not in (0, h):
            raise VLMReviewError("Source dimensions differ from inference coordinates.")
        windows = _windows(w, h)
        # Screen a bounded overview of the whole site before reading native pixels.
        # Retain distributed fallback windows so a coarse overview cannot exclude every small anomaly.
        sample_count = min(len(windows), 24 if mode == "fast" else 96)
        overview, _, _ = _load_macro_overview_rgb(path, max_side=4096)
        ow, oh = overview.size
        sx, sy = ow / w, oh / h
        coarse = []
        for idx, (x, y, x2, y2) in enumerate(windows):
            if expired() or clock_fn()-start > budget * 0.20:
                break
            bounds = (int(x*sx), int(y*sy), max(1, math.ceil(x2*sx)), max(1, math.ceil(y2*sy)))
            if bounds[2]-bounds[0] < 3 or bounds[3]-bounds[1] < 3:
                continue
            activity = score_macro_window_thermal_activity(overview.crop(bounds))
            if activity["valid_ratio"] >= .2:
                coarse.append((activity["proposal_score"], idx))
        coarse.sort(reverse=True)
        selected = [idx for _,idx in coarse[:max(1,sample_count*3//4)]]
        selected += np.linspace(0,len(windows)-1,max(1,sample_count-len(selected)),dtype=int).tolist()
        indices = list(dict.fromkeys(selected))
        ranked: list[tuple[float, tuple[int, int, int, int]]] = []
        for idx in indices:
            if expired() or (ranked and clock_fn()-start > budget * .40):
                break
            bounds = windows[int(idx)]
            tile = crop(bounds)
            if tile is not None:
                activity = score_macro_window_thermal_activity(tile)
                if activity["valid_ratio"] >= 0.2:
                    ranked.append((activity["proposal_score"], bounds))
        ranked.sort(key=lambda item: item[0], reverse=True)
        cap = min(16, max(1, int(top_k_windows))) if mode == "fast" else 32
        if _existing_detections is not None:
            existing = DefectIndex()
            for row in _existing_detections:
                if not row.get("excluded") and int(row.get("class_index", -1)) not in _LAYOUT_CLASSES:
                    existing.add(row.get("polygon") or [])
        elif hasattr(store,"connect"):
            with closing(store.connect()) as conn:
                existing = active_defect_index(conn,target["run_id"],target["asset_id"])
        else:
            existing = DefectIndex()
            for row in store.list_detections(target["run_id"], include_retired=False, include_excluded=False):
                if str(row.get("asset_id") or "") == str(target["asset_id"]) and int(row.get("model_index",-1)) not in _LAYOUT_CLASSES:
                    existing.add((row.get("geometry") or {}).get("polygon") or row.get("polygon") or [])
        proposal_index = DefectIndex()
        caller = vlm_caller or (lambda msgs, **kw: ai_provider.chat(msgs, target="vlm_strict", json_mode=True, **kw))
        proposals, scanned = [], 0
        model = provider = ""
        warning = ""
        for score, bounds in ranked[:cap]:
            if expired():
                break
            tile = crop(bounds)
            if tile is None:
                continue
            query = ("Inspect this native-resolution PV thermal window for visibly distinct single-module or cell anomalies only. "
                     "Ignore healthy modules, background, strings and multi-module faults. Do not infer a defect from color alone. "
                     "Allowed classes: " + ", ".join(allowed) + '. Return JSON {"detections":[{"class_name":"...",'
                     '"bbox_2d":[x1,y1,x2,y2],"confidence":0.0,"rationale":"..."}]}. '
                     "Coordinates are normalized 0-1000 relative to this tile. Return an empty list if uncertain. " + instruction)
            try:
                reply = caller([{"role":"user","content":[{"type":"text","text":query},
                           {"type":"image_url","image_url":{"url":"data:image/jpeg;base64," + _encode_pil_jpeg_b64(tile)}}]}],
                           max_tokens=1200, temperature=0.1, timeout=max(0.1, budget-(clock_fn()-start)))
                if cancel_event is not None and cancel_event.is_set():
                    break
                parsed = _parse_macro_json_response(str(reply.get("content") or ""))
            except (ai_provider.AIProviderError, VLMReviewError, TimeoutError):
                if scanned == 0:
                    raise
                warning = "Scan ended early after a provider or response error."
                break
            scanned += 1
            model, provider = str(reply.get("model") or model), str(reply.get("provider") or provider)
            for item in parsed.get("detections", []) or []:
                if not isinstance(item, dict):
                    continue
                info = allowed.get(str(item.get("class_name") or "").casefold())
                box = parse_qwen_bbox_2d(item.get("bbox_2d"))
                try:
                    conf = float(item["confidence"])
                except (KeyError, ValueError, TypeError):
                    continue
                if not info or box is None or not math.isfinite(conf) or not min_confidence <= conf <= 1:
                    continue
                x, y, x2, y2 = bounds
                a,b,c,d = [max(0,min(1000,float(v))) for v in box]
                a,c = x+a*(x2-x)/1000, x+c*(x2-x)/1000
                b,d = y+b*(y2-y)/1000, y+d*(y2-y)/1000
                if c-a < 3 or d-b < 3 or (c-a)*(d-b) > .5*(x2-x)*(y2-y):
                    continue
                poly = [[a,b],[c,b],[c,d],[a,d]]
                if existing.overlaps(poly):
                    continue
                if proposal_index.overlaps(poly):
                    continue
                seed = f"{job_id}|{target['asset_id']}|{info['model_index']}|{poly}"
                proposal_index.add(poly)
                proposals.append(dict(info, id="vlm-micro-"+hashlib.sha256(seed.encode()).hexdigest()[:16],
                                 confidence=conf, polygon=poly, proposal_score=float(score),
                                 rationale=str(item.get("rationale") or "Micro scan candidate")[:500],
                                 vlm_model=model, review_status="needs_review"))
                if len(proposals) >= max_proposals:
                    break
            if len(proposals) >= max_proposals:
                break
    if cancel_event is not None and cancel_event.is_set():
        proposals = []
        warning = "Scan cancelled; no actions were staged."
    coverage = round(100*scanned/max(1,len(windows)), 2)
    status = "completed" if scanned == len(windows) and not warning else "partial"
    overview.thumbnail((1280,1280))
    preview = _render_macro_preview_data_url(overview, proposals, nat_w=w, nat_h=h) if _target is None else ""
    pending = []
    elapsed = round((clock_fn()-start)*1000,2)
    if proposals and vlm_review_ledger is not None and not (cancel_event is not None and cancel_event.is_set()):
        from .vlm_service import stage_vlm_pending_action
        action = stage_vlm_pending_action(vlm_review_ledger.path, conversation_id=conversation_id,
            tool="add_vlm_micro_detections", summary=f"Add {len(proposals)} VLM micro candidates as needs_review",
            arguments=dict(job_id=job_id, asset_id=target["asset_id"], detections=proposals,
                           scan_mode=mode, scan_status=status, coverage_pct=coverage, elapsed_ms=elapsed))
        action.update(title="Recover Missed Issues — Micro Scan",preview_data_url=preview)
        pending.append(action)
    return dict(ok=True, status=status, partial=status!="completed", mode=mode, coverage_pct=coverage,
                windows_total=len(windows), windows_scanned=scanned, windows_eligible=len(ranked),
                proposal_count=len(proposals), proposals=proposals, pending_actions=pending,
                preview_data_url=preview, job_id=job_id, asset_id=target["asset_id"], provider=provider,
                model=model, elapsed_ms=elapsed, budget_seconds=budget,
                reply=f"Micro scanner inspected {scanned}/{len(windows)} windows; {len(proposals)} candidate(s). Review before accepting. {warning}".strip())


class VLMMicroScannerConnector:
    """Independent verifier connector; no model loading during registration."""
    module_id = "vlm_micro_scanner"

    @staticmethod
    def healthcheck():
        providers = ai_provider.configured_providers(target="vlm_strict")
        return {"ok": True, "status": "ready" if providers else "not_configured"}

    def verify_detections(self, candidates, context):
        if not context.get("store") or not context.get("job_id"):
            return list(candidates or [])
        kwargs = {k: context[k] for k in ("store","job_id","asset_path","mode","budget_seconds",
                  "hosted_data_root","vlm_caller") if k in context}
        kwargs.update(vlm_review_ledger=context.get("vlm_review_ledger"),
                      conversation_id=str(context.get("conversation_id") or uuid.uuid5(uuid.NAMESPACE_URL,str(context["job_id"]))))
        return list(candidates or []) + scan_job_for_micro_anomalies(**kwargs)["proposals"]

