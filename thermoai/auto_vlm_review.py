"""Automated post-inference VLM visual verification, crop encoding, and consensus reconciliation.

Extracted from ``thermoai/inference_job_runner.py`` (REM-01c) to separate VLM 3-panel crop
encoding, provider invocation, and batch verification orchestration from detector pipeline
execution while preserving 100% re-exports in ``thermoai.inference_job_runner``.
"""
from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any


_VLM_HIGH_CONFUSION_CLASSES: frozenset[str] = frozenset({
    "hotspot",
    "diode_failure",
    "substring_short_circuit",
    "module_failure",
    "module_reverse_polarity",
})
_VALID_VLM_ACTIONS: frozenset[str] = frozenset({
    "unchanged",
    "reclassified",
    "rejected_fp",
    "confirmed",
    "uncertain",
})


_VLM_HIERARCHY_ALLOWED_TARGETS: dict[str, frozenset[str]] = {
    "hotspot": frozenset({
        "hotspot", "single_cell_hotspot", "multicell_hotspot", "suspected_hotspot",
        "diode_failure", "substring_short_circuit", "potential_induced_degradation",
        "junction_box_hot", "central_harness_hot", "central_busbar_hot",
        "shade_induced_module_short_circuit", "dirt", "suspected_soiling", "vegetation",
        "shadow", "cracked_modules", "to_be_investigated",
        "cell_failure", "full_interior_cell_hot", "partial_interior_cell_hot",
        "full_edge_cell_hot", "partial_edge_cell_hot", "centre_brace_hot", "end_brace_hot",
    }),
    "cell_failure": frozenset({
        "cell_failure", "hotspot", "single_cell_hotspot", "multicell_hotspot",
        "full_interior_cell_hot", "partial_interior_cell_hot",
        "full_edge_cell_hot", "partial_edge_cell_hot",
        "centre_brace_hot", "end_brace_hot", "to_be_investigated",
        "dirt", "vegetation", "shadow", "cracked_modules",
    }),
    "diode_failure": frozenset({
        "diode_failure", "substring_short_circuit", "module_failure",
        "module_reverse_polarity", "potential_induced_degradation",
        "shade_induced_module_short_circuit", "hotspot", "multicell_hotspot",
        "junction_box_hot", "to_be_investigated",
    }),
    "substring_short_circuit": frozenset({
        "substring_short_circuit", "diode_failure", "module_failure",
        "module_reverse_polarity", "potential_induced_degradation",
        "shade_induced_module_short_circuit", "hotspot", "multicell_hotspot",
        "to_be_investigated",
    }),
    "module_failure": frozenset({
        "module_failure", "module_reverse_polarity", "diode_failure",
        "substring_short_circuit", "potential_induced_degradation",
        "cracked_modules", "missing_module", "misaligned_module",
        "to_be_investigated",
    }),
    "module_reverse_polarity": frozenset({
        "module_reverse_polarity", "module_failure", "diode_failure",
        "substring_short_circuit", "potential_induced_degradation",
        "to_be_investigated",
    }),
    "string_failure": frozenset({
        "string_failure", "string_reverse_polarity", "combiner_box_offline",
        "tracker_malfunction", "table_disorientation", "module_failure",
        "to_be_investigated",
    }),
    "string_reverse_polarity": frozenset({
        "string_reverse_polarity", "string_failure", "combiner_box_offline",
        "to_be_investigated",
    }),
}


def normalize_vlm_technology_context(module_type: str | None) -> str:
    """AUD-07: Normalize PV module technology into thin_film, crystalline_silicon, mixed, or unknown (never guess)."""
    raw = str(module_type or "").strip().casefold()
    if not raw or raw in {"other", "unknown", "none", "auto", "all"}:
        return "unknown"
    if raw in {"mixed", "both", "hybrid"}:
        return "mixed"
    if raw in {"thin_film", "thinfilm", "thin-film", "tf", "cdte", "cigs", "first_solar", "series6"}:
        return "thin_film"
    if raw in {"crystalline_silicon", "crystalline", "c_si", "csi", "poly", "mono", "polycrystalline", "monocrystalline", "silicon"}:
        return "crystalline_silicon"
    try:
        from .module_types import normalize_module_type
        norm = normalize_module_type(raw, allow_mixed=True)
        if norm in {"thin_film", "crystalline_silicon", "mixed"}:
            return norm
    except Exception:
        logging.getLogger(__name__).debug("normalize_module_type fallback to unknown for %r", module_type)
    return "unknown"


def allowed_vlm_reclassification_targets(
    source_class_name: str | None,
    *,
    technology: str = "unknown",
) -> frozenset[str] | None:
    """AUD-06: Return technology-filtered allowed child targets for a parent YOLO class (None = unrestricted)."""
    src = str(source_class_name or "").strip().casefold()
    base = _VLM_HIERARCHY_ALLOWED_TARGETS.get(src)
    if base is None:
        return None
    from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES
    excl = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(technology, frozenset())
    return frozenset(c for c in base if c not in excl)


def _encode_auto_vlm_crop_data_uris(
    asset: dict[str, Any],
    det: dict[str, Any],
    *,
    max_raw_views: int = 2,
) -> list[str]:
    """Extract base64 JPEG data URIs for [ORTHO | RAW #1 | RAW #2] visual context around `det`.

    Tries in-memory cached orthomosaic RGB first (fast 0-disk crop with 3x context & OBB outline),
    then falls back to on-disk `vlm_review.encode_crop_jpeg_bytes`, plus up to `max_raw_views`
    matched raw thermal frames when available.
    """
    import base64 as _b64
    from io import BytesIO as _BytesIO
    import math as _math
    from .filesystem import is_link_or_reparse_point

    uris: list[str] = []
    poly = det.get("polygon")
    if not isinstance(poly, list) or len(poly) < 3:
        return uris

    asset_path = asset.get("asset_path") or asset.get("path")
    ortho_uri: str | None = None
    try:
        from PIL import Image, ImageDraw
        import numpy as np
        from .inference import get_cached_in_memory_orthomosaic

        cached = get_cached_in_memory_orthomosaic(asset_path) if asset_path else None
        if cached is not None and isinstance(cached[0], np.ndarray) and cached[0].ndim == 3:
            rgb = cached[0]
            img_h, img_w = int(rgb.shape[0]), int(rgb.shape[1])
            xs = [float(p[0]) for p in poly]
            ys = [float(p[1]) for p in poly]
            bx0, bx1 = min(xs), max(xs)
            by0, by1 = min(ys), max(ys)
            pad_x = max(32.0, (bx1 - bx0) * 1.0)
            pad_y = max(32.0, (by1 - by0) * 1.0)
            x0 = max(0, int(_math.floor(bx0 - pad_x)))
            y0 = max(0, int(_math.floor(by0 - pad_y)))
            x1 = min(img_w, int(_math.ceil(bx1 + pad_x)))
            y1 = min(img_h, int(_math.ceil(by1 + pad_y)))
            if x1 > x0 + 4 and y1 > y0 + 4:
                crop_img = Image.fromarray(rgb[y0:y1, x0:x1], mode="RGB")
                draw = ImageDraw.Draw(crop_img)
                rel_pts = [(float(p[0]) - x0, float(p[1]) - y0) for p in poly]
                if len(rel_pts) >= 3:
                    draw.polygon(rel_pts, outline=(255, 64, 64))
                if max(crop_img.size) > 768:
                    crop_img.thumbnail((768, 768))
                buf = _BytesIO()
                crop_img.save(buf, format="JPEG", quality=82, optimize=True)
                ortho_uri = "data:image/jpeg;base64," + _b64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        logging.getLogger(__name__).debug("In-memory Auto-VLM crop extraction skipped", exc_info=True)

    if ortho_uri is None and asset_path:
        try:
            from .vlm_review import encode_crop_jpeg_bytes
            jpg_bytes, _bounds = encode_crop_jpeg_bytes(asset_path, {"polygon": poly})
            ortho_uri = "data:image/jpeg;base64," + _b64.b64encode(jpg_bytes).decode("ascii")
        except Exception:
            logging.getLogger(__name__).debug("On-disk Auto-VLM crop extraction skipped for %s", asset_path, exc_info=True)

    if ortho_uri:
        uris.append(ortho_uri)

    raw_sources: list[tuple[str, list[list[float]] | None]] = []
    for ev in (det.get("raw_evidence") or det.get("matched_raw_frames") or []):
        if isinstance(ev, dict):
            rp = ev.get("path") or ev.get("image_path") or ev.get("raw_path")
            rpoly = ev.get("polygon") if isinstance(ev.get("polygon"), list) and len(ev.get("polygon")) >= 3 else None
            if rp:
                raw_sources.append((str(rp), rpoly))
    for rp, rpoly in raw_sources[: max(0, int(max_raw_views))]:
        try:
            from .vlm_review import encode_crop_jpeg_bytes
            if rpoly:
                r_bytes, _ = encode_crop_jpeg_bytes(rp, {"polygon": rpoly})
                uris.append("data:image/jpeg;base64," + _b64.b64encode(r_bytes).decode("ascii"))
            else:
                from PIL import Image
                p_obj = Path(rp)
                if p_obj.is_file() and not is_link_or_reparse_point(p_obj):
                    with Image.open(p_obj) as im:
                        im_rgb = im.convert("RGB")
                        im_rgb.thumbnail((512, 512))
                        buf = _BytesIO()
                        im_rgb.save(buf, format="JPEG", quality=78, optimize=True)
                        uris.append("data:image/jpeg;base64," + _b64.b64encode(buf.getvalue()).decode("ascii"))
        except Exception:
            logging.getLogger(__name__).debug("Raw-view Auto-VLM crop skipped for %s", rp, exc_info=True)

    return uris


def build_default_auto_vlm_verifier(
    *,
    module_type: str | None = None,
    max_candidates: int = 40,
    site_reference_fn: Any = None,
    budget_seconds: float | None = None,
) -> Any:
    """Build a fault-isolated live multimodal Gate-D VLM verifier backed by `ai_provider.chat(target='vlm_strict')`.

    Attaches real base64 JPEG thermal crops ([ORTHO | RAW #1 | RAW #2]) alongside IEC 62446 /
    SenseHawk guidance from `reference/yoloe_thermal_prompts/manifest.json` so the VLM visually
    distinguishes sun glare vs hotspots and diode_failure vs substring_short_circuit.
    """
    import json
    from . import ai_provider
    from .vlm_review import strip_vlm_thinking_blocks
    from .yoloe_pass2 import load_thermal_prompt_manifest

    manifest = load_thermal_prompt_manifest()
    from threading import Lock
    call_counter = [0]
    counter_lock = Lock()
    import time
    deadline = time.monotonic() + float(budget_seconds) if budget_seconds is not None else None
    cap = max(1, min(200, int(max_candidates)))

    def _verifier(asset: dict[str, Any], det: dict[str, Any]) -> dict[str, Any] | None:
        with counter_lock:
            if deadline is not None and time.monotonic() >= deadline:
                return {"_not_run_reason": "Auto VLM time budget reached"}
            if call_counter[0] >= cap:
                return {"_not_run_reason": "Per-job auto VLM cap reached"}
            call_counter[0] += 1
        tech_key = normalize_vlm_technology_context(module_type)
        tech_meta = (manifest.get("technologies") or {}).get(tech_key) or {}
        crop_uris = _encode_auto_vlm_crop_data_uris(asset, det, max_raw_views=2)
        if not crop_uris:
            return {"_not_run_reason": "Current thermal evidence unavailable"}
        references, ref_uris = [], []
        if site_reference_fn is not None:
            # Historical images stay local; do not include them if any configured fallback is remote.
            from urllib.parse import urlsplit
            providers = ai_provider.configured_providers(target="vlm_strict")
            if providers and all(urlsplit(p.base_url).hostname in {"localhost", "127.0.0.1", "::1"} for p in providers):
                try:
                    for reference in site_reference_fn(asset, det):
                        uris = [reference["crop_uri"]] if reference.get("crop_uri") else _encode_auto_vlm_crop_data_uris(reference, reference, max_raw_views=0)
                        if uris:
                            references.append({key: reference[key] for key in ("class_name", "detection_id", "site_id", "scan_id")})
                            ref_uris.append(uris[0])
                except Exception:
                    logging.getLogger(__name__).debug("Site reference retrieval skipped", exc_info=True)
        allowed_children = allowed_vlm_reclassification_targets(str(det.get("class_name") or ""), technology=tech_key)
        prompt_doc = {
            "technology": tech_key,
            "detection_id": det.get("id"),
            "class_index": det.get("class_index"),
            "class_name": det.get("class_name"),
            "raw_yolo_class_name": det.get("raw_yolo_class_name") or det.get("yolo_original_class_name") or det.get("class_name"),
            "confidence": det.get("confidence"),
            "detection_source": det.get("detection_source") or "yolo26_pass1",
            "delta_t_c": det.get("delta_t_c"),
            "t_max_c": det.get("t_max_c"),
            "attached_image_views": len(crop_uris),
            "historical_reference_images": references,
            "iec_severity3_threshold_c": manifest.get("iec_62446_delta_t_severity3_c", 40.0),
            "allowed_target_classes": sorted(allowed_children) if allowed_children is not None else None,
            "reference_classes": [
                item.get("class_name")
                for group in ("priority_1", "priority_2", "priority_3", "iec_classes")
                for item in (tech_meta.get(group) or [])
                if isinstance(item, dict) and item.get("class_name")
            ][:20],
        }
        text_prompt = json.dumps(prompt_doc, ensure_ascii=False, separators=(",", ":"))[:2500]
        if crop_uris:
            user_content: Any = [{"type": "text", "text": text_prompt}] + [
                {"type": "image_url", "image_url": {"url": uri}} for uri in crop_uris + ref_uris
            ]
        else:
            user_content = text_prompt
        messages = [
            {
                "role": "system",
                "content": (
                    "You are HelioRise Solar PV Thermography VLM Reviewer (IEC 62446). "
                    "Inspect the current thermal crop(s) first. Historical reference images follow the current views; they are examples, not evidence of the current defect. "
                    "Reject sun glare/soil false positives as rejected_fp; distinguish diode_failure vs substring_short_circuit. "
                    "Reply strictly with one compact JSON object: "
                    '{"vlm_action":"confirmed|reclassified|rejected_fp|uncertain","target_class_index":int_or_null,'
                    '"confidence":0.0_to_1.0,"uncertain":bool,"rationale":"short reason"}.'
                ),
            },
            {"role": "user", "content": user_content},
        ]
        # Enforce local-only at dispatch as well, even if provider configuration changes.
        local_options = {"local_only": True} if ref_uris else {}
        remaining = 30.0 if deadline is None else deadline - time.monotonic()
        if remaining <= 0:
            return {"_not_run_reason": "Auto VLM time budget reached"}
        resp = ai_provider.chat(messages, max_tokens=220, temperature=0.1, target="vlm_strict", timeout=min(30.0, remaining), **local_options)
        raw_text = strip_vlm_thinking_blocks(str(resp.get("content") or "")).strip()
        parsed: dict[str, Any] = {}
        try:
            parsed = json.loads(raw_text) if raw_text.startswith("{") else {}
        except ValueError:
            s_i, e_i = raw_text.find("{"), raw_text.rfind("}")
            if s_i != -1 and e_i > s_i:
                try:
                    parsed = json.loads(raw_text[s_i : e_i + 1])
                except ValueError:
                    parsed = {}
        if not isinstance(parsed, dict) or not parsed:
            return {"vlm_action": "uncertain", "confidence": 0.0, "uncertain": True, "model": str(resp.get("model") or ""), "rationale": "Unparseable VLM response", "_model_responded": True}
        parsed["model"] = str(resp.get("model") or "")  # Trust provider identity, not generated content.
        parsed["_model_responded"] = True
        parsed["attached_image_views"] = len(crop_uris)
        parsed["site_reference_ids"] = [r["detection_id"] for r in references]
        return parsed

    return _verifier


def run_automated_vlm_review_on_assets(
    assets: list[dict[str, Any]],
    *,
    auto_vlm_review: bool = True,
    gate_mode: str = "smart",
    min_apply_conf: float = 0.80,
    module_type: str | None = None,
    vlm_verifier_fn: Any = None,
    max_concurrency: int = 4,
    max_candidates: int = 40,
    budget_seconds: float | None = None,
    cancel_check: Any = None,
    enforce_hierarchy: bool = True,
    site_reference_fn: Any = None,
) -> dict[str, Any]:
    """VLM-02: Preserve immutable YOLO baseline classes and run guarded auto VLM review before export.

    Fault-isolated: unconfigured providers or runtime VLM errors never fail the detection job.
    """
    from .config import load_class_map
    from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES

    cmap = load_class_map()
    norm_tech = normalize_vlm_technology_context(module_type)
    excluded_for_tech = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_tech, frozenset())
    summary: dict[str, Any] = {
        "enabled": bool(auto_vlm_review),
        "gate_mode": str(gate_mode or "smart"),
        "min_apply_conf": float(min_apply_conf),
        "technology": norm_tech,
        "candidates": 0,
        "reviewed": 0,
        "model_responses": 0,
        "models_used": [],
        "not_reviewed": 0,
        "reclassified": 0,
        "rejected_fp": 0,
        "confirmed": 0,
        "uncertain": 0,
        "skipped_reason": None,
    }

    # Always stamp immutable YOLO original baseline class fields on every detection before any VLM change.
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        for det in asset.get("detections") or []:
            if not isinstance(det, dict):
                continue
            try:
                c_idx = int(det.get("class_index", 0))
                c_name = str(det.get("class_name") or cmap.model_class(c_idx)["name"])
            except Exception:
                c_idx = int(det.get("class_index") or 0)
                c_name = str(det.get("class_name") or f"class_{c_idx}")
            if det.get("yolo_original_class_index") is None:
                det["yolo_original_class_index"] = c_idx
            if not det.get("yolo_original_class_name"):
                det["yolo_original_class_name"] = c_name
            # Independent proposals must not masquerade as original YOLO training detections.
            if not str(det.get("detection_source") or "").startswith("vlm_"):
                if det.get("raw_yolo_class_index") is None:
                    det["raw_yolo_class_index"] = det["yolo_original_class_index"]
                if not det.get("raw_yolo_class_name"):
                    det["raw_yolo_class_name"] = det["yolo_original_class_name"]
            if not det.get("module_technology"):
                det["module_technology"] = norm_tech
            det.setdefault("vlm_reviewed", False)
            det.setdefault("vlm_changed", False)
            det.setdefault("vlm_action", "unchanged")

    if not auto_vlm_review:
        summary["skipped_reason"] = "disabled_by_request"
        return summary

    if not callable(vlm_verifier_fn):
        try:
            from . import ai_provider
            if not ai_provider.configured_vlm_only_providers():
                summary["skipped_reason"] = "vlm_provider_not_configured"
                return summary
            vlm_verifier_fn = build_default_auto_vlm_verifier(module_type=module_type, site_reference_fn=site_reference_fn, max_candidates=max_candidates, budget_seconds=budget_seconds)
        except Exception as exc:
            summary["skipped_reason"] = f"vlm_provider_check_error:{type(exc).__name__}"
            return summary

    flagged_pairs: list[tuple[dict[str, Any], dict[str, Any], str]] = []
    eff_gate = str(gate_mode or "smart").strip().casefold()
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        for det in asset.get("detections") or []:
            if not isinstance(det, dict) or det.get("excluded"):
                continue
            conf = float(det.get("confidence") or 0.0)
            c_name = str(det.get("class_name") or "")
            in_doubtful_queue = (0.20 <= conf <= 0.55) or (str(det.get("detection_source") or "") in {"yoloe_pass2", "vlm_micro_scan", "vlm_macro_scan"})
            raw_dt = det.get("delta_t_c") if det.get("delta_t_c") is not None else det.get("delta_t")
            try:
                low_dt_mismatch = (c_name == "diode_failure" and raw_dt is not None and float(raw_dt) < 4.0)
            except (TypeError, ValueError):
                low_dt_mismatch = False
            if eff_gate == "all":
                is_flagged = True
            elif eff_gate == "doubtful_only":
                is_flagged = in_doubtful_queue
            else:
                is_flagged = in_doubtful_queue or (c_name in _VLM_HIGH_CONFUSION_CLASSES) or low_dt_mismatch
            if is_flagged:
                flagged_pairs.append((asset, det, c_name))

    # Prioritize the independent recovery candidates before low-confidence baseline review.
    flagged_pairs.sort(key=lambda row: (str(row[1].get("detection_source") or "") in {"vlm_micro_scan", "vlm_macro_scan", "yoloe_pass2"}, float(row[1].get("confidence") or 0)), reverse=True)
    summary["candidates"] = len(flagged_pairs)
    if not flagged_pairs:
        return summary

    def _eval_one(pair: tuple[dict[str, Any], dict[str, Any], str]) -> tuple[dict[str, Any] | None, str | None]:
        if callable(cancel_check) and cancel_check():
            return None, "cancelled"
        a_obj, d_obj, _cn = pair
        try:
            v_res = vlm_verifier_fn(a_obj, d_obj)
            return (v_res if isinstance(v_res, dict) else None), None
        except Exception as exc:
            return None, f"VLM review skipped ({type(exc).__name__})"

    workers = max(1, min(8, int(max_concurrency or 1), len(flagged_pairs)))
    if workers <= 1:
        verdict_results = [_eval_one(p) for p in flagged_pairs]
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="heliorise-vlm") as vlm_pool:
            verdict_results = list(vlm_pool.map(_eval_one, flagged_pairs))

    for (asset, det, c_name), (verdict, err_msg) in zip(flagged_pairs, verdict_results):
        if err_msg == "cancelled":
            break
        if err_msg is not None:
            det["vlm_reviewed"] = False
            det["vlm_rationale"] = err_msg
            summary["not_reviewed"] += 1
            continue
        if not isinstance(verdict, dict):
            summary["not_reviewed"] += 1
            continue
        if verdict.get("_not_run_reason"):
            det["vlm_reviewed"] = False
            det["vlm_rationale"] = str(verdict["_not_run_reason"])
            summary["not_reviewed"] += 1
            continue
        v_action = str(verdict.get("vlm_action") or verdict.get("action") or "unchanged").strip().casefold()
        if v_action not in _VALID_VLM_ACTIONS:
            v_action = "uncertain"
        raw_v_conf = verdict.get("confidence") if verdict.get("confidence") is not None else verdict.get("vlm_confidence")
        try:
            v_conf = 0.0 if isinstance(raw_v_conf, bool) else float(raw_v_conf if raw_v_conf is not None else 0.0)
        except (TypeError, ValueError):
            v_conf = 0.0
        v_uncertain = bool(verdict.get("uncertain", False))
        if not math.isfinite(v_conf):
            v_conf = 0.0
            v_uncertain = True
        v_model = str(verdict.get("model") or verdict.get("vlm_model") or "")
        v_rationale = str(verdict.get("rationale") or verdict.get("vlm_rationale") or "")[:400]
        det["vlm_reviewed"] = True
        det["vlm_confidence"] = round(max(0.0, min(1.0, v_conf)), 4)
        det["vlm_model"] = v_model
        det["vlm_rationale"] = v_rationale
        if verdict.get("site_reference_ids"):
            det["vlm_site_reference_ids"] = list(verdict["site_reference_ids"])[:2]
        summary["reviewed"] += 1
        if verdict.get("_model_responded") is True:
            summary["model_responses"] += 1
            if v_model and v_model not in summary["models_used"]:
                summary["models_used"].append(v_model)

        orig_name = str(det.get("yolo_original_class_name") or c_name)
        if v_uncertain or v_conf < float(min_apply_conf):
            det["vlm_action"] = "uncertain"
            det["vlm_changed"] = False
            det["vlm_change_summary"] = "Needs review (low VLM confidence)"
            det["review_status"] = "needs_review"
            summary["uncertain"] += 1
        elif v_action == "rejected_fp":
            det["vlm_action"] = "rejected_fp"
            det["vlm_changed"] = True
            det["excluded"] = True
            det["review_status"] = "rejected"
            det["vlm_change_summary"] = f"Rejected: {v_rationale[:80] or 'false positive'}"
            summary["rejected_fp"] += 1
        elif v_action == "reclassified" and verdict.get("target_class_index") is not None:
            raw_tgt = verdict["target_class_index"]
            tgt_info = None
            tgt_idx = -1
            if not isinstance(raw_tgt, bool):
                try:
                    tgt_idx = int(raw_tgt)
                    tgt_info = cmap.model_by_index.get(tgt_idx)
                except (TypeError, ValueError):
                    tgt_info = None
            if tgt_info is None:
                det["vlm_action"] = "uncertain"
                det["vlm_changed"] = False
                det["vlm_change_summary"] = f"Ignored invalid VLM class index {raw_tgt!r}"
                det["review_status"] = "needs_review"
                summary["uncertain"] += 1
                continue
            tgt_name = str(tgt_info["name"])
            allowed_targets = (
                allowed_vlm_reclassification_targets(orig_name, technology=norm_tech)
                if enforce_hierarchy
                else None
            )
            if tgt_name in excluded_for_tech:
                det["vlm_action"] = "uncertain"
                det["vlm_changed"] = False
                det["vlm_change_summary"] = f"Blocked tech-excluded class {tgt_name}"
                det["review_status"] = "needs_review"
                summary["uncertain"] += 1
            elif allowed_targets is not None and tgt_name not in allowed_targets:
                det["vlm_action"] = "uncertain"
                det["vlm_changed"] = False
                det["vlm_change_summary"] = f"Blocked out-of-hierarchy reclassification {orig_name} -> {tgt_name}"
                det["review_status"] = "needs_review"
                summary["uncertain"] += 1
            else:
                det["class_index"] = tgt_idx
                det["class_id"] = int(tgt_info["class_id"])
                det["class_name"] = tgt_name
                det["vlm_action"] = "reclassified"
                det["vlm_changed"] = (tgt_idx != int(det["yolo_original_class_index"]))
                det["vlm_change_summary"] = f"{orig_name} -> {tgt_name}"
                # Keep automated updates isolated from confirmed training positives!
                det["review_status"] = "vlm_auto_reclassified"
                summary["reclassified"] += 1
        elif v_action == "confirmed":
            det["vlm_action"] = "confirmed"
            det["vlm_changed"] = False
            det["vlm_change_summary"] = f"Verified: {orig_name}"
            summary["confirmed"] += 1
        else:
            det["vlm_action"] = "unchanged"
            det["vlm_changed"] = False
    return summary
