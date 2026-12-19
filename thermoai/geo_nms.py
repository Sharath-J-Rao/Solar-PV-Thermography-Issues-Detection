"""Geospatial Non-Maximum Suppression (Geo-NMS) using ground coordinates and optional camera pose."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence


@dataclass(frozen=True)
class GeoNMSConfig:
    """Configuration for geospatial duplicate suppression."""

    iou_threshold: float = 0.40
    containment_threshold: float = 0.65
    distance_threshold_m: float | None = None
    class_agnostic: bool = True
    prefer_nadir: bool = True


def _polygon_area_and_centroid(pts: Sequence[Sequence[float]]) -> tuple[float, float, float]:
    """Return ``(abs_area, cx, cy)`` for a 2D polygon using the shoelace formula."""
    n = len(pts)
    if n < 3:
        return 0.0, 0.0, 0.0
    signed_area = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(n):
        x0, y0 = float(pts[i][0]), float(pts[i][1])
        x1, y1 = float(pts[(i + 1) % n][0]), float(pts[(i + 1) % n][1])
        cross = x0 * y1 - x1 * y0
        signed_area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    area = abs(signed_area) * 0.5
    if abs(signed_area) < 1e-12:
        avg_x = sum(float(p[0]) for p in pts) / n
        avg_y = sum(float(p[1]) for p in pts) / n
        return 0.0, avg_x, avg_y
    return area, cx / (3.0 * signed_area), cy / (3.0 * signed_area)


def _polygon_overlap_metrics(
    pts_a: Sequence[Sequence[float]], pts_b: Sequence[Sequence[float]]
) -> tuple[float, float, float]:
    """Return ``(iou, containment_of_smaller, larger_to_smaller_area_ratio)``."""
    try:
        from shapely.geometry import Polygon

        poly_a = Polygon(pts_a)
        poly_b = Polygon(pts_b)
        if not poly_a.is_valid:
            poly_a = poly_a.buffer(0)
        if not poly_b.is_valid:
            poly_b = poly_b.buffer(0)
        area_a = float(poly_a.area)
        area_b = float(poly_b.area)
        inter = float(poly_a.intersection(poly_b).area)
        union = area_a + area_b - inter
        if union <= 1e-12 or inter <= 0.0:
            return 0.0, 0.0, float("inf")
        smaller = min(area_a, area_b)
        larger = max(area_a, area_b)
        containment = inter / smaller if smaller > 1e-12 else 0.0
        ratio = larger / smaller if smaller > 1e-12 else float("inf")
        return float(inter / union), float(containment), float(ratio)
    except Exception:
        ax0 = min(float(p[0]) for p in pts_a)
        ay0 = min(float(p[1]) for p in pts_a)
        ax1 = max(float(p[0]) for p in pts_a)
        ay1 = max(float(p[1]) for p in pts_a)
        bx0 = min(float(p[0]) for p in pts_b)
        by0 = min(float(p[1]) for p in pts_b)
        bx1 = max(float(p[0]) for p in pts_b)
        by1 = max(float(p[1]) for p in pts_b)
        ix0, iy0 = max(ax0, bx0), max(ay0, by0)
        ix1, iy1 = min(ax1, bx1), min(ay1, by1)
        if ix1 <= ix0 or iy1 <= iy0:
            return 0.0, 0.0, float("inf")
        inter = (ix1 - ix0) * (iy1 - iy0)
        area_a = max(0.0, (ax1 - ax0) * (ay1 - ay0))
        area_b = max(0.0, (bx1 - bx0) * (by1 - by0))
        union = max(1e-12, area_a + area_b - inter)
        smaller = min(area_a, area_b)
        larger = max(area_a, area_b)
        containment = inter / smaller if smaller > 1e-12 else 0.0
        ratio = larger / smaller if smaller > 1e-12 else float("inf")
        return inter / union, containment, ratio


def _polygon_iou(pts_a: Sequence[Sequence[float]], pts_b: Sequence[Sequence[float]]) -> float:
    """Compute exact polygon IoU via Shapely when available, falling back to AABB IoU."""
    return _polygon_overlap_metrics(pts_a, pts_b)[0]


def _pose_score(det: dict[str, Any], prefer_nadir: bool) -> float:
    """Rank detections by confidence, breaking ties or adjusting slightly for near-nadir camera pose."""
    conf = float(det.get("confidence") or 0.0)
    if not prefer_nadir:
        return conf
    pose = det.get("camera_pose")
    if isinstance(pose, dict):
        pitch = pose.get("pitch_deg")
        roll = pose.get("roll_deg")
        if pitch is not None or roll is not None:
            off_nadir = math.hypot(float(pitch or 0.0), float(roll or 0.0))
            return conf - min(0.05, off_nadir * 0.001)
    return conf


def geospatial_nms(
    detections: Sequence[dict[str, Any]],
    *,
    config: GeoNMSConfig | None = None,
) -> list[dict[str, Any]]:
    """Suppress duplicate detections in ground/map coordinate space.

    Each detection dictionary may supply ``geo_polygon`` (preferred) or ``polygon``
    as ``[[x, y], ...]`` coordinates, ``confidence``, ``class_index``/``model_index``,
    and optional ``camera_pose`` metadata.
    """
    cfg = config or GeoNMSConfig()
    if not detections:
        return []

    indexed: list[tuple[float, int, dict[str, Any], Sequence[Sequence[float]], tuple[float, float, float], tuple[float, float, float, float]]] = []
    for idx, det in enumerate(detections):
        poly = det.get("geo_polygon") or det.get("polygon") or []
        if len(poly) < 3:
            indexed.append((_pose_score(det, cfg.prefer_nadir), idx, dict(det), (), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0)))
            continue
        geom_stats = _polygon_area_and_centroid(poly)
        xs_p = [float(p[0]) for p in poly]
        ys_p = [float(p[1]) for p in poly]
        aabb = (min(xs_p), min(ys_p), max(xs_p), max(ys_p))
        indexed.append((_pose_score(det, cfg.prefer_nadir), idx, dict(det), poly, geom_stats, aabb))

    indexed.sort(key=lambda item: (-item[0], item[1]))
    multi_module_or_containers = {0, 5, 6, 10, 12, 13, 14, 15, 20, 29, 33, 34}
    if len(indexed) >= 3:
        filtered_indexed = []
        for pos_u, item_u in enumerate(indexed):
            _sc_u, _id_u, det_u, poly_u, (area_u, _cx_u, _cy_u), (ux0, uy0, ux1, uy1) = item_u
            cls_u = det_u.get("class_index", det_u.get("model_index"))
            if not poly_u or area_u <= 0.0 or cls_u in multi_module_or_containers:
                filtered_indexed.append(item_u)
                continue
            child_polys: list[Sequence[Sequence[float]]] = []
            for pos_c, item_c in enumerate(indexed):
                if pos_c == pos_u:
                    continue
                _sc_c, _id_c, det_c, poly_c, (area_c, _cx_c, _cy_c), (cx0, cy0, cx1, cy1) = item_c
                if ux1 <= cx0 or cx1 <= ux0 or uy1 <= cy0 or cy1 <= uy0:
                    continue
                cls_c = det_c.get("class_index", det_c.get("model_index"))
                if not poly_c or area_c <= 0.0 or cls_c in multi_module_or_containers or area_u < 1.45 * area_c:
                    continue
                if not cfg.class_agnostic and cls_c != cls_u:
                    continue
                _iou_uc, cont_uc, _rat_uc = _polygon_overlap_metrics(poly_u, poly_c)
                if cont_uc >= 0.55 and all(
                    _polygon_overlap_metrics(poly_c, prev_p)[0] < 0.18
                    and _polygon_overlap_metrics(poly_c, prev_p)[1] < 0.20
                    for prev_p in child_polys
                ):
                    child_polys.append(poly_c)
                    if len(child_polys) >= 2:
                        break
            if len(child_polys) < 2:
                filtered_indexed.append(item_u)
        indexed = filtered_indexed
    if cfg.class_agnostic and len(indexed) >= 2:
        spanning_str_cls = {5, 6, 33}
        sub_str_cls = {2, 3, 4, 18}
        span_entries = [it for it in indexed if it[2].get("class_index", it[2].get("model_index")) in spanning_str_cls and it[3]]
        if span_entries:
            pruned_sub: list[Any] = []
            for item_s in indexed:
                c_s = item_s[2].get("class_index", item_s[2].get("model_index"))
                p_s = item_s[3]
                a_s = float(item_s[4][0])
                if c_s in sub_str_cls and p_s and a_s > 0.0:
                    ax0, ay0, ax1, ay1 = item_s[5]
                    nested_in_str = False
                    for sp_it in span_entries:
                        bx0, by0, bx1, by1 = sp_it[5]
                        if ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0:
                            continue
                        if float(sp_it[4][0]) < 1.35 * a_s:
                            continue
                        _iou_v, cont_v, _ar_v = _polygon_overlap_metrics(p_s, sp_it[3])
                        if cont_v >= cfg.containment_threshold:
                            nested_in_str = True
                            break
                    if nested_in_str:
                        continue
                pruned_sub.append(item_s)
            indexed = pruned_sub
    kept: list[tuple[dict[str, Any], Sequence[Sequence[float]], tuple[float, float, float], tuple[float, float, float, float]]] = []

    for _score, _idx, det, poly, (_area, cx, cy), (ax0, ay0, ax1, ay1) in indexed:
        if not poly:
            kept.append((det, poly, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0)))
            continue
        cls_id = det.get("class_index", det.get("model_index"))
        layout_containers = {0, 5, 6, 10, 12, 13, 20, 33, 34}
        suppressed = False
        for k_det, k_poly, (_k_area, kcx, kcy), (bx0, by0, bx1, by1) in kept:
            if not k_poly:
                continue
            k_cls = k_det.get("class_index", k_det.get("model_index"))
            same_cls = (cls_id == k_cls)
            if not same_cls and not cfg.class_agnostic:
                continue
            if cfg.distance_threshold_m is not None and math.hypot(cx - kcx, cy - kcy) <= cfg.distance_threshold_m:
                suppressed = True
                break
            if ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0:
                continue
            iou_val, containment_val, area_ratio = _polygon_overlap_metrics(poly, k_poly)
            if iou_val >= cfg.iou_threshold:
                suppressed = True
                break
            if same_cls and containment_val >= cfg.containment_threshold:
                suppressed = True
                break
            if (
                not same_cls
                and cls_id not in layout_containers
                and k_cls not in layout_containers
                and containment_val >= cfg.containment_threshold
                and area_ratio <= 4.5
            ):
                suppressed = True
                break
        if not suppressed:
            kept.append((det, poly, (_area, cx, cy), (ax0, ay0, ax1, ay1)))

    return [item[0] for item in kept]
