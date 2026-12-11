"""Oriented bounding-box geometry helpers."""
from __future__ import annotations

from dataclasses import dataclass, replace
import math
from typing import Iterable
import numpy as np
from shapely.geometry import Polygon, box


class OBBError(ValueError):
    pass


def _validate_xywha(cx: float, cy: float, width: float, height: float, angle_rad: float) -> None:
    vals = np.asarray([cx, cy, width, height, angle_rad], dtype=float)
    if not np.isfinite(vals).all():
        raise OBBError("OBB values must be finite")
    if width <= 0 or height <= 0:
        raise OBBError("OBB width and height must be positive")


def xywha_to_polygon(cx: float, cy: float, width: float, height: float, angle_rad: float) -> np.ndarray:
    """Convert centre/size/radians to ordered corners in image pixel coordinates.

    Positive angle rotates clockwise on screen because image y increases downward.
    Corner sequence is TL, TR, BR, BL when angle is zero.
    """
    _validate_xywha(cx, cy, width, height, angle_rad)
    local = np.array([
        [-width / 2, -height / 2],
        [ width / 2, -height / 2],
        [ width / 2,  height / 2],
        [-width / 2,  height / 2],
    ], dtype=float)
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    rot = np.array([[c, -s], [s, c]], dtype=float)
    return local @ rot.T + np.array([cx, cy], dtype=float)


def polygon_to_xywha(points: Iterable[Iterable[float]]) -> tuple[float, float, float, float, float]:
    """Fit the minimum-area enclosing rectangle to a 4+ vertex polygon."""
    pts = np.asarray(list(points), dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 3 or not np.isfinite(pts).all():
        raise OBBError("Polygon must contain at least three finite XY vertices")
    poly = Polygon(pts)
    if not poly.is_valid or poly.area <= 0:
        raise OBBError("Polygon is invalid or has zero area")
    coords = np.asarray(poly.exterior.coords[:-1], dtype=float)
    best = None
    best_area = float("inf")
    for i in range(len(coords)):
        edge = coords[(i + 1) % len(coords)] - coords[i]
        norm = np.linalg.norm(edge)
        if norm <= 1e-12:
            continue
        ux, uy = edge / norm
        vx, vy = -uy, ux
        u = coords[:, 0] * ux + coords[:, 1] * uy
        v = coords[:, 0] * vx + coords[:, 1] * vy
        u0, u1 = float(u.min()), float(u.max())
        v0, v1 = float(v.min()), float(v.max())
        w, h = u1 - u0, v1 - v0
        area = w * h
        if area < best_area:
            best_area = area
            cu, cv = (u0 + u1) / 2, (v0 + v1) / 2
            cx, cy = cu * ux + cv * vx, cu * uy + cv * vy
            best = (cx, cy, w, h, math.atan2(uy, ux))
    if best is None:
        raise OBBError("Unable to fit rectangle")
    cx, cy, w, h, ang = best
    # Canonicalize width >= height and angle to [-pi/2, pi/2).
    if h > w:
        w, h = h, w
        ang += math.pi / 2
    ang = (ang + math.pi / 2) % math.pi - math.pi / 2
    return float(cx), float(cy), float(w), float(h), float(ang)


def polygon_iou(a: Iterable[Iterable[float]], b: Iterable[Iterable[float]]) -> float:
    pa, pb = Polygon(np.asarray(list(a), dtype=float)), Polygon(np.asarray(list(b), dtype=float))
    if not pa.is_valid or not pb.is_valid or pa.area <= 0 or pb.area <= 0:
        return 0.0
    union = pa.union(pb).area
    return float(pa.intersection(pb).area / union) if union > 0 else 0.0


def clip_polygon(points: Iterable[Iterable[float]], width: int, height: int) -> np.ndarray:
    if width <= 0 or height <= 0:
        raise OBBError("Image dimensions must be positive")
    poly = Polygon(np.asarray(list(points), dtype=float))
    if not poly.is_valid or poly.area <= 0:
        raise OBBError("Input polygon is invalid")
    clipped = poly.intersection(box(0, 0, width, height))
    if clipped.is_empty or clipped.geom_type != "Polygon" or clipped.area <= 0:
        raise OBBError("Polygon does not intersect image bounds as a single polygon")
    return np.asarray(clipped.exterior.coords[:-1], dtype=float)


@dataclass(frozen=True)
class OBBDetection:
    polygon: tuple[tuple[float, float], ...]
    confidence: float
    class_index: int
    source_id: str | None = None
    # Stable identity of one source-frame observation. It remains constant when
    # that observation is registered into map coordinates or deduplicated.
    source_detection_id: str | None = None
    # Additional raw-frame observations represented by one deduplicated map box.
    source_detection_aliases: tuple[str, ...] = ()


def deduplicate_detections(
    detections: Iterable[OBBDetection], *, iou_threshold: float = 0.5, class_aware: bool = True
) -> list[OBBDetection]:
    """Greedy polygon NMS. Ties preserve input order for deterministic results."""
    if not 0 <= iou_threshold <= 1:
        raise OBBError("iou_threshold must be between 0 and 1")
    items = list(detections)
    for det in items:
        if not math.isfinite(det.confidence) or not 0 <= det.confidence <= 1:
            raise OBBError("Detection confidence must be in [0,1]")
        if len(det.polygon) < 3:
            raise OBBError("Detection polygon must have at least 3 points")
    ordered = sorted(enumerate(items), key=lambda item: (-item[1].confidence, item[0]))
    kept: list[OBBDetection] = []
    for _, candidate in ordered:
        if any((not class_aware or candidate.class_index == other.class_index)
               and polygon_iou(candidate.polygon, other.polygon) > iou_threshold for other in kept):
            continue
        kept.append(candidate)
    return kept


def deduplicate_tile_detections(
    detections: Iterable[OBBDetection],
    *,
    iou_threshold: float = 0.45,
    center_distance_ratio: float = 0.25,
) -> list[OBBDetection]:
    """Remove cross-tile repeats without collapsing nearby same-class issues.

    Ultralytics already performs per-tile NMS. This function only compares boxes
    emitted by different tiles and requires both high polygon IoU and very close
    centers. The center-distance gate protects two real neighbouring issues
    whose fitted OBBs overlap because their footprints are adjacent or touch.
    """
    if not 0.0 <= iou_threshold <= 1.0:
        raise OBBError("iou_threshold must be in [0,1]")
    if not math.isfinite(center_distance_ratio) or center_distance_ratio < 0:
        raise OBBError("center_distance_ratio must be finite and non-negative")

    items = list(detections)
    ordered = sorted(enumerate(items), key=lambda item: (-item[1].confidence, item[0]))
    kept: list[OBBDetection] = []

    def center_and_scale(det: OBBDetection) -> tuple[float, float, float]:
        poly = Polygon(np.asarray(det.polygon, dtype=float))
        if not poly.is_valid or poly.area <= 0:
            raise OBBError("Detection polygon must be valid and have positive area")
        centroid = poly.centroid
        return float(centroid.x), float(centroid.y), math.sqrt(float(poly.area))

    metadata = {id(det): center_and_scale(det) for det in items}
    for _, candidate in ordered:
        duplicate_index = None
        cx, cy, scale = metadata[id(candidate)]
        for kept_index, other in enumerate(kept):
            # Same-tile duplicates are handled by the detector's own NMS and
            # should not be silently removed by this cross-tile reconciliation.
            if candidate.source_id and other.source_id and candidate.source_id == other.source_id:
                continue
            if candidate.class_index != other.class_index:
                continue
            if polygon_iou(candidate.polygon, other.polygon) <= iou_threshold:
                continue
            ox, oy, other_scale = metadata[id(other)]
            distance = math.hypot(cx - ox, cy - oy)
            if distance <= center_distance_ratio * min(scale, other_scale):
                duplicate_index = kept_index
                break
        if duplicate_index is None:
            kept.append(candidate)
        else:
            # Keep one canonical geometric detection while retaining the IDs of
            # every source-frame observation it represents. Review/export can map
            # all corresponding raw images to the same persistent review record.
            canonical = kept[duplicate_index]
            aliases = set(canonical.source_detection_aliases)
            aliases.update(candidate.source_detection_aliases)
            if candidate.source_detection_id and candidate.source_detection_id != canonical.source_detection_id:
                aliases.add(candidate.source_detection_id)
            aliases.discard(canonical.source_detection_id)
            kept[duplicate_index] = replace(canonical, source_detection_aliases=tuple(sorted(aliases)))
    return kept
