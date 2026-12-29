"""Phase 2 GeoJSON Quality Engine (Section 14 & QGIS GeoJSON Contract §5).

Validates every exported FeatureCollection across standard detection, Batch Process,
ExportService, and QGIS `/api/v1/plugin/jobs/{job_id}/geojson`:
- Ring closure, finite WGS84 bounds, positive area, and zero self-intersections.
- Canonical 41-class taxonomy validation & separation of raw/YOLO/VLM/final classes.
- Class-aware duplicate suppression (same-class high-IoU dedup without merging distinct classes).
- Cross-class spatial overlap flagging for prioritized human visual QC.
- Credential, Bearer-token, API-key, and private signed-URL redaction.
- Honest `inspection_status` reporting (`ready_for_human_qc` vs `verified`).
"""
from __future__ import annotations

import math
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from shapely.geometry import MultiPolygon, Polygon
from shapely.strtree import STRtree

from .config import ClassMap
from .radiometry import is_mechanical_zero_class

_SECRET_KEY_RE = re.compile(
    r"(?:^|[_-])(?:api[_-]?key|apikey|secret|password|passwd|access[_-]?token|bearer[_-]?token|auth[_-]?token|token|cookie|authorization|private[_-]?key|client[_-]?secret|tunnel[_-]?token)(?:$|[_-])",
    re.IGNORECASE,
)
_SIGNED_QUERY_TOKEN_RE = re.compile(
    r"(?:x-amz-signature|x-amz-credential|x-amz-security-token|x-goog-signature|x-goog-credential|awsaccesskeyid|googleaccessid|signature=|sig=|access_token=|api_key=|apikey=|token=)",
    re.IGNORECASE,
)
_INLINE_SECRET_VALUE_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._\-~+/=]{16,}|\bsk-[A-Za-z0-9_-]{20,}\b|\bAIza[0-9A-Za-z_-]{30,}\b)",
)
_LAYOUT_CONTAINER_INDICES = frozenset({0, 12, 13, 34})


def redact_geojson_secrets(value: Any) -> tuple[Any, int]:
    """Recursively redact credentials, tokens, and signed object-storage URLs from GeoJSON data."""
    redacted_count = 0

    def _walk(obj: Any, parent_key: str = "") -> Any:
        nonlocal redacted_count
        if parent_key and _SECRET_KEY_RE.search(parent_key):
            if obj not in (None, "", "[REDACTED]"):
                redacted_count += 1
                return "[REDACTED]"
            return obj
        if isinstance(obj, dict):
            return {str(k): _walk(v, str(k)) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_walk(item, "") for item in obj]
        if isinstance(obj, tuple):
            return [_walk(item, "") for item in obj]
        if isinstance(obj, str):
            txt = obj
            if txt.startswith(("http://", "https://", "s3://", "gs://")):
                try:
                    sp = urlsplit(txt)
                    has_userinfo = bool(sp.username or sp.password)
                    has_signed_q = bool(sp.query and _SIGNED_QUERY_TOKEN_RE.search(sp.query))
                    if has_userinfo or has_signed_q:
                        redacted_count += 1
                        clean_netloc = sp.hostname or ""
                        if sp.port:
                            clean_netloc = f"{clean_netloc}:{sp.port}"
                        clean_q = "redacted_signed_url=1" if has_signed_q else sp.query
                        txt = urlunsplit((sp.scheme, clean_netloc, sp.path, clean_q, ""))
                except ValueError:
                    # Malformed URLs may contain credentials that cannot be safely separated.
                    redacted_count += 1
                    txt = "[REDACTED_MALFORMED_URL]"
            if _INLINE_SECRET_VALUE_RE.search(txt):
                redacted_count += 1
                txt = _INLINE_SECRET_VALUE_RE.sub("[REDACTED_CREDENTIAL]", txt)
            return txt
        return obj

    cleaned = _walk(value)
    return cleaned, redacted_count


def _validate_ring_coords(ring: Any) -> list[list[float]]:
    if not isinstance(ring, (list, tuple)) or len(ring) < 4:
        raise ValueError("GeoJSON linear ring must contain at least 4 coordinate pairs.")
    pts: list[list[float]] = []
    for pt in ring:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            raise ValueError("GeoJSON coordinate must be a [lon, lat] pair.")
        lon, lat = float(pt[0]), float(pt[1])
        if not (math.isfinite(lon) and math.isfinite(lat)):
            raise ValueError("GeoJSON coordinate contains non-finite values.")
        if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
            raise ValueError("GeoJSON coordinate lies outside valid WGS84 bounds.")
        pts.append([lon, lat])
    if pts[0][0] != pts[-1][0] or pts[0][1] != pts[-1][1]:
        raise ValueError("GeoJSON linear ring is not closed.")
    return pts


def _feature_shapely_geometry(geom_doc: Any) -> Polygon | MultiPolygon:
    if not isinstance(geom_doc, dict):
        raise ValueError("Feature geometry must be a JSON object.")
    g_type = str(geom_doc.get("type") or "")
    coords = geom_doc.get("coordinates")
    if g_type == "Polygon":
        if not isinstance(coords, (list, tuple)) or len(coords) < 1:
            raise ValueError("Polygon geometry has no coordinate rings.")
        ext = _validate_ring_coords(coords[0])
        holes = [_validate_ring_coords(h) for h in coords[1:]]
        poly = Polygon(ext, holes=holes if holes else None)
    elif g_type == "MultiPolygon":
        if not isinstance(coords, (list, tuple)) or len(coords) < 1:
            raise ValueError("MultiPolygon geometry has no polygons.")
        parts = []
        for poly_coords in coords:
            if not isinstance(poly_coords, (list, tuple)) or len(poly_coords) < 1:
                raise ValueError("MultiPolygon member has no coordinate rings.")
            ext = _validate_ring_coords(poly_coords[0])
            holes = [_validate_ring_coords(h) for h in poly_coords[1:]]
            parts.append(Polygon(ext, holes=holes if holes else None))
        poly = MultiPolygon(parts)
    else:
        raise ValueError(f"Unsupported GeoJSON geometry type: {g_type!r}")
    if poly.is_empty or not poly.is_valid or poly.area <= 0.0:
        raise ValueError("GeoJSON feature geometry is empty, self-intersecting, or zero-area.")
    return poly


def _polygon_iou(g1: Polygon | MultiPolygon, g2: Polygon | MultiPolygon) -> float:
    b1 = g1.bounds
    b2 = g2.bounds
    if b1[2] < b2[0] or b2[2] < b1[0] or b1[3] < b2[1] or b2[3] < b1[1]:
        return 0.0
    inter = float(g1.intersection(g2).area)
    if inter <= 0.0:
        return 0.0
    union = float(g1.area + g2.area - inter)
    return (inter / union) if union > 0.0 else 0.0


def run_geojson_quality_engine(
    collection: dict[str, Any],
    *,
    class_map: ClassMap,
    dedup_same_class_iou: float = 0.85,
    overlap_conflict_iou: float = 0.35,
    error_cls: type[Exception] = ValueError,
) -> dict[str, Any]:
    """Validate geometry, CRS, taxonomy, secrets, class-aware duplicates, and human-QC readiness."""
    if not isinstance(collection, dict) or collection.get("type") != "FeatureCollection":
        raise error_cls("GeoJSON root must be a FeatureCollection.")
    meta = collection.get("metadata")
    if not isinstance(meta, dict):
        raise error_cls("GeoJSON FeatureCollection is missing required metadata object.")
    if meta.get("crs") != "EPSG:4326":
        raise error_cls("GeoJSON coordinates must be exported as EPSG:4326.")
    if meta.get("profile") != class_map.profile:
        raise error_cls("GeoJSON profile does not match the loaded canonical 41-class taxonomy.")

    cleaned_collection, redacted_total = redact_geojson_secrets(collection)
    raw_features = cleaned_collection.get("features")
    if not isinstance(raw_features, list):
        raise error_cls("GeoJSON features must be an array.")

    parsed_entries: list[dict[str, Any]] = []
    for idx, feat in enumerate(raw_features):
        if not isinstance(feat, dict) or feat.get("type") != "Feature":
            raise error_cls(f"GeoJSON feature at index {idx} is not a valid Feature object.")
        props = feat.get("properties")
        if not isinstance(props, dict):
            raise error_cls(f"GeoJSON feature at index {idx} is missing properties.")
        try:
            poly = _feature_shapely_geometry(feat.get("geometry"))
        except ValueError as exc:
            raise error_cls(f"GeoJSON geometry QC failed on feature {props.get('detection_id', idx)}: {exc}") from exc

        try:
            m_idx = int(props["model_index"])
            expected_cls = class_map.model_class(m_idx)
        except Exception as exc:
            raise error_cls(f"Invalid canonical model_index on feature {props.get('detection_id', idx)}: {exc}") from exc

        if int(props.get("class_id", -1)) != int(expected_cls["class_id"]) or str(props.get("class_name", "")) != str(expected_cls["name"]):
            raise error_cls(
                f"Taxonomy mismatch on feature {props.get('detection_id', idx)}: "
                f"got ({props.get('class_id')}, {props.get('class_name')!r}), expected ({expected_cls['class_id']}, {expected_cls['name']!r})."
            )
        conf = float(props.get("confidence", -1.0))
        if not math.isfinite(conf) or not (0.0 <= conf <= 1.0):
            raise error_cls(f"Invalid confidence on feature {props.get('detection_id', idx)}.")

        # Ensure explicit final_class_* fields coexist cleanly with raw_yolo_* and yolo_original_*
        props.setdefault("final_class_id", int(expected_cls["class_id"]))
        props.setdefault("final_class_name", str(expected_cls["name"]))

        rev_st = str(props.get("review_status") or "needs_review").strip().casefold()
        is_human_ok = rev_st in {"confirmed", "approved"}
        rank_tuple = (
            2 if is_human_ok else (1 if bool(props.get("vlm_reviewed")) else 0),
            conf,
            -idx,
        )
        parsed_entries.append({
            "orig_idx": idx,
            "feature": feat,
            "props": props,
            "poly": poly,
            "model_index": m_idx,
            "det_id": str(props.get("detection_id") or feat.get("id") or f"feat-{idx}"),
            "asset_key": str(props.get("asset_id") or props.get("source_image") or ""),
            "rank": rank_tuple,
        })

    # Class-aware duplicate suppression (same class + same asset/global overlap >= dedup_same_class_iou)
    ordered_indices = sorted(range(len(parsed_entries)), key=lambda i: parsed_entries[i]["rank"], reverse=True)
    suppressed: set[int] = set()
    suppressed_into: dict[int, list[str]] = {}
    same_class_dups = 0

    if dedup_same_class_iou < 1.0 and len(ordered_indices) >= 2:
        tree = STRtree([entry["poly"] for entry in parsed_entries])
        rank_pos = {idx: pos for pos, idx in enumerate(ordered_indices)}
        for pos_a, idx_a in enumerate(ordered_indices):
            if idx_a in suppressed:
                continue
            ent_a = parsed_entries[idx_a]
            for idx_b in sorted((int(i) for i in tree.query(ent_a["poly"]) if rank_pos[int(i)] > pos_a), key=rank_pos.get):
                if idx_b in suppressed:
                    continue
                ent_b = parsed_entries[idx_b]
                if ent_a["model_index"] != ent_b["model_index"]:
                    continue
                if _polygon_iou(ent_a["poly"], ent_b["poly"]) >= float(dedup_same_class_iou):
                    suppressed.add(idx_b)
                    suppressed_into.setdefault(idx_a, []).append(ent_b["det_id"])
                    same_class_dups += 1

    survivors = [parsed_entries[i] for i in range(len(parsed_entries)) if i not in suppressed]
    survivor_orig_map = {id(ent): ent["orig_idx"] for ent in survivors}
    for ent in survivors:
        o_i = survivor_orig_map[id(ent)]
        if o_i in suppressed_into:
            ent["props"]["suppressed_duplicate_ids"] = suppressed_into[o_i]

    # Cross-class spatial overlap detection (never merge distinct classes; flag for human review)
    conflicts_by_pos: dict[int, list[str]] = {}
    cross_class_conflicts = 0
    if len(survivors) >= 2:
        survivor_tree = STRtree([entry["poly"] for entry in survivors])
        for i in range(len(survivors)):
            mi = survivors[i]["model_index"]
            if mi in _LAYOUT_CONTAINER_INDICES:
                continue
            for j in sorted(int(n) for n in survivor_tree.query(survivors[i]["poly"]) if int(n) > i):
                mj = survivors[j]["model_index"]
                if mj in _LAYOUT_CONTAINER_INDICES or mi == mj:
                    continue
                if _polygon_iou(survivors[i]["poly"], survivors[j]["poly"]) >= float(overlap_conflict_iou):
                    conflicts_by_pos.setdefault(i, []).append(survivors[j]["det_id"])
                    conflicts_by_pos.setdefault(j, []).append(survivors[i]["det_id"])
                    cross_class_conflicts += 1

    verified_human_n = 0
    flagged_qc_n = 0
    ready_visual_n = 0
    cal_temp_n = 0
    uncal_temp_n = 0
    mech_zero_n = 0

    out_features: list[dict[str, Any]] = []
    for pos, ent in enumerate(survivors):
        props = ent["props"]
        m_idx = ent["model_index"]
        rev_st = str(props.get("review_status") or "needs_review").strip().casefold()
        m_state = str(props.get("measurement_state") or "unavailable")
        if m_state == "radiometric_calibrated":
            cal_temp_n += 1
        elif m_state == "mechanical_zero" or is_mechanical_zero_class(m_idx):
            mech_zero_n += 1
        else:
            uncal_temp_n += 1

        qc_flags: list[str] = list(props.get("qc_flags") or [])
        if pos in conflicts_by_pos:
            if "cross_class_spatial_overlap" not in qc_flags:
                qc_flags.append("cross_class_spatial_overlap")
            props["conflicting_detection_ids"] = sorted(set(conflicts_by_pos[pos]))
        v_act = str(props.get("vlm_action") or "").strip().casefold()
        if v_act in {"uncertain", "needs_review"} and "vlm_uncertain" not in qc_flags:
            qc_flags.append("vlm_uncertain")
        if rev_st not in {"confirmed", "approved"} and float(props.get("confidence", 0.0)) < 0.45 and "low_confidence" not in qc_flags:
            qc_flags.append("low_confidence")
        if str(props.get("reconciliation_state") or "").startswith("retained_") and "retained_unverified_prior_scan" not in qc_flags:
            qc_flags.append("retained_unverified_prior_scan")
        if not is_mechanical_zero_class(m_idx) and m_state not in {"radiometric_calibrated", "mechanical_zero"} and "temperature_uncalibrated" not in qc_flags:
            qc_flags.append("temperature_uncalibrated")

        props["qc_flags"] = qc_flags
        blocking_flags = [fl for fl in qc_flags if fl != "temperature_uncalibrated"]
        if rev_st in {"confirmed", "approved"} and not blocking_flags:
            props["qc_status"] = "verified_human"
            props["qc_priority"] = "low"
            verified_human_n += 1
        elif blocking_flags:
            props["qc_status"] = "flagged_for_qc"
            props["qc_priority"] = "high"
            flagged_qc_n += 1
        else:
            props["qc_status"] = "ready_for_visual_confirmation"
            props["qc_priority"] = "normal"
            ready_visual_n += 1

        out_features.append(ent["feature"])

    all_human_verified = len(out_features) > 0 and flagged_qc_n == 0 and verified_human_n == len(out_features)
    cleaned_meta = dict(cleaned_collection["metadata"])
    cleaned_meta["quality_engine"] = {
        "engine_version": "1.0.0",
        "passed_structural_validation": True,
        "inspection_status": "verified" if all_human_verified else "ready_for_human_qc",
        "input_feature_count": len(raw_features),
        "output_feature_count": len(out_features),
        "same_class_duplicates_suppressed": same_class_dups,
        "cross_class_overlaps_flagged": cross_class_conflicts,
        "secrets_redacted_count": redacted_total,
        "verified_human_count": verified_human_n,
        "flagged_for_qc_count": flagged_qc_n,
        "ready_for_visual_confirmation_count": ready_visual_n,
        "calibrated_temperature_count": cal_temp_n,
        "uncalibrated_temperature_count": uncal_temp_n,
        "mechanical_zero_count": mech_zero_n,
    }
    return {
        **cleaned_collection,
        "metadata": cleaned_meta,
        "features": out_features,
    }
