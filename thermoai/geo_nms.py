"""Geospatial Non-Maximum Suppression (Geo-NMS) using ground coordinates and optional camera pose."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence


@dataclass(frozen=True)
class GeoNMSConfig:
    """Configuration for geospatial duplicate suppression."""

    iou_threshold: float = 0.40
    distance_threshold_m: float | None = None
    class_agnostic: bool = False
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


def _polygon_iou(pts_a: Sequence[Sequence[float]], pts_b: Sequence[Sequence[float]]) -> float:
    """Compute exact polygon IoU via Shapely when available, falling back to AABB IoU."""
    try:
        from shapely.geometry import Polygon

        poly_a = Polygon(pts_a)
        poly_b = Polygon(pts_b)
        if not poly_a.is_valid:
            poly_a = poly_a.buffer(0)
        if not poly_b.is_valid:
            poly_b = poly_b.buffer(0)
        union = poly_a.union(poly_b).area
        if union <= 1e-12:
            return 0.0
        return float(poly_a.intersection(poly_b).area / union)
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
            return 0.0
        inter = (ix1 - ix0) * (iy1 - iy0)
        union = max(1e-12, (ax1 - ax0) * (ay1 - ay0) + (bx1 - bx0) * (by1 - by0) - inter)
        return inter / union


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

    indexed: list[tuple[float, int, dict[str, Any], Sequence[Sequence[float]], tuple[float, float, float]]] = []
    for idx, det in enumerate(detections):
        poly = det.get("geo_polygon") or det.get("polygon") or []
        if len(poly) < 3:
            indexed.append((_pose_score(det, cfg.prefer_nadir), idx, dict(det), (), (0.0, 0.0, 0.0)))
            continue
        geom_stats = _polygon_area_and_centroid(poly)
        indexed.append((_pose_score(det, cfg.prefer_nadir), idx, dict(det), poly, geom_stats))

    indexed.sort(key=lambda item: (-item[0], item[1]))
    kept: list[tuple[dict[str, Any], Sequence[Sequence[float]], tuple[float, float, float]]] = []

    for _score, _idx, det, poly, (_area, cx, cy) in indexed:
        if not poly:
            kept.append((det, poly, (0.0, 0.0, 0.0)))
            continue
        cls_id = det.get("class_index", det.get("model_index"))
        suppressed = False
        for k_det, k_poly, (_k_area, kcx, kcy) in kept:
            if not k_poly:
                continue
            if not cfg.class_agnostic:
                k_cls = k_det.get("class_index", k_det.get("model_index"))
                if cls_id != k_cls:
                    continue
            if cfg.distance_threshold_m is not None and math.hypot(cx - kcx, cy - kcy) <= cfg.distance_threshold_m:
                suppressed = True
                break
            if _polygon_iou(poly, k_poly) >= cfg.iou_threshold:
                suppressed = True
                break
        if not suppressed:
            kept.append((det, poly, (_area, cx, cy)))

    return [item[0] for item in kept]
