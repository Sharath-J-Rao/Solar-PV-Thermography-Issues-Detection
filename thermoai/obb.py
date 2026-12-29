"""Oriented bounding-box geometry helpers."""
from __future__ import annotations

from dataclasses import dataclass, replace
import logging
import math
from numbers import Integral
from typing import Any, Callable, Iterable
import numpy as np
from shapely.geometry import Polygon, box
try:
    from shapely.strtree import STRtree
except ImportError:  # pragma: no cover - optional on older Shapely builds
    STRtree = None


class OBBError(ValueError):
    """Domain exception raised for obberror failures."""
    pass


MODEL_CLASS_COUNT = 41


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
    hull = poly.convex_hull
    hull_ring = hull.exterior if getattr(hull, "geom_type", "") == "Polygon" else poly.exterior
    coords = np.asarray(hull_ring.coords[:-1], dtype=float)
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


def _valid_polygon(points: Iterable[Iterable[float]]) -> Polygon | None:
    """Build a valid polygon once, returning None for malformed geometry."""
    try:
        values = np.asarray(list(points), dtype=float)
        if values.ndim != 2 or values.shape[1] != 2 or len(values) < 3 or not np.isfinite(values).all():
            return None
        polygon = Polygon(values)
        return polygon if polygon.is_valid and polygon.area > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _polygon_iou_cached(a: Polygon, b: Polygon) -> float:
    """Calculate IoU from cached polygons without constructing a union geometry."""
    ax0, ay0, ax1, ay1 = a.bounds
    bx0, by0, bx1, by1 = b.bounds
    if ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0:
        return 0.0
    area_a, area_b = float(a.area), float(b.area)
    if area_a <= 0.0 or area_b <= 0.0:
        return 0.0
    intersection = float(a.intersection(b).area)
    union = area_a + area_b - intersection
    return intersection / union if union > 0.0 else 0.0


def _build_grid_fallback(valid: list[tuple[int, Polygon]]) -> dict[str, Any]:
    """Build a lightweight 2D spatial hash grid fallback so STRtree failures never degrade to unbounded O(N^2)."""
    if not valid:
        return {"cell": 1.0, "buckets": {}}
    spans = []
    bounds_list = []
    for idx, poly in valid:
        b = poly.bounds
        bounds_list.append((idx, b))
        spans.append(max(b[2] - b[0], b[3] - b[1]))
    med_span = float(np.median(spans)) if spans else 1.0
    cell = max(1e-6, med_span * 2.0)
    buckets: dict[tuple[int, int], list[int]] = {}
    for idx, (x0, y0, x1, y1) in bounds_list:
        gx0, gy0 = int(math.floor(x0 / cell)), int(math.floor(y0 / cell))
        gx1, gy1 = int(math.floor(x1 / cell)), int(math.floor(y1 / cell))
        # Guard pathological oversized boxes against flooding grid buckets
        if (gx1 - gx0 + 1) * (gy1 - gy0 + 1) > 64:
            buckets.setdefault((-999999, -999999), []).append(idx)
            continue
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                buckets.setdefault((gx, gy), []).append(idx)
    return {"cell": cell, "buckets": buckets}


def _query_grid_fallback(grid: dict[str, Any], polygon: Polygon) -> set[int]:
    cell = float(grid["cell"])
    buckets: dict[tuple[int, int], list[int]] = grid["buckets"]
    x0, y0, x1, y1 = polygon.bounds
    gx0, gy0 = int(math.floor(x0 / cell)), int(math.floor(y0 / cell))
    gx1, gy1 = int(math.floor(x1 / cell)), int(math.floor(y1 / cell))
    out: set[int] = set(buckets.get((-999999, -999999), ()))
    if (gx1 - gx0 + 1) * (gy1 - gy0 + 1) > 256:
        for vals in buckets.values():
            out.update(vals)
        return out
    for gx in range(gx0, gx1 + 1):
        for gy in range(gy0, gy1 + 1):
            hits = buckets.get((gx, gy))
            if hits:
                out.update(hits)
    return out


def _spatial_index(polygons: list[Polygon | None]):
    """Build an STRtree with fast Shapely 2.x integer-array path, lazy Shapely 1.x fallback, and grid fallback."""
    valid = [(index, poly) for index, poly in enumerate(polygons) if poly is not None]
    if not valid:
        return None, {}, {}, None
    geoms = [poly for _, poly in valid]
    tree_indices = [index for index, _ in valid]
    identity_to_indices: dict[int, list[int]] = {}
    wkb_to_indices: dict[bytes, list[int]] = {"__lazy_geoms__": valid}  # type: ignore[dict-item]
    if STRtree is None:
        logging.warning("Shapely STRtree unavailable; using grid-partitioned spatial index for %d polygons.", len(valid))
        wkb_to_indices["__grid_fallback__"] = _build_grid_fallback(valid)  # type: ignore[assignment]
        return None, identity_to_indices, wkb_to_indices, tree_indices
    try:
        return STRtree(geoms), identity_to_indices, wkb_to_indices, tree_indices
    except Exception:
        logging.warning("Could not build OBB STRtree; falling back to grid-partitioned spatial index.", exc_info=True)
        wkb_to_indices["__grid_fallback__"] = _build_grid_fallback(valid)  # type: ignore[assignment]
        return None, identity_to_indices, wkb_to_indices, tree_indices


def _spatial_candidates(tree: Any, identity_to_indices: dict[int, list[int]],
                        wkb_to_indices: dict[bytes, list[int]], tree_indices: list[int] | None,
                        polygon: Polygon, polygon_count: int) -> set[int]:
    if tree is None:
        grid = wkb_to_indices.get("__grid_fallback__") if isinstance(wkb_to_indices, dict) else None  # type: ignore[arg-type]
        if isinstance(grid, dict):
            return _query_grid_fallback(grid, polygon)
        return set(range(polygon_count))
    try:
        found = tree.query(polygon)
        if isinstance(found, np.ndarray) and np.issubdtype(found.dtype, np.integer):
            if found.size == 0:
                return set()
            if tree_indices is not None and len(tree_indices) == polygon_count and tree_indices[-1] == polygon_count - 1:
                return set(found.tolist())
            if tree_indices is not None:
                n_ti = len(tree_indices)
                return {tree_indices[idx_i] for idx_i in found.tolist() if 0 <= idx_i < n_ti}
            return set()
        result: set[int] = set()
        for item in found:
            if isinstance(item, (int, np.integer)):
                local_index = int(item)
                if tree_indices is not None and 0 <= local_index < len(tree_indices):
                    result.add(tree_indices[local_index])
            else:
                if "__lazy_geoms__" in wkb_to_indices:  # type: ignore[operator]
                    lazy_valid = wkb_to_indices.pop("__lazy_geoms__")  # type: ignore[arg-type]
                    for idx_v, poly_v in lazy_valid:  # type: ignore[attr-defined]
                        identity_to_indices.setdefault(id(poly_v), []).append(idx_v)
                        wkb_to_indices.setdefault(bytes(poly_v.wkb), []).append(idx_v)
                matched = identity_to_indices.get(id(item))
                if matched is None:
                    try:
                        matched = wkb_to_indices.get(bytes(item.wkb), ())
                    except Exception:
                        matched = ()
                result.update(matched)
        return result
    except Exception:
        logging.warning("OBB STRtree query failed; switching to grid-partitioned spatial fallback.", exc_info=True)
        if isinstance(wkb_to_indices, dict):
            grid = wkb_to_indices.get("__grid_fallback__")  # type: ignore[arg-type]
            if not isinstance(grid, dict) and "__lazy_geoms__" in wkb_to_indices:  # type: ignore[operator]
                grid = _build_grid_fallback(wkb_to_indices["__lazy_geoms__"])  # type: ignore[arg-type]
                wkb_to_indices["__grid_fallback__"] = grid  # type: ignore[assignment]
            if isinstance(grid, dict):
                return _query_grid_fallback(grid, polygon)
        return set(range(polygon_count))


def polygon_iou(a: Iterable[Iterable[float]], b: Iterable[Iterable[float]]) -> float:
    """Execute polygon iou."""
    pa, pb = _valid_polygon(a), _valid_polygon(b)
    if pa is None or pb is None:
        return 0.0
    return float(_polygon_iou_cached(pa, pb))


def clip_polygon(points: Iterable[Iterable[float]], width: int, height: int) -> np.ndarray:
    """Execute clip polygon."""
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
    """Encapsulates obbdetection state and operations."""
    polygon: tuple[tuple[float, float], ...]
    confidence: float
    class_index: int
    source_id: str | None = None
    # Stable identity of one source-frame observation. It remains constant when
    # that observation is registered into map coordinates or deduplicated.
    source_detection_id: str | None = None
    # Additional raw-frame observations represented by one deduplicated map box.
    source_detection_aliases: tuple[str, ...] = ()
    # Optional trusted per-view score in [0, 1]; None preserves confidence-only NMS.
    view_weight: float | None = None
    # Stable hash of the original raw frame; aliases are merged only across unique frames.
    source_frame_id: str | None = None
    source_frame_aliases: tuple[str, ...] = ()
    # Set only when sub-threshold detections are supported by distinct raw frames.
    consensus_frame_count: int = 0
    consensus_promoted: bool = False
    # Logical identity/provenance for a defect reconstructed from adjacent tiles.
    logical_defect_id: str | None = None
    stitched_fragment_count: int = 1
    stitched_source_ids: tuple[str, ...] = ()
    stitch_method: str | None = None
    # Optional radiometric measurements extracted from calibrated raw frames.
    t_max_c: float | None = None
    t_min_c: float | None = None
    t_mean_c: float | None = None
    t_hot_statistic_c: float | None = None
    t_ref_c: float | None = None
    delta_t_c: float | None = None
    measurement_state: str | None = None
    measurement_quality: str | None = None
    # Spatially nearest 2 raw images and inverse-homography pixel markers.
    nearest_raw_images: tuple[str, ...] = ()
    raw_image_markers: tuple[dict[str, Any], ...] = ()
    # Original model class before any technology-dependent consolidation.
    raw_yolo_class_index: int | None = None
    radiometric_traceability: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        """Reject class IDs outside the canonical model taxonomy at the boundary.

        This catches malformed detector outputs before tile merging, GeoJSON
        export, or persistent review storage can assign meaning to an unknown
        class. NumPy integer scalars are accepted and normalized to ``int``.
        """
        value = self.class_index
        if isinstance(value, bool) or not isinstance(value, Integral):
            raise OBBError("Detection class_index must be an integer in [0, 40]")
        if not 0 <= int(value) < MODEL_CLASS_COUNT:
            raise OBBError("Detection class_index must be an integer in [0, 40]")
        object.__setattr__(self, "class_index", int(value))
        # Apply the same taxonomy guard to recorded model provenance.
        raw_index = self.raw_yolo_class_index
        if raw_index is not None:
            if isinstance(raw_index, bool) or not isinstance(raw_index, Integral) or not 0 <= int(raw_index) < MODEL_CLASS_COUNT:
                raise OBBError("Detection raw_yolo_class_index must be an integer in [0, 40]")
            object.__setattr__(self, "raw_yolo_class_index", int(raw_index))


def pose_view_weight(
    off_nadir_angle_deg: float | None,
    raw_polygon: Iterable[Iterable[float]],
    image_width: int | None,
    image_height: int | None,
) -> float | None:
    """Compute a conservative view score from an explicit off-nadir angle.

    No yaw/pitch inference is attempted. The outer 10% image margin receives a
    0.5 centre penalty, following the production roadmap's nadir/centre preference.
    Missing or invalid camera metadata returns None so legacy NMS is unchanged.
    """
    if off_nadir_angle_deg is None or image_width is None or image_height is None:
        return None
    try:
        angle = float(off_nadir_angle_deg)
        width, height = int(image_width), int(image_height)
        points = np.asarray(list(raw_polygon), dtype=float)
        if (not math.isfinite(angle) or not 0.0 <= angle <= 90.0 or width <= 0 or height <= 0
                or points.ndim != 2 or points.shape[1] != 2 or len(points) < 3
                or not np.isfinite(points).all()):
            return None
        cx, cy = points.mean(axis=0)
        edge_margin = 0.10
        at_edge = (cx < width * edge_margin or cx > width * (1.0 - edge_margin)
                   or cy < height * edge_margin or cy > height * (1.0 - edge_margin))
        center_weight = 0.5 if at_edge else 1.0
        return float(max(0.0, min(1.0, math.cos(math.radians(angle)) ** 2 * center_weight)))
    except (TypeError, ValueError, OverflowError):
        return None


SPANNING_STRING_CLASS_INDICES: frozenset[int] = frozenset({5, 6, 33})
SUB_STRING_THERMAL_CLASS_INDICES: frozenset[int] = frozenset({
    2, 3, 4, 18,
})


def suppress_subdefects_inside_spanning_strings(
    detections: Iterable[OBBDetection],
    *,
    containment_threshold: float = 0.65,
    min_area_ratio: float = 1.35,
) -> list[OBBDetection]:
    """Suppress redundant single-module/hotspot boxes contained inside an active String Hot / CB Offline.

    Preserves the spanning string/combiner detection even when a nested Module Hot or Hotspot
    had a higher raw confidence score.
    """
    items = list(detections)
    if len(items) < 2:
        return items
    has_spanning = any(int(d.class_index) in SPANNING_STRING_CLASS_INDICES for d in items)
    if not has_spanning:
        return items
    polygons = [_valid_polygon(d.polygon) for d in items]
    spanning_indices = [
        i for i, d in enumerate(items)
        if int(d.class_index) in SPANNING_STRING_CLASS_INDICES and polygons[i] is not None
    ]
    if not spanning_indices:
        return items
    span_polys = [polygons[i] for i in spanning_indices]
    tree, id_map, wkb_map, tree_indices = _spatial_index(span_polys)
    suppressed: set[int] = set()
    for idx, det in enumerate(items):
        if int(det.class_index) not in SUB_STRING_THERMAL_CLASS_INDICES:
            continue
        sub_poly = polygons[idx]
        if sub_poly is None:
            continue
        sub_area = float(sub_poly.area)
        if sub_area <= 0.0:
            continue
        hits = _spatial_candidates(tree, id_map, wkb_map, tree_indices, sub_poly, len(span_polys))
        for h_pos in hits:
            sp_poly = span_polys[h_pos]
            if sp_poly is None or float(sp_poly.area) < min_area_ratio * sub_area:
                continue
            inter = float(sub_poly.intersection(sp_poly).area)
            if (inter / sub_area) >= containment_threshold:
                suppressed.add(idx)
                break
    if not suppressed:
        return items
    return [d for i, d in enumerate(items) if i not in suppressed]


def deduplicate_detections(
    detections: Iterable[OBBDetection], *, iou_threshold: float = 0.5, class_aware: bool = True
) -> list[OBBDetection]:
    """Greedy polygon NMS with cached polygons and spatial candidate lookup."""
    if not 0 <= iou_threshold <= 1:
        raise OBBError("iou_threshold must be between 0 and 1")
    raw_items = list(detections)
    items = suppress_subdefects_inside_spanning_strings(raw_items) if not class_aware else raw_items
    for det in items:
        if not math.isfinite(det.confidence) or not 0 <= det.confidence <= 1:
            raise OBBError("Detection confidence must be in [0,1]")
    polygons = [_valid_polygon(det.polygon) for det in items]
    if any(poly is None for poly in polygons):
        raise OBBError("Detection polygon must be valid and have positive area")
    tree, identity_map, wkb_map, tree_indices = _spatial_index(polygons)
    multi_module_or_container_classes = {0, 5, 6, 10, 12, 13, 14, 15, 20, 29, 33, 34}
    umbrella_suppressed: set[int] = set()
    if len(items) >= 3:
        for idx_u, det_u in enumerate(items):
            if int(det_u.class_index) in multi_module_or_container_classes:
                continue
            poly_u = polygons[idx_u]
            if poly_u is None:
                continue
            area_u = float(poly_u.area)
            nearby_u = _spatial_candidates(tree, identity_map, wkb_map, tree_indices, poly_u, len(items))
            contained_children: list[Polygon] = []
            for idx_c in sorted(nearby_u):
                if idx_c == idx_u:
                    continue
                det_c = items[idx_c]
                if int(det_c.class_index) in multi_module_or_container_classes:
                    continue
                if class_aware and det_c.class_index != det_u.class_index:
                    continue
                poly_c = polygons[idx_c]
                if poly_c is None:
                    continue
                area_c = float(poly_c.area)
                if area_c <= 0.0 or area_u < 1.45 * area_c:
                    continue
                if (float(poly_u.intersection(poly_c).area) / area_c) >= 0.55:
                    if all(
                        _polygon_iou_cached(poly_c, prev_p) < 0.18
                        and (float(poly_c.intersection(prev_p).area) / max(1e-9, min(area_c, float(prev_p.area)))) < 0.20
                        for prev_p in contained_children
                    ):
                        contained_children.append(poly_c)
                        if len(contained_children) >= 2:
                            umbrella_suppressed.add(idx_u)
                            break
    order = [
        idx for idx in sorted(range(len(items)), key=lambda index: (-items[index].confidence, index))
        if idx not in umbrella_suppressed
    ]
    kept_indices: list[int] = []
    kept_index_set: set[int] = set()
    for candidate_index in order:
        candidate = items[candidate_index]
        candidate_poly = polygons[candidate_index]
        if candidate_poly is None:
            continue
        nearby = _spatial_candidates(tree, identity_map, wkb_map, tree_indices, candidate_poly, len(items))
        duplicate = False
        # STRtree returns only intersecting bounding boxes. Intersect that set
        # with the retained indices rather than walking every retained polygon.
        for other_index in sorted(nearby.intersection(kept_index_set)):
            other = items[other_index]
            if class_aware and candidate.class_index != other.class_index:
                continue
            other_poly = polygons[other_index]
            if other_poly is None:
                continue
            if _polygon_iou_cached(candidate_poly, other_poly) > iou_threshold:
                duplicate = True
                break
        if not duplicate:
            kept_indices.append(candidate_index)
            kept_index_set.add(candidate_index)
    return [items[index] for index in kept_indices]


def deduplicate_tile_detections(
    detections: Iterable[OBBDetection],
    *,
    iou_threshold: float = 0.45,
    center_distance_ratio: float = 0.25,
    class_agnostic: bool = False,
    ground_transform: Iterable[float] | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> list[OBBDetection]:
    """Remove cross-tile repeats without relying on mutable object identities.

    Geometry is cached in parallel arrays and an STRtree limits comparisons to
    intersecting bounds. Invalid model polygons are logged and skipped instead
    of aborting the complete orthomosaic run.
    """
    if class_agnostic:
        detections = suppress_subdefects_inside_spanning_strings(detections)
    if not 0.0 <= iou_threshold <= 1.0:
        raise OBBError("iou_threshold must be in [0,1]")
    if not math.isfinite(center_distance_ratio) or center_distance_ratio < 0:
        raise OBBError("center_distance_ratio must be finite and non-negative")

    # Use the native raster affine for ground-space comparisons, retaining
    # original pixel geometry and provenance for review/export. Translation
    # cancels in all overlap and distance tests; omit it for numeric stability.
    linear = None
    if ground_transform is not None:
        coefficients = np.asarray(tuple(ground_transform)[:6], dtype=float)
        if coefficients.shape != (6,) or not np.isfinite(coefficients).all():
            raise OBBError("Ground transform must contain six finite affine coefficients")
        linear = coefficients[[0, 1, 3, 4]].reshape(2, 2)
        determinant = float(np.linalg.det(linear))
        if not math.isfinite(determinant) or determinant == 0:
            raise OBBError("Ground transform must be invertible")

    valid_items: list[OBBDetection] = []
    polygons: list[Polygon | None] = []
    metadata: list[tuple[float, float, float] | None] = []
    for index, det in enumerate(detections):
        if not math.isfinite(det.confidence) or not 0 <= det.confidence <= 1:
            logging.warning("Skipping tile detection %d with invalid confidence", index)
            continue
        poly = _valid_polygon(det.polygon)
        if poly is not None and linear is not None:
            poly = _valid_polygon(np.asarray(det.polygon, dtype=float) @ linear.T)
            if poly is None:
                raise OBBError("Ground transformation produced invalid detection geometry")
        if poly is None:
            logging.warning("Skipping invalid/zero-area tile detection %d (source=%s)", index, det.source_id)
            continue
        centroid = poly.centroid
        valid_items.append(det)
        polygons.append(poly)
        metadata.append((float(centroid.x), float(centroid.y), math.sqrt(float(poly.area))))

    tree, identity_map, wkb_map, tree_indices = _spatial_index(polygons)
    def priority(index: int) -> tuple[float, int]:
        detection = valid_items[index]
        weight = detection.view_weight
        if weight is None or not math.isfinite(float(weight)) or not 0.0 <= float(weight) <= 1.0:
            weight = 1.0
        return (-float(detection.confidence) * float(weight), index)

    multi_module_or_container_classes = {0, 5, 6, 10, 12, 13, 14, 15, 20, 29, 33, 34}
    umbrella_suppressed: set[int] = set()
    if len(valid_items) >= 3:
        for idx_u, det_u in enumerate(valid_items):
            if cancel_check is not None and (idx_u & 63) == 0:
                cancel_check()
            if int(det_u.class_index) in multi_module_or_container_classes:
                continue
            poly_u = polygons[idx_u]
            if poly_u is None:
                continue
            area_u = float(poly_u.area)
            nearby_u = _spatial_candidates(tree, identity_map, wkb_map, tree_indices, poly_u, len(valid_items))
            contained_children: list[Polygon] = []
            for idx_c in sorted(nearby_u):
                if idx_c == idx_u:
                    continue
                det_c = valid_items[idx_c]
                if int(det_c.class_index) in multi_module_or_container_classes:
                    continue
                if not class_agnostic and det_c.class_index != det_u.class_index:
                    continue
                poly_c = polygons[idx_c]
                if poly_c is None:
                    continue
                area_c = float(poly_c.area)
                if area_c <= 0.0 or area_u < 1.45 * area_c:
                    continue
                inter_uc = float(poly_u.intersection(poly_c).area)
                if (inter_uc / area_c) >= 0.55:
                    if all(
                        _polygon_iou_cached(poly_c, prev_p) < 0.18
                        and (float(poly_c.intersection(prev_p).area) / max(1e-9, min(area_c, float(prev_p.area)))) < 0.20
                        for prev_p in contained_children
                    ):
                        contained_children.append(poly_c)
                        if len(contained_children) >= 2:
                            umbrella_suppressed.add(idx_u)
                            break

    order = [idx for idx in sorted(range(len(valid_items)), key=priority) if idx not in umbrella_suppressed]
    kept: list[OBBDetection] = []
    kept_polygons: list[Polygon] = []
    kept_metadata: list[tuple[float, float, float]] = []
    kept_source_indices: list[int] = []
    kept_position_by_source_index: dict[int, int] = {}
    for _step_i, candidate_index in enumerate(order):
        if cancel_check is not None and (_step_i & 63) == 0:
            cancel_check()
        candidate = valid_items[candidate_index]
        candidate_poly = polygons[candidate_index]
        candidate_meta = metadata[candidate_index]
        if candidate_poly is None or candidate_meta is None:
            continue
        cx, cy, scale = candidate_meta
        nearby = _spatial_candidates(tree, identity_map, wkb_map, tree_indices, candidate_poly, len(valid_items))
        duplicate_position = None
        # Resolve only the STRtree hits that have already been retained.
        # This avoids an O(N²) retained-list scan on large tile collections.
        candidate_kept_positions = sorted(
            kept_position_by_source_index[index]
            for index in nearby
            if index in kept_position_by_source_index
        )
        # Exempt layout containers {0,12,13,34} AND multi-module spanning defects {5,6,10,20,33}
        # so a single Hotspot or Module Hot inside a String Hot / Combiner Box Offline does not suppress the string!
        layout_container_classes = {0, 5, 6, 10, 12, 13, 20, 33, 34}
        for kept_position in candidate_kept_positions:
            other = kept[kept_position]
            other_poly = kept_polygons[kept_position]
            if not candidate_poly.intersects(other_poly):
                continue
            cand_area = float(candidate_poly.area)
            other_area = float(other_poly.area)
            if cand_area <= 0.0 or other_area <= 0.0:
                continue
            intersection = float(candidate_poly.intersection(other_poly).area)
            if intersection <= 0.0:
                continue
            union_area = cand_area + other_area - intersection
            overlap_iou = (intersection / union_area) if union_area > 0.0 else 0.0
            smaller_area = min(cand_area, other_area)
            larger_area = max(cand_area, other_area)
            containment_ratio = intersection / smaller_area
            area_ratio = larger_area / smaller_area if smaller_area > 0 else float("inf")
            if candidate.class_index != other.class_index:
                if not class_agnostic:
                    continue
                # Suppress cross-class overlaps and sub-module boxes contained inside a full-module
                # detection, without letting large table/string layout containers swallow single panels
                # and without merging cross-class frame aliases below.
                is_layout_pair = (
                    int(candidate.class_index) in layout_container_classes
                    or int(other.class_index) in layout_container_classes
                )
                if overlap_iou > iou_threshold or (
                    not is_layout_pair and containment_ratio >= 0.65 and area_ratio <= 4.5
                ):
                    duplicate_position = kept_position
                    break
                continue
            same_source = (candidate.source_id == other.source_id)

            # End-to-end / one-to-one detector heads can emit multiple overlapping or
            # nested query slots on the same module within a single tile or full frame.
            if same_source:
                is_duplicate = overlap_iou >= max(0.45, iou_threshold) or containment_ratio >= 0.65
            else:
                # Use intersection-over-smaller-area before applying any IoU
                # gate. This catches long string/table repeats and clipped seam slivers
                # even when a smaller prediction is contained inside a full module box.
                ox, oy, other_scale = kept_metadata[kept_position]
                close_centres = math.hypot(cx - ox, cy - oy) <= center_distance_ratio * min(scale, other_scale)
                is_duplicate = containment_ratio >= 0.65 or (
                    overlap_iou > iou_threshold and close_centres
                )

            if not is_duplicate:
                continue
            duplicate_position = kept_position
            break
        if duplicate_position is None:
            kept_position_by_source_index[candidate_index] = len(kept)
            kept.append(candidate)
            kept_polygons.append(candidate_poly)
            kept_metadata.append(candidate_meta)
            kept_source_indices.append(candidate_index)
            continue

        canonical = kept[duplicate_position]
        if canonical.class_index != candidate.class_index:
            continue
        aliases = set(canonical.source_detection_aliases)
        aliases.update(candidate.source_detection_aliases)
        if candidate.source_detection_id and candidate.source_detection_id != canonical.source_detection_id:
            aliases.add(candidate.source_detection_id)
        aliases.discard(canonical.source_detection_id)
        frame_aliases = set(canonical.source_frame_aliases)
        frame_aliases.update(candidate.source_frame_aliases)
        if candidate.source_frame_id and candidate.source_frame_id != canonical.source_frame_id:
            frame_aliases.add(candidate.source_frame_id)
        frame_aliases.discard(canonical.source_frame_id)
        # The canonical geometry is unchanged, so its parallel cached geometry remains valid.
        kept[duplicate_position] = replace(
            canonical, source_detection_aliases=tuple(sorted(aliases)),
            source_frame_aliases=tuple(sorted(frame_aliases)),
        )
    return kept


def distinct_source_frame_count(detection: OBBDetection) -> int:
    """Count unique raw survey frames represented by a deduplicated detection."""
    frames = {str(value).strip() for value in detection.source_frame_aliases if str(value).strip()}
    if detection.source_frame_id:
        frames.add(str(detection.source_frame_id).strip())
    return len(frames)


def polygon_geometric_centroid(points: Any) -> tuple[float, float]:
    """Return the signed-area geometric centroid (x, y) of a 2D polygon ring (origin-shifted for UTM precision)."""
    arr = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    if len(arr) == 0 or not np.isfinite(arr).all():
        raise OBBError("Polygon points must be finite 2D coordinates")
    if len(arr) >= 2 and np.allclose(arr[0], arr[-1], atol=1e-9, rtol=0.0):
        arr = arr[:-1]
    if len(arr) == 0:
        raise OBBError("Polygon ring contains no distinct vertices")
    if len(arr) < 3:
        return float(arr[:, 0].mean()), float(arr[:, 1].mean())
    origin_x, origin_y = float(arr[0, 0]), float(arr[0, 1])
    shifted = arr - np.array([origin_x, origin_y], dtype=np.float64)
    x0 = shifted[:, 0]
    y0 = shifted[:, 1]
    x1 = np.roll(x0, -1)
    y1 = np.roll(y0, -1)
    cross = (x0 * y1) - (x1 * y0)
    twice_area = float(cross.sum())
    if abs(twice_area) <= 1e-9:
        return float(arr[:, 0].mean()), float(arr[:, 1].mean())
    factor = 1.0 / (3.0 * twice_area)
    cx = origin_x + float(((x0 + x1) * cross).sum()) * factor
    cy = origin_y + float(((y0 + y1) * cross).sum()) * factor
    if not (math.isfinite(cx) and math.isfinite(cy)):
        return float(arr[:, 0].mean()), float(arr[:, 1].mean())
    return cx, cy
