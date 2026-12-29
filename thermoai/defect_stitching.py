"""Class-aware logical defect grouping shared by dataset metadata and inference.

YOLO-OBB learns local object geometry; it does not learn cross-image object identity.
This module preserves parent-feature identity in the Make Dataset manifest and
reconstructs one logical map-space record from compatible detections on adjacent tiles.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import logging
import math
from typing import Any, Callable, Iterable, Mapping

import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

from .obb import OBBDetection, _spatial_candidates, _spatial_index, _valid_polygon


@dataclass(frozen=True)
class StitchRule:
    """Conservative same-physical-object seam-continuation thresholds."""
    gap_short_side_ratio: float
    angle_tolerance_degrees: float


# Names are canonical taxonomy keys, not display labels or class indices.
# String-level faults can span multiple tile widths; table/tracker objects use
# tighter gates to avoid merging neighbouring physical rows/tables.
LOGICAL_DEFECT_STITCH_RULES: dict[str, StitchRule] = {
    "string_failure": StitchRule(gap_short_side_ratio=1.00, angle_tolerance_degrees=20.0),
    "string_reverse_polarity": StitchRule(gap_short_side_ratio=1.00, angle_tolerance_degrees=20.0),
    "tracker_malfunction": StitchRule(gap_short_side_ratio=0.65, angle_tolerance_degrees=18.0),
    "table_disorientation": StitchRule(gap_short_side_ratio=0.35, angle_tolerance_degrees=12.0),
    "combiner_box_offline": StitchRule(gap_short_side_ratio=0.65, angle_tolerance_degrees=20.0),
}


def _rect_axes(poly: Polygon) -> tuple[float, float]:
    """Return (major-axis angle modulo pi, short side length)."""
    rect = poly.minimum_rotated_rectangle
    coords = list(rect.exterior.coords)[:-1]
    edges: list[tuple[float, float]] = []
    for index, point in enumerate(coords):
        other = coords[(index + 1) % len(coords)]
        dx, dy = float(other[0] - point[0]), float(other[1] - point[1])
        length = math.hypot(dx, dy)
        if length > 1e-8:
            edges.append((math.atan2(dy, dx) % math.pi, length))
    if not edges:
        return 0.0, 0.0
    major = max(edges, key=lambda item: item[1])
    short = min(length for _, length in edges)
    return major[0], short


def _angle_delta(a: float, b: float) -> float:
    delta = abs(a - b) % math.pi
    return min(delta, math.pi - delta)


def circular_mean_axis_rad(angles_rad: list[float] | tuple[float, ...], weights: list[float] | tuple[float, ...] | None = None) -> float:
    """CALC-02: Average undirected OBB axis angles in doubled-angle vector space so +89 deg and -89 deg wrap to 90 deg, not 0 deg."""
    if not angles_rad:
        return 0.0
    sin_sum = 0.0
    cos_sum = 0.0
    for idx, ang in enumerate(angles_rad):
        w = float(weights[idx]) if (weights is not None and idx < len(weights)) else 1.0
        if not math.isfinite(w) or w <= 0.0 or not math.isfinite(float(ang)):
            continue
        two_theta = 2.0 * float(ang)
        sin_sum += w * math.sin(two_theta)
        cos_sum += w * math.cos(two_theta)
    if abs(sin_sum) <= 1e-12 and abs(cos_sum) <= 1e-12:
        return float(angles_rad[0]) % math.pi
    return (0.5 * math.atan2(sin_sum, cos_sum)) % math.pi


def _can_stitch(first: OBBDetection, second: OBBDetection,
                first_poly: Polygon, second_poly: Polygon,
                class_name: str, rule: StitchRule) -> bool:
    # Two separate predictions from the same tile are independent objects unless
    # regular NMS has already identified them as duplicates.
    if not first.source_id or not second.source_id or first.source_id == second.source_id:
        return False
    try:
        first_angle, first_short = _rect_axes(first_poly)
        second_angle, second_short = _rect_axes(second_poly)
        if first_short <= 0 or second_short <= 0:
            return False
        max_gap = max(3.0, min(first_short, second_short) * rule.gap_short_side_ratio)
        distance = float(first_poly.distance(second_poly))
        if distance > max_gap:
            return False
        if class_name in {"combiner_box_offline", "table_disorientation"} and (
            first_poly.intersects(second_poly) and float(first_poly.intersection(second_poly).area) > 4.0
        ):
            return True
        angle = math.degrees(_angle_delta(first_angle, second_angle))
        if angle > rule.angle_tolerance_degrees:
            f_aspect = float(first_poly.area) / max(1e-6, first_short * first_short)
            s_aspect = float(second_poly.area) / max(1e-6, second_short * second_short)
            ortho_delta = abs(90.0 - angle)
            if not (min(f_aspect, s_aspect) < 1.85 and ortho_delta <= rule.angle_tolerance_degrees and distance <= 3.5):
                return False
            ref_angle = first_angle if f_aspect >= s_aspect else second_angle
        else:
            ref_angle = first_angle
        delta_x = float(second_poly.centroid.x - first_poly.centroid.x)
        delta_y = float(second_poly.centroid.y - first_poly.centroid.y)
        cross_track = abs(-math.sin(ref_angle) * delta_x + math.cos(ref_angle) * delta_y)
        max_cross_track = (0.85 * max(first_short, second_short)) if class_name == "combiner_box_offline" else (0.35 * min(first_short, second_short))
        if cross_track > max_cross_track:
            return False
        return True
    except Exception:
        logging.debug("Class-aware defect stitch comparison failed for %s", class_name, exc_info=True)
        return False


def stitch_tile_spanning_detections(
    detections: Iterable[OBBDetection],
    *,
    class_names_by_index: Mapping[int, str] | None = None,
    source_width: int | None = None,
    source_height: int | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> list[OBBDetection]:
    """Consolidate eligible same-class seam fragments into one logical OBB.

    Detections from ordinary classes are returned unchanged. The service never
    merges two predictions from the same source tile, never mixes classes, and
    requires orientation agreement plus a class-specific small physical gap.
    Output geometry is the minimum rotated rectangle around the grouped footprint.
    Confidence remains the maximum member confidence; stitching never boosts it.
    """
    items = list(detections)
    if len(items) < 2:
        return items
    if class_names_by_index is None:
        from .config import load_class_map
        class_map = load_class_map()
        class_names_by_index = {
            int(index): str(entry.get("name", ""))
            for index, entry in class_map.model_by_index.items()
        }

    groups: dict[str, list[int]] = {}
    for index, item in enumerate(items):
        name = str(class_names_by_index.get(int(item.class_index), ""))
        if name in LOGICAL_DEFECT_STITCH_RULES:
            groups.setdefault(name, []).append(index)
    if not groups:
        return items

    polygons: list[Polygon | None] = [_valid_polygon(item.polygon) for item in items]
    parent = list(range(len(items)))
    tile_sets: list[set[str]] = [({str(item.source_id)} if item.source_id else set()) for item in items]
    # Track component membership so a chain of individually plausible seam
    # matches cannot drift sideways and bridge two neighbouring physical rows.
    component_members: list[set[int]] = [{index} for index in range(len(items))]

    def find(value: int) -> int:
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    def union(a: int, b: int, class_name: str, rule: StitchRule) -> None:
        ra, rb = find(a), find(b)
        if ra == rb or tile_sets[ra].intersection(tile_sets[rb]):
            return
        combined = component_members[ra] | component_members[rb]
        valid_members = [m_idx for m_idx in combined if polygons[m_idx] is not None]
        if len(valid_members) != len(combined):
            return
        # Anchor component consensus axis via area-weighted doubled-angle vector averaging (CALC-02) around largest trunk.
        reference_index = max(valid_members, key=lambda m_idx: (float(polygons[m_idx].area), -m_idx))
        reference_poly = polygons[reference_index]
        if reference_poly is None:
            return
        _, reference_short = _rect_axes(reference_poly)
        member_angles_w = [
            (_rect_axes(polygons[m_idx])[0], float(polygons[m_idx].area))
            for m_idx in valid_members
            if polygons[m_idx] is not None and float(polygons[m_idx].area) > 0.0
        ]
        reference_angle = circular_mean_axis_rad(
            [a for a, _ in member_angles_w],
            [w for _, w in member_angles_w],
        )
        if reference_short <= 0:
            return
        for member_index in combined:
            member_poly = polygons[member_index]
            if member_poly is None:
                return
            member_angle, member_short = _rect_axes(member_poly)
            if member_short <= 0:
                return
            ang_deg = math.degrees(_angle_delta(reference_angle, member_angle))
            if ang_deg > rule.angle_tolerance_degrees:
                m_aspect = float(member_poly.area) / max(1e-6, member_short * member_short)
                if not (m_aspect < 1.85 and abs(90.0 - ang_deg) <= rule.angle_tolerance_degrees):
                    return
            delta_x = float(member_poly.centroid.x - reference_poly.centroid.x)
            delta_y = float(member_poly.centroid.y - reference_poly.centroid.y)
            cross_track = abs(-math.sin(reference_angle) * delta_x + math.cos(reference_angle) * delta_y)
            allowed_cross = (
                0.85 * max(reference_short, member_short)
                if class_name == "combiner_box_offline"
                else 0.35 * min(reference_short, member_short)
            )
            if cross_track > allowed_cross:
                return
        # Stable representative: lower source index wins after component-wide geometry validation.
        if ra > rb:
            ra, rb = rb, ra
        parent[rb] = ra
        tile_sets[ra].update(tile_sets[rb])
        component_members[ra] = combined
        component_members[rb].clear()

    for class_name, indexes in groups.items():
        local_polys = [polygons[index] for index in indexes]
        tree, identity_map, wkb_map, tree_indices = _spatial_index(local_polys)
        rule = LOGICAL_DEFECT_STITCH_RULES[class_name]
        for local_i, global_i in enumerate(indexes):
            if cancel_check is not None and (local_i & 63) == 0:
                cancel_check()
            poly_a = polygons[global_i]
            if poly_a is None:
                continue
            _, short_a = _rect_axes(poly_a)
            if short_a <= 0:
                continue
            query_poly = poly_a.buffer(max(3.0, short_a * rule.gap_short_side_ratio))
            candidates = _spatial_candidates(tree, identity_map, wkb_map, tree_indices, query_poly, len(indexes))
            for local_j in sorted(candidates):
                if local_j <= local_i:
                    continue
                global_j = indexes[local_j]
                poly_b = polygons[global_j]
                if poly_b is None:
                    continue
                root_a, root_b = find(global_i), find(global_j)
                if root_a == root_b or tile_sets[root_a].intersection(tile_sets[root_b]):
                    continue
                if _can_stitch(items[global_i], items[global_j], poly_a, poly_b, class_name, rule):
                    union(global_i, global_j, class_name, rule)

    clusters: dict[int, list[int]] = {}
    for index in range(len(items)):
        root = find(index)
        clusters.setdefault(root, []).append(index)

    output: list[OBBDetection] = []
    for root, members in sorted(clusters.items(), key=lambda pair: min(pair[1])):
        if len(members) == 1:
            output.append(items[members[0]])
            continue
        member_polys = [polygons[index] for index in members]
        if any(poly is None for poly in member_polys):
            output.extend(items[index] for index in members)
            continue
        try:
            merged_shape = unary_union([poly for poly in member_polys if poly is not None])
            # Convex hull is used only after proximity/orientation checks. It bridges
            # the tiny tile seam and gives downstream OBB consumers one valid polygon.
            merged_obb = merged_shape.convex_hull.minimum_rotated_rectangle
            if merged_obb.geom_type != "Polygon" or merged_obb.area <= 0:
                output.extend(items[index] for index in members)
                continue
            coords = tuple((float(x), float(y)) for x, y in list(merged_obb.exterior.coords)[:-1])
            if len(coords) != 4 or not np.isfinite(np.asarray(coords, dtype=float)).all():
                output.extend(items[index] for index in members)
                continue
            # HR-78-STITCH-BOUNDS-CLAMP: Minimum rotated rectangles around multi-tile hulls can protrude
            # slightly beyond [0..W, 0..H] near orthomosaic edges; clamp strictly inside raster bounds.
            if source_width is not None and source_height is not None and source_width > 0 and source_height > 0:
                fw, fh = float(source_width), float(source_height)
                coords = tuple((min(fw, max(0.0, cx)), min(fh, max(0.0, cy))) for cx, cy in coords)
                if _valid_polygon(coords) is None:
                    output.extend(items[index] for index in members)
                    continue
            canonical_index = max(members, key=lambda index: (items[index].confidence, -index))
            canonical = items[canonical_index]
            source_ids = sorted({str(items[index].source_id) for index in members if items[index].source_id})
            detection_ids = set()
            frame_ids = set()
            t_max_vals: list[float] = []
            t_min_vals: list[float] = []
            delta_t_vals: list[float] = []
            for index in members:
                item = items[index]
                if item.source_detection_id:
                    detection_ids.add(str(item.source_detection_id))
                detection_ids.update(str(value) for value in item.source_detection_aliases if value)
                if item.source_frame_id:
                    frame_ids.add(str(item.source_frame_id))
                frame_ids.update(str(value) for value in item.source_frame_aliases if value)
                if item.t_max_c is not None and math.isfinite(float(item.t_max_c)):
                    t_max_vals.append(float(item.t_max_c))
                if item.t_min_c is not None and math.isfinite(float(item.t_min_c)):
                    t_min_vals.append(float(item.t_min_c))
                if item.delta_t_c is not None and math.isfinite(float(item.delta_t_c)):
                    delta_t_vals.append(float(item.delta_t_c))
            aliases = tuple(sorted(detection_ids - ({canonical.source_detection_id} if canonical.source_detection_id else set())))
            frame_aliases = tuple(sorted(frame_ids - ({canonical.source_frame_id} if canonical.source_frame_id else set())))
            merged_consensus_count = max(
                len(frame_ids),
                max(int(items[index].consensus_frame_count or 0) for index in members),
            )
            stable_material = {
                "class_index": int(canonical.class_index),
                "source_tiles": source_ids,
                "bounds": [round(float(value), 2) for value in merged_obb.bounds],
            }
            logical_id = "ld-" + hashlib.sha256(
                json.dumps(stable_material, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()[:20]
            output.append(replace(
                canonical,
                polygon=coords,
                confidence=max(float(items[index].confidence) for index in members),
                source_detection_aliases=aliases,
                source_frame_aliases=frame_aliases,
                consensus_frame_count=merged_consensus_count,
                t_max_c=(max(t_max_vals) if t_max_vals else canonical.t_max_c),
                t_min_c=(min(t_min_vals) if t_min_vals else canonical.t_min_c),
                t_ref_c=(min(t_min_vals) if t_min_vals else canonical.t_ref_c),
                delta_t_c=(
                    round(max(t_max_vals) - min(t_min_vals), 2)
                    if (t_max_vals and t_min_vals)
                    else (max(delta_t_vals) if delta_t_vals else canonical.delta_t_c)
                ),
                logical_defect_id=logical_id,
                stitched_fragment_count=len(members),
                stitched_source_ids=tuple(source_ids),
                stitch_method="class_aware_tile_seam",
            ))
        except Exception:
            cluster_cls_name = str(class_names_by_index.get(int(items[members[0]].class_index), items[members[0]].class_index))
            logging.warning("Could not consolidate %s tile fragments; preserving separate detections", cluster_cls_name, exc_info=True)
            output.extend(items[index] for index in members)

    # Preserve detector output order as much as possible by first member position.
    return output


def build_parent_defect_groups(tile_records: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Build source-defect identity metadata from Make Dataset tile records."""
    groups: dict[str, dict[str, Any]] = {}
    for tile in tile_records:
        tile_id = str(tile.get("tile_id") or "")
        for fragment in tile.get("defect_fragments", ()):
            feature_id = str(fragment.get("parent_defect_id") or "").strip()
            if not feature_id:
                continue
            entry = groups.setdefault(feature_id, {
                "parent_defect_id": feature_id,
                "source_class_name": fragment.get("source_class_name"),
                "training_class_name": fragment.get("training_class_name"),
                "tile_fragments": [],
            })
            entry["tile_fragments"].append({
                "tile_id": tile_id,
                "image": tile.get("image"),
                "label": tile.get("label"),
                "fragment_index": int(fragment.get("fragment_index", 0)),
                "clipped_at_tile_seam": bool(fragment.get("clipped_at_tile_seam", False)),
            })
    for entry in groups.values():
        entry["tile_fragments"].sort(key=lambda value: (value["tile_id"], value["fragment_index"]))
        entry["fragment_count"] = len(entry["tile_fragments"])
        entry["tile_ids"] = sorted({item["tile_id"] for item in entry["tile_fragments"]})
    return groups
