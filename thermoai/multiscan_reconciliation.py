"""Optional Multi-Scan Previous-Vector Reconciliation across all 3 inference modes.

Implements the conservative multi-scan vector reconciliation contract:
- Strictly optional and multi-scan gated (same `site_id`, distinct earlier `scan_id`,
  or an explicit prior-scan GeoJSON / job reference). Single-scan sites remain untouched.
- Works across all three inference modes:
    1. `orthomosaic_only`
    2. `orthomosaic_with_raw_fallback` (Option 2)
    3. `standalone_thermal_batch` (Option 3 raw thermal image batch)
- Supports all three reconciliation policy modes:
    1. `conservative_retain` (default when enabled): annotates persistent vs new defects AND
       conservatively retains unmatched prior-scan issues (both verified and unverified) inside
       current scan bounds as `needs_review` so unverified issues are never silently lost.
    2. `annotate_only`: annotates `persistent_across_scans` vs `new_in_current_scan` without
       injecting unmatched prior vectors into the active detection list.
    3. `verified_only_retain`: retains only human-verified (`confirmed`/`approved`) unmatched
       prior defects as `needs_review` while reporting unverified prior defects in summary.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
from pathlib import Path
from typing import Any

from pyproj import CRS, Transformer
from shapely.geometry import Polygon

from .config import DEFAULT_CLASSES_PATH, inference_display_name, load_class_map
from .filesystem import is_regular_nonsymlink_file
from .obb import polygon_geometric_centroid
from .vlm_corpus_collector import resolve_local_site_and_scan_identity

logger = logging.getLogger(__name__)
VALID_RECONCILIATION_MODES = frozenset({"conservative_retain", "annotate_only", "verified_only_retain"})


def _asset_identity(asset: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    req = job.get("request") if isinstance(job.get("request"), dict) else {}
    res = job.get("result") if isinstance(job.get("result"), dict) else {}
    ap = str(
        asset.get("asset_path")
        or req.get("asset_path")
        or req.get("raw_folder_path")
        or res.get("image_zip_source_root")
        or ""
    ).strip()
    return resolve_local_site_and_scan_identity(
        asset_path=ap or None,
        site_name=asset.get("site_name") or req.get("site_name"),
        project_id=str(job.get("project_id") or "default"),
        module_type=asset.get("module_type") or req.get("module_type") or res.get("module_type"),
        job_id=str(job.get("job_id") or job.get("id") or ""),
        scan_date=req.get("scan_date"),
    )


def _pixel_poly_to_wgs84(poly_px: list[list[float]], transform_6: list[float], crs_str: str) -> list[tuple[float, float]] | None:
    try:
        a, b, c, d, e, f = (float(v) for v in transform_6[:6])
        src_crs = CRS.from_user_input(crs_str)
        tr = Transformer.from_crs(src_crs, CRS.from_epsg(4326), always_xy=True)
        out = []
        for pt in poly_px:
            mx = a * float(pt[0]) + b * float(pt[1]) + c
            my = d * float(pt[0]) + e * float(pt[1]) + f
            lon, lat = tr.transform(mx, my)
            if not (math.isfinite(float(lon)) and math.isfinite(float(lat))):
                return None
            out.append((float(lon), float(lat)))
        return out if len(out) >= 3 else None
    except Exception:
        return None


def _wgs84_poly_to_pixel(wgs_pts: list[tuple[float, float]], transform_6: list[float], crs_str: str) -> list[list[float]] | None:
    try:
        a, b, c, d, e, f = (float(v) for v in transform_6[:6])
        det = a * e - b * d
        if abs(det) <= 1e-18:
            return None
        dst_crs = CRS.from_user_input(crs_str)
        tr = Transformer.from_crs(CRS.from_epsg(4326), dst_crs, always_xy=True)
        out = []
        for lon, lat in wgs_pts:
            mx, my = tr.transform(float(lon), float(lat))
            dx = float(mx) - c
            dy = float(my) - f
            px = (e * dx - b * dy) / det
            py = (-d * dx + a * dy) / det
            if not (math.isfinite(px) and math.isfinite(py)):
                return None
            out.append([round(px, 2), round(py, 2)])
        return out if len(out) >= 3 else None
    except Exception:
        return None


def _wgs84_distance_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    rad = math.pi / 180.0
    p1, p2 = lat1 * rad, lat2 * rad
    a_h = math.sin((lat2 - lat1) * rad * 0.5) ** 2 + math.cos(p1) * math.cos(p2) * (math.sin((lon2 - lon1) * rad * 0.5) ** 2)
    return 2.0 * 6371008.8 * math.asin(min(1.0, math.sqrt(max(0.0, a_h))))


def _poly_iou(pts_a: list[tuple[float, float]], pts_b: list[tuple[float, float]]) -> float:
    try:
        pa = Polygon(pts_a)
        pb = Polygon(pts_b)
        if not pa.is_valid or not pb.is_valid or pa.area <= 0 or pb.area <= 0:
            return 0.0
        inter = float(pa.intersection(pb).area)
        if inter <= 0.0:
            return 0.0
        union = float(pa.area + pb.area - inter)
        return (inter / union) if union > 0.0 else 0.0
    except Exception:
        return 0.0


def _load_prior_vectors_from_geojson(geojson_path: Path) -> list[dict[str, Any]]:
    if not is_regular_nonsymlink_file(geojson_path):
        raise ValueError(f"Previous-scan GeoJSON file not found or unsafe: {geojson_path}")
    doc = json.loads(geojson_path.read_text(encoding="utf-8-sig"))
    if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection":
        raise ValueError("Previous-scan GeoJSON must be a valid FeatureCollection.")
    crs_value = (doc.get("metadata") or {}).get("crs") if isinstance(doc.get("metadata"), dict) else None
    legacy_crs = doc.get("crs")
    if crs_value is None and isinstance(legacy_crs, dict):
        crs_value = (legacy_crs.get("properties") or {}).get("name")
    if crs_value:
        try:
            valid_crs = CRS.from_user_input(crs_value).equals(CRS.from_epsg(4326), ignore_axis_order=True)
        except Exception as exc:
            raise ValueError("Invalid previous-scan GeoJSON CRS.") from exc
        if not valid_crs:
            raise ValueError("Previous-scan GeoJSON must use WGS84 longitude/latitude coordinates.")
    if not isinstance(doc.get("features"), list):
        raise ValueError("Previous-scan GeoJSON features must be an array.")
    cmap = load_class_map(DEFAULT_CLASSES_PATH)
    by_name = {str(v["name"]).casefold(): int(k) for k, v in cmap.model_by_index.items()}
    records: list[dict[str, Any]] = []
    for idx, feat in enumerate(doc.get("features") or []):
        if not isinstance(feat, dict):
            continue
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates") or []
        if geom.get("type") != "Polygon" or not coords or len(coords[0]) < 4:
            continue
        ring = [(float(pt[0]), float(pt[1])) for pt in coords[0][:-1] if isinstance(pt, (list, tuple)) and len(pt) >= 2]
        if len(ring) < 3 or not all(math.isfinite(x) and math.isfinite(y) and -180 <= x <= 180 and -90 <= y <= 90 for x, y in ring) or not Polygon(ring).is_valid or Polygon(ring).area <= 0:
            raise ValueError(f"Invalid previous-scan polygon at feature {idx + 1}.")
        props = feat.get("properties") if isinstance(feat.get("properties"), dict) else {}
        rev_st = str(props.get("review_status") or props.get("status") or "needs_review").strip().casefold()
        if rev_st == "rejected" or bool(props.get("excluded")):
            continue
        c_idx = props.get("model_index", props.get("class_index"))
        if c_idx is None:
            c_idx = by_name.get(str(props.get("class_name") or "").strip().casefold())
        if c_idx is None and props.get("class_id") is not None:
            c_idx = next((i for i, c in cmap.model_by_index.items() if str(c["class_id"]) == str(props["class_id"])), None)
        try:
            c_idx = int(c_idx)
            cls = cmap.model_class(c_idx)
        except (ValueError, TypeError, KeyError):
            raise ValueError(f"Unknown class in previous-scan feature {idx + 1}.") from None
        if (props.get("class_name") and str(props["class_name"]).casefold() != str(cls["name"]).casefold()) or (props.get("class_id") is not None and str(props["class_id"]) != str(cls["class_id"])):
            raise ValueError(f"Conflicting class in previous-scan feature {idx + 1}.")
        records.append({
            "id": str(props.get("detection_id") or props.get("uid") or feat.get("id") or f"prior-gj-{idx+1:04d}"),
            "class_index": c_idx,
            "class_name": cmap.model_class(c_idx)["name"],
            "confidence": float(props.get("confidence", 0.75) or 0.75),
            "review_status": rev_st,
            "delta_t_c": props.get("delta_t_c", props.get("delta")),
            "t_max_c": props.get("t_max_c", props.get("max")),
            "wgs84_ring": ring,
            "prior_scan_id": str(props.get("scan_id") or "prior_geojson_scan"),
            "prior_job_id": str(props.get("job_id") or ""),
            "frame_stem": Path(str(props.get("source_image") or "")).stem.casefold(),
            "pixel_poly": None,
        })
    return records


def _extract_prior_vectors_from_job(store: Any, prior_job: dict[str, Any], prior_scan_id: str) -> list[dict[str, Any]]:
    cmap = load_class_map(DEFAULT_CLASSES_PATH)
    res = prior_job.get("result") if isinstance(prior_job.get("result"), dict) else {}
    run_id = str(prior_job.get("run_id") or "")
    db_by_id: dict[str, dict[str, Any]] = {}
    if run_id and hasattr(store, "list_detections"):
        for row in store.list_detections(run_id, limit=50000, include_retired=False, include_excluded=True):
            if isinstance(row, dict) and row.get("id"):
                db_by_id[str(row["id"])] = row

    records: list[dict[str, Any]] = []
    for asset in (res.get("assets") or []):
        if not isinstance(asset, dict) or asset.get("detail_only"):
            continue
        is_geo = asset.get("coordinate_space") == "georeferenced" and asset.get("crs") and asset.get("transform")
        tf = list(asset.get("transform") or [])
        crs_s = str(asset.get("crs_wkt") or asset.get("crs") or "")
        a_stem = Path(str(asset.get("asset_path") or asset.get("asset_name") or "")).stem.casefold()

        for det in (asset.get("detections") or []):
            if not isinstance(det, dict):
                continue
            did = str(det.get("id") or "")
            db_row = db_by_id.get(did, {})
            if bool(db_row.get("excluded", det.get("excluded"))):
                continue
            rev_st = str(db_row.get("review_status") or det.get("review_status") or "needs_review").strip().casefold()
            if rev_st == "rejected" or str(det.get("vlm_action") or "").casefold() == "rejected_fp":
                continue
            poly = ((db_row.get("geometry") or {}).get("polygon") if isinstance(db_row.get("geometry"), dict) else None) or det.get("polygon") or []
            if not isinstance(poly, list) or len(poly) < 3:
                continue
            c_idx = int(db_row.get("model_index", det.get("class_index", 0)) or 0)
            c_idx = max(0, min(40, c_idx))
            wgs_ring = _pixel_poly_to_wgs84(poly, tf, crs_s) if is_geo else None
            src_img = str(det.get("source_image") or asset.get("asset_name") or "")
            records.append({
                "id": did or f"prior-{len(records)+1:04d}",
                "class_index": c_idx,
                "class_name": cmap.model_class(c_idx)["name"],
                "raw_yolo_class_index": det.get("raw_yolo_class_index"),
                "raw_yolo_class_name": det.get("raw_yolo_class_name"),
                "confidence": float(det.get("confidence", 0.5) or 0.5),
                "review_status": rev_st,
                "delta_t_c": db_row.get("delta_t_c", det.get("delta_t_c")),
                "t_max_c": db_row.get("t_max_c", det.get("t_max_c")),
                "wgs84_ring": wgs_ring,
                "pixel_poly": [[float(p[0]), float(p[1])] for p in poly],
                "frame_stem": Path(src_img).stem.casefold() or a_stem,
                "prior_scan_id": prior_scan_id,
                "prior_job_id": str(prior_job.get("job_id") or prior_job.get("id") or ""),
            })
    return records


def reconcile_job_with_previous_scan(
    store: Any,
    job_id: str,
    *,
    mode_policy: str = "conservative_retain",
    previous_job_id: str | None = None,
    previous_geojson_path: str | Path | None = None,
    match_distance_m: float = 3.5,
    persist: bool = True,
    result_override: dict[str, Any] | None = None,
    dispatch_owner: str | None = None,
) -> dict[str, Any]:
    """Reconcile a multi-scan inference job (completed or finalizing) against its prior scan conservatively."""
    policy = str(mode_policy or "conservative_retain").strip().casefold()
    if policy not in VALID_RECONCILIATION_MODES:
        raise ValueError(f"Unsupported reconciliation mode {mode_policy!r}; choose from {sorted(VALID_RECONCILIATION_MODES)}.")

    job = store.get_job(job_id)
    if not isinstance(job, dict) or job.get("kind") != "inference":
        raise ValueError(f"Completed inference job not found for reconciliation: {job_id}")
    if result_override is not None:
        if job.get("status") not in {"running", "completed"} or not isinstance(result_override, dict):
            raise ValueError(f"Active or completed inference job not found for reconciliation: {job_id}")
        result_doc = json.loads(json.dumps(result_override))
    else:
        if job.get("status") != "completed" or not isinstance(job.get("result"), dict):
            raise ValueError(f"Completed inference job not found for reconciliation: {job_id}")
        result_doc = json.loads(json.dumps(job["result"]))
    assets = [a for a in (result_doc.get("assets") or []) if isinstance(a, dict) and not a.get("detail_only")]
    if not assets:
        return {"applied": False, "multi_scan_site": False, "reason": "no_primary_assets", "policy": policy}

    cur_ident = _asset_identity(assets[0], job)
    cur_site_id = cur_ident["site_id"]
    cur_scan_id = cur_ident["scan_id"]
    inf_mode = str((job.get("request") or {}).get("mode") or result_doc.get("mode") or "orthomosaic_only")

    prior_vectors: list[dict[str, Any]] = []
    resolved_prior_scan_id: str | None = None
    resolved_prior_job_id: str | None = None

    if previous_geojson_path:
        gj_p = Path(previous_geojson_path).expanduser()
        prior_vectors = _load_prior_vectors_from_geojson(gj_p)
        resolved_prior_scan_id = prior_vectors[0]["prior_scan_id"] if prior_vectors else f"scan-geojson-{gj_p.stem}"
    else:
        pid = str(job.get("project_id") or "default")
        cand_jobs: list[dict[str, Any]] = []
        if previous_job_id:
            pj = store.get_job(str(previous_job_id).strip())
            if isinstance(pj, dict) and pj.get("project_id") == pid and (pj.get("job_id") or pj.get("id")) != job_id and pj.get("status") == "completed":
                cand_jobs.append(pj)
        else:
            all_refs = (
                store.list_completed_inference_job_refs(pid)
                if hasattr(store, "list_completed_inference_job_refs")
                else (store.list_project_records(pid, "jobs") if hasattr(store, "list_project_records") else [])
            )
            for ref in reversed(list(all_refs or [])):
                if not isinstance(ref, dict) or str(ref.get("id")) == str(job_id):
                    continue
                if ref.get("kind") == "inference" and ref.get("status") == "completed":
                    full_p = store.get_job(str(ref["id"]))
                    if isinstance(full_p, dict):
                        cand_jobs.append(full_p)

        for pj in cand_jobs:
            # An inspection started after the current one is not historical evidence.
            if pj.get("status") != "completed" or not pj.get("created_at") or not job.get("created_at") or pj["created_at"] >= job["created_at"]:
                continue
            p_assets = [a for a in ((pj.get("result") or {}).get("assets") or []) if isinstance(a, dict) and not a.get("detail_only")]
            if not p_assets:
                continue
            p_ident = _asset_identity(p_assets[0], pj)
            p_date, c_date = p_ident.get("scan_date"), cur_ident.get("scan_date")
            if p_date not in (None, "undated") and c_date not in (None, "undated") and p_date >= c_date:
                continue
            if p_ident["site_id"] == cur_site_id and p_ident["scan_id"] != cur_scan_id:
                resolved_prior_scan_id = p_ident["scan_id"]
                resolved_prior_job_id = str(pj.get("job_id") or pj.get("id") or "")
                prior_vectors = _extract_prior_vectors_from_job(store, pj, resolved_prior_scan_id)
                break

    if not resolved_prior_scan_id or resolved_prior_scan_id == cur_scan_id:
        return {
            "applied": False,
            "multi_scan_site": False,
            "site_id": cur_site_id,
            "current_scan_id": cur_scan_id,
            "inference_mode": inf_mode,
            "policy": policy,
            "reason": "no_distinct_prior_scan_for_site",
        }

    cmap = load_class_map(DEFAULT_CLASSES_PATH)
    matched_prior_indices: set[int] = set()
    persistent_count = 0
    new_count = 0
    retained_count = 0

    for asset in result_doc.get("assets") or []:
        if not isinstance(asset, dict) or asset.get("detail_only"):
            continue
        asset["site_id"] = cur_site_id
        asset["scan_id"] = cur_scan_id
        is_geo = asset.get("coordinate_space") == "georeferenced" and asset.get("crs") and asset.get("transform")
        tf = list(asset.get("transform") or [])
        crs_s = str(asset.get("crs_wkt") or asset.get("crs") or "")
        w_px = int(asset.get("width") or 0)
        h_px = int(asset.get("height") or 0)

        dets = list(asset.get("detections") or [])
        for det in dets:
            if not isinstance(det, dict) or det.get("excluded") or det.get("review_status") == "rejected":
                continue
            if det.get("detection_source") == "prior_scan_conservative_retention" or str(det.get("reconciliation_state") or "").startswith("retained_"):
                continue
            det["site_id"] = cur_site_id
            det["scan_id"] = cur_scan_id
            poly = det.get("polygon") or []
            if len(poly) < 3:
                continue

            best_p_idx: int | None = None
            best_score = -1.0
            if is_geo:
                cur_wgs = _pixel_poly_to_wgs84(poly, tf, crs_s)
                if cur_wgs:
                    cur_cx, cur_cy = polygon_geometric_centroid(cur_wgs)
                    for p_idx, pv in enumerate(prior_vectors):
                        if p_idx in matched_prior_indices or not pv.get("wgs84_ring") or int(pv["class_index"]) != int(det.get("class_index", -1)):
                            continue
                        iou_v = _poly_iou(cur_wgs, pv["wgs84_ring"])
                        pcx, pcy = polygon_geometric_centroid(pv["wgs84_ring"])
                        dist_m = _wgs84_distance_m(cur_cx, cur_cy, pcx, pcy)
                        if iou_v >= 0.15 or (iou_v > 0 and dist_m <= float(match_distance_m)):
                            cls_bonus = 0.25 if int(pv["class_index"]) == int(det.get("class_index", -1)) else 0.0
                            score = iou_v + max(0.0, 1.0 - dist_m / max(0.5, float(match_distance_m))) + cls_bonus
                            if score > best_score:
                                best_score = score
                                best_p_idx = p_idx
            # In unregistered raw-only frames, image coordinates from different scans
            # are not physically comparable even if a drone reuses the filename.

            if best_p_idx is not None:
                matched_prior_indices.add(best_p_idx)
                pv_m = prior_vectors[best_p_idx]
                det["reconciliation_state"] = "persistent_across_scans"
                det["prior_scan_id"] = pv_m["prior_scan_id"]
                det["prior_job_id"] = pv_m.get("prior_job_id") or None
                det["prior_detection_id"] = pv_m["id"]
                det["prior_class_name"] = pv_m["class_name"]
                if det.get("delta_t_c") is not None and pv_m.get("delta_t_c") is not None:
                    det["delta_t_change_c"] = round(float(det["delta_t_c"]) - float(pv_m["delta_t_c"]), 2)
                persistent_count += 1
            else:
                det["reconciliation_state"] = "new_in_current_scan"
                new_count += 1

        asset["detections"] = dets

    # A prior issue may match a later overlapping asset; retain only after all matches.
    existing_ids = {str(d.get("id")) for a in assets for d in (a.get("detections") or []) if isinstance(d, dict)}
    for asset in assets:
        is_geo = asset.get("coordinate_space") == "georeferenced" and asset.get("crs") and asset.get("transform")
        tf = list(asset.get("transform") or [])
        crs_s = str(asset.get("crs_wkt") or asset.get("crs") or "")
        w_px, h_px = int(asset.get("width") or 0), int(asset.get("height") or 0)
        dets = list(asset.get("detections") or [])
        # Conservatively retain unmatched prior-scan issues inside current asset bounds when policy enables retention
        if policy in {"conservative_retain", "verified_only_retain"}:
            for p_idx, pv in enumerate(prior_vectors):
                if p_idx in matched_prior_indices:
                    continue
                is_prior_verified = str(pv.get("review_status") or "") in {"confirmed", "approved"}
                if policy == "verified_only_retain" and not is_prior_verified:
                    continue

                mapped_poly: list[list[float]] | None = None
                if is_geo and pv.get("wgs84_ring"):
                    cand_px = _wgs84_poly_to_pixel(pv["wgs84_ring"], tf, crs_s)
                    if cand_px and w_px > 0 and h_px > 0:
                        if all(0.0 <= pt[0] <= float(w_px) and 0.0 <= pt[1] <= float(h_px) for pt in cand_px):
                            mapped_poly = cand_px
                if not mapped_poly:
                    continue

                matched_prior_indices.add(p_idx)
                c_idx = int(pv["class_index"])
                c_entry = cmap.model_class(c_idx)
                ret_seed = f"{job_id}|{pv['prior_scan_id']}|{pv['id']}"
                ret_id = f"det-prior-{hashlib.sha256(ret_seed.encode('utf-8')).hexdigest()[:12]}"
                if ret_id in existing_ids:
                    continue
                existing_ids.add(ret_id)
                rec_state = (
                    "retained_prior_verified_for_recheck"
                    if is_prior_verified
                    else "retained_unverified_from_prior_scan"
                )
                dets.append({
                    "id": ret_id,
                    "class_index": c_idx,
                    "class_id": int(c_entry["class_id"]),
                    "class_name": str(c_entry["name"]),
                    "class_display_name": inference_display_name(c_entry),
                    "confidence": round(min(0.99, max(0.05, float(pv.get("confidence", 0.5)))), 4),
                    "polygon": mapped_poly,
                    "review_status": "needs_review",
                    "detection_source": "prior_scan_conservative_retention",
                    "site_id": cur_site_id,
                    "scan_id": cur_scan_id,
                    "reconciliation_state": rec_state,
                    "prior_scan_id": pv["prior_scan_id"],
                    "prior_job_id": pv.get("prior_job_id") or None,
                    "prior_detection_id": pv["id"],
                    "prior_review_status": pv.get("review_status"),
                    "notes": f"[Retained conservatively from prior scan {pv['prior_scan_id']} ({pv.get('review_status', 'unverified')}) — verify on current scan]",
                    "measurement_state": "unavailable",
                    "measurement_quality": "prior_scan_carried_forward_needs_recheck",
                })
                retained_count += 1

        asset["detections"] = dets
        asset["detection_count"] = len(dets)

    unmatched_prior_remaining = len(prior_vectors) - len(matched_prior_indices)
    summary = {
        "applied": True,
        "multi_scan_site": True,
        "policy": policy,
        "inference_mode": inf_mode,
        "site_id": cur_site_id,
        "current_scan_id": cur_scan_id,
        "prior_scan_id": resolved_prior_scan_id,
        "prior_job_id": resolved_prior_job_id,
        "prior_vector_count": len(prior_vectors),
        "persistent_across_scans_count": persistent_count,
        "new_in_current_scan_count": new_count,
        "conservatively_retained_count": retained_count,
        "unmatched_outside_bounds_or_unretained_count": max(0, unmatched_prior_remaining),
        "unregistered_raw_assets": sum(a.get("coordinate_space") != "georeferenced" or not a.get("crs") or not a.get("transform") for a in assets),
        "resolution_requires_current_scan_verification": True,
    }
    result_doc["previous_scan_reconciliation"] = summary
    total_after = sum(len(a.get("detections") or []) for a in (result_doc.get("assets") or []) if isinstance(a, dict) and not a.get("detail_only"))
    result_doc["detection_count"] = int(total_after)

    if result_override is not None:
        result_override["assets"] = result_doc.get("assets", result_override.get("assets"))
        result_override["detection_count"] = result_doc.get("detection_count", result_override.get("detection_count"))
        result_override["previous_scan_reconciliation"] = summary
    if persist:
        if dispatch_owner:
            store.persist_inference_result(job_id, result_doc, dispatch_owner=dispatch_owner)
            if result_override is None:
                store.update_job(job_id, dispatch_owner=dispatch_owner, result=result_doc)
        else:
            store.persist_inference_result(job_id, result_doc)
            if result_override is None:
                store.update_job(job_id, result=result_doc)
    return summary
