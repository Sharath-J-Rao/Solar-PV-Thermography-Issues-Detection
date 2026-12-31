"""Rectangular module footprints with conservative, site-aware dimension matching."""
from __future__ import annotations

import math
from collections import defaultdict
import numpy as np

from .obb import xywha_to_polygon
from .gsd import estimate_gsd_from_transform

# Only these classes represent an individual module or its potentially module-sized anomaly.
_FULL = {3, 4, 12, 19, 22, 31}
_AMBIGUOUS = {1, 2, 7, 8, 9, 11, 16, 17, 18, 21, 23, 24, 25, 26, 27, 28, 30, 32, 35, 36, 37, 38, 39, 40}
_ELIGIBLE = _FULL | _AMBIGUOUS


def _fit(points):
    """Average opposing edges instead of taking the angle of one distorted edge."""
    p = np.asarray(points, dtype=float)
    if p.shape != (4, 2) or not np.isfinite(p).all():
        return None
    edges = np.roll(p, -1, axis=0) - p
    lengths = np.linalg.norm(edges, axis=1)
    if min(lengths) <= 1e-8:
        return None
    # Refuse crossed, concave or severely distorted footprints.
    cross = edges[:, 0] * np.roll(edges[:, 1], -1) - edges[:, 1] * np.roll(edges[:, 0], -1)
    if not (np.all(cross > 0) or np.all(cross < 0)):
        return None
    a, b = (lengths[0] + lengths[2]) / 2, (lengths[1] + lengths[3]) / 2
    i = 0 if a >= b else 1
    axis = edges[i] / lengths[i] - edges[i + 2] / lengths[i + 2]
    angle = math.atan2(float(axis[1]), float(axis[0]))
    return p.mean(axis=0), float(max(a, b)), float(min(a, b)), angle


def _angle_delta(a, b):
    return (a - b + math.pi / 2) % math.pi - math.pi / 2


def normalize_module_boxes(assets, dimensions=()):
    """Rectify every single-module issue using known or reliably inferred module sizes."""
    summary = {"rectified": 0, "dimension_matched": 0, "row_aligned": 0, "assets": 0, "size_unavailable": 0}
    declared = []
    for dim in dimensions or ():
        try:
            pair = sorted((float(dim["width_m"]), float(dim["height_m"])), reverse=True)
            if all(math.isfinite(x) and x > 0 for x in pair):
                declared.append(pair)
        except (KeyError, TypeError, ValueError):
            continue
    for asset in assets:
        if asset.get("coordinate_space") != "georeferenced" or asset.get("detail_only"):
            continue
        w, h = int(asset.get("width") or 0), int(asset.get("height") or 0)
        if min(w, h) <= 0:
            continue
        gsd = estimate_gsd_from_transform(asset.get("transform"), asset.get("crs_wkt") or asset.get("crs"), w, h)
        sx, sy = gsd.get("x_m_per_px"), gsd.get("y_m_per_px")
        calibrated = bool(sx and sy and min(sx, sy) > 0)
        scale = np.array([sx, sy] if calibrated else [1., 1.])
        rows = []
        for det in asset.get("detections") or ():
            try:
                cls = int(det.get("class_index", det.get("model_index", -1)))
                if cls not in _ELIGIBLE or det.get("excluded"):
                    continue
                points = np.asarray(det.get("polygon"), dtype=float)
                fit = _fit(points * scale)
                if fit is None:
                    continue
                center, long, short, angle = fit
                rows.append((det, cls, points, center, long, short, angle))
            except (TypeError, ValueError, OverflowError):
                continue
        if not rows:
            continue
        summary["assets"] += 1
        # Use reliable full-module detections, never isolated small thermal hotspots, to learn size.
        refs = [r for r in rows if r[1] in _FULL and float(r[0].get("confidence") or 0) >= .65 and 1.1 <= r[4] / r[5] <= 4.0]
        # Module-scale high-confidence hotspot footprints can establish a site consensus too.
        if len(refs) < 5 and calibrated:
            refs = [r for r in rows if float(r[0].get("confidence") or 0) >= .8 and .8 <= r[4] <= 4.0 and .4 <= r[5] <= 2.0 and 1.1 <= r[4] / r[5] <= 4.0]
        sizes = declared if calibrated and declared else []
        if not sizes and len(refs) >= 5:
            values = np.asarray([(r[4], r[5]) for r in refs])
            median = np.median(values, axis=0)
            agreement = np.all(np.abs(values / median - 1) <= .18, axis=1)
            if int(agreement.sum()) >= max(5, math.ceil(.65 * len(refs))):
                sizes = [np.median(values[agreement], axis=0)]
        # Near-neighbour orientation lookup has linear cost for regular solar arrays.
        cell = max(float(np.median([s[0] for s in sizes] if sizes else [r[4] for r in rows])) * 4, 1e-6)
        bins = defaultdict(list)
        for r in rows:
            k = tuple(np.floor(r[3] / cell).astype(int))
            bins[k].append(r)
        for det, cls, original, center, long, short, angle in rows:
            # Every single-module issue gets one full module, even a single-cell hotspot.
            target = min(sizes, key=lambda s: abs(math.log(long / s[0])) + abs(math.log(short / s[1]))) if sizes else None
            if target is None:
                summary["size_unavailable"] += 1
            kx, ky = np.floor(center / cell).astype(int)
            neighbors = []
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for r in bins.get((kx + dx, ky + dy), ()):
                        if r[0] is det:
                            continue
                        ref_long, ref_short = target if target is not None else (long, short)
                        if not .7 <= r[4] / ref_long <= 1.4 or not .7 <= r[5] / ref_short <= 1.4:
                            continue
                        if target is None or (.7 <= long / ref_long <= 1.4 and .7 <= short / ref_short <= 1.4):
                            if abs(_angle_delta(r[6], angle)) > math.radians(12):
                                continue
                        distance = float(np.linalg.norm(r[3] - center))
                        if distance <= cell:
                            neighbors.append((distance, _angle_delta(r[6], angle)))
            if len(neighbors) >= 2:
                nearest = sorted(neighbors)[:8]
                # Axial circular mean avoids cancellation across the +/-90 degree wrap.
                offset = .5 * math.atan2(sum(math.sin(2*d) for _, d in nearest), sum(math.cos(2*d) for _, d in nearest))
                angle += offset
            elif neighbors:
                offset = neighbors[0][1]
                angle += offset
            else:
                offset = 0.
            new_long, new_short = target if target is not None else (long, short)
            corrected = xywha_to_polygon(*center, float(new_long), float(new_short), angle) / scale
            if (corrected < 0).any() or (corrected[:, 0] > w).any() or (corrected[:, 1] > h).any():
                continue
            # Compare cyclic corner ordering to avoid recording unchanged rectangles.
            if min(float(np.max(np.abs(np.roll(corrected, i, axis=0) - original))) for i in range(4)) < .01:
                summary["dimension_matched"] += int(target is not None)
                continue
            det["module_box_original_polygon"] = original.tolist()
            det["polygon"] = corrected.tolist()
            summary["rectified"] += 1
            summary["dimension_matched"] += int(target is not None)
            summary["row_aligned"] += int(abs(offset) > 1e-5)
    return summary
