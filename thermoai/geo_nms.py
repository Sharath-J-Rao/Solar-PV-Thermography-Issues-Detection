"""Geospatial Non-Maximum Suppression (Geo-NMS) using ground coordinates, cached Polygons, and STRtree."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Sequence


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


def _cached_shapely_overlap(poly_a: Any, area_a: float, poly_b: Any, area_b: float) -> tuple[float, float, float]:
    """Fast overlap metrics using pre-validated Shapely Polygons and cached areas."""
    if not poly_a.intersects(poly_b):
        return 0.0, 0.0, float("inf")
    inter = float(poly_a.intersection(poly_b).area)
    union = area_a + area_b - inter
    if union <= 1e-12 or inter <= 0.0:
        return 0.0, 0.0, float("inf")
    smaller = min(area_a, area_b)
    larger = max(area_a, area_b)
    containment = inter / smaller if smaller > 1e-12 else 0.0
    ratio = larger / smaller if smaller > 1e-12 else float("inf")
    return float(inter / union), float(containment), float(ratio)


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
        return _cached_shapely_overlap(poly_a, float(poly_a.area), poly_b, float(poly_b.area))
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
    cancel_check: Callable[[], None] | None = None,
) -> list[dict[str, Any]]:
    """Suppress duplicate detections in ground/map coordinate space using cached Polygons & STRtree."""
    cfg = config or GeoNMSConfig()
    if not detections:
        return []

    try:
        from shapely.geometry import Polygon as _ShpPoly
        from .obb import _spatial_candidates, _spatial_index
        has_shapely = True
    except Exception:
        _ShpPoly = None  # type: ignore[assignment]
        _spatial_candidates = None  # type: ignore[assignment]
        _spatial_index = None  # type: ignore[assignment]
        has_shapely = False

    # HR-64-STRTREE-GEONMS: Build & validate each Shapely polygon ONCE (O(N)) instead of O(N^2) reconstructions.
    indexed: list[tuple[float, int, dict[str, Any], Sequence[Sequence[float]], tuple[float, float, float], tuple[float, float, float, float], Any]] = []
    for idx, det in enumerate(detections):
        poly = det.get("geo_polygon") or det.get("polygon") or []
        if len(poly) < 3:
            indexed.append((_pose_score(det, cfg.prefer_nadir), idx, dict(det), (), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0), None))
            continue
        shp_obj = None
        if has_shapely and _ShpPoly is not None:
            try:
                cand_p = _ShpPoly(poly)
                if not cand_p.is_valid:
                    cand_p = cand_p.buffer(0)
                if not cand_p.is_empty and float(cand_p.area) > 0.0:
                    shp_obj = cand_p
            except Exception:
                shp_obj = None
        if shp_obj is not None:
            c_pt = shp_obj.centroid
            geom_stats = (float(shp_obj.area), float(c_pt.x), float(c_pt.y))
            aabb = tuple(float(v) for v in shp_obj.bounds)
        else:
            geom_stats = _polygon_area_and_centroid(poly)
            xs_p = [float(p[0]) for p in poly]
            ys_p = [float(p[1]) for p in poly]
            aabb = (min(xs_p), min(ys_p), max(xs_p), max(ys_p))
        indexed.append((_pose_score(det, cfg.prefer_nadir), idx, dict(det), poly, geom_stats, aabb, shp_obj))

    indexed.sort(key=lambda item: (-item[0], item[1]))
    multi_module_or_containers = {0, 5, 6, 10, 12, 13, 14, 15, 20, 29, 33, 34}

    def _pair_metrics(it_a: Any, it_b: Any) -> tuple[float, float, float]:
        sa, sb = it_a[6], it_b[6]
        if sa is not None and sb is not None:
            return _cached_shapely_overlap(sa, float(it_a[4][0]), sb, float(it_b[4][0]))
        return _polygon_overlap_metrics(it_a[3], it_b[3])

    # Pass 1: Umbrella multi-panel suppression via STRtree candidate lookup
    if len(indexed) >= 3:
        shp_list_1 = [it[6] for it in indexed]
        tree_1, id_map_1, wkb_map_1, tree_idx_1 = (
            _spatial_index(shp_list_1) if (has_shapely and _spatial_index is not None) else (None, {}, {}, [])
        )
        filtered_indexed = []
        for pos_u, item_u in enumerate(indexed):
            if cancel_check is not None and (pos_u & 63) == 0:
                cancel_check()
            _sc_u, _id_u, det_u, poly_u, (area_u, _cx_u, _cy_u), (ux0, uy0, ux1, uy1), shp_u = item_u
            cls_u = det_u.get("class_index", det_u.get("model_index"))
            if not poly_u or area_u <= 0.0 or cls_u in multi_module_or_containers:
                filtered_indexed.append(item_u)
                continue
            cand_positions = (
                sorted(_spatial_candidates(tree_1, id_map_1, wkb_map_1, tree_idx_1, shp_u, len(indexed)))
                if (tree_1 is not None and shp_u is not None and _spatial_candidates is not None)
                else range(len(indexed))
            )
            child_items: list[Any] = []
            for pos_c in cand_positions:
                if pos_c == pos_u:
                    continue
                item_c = indexed[pos_c]
                _sc_c, _id_c, det_c, poly_c, (area_c, _cx_c, _cy_c), (cx0, cy0, cx1, cy1), _shp_c = item_c
                if ux1 <= cx0 or cx1 <= ux0 or uy1 <= cy0 or cy1 <= uy0:
                    continue
                cls_c = det_c.get("class_index", det_c.get("model_index"))
                if not poly_c or area_c <= 0.0 or cls_c in multi_module_or_containers or area_u < 1.45 * area_c:
                    continue
                if not cfg.class_agnostic and cls_c != cls_u:
                    continue
                _iou_uc, cont_uc, _rat_uc = _pair_metrics(item_u, item_c)
                if cont_uc >= 0.55 and all(
                    _pair_metrics(item_c, prev_it)[0] < 0.18 and _pair_metrics(item_c, prev_it)[1] < 0.20
                    for prev_it in child_items
                ):
                    child_items.append(item_c)
                    if len(child_items) >= 2:
                        break
            if len(child_items) < 2:
                filtered_indexed.append(item_u)
        indexed = filtered_indexed

    # Pass 2: Spanning-string sub-defect suppression
    if cfg.class_agnostic and len(indexed) >= 2:
        spanning_str_cls = {5, 6, 33}
        sub_str_cls = {2, 3, 4, 18}
        span_entries = [it for it in indexed if it[2].get("class_index", it[2].get("model_index")) in spanning_str_cls and it[3]]
        if span_entries:
            span_shps = [it[6] for it in span_entries]
            s_tree, s_id_map, s_wkb_map, s_tree_idx = (
                _spatial_index(span_shps) if (has_shapely and _spatial_index is not None) else (None, {}, {}, [])
            )
            pruned_sub: list[Any] = []
            for item_s in indexed:
                c_s = item_s[2].get("class_index", item_s[2].get("model_index"))
                p_s = item_s[3]
                a_s = float(item_s[4][0])
                if c_s in sub_str_cls and p_s and a_s > 0.0:
                    ax0, ay0, ax1, ay1 = item_s[5]
                    shp_s = item_s[6]
                    span_cands = (
                        sorted(_spatial_candidates(s_tree, s_id_map, s_wkb_map, s_tree_idx, shp_s, len(span_entries)))
                        if (s_tree is not None and shp_s is not None and _spatial_candidates is not None)
                        else range(len(span_entries))
                    )
                    nested_in_str = False
                    for sp_pos in span_cands:
                        sp_it = span_entries[sp_pos]
                        bx0, by0, bx1, by1 = sp_it[5]
                        if ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0:
                            continue
                        if float(sp_it[4][0]) < 1.35 * a_s:
                            continue
                        _iou_v, cont_v, _ar_v = _pair_metrics(item_s, sp_it)
                        if cont_v >= cfg.containment_threshold:
                            nested_in_str = True
                            break
                    if nested_in_str:
                        continue
                pruned_sub.append(item_s)
            indexed = pruned_sub

    # Pass 3: Greedy polygon NMS using STRtree spatial neighborhood + retained index set
    shp_list_3 = [it[6] for it in indexed]
    use_strtree_3 = (
        has_shapely
        and _spatial_index is not None
        and _spatial_candidates is not None
        and cfg.distance_threshold_m is None
        and all(s is not None or not it[3] for s, it in zip(shp_list_3, indexed))
    )
    tree_3, id_map_3, wkb_map_3, tree_idx_3 = (
        _spatial_index(shp_list_3) if use_strtree_3 else (None, {}, {}, [])
    )

    kept_positions: list[int] = []
    kept_pos_set: set[int] = set()
    layout_containers = {0, 5, 6, 10, 12, 13, 20, 33, 34}

    for cur_pos, item_cur in enumerate(indexed):
        if cancel_check is not None and (cur_pos & 63) == 0:
            cancel_check()
        _score, _idx, det, poly, (_area, cx, cy), (ax0, ay0, ax1, ay1), shp_cur = item_cur
        if not poly:
            kept_positions.append(cur_pos)
            kept_pos_set.add(cur_pos)
            continue
        cls_id = det.get("class_index", det.get("model_index"))
        suppressed = False

        if tree_3 is not None and shp_cur is not None and _spatial_candidates is not None:
            nearby_kept = sorted(_spatial_candidates(tree_3, id_map_3, wkb_map_3, tree_idx_3, shp_cur, len(indexed)).intersection(kept_pos_set))
        else:
            nearby_kept = kept_positions

        for k_pos in nearby_kept:
            item_k = indexed[k_pos]
            k_det, k_poly, (_k_area, kcx, kcy), (bx0, by0, bx1, by1) = item_k[2], item_k[3], item_k[4], item_k[5]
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
            iou_val, containment_val, area_ratio = _pair_metrics(item_cur, item_k)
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
            kept_positions.append(cur_pos)
            kept_pos_set.add(cur_pos)

    return [indexed[p][2] for p in kept_positions]
