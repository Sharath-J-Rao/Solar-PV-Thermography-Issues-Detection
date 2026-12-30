"""Three-mode Solar PV thermal inference pipeline (WP-07)."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from functools import lru_cache
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
import hashlib
import logging
import math
import re
import os
from concurrent.futures import ThreadPoolExecutor

from .ingest import IngestError, inspect_asset
from .manifest import new_manifest
from .obb import (
    polygon_geometric_centroid,
    OBBDetection,
    _spatial_candidates,
    _spatial_index,
    _valid_polygon,
    deduplicate_tile_detections,
    distinct_source_frame_count,
    pose_view_weight,
)
from .tiling import TileWindow, make_tile_windows
from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type
from .defect_stitching import stitch_tile_spanning_detections


import threading

class InferenceError(RuntimeError):
    """Domain exception raised for inference error failures."""
    pass


def registration_worker_count(image_count: int, requested: int | None = None) -> int:
    """Return a safe bounded worker count (default 2, max 4) for parallel raw-frame registration."""
    count = max(0, int(image_count))
    if count <= 1:
        return count
    default_workers = 2
    if requested is None:
        configured = os.environ.get("SOLARPV_REGISTRATION_WORKERS", str(default_workers))
        try:
            requested = int(configured)
        except (TypeError, ValueError):
            requested = default_workers
    if isinstance(requested, bool):
        requested = 1
    return min(count, 4, max(1, int(requested)))


def _wgs84_geodesic_distance_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float | None:
    """Compute metric distance between two WGS84 (lon, lat) coordinates without treating degrees as metres."""
    if not all(math.isfinite(v) for v in (lon1, lat1, lon2, lat2)):
        return None
    if not (-180.0 <= lon1 <= 180.0 and -90.0 <= lat1 <= 90.0 and -180.0 <= lon2 <= 180.0 and -90.0 <= lat2 <= 90.0):
        return None
    try:
        from pyproj import Geod
        _, _, dist_m = Geod(ellps="WGS84").inv(lon1, lat1, lon2, lat2)
        if math.isfinite(float(dist_m)) and float(dist_m) >= 0.0:
            return float(dist_m)
    except Exception:
        import logging as _fallback_log
        _fallback_log.getLogger(__name__).debug('Coordinate transform fallback invoked.')
    rad = math.pi / 180.0
    p1, p2 = lat1 * rad, lat2 * rad
    dp = (lat2 - lat1) * rad
    dl = (lon2 - lon1) * rad
    a_h = math.sin(dp * 0.5) ** 2 + math.cos(p1) * math.cos(p2) * (math.sin(dl * 0.5) ** 2)
    return 2.0 * 6371008.8 * math.asin(min(1.0, math.sqrt(max(0.0, a_h))))


def _anchor_ground_lon_lat_or_metric(
    anchor_px: tuple[float, float],
    ortho_transform: Any,
    ortho_crs: str | None,
) -> tuple[tuple[float, float] | None, tuple[float, float, float] | None, str | None]:
    """Convert an orthomosaic pixel anchor into validated WGS84 (lon, lat) and/or metric (x_m, y_m, unit_m)."""
    crs_clean = str(ortho_crs or "").strip()
    if not crs_clean or ortho_transform is None:
        return None, None, None
    try:
        tf_vals = [float(v) for v in tuple(ortho_transform)[:6]]
    except (TypeError, ValueError, OverflowError):
        return None, None, None
    if len(tf_vals) < 6 or not all(math.isfinite(v) for v in tf_vals):
        return None, None, None
    a, b, c, d, e, f = tf_vals
    if abs(a * e - b * d) <= 1e-18:
        return None, None, None
    gx = a * float(anchor_px[0]) + b * float(anchor_px[1]) + c
    gy = d * float(anchor_px[0]) + e * float(anchor_px[1]) + f
    if not (math.isfinite(gx) and math.isfinite(gy)):
        return None, None, None

    crs_up = crs_clean.upper()
    if crs_up.startswith(("LOCAL", "ENGCRS", "PIXEL", "IMAGE", "RAW")):
        return None, None, None
    if crs_up in {"EPSG:4326", "WGS84", "CRS84", "OGC:CRS84"}:
        if -180.0 <= gx <= 180.0 and -90.0 <= gy <= 90.0 and not (abs(gx) < 1e-9 and abs(gy) < 1e-9):
            return (gx, gy), None, "EPSG:4326"
        return None, None, None

    lon_lat: tuple[float, float] | None = None
    metric_xy: tuple[float, float, float] | None = None
    try:
        from pyproj import CRS
        from .geo import _cached_transformer
        parsed_crs = CRS.from_user_input(crs_clean)
        if parsed_crs.is_geographic:
            tr_wgs = _cached_transformer(crs_clean, "EPSG:4326")
            lx, ly = tr_wgs.transform(gx, gy)
            if math.isfinite(float(lx)) and math.isfinite(float(ly)) and -180.0 <= float(lx) <= 180.0 and -90.0 <= float(ly) <= 90.0:
                lon_lat = (float(lx), float(ly))
        elif parsed_crs.is_projected:
            unit_factor = float(parsed_crs.axis_info[0].unit_conversion_factor or 0.0) if parsed_crs.axis_info else 0.0
            if unit_factor > 0.0 and math.isfinite(unit_factor):
                metric_xy = (gx, gy, unit_factor)
            tr_wgs = _cached_transformer(crs_clean, "EPSG:4326")
            lx, ly = tr_wgs.transform(gx, gy)
            if math.isfinite(float(lx)) and math.isfinite(float(ly)) and -180.0 <= float(lx) <= 180.0 and -90.0 <= float(ly) <= 90.0:
                lon_lat = (float(lx), float(ly))
        return lon_lat, metric_xy, (f"EPSG:{parsed_crs.to_epsg()}" if parsed_crs.to_epsg() else crs_clean)
    except Exception:
        if re.fullmatch(r"EPSG:32[67](?:0[1-9]|[1-5][0-9]|60)", crs_up):
            metric_xy = (gx, gy, 1.0)
            return None, metric_xy, crs_up
        return None, None, None


def _frame_camera_distance_m(
    frame: dict[str, Any],
    *,
    anchor_lon_lat: tuple[float, float] | None,
    anchor_metric: tuple[float, float, float] | None,
    norm_ortho_crs: str | None,
) -> tuple[float | None, str | None, str | None]:
    """Compute validated metric distance from the defect ground anchor to a frame's GPS/POS coordinate."""
    gps_src = str(frame.get("gps_position_source") or "").strip() or None
    cam_crs = str(frame.get("camera_crs") or "").strip() or None

    c_lon = frame.get("camera_lon")
    c_lat = frame.get("camera_lat")
    if c_lon is not None and c_lat is not None and not isinstance(c_lon, bool) and not isinstance(c_lat, bool):
        try:
            lon_f, lat_f = float(c_lon), float(c_lat)
            if anchor_lon_lat is not None and not (abs(lon_f) < 1e-9 and abs(lat_f) < 1e-9):
                d_geo = _wgs84_geodesic_distance_m(anchor_lon_lat[0], anchor_lon_lat[1], lon_f, lat_f)
                if d_geo is not None:
                    return d_geo, (gps_src or "camera_lon_lat"), (cam_crs or "EPSG:4326")
        except (TypeError, ValueError, OverflowError):
            import logging as _fallback_log
            _fallback_log.getLogger(__name__).debug('Coordinate transform fallback invoked.')

    cx_raw = frame.get("camera_x")
    cy_raw = frame.get("camera_y")
    if cx_raw is None or cy_raw is None or isinstance(cx_raw, bool) or isinstance(cy_raw, bool) or not cam_crs:
        return None, gps_src, cam_crs
    try:
        cx_f, cy_f = float(cx_raw), float(cy_raw)
    except (TypeError, ValueError, OverflowError):
        return None, gps_src, cam_crs
    if not (math.isfinite(cx_f) and math.isfinite(cy_f)):
        return None, gps_src, cam_crs

    cam_crs_up = cam_crs.upper()
    if cam_crs_up in {"EPSG:4326", "WGS84", "CRS84", "OGC:CRS84"}:
        if anchor_lon_lat is not None and not (abs(cx_f) < 1e-9 and abs(cy_f) < 1e-9):
            d_geo = _wgs84_geodesic_distance_m(anchor_lon_lat[0], anchor_lon_lat[1], cx_f, cy_f)
            if d_geo is not None:
                return d_geo, (gps_src or "camera_wgs84"), "EPSG:4326"
        return None, gps_src, cam_crs

    if anchor_metric is not None and norm_ortho_crs and cam_crs_up == norm_ortho_crs.upper():
        ax_m, ay_m, unit_m = anchor_metric
        dist_planar = math.hypot(cx_f - ax_m, cy_f - ay_m) * unit_m
        if math.isfinite(dist_planar):
            return float(dist_planar), (gps_src or "camera_projected_pos"), norm_ortho_crs

    if anchor_lon_lat is not None:
        try:
            from .geo import _cached_transformer
            tr = _cached_transformer(cam_crs, "EPSG:4326")
            lx, ly = tr.transform(cx_f, cy_f)
            d_geo = _wgs84_geodesic_distance_m(anchor_lon_lat[0], anchor_lon_lat[1], float(lx), float(ly))
            if d_geo is not None:
                return d_geo, (gps_src or "camera_transformed_pos"), cam_crs
        except Exception:
            import logging as _fallback_log
            _fallback_log.getLogger(__name__).debug('Coordinate transform fallback invoked.')
    return None, gps_src, cam_crs


def _perspective_project_points_2d(points_xy: np.ndarray, matrix_3x3: np.ndarray) -> np.ndarray | None:
    """Project Nx2 points through a 3x3 homography in IEEE-754 float64 without requiring cv2."""
    pts = np.asarray(points_xy, dtype=np.float64).reshape(-1, 2)
    denom = pts @ matrix_3x3[2, :2].T + matrix_3x3[2, 2]
    if not np.isfinite(denom).all() or np.any(np.abs(denom) <= 1e-9):
        return None
    numer = pts @ matrix_3x3[:2, :2].T + matrix_3x3[:2, 2]
    projected = numer / denom[:, None]
    if not np.isfinite(projected).all():
        return None
    return projected


def project_ortho_box_to_nearest_raw_frames(
    ortho_polygon: Any,
    registered_frames: list[dict[str, Any]],
    *,
    preferred_image_names: set[str] | None = None,
    top_k: int = 2,
    ortho_anchor_point: tuple[float, float] | list[float] | None = None,
    ortho_transform: Any = None,
    ortho_crs: str | None = None,
) -> tuple[tuple[str, ...], tuple[dict[str, Any], ...]]:
    """Project an orthomosaic OBB and defect anchor into the top_k nearest eligible raw thermal images via H^-1."""
    if not registered_frames or int(top_k) < 1:
        return (), ()
    try:
        pts_ortho = np.asarray(ortho_polygon, dtype=np.float64).reshape(-1, 2)
    except (TypeError, ValueError):
        return (), ()
    if len(pts_ortho) < 3 or not np.isfinite(pts_ortho).all():
        return (), ()

    marker_source = "projected_ortho_centroid"
    if (
        isinstance(ortho_anchor_point, (list, tuple))
        and len(ortho_anchor_point) >= 2
        and not isinstance(ortho_anchor_point[0], bool)
        and not isinstance(ortho_anchor_point[1], bool)
    ):
        try:
            ax_in, ay_in = float(ortho_anchor_point[0]), float(ortho_anchor_point[1])
            if math.isfinite(ax_in) and math.isfinite(ay_in):
                anchor_ortho = (ax_in, ay_in)
                marker_source = "verified_ortho_anchor"
            else:
                anchor_ortho = polygon_geometric_centroid(pts_ortho)
        except (TypeError, ValueError, OverflowError):
            anchor_ortho = polygon_geometric_centroid(pts_ortho)
    else:
        anchor_ortho = polygon_geometric_centroid(pts_ortho)

    eff_tf = ortho_transform
    eff_crs = ortho_crs
    if eff_tf is None or not eff_crs:
        for fr_meta in registered_frames:
            if isinstance(fr_meta, dict):
                if eff_tf is None and fr_meta.get("ortho_transform") is not None:
                    eff_tf = fr_meta.get("ortho_transform")
                if not eff_crs and fr_meta.get("ortho_crs"):
                    eff_crs = str(fr_meta.get("ortho_crs"))
                if eff_tf is not None and eff_crs:
                    break
    anchor_lon_lat, anchor_metric, norm_ortho_crs = _anchor_ground_lon_lat_or_metric(anchor_ortho, eff_tf, eff_crs)

    preferred = {str(n).casefold() for n in (preferred_image_names or set()) if n}
    anchor_arr = np.asarray([anchor_ortho], dtype=np.float64)
    candidates: list[dict[str, Any]] = []

    for frame in registered_frames:
        if not isinstance(frame, dict):
            continue
        H_raw_to_ortho = frame.get("homography")
        try:
            w = int(frame.get("width") or 0)
            h = int(frame.get("height") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        img_path = str(frame.get("image") or frame.get("image_path") or frame.get("path") or "")
        if not H_raw_to_ortho or w <= 0 or h <= 0 or not img_path:
            continue
        # HR-61-P1-MULTIVIEW-HULL: Reject unanchored relative reconstructions before projection.
        if frame.get("absolute_anchor_verified") is False or frame.get("relative_reconstruction_only") is True:
            continue
        try:
            H = np.asarray(H_raw_to_ortho, dtype=np.float64)
        except (TypeError, ValueError):
            continue
        if H.shape != (3, 3) or not np.isfinite(H).all() or abs(float(np.linalg.det(H))) <= 1e-12:
            continue
        try:
            H_inv = np.linalg.inv(H)
        except np.linalg.LinAlgError:
            continue

        # Project defect anchor independently from the full detection polygon.
        raw_anchor = _perspective_project_points_2d(anchor_arr, H_inv)
        raw_pts = _perspective_project_points_2d(pts_ortho, H_inv)
        if raw_anchor is None or raw_pts is None:
            continue
        rcx, rcy = float(raw_anchor[0, 0]), float(raw_anchor[0, 1])
        inside_bounds = (0.0 <= rcx < float(w)) and (0.0 <= rcy < float(h))
        if not inside_bounds:
            continue

        inside_support = True
        supp_raw = frame.get("support_polygon")
        if isinstance(supp_raw, (list, tuple)) and len(supp_raw) >= 3:
            try:
                from shapely.geometry import Point as _ShpPoint, Polygon as _ShpPolygon
                supp_pts = [(float(p[0]), float(p[1])) for p in supp_raw if isinstance(p, (list, tuple)) and len(p) >= 2]
                if len(supp_pts) >= 3:
                    supp_poly = _ShpPolygon(supp_pts)
                    if supp_poly.is_valid and not supp_poly.is_empty:
                        raw_ext = max(
                            max(p[0] for p in supp_pts) - min(p[0] for p in supp_pts),
                            max(p[1] for p in supp_pts) - min(p[1] for p in supp_pts),
                        )
                        supp_zone = supp_poly.buffer(max(24.0, raw_ext * 0.12))
                        cand_poly = _ShpPolygon([(float(x), float(y)) for x, y in raw_pts])
                        if cand_poly.is_valid and cand_poly.area > 1e-3:
                            supp_frac = float(cand_poly.intersection(supp_zone).area) / float(cand_poly.area)
                            inside_support = supp_frac >= 0.35
                        else:
                            inside_support = bool(supp_zone.covers(_ShpPoint(rcx, rcy)))
            except Exception:
                inside_support = True

        inside = bool(inside_bounds and inside_support)
        img_name = Path(img_path).name
        is_pref = 0 if (inside and img_name.casefold() in preferred) else 1
        in_rank = 0 if inside else 1
        reproj_err = frame.get("median_reprojection_error_px")
        try:
            reproj_val = float(reproj_err) if reproj_err is not None else 0.0
            reproj_penalty = (reproj_val * 18.0) if math.isfinite(reproj_val) else 0.0
        except (TypeError, ValueError, OverflowError):
            reproj_penalty = 0.0
        fallback_dist = float(np.hypot(rcx - (w * 0.5), rcy - (h * 0.5))) + reproj_penalty
        gps_dist_m, gps_src, gps_crs_used = _frame_camera_distance_m(
            frame,
            anchor_lon_lat=anchor_lon_lat,
            anchor_metric=anchor_metric,
            norm_ortho_crs=norm_ortho_crs,
        )

        candidates.append({
            "is_pref": is_pref,
            "in_rank": in_rank,
            "fallback_dist": fallback_dist,
            "gps_dist_m": gps_dist_m,
            "name_key": img_name.casefold(),
            "path_key": img_path,
            "record": {
                "image_name": img_name,
                "image_path": img_path,
                "inside_frame": inside,
                "inside_support_hull": inside_support,
                "marker_px": [round(rcx, 2), round(rcy, 2)],
                "marker_norm": [round(rcx / w, 5), round(rcy / h, 5)],
                "polygon_px": [[round(float(x), 2), round(float(y), 2)] for x, y in raw_pts],
                "image_size": [w, h],
                "marker_source": marker_source,
                "marker_coordinate_space": "raw_image_pixel_xy",
                "image_distance_m": round(float(gps_dist_m), 3) if gps_dist_m is not None else None,
                "gps_position_source": gps_src,
                "gps_crs": gps_crs_used,
            },
        })

    if not candidates:
        return (), ()

    has_supported_frame = any(c["in_rank"] == 0 for c in candidates)
    primary_pool = [c for c in candidates if c["in_rank"] == 0] if has_supported_frame else candidates
    use_gps_ranking = bool(primary_pool) and all(c["gps_dist_m"] is not None for c in primary_pool)
    selection_method = (
        "gps_nearest_with_registration_validation"
        if use_gps_ranking
        else "registration_fallback"
    )

    if use_gps_ranking:
        candidates.sort(
            key=lambda c: (
                c["in_rank"],
                0 if c["gps_dist_m"] is not None else 1,
                round(float(c["gps_dist_m"]), 3) if c["gps_dist_m"] is not None else float("inf"),
                c["is_pref"],
                round(float(c["fallback_dist"]), 4),
                c["name_key"],
                c["path_key"],
            )
        )
    else:
        candidates.sort(
            key=lambda c: (
                c["is_pref"],
                c["in_rank"],
                round(float(c["fallback_dist"]), 4),
                c["name_key"],
                c["path_key"],
            )
        )

    # HR-79-OPT2-HULL-FALLBACK: Prefer inside-hull frames (in_rank==0) first; if none exist,
    # fall back to in-bounds registered frames (in_rank==1) while keeping inside_support_hull=False honest.
    chosen_list: list[dict[str, Any]] = []
    for cand in candidates[: int(top_k)]:
        rec = {**cand["record"], "selection_method": selection_method}
        if not has_supported_frame and cand["in_rank"] == 1:
            rec["inside_frame"] = True
        chosen_list.append(rec)
    chosen = tuple(chosen_list)
    paths = tuple(str(m["image_path"]) for m in chosen)
    return paths, chosen


MODULE_TYPE_EXCLUDED_CLASSES = MODULE_TYPE_EXCLUDED_CLASS_NAMES


def module_type_excluded_class_indices(module_type: str, class_map: Any) -> frozenset[int]:
    """Resolve module-specific excluded classes by canonical name, never by hard-coded index."""
    try:
        module_key = normalize_module_type(module_type)
    except ValueError as exc:
        raise InferenceError(str(exc)) from exc
    excluded_names = MODULE_TYPE_EXCLUDED_CLASSES.get(module_key, frozenset())
    if not excluded_names:
        return frozenset()
    found: dict[str, int] = {}
    for index, entry in class_map.model_by_index.items():
        name = str(entry.get("name", "")).strip().casefold()
        if name in excluded_names:
            found[name] = int(index)
    missing = excluded_names.difference(found)
    if missing:
        raise InferenceError(
            "The configured QC taxonomy is missing module-specific classes: " + ", ".join(sorted(missing))
        )
    return frozenset(found.values())


# Non-module layout containers, BOS equipment, and multi-module string/tracker/table anomalies
# exempt from single-module minimum-size deletion (note: module_reverse_polarity [4] remains module-sized).
_NON_MODULE_SIZED_CLASS_INDICES: frozenset[int] = frozenset({
    0,   # table
    5,   # string_failure (String Hot)
    6,   # string_reverse_polarity (String Short Circuit)
    10,  # tracker_malfunction (Tracker Malfunction)
    12,  # modules
    13,  # strings
    14,  # combiner_boxes
    15,  # inverter
    20,  # table_disorientation (Table Disorientation)
    29,  # homerun
    33,  # combiner_box_offline (Combiner Box Offline)
    34,  # train_boundary
})

# Multi-module classes that may span adjacent tiles before stitch_tile_spanning_detections().
_MULTI_MODULE_SPANNING_CLASS_INDICES: frozenset[int] = frozenset({
    5,   # string_failure
    6,   # string_reverse_polarity
    10,  # tracker_malfunction
    20,  # table_disorientation
    33,  # combiner_box_offline
})


def _pixel_to_local_metres_matrix(
    transform: Any,
    crs_value: Any,
    width: int | None = None,
    height: int | None = None,
) -> np.ndarray | None:
    """Build a 2x2 linear matrix mapping pixel coordinates to local ground metres."""
    if transform is None or not crs_value:
        return None
    try:
        import math
        from pyproj import CRS, Geod

        coeffs = tuple(transform)[:6]
        a, b, c, d, e, f = (float(v) for v in coeffs)
        crs = CRS.from_user_input(crs_value)
        if crs.is_projected:
            if len(crs.axis_info) < 2:
                return None
            x_factor = float(crs.axis_info[0].unit_conversion_factor or 1.0)
            y_factor = float(crs.axis_info[1].unit_conversion_factor or x_factor)
            mat = np.array([[a * x_factor, b * x_factor], [d * y_factor, e * y_factor]], dtype=np.float64)
        elif crs.is_geographic:
            geod = crs.get_geod() or Geod(ellps="WGS84")
            cx_px = float(width or 1000) * 0.5
            cy_px = float(height or 1000) * 0.5
            lon0 = a * cx_px + b * cy_px + c
            lat0 = d * cx_px + e * cy_px + f
            az_col, _, dist_col = geod.inv(lon0, lat0, lon0 + a, lat0 + d)
            az_row, _, dist_row = geod.inv(lon0, lat0, lon0 + b, lat0 + e)
            col_e = float(dist_col) * math.sin(math.radians(float(az_col)))
            col_n = float(dist_col) * math.cos(math.radians(float(az_col)))
            row_e = float(dist_row) * math.sin(math.radians(float(az_row)))
            row_n = float(dist_row) * math.cos(math.radians(float(az_row)))
            mat = np.array([[col_e, row_e], [col_n, row_n]], dtype=np.float64)
        else:
            return None
        if not np.isfinite(mat).all() or abs(float(np.linalg.det(mat))) <= 1e-16:
            return None
        return mat
    except Exception:
        return None


def _estimate_raw_image_gsd_m_per_px(
    image_path: str | Path,
    width: int | None = None,
    height: int | None = None,
) -> float | None:
    """Estimate raw-frame ground sampling distance (m/px) when drone altitude + 35mm focal metadata exist."""
    try:
        import re
        from PIL import Image

        path = Path(image_path)
        if not path.is_file():
            return None
        with Image.open(path) as img:
            img_w = int(width or img.width or 0)
            if img_w <= 0:
                return None
            exif = img.getexif()
            focal_35mm: float | None = None
            cam_model = ""
            focal_mm: float | None = None
            if exif:
                cam_model = str(exif.get(272) or "").strip().upper()
                raw_35 = exif.get(41989)
                raw_fl = exif.get(37386)
                try:
                    exif_ifd = exif.get_ifd(0x8769)
                    if exif_ifd:
                        if raw_35 is None:
                            raw_35 = exif_ifd.get(41989)
                        if raw_fl is None:
                            raw_fl = exif_ifd.get(37386)
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback at line 243", exc_info=True)
                if raw_35 is not None:
                    focal_35mm = float(raw_35)
                if raw_fl is not None:
                    try:
                        focal_mm = float(raw_fl[0]) / float(raw_fl[1]) if isinstance(raw_fl, tuple) and len(raw_fl) == 2 else float(raw_fl)
                    except Exception:
                        focal_mm = None
            if (focal_35mm is None or focal_35mm <= 1.0):
                # Thermal microbolometer fallback (12 um VOx 640px -> 7.68 mm sensor width; 17 um 640px -> 10.88 mm)
                sensor_w_mm: float | None = 7.68 if img_w in (640, 1280) else None
                if focal_mm is None or focal_mm <= 0.5:
                    if any(tag in cam_model for tag in ("MAVIC2-ENTERPRISE-ADVANCED", "M3T", "M3TD", "M4T")):
                        focal_mm, sensor_w_mm = 9.0, 7.68
                    elif "M30T" in cam_model:
                        focal_mm, sensor_w_mm = 9.1, 7.68
                    elif "H20T" in cam_model or "H20N" in cam_model:
                        focal_mm, sensor_w_mm = 13.5, 7.68
                if focal_mm and focal_mm > 0.5 and sensor_w_mm and sensor_w_mm > 1.0:
                    focal_35mm = (focal_mm * 36.0) / sensor_w_mm
            xmp_blob = img.info.get("XML:com.adobe.xmp") or img.info.get("xmp")
        if isinstance(xmp_blob, bytes):
            xmp_text = xmp_blob.decode("utf-8", errors="ignore")
        elif isinstance(xmp_blob, str):
            xmp_text = xmp_blob
        else:
            with path.open("rb") as fh:
                head_bytes = fh.read(96 * 1024)
            xmp_text = head_bytes.decode("latin-1", errors="ignore")
        alt_match = re.search(r'RelativeAltitude[=">\s]+([+-]?\d+(?:\.\d+)?)', xmp_text)
        if not alt_match or focal_35mm is None or focal_35mm <= 1.0:
            return None
        rel_alt_m = float(alt_match.group(1))
        if not (2.0 <= rel_alt_m <= 1500.0):
            return None
        gsd = (rel_alt_m * 36.0) / (focal_35mm * float(img_w))
        return float(gsd) if (np.isfinite(gsd) and 0.002 <= gsd <= 1.0) else None
    except Exception:
        return None


def filter_detections_by_module_dimensions(
    detections: list[OBBDetection] | tuple[OBBDetection, ...],
    module_dimensions: Sequence[dict[str, Any]],
    *,
    pixel_to_metres_matrix: np.ndarray | None = None,
    gsd_m_per_px: float | None = None,
    include_multi_module_classes: bool = True,
    min_ratio: float = 0.60,
) -> list[OBBDetection]:
    """Delete detections physically smaller than the configured PV module dimensions."""
    items = list(detections)
    if not items or not module_dimensions:
        return items
    mat = pixel_to_metres_matrix
    if mat is None:
        if gsd_m_per_px is None or not np.isfinite(gsd_m_per_px) or float(gsd_m_per_px) <= 0:
            return items
        s = float(gsd_m_per_px)
        mat = np.array([[s, 0.0], [0.0, s]], dtype=np.float64)

    specs: list[tuple[float, float, float]] = []
    for dim in module_dimensions:
        try:
            w_m = float(dim["width_m"])
            h_m = float(dim["height_m"])
        except (KeyError, TypeError, ValueError):
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/inference.py:351", exc_info=True)
            continue
        if np.isfinite(w_m) and np.isfinite(h_m) and w_m > 0 and h_m > 0:
            specs.append((max(w_m, h_m), min(w_m, h_m), w_m * h_m))
    if not specs:
        return items

    import math
    from shapely.geometry import Polygon

    ratio = float(np.clip(float(min_ratio), 0.10, 1.0))
    kept: list[OBBDetection] = []
    for det in items:
        cls_idx = int(det.class_index)
        if cls_idx in _NON_MODULE_SIZED_CLASS_INDICES:
            kept.append(det)
            continue
        if not include_multi_module_classes and cls_idx in _MULTI_MODULE_SPANNING_CLASS_INDICES:
            kept.append(det)
            continue
        try:
            pts_px = np.asarray(det.polygon, dtype=np.float64)
            if pts_px.ndim != 2 or pts_px.shape[1] != 2 or len(pts_px) < 3:
                continue
            pts_m = pts_px @ mat.T
            if not np.isfinite(pts_m).all():
                continue
            poly_m = Polygon(pts_m)
            if not poly_m.is_valid:
                poly_m = poly_m.buffer(0)
            if poly_m.is_empty or poly_m.area <= 0:
                continue
            area_m2 = float(poly_m.area)
            rect = poly_m.minimum_rotated_rectangle
            if rect.geom_type != "Polygon" or rect.area <= 0:
                continue
            rcoords = list(rect.exterior.coords)[:-1]
            edge_lengths = [
                math.hypot(
                    float(rcoords[(k + 1) % len(rcoords)][0] - rcoords[k][0]),
                    float(rcoords[(k + 1) % len(rcoords)][1] - rcoords[k][1]),
                )
                for k in range(len(rcoords))
            ]
            edge_lengths = [el for el in edge_lengths if el > 1e-9]
            if not edge_lengths:
                continue
            det_long_m = max(edge_lengths)
            det_short_m = min(edge_lengths)
        except Exception:
            logging.getLogger(__name__).debug("Module-dimension geometry check skipped on unexpected shape error", exc_info=True)
            kept.append(det)
            continue

        meets_any_spec = any(
            area_m2 >= (ratio * mod_area)
            and det_short_m >= (ratio * mod_short)
            and det_long_m >= (ratio * mod_long)
            for mod_long, mod_short, mod_area in specs
        )
        if meets_any_spec:
            kept.append(det)
    return kept


def filter_detections_for_module_type(detections: list[Any], class_map: Any,
                                      module_type: str) -> list[Any]:
    """Remove predictions that are not applicable to the selected PV module technology."""
    excluded_indices = module_type_excluded_class_indices(module_type, class_map)
    if not excluded_indices:
        return list(detections)
    return [item for item in detections if int(getattr(item, "class_index", -1)) not in excluded_indices]

def resolve_allowed_output_classes(
    selected: Any | None,
    trained_class_set: frozenset[int] | None,
    class_map: Any,
    module_type: str,
    *,
    consolidate: bool = True,
) -> tuple[frozenset[int] | None, tuple[int, ...] | None]:
    """HR-88: Compute (allowed_raw_ids, allowed_output_classes) blocking untrained classes in both model and Pass-2."""
    from .module_types import consolidate_class_index_for_technology

    if selected is not None:
        allowed: frozenset[int] | None = frozenset(int(c) for c in selected)
        if trained_class_set is not None:
            allowed = allowed & trained_class_set
        if not allowed:
            raise ValueError("No selected classes remain after filtering untrained outputs.")
    else:
        allowed = trained_class_set

    if allowed is None:
        return None, None

    allowed_output = tuple(sorted({
        consolidate_class_index_for_technology(int(c), module_type, consolidate=consolidate, class_map=class_map)
        for c in allowed
    } | set(allowed)))
    return allowed, allowed_output


def select_model_detections(detections, class_map, module_type, *, consolidate, allowed):
    """Filter raw model IDs before an unrelated output can be renamed as a trained class."""
    if allowed is not None:
        detections = [d for d in detections if int(d.class_index) in allowed]
    return consolidate_detections_for_module_type(
        detections, class_map, module_type, consolidate=consolidate,
    )


def consolidate_detections_for_module_type(
    detections: list[Any],
    class_map: Any,
    module_type: str,
    *,
    consolidate: bool = True,
) -> list[Any]:
    """Filter inapplicable classes and remap consolidated classes to hotspot (Poly) or cell_failure (Thin-Film)."""
    filtered = filter_detections_for_module_type(detections, class_map, module_type)
    # Capture model lineage before remapping, without overwriting an earlier observation.
    filtered = [replace(item, raw_yolo_class_index=item.class_index)
                if isinstance(item, OBBDetection) and item.raw_yolo_class_index is None else item
                for item in filtered]
    if not consolidate or not filtered:
        return filtered
    from .module_types import resolve_technology_class_consolidation
    norm_mod = normalize_module_type(module_type, allow_mixed=True)
    if norm_mod not in {"crystalline_silicon", "thin_film"}:
        return filtered
    target_name, source_names = resolve_technology_class_consolidation(norm_mod)
    if not target_name or not source_names:
        return filtered
    name_to_idx = {str(entry.get("name", "")): int(idx) for idx, entry in class_map.model_by_index.items()}
    target_idx = name_to_idx.get(target_name)
    if target_idx is None:
        return filtered
    source_indices = {name_to_idx[nm] for nm in source_names if nm in name_to_idx}
    if not source_indices:
        return filtered
    remapped: list[Any] = []
    for item in filtered:
        c_idx = int(getattr(item, "class_index", -1))
        if c_idx in source_indices and c_idx != target_idx:
            remapped.append(replace(item, class_index=target_idx))
        else:
            remapped.append(item)
    return remapped


def split_or_trim_multi_module_boxes(
    detections: list[OBBDetection] | tuple[OBBDetection, ...],
    image_rgb: np.ndarray | None,
) -> list[OBBDetection]:
    """Split or trim single-module defect OBBs that bridge across a dark inter-module gap onto two PV modules.

    Multi-module & layout classes (`string_failure`, `string_reverse_polarity`, `tracker_malfunction`,
    `table_disorientation`, `combiner_box_offline`, `table`, `modules`, `strings`, `coldspot`, etc.)
    are untouched.
    """
    items = list(detections)
    if not items or image_rgb is None or image_rgb.ndim < 2 or image_rgb.size < 64:
        return items
    try:
        import cv2
    except Exception:
        return items

    skip_classes = {0, 5, 6, 10, 12, 13, 14, 15, 20, 27, 29, 33, 34}
    ih, iw = int(image_rgb.shape[0]), int(image_rgb.shape[1])
    if ih < 16 or iw < 16:
        return items
    luma = (
        (0.299 * image_rgb[:, :, 0].astype(np.float32)
         + 0.587 * image_rgb[:, :, 1].astype(np.float32)
         + 0.114 * image_rgb[:, :, 2].astype(np.float32))
        if image_rgb.ndim == 3 and image_rgb.shape[2] >= 3
        else image_rgb.astype(np.float32)
    )

    refined: list[OBBDetection] = []
    for det in items:
        if int(det.class_index) in skip_classes or len(det.polygon) != 4:
            refined.append(det)
            continue
        pts = np.asarray(det.polygon, dtype=np.float64)
        if not np.isfinite(pts).all():
            refined.append(det)
            continue
        e0 = pts[1] - pts[0]
        e1 = pts[2] - pts[1]
        len0 = float(np.linalg.norm(e0))
        len1 = float(np.linalg.norm(e1))
        if min(len0, len1) < 14.0 or max(len0, len1) < 26.0:
            refined.append(det)
            continue

        split_emitted = False
        axis_orders = [(0, len0, len1), (1, len1, len0)] if len0 >= len1 else [(1, len1, len0), (0, len0, len1)]
        for ax_idx, span_u, span_v in axis_orders:
            if span_u < 26.0 or span_v < 12.0:
                continue
            out_w = max(28, min(256, int(round(span_u))))
            out_h = max(14, min(128, int(round(span_v))))
            if ax_idx == 0:
                src_tri = np.float32([pts[0], pts[1], pts[3]])
                p_o, u_vec, v_vec = pts[0], pts[1] - pts[0], pts[3] - pts[0]
            else:
                src_tri = np.float32([pts[1], pts[2], pts[0]])
                p_o, u_vec, v_vec = pts[1], pts[2] - pts[1], pts[0] - pts[1]
            dst_tri = np.float32([[0.0, 0.0], [float(out_w - 1), 0.0], [0.0, float(out_h - 1)]])
            M = cv2.getAffineTransform(src_tri, dst_tri)
            patch = cv2.warpAffine(luma, M, (out_w, out_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            y_lo = max(0, int(round(0.12 * out_h)))
            y_hi = min(out_h, max(y_lo + 2, int(round(0.88 * out_h))))
            core_strip = patch[y_lo:y_hi, :]
            if core_strip.size < 32:
                continue

            prof = np.percentile(core_strip, 75.0, axis=0).astype(np.float32)
            prof_s = np.convolve(np.pad(prof, (1, 1), mode="edge"), np.array([0.25, 0.5, 0.25], dtype=np.float32), mode="valid")
            s_lo = max(3, int(round(0.20 * out_w)))
            s_hi = min(out_w - 3, int(round(0.80 * out_w)))
            if s_hi <= s_lo + 2:
                continue
            v_idx = int(s_lo + np.argmin(prof_s[s_lo:s_hi]))
            v_val = float(prof_s[v_idx])

            left_slice = prof_s[max(1, int(round(0.04 * out_w))):max(2, v_idx - max(2, int(round(0.05 * out_w))))]
            right_slice = prof_s[min(out_w - 2, v_idx + max(2, int(round(0.05 * out_w)))):min(out_w - 1, int(round(0.96 * out_w)))]
            if left_slice.size < 3 or right_slice.size < 3:
                continue
            l_mod = float(np.percentile(left_slice, 85.0))
            r_mod = float(np.percentile(right_slice, 85.0))
            dyn = max(1.0, float(np.max(prof_s) - np.min(prof_s)))
            min_drop = max(22.0, 0.28 * dyn)
            if (min(l_mod, r_mod) - v_val) < min_drop:
                continue

            gap_ceil = v_val + 0.35 * (min(l_mod, r_mod) - v_val)
            g_left = v_idx
            while g_left > 1 and float(prof_s[g_left - 1]) <= gap_ceil:
                g_left -= 1
            g_right = v_idx
            while g_right < (out_w - 2) and float(prof_s[g_right + 1]) <= gap_ceil:
                g_right += 1
            gap_w = g_right - g_left + 1
            min_gap_px = max(3, int(round(0.045 * out_w)))
            if gap_w < min_gap_px or g_left < max(4, int(round(0.14 * out_w))) or (out_w - 1 - g_right) < max(4, int(round(0.14 * out_w))):
                continue

            left_patch = core_strip[:, :g_left]
            right_patch = core_strip[:, g_right + 1:]
            if left_patch.size < 16 or right_patch.size < 16:
                continue
            panel_med = float(np.median(np.concatenate([left_patch.ravel(), right_patch.ravel()])))
            l_hot = float(np.percentile(left_patch, 96.0)) - panel_med
            r_hot = float(np.percentile(right_patch, 96.0)) - panel_med
            peak_hot = max(l_hot, r_hot, 1e-3)

            t_l_end = max(0.12, min(0.88, float(g_left) / float(max(1, out_w - 1))))
            t_r_start = max(t_l_end + 0.02, min(0.90, float(g_right + 1) / float(max(1, out_w - 1))))

            def _sub_obb(t0: float, t1: float) -> tuple[tuple[float, float], ...]:
                c0 = p_o + t0 * u_vec
                c1 = p_o + t1 * u_vec
                c2 = c1 + v_vec
                c3 = c0 + v_vec
                return (
                    (float(c0[0]), float(c0[1])),
                    (float(c1[0]), float(c1[1])),
                    (float(c2[0]), float(c2[1])),
                    (float(c3[0]), float(c3[1])),
                )

            both_modules_hot = (min(l_hot, r_hot) >= max(4.0, 0.38 * peak_hot))
            if both_modules_hot:
                base_sid = det.source_detection_id
                refined.append(replace(
                    det,
                    polygon=_sub_obb(0.0, t_l_end),
                    source_detection_id=(f"{base_sid}a" if base_sid else None),
                ))
                refined.append(replace(
                    det,
                    polygon=_sub_obb(t_r_start, 1.0),
                    source_detection_id=(f"{base_sid}b" if base_sid else None),
                ))
            elif l_hot >= r_hot:
                refined.append(replace(det, polygon=_sub_obb(0.0, t_l_end)))
            else:
                refined.append(replace(det, polygon=_sub_obb(t_r_start, 1.0)))
            split_emitted = True
            break

        if not split_emitted:
            refined.append(det)
    return refined



def sort_detections_deterministically(detections: list[OBBDetection]) -> list[OBBDetection]:
    """Rev 3.0 Sec 23.2: Deterministic post-parallel-merge ordering by (cx, cy, class_index, -confidence)."""
    def _det_key(d: OBBDetection) -> tuple[float, float, int, float]:
        pts = getattr(d, "polygon", None) or ()
        if pts:
            cx = sum(float(p[0]) for p in pts) / float(len(pts))
            cy = sum(float(p[1]) for p in pts) / float(len(pts))
        else:
            cx = cy = 0.0
        return (round(cx, 3), round(cy, 3), int(d.class_index), -float(d.confidence))

    return sorted(detections, key=_det_key)


class InferenceCancelled(BaseException):
    """Cooperative stop signal; BaseException prevents broad per-tile handlers swallowing it."""


class InferenceMode(str, Enum):
    """Encapsulates inference mode state and operations."""
    ORTHOMOSAIC_ONLY = "orthomosaic_only"
    ORTHOMOSAIC_WITH_RAW_FALLBACK = "orthomosaic_with_raw_fallback"
    STANDALONE_THERMAL_BATCH = "standalone_thermal_batch"


@dataclass(frozen=True)
class InferenceConfig:
    """Encapsulates inference config state and operations."""
    mode: InferenceMode = InferenceMode.ORTHOMOSAIC_ONLY
    tile_width: int = 1024
    tile_height: int = 1024
    overlap_fraction: float = 0.2
    conf_thresh: float = 0.25
    iou_thresh: float = 0.45
    class_agnostic_nms: bool = True
    use_module_dimensions: bool = False
    module_dimensions: tuple[dict[str, Any], ...] = ()
    module_min_size_ratio: float = 0.60
    raw_batch_size: int = 8
    raw_workers: int = 4
    tile_batch_size: int = 24
    tile_reader_workers: int = 4
    tile_prefetch_batches: int = 4
    nodata_skip_fraction: float = 0.01
    raw_consensus_floor: float = 0.15
    multi_view_consensus_min_frames: int = 3
    thermal_contrast_normalization: bool = False
    thermal_contrast_method: str = "none"
    thermal_contrast_tables_only: bool = False
    force_grayscale: bool = False
    grayscale_fallback: bool = True
    tile_raw_images: bool = True
    multi_view_verification: bool = False
    hybrid_missed_defect_pipeline: bool = False
    enable_yoloe_pass2: bool = False
    enable_legacy_heuristic_pass2: bool | None = None
    yoloe_weights_path: str | None = None
    pass2_conf_floor: float = 0.12
    pass2_min_delta_t_c: float = 2.5
    reflectance_map_path: str | None = None
    module_type: str = "other"
    hybrid_in_memory_loader: bool = False
    hybrid_max_ram_mb: int = 2048
    allowed_output_classes: tuple[int, ...] | None = None
    class_conf_thresholds: dict[int, float] | None = None

    def __post_init__(self) -> None:
        if self.tile_width < 64 or self.tile_height < 64:
            raise ValueError("Tile width and height must be at least 64 pixels")
        if not np.isfinite(self.overlap_fraction) or not 0.0 <= self.overlap_fraction < 1.0:
            raise ValueError("Tile overlap must be finite and in [0, 1)")
        if not np.isfinite(self.conf_thresh) or not 0.0 <= self.conf_thresh <= 1.0:
            raise ValueError("Confidence threshold must be in [0, 1]")
        if not np.isfinite(self.iou_thresh) or not 0.0 <= self.iou_thresh <= 1.0:
            raise ValueError("IoU threshold must be in [0, 1]")
        if isinstance(self.raw_batch_size, bool) or not isinstance(self.raw_batch_size, int) or not 1 <= self.raw_batch_size <= 64:
            raise ValueError("Raw image batch size must be an integer in [1, 64]")
        if isinstance(self.raw_workers, bool) or not isinstance(self.raw_workers, int) or not 1 <= self.raw_workers <= 16:
            raise ValueError("Raw image loading workers must be an integer in [1, 16]")
        if isinstance(self.tile_batch_size, bool) or not isinstance(self.tile_batch_size, int) or not 1 <= self.tile_batch_size <= 64:
            raise ValueError("Orthomosaic tile batch size must be an integer in [1, 64]")
        if isinstance(self.tile_reader_workers, bool) or not isinstance(self.tile_reader_workers, int) or not 1 <= self.tile_reader_workers <= 4:
            raise ValueError("Orthomosaic tile reader workers must be an integer in [1, 4]")
        if isinstance(self.tile_prefetch_batches, bool) or not isinstance(self.tile_prefetch_batches, int) or not 1 <= self.tile_prefetch_batches <= 4:
            raise ValueError("Orthomosaic tile prefetch batches must be an integer in [1, 4]")
        if (isinstance(self.nodata_skip_fraction, bool) or not np.isfinite(self.nodata_skip_fraction)
                or not 0.0 <= float(self.nodata_skip_fraction) < 1.0):
            raise ValueError("NoData skip fraction must be finite and in [0, 1)")
        if not np.isfinite(self.raw_consensus_floor) or not 0.0 <= self.raw_consensus_floor <= 1.0:
            raise ValueError("Raw consensus floor must be finite and in [0, 1]")
        if isinstance(self.multi_view_consensus_min_frames, bool) or not 2 <= int(self.multi_view_consensus_min_frames) <= 20:
            raise ValueError("Multi-view consensus requires between 2 and 20 distinct frames")
        if not np.isfinite(self.module_min_size_ratio) or not 0.10 <= float(self.module_min_size_ratio) <= 1.0:
            raise ValueError("Module minimum size ratio must be in [0.10, 1.0]")
        norm_dims: list[dict[str, Any]] = []
        for item in (self.module_dimensions or ()):
            if hasattr(item, "normalized_dimensions") and callable(item.normalized_dimensions):
                norm_dims.append(dict(item.normalized_dimensions()))
            elif isinstance(item, dict):
                w_m = item.get("width_m") if item.get("width_m") is not None else (
                    float(item["length_mm"]) / 1000.0 if item.get("length_mm") is not None else None
                )
                h_m = item.get("height_m") if item.get("height_m") is not None else (
                    float(item["height_mm"]) / 1000.0 if item.get("height_mm") is not None else None
                )
                if w_m is not None and h_m is not None and float(w_m) > 0 and float(h_m) > 0:
                    norm_dims.append({
                        "name": str(item.get("name") or "Module"),
                        "width_m": float(w_m),
                        "height_m": float(h_m),
                    })
        object.__setattr__(self, "module_dimensions", tuple(norm_dims))
        if self.allowed_output_classes is not None:
            clean_allowed = tuple(sorted({
                int(c) for c in self.allowed_output_classes
                if not isinstance(c, bool) and isinstance(c, (int, float)) and int(c) >= 0
            }))
            object.__setattr__(self, "allowed_output_classes", clean_allowed)


@dataclass(frozen=True)
class AssetInferenceResult:
    """Encapsulates asset inference result state and operations."""
    asset_path: str
    coordinate_space: str  # "georeferenced" | "image_pixels"
    status: str  # "needs_review" | "partial_error" | "clean" | "decode_error" | "inference_error"
    detections: tuple[OBBDetection, ...]
    tile_count: int = 0
    processed_tile_count: int = 0
    failed_tile_count: int = 0
    skipped_nodata_tile_count: int = 0
    error: str | None = None
    sha256: str | None = None
    width: int | None = None
    height: int | None = None
    crs: str | None = None
    transform: tuple[float, ...] | None = None
    processing_unit: str = "tiles"  # "tiles" for orthomosaics, "full_image" for raw frames
    anomaly_copy_path: str | None = None
    anomaly_copy_error: str | None = None
    source_type: str = "asset"  # "primary_map" | "raw_image" | "asset"
    display_name: str | None = None
    detail_only: bool = False
    registration_status: str | None = None
    registration_method: str | None = None
    registration_inliers: int = 0
    registration_matches: int = 0
    registration_inlier_ratio: float | None = None
    registration_error: float | None = None
    registration_message: str | None = None
    mapped_detection_count: int = 0
    crs_wkt: str | None = None


DetectorFn = Callable[[np.ndarray], list[OBBDetection]]
ProgressFn = Callable[[dict[str, Any]], None]


def _apply_raster_display_scaling(
    values: np.ndarray,
    indexes: tuple[int, ...],
    scales: tuple[float, ...] | list[float],
    offsets: tuple[float, ...] | list[float],
) -> np.ndarray:
    """Apply per-band GeoTIFF scale/offset for display without claiming calibration."""
    array = np.asarray(values)
    if array.ndim != 3 or array.shape[0] != len(indexes):
        raise InferenceError("Raster display samples must have shape (selected_bands, height, width)")
    try:
        selected_scales = np.asarray([scales[index - 1] for index in indexes], dtype=np.float64)
        selected_offsets = np.asarray([offsets[index - 1] for index in indexes], dtype=np.float64)
    except (IndexError, TypeError, ValueError) as exc:
        raise InferenceError("Raster band scale/offset metadata does not match the selected bands") from exc
    if not np.isfinite(selected_scales).all() or not np.isfinite(selected_offsets).all():
        raise InferenceError("Raster band scale/offset metadata must be finite")
    if np.all(selected_scales == 1.0) and np.all(selected_offsets == 0.0):
        return array
    # Evaluate metadata in its native precision before deciding whether the
    # result can safely use the compact display dtype.
    scaled = array.astype(np.float64, copy=True)
    with np.errstate(over="ignore", invalid="ignore"):
        scaled *= selected_scales[:, None, None]
        scaled += selected_offsets[:, None, None]
    limit = np.finfo(np.float32).max
    # Display/model tensors cannot represent values beyond float32 safely.
    # Keeping huge finite float64 numbers bypasses validity masks and causes
    # numeric overflow later when converting a tile to the model input dtype.
    if array.dtype.itemsize <= 4 and not np.any(np.abs(scaled) > limit):
        return scaled.astype(np.float32)
    if np.any(~np.isfinite(scaled) | (np.abs(scaled) > limit)):
        scaled = scaled.copy()
        scaled[~np.isfinite(scaled) | (np.abs(scaled) > limit)] = np.nan
    return scaled


@lru_cache(maxsize=32)
def _cached_raster_display_profile(
    asset_value: str, mtime_ns: int, ctime_ns: int, size_bytes: int, device_id: int, inode: int,
    small_file_fingerprint: str, contrast_profile: str,
):
    """Cache stable display bands, palette and asset-wide stretch by file identity."""
    try:
        import rasterio
    except ImportError as exc:
        raise InferenceError("rasterio is required for GeoTIFF inference") from exc

    asset = Path(asset_value)
    with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, asset) as ds:
        colorinterp = tuple(str(getattr(value, "name", value)).split(".")[-1].casefold() for value in ds.colorinterp)
        is_palette = ds.count == 1 and bool(colorinterp) and colorinterp[0] == "palette"
        indexes = (1,) if ds.count < 3 or is_palette else (1, 2, 3)
        if ds.count >= 3 and not is_palette:
            # Explicit GDAL colour roles take precedence over storage order.
            roles = ("red", "green", "blue")
            if all(colorinterp.count(role) == 1 for role in roles):
                indexes = tuple(colorinterp.index(role) + 1 for role in roles)
            else:
                # Accept exact descriptive band names, never guess from band count.
                descriptions = tuple(str(value or "").strip().casefold() for value in ds.descriptions)
                if all(descriptions.count(role) == 1 for role in roles):
                    indexes = tuple(descriptions.index(role) + 1 for role in roles)
                else:
                    # Only use explicitly unit-labelled centre wavelengths.
                    candidates = {role: [] for role in roles}
                    for band in range(1, ds.count + 1):
                        tags = {str(k).casefold(): str(v).strip().casefold()
                                for k, v in ds.tags(band).items()}
                        raw = tags.get("center_wavelength", tags.get("wavelength"))
                        unit = tags.get("wavelength_units", tags.get("wavelength_unit", ""))
                        try:
                            wavelength = float(raw)
                        except (TypeError, ValueError):
                            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/inference.py:861", exc_info=True)
                            continue
                        if unit in {"um", "µm", "micrometer", "micrometers", "micrometre", "micrometres"}:
                            wavelength *= 1000.0
                        elif unit not in {"nm", "nanometer", "nanometers", "nanometre", "nanometres"}:
                            continue
                        for role, low, high in (("blue", 450, 495), ("green", 500, 570), ("red", 620, 690)):
                            if low <= wavelength <= high:
                                candidates[role].append(band)
                    if all(len(candidates[role]) == 1 for role in roles):
                        indexes = tuple(candidates[role][0] for role in roles)
        palette_values = None
        if is_palette:
            try:
                cmap = ds.colormap(1)
                expected_indexes = range(256)
                if len(cmap) != 256 or any(index not in cmap for index in expected_indexes):
                    raise InferenceError(
                        f"Palette-indexed raster {asset.name} does not contain a complete 256-entry colour table"
                    )
                palette = np.zeros((256, 3), dtype=np.uint8)
                for index, color in cmap.items():
                    palette[int(index)] = np.asarray(color[:3], dtype=np.uint8)
                palette_values = tuple(tuple(int(v) for v in row) for row in palette)
            except InferenceError:
                raise
            except Exception as exc:
                raise InferenceError(f"Could not read the embedded palette from {asset.name}: {exc}") from exc

        value_range = None
        # Explicit physical units, not band count or pixel magnitude, identify reflectance.
        reflectance = not is_palette and all(
            str(ds.units[i - 1] or "").strip().casefold() in {"reflectance", "unitless reflectance"}
            for i in indexes
        )
        if reflectance:
            value_range = (0.0, 1.0)
        if not reflectance and not is_palette and any(str(ds.dtypes[i - 1]).lower() not in {"uint8", "int8"} for i in indexes):
            try:
                # Sample the entire footprint with bounded memory, including interior rows.
                sample_h, sample_w = min(1024, ds.height), min(1024, ds.width)
                sample = ds.read(indexes=list(indexes),
                                 out_shape=(len(indexes), sample_h, sample_w), masked=True)
                values = _apply_raster_display_scaling(
                    np.asarray(sample.data), indexes, ds.scales, ds.offsets
                ).astype(np.float32, copy=False)
                valid = ~np.ma.getmaskarray(sample) & np.isfinite(values)
                valid &= (ds.dataset_mask(out_shape=(sample_h, sample_w)) > 0)[None, :, :]
                if ds.nodata is None and sample_h >= 16 and sample_w >= 16 and np.any(valid):
                    b0 = values[0]
                    v0 = valid[0]
                    edge_mask = np.zeros((sample_h, sample_w), dtype=bool)
                    edge_mask[0, :] = True
                    edge_mask[-1, :] = True
                    edge_mask[:, 0] = True
                    edge_mask[:, -1] = True
                    edge_vals = b0[edge_mask & v0]
                    if edge_vals.size >= 16:
                        u_vals, u_cnts = np.unique(edge_vals, return_counts=True)
                        dom_idx = int(np.argmax(u_cnts))
                        dom_val = float(u_vals[dom_idx])
                        if u_cnts[dom_idx] >= 0.25 * edge_vals.size and (
                            dom_val in {0.0, 65535.0, 32767.0, -32768.0, -9999.0, 9999.0, -10000.0}
                            or abs(dom_val) >= 1.0e15
                        ):
                            same_all = np.all(np.isclose(values, dom_val, rtol=0.0, atol=1e-4), axis=0)
                            seeds = np.argwhere(edge_mask & same_all)
                            if seeds.size > 0:
                                collar = np.zeros((sample_h, sample_w), dtype=bool)
                                stack_pts = [tuple(int(x) for x in pt) for pt in seeds]
                                for r_s, c_s in stack_pts:
                                    collar[r_s, c_s] = True
                                idx_q = 0
                                while idx_q < len(stack_pts):
                                    cr, cc = stack_pts[idx_q]
                                    idx_q += 1
                                    for nr, nc in ((cr - 1, cc), (cr + 1, cc), (cr, cc - 1), (cr, cc + 1)):
                                        if 0 <= nr < sample_h and 0 <= nc < sample_w and not collar[nr, nc] and same_all[nr, nc]:
                                            collar[nr, nc] = True
                                            stack_pts.append((nr, nc))
                                if np.count_nonzero(v0 & ~collar) >= max(16, int(0.02 * sample_h * sample_w)):
                                    valid = valid & (~collar)[None, :, :]
                if np.any(valid):
                    from .thermal_contrast import estimate_value_range
                    measured = estimate_value_range(values[valid], contrast_profile)
                    value_range = measured
                    # Independent stretches are opt-in: thermal colour ratios stay intact.
                    if ds.tags().get("SOLARPV_NORMALIZATION", "").strip().casefold() == "per_band" and len(indexes) == 3:
                        ranges = []
                        for band_values, band_valid in zip(values, valid):
                            measured = estimate_value_range(band_values[band_valid], contrast_profile)
                            ranges.append(measured or (0.0, 0.0))
                        value_range = tuple(ranges)
            except Exception:
                logging.warning("Could not calculate a raster-wide display range for %s; using local scaling", asset, exc_info=True)
        return indexes, value_range, palette_values


_SMALL_RASTER_PROFILE_HASH_LIMIT = 8 * 1024 * 1024


def _small_raster_profile_fingerprint(path: Path, size_bytes: int) -> str:
    """Hash small raster assets so Windows same-size/same-timestamp edits invalidate cache.

    Large orthomosaics deliberately remain stat-keyed: hashing multi-gigabyte files for
    each map tile request would defeat the bounded windowed raster pipeline.
    """
    if size_bytes < 0 or size_bytes > _SMALL_RASTER_PROFILE_HASH_LIMIT:
        return ""
    digest = hashlib.blake2b(digest_size=16)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def get_raster_display_profile(asset: str | Path):
    """Return a cached asset-wide display profile shared by inference, annotation and XYZ tiles."""
    path = Path(asset).expanduser().resolve(strict=True)
    stat = path.stat()
    from .thermal_contrast import active_profile_name
    fingerprint = _small_raster_profile_fingerprint(path, int(stat.st_size))
    return _cached_raster_display_profile(
        str(path), stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size,
        int(getattr(stat, "st_dev", 0)), int(getattr(stat, "st_ino", 0)), fingerprint, active_profile_name(),
    )


_ACTIVE_ORTHO_RAM_CACHE_LOCK = threading.Lock()
_ACTIVE_ORTHO_RAM_CACHE: dict[str, Any] = {
    "key": None,
    "rgb": None,
    "valid_2d": None,
}


def _available_ram_bytes_safe() -> int | None:
    """Return available physical/cgroup RAM across Windows (GlobalMemoryStatusEx), Linux, and macOS."""
    try:
        from .training_performance import available_host_memory_bytes
        host_avail = available_host_memory_bytes()
        if host_avail is not None and int(host_avail) > 0:
            return int(host_avail)
    except Exception:
        logging.getLogger(__name__).debug("available_host_memory_bytes probe unavailable", exc_info=True)
    try:
        import psutil
        avail = int(psutil.virtual_memory().available)
        return avail if avail > 0 else None
    except Exception:
        logging.getLogger(__name__).debug("psutil available RAM probe unavailable", exc_info=True)
    try:
        if hasattr(os, "sysconf") and "SC_AVPHYS_PAGES" in os.sysconf_names and "SC_PAGE_SIZE" in os.sysconf_names:
            avail = int(os.sysconf("SC_AVPHYS_PAGES")) * int(os.sysconf("SC_PAGE_SIZE"))
            return avail if avail > 0 else None
    except Exception:
        logging.getLogger(__name__).debug("sysconf available RAM probe unavailable", exc_info=True)
    return None


def get_cached_in_memory_orthomosaic(asset: str | Path) -> tuple[np.ndarray, np.ndarray] | None:
    """Return `(rgb_uint8_hwc, valid_2d_bool)` if `asset` matches the active in-memory orthomosaic cache."""
    try:
        p = Path(asset).expanduser().resolve(strict=True)
        st = p.stat()
        key = (str(p), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None
    with _ACTIVE_ORTHO_RAM_CACHE_LOCK:
        if _ACTIVE_ORTHO_RAM_CACHE.get("key") == key and _ACTIVE_ORTHO_RAM_CACHE.get("rgb") is not None:
            return _ACTIVE_ORTHO_RAM_CACHE["rgb"], _ACTIVE_ORTHO_RAM_CACHE["valid_2d"]
    return None


def clear_cached_in_memory_orthomosaic() -> bool:
    """Release any cached in-memory orthomosaic buffer and return True iff a buffer was freed."""
    with _ACTIVE_ORTHO_RAM_CACHE_LOCK:
        had_buffer = _ACTIVE_ORTHO_RAM_CACHE.get("rgb") is not None
        _ACTIVE_ORTHO_RAM_CACHE["key"] = None
        _ACTIVE_ORTHO_RAM_CACHE["rgb"] = None
        _ACTIVE_ORTHO_RAM_CACHE["valid_2d"] = None
    return had_buffer


SAFE_RASTERIO_DRIVERS: tuple[str, ...] = ("GTiff", "PNG", "JPEG")


def _safe_rasterio_open(rasterio_mod: Any, path: str | Path, **kwargs: Any):
    """SEC-03: Open rasters strictly with explicit safe GDAL drivers (blocking VRT/HTTP/DOD inclusion)."""
    kw = dict(kwargs)
    kw.setdefault("allowed_drivers", list(SAFE_RASTERIO_DRIVERS))
    try:
        return rasterio_mod.open(path, **kw)
    except TypeError:
        kw.pop("allowed_drivers", None)
        return rasterio_mod.open(path, **kw)


@contextmanager
def _fast_gdal_env(rasterio_mod: Any, *, cache_mb: int = 128, num_threads: str = "2"):
    """Suppress slow GDAL sibling-directory scans, block unsafe VRT/HTTP drivers (SEC-03), and cap GDAL threads."""
    env_cls = getattr(rasterio_mod, "Env", None)
    if callable(env_cls):
        with env_cls(
            GDAL_DISABLE_READDIR_ON_OPEN="TRUE",
            GDAL_SKIP="VRT,DOD,HTTP",
            GDAL_CACHEMAX=int(cache_mb) * 1024 * 1024,
            GDAL_NUM_THREADS=str(num_threads),
        ):
            yield
    else:
        yield


def _try_preload_orthomosaic_in_memory(
    asset: Path,
    info: Any,
    *,
    max_ram_mb: int = 2048,
    max_avail_ram_fraction: float = 0.25,
) -> tuple[np.ndarray, np.ndarray, str] | None:
    """Single-read RAM loader for orthomosaics within the configured RAM budget; returns None to fall back to windowed reads."""
    # HR-64-HYBRID-RAM-LOADER: Check existing 1-site RAM cache first so re-reads within the same site take 0 ms.
    cached = get_cached_in_memory_orthomosaic(asset)
    if cached is not None:
        return cached[0], cached[1], "in_memory_cached"

    if getattr(info, "kind", None) != "raster":
        return None
    w, h = int(getattr(info, "width", 0) or 0), int(getattr(info, "height", 0) or 0)
    if w <= 0 or h <= 0:
        return None

    env_cap_raw = os.environ.get("SOLARPV_ORTHO_RAM_CACHE_MAX_MB", "").strip()
    eff_max_ram_mb = int(max_ram_mb or 2048)
    if env_cap_raw:
        try:
            env_cap_mb = int(env_cap_raw)
            if env_cap_mb <= 0:
                return None
            eff_max_ram_mb = min(eff_max_ram_mb, env_cap_mb)
        except ValueError:
            logging.getLogger(__name__).debug("Ignoring invalid SOLARPV_ORTHO_RAM_CACHE_MAX_MB=%r", env_cap_raw)
    cap_bytes = max(128, eff_max_ram_mb) * 1024 * 1024
    avail = _available_ram_bytes_safe()
    # Bound peak temporary decode working set to <=20% of available host RAM so Windows never silently swaps to disk.
    ram_budget = min(cap_bytes, int(avail * min(0.20, float(max_avail_ram_fraction)))) if avail is not None else cap_bytes

    # Pre-check minimum peak footprint (data + mask + rgb copy >= 8 bytes/pixel even for 8-bit 3-band)
    if (w * h * 8) > ram_budget:
        return None

    try:
        import rasterio
    except ImportError:
        return None

    try:
        resolved_p = asset.expanduser().resolve(strict=True)
        st = resolved_p.stat()
        indexes, value_range, palette_values = get_raster_display_profile(resolved_p)
        with _fast_gdal_env(rasterio, cache_mb=256, num_threads="ALL_CPUS"), _safe_rasterio_open(rasterio, resolved_p) as ds:
            if (ds.width, ds.height) != (w, h):
                return None
            itemsize = max(np.dtype(ds.dtypes[i - 1]).itemsize for i in indexes)
            # Peak allocation: masked read data + mask + dataset_valid + scaling float32 (if >1 byte/band) + uint8 RGB
            scale_extra = (len(indexes) * 4) if itemsize > 1 else 0
            est_peak_bytes = w * h * (len(indexes) * itemsize * 2 + 6 + scale_extra)
            if est_peak_bytes > ram_budget:
                return None
            dataset_valid = ds.dataset_mask() > 0
            if palette_values is not None:
                indexed = ds.read(1, masked=True)
                values = np.asarray(indexed.data)
                valid_2d = (~np.ma.getmaskarray(indexed)) & dataset_valid & _palette_index_valid_mask(values, len(palette_values))
                rgb = raster_window_to_rgb(values, valid_2d, value_range, palette_values, channel_first=False)
            else:
                data = ds.read(indexes=list(indexes), masked=True)
                valid_3d = (~np.ma.getmaskarray(data)) & dataset_valid[None, :, :]
                values = _apply_raster_display_scaling(np.asarray(data.data), indexes, ds.scales, ds.offsets)
                if not np.issubdtype(values.dtype, np.integer):
                    valid_3d &= np.isfinite(values)
                del data
                rgb = _to_rgb_uint8(values, valid_3d, value_range=value_range, channel_first=True)
                valid_2d = np.any(valid_3d, axis=0) if valid_3d.ndim == 3 else valid_3d
                del values, valid_3d
        with _ACTIVE_ORTHO_RAM_CACHE_LOCK:
            _ACTIVE_ORTHO_RAM_CACHE["key"] = (str(resolved_p), int(st.st_mtime_ns), int(st.st_size))
            _ACTIVE_ORTHO_RAM_CACHE["rgb"] = rgb
            _ACTIVE_ORTHO_RAM_CACHE["valid_2d"] = valid_2d
        return rgb, valid_2d, "in_memory"
    except MemoryError:
        clear_cached_in_memory_orthomosaic()
        return None
    except Exception:
        logging.getLogger(__name__).debug("Hybrid in-memory preload skipped; using windowed Rasterio fallback", exc_info=True)
        return None


@contextmanager
def _open_asset_window_reader(asset: Path, info, *, model_profile=None):
    """Open an asset once and serve all tile windows with a consistent display profile."""
    # HR-64-HYBRID-RAM-LOADER: Serve sub-windows directly from the 1-site RAM cache whenever available!
    if model_profile is None and getattr(info, "kind", None) == "raster":
        cached_pair = get_cached_in_memory_orthomosaic(asset)
        if cached_pair is not None:
            c_rgb, c_valid_2d = cached_pair

            def read_cached_window(x_off: int, y_off: int, width: int, height: int):
                if isinstance(x_off, bool) or isinstance(y_off, bool) or isinstance(width, bool) or isinstance(height, bool):
                    raise InferenceError("Window coordinates must be integers.")
                x_off, y_off, width, height = int(x_off), int(y_off), int(width), int(height)
                if width < 1 or height < 1:
                    raise InferenceError("Window dimensions must be positive.")
                img_h, img_w = int(c_rgb.shape[0]), int(c_rgb.shape[1])
                ix0, iy0 = max(0, x_off), max(0, y_off)
                ix1, iy1 = min(img_w, x_off + width), min(img_h, y_off + height)
                if ix1 <= ix0 or iy1 <= iy0:
                    raise InferenceError("Requested inference window is outside the raster bounds.")
                if ix0 == x_off and iy0 == y_off and (ix1 - ix0) == width and (iy1 - iy0) == height:
                    sub_rgb = c_rgb[iy0:iy1, ix0:ix1]
                    sub_val = c_valid_2d[iy0:iy1, ix0:ix1]
                else:
                    # HR-89-EDGE-CROP-PADDING: Zero-pad edge overhang so edge crops never fail.
                    sub_rgb = np.zeros((height, width, c_rgb.shape[2]), dtype=c_rgb.dtype)
                    sub_val = np.zeros((height, width), dtype=bool)
                    dx, dy = ix0 - x_off, iy0 - y_off
                    sub_rgb[dy:dy + (iy1 - iy0), dx:dx + (ix1 - ix0)] = c_rgb[iy0:iy1, ix0:ix1]
                    sub_val[dy:dy + (iy1 - iy0), dx:dx + (ix1 - ix0)] = c_valid_2d[iy0:iy1, ix0:ix1]
                return np.moveaxis(sub_rgb, -1, 0), np.repeat(sub_val[None, :, :], 3, axis=0)

            yield read_cached_window, None
            return

    if info.kind == "raster":
        try:
            import rasterio
            from rasterio.windows import Window
        except ImportError as exc:
            raise InferenceError("rasterio is required for GeoTIFF inference") from exc
        if model_profile is None:
            indexes, value_range, palette_values = get_raster_display_profile(asset)
        else:
            indexes, value_range = model_profile
            palette_values = None
        with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, asset) as ds:
            if (ds.width, ds.height) != (info.width, info.height):
                raise InferenceError("Raster dimensions changed after asset inspection.")
            if info.transform is not None and tuple(ds.transform)[:6] != tuple(info.transform):
                raise InferenceError("Raster geotransform changed after asset inspection.")
            from rasterio.crs import CRS
            expected_crs = CRS.from_user_input(info.crs_wkt or info.crs) if (info.crs_wkt or info.crs) else None
            if ds.crs != expected_crs:
                raise InferenceError("Raster CRS changed after asset inspection.")
            if model_profile is not None and (
                not indexes or any(index < 1 or index > ds.count for index in indexes)
            ):
                raise InferenceError("Raster does not contain the ONNX model's declared input bands.")
            def read_window(x_off: int, y_off: int, width: int, height: int):
                if isinstance(x_off, bool) or isinstance(y_off, bool) or isinstance(width, bool) or isinstance(height, bool):
                    raise InferenceError("Window coordinates must be integers.")
                x_off, y_off, width, height = int(x_off), int(y_off), int(width), int(height)
                if width < 1 or height < 1:
                    raise InferenceError("Window dimensions must be positive.")
                ix0, iy0 = max(0, x_off), max(0, y_off)
                ix1, iy1 = min(int(ds.width), x_off + width), min(int(ds.height), y_off + height)
                if ix1 <= ix0 or iy1 <= iy0:
                    raise InferenceError("Requested inference window is outside the raster bounds.")
                is_edge_pad = (ix0 != x_off or iy0 != y_off or (ix1 - ix0) != width or (iy1 - iy0) != height)
                win = Window(x_off, y_off, width, height)
                if is_edge_pad:
                    # HR-89-EDGE-CROP-PADDING: Boundless zero-padded rasterio read with strict in-bounds validity mask.
                    in_mask = np.zeros((height, width), dtype=bool)
                    dx, dy = ix0 - x_off, iy0 - y_off
                    in_win = Window(ix0, iy0, ix1 - ix0, iy1 - iy0)
                    in_mask[dy:dy + (iy1 - iy0), dx:dx + (ix1 - ix0)] = ds.dataset_mask(window=in_win) > 0
                    dataset_valid = in_mask
                else:
                    dataset_valid = ds.dataset_mask(window=win) > 0
                if palette_values is not None:
                    indexed = ds.read(1, window=win, masked=True, boundless=is_edge_pad, fill_value=0)
                    values = np.asarray(indexed.data)
                    valid = (~np.ma.getmaskarray(indexed)) & dataset_valid
                    valid &= _palette_index_valid_mask(values, len(palette_values))
                    rgb = raster_window_to_rgb(values, valid, value_range, palette_values, channel_first=False)
                    rgb_chw = np.moveaxis(rgb, -1, 0)
                    return rgb_chw, np.repeat(valid[None, :, :], 3, axis=0)
                data = ds.read(indexes=list(indexes), window=win, masked=True, boundless=is_edge_pad, fill_value=0)
                valid = ~np.ma.getmaskarray(data)
                valid &= dataset_valid[None, :, :]
                values = _apply_raster_display_scaling(
                    np.asarray(data.data), indexes, ds.scales, ds.offsets
                )
                valid &= np.isfinite(values)
                return values, valid

            yield read_window, value_range
        return

    if model_profile is not None:
        raise InferenceError("Multiband ONNX models require raster input with the declared bands.")
    if asset.suffix.lower() in {".fff", ".seq"}:
        from .flir_radiometry import render_flir_raw_visual_uint8
        gray_u8 = render_flir_raw_visual_uint8(asset)
        if gray_u8 is None:
            raise InferenceError(f"Could not decode FLIR raw frame {asset.name}")
        def read_flir_window(x_off: int, y_off: int, width: int, height: int):
            x_off, y_off, width, height = int(x_off), int(y_off), int(width), int(height)
            fh, fw = int(gray_u8.shape[0]), int(gray_u8.shape[1])
            ix0, iy0 = max(0, x_off), max(0, y_off)
            ix1, iy1 = min(fw, x_off + width), min(fh, y_off + height)
            if ix1 <= ix0 or iy1 <= iy0:
                raise InferenceError("Requested inference window is outside the image bounds.")
            if ix0 == x_off and iy0 == y_off and (ix1 - ix0) == width and (iy1 - iy0) == height:
                crop = gray_u8[iy0:iy1, ix0:ix1].copy()
                return crop, np.ones(crop.shape[:2], dtype=bool)
            crop = np.zeros((height, width), dtype=gray_u8.dtype)
            valid_f = np.zeros((height, width), dtype=bool)
            dx, dy = ix0 - x_off, iy0 - y_off
            crop[dy:dy + (iy1 - iy0), dx:dx + (ix1 - ix0)] = gray_u8[iy0:iy1, ix0:ix1]
            valid_f[dy:dy + (iy1 - iy0), dx:dx + (ix1 - ix0)] = True
            return crop, valid_f
        yield read_flir_window, None
        return
    try:
        from PIL import Image
    except ImportError as exc:
        raise InferenceError("Pillow is required for standard-image inference") from exc
    with Image.open(asset) as source:
        def read_window(x_off: int, y_off: int, width: int, height: int):
            x_off, y_off, width, height = int(x_off), int(y_off), int(width), int(height)
            ix0, iy0 = max(0, x_off), max(0, y_off)
            ix1, iy1 = min(int(source.width), x_off + width), min(int(source.height), y_off + height)
            if width < 1 or height < 1 or ix1 <= ix0 or iy1 <= iy0:
                raise InferenceError("Requested inference window is outside the image bounds.")
            # PIL .crop() natively zero-pads outside image bounds; build exact in-bounds validity mask.
            in_bounds = np.zeros((height, width), dtype=bool)
            dx, dy = ix0 - x_off, iy0 - y_off
            in_bounds[dy:dy + (iy1 - iy0), dx:dx + (ix1 - ix0)] = True
            crop = source.crop((x_off, y_off, x_off + width, y_off + height))
            if crop.mode in ("1", "L", "I", "I;16", "I;16B", "I;16L", "F"):
                values = np.asarray(crop).copy()
                return values, np.isfinite(values) & in_bounds
            if crop.mode == "RGB":
                rgb = np.asarray(crop).copy()
                return rgb, in_bounds
            if crop.mode == "RGBA":
                rgba = np.asarray(crop)
                return rgba[:, :, :3].copy(), (rgba[:, :, 3] > 0) & in_bounds
            if "A" in crop.getbands() or "transparency" in crop.info:
                rgba = np.asarray(crop.convert("RGBA"))
                return rgba[:, :, :3].copy(), (rgba[:, :, 3] > 0) & in_bounds
            rgb = np.asarray(crop.convert("RGB"))
            return rgb, in_bounds

        yield read_window, None


def _to_rgb_uint8(
    arr: np.ndarray,
    valid_mask: np.ndarray | None = None,
    value_range: tuple[float, float] | tuple[tuple[float, float], ...] | None = None,
    *,
    channel_first: bool | None = None,
) -> np.ndarray:
    """Convert a raster window to RGB uint8 using only valid samples for scaling.

    Validity is retained per band. A masked band does not erase otherwise valid
    colour channels at the same pixel, while pixels with no valid selected bands
    remain black. A single shared min/max preserves the source colour ratios.
    """
    a = np.asarray(arr)
    is_channel_first = (
        bool(channel_first) if channel_first is not None
        else a.ndim == 3 and a.shape[0] in (1, 3, 4) and a.shape[2] not in (1, 3, 4)
    )
    if is_channel_first:
        a = np.transpose(a, (1, 2, 0))
    if a.ndim == 2:
        a = np.repeat(a[:, :, None], 3, axis=2)
    elif a.ndim == 3 and a.shape[2] == 1:
        a = np.repeat(a, 3, axis=2)
    elif a.ndim == 3 and a.shape[2] >= 3:
        a = a[:, :, :3]
    else:
        raise InferenceError(f"Unsupported tile array shape: {a.shape}")

    # HR-63-BATCH-PERF: Integer dtypes (e.g. uint8/uint16) cannot hold NaN/Inf; avoid full-tile boolean allocation.
    channel_valid = np.ones(a.shape, dtype=bool) if np.issubdtype(a.dtype, np.integer) else np.isfinite(a)
    if valid_mask is not None:
        mask = np.asarray(valid_mask, dtype=bool)
        mask_channel_first = (
            bool(channel_first) if channel_first is not None
            else mask.ndim == 3 and mask.shape[0] in (1, 3, 4) and mask.shape[2] not in (1, 3, 4)
        )
        if mask_channel_first and mask.ndim == 3:
            mask = np.transpose(mask, (1, 2, 0))
        if mask.ndim == 2:
            if mask.shape != a.shape[:2]:
                raise InferenceError(f"Validity mask shape {mask.shape} does not match tile {a.shape[:2]}")
            mask = mask[:, :, None]
        elif mask.ndim == 3:
            if mask.shape[:2] != a.shape[:2]:
                raise InferenceError(f"Validity mask shape {mask.shape} does not match tile {a.shape}")
            if mask.shape[2] == 1:
                mask = np.repeat(mask, a.shape[2], axis=2)
            elif mask.shape[2] >= a.shape[2]:
                mask = mask[:, :, :a.shape[2]]
            else:
                raise InferenceError(f"Validity mask has {mask.shape[2]} bands; tile has {a.shape[2]}")
        else:
            raise InferenceError(f"Unsupported validity mask shape: {mask.shape}")
        channel_valid &= mask

    if a.dtype == np.uint8 and value_range is None:
        result = a.copy()
        result[~channel_valid] = 0
        return result

    valid_values = a[channel_valid]
    if valid_values.size == 0:
        return np.zeros(a.shape, dtype=np.uint8)
    if value_range is not None and np.asarray(value_range).shape == (3, 2):
        ranges = np.asarray(value_range, dtype=np.float32)
        lo, hi = ranges[:, 0], ranges[:, 1]
        usable = np.isfinite(lo) & np.isfinite(hi) & (hi > lo)
        denominator = np.where(usable, hi - lo, 1.0)
        scaled = np.clip((a.astype(np.float32) - np.where(usable, lo, 0.0)) / denominator * 255.0, 0.0, 255.0)
        result = np.nan_to_num(scaled, nan=0.0, posinf=0.0, neginf=0.0).astype(np.uint8)
        result[~channel_valid | ~usable] = 0
        return result
    lo, hi = value_range if value_range is not None else (float(np.min(valid_values)), float(np.max(valid_values)))
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        return np.zeros(a.shape, dtype=np.uint8)

    # Convert only finite, valid values; masked/NaN/Inf samples are explicitly zeroed.
    scaled = np.clip((a.astype(np.float32) - lo) / (hi - lo) * 255.0, 0.0, 255.0)
    result = np.nan_to_num(scaled, nan=0.0, posinf=0.0, neginf=0.0).astype(np.uint8)
    result[~channel_valid] = 0
    return result


def _palette_index_valid_mask(indexes: np.ndarray, palette_size: int) -> np.ndarray:
    """Return true only for finite integer indices represented by the palette."""
    values = np.asarray(indexes)
    if palette_size < 1:
        raise InferenceError("Raster color table is empty")
    try:
        finite = np.isfinite(values)
        integral = finite & (values == np.floor(values))
        return integral & (values >= 0) & (values < palette_size)
    except (TypeError, ValueError) as exc:
        raise InferenceError("Palette indices must be finite numeric values") from exc


def _to_multiband_float(
    arr: np.ndarray, valid_mask: np.ndarray | None,
    ranges: tuple[tuple[float, float], ...],
) -> np.ndarray:
    """Normalize declared raster input bands to finite HWC float32 [0,1]."""
    source = np.asarray(arr)
    if source.ndim != 3 or source.shape[0] != len(ranges):
        raise InferenceError("Raster input bands do not match the ONNX model's explicit profile.")
    values = np.moveaxis(source, 0, -1)
    bounds = np.asarray(ranges, dtype=np.float64)
    if (bounds.shape != (source.shape[0], 2) or not np.isfinite(bounds).all()
            or np.any(bounds[:, 1] <= bounds[:, 0])):
        raise InferenceError("ONNX band normalization ranges are invalid.")
    valid = np.isfinite(values)
    if valid_mask is not None:
        mask = np.asarray(valid_mask, dtype=bool)
        if mask.shape != source.shape:
            raise InferenceError("Multiband raster validity mask has a mismatched shape.")
        valid &= np.moveaxis(mask, 0, -1)
    # Work one band at a time in float64 to avoid float32 overflow and
    # avoid allocating a full multispectral float64 image.
    normalized = np.empty(values.shape, dtype=np.float32)
    for index, (low, high) in enumerate(bounds):
        band = np.where(valid[..., index], values[..., index], low).astype(np.float64, copy=False)
        np.clip(band, low, high, out=band)
        with np.errstate(over="ignore"):
            span = high - low
        if np.isfinite(span):
            # Subtract first to preserve closely spaced representable bounds.
            band = (band - low) / span
        else:
            # Only rescale when the finite endpoints have an overflowing span.
            scale = max(abs(low), abs(high))
            lo, hi = low / scale, high / scale
            band = (band / scale - lo) / (hi - lo)
        normalized[..., index] = np.clip(band, 0.0, 1.0)
    normalized[~valid] = 0.0
    return normalized


def raster_window_to_rgb(
    arr: np.ndarray,
    valid_mask: np.ndarray | None,
    value_range: tuple[float, float] | tuple[tuple[float, float], ...] | None,
    palette_values: tuple[tuple[int, int, int], ...] | None = None,
    *,
    channel_first: bool = True,
) -> np.ndarray:
    """Render one Rasterio window using the shared asset-wide display profile.

    Palette-indexed rasters are expanded through their GDAL color table; all other
    arrays use the same finite/masked percentile stretch as inference. The result
    is always H×W×3 uint8 and is suitable for previews, annotations and XYZ tiles.
    """
    values = np.asarray(arr)
    if palette_values is not None:
        if values.ndim == 3 and channel_first:
            indexes = values[0]
        elif values.ndim == 3 and not channel_first:
            indexes = values[:, :, 0]
        elif values.ndim == 2:
            indexes = values
        else:
            raise InferenceError(f"Unsupported palette raster shape: {values.shape}")
        palette = np.asarray(palette_values, dtype=np.uint8)
        if palette.ndim != 2 or palette.shape[1] != 3 or palette.shape[0] == 0:
            raise InferenceError("Raster color table must contain RGB entries")
        valid_indexes = _palette_index_valid_mask(indexes, len(palette))
        if valid_mask is not None:
            mask = np.asarray(valid_mask, dtype=bool)
            if mask.ndim == 3:
                mask = mask[0] if channel_first else mask[:, :, 0]
            if mask.shape != indexes.shape:
                raise InferenceError(f"Palette validity mask {mask.shape} does not match raster {indexes.shape}")
            valid_indexes &= mask
        rgb = np.zeros((*indexes.shape, 3), dtype=np.uint8)
        if np.any(valid_indexes):
            lookup = np.asarray(indexes[valid_indexes], dtype=np.int64)
            rgb[valid_indexes] = palette[lookup]
        return rgb
    return _to_rgb_uint8(values, valid_mask, value_range=value_range, channel_first=channel_first)


def _pad_tile(tile_rgb: np.ndarray, win: TileWindow) -> np.ndarray:
    if win.pad_right == 0 and win.pad_bottom == 0:
        return tile_rgb
    return np.pad(
        tile_rgb,
        ((0, win.pad_bottom), (0, win.pad_right), (0, 0)),
        mode="constant",
        constant_values=0,
    )


def _map_tile_detection_to_parent(det: OBBDetection, win: TileWindow) -> OBBDetection | None:
    """Map a complete OBB to parent pixels; reject any box outside real tile pixels.

    Do not clip detections at tile/image edges: that would turn a partial issue
    into a smaller, misleading annotation. Overlapping tiles provide another
    opportunity to detect the complete issue on a neighbouring tile.
    """
    points = np.asarray(det.polygon, dtype=float)
    if points.shape != (4, 2) or not np.isfinite(points).all():
        return None
    # The detector sees padded tiles, but only these coordinates are real source pixels.
    # Correct sub-pixel trigonometric jitter only where this tile touches the actual
    # outer orthomosaic perimeter. Internal tile seams remain strictly non-clipping.
    points = points.copy()
    outer_epsilon = 0.5
    if win.x_off == 0:
        left_jitter = (points[:, 0] < 0.0) & (points[:, 0] >= -outer_epsilon)
        points[left_jitter, 0] = 0.0
    if win.y_off == 0:
        top_jitter = (points[:, 1] < 0.0) & (points[:, 1] >= -outer_epsilon)
        points[top_jitter, 1] = 0.0
    if win.source_width is not None and win.x_off + win.width >= win.source_width:
        right_jitter = (points[:, 0] > float(win.width)) & (points[:, 0] <= float(win.width) + outer_epsilon)
        points[right_jitter, 0] = float(win.width)
    if win.source_height is not None and win.y_off + win.height >= win.source_height:
        bottom_jitter = (points[:, 1] > float(win.height)) & (points[:, 1] <= float(win.height) + outer_epsilon)
        points[bottom_jitter, 1] = float(win.height)
    if (
        np.any(points[:, 0] < 0.0) or np.any(points[:, 1] < 0.0)
        or np.any(points[:, 0] > float(win.width))
        or np.any(points[:, 1] > float(win.height))
    ):
        return None
    # Perimeter snapping can collapse very small boxes; never export invalid geometry.
    if _valid_polygon(points) is None:
        return None
    shifted = tuple((float(x) + win.x_off, float(y) + win.y_off) for x, y in points)
    # Preserve all detector provenance (frame IDs, consensus, view weights and
    # stitched identity) while changing only the tile-local polygon and source ID.
    # Reconstructing an OBBDetection here silently dropped these fields.
    return replace(det, polygon=shifted, source_id=det.source_id or win.tile_id)


def boost_multiview_confidence(base_confidence: float, frame_count: int) -> float:
    """Increase confidence smoothly when the same physical issue is verified across >= 2 images."""
    c = float(np.clip(float(base_confidence), 0.01, 0.999))
    n = max(1, int(frame_count))
    if n <= 1:
        return round(c, 4)
    gain = min(0.45, 0.12 * float(n - 1))
    return round(min(0.99, c + (1.0 - c) * gain), 4)


def apply_multiview_consensus(
    detections: list[OBBDetection],
    *,
    confidence_threshold: float,
    minimum_frames: int = 3,
    strict_verification: bool = False,
    boost_confidence: bool = False,
    covering_frames_fn: Callable[[OBBDetection], int] | None = None,
) -> tuple[list[OBBDetection], int]:
    """Verify multi-frame detections across overlapping survey images.

    - Legacy default (`strict_verification=False, boost_confidence=False`): keeps >= threshold
      detections unchanged and promotes sub-threshold detections seen in >= minimum_frames.
    - Active verification (`strict_verification=True, boost_confidence=True`): boosts confidence
      whenever an issue appears across >= 2 distinct frames, and requires at least
      `min(minimum_frames, covering_frames)` confirming frames so 1-frame glare/noise is suppressed.
    """
    kept: list[OBBDetection] = []
    promoted = 0
    min_req = max(1, int(minimum_frames))
    for detection in detections:
        frame_count = distinct_source_frame_count(detection)
        conf_val = float(detection.confidence)
        effective_req = min_req
        if covering_frames_fn is not None:
            try:
                cov = max(1, int(covering_frames_fn(detection)))
                effective_req = min(min_req, cov)
            except Exception:
                effective_req = min_req

        if strict_verification:
            if frame_count < effective_req:
                continue
            was_below = conf_val < float(confidence_threshold)
            new_conf = boost_multiview_confidence(conf_val, frame_count) if boost_confidence else conf_val
            if was_below:
                new_conf = max(new_conf, round(float(confidence_threshold), 4)) if boost_confidence else new_conf
                promoted += 1
            kept.append(
                replace(
                    detection,
                    confidence=new_conf,
                    consensus_frame_count=frame_count,
                    consensus_promoted=bool(was_below or detection.consensus_promoted),
                )
            )
        else:
            if conf_val >= float(confidence_threshold):
                new_conf = boost_multiview_confidence(conf_val, frame_count) if boost_confidence else conf_val
                kept.append(replace(detection, confidence=new_conf, consensus_frame_count=frame_count))
            elif frame_count >= min_req:
                new_conf = boost_multiview_confidence(conf_val, frame_count) if boost_confidence else conf_val
                kept.append(replace(detection, confidence=new_conf, consensus_frame_count=frame_count, consensus_promoted=True))
                promoted += 1
    return kept, promoted


def _verify_standalone_raw_multiview(
    results: list[AssetInferenceResult],
    *,
    conf_thresh: float,
    minimum_frames: int = 3,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
    max_workers: int = 6,
) -> tuple[list[AssetInferenceResult], dict[str, int]]:
    """Cross-check overlapping raw images in standalone image inference (Option 3).

    - Matches consecutive drone frames (i vs i+1..i+3) via fast downscaled SIFT homography.
    - When an issue is detected in 1 or 2 images, checks surrounding overlapping images at the
      projected pixel coordinates (promoting sub-threshold detections or thermal anomalies and
      marking them on the surrounding image).
    - Boosts confidence when seen across >= 2 images and filters isolated < minimum_frames noise
      whenever >= minimum_frames overlapping images cover that module location.
    """
    def _enforce_threshold_fallback(items: list[AssetInferenceResult]) -> list[AssetInferenceResult]:
        out: list[AssetInferenceResult] = []
        for r in items:
            if not r.detections:
                out.append(r)
                continue
            kept_d = tuple(
                d for d in r.detections
                if np.isfinite(float(d.confidence)) and float(d.confidence) >= conf_thresh
            )
            st = ("needs_review" if kept_d else "clean") if r.status in {"needs_review", "clean"} else r.status
            out.append(replace(r, detections=kept_d, status=st))
        return out

    n_imgs = len(results)
    stats = {"promoted_in_neighbors": 0, "boosted_count": 0, "suppressed_single_view": 0}
    if n_imgs < 2:
        return _enforce_threshold_fallback(results), stats
    try:
        import cv2
        from PIL import Image
    except Exception:
        return _enforce_threshold_fallback(results), stats

    active_indices = set()
    for idx, res in enumerate(results):
        if res.detections:
            for k in range(max(0, idx - 3), min(n_imgs, idx + 4)):
                active_indices.add(k)
    if len(active_indices) < 2:
        return _enforce_threshold_fallback(results), stats

    sorted_active = sorted(active_indices)
    mv_workers = max(1, min(int(max_workers or 6), len(sorted_active), os.cpu_count() or 4))
    if progress_cb is not None:
        progress_cb({
            "phase": "multiview_verification",
            "asset_current": 0,
            "asset_total": len(sorted_active),
            "message": f"Option 3 multi-view verification: extracting SIFT features across {len(sorted_active)} overlapping frame(s) ({mv_workers} threads)…",
        })

    def _extract_sift_one(idx_val: int) -> tuple[int, tuple[Any, Any, float, float, int, int] | None]:
        p = Path(results[idx_val].asset_path)
        if not p.is_file():
            return idx_val, None
        try:
            with Image.open(p) as im:
                orig_w, orig_h = im.size
                raw_arr = np.asarray(im)
            if raw_arr.ndim == 3:
                raw_gray = (
                    0.299 * raw_arr[:, :, 0].astype(np.float32)
                    + 0.587 * raw_arr[:, :, 1].astype(np.float32)
                    + 0.114 * raw_arr[:, :, 2].astype(np.float32)
                )
            else:
                raw_gray = raw_arr
            if raw_gray.dtype == np.uint8:
                gray_full = raw_gray
            elif raw_arr.ndim == 3 and raw_arr.dtype == np.uint8:
                gray_full = np.clip(raw_gray, 0.0, 255.0).astype(np.uint8)
            else:
                f_gray = raw_gray.astype(np.float32, copy=False)
                fin = f_gray[np.isfinite(f_gray) & (f_gray > 0)] if raw_gray.dtype == np.uint16 else f_gray[np.isfinite(f_gray)]
                if fin.size >= 16:
                    lo_g, hi_g = (float(v) for v in np.percentile(fin, (1.0, 99.0)))
                    if hi_g <= lo_g:
                        lo_g, hi_g = float(fin.min()), float(fin.max())
                    gray_full = np.clip((f_gray - lo_g) / max(hi_g - lo_g, 1e-6) * 255.0, 0.0, 255.0).astype(np.uint8)
                else:
                    gray_full = np.zeros((orig_h, orig_w), dtype=np.uint8)
            scale = min(1.0, 640.0 / max(1, orig_w, orig_h))
            if scale < 1.0:
                gray = cv2.resize(
                    gray_full,
                    (max(1, int(round(orig_w * scale))), max(1, int(round(orig_h * scale)))),
                    interpolation=cv2.INTER_AREA,
                )
            else:
                gray = gray_full
            local_sift = cv2.SIFT_create(nfeatures=500)
            kps, desc = (
                local_sift.detectAndDescriptor(gray, None)
                if hasattr(local_sift, "detectAndDescriptor")
                else local_sift.detectAndCompute(gray, None)
            )
            if desc is not None and len(kps) >= 12:
                sx = float(orig_w) / float(gray.shape[1])
                sy = float(orig_h) / float(gray.shape[0])
                pts = np.float32([kp.pt for kp in kps])
                return idx_val, (pts, desc, sx, sy, orig_w, orig_h)
        except Exception:
            return idx_val, None
        return idx_val, None

    feats: dict[int, tuple[Any, Any, float, float, int, int]] = {}
    if mv_workers <= 1 or len(sorted_active) <= 2:
        for idx_val in sorted_active:
            if cancel_check is not None:
                cancel_check()
            k_i, f_val = _extract_sift_one(idx_val)
            if f_val is not None:
                feats[k_i] = f_val
    else:
        with ThreadPoolExecutor(max_workers=mv_workers, thread_name_prefix="opt3-mv-sift") as sift_pool:
            for k_i, f_val in sift_pool.map(_extract_sift_one, sorted_active):
                if cancel_check is not None:
                    cancel_check()
                if f_val is not None:
                    feats[k_i] = f_val

    pair_jobs: list[tuple[int, int]] = [
        (i, j)
        for i in sorted(feats)
        for j in range(i + 1, min(n_imgs, i + 4))
        if j in feats
    ]

    def _match_pair(pair_ij: tuple[int, int]) -> tuple[int, int, np.ndarray, np.ndarray] | None:
        i, j = pair_ij
        pts_i, desc_i, sxi, syi, wi, hi = feats[i]
        pts_j, desc_j, sxj, syj, _wj, _hj = feats[j]
        try:
            local_bf = cv2.BFMatcher(cv2.NORM_L2)
            knn = local_bf.knnMatch(desc_i, desc_j, k=2)
            good = [m for m_pair in knn if len(m_pair) == 2 for m, n in [m_pair] if m.distance < 0.76 * n.distance]
            if len(good) < 12:
                return None
            src_pts = np.float32([[pts_i[m.queryIdx][0] * sxi, pts_i[m.queryIdx][1] * syi] for m in good])
            dst_pts = np.float32([[pts_j[m.trainIdx][0] * sxj, pts_j[m.trainIdx][1] * syj] for m in good])
            H_ij, mask = cv2.findHomography(src_pts, dst_pts, cv2.RANSAC, 12.0)
            if H_ij is None or mask is None or int(mask.sum()) < 10 or not np.isfinite(H_ij).all():
                return None
            det_hij = float(np.linalg.det(H_ij))
            if not math.isfinite(det_hij) or det_hij <= 1e-10:
                return None
            corners_i = np.float32([[[0.0, 0.0]], [[float(max(1, wi - 1)), 0.0]], [[float(max(1, wi - 1)), float(max(1, hi - 1))]], [[0.0, float(max(1, hi - 1))]]])
            proj_j = cv2.perspectiveTransform(corners_i, H_ij).reshape(4, 2)
            if not np.isfinite(proj_j).all() or not cv2.isContourConvex(proj_j.astype(np.float32)):
                return None
            H_ji = np.linalg.inv(H_ij)
            if not np.isfinite(H_ji).all():
                return None
            return (i, j, H_ij, H_ji)
        except Exception:
            return None

    homographies: dict[tuple[int, int], np.ndarray] = {}
    if pair_jobs:
        if mv_workers <= 1 or len(pair_jobs) <= 3:
            matched_pairs = [_match_pair(p_ij) for p_ij in pair_jobs]
        else:
            with ThreadPoolExecutor(max_workers=mv_workers, thread_name_prefix="opt3-mv-match") as match_pool:
                matched_pairs = list(match_pool.map(_match_pair, pair_jobs))
        for mp in matched_pairs:
            if mp is not None:
                i, j, H_ij, H_ji = mp
                homographies[(i, j)] = H_ij
                homographies[(j, i)] = H_ji
    if progress_cb is not None:
        progress_cb({
            "phase": "multiview_verification",
            "asset_current": len(sorted_active),
            "asset_total": len(sorted_active),
            "message": f"Option 3 multi-view verification: matched {len(homographies) // 2} overlapping frame pair(s); reconciling consensus…",
        })

    if not homographies:
        # No overlap homographies found (e.g., non-overlapping handheld photos): keep standard >= conf_thresh
        # while preserving decode_error / inference_error statuses on failed frames.
        return _enforce_threshold_fallback(results), stats

    # Mutable per-frame detection lists
    dets_by_frame: list[list[OBBDetection]] = [list(res.detections) for res in results]
    injected_by_frame: list[list[OBBDetection]] = [[] for _ in results]

    def _boxes_match(poly_a, poly_b) -> bool:
        pa = np.asarray(poly_a, dtype=float).reshape(-1, 2)
        pb = np.asarray(poly_b, dtype=float).reshape(-1, 2)
        ca, cb = pa.mean(axis=0), pb.mean(axis=0)
        diag = max(12.0, float(np.linalg.norm(pa.max(axis=0) - pa.min(axis=0))))
        if float(np.linalg.norm(ca - cb)) <= 0.65 * diag:
            return True
        ga, gb = _valid_polygon(pa), _valid_polygon(pb)
        if ga is not None and gb is not None:
            inter = float(ga.intersection(gb).area)
            union = float(ga.area + gb.area - inter)
            return (inter / max(union, 1e-6)) >= 0.12
        return False

    updated_dets_by_frame: list[list[OBBDetection]] = [[] for _ in results]
    for i in range(n_imgs):
        neighbors = [j for j in range(max(0, i - 3), min(n_imgs, i + 4)) if j != i and (i, j) in homographies]
        for det in dets_by_frame[i]:
            pts = np.asarray(det.polygon, dtype=np.float32).reshape(1, -1, 2)
            confirming_frames = {det.source_frame_id or f"frame-{i}"}
            covering_count = 1
            missing_covering_neighbors: list[tuple[int, tuple[tuple[float, float], ...]]] = []

            for j in neighbors:
                H_ij = homographies[(i, j)]
                _, _, _, _, wj, hj = feats[j]
                try:
                    warped = cv2.perspectiveTransform(pts, H_ij).reshape(-1, 2)
                except Exception:
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/inference.py:1846", exc_info=True)
                    continue
                if not np.isfinite(warped).all():
                    continue
                cx_w, cy_w = float(warped[:, 0].mean()), float(warped[:, 1].mean())
                if not (4.0 <= cx_w <= (wj - 4.0) and 4.0 <= cy_w <= (hj - 4.0)):
                    continue
                if np.any(warped[:, 0] < 0) or np.any(warped[:, 0] > wj) or np.any(warped[:, 1] < 0) or np.any(warped[:, 1] > hj):
                    continue
                covering_count += 1
                matched_in_j = None
                for cand in dets_by_frame[j]:
                    if cand.class_index == det.class_index and _boxes_match(warped, cand.polygon):
                        matched_in_j = cand
                        break
                if matched_in_j is not None:
                    confirming_frames.add(matched_in_j.source_frame_id or f"frame-{j}")
                else:
                    missing_covering_neighbors.append((j, tuple((round(float(x), 2), round(float(y), 2)) for x, y in warped)))

            # If strongly detected here and seen in >= 2 frames (or thermally hot), mark on missing surrounding frame too
            frame_cnt = len(confirming_frames)
            req = min(int(minimum_frames), max(1, covering_count))
            if float(det.confidence) >= conf_thresh and frame_cnt >= max(2, req - 1) and missing_covering_neighbors:
                if (det.delta_t_c is not None and float(det.delta_t_c) >= 4.0) or float(det.confidence) >= (conf_thresh + 0.18):
                    for j_idx, w_poly in missing_covering_neighbors:
                        if not any(c.class_index == det.class_index and _boxes_match(w_poly, c.polygon) for c in (dets_by_frame[j_idx] + injected_by_frame[j_idx])):
                            j_asset = Path(results[j_idx].asset_path)
                            j_key = hashlib.sha256(str(j_asset.resolve()).casefold().encode("utf-8")).hexdigest()[:16]
                            injected_by_frame[j_idx].append(
                                replace(
                                    det,
                                    polygon=w_poly,
                                    confidence=round(max(conf_thresh, float(det.confidence) * 0.92), 4),
                                    source_id=f"raw:{j_asset.name}",
                                    source_frame_id=j_key,
                                    source_detection_id=f"{j_key}-mv{len(injected_by_frame[j_idx]) + 1:04d}",
                                    consensus_promoted=True,
                                    consensus_frame_count=frame_cnt + 1,
                                )
                            )
                            confirming_frames.add(j_key)
                            stats["promoted_in_neighbors"] += 1
                    frame_cnt = len(confirming_frames)

            if frame_cnt < req:
                if float(det.confidence) >= conf_thresh:
                    stats["suppressed_single_view"] += 1
                continue
            new_conf = boost_multiview_confidence(float(det.confidence), frame_cnt)
            if frame_cnt >= 2 and new_conf > float(det.confidence):
                stats["boosted_count"] += 1
            if new_conf < conf_thresh and frame_cnt >= req:
                new_conf = round(conf_thresh, 4)
            updated_dets_by_frame[i].append(
                replace(
                    det,
                    confidence=new_conf,
                    consensus_frame_count=frame_cnt,
                    consensus_promoted=bool(float(det.confidence) < conf_thresh or det.consensus_promoted),
                )
            )

    final_results: list[AssetInferenceResult] = []
    for i, res in enumerate(results):
        combined = tuple(updated_dets_by_frame[i] + injected_by_frame[i])
        if injected_by_frame[i]:
            try:
                from .radiometry import measure_raw_frame_temperatures
                tm_list = measure_raw_frame_temperatures(res.asset_path, combined)
                if len(tm_list) == len(combined):
                    combined = tuple(replace(d, **tm) if tm else d for d, tm in zip(combined, tm_list))
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 1510", exc_info=True)
        final_results.append(
            replace(
                res,
                detections=combined,
                status="needs_review" if combined else "clean",
            )
        )
    return final_results, stats


def _is_color_rgb_uint8(arr: np.ndarray) -> bool:
    """Return True when arr is a uint8 HxWx3+ image whose R/G/B channels are not already grayscale (fast strided pre-check)."""
    if not isinstance(arr, np.ndarray) or arr.dtype != np.uint8 or arr.ndim != 3 or arr.shape[2] < 3:
        return False
    h, w = arr.shape[0], arr.shape[1]
    if h >= 32 and w >= 32:
        sample = arr[::32, ::32, :3]
        if not (np.array_equal(sample[:, :, 0], sample[:, :, 1]) and np.array_equal(sample[:, :, 1], sample[:, :, 2])):
            return True
    return not (np.array_equal(arr[:, :, 0], arr[:, :, 1]) and np.array_equal(arr[:, :, 1], arr[:, :, 2]))


def _convert_rgb_to_grayscale_3ch(rgb: np.ndarray) -> np.ndarray:
    """Convert an HxWx3 uint8 RGB/palette image to 3-channel luminance grayscale [Y, Y, Y] for grayscale-trained OBB models."""
    if not isinstance(rgb, np.ndarray) or rgb.dtype != np.uint8:
        return rgb
    if rgb.ndim == 2:
        return np.stack([rgb, rgb, rgb], axis=-1)
    if rgb.ndim == 3 and rgb.shape[2] == 1:
        g = rgb[:, :, 0]
        return np.stack([g, g, g], axis=-1)
    if rgb.ndim != 3 or rgb.shape[2] < 3:
        return rgb
    if not _is_color_rgb_uint8(rgb):
        return rgb[:, :, :3]
    luma = np.clip(
        np.round(
            0.299 * rgb[:, :, 0].astype(np.float32)
            + 0.587 * rgb[:, :, 1].astype(np.float32)
            + 0.114 * rgb[:, :, 2].astype(np.float32)
        ),
        0,
        255,
    ).astype(np.uint8)
    return np.stack([luma, luma, luma], axis=-1)


class InferencePipeline:
    """Deterministic three-mode inference pipeline."""

    def __init__(
        self,
        detector_fn: DetectorFn,
        config: InferenceConfig | None = None,
        progress_callback: ProgressFn | None = None,
        batch_detector_fn: Callable[[list[np.ndarray]], list[list[OBBDetection]]] | None = None,
        cancel_check: Callable[[], bool] | None = None,
        raw_batch_detector_fn: Callable[[list[np.ndarray], float], list[list[OBBDetection]]] | None = None,
        multiband_profile: tuple[tuple[int, ...], tuple[tuple[float, float], ...]] | None = None,
    ):
        self.detector_fn = detector_fn
        self.batch_detector_fn = batch_detector_fn
        self.raw_batch_detector_fn = raw_batch_detector_fn
        self.config = config or InferenceConfig()
        self.progress_callback = progress_callback
        self.cancel_check = cancel_check
        self._adaptive_raw_batch_size = self.config.raw_batch_size
        self._adaptive_tile_batch_size = self.config.tile_batch_size
        self._paletted_hits_seen = 0
        self.multiband_profile = multiband_profile
        # HR-66-PERSISTENT-POST-POOL: Benchmark-tuned persistent bounded pool reused across all batches
        # (2 workers avoids OpenCV thread oversubscription; override with SOLARPV_POSTPROCESS_WORKERS).
        env_pw = str(os.environ.get("SOLARPV_POSTPROCESS_WORKERS", "") or "").strip()
        try:
            configured_pw = int(env_pw) if env_pw else 2
        except ValueError:
            configured_pw = 2
        self._postprocess_worker_count = max(1, min(4, configured_pw, os.cpu_count() or 2))
        self._postprocess_pool: Any = None
        self._postprocess_pool_lock = threading.Lock()

    def effective_forward_conf_floor(self) -> float:
        """CBF-03: Lower detector forward conf to min(global_conf, min(per_class_thresholds)) clamped >= 0.10."""
        base = float(self.config.conf_thresh)
        per_cls = self.config.class_conf_thresholds
        if not isinstance(per_cls, dict) or not per_cls:
            return base
        vals = [
            float(v) for v in per_cls.values()
            if isinstance(v, (int, float)) and np.isfinite(float(v)) and 0.01 <= float(v) <= 0.99
        ]
        return max(0.10, min(base, min(vals))) if vals else base

    def _effective_conf_thresh_for_class(self, class_index: int) -> float:
        """Section 15.2: Return validation-calibrated per-class threshold when available, else global conf_thresh."""
        per_cls = self.config.class_conf_thresholds
        if isinstance(per_cls, dict):
            val = per_cls.get(int(class_index))
            if val is not None and math.isfinite(float(val)):
                return max(0.05, min(0.95, float(val)))
        return float(self.config.conf_thresh)

    def _get_postprocess_pool(self):
        with self._postprocess_pool_lock:
            if self._postprocess_pool is None:
                from concurrent.futures import ThreadPoolExecutor
                self._postprocess_pool = ThreadPoolExecutor(
                    max_workers=self._postprocess_worker_count,
                    thread_name_prefix="heliorise-post-worker",
                )
            return self._postprocess_pool

    def close(self) -> None:
        """Shut down the persistent bounded post-processing worker pool cleanly."""
        with self._postprocess_pool_lock:
            pool = self._postprocess_pool
            self._postprocess_pool = None
        if pool is not None:
            try:
                pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                logging.getLogger(__name__).debug("Post-process pool shutdown warning", exc_info=True)

    def _check_cancelled(self) -> None:
        if self.cancel_check is not None and self.cancel_check():
            raise InferenceCancelled("Inference cancellation requested; stopped at a safe processing boundary.")

    def _progress(self, **values: Any) -> None:
        self._check_cancelled()
        if self.progress_callback is not None:
            try:
                self.progress_callback(values)
            except Exception:
                # UI/progress reporting must never interrupt image inference, but
                # the lost update must remain visible in the application log.
                logging.warning("Inference progress callback failed; continuing image processing.", exc_info=True)

    def _run_grayscale_fallback_for_batch(
        self,
        images: list[np.ndarray],
        results: list[tuple[list[OBBDetection] | None, str | None]],
        *,
        raw_floor: float | None = None,
    ) -> list[tuple[list[OBBDetection] | None, str | None]]:
        """HR-89-GRAYSCALE-VALIDATION-AND-FALLBACK-PARITY:
        When paletted/color detection returns 0 detections on a color image (and force_grayscale is OFF),
        automatically run a batched 3-channel luminance grayscale fallback pass so grayscale-trained
        detectors still fire reliably even when paletted detection fails to trigger.
        """
        if (
            not self.config.grayscale_fallback
            or self.config.force_grayscale
            or self.multiband_profile is not None
            or self._paletted_hits_seen > 0
            or not images
            or len(images) != len(results)
        ):
            return results
        # HR-97: Scan for any paletted detection BEFORE allocating/converting grayscale arrays so hit batches cost 0 allocations.
        for img_i, (dets_i, err_i) in zip(images, results):
            if err_i is None and dets_i and len(dets_i) > 0 and _is_color_rgb_uint8(img_i):
                self._paletted_hits_seen += len(dets_i)
        if self._paletted_hits_seen > 0:
            return results
        cand_indices: list[int] = []
        gray_imgs: list[np.ndarray] = []
        for idx_i, (img_i, (dets_i, err_i)) in enumerate(zip(images, results)):
            if err_i is None and dets_i is not None and len(dets_i) == 0 and _is_color_rgb_uint8(img_i):
                cand_indices.append(idx_i)
                gray_imgs.append(_convert_rgb_to_grayscale_3ch(img_i))
        if not cand_indices:
            return results
        self._check_cancelled()
        fb_preds: list[list[OBBDetection]] = []
        try:
            if (
                raw_floor is not None
                and self.raw_batch_detector_fn is not None
                and raw_floor < self.config.conf_thresh
            ):
                raw_fb = self.raw_batch_detector_fn(gray_imgs, raw_floor)
                if isinstance(raw_fb, list) and len(raw_fb) == len(gray_imgs):
                    fb_preds = [
                        split_or_trim_multi_module_boxes(list(p), g_img) if p else []
                        for p, g_img in zip(raw_fb, gray_imgs)
                    ]
            elif self.batch_detector_fn is not None and len(gray_imgs) > 1:
                raw_fb = self.batch_detector_fn(gray_imgs)
                if isinstance(raw_fb, list) and len(raw_fb) == len(gray_imgs):
                    fb_preds = [
                        split_or_trim_multi_module_boxes(list(p), g_img) if p else []
                        for p, g_img in zip(raw_fb, gray_imgs)
                    ]
            else:
                for g_img in gray_imgs:
                    self._check_cancelled()
                    p_single = self.detector_fn(g_img)
                    fb_preds.append(split_or_trim_multi_module_boxes(list(p_single), g_img) if p_single else [])
        except InferenceCancelled:
            raise
        except Exception as fb_exc:
            if self._is_fatal_provider_error(fb_exc):
                raise InferenceError(f"Inference provider/session failed during grayscale fallback: {fb_exc}") from fb_exc
            logging.getLogger(__name__).debug("Grayscale fallback pass skipped on error: %s", fb_exc, exc_info=True)
            return results
        if len(fb_preds) != len(cand_indices):
            return results
        updated = list(results)
        recovered_tiles = 0
        for target_i, recovered in zip(cand_indices, fb_preds):
            if recovered:
                updated[target_i] = (list(recovered), None)
                recovered_tiles += 1
        if recovered_tiles > 0:
            logging.getLogger(__name__).info(
                "HR-89-GRAYSCALE-FALLBACK: Recovered detections on %d/%d empty paletted tile/frame(s) via luminance grayscale fallback.",
                recovered_tiles,
                len(cand_indices),
            )
        return updated

    def _predict_tile_batch(self, images: list[np.ndarray]) -> list[tuple[list[OBBDetection] | None, str | None]]:
        """Predict a bounded tile batch; split on CUDA OOM and isolate tile failures."""
        self._check_cancelled()
        if not images:
            return []
        if self.batch_detector_fn is None or len(images) == 1:
            results: list[tuple[list[OBBDetection] | None, str | None]] = []
            for image in images:
                self._check_cancelled()
                try:
                    results.append((split_or_trim_multi_module_boxes(self.detector_fn(image), image), None))
                except InferenceCancelled:
                    raise
                except Exception as exc:
                    if self._is_fatal_provider_error(exc):
                        raise InferenceError(f"Inference provider/session failed: {exc}") from exc
                    results.append((None, str(exc)))
            return self._run_grayscale_fallback_for_batch(images, results)
        try:
            raw_preds = self.batch_detector_fn(images)
            if not isinstance(raw_preds, list) or len(raw_preds) != len(images):
                raise InferenceError("Batched detector returned an unexpected number of tile results.")
            # HR-66-PERSISTENT-POST-POOL: Reuse the persistent bounded worker pool for box splitting (zero per-batch pool churn).
            if any(bool(p) for p in raw_preds) and len(images) >= 2 and self._postprocess_worker_count > 1:
                _pp = self._get_postprocess_pool()
                batch_results = list(_pp.map(lambda pair: split_or_trim_multi_module_boxes(pair[0], pair[1]) if pair[0] else [], zip(raw_preds, images)))
            else:
                batch_results = [split_or_trim_multi_module_boxes(preds, img) if preds else [] for preds, img in zip(raw_preds, images)]
            return self._run_grayscale_fallback_for_batch(images, [(list(detections), None) for detections in batch_results])
        except InferenceCancelled:
            raise
        except Exception as exc:
            if self._is_memory_error(exc) and len(images) > 1:
                self._release_cuda_cache()
                midpoint = max(1, len(images) // 2)
                self._adaptive_tile_batch_size = min(self._adaptive_tile_batch_size, midpoint)
                return self._predict_tile_batch(images[:midpoint]) + self._predict_tile_batch(images[midpoint:])
            if self._is_fatal_provider_error(exc):
                raise InferenceError(f"Batched inference provider/session failed; refusing repeated per-tile retries: {exc}") from exc
            # Preserve the root batch error and check cancellation before every fallback call.
            import logging
            logging.warning("Tile batch inference failed; retrying individually: %s", exc, exc_info=True)
            results = []
            consecutive_failures = 0
            for image in images:
                self._check_cancelled()
                try:
                    results.append((split_or_trim_multi_module_boxes(self.detector_fn(image), image), None))
                    consecutive_failures = 0
                except InferenceCancelled:
                    raise
                except Exception as single_exc:
                    results.append((None, str(single_exc)))
                    consecutive_failures += 1
                    if self._is_fatal_provider_error(single_exc) or consecutive_failures >= 3:
                        remaining = len(images) - len(results)
                        results.extend([(None, f"Aborted after repeated tile inference failures: {single_exc}")] * remaining)
                        break
            return results

    def run_asset(self, path: str | Path, *, coordinate_space: str, inspection=None) -> AssetInferenceResult:
        """Run orthomosaic inference on overlapping tiles, never on the full mosaic."""
        asset = Path(path)
        try:
            info = inspection or inspect_asset(asset, calculate_hash=False)
        except (IngestError, OSError) as exc:
            return AssetInferenceResult(
                asset_path=str(asset), coordinate_space=coordinate_space, status="decode_error",
                detections=(), tile_count=0, error=str(exc), sha256=None,
            )

        digest = info.sha256 or None
        windows = make_tile_windows(
            info.width, info.height, overlap_fraction=self.config.overlap_fraction,
            tile_width=self.config.tile_width, tile_height=self.config.tile_height,
        )
        all_dets: list[OBBDetection] = []
        tile_errors: list[str] = []
        processed_tile_count = 0
        skipped_nodata_tile_count = 0
        tile_offset = 0
        self._adaptive_tile_batch_size = self.config.tile_batch_size
        self._progress(
            phase="tiling", asset_path=str(asset), tile_current=0, tile_total=len(windows),
            message=f"Created {len(windows)} overlapping {self.config.tile_width}×{self.config.tile_height} tiles.",
        )
        try:
            import queue
            import threading

            # A bounded reader pool decompresses independent windows concurrently.
            # Each task owns a Rasterio/Pillow reader context; no dataset handle is
            # shared across threads. A four-batch queue overlaps decoding with GPU work.
            from concurrent.futures import ThreadPoolExecutor
            # Bound prepared image buffers independently of model/GDAL memory.
            channels = 3 if self.multiband_profile is None else len(self.multiband_profile[0])
            bytes_per_channel = 1 if self.multiband_profile is None else 4
            tile_bytes = self.config.tile_width * self.config.tile_height * channels * bytes_per_channel
            buffer_budget = 1024 * 1024 * 1024
            # Reserve one batch for the consumer and one for the producer.
            memory_batch_limit = max(1, buffer_budget // max(1, 3 * tile_bytes))
            effective_batch_size = min(self.config.tile_batch_size, memory_batch_limit)
            queue_limit = max(1, min(self.config.tile_prefetch_batches,
                                     buffer_budget // max(1, effective_batch_size * tile_bytes) - 2))
            batch_queue: queue.Queue = queue.Queue(maxsize=queue_limit)
            producer_stop = threading.Event()
            producer_done = object()

            def publish(item) -> bool:
                while not producer_stop.is_set():
                    try:
                        batch_queue.put(item, timeout=0.2)
                        return True
                    except queue.Full:
                        logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/inference.py:2233", exc_info=True)
                        continue
                return False

            reader_local = threading.local()
            def read_partition(chunk):
                if preloaded_ram_rgb is None and not hasattr(reader_local, "reader"):
                    context = (_open_asset_window_reader(asset, info) if self.multiband_profile is None
                               else _open_asset_window_reader(asset, info, model_profile=self.multiband_profile))
                    reader_local.reader = context.__enter__()
                    reader_local.context = context
                return _read_tile_chunk(chunk)

            def close_reader():
                context = getattr(reader_local, "context", None)
                if context is not None:
                    context.__exit__(None, None, None)

            from .thermal_contrast import apply_thermal_contrast_normalization, resolve_contrast_method

            effective_contrast_method = resolve_contrast_method(
                self.config.thermal_contrast_method,
                legacy_enabled=self.config.thermal_contrast_normalization,
            )
            normalized_orthomosaic_rgb = None
            normalized_orthomosaic_valid = None
            preloaded_ram_rgb = None
            preloaded_ram_valid = None
            loader_mode_used = "windowed"
            if bool(self.config.hybrid_in_memory_loader) and self.multiband_profile is None and info.kind == "raster":
                ram_loaded = _try_preload_orthomosaic_in_memory(
                    asset,
                    info,
                    max_ram_mb=int(self.config.hybrid_max_ram_mb or 2048),
                )
                if ram_loaded is not None:
                    preloaded_ram_rgb, preloaded_ram_valid, loader_mode_used = ram_loaded
                    self._progress(
                        phase="tiling",
                        asset_path=str(asset),
                        tile_current=0,
                        tile_total=len(windows),
                        loader_mode=loader_mode_used,
                        message=(
                            f"Hybrid RAM loader active ({asset.name}: {info.width}×{info.height} preloaded once into RAM; "
                            f"slicing {len(windows)} tiles without windowed GDAL re-reads)."
                        ),
                    )

            if (
                preloaded_ram_rgb is None
                and effective_contrast_method != "none"
                and self.config.thermal_contrast_tables_only
                and self.multiband_profile is None
                and info.kind == "raster"
                and (info.width * info.height) <= 16_000_000
            ):
                with _open_asset_window_reader(asset, info) as (full_read_window, full_value_range):
                    full_raw, full_valid = full_read_window(0, 0, info.width, info.height)
                    full_rgb = _to_rgb_uint8(full_raw, full_valid, value_range=full_value_range, channel_first=True)
                    del full_raw
                    normalized_orthomosaic_rgb = apply_thermal_contrast_normalization(
                        full_rgb,
                        full_valid,
                        method=effective_contrast_method,
                        tables_only=self.config.thermal_contrast_tables_only,
                    )
                    if full_valid is not None:
                        v = np.asarray(full_valid, dtype=bool)
                        normalized_orthomosaic_valid = np.any(v, axis=0) if v.ndim == 3 else v
                    del full_valid, full_rgb

            def _read_tile_chunk(chunk: list[TileWindow]):
                """Slice from preloaded NumPy RAM buffer (when active) or read via thread-local Rasterio handle."""
                prepared: list[tuple[TileWindow, np.ndarray | None, str | None, bool]] = []
                read_window, value_range = getattr(reader_local, "reader", (None, None))
                for win in chunk:
                    if producer_stop.is_set():
                        break
                    try:
                        if preloaded_ram_rgb is not None and preloaded_ram_valid is not None:
                            v_slice = preloaded_ram_valid[win.y_off:win.y_off + win.height, win.x_off:win.x_off + win.width]
                            valid_fraction = float(v_slice.mean()) if v_slice.size else 0.0
                            if valid_fraction == 0.0 or valid_fraction < self.config.nodata_skip_fraction:
                                prepared.append((win, None, None, True))
                                continue
                            tile_data = preloaded_ram_rgb[
                                win.y_off:win.y_off + win.height,
                                win.x_off:win.x_off + win.width,
                            ]
                            if effective_contrast_method != "none":
                                tile_data = apply_thermal_contrast_normalization(
                                    tile_data,
                                    v_slice,
                                    method=effective_contrast_method,
                                    tables_only=self.config.thermal_contrast_tables_only,
                                )
                        elif normalized_orthomosaic_rgb is not None:
                            if normalized_orthomosaic_valid is not None:
                                v_slice = normalized_orthomosaic_valid[win.y_off:win.y_off + win.height, win.x_off:win.x_off + win.width]
                                valid_fraction = float(v_slice.mean()) if v_slice.size else 0.0
                                if valid_fraction == 0.0 or valid_fraction < self.config.nodata_skip_fraction:
                                    prepared.append((win, None, None, True))
                                    continue
                            tile_data = normalized_orthomosaic_rgb[
                                win.y_off:win.y_off + win.height,
                                win.x_off:win.x_off + win.width,
                            ].copy()
                        else:
                            if read_window is None:
                                raise RuntimeError("Window reader unavailable for tiled orthomosaic inference.")
                            raw_win, valid_mask = read_window(win.x_off, win.y_off, win.width, win.height)
                            if valid_mask is not None:
                                valid = np.asarray(valid_mask, dtype=bool)
                                # A pixel is usable if at least one selected display band is valid.
                                pixel_valid = np.any(valid, axis=0) if valid.ndim == 3 else valid
                                valid_fraction = float(pixel_valid.mean()) if pixel_valid.size else 0.0
                                if valid_fraction == 0.0 or valid_fraction < self.config.nodata_skip_fraction:
                                    prepared.append((win, None, None, True))
                                    continue
                            tile_data = (
                                _to_rgb_uint8(raw_win, valid_mask, value_range=value_range,
                                              channel_first=(info.kind == "raster"))
                                if self.multiband_profile is None else
                                _to_multiband_float(raw_win, valid_mask, self.multiband_profile[1])
                            )
                            # Only the raster validity mask identifies NoData.
                            if effective_contrast_method != "none" and self.multiband_profile is None:
                                tile_data = apply_thermal_contrast_normalization(
                                    tile_data,
                                    valid_mask,
                                    method=effective_contrast_method,
                                    tables_only=self.config.thermal_contrast_tables_only,
                                )
                        if self.config.force_grayscale and self.multiband_profile is None and isinstance(tile_data, np.ndarray):
                            tile_data = _convert_rgb_to_grayscale_3ch(tile_data)
                        tile_rgb = _pad_tile(tile_data, win)
                        prepared.append((win, tile_rgb, None, False))
                    except Exception as read_exc:
                        prepared.append((win, None, f"{win.tile_id}: tile read/preparation failed: {read_exc}", False))
                        logging.warning("Could not prepare orthomosaic tile %s", win.tile_id, exc_info=True)
                return prepared

            def produce_tile_batches() -> None:
                nonlocal skipped_nodata_tile_count
                try:
                    offset = 0
                    reader_count = min(int(self.config.tile_reader_workers), 4)
                    # Keep one executor per handle so cleanup runs on the same
                    # GDAL thread. ExitStack submits cleanup before each shutdown.
                    with ExitStack() as stack:
                        readers = []
                        for index in range(reader_count):
                            executor = stack.enter_context(ThreadPoolExecutor(
                                max_workers=1, thread_name_prefix=f"solar-tile-reader-{index}",
                            ))
                            readers.append(executor)
                            stack.callback(lambda pool=executor: pool.submit(close_reader).result())
                        while offset < len(windows) and not producer_stop.is_set():
                            batch_size = max(1, min(effective_batch_size, self._adaptive_tile_batch_size))
                            batch_windows = windows[offset:offset + batch_size]
                            # Keep each worker on a deterministic subset and retain order
                            # when the chunk results are merged for inference.
                            chunks = [batch_windows[index::reader_count] for index in range(reader_count)]
                            chunks = [chunk for chunk in chunks if chunk]
                            pending = [pool.submit(read_partition, chunk) for pool, chunk in zip(readers, chunks)]
                            chunk_results = [future.result() for future in pending]
                            by_tile: dict[str, tuple[TileWindow, np.ndarray | None, str | None, bool]] = {}
                            for chunk_result in chunk_results:
                                for result in chunk_result:
                                    by_tile[result[0].tile_id] = result
                            batch_images: list[np.ndarray] = []
                            valid_windows: list[TileWindow] = []
                            batch_errors: list[str] = []
                            for win in batch_windows:
                                result = by_tile.get(win.tile_id)
                                if result is None:
                                    continue
                                _, tile_rgb, error_message, skipped = result
                                if skipped:
                                    skipped_nodata_tile_count += 1
                                elif error_message:
                                    batch_errors.append(error_message)
                                elif tile_rgb is not None:
                                    batch_images.append(tile_rgb)
                                    valid_windows.append(win)
                            if producer_stop.is_set():
                                break
                            if not publish((offset, batch_windows, batch_images, valid_windows, batch_errors)):
                                break
                            offset += len(batch_windows)
                except BaseException as producer_exc:
                    logging.exception("Orthomosaic tile producer failed for %s", asset)
                    publish(("producer_error", producer_exc))
                finally:
                    publish(producer_done)
            producer = threading.Thread(
                target=produce_tile_batches, daemon=True,
                name=f"ortho-tile-prefetch-{asset.stem[:24]}",
            )
            producer.start()
            pending_batch_tiles = 0
            try:
                while True:
                    self._check_cancelled()
                    try:
                        item = batch_queue.get(timeout=0.2)
                    except queue.Empty:
                        if not producer.is_alive() and batch_queue.empty():
                            break
                        continue
                    if item is producer_done:
                        break
                    if isinstance(item, tuple) and item and item[0] == "producer_error":
                        producer_error = item[1]
                        # Cooperative cancellation is a control-flow signal, not
                        # a failed tile. Preserve BaseException subclasses so the
                        # job/worker layer can mark the run cancelled accurately.
                        if isinstance(producer_error, BaseException) and not isinstance(producer_error, Exception):
                            raise producer_error
                        raise InferenceError(f"Tile reader failed: {producer_error}") from producer_error

                    batch_start, batch_windows, batch_images, valid_windows, batch_errors = item
                    tile_errors.extend(batch_errors)
                    tile_offset = batch_start + len(batch_windows)
                    pending_batch_tiles = len(valid_windows)
                    if batch_images:
                        self._progress(
                            phase="detecting_tiles", asset_path=str(asset),
                            tile_current=batch_start, tile_total=len(windows), batch_size=len(batch_images),
                            message=(f"Running YOLO26-OBB on tile batch: {batch_start + 1}–"
                                     f"{batch_start + len(batch_windows)} of {len(windows)}."),
                        )
                        predictions = self._predict_tile_batch(batch_images)
                        fwd_floor = self.effective_forward_conf_floor()
                        eff_ortho_floor = (
                            min(fwd_floor, self.config.pass2_conf_floor)
                            if self.config.hybrid_missed_defect_pipeline
                            else fwd_floor
                        )
                        try:
                            _spot_mt = normalize_module_type(self.config.module_type, allow_mixed=True)
                        except Exception:
                            _spot_mt = "other"
                        _spot_cls_idx = 21 if _spot_mt == "thin_film" else 1

                        def _postprocess_one_tile(item_triple):
                            t_win, t_img, (t_dets, t_err) = item_triple
                            if t_err or t_dets is None:
                                return None, f"{t_win.tile_id}: inference failed: {t_err or 'no result'}"
                            t_mapped: list[OBBDetection] = []
                            t_all: list[OBBDetection] = []
                            for det in t_dets:
                                confidence = float(det.confidence)
                                eff_cls_thresh = self._effective_conf_thresh_for_class(int(det.class_index))
                                if np.isfinite(confidence) and (
                                    confidence >= eff_cls_thresh
                                    or (
                                        self.config.hybrid_missed_defect_pipeline
                                        and confidence >= eff_ortho_floor
                                        and int(det.class_index) in _MULTI_MODULE_SPANNING_CLASS_INDICES
                                    )
                                ):
                                    mapped = _map_tile_detection_to_parent(det, t_win)
                                    if mapped is not None:
                                        t_mapped.append(mapped)
                                        t_all.append(mapped)
                            _run_legacy_p2_tile = (
                                self.config.hybrid_missed_defect_pipeline
                                and not self.config.enable_yoloe_pass2
                                and (True if self.config.enable_legacy_heuristic_pass2 is None else bool(self.config.enable_legacy_heuristic_pass2))
                            )
                            if _run_legacy_p2_tile and isinstance(t_img, np.ndarray) and t_img.dtype == np.uint8:
                                from .hybrid_pipeline import detect_thermal_hotspot_proposals, detect_thermal_linear_string_anomalies
                                _allow_out = self.config.allowed_output_classes
                                if _allow_out is None or 5 in _allow_out:
                                    synth_strings = detect_thermal_linear_string_anomalies(
                                        t_img,
                                        t_mapped,
                                        x_off=t_win.x_off,
                                        y_off=t_win.y_off,
                                        valid_w=t_win.width,
                                        valid_h=t_win.height,
                                        source_id=t_win.tile_id,
                                        synthetic_confidence=max(self.config.conf_thresh, 0.34),
                                    )
                                    if synth_strings:
                                        t_mapped.extend(synth_strings)
                                        t_all.extend(synth_strings)
                                if _allow_out is None or _spot_cls_idx in _allow_out:
                                    synth_spots = detect_thermal_hotspot_proposals(
                                        t_img,
                                        t_mapped,
                                        x_off=t_win.x_off,
                                        y_off=t_win.y_off,
                                        valid_w=t_win.width,
                                        valid_h=t_win.height,
                                        source_id=t_win.tile_id,
                                        synthetic_confidence=max(self.config.conf_thresh, 0.28),
                                        target_class_index=_spot_cls_idx,
                                    )
                                    if synth_spots:
                                        t_all.extend(synth_spots)
                            return t_all, None

                        # HR-66-PERSISTENT-POST-POOL: Reuse the persistent bounded worker pool for Pass-2 across all batches.
                        triples = list(zip(valid_windows, batch_images, predictions))
                        if self.config.hybrid_missed_defect_pipeline and len(triples) >= 2 and self._postprocess_worker_count > 1:
                            post_outs = list(self._get_postprocess_pool().map(_postprocess_one_tile, triples))
                        else:
                            post_outs = [_postprocess_one_tile(tr) for tr in triples]

                        for t_out_dets, t_out_err in post_outs:
                            self._check_cancelled()
                            pending_batch_tiles = max(0, pending_batch_tiles - 1)
                            if t_out_err is not None or t_out_dets is None:
                                tile_errors.append(t_out_err or "tile post-processing failed")
                                continue
                            processed_tile_count += 1
                            if t_out_dets:
                                all_dets.extend(t_out_dets)
                    pending_batch_tiles = 0
                    self._progress(
                        phase="detecting_tiles", asset_path=str(asset), tile_current=tile_offset,
                        tile_total=len(windows), batch_size=len(batch_windows),
                        message=f"Processed {tile_offset} of {len(windows)} orthomosaic tiles.",
                    )
            finally:
                producer_stop.set()
                # Drain any queued items so a blocked producer.publish() unblocks immediately on Stop/Cancel.
                while True:
                    try:
                        batch_queue.get_nowait()
                    except queue.Empty:
                        break
                producer.join(timeout=15.0)

        except InferenceCancelled:
            raise
        except Exception as exc:
            return AssetInferenceResult(
                asset_path=str(asset), coordinate_space=coordinate_space, status="inference_error",
                detections=(), tile_count=len(windows),
                error=f"Tile processing failed for {asset.name}: {exc}", sha256=digest,
                processed_tile_count=processed_tile_count,
                failed_tile_count=len(tile_errors) + pending_batch_tiles + max(0, len(windows) - tile_offset),
                skipped_nodata_tile_count=skipped_nodata_tile_count,
                width=info.width, height=info.height, crs=info.crs, transform=info.transform, crs_wkt=info.crs_wkt,
            )

        self._progress(
            phase="merging", asset_path=str(asset), tile_current=len(windows), tile_total=len(windows),
            message="Merging duplicate OBB detections across overlapping tiles.",
        )
        px_to_m = (
            _pixel_to_local_metres_matrix(info.transform, info.crs_wkt or info.crs, info.width, info.height)
            if (
                self.config.use_module_dimensions
                and self.config.module_dimensions
                and coordinate_space == "georeferenced"
                and (info.crs_wkt or info.crs)
                and info.transform
            )
            else None
        )
        if px_to_m is not None:
            # Remove undersized sub-module slivers BEFORE NMS so a clipped edge box
            # cannot suppress a valid full-module detection on the same panel.
            all_dets = filter_detections_by_module_dimensions(
                all_dets,
                self.config.module_dimensions,
                pixel_to_metres_matrix=px_to_m,
                include_multi_module_classes=False,
                min_ratio=self.config.module_min_size_ratio,
            )
        self._check_cancelled()
        raw_cand_total = len(all_dets)
        if self.config.hybrid_missed_defect_pipeline and all_dets:
            self._progress(
                phase="anomaly_coalescing", asset_path=str(asset), tile_current=len(windows), tile_total=len(windows),
                raw_candidate_count=raw_cand_total,
                message=f"Coalescing collinear linear anomalies across {raw_cand_total} candidate(s)…",
            )
            from .hybrid_pipeline import coalesce_collinear_linear_anomalies
            all_dets = coalesce_collinear_linear_anomalies(
                all_dets,
                conf_floor=self.config.pass2_conf_floor,
                conf_thresh=self.config.conf_thresh,
                source_width=info.width,
                source_height=info.height,
                cancel_check=self._check_cancelled,
            )
            all_dets = [d for d in all_dets if float(d.confidence) >= self._effective_conf_thresh_for_class(int(d.class_index))]
        self._check_cancelled()
        self._progress(
            phase="deduplicating", asset_path=str(asset), tile_current=len(windows), tile_total=len(windows),
            raw_candidate_count=len(all_dets),
            message=f"Deduplicating {len(all_dets)} overlapping tile detection(s)…",
        )
        merged = deduplicate_tile_detections(
            all_dets, iou_threshold=self.config.iou_thresh,
            class_agnostic=self.config.class_agnostic_nms,
            ground_transform=info.transform if coordinate_space == "georeferenced" and info.crs else None,
            cancel_check=self._check_cancelled,
        )
        self._progress(
            phase="cross_tile_stitching", asset_path=str(asset), tile_current=len(windows), tile_total=len(windows),
            detection_count=len(merged),
            message=f"Stitching tile-spanning detections across {len(merged)} merged box(es)…",
        )
        merged = stitch_tile_spanning_detections(
            merged,
            source_width=info.width,
            source_height=info.height,
            cancel_check=self._check_cancelled,
        )
        if px_to_m is not None:
            merged = filter_detections_by_module_dimensions(
                merged,
                self.config.module_dimensions,
                pixel_to_metres_matrix=px_to_m,
                include_multi_module_classes=True,
                min_ratio=self.config.module_min_size_ratio,
            )
        if coordinate_space == "georeferenced" and info.crs and info.transform and len(merged) > 1:
            from .geo_nms import GeoNMSConfig, geospatial_nms

            self._check_cancelled()
            self._progress(
                phase="geospatial_nms", asset_path=str(asset), tile_current=len(windows), tile_total=len(windows),
                detection_count=len(merged),
                message=f"Running Geospatial NMS on {len(merged)} detection(s)…",
            )
            a, b, c, d, e, f = info.transform[:6]
            geo_inputs = [
                {
                    "_idx": idx,
                    "class_index": det.class_index,
                    "confidence": det.confidence,
                    "geo_polygon": [[a * x + b * y + c, d * x + e * y + f] for x, y in det.polygon],
                }
                for idx, det in enumerate(merged)
            ]
            kept_geo = geospatial_nms(
                geo_inputs,
                config=GeoNMSConfig(
                    iou_threshold=self.config.iou_thresh,
                    class_agnostic=self.config.class_agnostic_nms,
                ),
                cancel_check=self._check_cancelled,
            )
            merged = [merged[item["_idx"]] for item in kept_geo]
        # Strictly measure orthomosaic temperatures ONLY when an explicit Thermal Reflectance Map is provided (never from visual asset_path)
        if merged and self.config.reflectance_map_path:
            try:
                from .radiometry import measure_reflectance_map_temperatures
                self._progress(
                    phase="temperature_measurements", asset_path=str(asset),
                    temp_current=0, temp_total=len(merged), detection_count=len(merged),
                    message=f"Measuring calibrated reflectance temperatures (0 / {len(merged)})…",
                )
                refl_tm = measure_reflectance_map_temperatures(
                    self.config.reflectance_map_path,
                    merged,
                    ortho_transform=info.transform,
                    ortho_crs=info.crs_wkt or info.crs,
                    ortho_width=info.width,
                    ortho_height=info.height,
                    progress_callback=lambda cur_t, tot_t: self._progress(
                        phase="temperature_measurements", asset_path=str(asset),
                        temp_current=cur_t, temp_total=tot_t, detection_count=tot_t,
                        message=f"Measuring calibrated reflectance temperatures ({cur_t} / {tot_t})…",
                    ),
                    cancel_check=self._check_cancelled,
                )
                if len(refl_tm) == len(merged) and any(bool(m) for m in refl_tm):
                    merged = [
                        replace(det, **{k: v for k, v in tm.items() if hasattr(det, k)}) if tm else det
                        for det, tm in zip(merged, refl_tm)
                    ]
            except InferenceCancelled:
                raise
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal reflectance measurement fallback skipped", exc_info=True)
        elif merged:
            from .radiometry import is_mechanical_zero_class, mechanical_zero_measurement
            merged = [
                replace(det, **{k: v for k, v in mechanical_zero_measurement().items() if hasattr(det, k)})
                if is_mechanical_zero_class(det.class_index)
                else det
                for det in merged
            ]
        error = None
        if tile_errors:
            error = f"{len(tile_errors)} tile(s) could not be processed. First issue: {tile_errors[0]}"
        if skipped_nodata_tile_count == len(windows) and not merged and not tile_errors:
            # An entirely NoData raster must never be reported as a successful clean scan.
            status = "inference_error"
            error = ("No valid image pixels were available: every orthomosaic tile was skipped "
                     f"because valid coverage was below {self.config.nodata_skip_fraction:.1%}.")
        else:
            status = ("partial_error" if tile_errors and merged else
                      "inference_error" if tile_errors else "needs_review" if merged else "clean")
        return AssetInferenceResult(
            asset_path=str(asset), coordinate_space=coordinate_space, status=status,
            detections=tuple(merged), tile_count=len(windows),
            processed_tile_count=processed_tile_count, failed_tile_count=len(tile_errors),
            skipped_nodata_tile_count=skipped_nodata_tile_count,
            error=error, sha256=digest,
            width=info.width, height=info.height, crs=info.crs, transform=info.transform, crs_wkt=info.crs_wkt,
        )

    def run_full_image(self, path: str | Path) -> AssetInferenceResult:
        """Infer once on a complete raw image. Raw images are never tiled."""
        asset = Path(path)
        try:
            info = inspect_asset(asset, calculate_hash=False)
            if info.width <= 0 or info.height <= 0:
                raise InferenceError("The raw image has invalid dimensions.")
        except Exception as exc:
            return AssetInferenceResult(
                asset_path=str(asset), coordinate_space="image_pixels", status="decode_error",
                detections=(), tile_count=0, error=str(exc), sha256=None,
                processing_unit="full_image",
            )

        self._progress(
            phase="processing_images", asset_path=str(asset), asset_current=0,
            asset_total=1, image_width=info.width, image_height=info.height,
            message=f"Reading full raw image {asset.name} ({info.width}×{info.height}); no tiling.",
        )
        try:
            with (_open_asset_window_reader(asset, info) if self.multiband_profile is None
                  else _open_asset_window_reader(asset, info, model_profile=self.multiband_profile)) as reader:
                read_window, value_range = reader
                # Read the complete source image as one array. There is deliberately
                # no call to make_tile_windows() in this raw-image code path.
                image_array, valid_mask = read_window(0, 0, info.width, info.height)
                image_rgb = (
                    _to_rgb_uint8(image_array, valid_mask, value_range=value_range,
                                  channel_first=(info.kind == "raster"))
                    if self.multiband_profile is None else
                    _to_multiband_float(image_array, valid_mask, self.multiband_profile[1])
                )
                if self.config.force_grayscale and self.multiband_profile is None and isinstance(image_rgb, np.ndarray):
                    image_rgb = _convert_rgb_to_grayscale_3ch(image_rgb)
                self._progress(
                    phase="detecting_full_image", asset_path=str(asset), asset_current=1,
                    asset_total=1, image_width=info.width, image_height=info.height,
                    message=f"Running YOLO26-OBB once on full image {asset.name}.",
                )
                raw_detections = [
                    detection for detection in split_or_trim_multi_module_boxes(self.detector_fn(image_rgb), image_rgb)
                    if np.isfinite(float(detection.confidence))
                    and float(detection.confidence) >= self._effective_conf_thresh_for_class(int(detection.class_index))
                ]
                if (
                    not raw_detections
                    and self.config.grayscale_fallback
                    and not self.config.force_grayscale
                    and self.multiband_profile is None
                    and _is_color_rgb_uint8(image_rgb)
                ):
                    gray_full = _convert_rgb_to_grayscale_3ch(image_rgb)
                    fb_full = [
                        detection for detection in split_or_trim_multi_module_boxes(self.detector_fn(gray_full), gray_full)
                        if np.isfinite(float(detection.confidence))
                        and float(detection.confidence) >= self._effective_conf_thresh_for_class(int(detection.class_index))
                    ]
                    if fb_full:
                        raw_detections = fb_full
                        logging.getLogger(__name__).info(
                            "HR-89-GRAYSCALE-FALLBACK: Recovered %d detection(s) on %s via luminance grayscale fallback.",
                            len(fb_full),
                            asset.name,
                        )
                _run_legacy_p2_full = (
                    self.config.hybrid_missed_defect_pipeline
                    and not self.config.enable_yoloe_pass2
                    and (True if self.config.enable_legacy_heuristic_pass2 is None else bool(self.config.enable_legacy_heuristic_pass2))
                )
                if _run_legacy_p2_full and isinstance(image_rgb, np.ndarray) and image_rgb.dtype == np.uint8:
                    from .hybrid_pipeline import detect_thermal_hotspot_proposals, detect_thermal_linear_string_anomalies
                    _allow_full_out = self.config.allowed_output_classes
                    if _allow_full_out is None or 5 in _allow_full_out:
                        raw_detections.extend(
                            detect_thermal_linear_string_anomalies(
                                image_rgb,
                                raw_detections,
                                valid_w=info.width,
                                valid_h=info.height,
                                source_id=asset.stem,
                                synthetic_confidence=max(self.config.conf_thresh, 0.34),
                            )
                        )
                    try:
                        _raw_spot_mt = normalize_module_type(self.config.module_type, allow_mixed=True)
                    except Exception:
                        _raw_spot_mt = "other"
                    _raw_spot_cls = 21 if _raw_spot_mt == "thin_film" else 1
                    if _allow_full_out is None or _raw_spot_cls in _allow_full_out:
                        _raw_cmap = None
                        try:
                            from .radiometry import extract_celsius_map
                            _ext_pair = extract_celsius_map(asset)
                            _raw_cmap = _ext_pair[0] if _ext_pair is not None else None
                        except Exception:
                            _raw_cmap = None
                        raw_detections.extend(
                            detect_thermal_hotspot_proposals(
                                image_rgb,
                                raw_detections,
                                celsius_map=_raw_cmap,
                                min_delta_t_c=max(3.5, float(self.config.pass2_min_delta_t_c)),
                                valid_w=info.width,
                                valid_h=info.height,
                                source_id=asset.stem,
                                synthetic_confidence=max(self.config.conf_thresh, 0.28),
                                target_class_index=_raw_spot_cls,
                            )
                        )
                if self.config.use_module_dimensions and self.config.module_dimensions:
                    raw_gsd = _estimate_raw_image_gsd_m_per_px(asset, info.width, info.height)
                    if raw_gsd is not None:
                        raw_detections = filter_detections_by_module_dimensions(
                            raw_detections,
                            self.config.module_dimensions,
                            gsd_m_per_px=raw_gsd,
                            include_multi_module_classes=True,
                            min_ratio=self.config.module_min_size_ratio,
                        )
                deduped = list(
                    deduplicate_tile_detections(
                        raw_detections,
                        iou_threshold=self.config.iou_thresh,
                        class_agnostic=self.config.class_agnostic_nms,
                    )
                )
                if deduped:
                    try:
                        from .radiometry import is_mechanical_zero_class, measure_raw_frame_temperatures, mechanical_zero_measurement
                        tm_full = measure_raw_frame_temperatures(asset, deduped)
                        if len(tm_full) == len(deduped):
                            deduped = [
                                replace(d_item, **{k: v for k, v in tm.items() if hasattr(d_item, k)}) if tm
                                else (replace(d_item, **{k: v for k, v in mechanical_zero_measurement().items() if hasattr(d_item, k)}) if is_mechanical_zero_class(d_item.class_index) else d_item)
                                for d_item, tm in zip(deduped, tm_full)
                            ]
                    except Exception:
                        logging.getLogger(__name__).debug("Non-fatal fallback at line 2170", exc_info=True)
                detections = tuple(sort_detections_deterministically(list(deduped)))
        except Exception as exc:
            return AssetInferenceResult(
                asset_path=str(asset), coordinate_space="image_pixels", status="inference_error",
                detections=(), tile_count=0,
                error=f"Full-image inference failed for {asset.name}: {exc}",
                sha256=None, width=info.width, height=info.height,
                crs=None, transform=None, processing_unit="full_image",
            )

        status = "needs_review" if detections else "clean"
        self._progress(
            phase="image_complete", asset_path=str(asset), asset_current=1, asset_total=1,
            detection_count=len(detections),
            message=f"Finished full image {asset.name}: {len(detections)} detection(s).",
        )
        return AssetInferenceResult(
            asset_path=str(asset), coordinate_space="image_pixels", status=status,
            detections=detections, tile_count=0, error=None, sha256=None,
            width=info.width, height=info.height, crs=None, transform=None,
            processing_unit="full_image",
        )

    @staticmethod
    def _copy_anomaly_image(source: Path, source_root: Path, output_folder: Path, *, anomaly_root: Path | None = None) -> Path:
        """Copy a detected raw image without following source/output symlinks."""
        import shutil

        if source.is_symlink() or output_folder.is_symlink():
            raise InferenceError("Symbolic links are not accepted for raw input or anomaly output.")
        source_resolved = source.resolve(strict=True)
        root_resolved = source_root.resolve(strict=True)
        try:
            relative = source_resolved.relative_to(root_resolved)
        except ValueError as exc:
            raise InferenceError(f"Raw image is outside the selected source folder: {source}") from exc
        destination_root = output_folder.resolve(strict=True)
        # Batch output is inside a unique run-* directory. The previous sibling-only
        # check accidentally rejected every such run directory and prevented copies.
        expected_root = (anomaly_root if anomaly_root is not None
                         else root_resolved.parent / "images detected with anomaly").resolve(strict=True)
        if destination_root != expected_root and (
            destination_root.parent != expected_root or not destination_root.name.startswith("run-")
        ):
            raise InferenceError("Anomaly copies must stay inside the approved output root.")
        destination = destination_root / relative
        parent = destination_root
        for part in relative.parts[:-1]:
            parent = parent / part
            if parent.is_symlink():
                raise InferenceError("The anomaly output contains a symbolic-link directory; refusing to follow it.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_symlink() or destination.exists():
            raise InferenceError(f"Refusing to overwrite an untracked anomaly-output file: {destination}")
        resolved_parent = destination.parent.resolve(strict=True)
        if destination_root not in resolved_parent.parents and resolved_parent != destination_root:
            raise InferenceError("Refusing to write outside the anomaly output folder.")
        # Exclusive create prevents accidental overwrites from concurrent runs.
        with source_resolved.open("rb") as src, destination.open("xb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        try:
            shutil.copystat(source_resolved, destination, follow_symlinks=False)
        except OSError:
            logging.warning("Could not copy source file timestamps to anomaly image %s", destination, exc_info=True)
        return destination

    def run_orthomosaic(self, ortho_path: str | Path, *, inspection=None) -> AssetInferenceResult:
        """Execute run orthomosaic on ``InferencePipeline``."""
        self._paletted_hits_seen = 0
        return self.run_asset(ortho_path, coordinate_space="georeferenced", inspection=inspection)

    @staticmethod
    def _prepare_full_image(
        path: str | Path,
        multiband_profile=None,
        *,
        thermal_contrast_normalization: bool = False,
        thermal_contrast_method: str = "none",
        thermal_contrast_tables_only: bool = False,
        force_grayscale: bool = False,
    ) -> tuple[Path, Any, np.ndarray | None, str | None]:
        """Decode and normalize one complete raw image in a single file open; runs in a CPU worker."""
        asset = Path(path)
        try:
            suffix = asset.suffix.lower()
            info = None
            image_rgb: np.ndarray | None = None
            valid_mask: np.ndarray | None = None

            # HR-96: Fast single-open path for standard still images (avoids double JPEG decode + verify()).
            if multiband_profile is None and suffix in {".jpg", ".jpeg", ".png", ".bmp", ".webp"}:
                from PIL import Image
                from .ingest import AssetInspection, DEFAULT_MAX_IMAGE_PIXELS, _resolve_asset_path
                import mimetypes

                resolved_asset = _resolve_asset_path(asset)
                with Image.open(resolved_asset) as source:
                    width, height = int(source.width), int(source.height)
                    if width <= 0 or height <= 0 or width * height > DEFAULT_MAX_IMAGE_PIXELS:
                        raise InferenceError(
                            f"Image dimensions are outside allowed range: {width}x{height} (limit {DEFAULT_MAX_IMAGE_PIXELS:,} pixels)"
                        )
                    mode = str(source.mode)
                    bands = source.getbands()
                    if mode == "RGB":
                        image_rgb = np.asarray(source).copy()
                        valid_mask = np.ones((height, width), dtype=bool)
                    elif mode in ("1", "L", "I", "I;16", "I;16B", "I;16L", "F"):
                        arr = np.asarray(source).copy()
                        valid_mask = np.isfinite(arr)
                        image_rgb = _to_rgb_uint8(arr, valid_mask, value_range=None, channel_first=False)
                    elif mode == "RGBA":
                        rgba = np.asarray(source)
                        image_rgb = rgba[:, :, :3].copy()
                        valid_mask = rgba[:, :, 3] > 0
                    elif "A" in bands or "transparency" in source.info:
                        rgba = np.asarray(source.convert("RGBA"))
                        image_rgb = rgba[:, :, :3].copy()
                        valid_mask = rgba[:, :, 3] > 0
                    else:
                        image_rgb = np.asarray(source.convert("RGB")).copy()
                        valid_mask = np.ones((height, width), dtype=bool)

                warnings = ["No calibrated thermal decoder has been applied; temperature fields must remain null."]
                if suffix in {".jpg", ".jpeg"}:
                    warnings.append(
                        "Radiometric JPEG support requires a validated FLIR/DJI sensor adapter; file extension alone is not proof of radiometry."
                    )
                info = AssetInspection(
                    path=str(resolved_asset), sha256="", kind="image",
                    media_type=mimetypes.guess_type(resolved_asset.name)[0],
                    width=width, height=height, band_count=len(bands), dtypes=(mode,),
                    crs=None, transform=None, nodata=tuple(None for _ in bands),
                    calibration_state="unavailable", adapter_name="pillow_metadata", warnings=tuple(warnings),
                )
            elif multiband_profile is None and suffix in {".fff", ".seq"}:
                # HR-96: Single FLIR visual decode instead of decoding twice in inspect_asset + _open_asset_window_reader.
                from .flir_radiometry import render_flir_raw_visual_uint8
                from .ingest import AssetInspection, DEFAULT_MAX_IMAGE_PIXELS, _resolve_asset_path

                resolved_asset = _resolve_asset_path(asset)
                gray_u8 = render_flir_raw_visual_uint8(resolved_asset)
                if gray_u8 is None:
                    raise InferenceError(f"Could not decode FLIR raw frame {resolved_asset.name}")
                height, width = int(gray_u8.shape[0]), int(gray_u8.shape[1])
                if width <= 0 or height <= 0 or width * height > DEFAULT_MAX_IMAGE_PIXELS:
                    raise InferenceError(f"FLIR frame dimensions are outside allowed range: {width}x{height}")
                valid_mask = np.ones((height, width), dtype=bool)
                image_rgb = np.repeat(gray_u8[:, :, None], 3, axis=2)
                info = AssetInspection(
                    path=str(resolved_asset), sha256="", kind="image",
                    media_type="application/octet-stream",
                    width=width, height=height, band_count=1, dtypes=("uint8",),
                    crs=None, transform=None, nodata=(None,),
                    calibration_state="radiometric_calibrated", adapter_name="flir_fff_native",
                    warnings=(),
                )
            else:
                info = inspect_asset(asset, calculate_hash=False)
                if info.width <= 0 or info.height <= 0:
                    raise InferenceError("The raw image has invalid dimensions.")
                with (_open_asset_window_reader(asset, info) if multiband_profile is None
                      else _open_asset_window_reader(asset, info, model_profile=multiband_profile)) as reader:
                    read_window, value_range = reader
                    image_array, valid_mask = read_window(0, 0, info.width, info.height)
                    image_rgb = (
                        _to_rgb_uint8(image_array, valid_mask, value_range=value_range,
                                      channel_first=(info.kind == "raster"))
                        if multiband_profile is None else
                        _to_multiband_float(image_array, valid_mask, multiband_profile[1])
                    )

            if multiband_profile is None and isinstance(image_rgb, np.ndarray):
                from .thermal_contrast import apply_thermal_contrast_normalization, resolve_contrast_method
                effective_contrast_method = resolve_contrast_method(
                    thermal_contrast_method,
                    legacy_enabled=thermal_contrast_normalization,
                )
                if effective_contrast_method != "none":
                    image_rgb = apply_thermal_contrast_normalization(
                        image_rgb,
                        valid_mask,
                        method=effective_contrast_method,
                        tables_only=thermal_contrast_tables_only,
                    )
                if force_grayscale:
                    image_rgb = _convert_rgb_to_grayscale_3ch(image_rgb)
            return asset, info, image_rgb, None
        except Exception as exc:
            return asset, None, None, str(exc)

    @staticmethod
    def _is_memory_error(exc: BaseException) -> bool:
        message = str(exc).casefold()
        return any(token in message for token in (
            "out of memory", "cuda error: memory allocation", "cudnn_status_alloc_failed",
            "failed to allocate memory", "resource exhausted",
        ))

    @staticmethod
    def _is_fatal_provider_error(exc: BaseException) -> bool:
        message = str(exc).casefold()
        return any(token in message for token in (
            "execution provider", "provider failure", "provider is not", "onnxruntimeerror",
            "failed to create session", "invalid session", "cuda driver", "device lost",
            "dml execution", "directml", "cudnn_status_not_initialized",
        ))

    @staticmethod
    def _release_cuda_cache() -> None:
        """Best-effort release of cached CUDA allocator blocks after a batch OOM."""
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            logging.debug("Could not release the optional CUDA allocator cache.", exc_info=True)

    def _predict_raw_batch(self, images: list[np.ndarray]) -> list[tuple[list[OBBDetection] | None, str | None]]:
        raw_out = self._predict_raw_batch_core(images)
        _run_legacy_p2_raw = (
            self.config.hybrid_missed_defect_pipeline
            and not self.config.enable_yoloe_pass2
            and (True if self.config.enable_legacy_heuristic_pass2 is None else bool(self.config.enable_legacy_heuristic_pass2))
        )
        if not _run_legacy_p2_raw:
            return raw_out
        from .hybrid_pipeline import detect_thermal_hotspot_proposals, detect_thermal_linear_string_anomalies
        opt2_floor = min(self.config.raw_consensus_floor, self.config.pass2_conf_floor)
        p2_conf = (
            max(opt2_floor + 0.02, min(self.config.conf_thresh - 0.01, 0.22))
            if (self.config.mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and opt2_floor + 0.02 < self.config.conf_thresh)
            else max(self.config.conf_thresh, 0.28)
        )
        try:
            _batch_spot_mt = normalize_module_type(self.config.module_type, allow_mixed=True)
        except Exception:
            _batch_spot_mt = "other"
        _batch_spot_cls = 21 if _batch_spot_mt == "thin_film" else 1

        def _augment_one_raw(pair_in):
            img, (dets, err) = pair_in
            if dets is None or err is not None or not isinstance(img, np.ndarray) or img.dtype != np.uint8:
                return (dets, err)
            merged_d = list(dets)
            _allow_raw_out = self.config.allowed_output_classes
            if _allow_raw_out is None or 5 in _allow_raw_out:
                merged_d.extend(
                    detect_thermal_linear_string_anomalies(
                        img, merged_d, valid_w=int(img.shape[1]), valid_h=int(img.shape[0]), synthetic_confidence=p2_conf
                    )
                )
            if _allow_raw_out is None or _batch_spot_cls in _allow_raw_out:
                merged_d.extend(
                    detect_thermal_hotspot_proposals(
                        img, merged_d, valid_w=int(img.shape[1]), valid_h=int(img.shape[0]),
                        synthetic_confidence=p2_conf, target_class_index=_batch_spot_cls,
                    )
                )
            return (merged_d, None)

        pairs_in = list(zip(images, raw_out))
        if len(pairs_in) >= 2 and self._postprocess_worker_count > 1:
            return list(self._get_postprocess_pool().map(_augment_one_raw, pairs_in))
        return [_augment_one_raw(p) for p in pairs_in]

    def _predict_raw_batch_core(self, images: list[np.ndarray]) -> list[tuple[list[OBBDetection] | None, str | None]]:
        """Predict a small batch, splitting on GPU OOM and isolating per-image errors."""
        self._check_cancelled()
        if not images:
            return []
        use_low_floor = (
            self.config.mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK
            or bool(self.config.multi_view_verification)
            or bool(self.config.hybrid_missed_defect_pipeline)
        )
        target_floor = (
            min(self.config.raw_consensus_floor, self.config.pass2_conf_floor)
            if self.config.hybrid_missed_defect_pipeline
            else self.config.raw_consensus_floor
        )
        fwd_floor = self.effective_forward_conf_floor()
        raw_floor = (min(target_floor, fwd_floor)
                     if use_low_floor
                     else fwd_floor)
        if self.raw_batch_detector_fn is not None and raw_floor < self.config.conf_thresh:
            try:
                batch_results = [split_or_trim_multi_module_boxes(preds, img) for preds, img in zip(self.raw_batch_detector_fn(images, raw_floor), images)]
                if not isinstance(batch_results, list) or len(batch_results) != len(images):
                    raise InferenceError("Raw-frame detector returned an unexpected number of results.")
                return self._run_grayscale_fallback_for_batch(images, [(list(detections), None) for detections in batch_results], raw_floor=raw_floor)
            except InferenceCancelled:
                raise
            except Exception as exc:
                if self._is_fatal_provider_error(exc):
                    raise InferenceError(f"Inference provider/session failed: {exc}") from exc
                if self._is_memory_error(exc) and len(images) > 1:
                    self._release_cuda_cache()
                    midpoint = max(1, len(images) // 2)
                    self._adaptive_raw_batch_size = min(self._adaptive_raw_batch_size, midpoint)
                    # HR-79-RAW-OOM-CORE: Recurse into _predict_raw_batch_core so Pass-2 does not run twice.
                    return self._predict_raw_batch_core(images[:midpoint]) + self._predict_raw_batch_core(images[midpoint:])
                logging.warning("Low-threshold raw-frame batch failed; falling back to configured detector threshold: %s", exc, exc_info=True)
        if self.batch_detector_fn is None or len(images) == 1:
            output: list[tuple[list[OBBDetection] | None, str | None]] = []
            consecutive_failures = 0
            for image in images:
                self._check_cancelled()
                try:
                    output.append((split_or_trim_multi_module_boxes(self.detector_fn(image), image), None))
                    consecutive_failures = 0
                except InferenceCancelled:
                    raise
                except Exception as exc:
                    if self._is_fatal_provider_error(exc):
                        raise InferenceError(f"Inference provider/session failed: {exc}") from exc
                    output.append((None, str(exc)))
                    consecutive_failures += 1
                    if consecutive_failures >= 3:
                        logging.warning("Stopping raw-image inference retries after repeated provider/tile failure: %s", exc, exc_info=True)
                        output.extend([(None, f"Aborted after repeated inference failures: {exc}")] * (len(images) - len(output)))
                        break
            return self._run_grayscale_fallback_for_batch(images, output)

        try:
            batch_results = [split_or_trim_multi_module_boxes(preds, img) for preds, img in zip(self.batch_detector_fn(images), images)]
            if not isinstance(batch_results, list) or len(batch_results) != len(images):
                raise InferenceError(
                    f"Batched detector returned {len(batch_results) if isinstance(batch_results, list) else 'an invalid number of'} "
                    f"results for {len(images)} images."
                )
            return self._run_grayscale_fallback_for_batch(images, [(list(detections), None) for detections in batch_results])
        except Exception as exc:
            if self._is_fatal_provider_error(exc):
                raise InferenceError(f"Inference provider/session failed: {exc}") from exc
            if self._is_memory_error(exc) and len(images) > 1:
                self._release_cuda_cache()
                midpoint = max(1, len(images) // 2)
                self._adaptive_raw_batch_size = min(self._adaptive_raw_batch_size, midpoint)
                left = self._predict_raw_batch_core(images[:midpoint])
                right = self._predict_raw_batch_core(images[midpoint:])
                return left + right

            # Preserve the root batch exception in logs; retry only recoverable
            # per-image failures and stop promptly on a failed provider/session.
            logging.warning("Batched raw-image inference failed; isolating images: %s", exc, exc_info=True)
            output = []
            consecutive_failures = 0
            for _index, image in enumerate(images):
                self._check_cancelled()
                try:
                    output.append((split_or_trim_multi_module_boxes(self.detector_fn(image), image), None))
                    consecutive_failures = 0
                except InferenceCancelled:
                    raise
                except Exception as single_exc:
                    if self._is_fatal_provider_error(single_exc):
                        raise InferenceError(f"Inference provider/session failed: {single_exc}") from single_exc
                    output.append((None, str(single_exc)))
                    consecutive_failures += 1
                    if consecutive_failures >= 3:
                        remaining = len(images) - len(output)
                        reason = f"Aborted after repeated tile inference failures: {single_exc}"
                        output.extend([(None, reason)] * remaining)
                        break
            return output

    def run_standalone_batch(
        self,
        image_paths: list[str | Path],
        *,
        batch_id: str,
        source_root: str | Path | None = None,
        anomaly_output_folder: str | Path | None = None,
        allowed_anomaly_output_root: str | Path | None = None,
    ) -> tuple[list[AssetInferenceResult], dict[str, Any]]:
        """Process full raw frames with overlapped CPU prefetch and one bounded GPU model batch."""
        self._paletted_hits_seen = 0
        import json
        from time import perf_counter
        from concurrent.futures import ThreadPoolExecutor

        results: list[AssetInferenceResult] = []
        manifest_items: list[dict[str, Any]] = []
        raw_root = Path(source_root).expanduser() if source_root is not None else None
        if raw_root is not None and raw_root.is_symlink():
            raise InferenceError("The selected raw-image folder cannot be a symbolic link.")
        root = raw_root.resolve(strict=True) if raw_root is not None else None
        raw_output = Path(anomaly_output_folder).expanduser() if anomaly_output_folder is not None else None
        if raw_output is not None:
            if root is None:
                raise InferenceError("A source folder is required when copying anomalous raw images.")
            if raw_output.is_symlink():
                raise InferenceError("The anomaly output folder cannot be a symbolic link.")
            sibling_root = root.parent / "images detected with anomaly"
            allowed_root = Path(allowed_anomaly_output_root).expanduser() if allowed_anomaly_output_root is not None else None
            if raw_output.name != "images detected with anomaly" or (
                raw_output.resolve(strict=False) != sibling_root.resolve(strict=False)
                and (allowed_root is None or raw_output.resolve(strict=False) != allowed_root.resolve(strict=False))
            ):
                raise InferenceError("Anomaly output must be the sibling folder or an explicitly approved managed directory.")
            if raw_output.exists() and not raw_output.is_dir():
                raise InferenceError("The anomaly output path exists but is not a directory.")
            raw_output.mkdir(parents=True, exist_ok=True)
        output = None
        copied_relative: list[str] = []
        if raw_output is not None:
            # Each execution owns a unique directory; never clear another run's copies.
            import tempfile
            output = Path(tempfile.mkdtemp(prefix="run-", dir=raw_output.resolve(strict=True)))

        total_images = len(image_paths)
        if total_images == 0:
            raise InferenceError("The selected raw-image folder contains no supported images.")
        batch_size = self.config.raw_batch_size
        workers = min(self.config.raw_workers, max(1, batch_size))
        self._adaptive_raw_batch_size = batch_size
        batch_total = (total_images + batch_size - 1) // batch_size
        self._progress(
            phase="raw_batch_start", asset_current=0, asset_total=total_images,
            batch_size=batch_size, workers=workers, batch_total=batch_total,
            message=f"Processing {total_images} full-frame raw images using {workers} CPU workers and GPU batches up to {batch_size}; no tiling.",
        )

        prediction_seconds = 0.0
        predicted_images = 0
        # Decode each batch in parallel. The next batch is scheduled only after
        # the current inference call returns, so CUDA-OOM backoff affects its size.
        # Executors are managed explicitly: cancellation must not block waiting for
        # a slow image decode in ThreadPoolExecutor.__exit__.
        loader_pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="raw-image-loader")
        prefetch_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="raw-image-prefetch")
        completed_normally = False

        def schedule(paths: list[str | Path]):
            stable_paths = list(paths)
            return prefetch_pool.submit(lambda: list(loader_pool.map(
                lambda path: self._prepare_full_image(
                    path,
                    self.multiband_profile,
                    thermal_contrast_normalization=self.config.thermal_contrast_normalization,
                    thermal_contrast_method=self.config.thermal_contrast_method,
                    thermal_contrast_tables_only=self.config.thermal_contrast_tables_only,
                        force_grayscale=bool(self.config.force_grayscale),
                ),
                stable_paths,
            )))

        def await_prepared(future):
            from concurrent.futures import TimeoutError as FutureTimeoutError
            while True:
                self._check_cancelled()
                try:
                    return future.result(timeout=0.20)
                except FutureTimeoutError:
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/inference.py:3313", exc_info=True)
                    continue

        try:
            offset = 0
            batch_index = 0
            current_size = max(1, min(batch_size, self._adaptive_raw_batch_size))
            current_paths = image_paths[offset:offset + current_size]
            current_future = schedule(current_paths)
            last_img_progress_t = 0.0
            while current_paths:
                self._check_cancelled()
                prepared = await_prepared(current_future)
                batch_index += 1
                next_offset = offset + len(current_paths)
                next_size = max(1, min(batch_size, self._adaptive_raw_batch_size))
                next_paths = image_paths[next_offset:next_offset + next_size]
                next_future = schedule(next_paths) if next_paths else None
                remaining_batches = ((total_images - next_offset + next_size - 1) // next_size) if next_paths else 0
                current_batch_total = batch_index + remaining_batches
                valid_items = [item for item in prepared if item[2] is not None and item[1] is not None]
                self._progress(
                    phase="raw_batch_prepared", batch_current=batch_index, batch_total=current_batch_total,
                    asset_current=min(offset + len(current_paths), total_images), asset_total=total_images,
                    batch_size=len(current_paths), loaded_count=len(valid_items), prefetching=bool(next_paths),
                    message=f"Decoded raw batch {batch_index}/{current_batch_total} ({len(valid_items)}/{len(current_paths)} ready); running GPU inference…",
                )
                full_frame_items = [
                    item for item in valid_items
                    if not (
                        self.config.tile_raw_images
                        and (item[1].width > self.config.tile_width or item[1].height > self.config.tile_height)
                    )
                ]
                sahi_items = [
                    item for item in valid_items
                    if (
                        self.config.tile_raw_images
                        and (item[1].width > self.config.tile_width or item[1].height > self.config.tile_height)
                    )
                ]
                prediction_by_path: dict[str, tuple[Any, list[OBBDetection] | None, str | None, int, str]] = {}
                prediction_started = perf_counter()
                if full_frame_items:
                    predicted = self._predict_raw_batch([item[2] for item in full_frame_items])
                    for item, prediction in zip(full_frame_items, predicted):
                        frame_dets = prediction[0]
                        if frame_dets is not None and prediction[1] is None:
                            if (
                                self.config.mode == InferenceMode.STANDALONE_THERMAL_BATCH
                                and self.config.use_module_dimensions
                                and self.config.module_dimensions
                            ):
                                raw_gsd = _estimate_raw_image_gsd_m_per_px(item[0], item[1].width, item[1].height)
                                if raw_gsd is not None:
                                    frame_dets = filter_detections_by_module_dimensions(
                                        frame_dets,
                                        self.config.module_dimensions,
                                        gsd_m_per_px=raw_gsd,
                                        include_multi_module_classes=True,
                                        min_ratio=self.config.module_min_size_ratio,
                                    )
                            frame_dets = deduplicate_tile_detections(
                                frame_dets,
                                iou_threshold=self.config.iou_thresh,
                                class_agnostic=self.config.class_agnostic_nms,
                            )
                        prediction_by_path[str(item[0])] = (item[1], frame_dets, prediction[1], 0, "full_image")
                if sahi_items:
                    pooled_tiles: list[np.ndarray] = []
                    pooled_meta: list[tuple[str, Any]] = []
                    sahi_meta_by_key: dict[str, tuple[Any, int]] = {}
                    for sahi_asset, sahi_info, sahi_rgb, _ in sahi_items:
                        self._check_cancelled()
                        akey = str(sahi_asset)
                        raw_windows = make_tile_windows(
                            sahi_info.width,
                            sahi_info.height,
                            overlap_fraction=self.config.overlap_fraction,
                            tile_width=self.config.tile_width,
                            tile_height=self.config.tile_height,
                        )
                        sahi_meta_by_key[akey] = (sahi_info, len(raw_windows))
                        for w in raw_windows:
                            pooled_tiles.append(
                                _pad_tile(
                                    sahi_rgb[w.y_off:w.y_off + w.height, w.x_off:w.x_off + w.width],
                                    w,
                                )
                            )
                            pooled_meta.append((akey, w))
                    sahi_dets_by_key: dict[str, list[OBBDetection]] = {k: [] for k in sahi_meta_by_key}
                    sahi_err_by_key: dict[str, str | None] = {k: None for k in sahi_meta_by_key}
                    t_bs = max(1, int(self.config.tile_batch_size), int(self.config.raw_batch_size))
                    for start in range(0, len(pooled_tiles), t_bs):
                        self._check_cancelled()
                        chunk_imgs = pooled_tiles[start:start + t_bs]
                        chunk_meta = pooled_meta[start:start + t_bs]
                        use_low_sahi = (
                            self.config.mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK
                            or bool(self.config.multi_view_verification)
                            or bool(self.config.hybrid_missed_defect_pipeline)
                        )
                        preds = (
                            self._predict_raw_batch(chunk_imgs)
                            if (use_low_sahi and self.raw_batch_detector_fn is not None)
                            else self._predict_tile_batch(chunk_imgs)
                        )
                        for (akey, win), (tile_dets, pred_err) in zip(chunk_meta, preds):
                            if sahi_err_by_key[akey] is not None:
                                continue
                            if pred_err or tile_dets is None:
                                sahi_err_by_key[akey] = pred_err or "SAHI tile prediction failed"
                                continue
                            for det in tile_dets:
                                mapped = _map_tile_detection_to_parent(det, win)
                                if mapped is not None:
                                    sahi_dets_by_key[akey].append(mapped)
                    for akey, (sahi_info, win_cnt) in sahi_meta_by_key.items():
                        err = sahi_err_by_key[akey]
                        if err:
                            prediction_by_path[akey] = (sahi_info, None, err, win_cnt, "sahi_tiled")
                        else:
                            cand_sahi = sahi_dets_by_key[akey]
                            raw_sahi_gsd = (
                                _estimate_raw_image_gsd_m_per_px(akey, sahi_info.width, sahi_info.height)
                                if (
                                    self.config.mode == InferenceMode.STANDALONE_THERMAL_BATCH
                                    and self.config.use_module_dimensions
                                    and self.config.module_dimensions
                                )
                                else None
                            )
                            if raw_sahi_gsd is not None:
                                cand_sahi = filter_detections_by_module_dimensions(
                                    cand_sahi,
                                    self.config.module_dimensions,
                                    gsd_m_per_px=raw_sahi_gsd,
                                    include_multi_module_classes=False,
                                    min_ratio=self.config.module_min_size_ratio,
                                )
                            merged_sahi = deduplicate_tile_detections(
                                cand_sahi,
                                iou_threshold=self.config.iou_thresh,
                                class_agnostic=self.config.class_agnostic_nms,
                            )
                            # HR-79-OPT3-SAHI-CLAMP: Clamp stitched SAHI OBBs inside raw image pixel bounds.
                            merged_sahi = stitch_tile_spanning_detections(
                                merged_sahi,
                                source_width=int(sahi_info.width),
                                source_height=int(sahi_info.height),
                            )
                            if raw_sahi_gsd is not None:
                                merged_sahi = filter_detections_by_module_dimensions(
                                    merged_sahi,
                                    self.config.module_dimensions,
                                    gsd_m_per_px=raw_sahi_gsd,
                                    include_multi_module_classes=True,
                                    min_ratio=self.config.module_min_size_ratio,
                                )
                            prediction_by_path[akey] = (sahi_info, merged_sahi, None, win_cnt, "sahi_tiled")
                elapsed = perf_counter() - prediction_started
                prediction_seconds += elapsed
                predicted_images += len(valid_items)
                self._progress(
                    phase="raw_batch_inferred", batch_current=batch_index,
                    batch_total=current_batch_total,
                    asset_current=min(next_offset, total_images),
                    asset_total=total_images,
                    batch_size=len(valid_items), batch_inference_seconds=round(elapsed, 3),
                    average_seconds_per_image=round(elapsed / max(1, len(valid_items)), 3),
                    message=(f"GPU batch {batch_index}/{current_batch_total}: {len(valid_items)} raw image(s) inferred in {elapsed:.2f}s "
                             f"({elapsed / max(1, len(valid_items)):.2f}s/image)."),
                )

                for asset, info, image_rgb, prep_error in prepared:
                    self._check_cancelled()
                    if prep_error or info is None or image_rgb is None:
                        result = AssetInferenceResult(
                            asset_path=str(asset), coordinate_space="image_pixels", status="decode_error",
                            detections=(), tile_count=0, error=prep_error or "Image preparation failed.",
                            sha256=None, processing_unit="full_image", source_type="raw_image",
                        )
                    else:
                        _, detections, inference_error, item_tile_count, item_proc_unit = prediction_by_path.get(
                            str(asset), (info, None, "No detector result was returned for this image.", 0, "full_image")
                        )
                        if inference_error or detections is None:
                            result = AssetInferenceResult(
                                asset_path=str(asset), coordinate_space="image_pixels", status="inference_error",
                                detections=(), tile_count=item_tile_count,
                                error=f"Full-image inference failed for {asset.name}: {inference_error}",
                                sha256=None, width=info.width, height=info.height, processing_unit=item_proc_unit,
                                source_type="raw_image",
                            )
                        else:
                            opt2_target_floor = (
                                min(self.config.raw_consensus_floor, self.config.pass2_conf_floor)
                                if (self.config.mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and self.config.hybrid_missed_defect_pipeline)
                                else self.config.raw_consensus_floor
                            )
                            fwd_floor = self.effective_forward_conf_floor()
                            raw_floor = (min(opt2_target_floor, fwd_floor)
                                         if (self.config.mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK or bool(self.config.multi_view_verification))
                                         else fwd_floor)
                            accepted = [
                                det for det in detections
                                if np.isfinite(float(det.confidence)) and float(det.confidence) >= raw_floor
                            ]
                            norm_asset_key = str(info.path or (asset if (asset.is_absolute() and ".." not in asset.parts) else asset.resolve()))
                            frame_key = hashlib.sha256(norm_asset_key.casefold().encode("utf-8")).hexdigest()[:16]
                            kept = tuple(
                                replace(
                                    det,
                                    source_id=f"raw:{Path(asset).name}",
                                    source_detection_id=f"{frame_key}-{det_index:05d}",
                                    source_frame_id=frame_key,
                                )
                                for det_index, det in enumerate(accepted, start=1)
                            )
                            # Radiometry runs concurrently across the decoded batch right below
                            result = AssetInferenceResult(
                                asset_path=str(asset), coordinate_space="image_pixels",
                                status="needs_review" if kept else "clean", detections=kept,
                                tile_count=item_tile_count, error=None, sha256=None, width=info.width, height=info.height,
                                crs=None, transform=None, processing_unit=item_proc_unit, source_type="raw_image",
                            )

                    results.append(result)
                    now_p = perf_counter()
                    if (
                        result.status not in {"clean", "needs_review"}
                        or len(results) == total_images
                        or len(results) == next_offset
                        or (now_p - last_img_progress_t) >= 0.75
                    ):
                        last_img_progress_t = now_p
                        batch_dets = sum(len(r.detections) for r in results[max(0, len(results) - len(prepared)):])
                        self._progress(
                            phase="raw_image_complete", asset_path=result.asset_path,
                            asset_current=len(results), asset_total=total_images,
                            detection_count=batch_dets, status=result.status,
                            batch_current=batch_index, batch_total=current_batch_total,
                            message=(
                                f"Processed {len(results)}/{total_images} raw frames "
                                f"(latest: {Path(result.asset_path).name}, {len(result.detections)} detection(s))."
                            ),
                        )
                batch_start_idx = len(results) - len(prepared)
                rad_targets = (
                    []
                    if self.config.mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK
                    else [
                        (r_idx, results[r_idx])
                        for r_idx in range(max(0, batch_start_idx), len(results))
                        if results[r_idx].detections
                    ]
                )
                if rad_targets:
                    try:
                        from .radiometry import measure_raw_frame_temperatures

                        def _run_rad(pair):
                            idx_r, res_obj = pair
                            try:
                                return idx_r, measure_raw_frame_temperatures(res_obj.asset_path, res_obj.detections)
                            except Exception:
                                return idx_r, []

                        for idx_r, t_metrics in loader_pool.map(_run_rad, rad_targets):
                            cur_dets = results[idx_r].detections
                            if len(t_metrics) == len(cur_dets):
                                results[idx_r] = replace(
                                    results[idx_r],
                                    detections=tuple(
                                        replace(d, **tm) if tm else d
                                        for d, tm in zip(cur_dets, t_metrics)
                                    ),
                                )
                    except Exception:
                        logging.debug("Parallel batch radiometry skipped safely", exc_info=True)

                offset = next_offset
                current_paths = next_paths
                current_future = next_future
            completed_normally = True
        finally:
            if completed_normally:
                prefetch_pool.shutdown(wait=True)
                loader_pool.shutdown(wait=True)
            else:
                # Do not make cancellation wait for outstanding decode futures.
                prefetch_pool.shutdown(wait=False, cancel_futures=True)
                loader_pool.shutdown(wait=False, cancel_futures=True)

        _multiview_standalone_stats: dict[str, int] | None = None
        if self.config.mode == InferenceMode.STANDALONE_THERMAL_BATCH and bool(self.config.multi_view_verification):
            results, _multiview_standalone_stats = _verify_standalone_raw_multiview(
                results,
                conf_thresh=self.config.conf_thresh,
                minimum_frames=self.config.multi_view_consensus_min_frames,
                progress_cb=lambda ev: self._progress(**ev),
                cancel_check=self._check_cancelled,
                max_workers=max(2, min(8, int(self.config.raw_workers))),
            )

        if output is not None and root is not None:
            copy_targets: list[tuple[int, AssetInferenceResult]] = []
            for idx_res, result in enumerate(results):
                has_copyable_anomaly = (
                    any(float(d.confidence) >= self.config.conf_thresh for d in result.detections)
                    if self.config.mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK
                    else bool(result.detections)
                )
                if has_copyable_anomaly:
                    copy_targets.append((idx_res, result))

            def _copy_one(pair_c: tuple[int, AssetInferenceResult]) -> tuple[int, Path | None, str | None]:
                idx_r, res_r = pair_c
                try:
                    copied_p = self._copy_anomaly_image(Path(res_r.asset_path), root, output, anomaly_root=raw_output)
                    return idx_r, copied_p, None
                except Exception as exc:
                    logging.warning("Could not copy anomalous source image %s", res_r.asset_path, exc_info=True)
                    return idx_r, None, str(exc)

            if len(copy_targets) >= 16 and workers > 1:
                with ThreadPoolExecutor(max_workers=min(8, workers), thread_name_prefix="anomaly-copy") as copy_pool:
                    copy_outcomes = list(copy_pool.map(_copy_one, copy_targets))
            else:
                copy_outcomes = [_copy_one(pair_c) for pair_c in copy_targets]

            for idx_r, copied_p, copy_err in copy_outcomes:
                res_r = results[idx_r]
                if copied_p is not None and copy_err is None:
                    copied_relative.append(copied_p.relative_to(output).as_posix())
                    results[idx_r] = replace(res_r, anomaly_copy_path=str(copied_p))
                else:
                    results[idx_r] = replace(res_r, anomaly_copy_error=str(copy_err or "copy failed"))

        for result in results:
            payload: dict[str, Any] = {
                "asset_path": result.asset_path, "coordinate_space": result.coordinate_space,
                "status": result.status, "detection_count": len(result.detections), "tile_count": result.tile_count,
                "processing_unit": result.processing_unit, "anomaly_copy_path": result.anomaly_copy_path,
                "anomaly_copy_error": result.anomaly_copy_error,
            }
            if result.status in {"decode_error", "inference_error"}:
                payload[result.status] = result.error
            manifest_items.append(payload)

        if output is not None:
            manifest_path = output / ".solar_pv_anomaly_manifest.json"
            if manifest_path.is_symlink():
                raise InferenceError("Refusing to overwrite a symbolic-link anomaly manifest.")
            temporary_manifest = output / ".solar_pv_anomaly_manifest.json.tmp"
            if temporary_manifest.is_symlink() or temporary_manifest.exists():
                raise InferenceError("Refusing to overwrite an existing or symbolic-link anomaly manifest temporary file.")
            temporary_manifest.write_text(json.dumps({"generated_files": copied_relative}, indent=2), encoding="utf-8")
            temporary_manifest.replace(manifest_path)

        manifest = new_manifest(batch_id, manifest_items)
        from .thermal_contrast import active_profile_name
        manifest["thermal_contrast_profile"] = active_profile_name()
        manifest["processing_unit"] = "full_image"
        manifest["raw_batch_size"] = self._adaptive_raw_batch_size
        manifest["raw_workers"] = workers
        manifest["raw_prefetch"] = True
        manifest["total_gpu_inference_seconds"] = round(prediction_seconds, 3)
        manifest["average_gpu_seconds_per_image"] = round(prediction_seconds / max(1, predicted_images), 3)
        manifest["anomaly_output_folder"] = str(output) if output is not None else None
        manifest["anomaly_image_count"] = len(copied_relative)
        manifest["anomaly_copy_errors"] = sum(1 for result in results if result.anomaly_copy_error)
        return results, manifest

    @staticmethod
    def _map_raw_detection_to_orthomosaic(det: OBBDetection, homography: Any,
                                          width: int, height: int,
                                          source_name: str,
                                          support_polygon: tuple[tuple[float, float], ...] | None = None,
                                          view_weight: float | None = None) -> OBBDetection | None:
        """Transform one raw-frame polygon into orthomosaic pixel coordinates."""
        try:
            import cv2
            from shapely.geometry import Polygon, box
            points = np.asarray(det.polygon, dtype=np.float32).reshape(1, -1, 2)
            mapped = cv2.perspectiveTransform(points, np.asarray(homography, dtype=np.float64)).reshape(-1, 2)
            if not np.isfinite(mapped).all():
                return None
            polygon = Polygon(mapped)
            if not polygon.is_valid:
                polygon = polygon.buffer(0)
            if polygon.is_empty or polygon.area <= 0:
                return None
            # Avoid extrapolating a whole-frame homography far beyond the region
            # supported by RANSAC inlier features. Border detections that do not
            # overlap the validated support zone remain in their raw pixel space.
            if support_polygon and len(support_polygon) >= 3:
                support = Polygon(support_polygon)
                if support.is_valid and not support.is_empty:
                    raw_extent = max(
                        max(point[0] for point in support_polygon) - min(point[0] for point in support_polygon),
                        max(point[1] for point in support_polygon) - min(point[1] for point in support_polygon),
                    )
                    support_zone = support.buffer(max(24.0, raw_extent * 0.12))
                    supported_fraction = float(Polygon(det.polygon).intersection(support_zone).area) / max(float(Polygon(det.polygon).area), 1e-9)
                    if supported_fraction < 0.35:
                        return None
            # Do not turn a tiny edge fragment into a false map-space issue.
            # Keep the full detection in image-pixel results unless most of its
            # projected footprint is actually inside the orthomosaic extent.
            projected_area = float(polygon.area)
            clipped = polygon.intersection(box(0, 0, width, height))
            if clipped.is_empty:
                return None
            clipped_area = float(clipped.area)
            if projected_area <= 0 or clipped_area / projected_area < 0.60:
                return None
            if clipped.geom_type == "MultiPolygon":
                clipped = max(clipped.geoms, key=lambda part: part.area)
            if clipped.geom_type != "Polygon" or clipped.area < 1.0:
                return None
            # Clipping an OBB against the raster boundary can create 3–8
            # vertices. Persist a canonical four-corner OBB so editing,
            # reclassification and GeoJSON consumers share one geometry contract.
            clipped_obb = clipped.minimum_rotated_rectangle
            if clipped_obb.geom_type != "Polygon" or clipped_obb.area < 1.0:
                return None
            # A rotated envelope can extend beyond the clipped raster footprint.
            # Use an in-bounds axis-aligned envelope only for these edge cases.
            if not box(0, 0, width, height).covers(clipped_obb):
                clipped_obb = clipped.envelope
            if clipped_obb.area < 1.0:
                return None
            coords = np.asarray(clipped_obb.exterior.coords[:-1], dtype=float)
            if len(coords) != 4 or not np.isfinite(coords).all():
                return None
            return OBBDetection(
                polygon=tuple((float(x), float(y)) for x, y in coords),
                confidence=float(det.confidence),
                class_index=int(det.class_index),
                source_id=f"raw:{source_name}",
                source_detection_id=det.source_detection_id,
                source_detection_aliases=det.source_detection_aliases,
                view_weight=view_weight,
                source_frame_id=det.source_frame_id,
                source_frame_aliases=det.source_frame_aliases,
                consensus_frame_count=det.consensus_frame_count,
                consensus_promoted=det.consensus_promoted,
                t_max_c=det.t_max_c,
                t_min_c=det.t_min_c,
                t_mean_c=det.t_mean_c,
                t_hot_statistic_c=det.t_hot_statistic_c,
                t_ref_c=det.t_ref_c,
                delta_t_c=det.delta_t_c,
                measurement_state=det.measurement_state,
                measurement_quality=det.measurement_quality,
                raw_yolo_class_index=det.raw_yolo_class_index,
            )
        except Exception:
            logging.debug("Could not map a raw-frame detection into the orthomosaic; retaining it in image pixels.", exc_info=True)
            return None

    @staticmethod
    def _same_issue_on_map(first: OBBDetection, second: OBBDetection,
                           first_polygon: Any = None, second_polygon: Any = None,
                           *, class_agnostic: bool = False) -> bool:
        """Conservative cross-source duplicate test; close neighbouring issues remain."""
        same_cls = int(first.class_index) == int(second.class_index)
        if not same_cls and not class_agnostic:
            return False
        layout_containers = {0, 12, 13, 34}
        if not same_cls and (int(first.class_index) in layout_containers or int(second.class_index) in layout_containers):
            return False
        try:
            from shapely.geometry import Polygon
            a = first_polygon if first_polygon is not None else Polygon(first.polygon)
            b = second_polygon if second_polygon is not None else Polygon(second.polygon)
            if not a.is_valid or not b.is_valid or a.area <= 0 or b.area <= 0:
                return False
            intersection = float(a.intersection(b).area)
            if intersection <= 0:
                return False
            area_a, area_b = float(a.area), float(b.area)
            smaller = min(area_a, area_b)
            larger = max(area_a, area_b)
            union = area_a + area_b - intersection
            iou = intersection / union if union > 0 else 0.0
            overlap_of_smaller = intersection / smaller
            area_ratio = larger / smaller if smaller > 0 else float("inf")
            distance = float(a.centroid.distance(b.centroid))
            scale = float(np.sqrt(smaller))
            if not same_cls:
                return iou >= 0.25 or (overlap_of_smaller >= 0.62 and area_ratio <= 4.5 and distance <= 0.45 * scale)
            return iou >= 0.20 or (overlap_of_smaller >= 0.62 and distance <= 0.35 * scale)
        except Exception:
            logging.debug("Could not compare two candidate map polygons during cross-source fusion.", exc_info=True)
            return False

    def run_orthomosaic_with_raw_fallback(
        self,
        ortho_path: str | Path,
        raw_image_paths: list[str | Path],
        *,
        batch_id: str,
        orthomosaic_inspection=None,
        orthomosaic_error: str | None = None,
        raw_source_root: str | Path | None = None,
        anomaly_output_folder: str | Path | None = None,
        allowed_anomaly_output_root: str | Path | None = None,
        calibration_path: str | Path | None = None,
        calibration_crs: str | None = None,
    ) -> dict[str, Any]:
        """Run raw images as primary detections and use orthomosaic results as gap-fill.

        Raw frames are always inferred. Where a raw-frame detection can be securely
        registered, its map vector is authoritative. An orthomosaic vector is kept
        only when no corresponding registered raw-image vector exists. Unregistered
        raw detections remain in their source-image pixel coordinates.
        """
        if orthomosaic_error:
            info = orthomosaic_inspection
            ortho_res = AssetInferenceResult(
                asset_path=str(Path(ortho_path)), coordinate_space="image_pixels", status="decode_error",
                detections=(), tile_count=0, error=orthomosaic_error, sha256=None,
                width=getattr(info, "width", None), height=getattr(info, "height", None),
                crs=getattr(info, "crs", None), transform=getattr(info, "transform", None),
            )
        else:
            try:
                ortho_res = self.run_orthomosaic(ortho_path, inspection=orthomosaic_inspection)
            except InferenceCancelled:
                # Cancellation is a deliberate terminal request, not a fallback trigger.
                raise
            except Exception as exc:
                # A tile-read or orthomosaic-inference error must not prevent the
                # raw-image primary pass from running. Preserve valid raster
                # georeferencing so feature registration can still be attempted.
                info = orthomosaic_inspection
                has_map_reference = bool(getattr(info, "crs", None) and getattr(info, "transform", None))
                ortho_res = AssetInferenceResult(
                    asset_path=str(Path(ortho_path)),
                    coordinate_space="georeferenced" if has_map_reference else "image_pixels",
                    status="inference_error", detections=(), tile_count=0,
                    error=f"Orthomosaic inference failed; continuing with raw-image inference: {type(exc).__name__}: {exc}",
                    sha256=None, width=getattr(info, "width", None), height=getattr(info, "height", None),
                    crs=getattr(info, "crs", None), transform=getattr(info, "transform", None),
                )

        # Option 2 is now a two-source workflow, not a conditional fallback.
        self._progress(
            phase="option2_raw_pass",
            asset_current=0,
            asset_total=len(raw_image_paths),
            message=f"Option 2 orthomosaic pass complete ({len(ortho_res.detections)} detection(s)); running GPU batch inference on {len(raw_image_paths)} raw frame(s)…",
        )
        raw_results, manifest = self.run_standalone_batch(
            raw_image_paths, batch_id=batch_id, source_root=raw_source_root,
            anomaly_output_folder=anomaly_output_folder,
            allowed_anomaly_output_root=allowed_anomaly_output_root,
        )
        raw_results = [replace(result, source_type="raw_image") for result in raw_results]
        # Keep the original raw detections if a mid-registration failure invalidates
        # part of the geographic mapping; never hide them in a missing map layer.
        original_raw_results = list(raw_results)

        registration_rows: list[dict[str, Any]] = []
        mode = self.config.mode
        unmapped_raw_assets: list[AssetInferenceResult] = []
        mapped_image_detections: list[OBBDetection] = []
        registrar_error: str | None = None
        pose_summary: dict[str, Any] | None = None
        registrations_available = False
        registration_workers_used = 0

        if ortho_res.coordinate_space == "georeferenced" and ortho_res.crs and ortho_res.transform:
            try:
                from .photo_registration import OrthomosaicRegistrar
                self._progress(
                    phase="registering_raw_images",
                    asset_current=0,
                    asset_total=len(raw_results),
                    message=f"Option 2: initializing OrthomosaicRegistrar for {len(raw_results)} raw frame(s)…",
                )
                with OrthomosaicRegistrar(
                    ortho_path, target_crs=ortho_res.crs_wkt or ortho_res.crs,
                    calibration_path=calibration_path, calibration_crs=calibration_crs,
                    support_image_paths=raw_image_paths,
                ) as registrar:
                    registrations_available = True
                    # Pre-warm overview features once if any frame lacks an explicit POS record
                    registration_indices = [index for index, result in enumerate(raw_results) if result.detections]
                    if len(registration_indices) < 2:
                        registration_indices = list(range(len(raw_results)))
                    registration_total = len(registration_indices)
                    registration_workers = registration_worker_count(registration_total)
                    registration_workers_used = registration_workers
                    registrations_by_index: dict[int, Any] = {}
                    if registration_total:
                        from concurrent.futures import FIRST_COMPLETED, wait as _wait_futures

                        reg_pool = ThreadPoolExecutor(
                            max_workers=registration_workers,
                            thread_name_prefix="raw-frame-registration",
                        )
                        reg_completed_ok = False
                        reg_aligned_cnt = 0
                        max_in_flight = max(registration_workers * 3, 12)
                        try:
                            completed = 0
                            submit_cursor = 0
                            pending_futures: dict[Any, int] = {}

                            def _top_up_reg_window() -> None:
                                nonlocal submit_cursor
                                while submit_cursor < registration_total and len(pending_futures) < max_in_flight:
                                    idx_next = registration_indices[submit_cursor]
                                    submit_cursor += 1
                                    fut = reg_pool.submit(registrar.register, raw_results[idx_next].asset_path)
                                    pending_futures[fut] = idx_next

                            _top_up_reg_window()
                            while pending_futures:
                                self._check_cancelled()
                                done_set, _ = _wait_futures(
                                    pending_futures.keys(), timeout=0.25, return_when=FIRST_COMPLETED
                                )
                                if not done_set:
                                    continue
                                for future in done_set:
                                    self._check_cancelled()
                                    result_index = pending_futures.pop(future)
                                    completed += 1
                                    try:
                                        reg_out = future.result()
                                        registrations_by_index[result_index] = reg_out
                                        if getattr(reg_out, "status", None) == "registered":
                                            reg_aligned_cnt += 1
                                    except InferenceCancelled:
                                        raise
                                    except Exception as exc:
                                        from .photo_registration import ImageRegistration
                                        logging.exception("Raw-frame registration failed for %s",
                                                          raw_results[result_index].asset_path)
                                        registrations_by_index[result_index] = ImageRegistration(
                                            "unregistered", None, None, 0, 0, 0.0, None, False,
                                            f"Registration attempt failed safely: {type(exc).__name__}: {exc}",
                                        )
                                    if completed == 1 or completed == registration_total or (completed % max(1, min(10, registration_total // 8 or 1))) == 0:
                                        self._progress(
                                            phase="registering_raw_images", asset_path=raw_results[result_index].asset_path,
                                            asset_current=completed, asset_total=registration_total,
                                            message=(
                                                f"Registration {completed}/{registration_total} ({registration_workers} threads · "
                                                f"{reg_aligned_cnt} aligned, {completed - reg_aligned_cnt} skipped): "
                                                f"{Path(raw_results[result_index].asset_path).name}."
                                            ),
                                        )
                                _top_up_reg_window()
                            reg_completed_ok = True
                        finally:
                            if reg_completed_ok:
                                reg_pool.shutdown(wait=True)
                            else:
                                reg_pool.shutdown(wait=False, cancel_futures=True)
                    # Apply results to the lists in original input order. Registration
                    # completion order never affects detections, exports or review UI.
                    for result_index, result in enumerate(raw_results):
                        if not result.detections:
                            raw_results[result_index] = replace(
                                result, registration_status="not_needed_no_detections",
                                detail_only=(mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK))
                            continue
                        registration = registrations_by_index[result_index]
                        mapped_here: list[OBBDetection] = []
                        unmapped_here: list[OBBDetection] = []
                        if (registration.status == "registered" and registration.homography is not None
                                and registration.absolute_anchor_verified):
                            camera_pose = registrar.camera_pose_for(result.asset_path)
                            for detection in result.detections:
                                weight = pose_view_weight(
                                    getattr(camera_pose, "off_nadir_angle_deg", None),
                                    detection.polygon, result.width, result.height,
                                )
                                mapped = self._map_raw_detection_to_orthomosaic(
                                    detection, registration.homography, ortho_res.width or 0,
                                    ortho_res.height or 0, Path(result.asset_path).name,
                                    support_polygon=registration.support_polygon,
                                    view_weight=weight,
                                )
                                if mapped is not None:
                                    mapped_here.append(mapped)
                                elif np.isfinite(float(detection.confidence)) and float(detection.confidence) >= self._effective_conf_thresh_for_class(int(detection.class_index)):
                                    unmapped_here.append(detection)
                            mapped_image_detections.extend(mapped_here)
                        else:
                            # Low-confidence detections are only eligible for
                            # multi-view promotion after registration. A frame that
                            # cannot be registered must not leak the consensus floor
                            # into final single-frame results.
                            unmapped_here = [
                                detection for detection in result.detections
                                if np.isfinite(float(detection.confidence))
                                and float(detection.confidence) >= self._effective_conf_thresh_for_class(int(detection.class_index))
                            ]
                        any_mapped = bool(mapped_here)
                        if any_mapped:
                            display_registration_status = "registered"
                        elif registration.status == "registered":
                            display_registration_status = "registered_no_detections_inside_orthomosaic"
                        else:
                            display_registration_status = registration.status
                        raw_results[result_index] = replace(
                            result,
                            registration_status=display_registration_status,
                            registration_method=registration.method,
                            registration_inliers=registration.inliers,
                            registration_matches=registration.matches,
                            registration_inlier_ratio=registration.inlier_ratio,
                            registration_error=registration.median_reprojection_error,
                            registration_message=registration.error,
                            mapped_detection_count=len(mapped_here),
                            detections=(result.detections if any_mapped else tuple(unmapped_here)),
                            status="needs_review" if (any_mapped or unmapped_here) else "clean",
                            detail_only=any_mapped,
                            display_name=(f"Raw image evidence (mapped to primary map) — {Path(result.asset_path).name}"
                                          if any_mapped else None),
                        )
                        if any_mapped and unmapped_here:
                            unmapped_raw_assets.append(replace(
                                result, detections=tuple(unmapped_here),
                                display_name=f"Raw-only detections (outside map extent) — {Path(result.asset_path).name}",
                                source_type="raw_image_unmapped",
                                detail_only=(mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and not unmapped_here),
                                registration_status="partially_registered",
                                registration_method=registration.method,
                                registration_inliers=registration.inliers,
                                registration_matches=registration.matches,
                                registration_inlier_ratio=registration.inlier_ratio,
                                registration_error=registration.median_reprojection_error,
                                registration_message="Some image detections fell outside the orthomosaic footprint or the validated feature-support area and remain in image pixels.",
                                mapped_detection_count=len(mapped_here),
                            ))
                        from .plugins.raw_frame_registration import serialize_camera_pose_metadata
                        _pose_meta = serialize_camera_pose_metadata(registrar.camera_pose_for(result.asset_path))
                        registration_rows.append({
                            "image": result.asset_path,
                            "width": result.width,
                            "height": result.height,
                            "ortho_crs": ortho_res.crs_wkt or ortho_res.crs,
                            "ortho_transform": list(ortho_res.transform[:6]) if ortho_res.transform else None,
                            **_pose_meta,
                            "homography": (
                                [list(r) for r in registration.homography]
                                if (registration.status == "registered" and registration.homography is not None and registration.absolute_anchor_verified)
                                else None
                            ),
                            "support_polygon": (
                                [list(pt) for pt in registration.support_polygon]
                                if (registration.status == "registered" and registration.support_polygon)
                                else None
                            ),
                            "status": display_registration_status,
                            "method": registration.method,
                            "feature_engine": registration.feature_engine,
                            "fallback_chain": list(registration.fallback_chain),
                            "absolute_anchor_verified": registration.absolute_anchor_verified,
                            "relative_reconstruction_only": bool(getattr(registration, "relative_reconstruction_only", False)),
                            "triangulated_points": int(getattr(registration, "triangulated_points", 0)),
                            "reconstruction_image_count": int(getattr(registration, "reconstruction_image_count", 0)),
                            "position_hint_used": registration.pose_used,
                            "matches": registration.matches,
                            "inliers": registration.inliers,
                            "inlier_ratio": round(float(registration.inlier_ratio), 4),
                            "median_reprojection_error_px": registration.median_reprojection_error,
                            "mapped_detection_count": len(mapped_here),
                            "detection_count": len(result.detections),
                            "message": registration.error,
                        })
                    pose_summary = dict(registrar.pose_summary)
            except InferenceCancelled:
                # A cancelled inspection must never be reported as successful.
                raise
            except Exception as exc:
                registrar_error = f"Image registration failed safely: {type(exc).__name__}: {exc}"
                # Discard partial mapping if registration fails mid-execution.
                registrations_available = False
                mapped_image_detections.clear()
                unmapped_raw_assets.clear()
                registration_rows.clear()
                pose_summary = None
                raw_results = original_raw_results

        if not registrations_available:
            for result_index, result in enumerate(raw_results):
                if result.detections:
                    message = registrar_error or "A georeferenced orthomosaic is not available for image registration."
                    accepted_detections = tuple(
                        item for item in result.detections
                        if np.isfinite(float(item.confidence)) and float(item.confidence) >= self._effective_conf_thresh_for_class(int(item.class_index))
                    )
                    raw_results[result_index] = replace(
                        result, detections=accepted_detections,
                        status="needs_review" if accepted_detections else "clean",
                        registration_status="unavailable", registration_message=message,
                        detail_only=(mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and not accepted_detections))
                    registration_rows.append({"image": result.asset_path, "status": "unavailable",
                                              "message": message, "detection_count": len(result.detections),
                                              "mapped_detection_count": 0})
                elif result.registration_status is None:
                    raw_results[result_index] = replace(result, registration_status="not_needed_no_detections")

        # Filter undersized mapped raw detections against configured module dimensions (if enabled)
        # before cross-frame deduplication so a partial sliver never suppresses a full-module observation.
        pre_size_mapped_ids = {
            str(d.source_detection_id) for d in mapped_image_detections if d.source_detection_id
        }
        if (
            self.config.use_module_dimensions
            and self.config.module_dimensions
            and ortho_res.coordinate_space == "georeferenced"
            and (ortho_res.crs_wkt or ortho_res.crs)
            and ortho_res.transform
        ):
            opt2_px_to_m = _pixel_to_local_metres_matrix(
                ortho_res.transform, ortho_res.crs_wkt or ortho_res.crs, ortho_res.width, ortho_res.height
            )
            if opt2_px_to_m is not None:
                mapped_image_detections = filter_detections_by_module_dimensions(
                    mapped_image_detections,
                    self.config.module_dimensions,
                    pixel_to_metres_matrix=opt2_px_to_m,
                    include_multi_module_classes=True,
                    min_ratio=self.config.module_min_size_ratio,
                )

        # Deduplicate overlapping raw-frame observations before consulting ortho vectors.
        try:
            primary_image = deduplicate_tile_detections(
                mapped_image_detections, iou_threshold=0.20, center_distance_ratio=0.45,
                class_agnostic=self.config.class_agnostic_nms,
                ground_transform=ortho_res.transform if ortho_res.coordinate_space == "georeferenced" and ortho_res.crs else None)
        except Exception as exc:
            logging.exception("Cross-frame raw-image deduplication failed; refusing to emit duplicate map detections")
            raise InferenceError(
                f"Cross-frame raw-image deduplication failed: {type(exc).__name__}: {exc}"
            ) from exc

        registered_frame_records_early = [
            row for row in registration_rows if row.get("homography") and row.get("width") and row.get("height")
        ]
        # Surrounding-image active cross-check: if an issue was detected in only 1 or 2 frames,
        # check the other overlapping registered frames covering that module!
        surrounding_injected_by_path: dict[str, list[OBBDetection]] = {}
        if bool(self.config.multi_view_verification) and registered_frame_records_early:
            from .radiometry import is_mechanical_zero_class, measure_raw_frame_temperatures
            raw_by_path = {str(Path(r.asset_path)): r for r in original_raw_results}
            upgraded_primary: list[OBBDetection] = []
            for det in primary_image:
                cur_frames = {str(v).strip() for v in det.source_frame_aliases if str(v).strip()}
                if det.source_frame_id:
                    cur_frames.add(str(det.source_frame_id).strip())
                _, cand_markers = project_ortho_box_to_nearest_raw_frames(
                    det.polygon, registered_frame_records_early, top_k=8
                )
                inside_markers = [m for m in cand_markers if m.get("inside_frame") and m.get("image_path")]
                if len(cur_frames) < int(self.config.multi_view_consensus_min_frames) and len(inside_markers) > len(cur_frames):
                    extra_aliases = list(det.source_frame_aliases)
                    extra_det_aliases = list(det.source_detection_aliases)
                    for m in inside_markers:
                        if len(cur_frames) >= int(self.config.multi_view_consensus_min_frames):
                            break
                        r_path = str(Path(str(m["image_path"])))
                        f_key = hashlib.sha256(str(Path(r_path).resolve()).casefold().encode("utf-8")).hexdigest()[:16]
                        if f_key in cur_frames:
                            continue
                        poly_px = m.get("polygon_px") or []
                        if len(poly_px) != 4:
                            continue
                        # Check 1: sub-threshold raw candidate in that surrounding frame
                        r_res = raw_by_path.get(r_path)
                        confirmed_in_neighbor = False
                        if r_res and r_res.detections:
                            p_arr = np.asarray(poly_px, dtype=float)
                            c_arr = p_arr.mean(axis=0)
                            diag = max(12.0, float(np.linalg.norm(p_arr.max(axis=0) - p_arr.min(axis=0))))
                            for r_det in r_res.detections:
                                if r_det.class_index == det.class_index:
                                    rc = np.asarray(r_det.polygon, dtype=float).mean(axis=0)
                                    if float(np.linalg.norm(c_arr - rc)) <= 0.70 * diag:
                                        confirmed_in_neighbor = True
                                        break
                        # Check 2: calibrated radiometric confirmation at the exact projected module spot
                        if not confirmed_in_neighbor and not is_mechanical_zero_class(det.class_index) and float(det.confidence) >= self.config.conf_thresh:
                            try:
                                tm_chk = measure_raw_frame_temperatures(
                                    r_path, [{"class_index": det.class_index, "polygon_px": poly_px}]
                                )
                                if tm_chk and tm_chk[0] and (tm_chk[0].get("delta_t_c") or 0.0) >= 3.5:
                                    confirmed_in_neighbor = True
                            except Exception:
                                logging.getLogger(__name__).debug("Non-fatal fallback at line 3333", exc_info=True)
                        if confirmed_in_neighbor:
                            cur_frames.add(f_key)
                            extra_aliases.append(f_key)
                            inj_id = f"{f_key}-mv{len(extra_det_aliases) + 1:04d}"
                            extra_det_aliases.append(inj_id)
                            surrounding_injected_by_path.setdefault(r_path, []).append(
                                replace(
                                    det,
                                    polygon=tuple((float(pt[0]), float(pt[1])) for pt in poly_px),
                                    source_id=f"raw:{Path(r_path).name}",
                                    source_frame_id=f_key,
                                    source_detection_id=inj_id,
                                    consensus_promoted=True,
                                )
                            )
                    det = replace(
                        det,
                        source_frame_aliases=tuple(sorted(set(extra_aliases))),
                        source_detection_aliases=tuple(sorted(set(extra_det_aliases))),
                    )
                upgraded_primary.append(det)
            primary_image = upgraded_primary

        def _covering_registered_count(d_obj: OBBDetection) -> int:
            if not registered_frame_records_early:
                return 1
            _, all_m = project_ortho_box_to_nearest_raw_frames(
                d_obj.polygon, registered_frame_records_early, top_k=max(4, int(self.config.multi_view_consensus_min_frames) + 1)
            )
            cnt = sum(1 for m in all_m if m.get("inside_frame"))
            return max(1, cnt)

        hybrid_triangulation_summary: dict[str, Any] | None = None
        if self.config.hybrid_missed_defect_pipeline:
            from .hybrid_pipeline import run_pass2_and_triangulation

            pass1_high = [d for d in primary_image if float(d.confidence) >= self.config.conf_thresh]
            pass2_low = [d for d in primary_image if float(d.confidence) < self.config.conf_thresh]
            self._progress(
                phase="hybrid_triangulation",
                asset_current=len(raw_results),
                asset_total=len(raw_results),
                message=f"Option 2 Pass-2 & triangulation: {len(pass1_high)} primary + {len(pass2_low)} low-conf candidate(s)…",
            )
            _p2_rgb_cache: dict[str, np.ndarray] = {}

            def _redetect_single_frame_neighbor(img_path_str: str, poly_px_list: list[list[float]], floor_val: float) -> list[OBBDetection]:
                try:
                    rgb_arr = _p2_rgb_cache.get(img_path_str)
                    if rgb_arr is None:
                        _asset_p, _inf_p, rgb_arr, _err_p = self._prepare_full_image(
                            img_path_str,
                            self.multiband_profile,
                            thermal_contrast_normalization=self.config.thermal_contrast_normalization,
                            thermal_contrast_method="clahe" if self.config.thermal_contrast_method == "none" else self.config.thermal_contrast_method,
                            thermal_contrast_tables_only=False,
                            force_grayscale=bool(self.config.force_grayscale),
                        )
                        if rgb_arr is None:
                            return []
                        if len(_p2_rgb_cache) >= 16:
                            _p2_rgb_cache.pop(next(iter(_p2_rgb_cache)))
                        _p2_rgb_cache[img_path_str] = rgb_arr
                    xs_p = [float(pt[0]) for pt in poly_px_list]
                    ys_p = [float(pt[1]) for pt in poly_px_list]
                    ih_p, iw_p = rgb_arr.shape[:2]
                    cx_p, cy_p = 0.5 * (min(xs_p) + max(xs_p)), 0.5 * (min(ys_p) + max(ys_p))
                    win_side = min(iw_p, ih_p, min(1024, max(320, int(max(max(xs_p) - min(xs_p), max(ys_p) - min(ys_p)) * 6))))
                    x0_c = max(0, min(max(0, iw_p - win_side), int(round(cx_p - 0.5 * win_side))))
                    y0_c = max(0, min(max(0, ih_p - win_side), int(round(cy_p - 0.5 * win_side))))
                    x1_c = min(iw_p, x0_c + win_side)
                    y1_c = min(ih_p, y0_c + win_side)
                    crop_rgb = rgb_arr[y0_c:y1_c, x0_c:x1_c]
                    if crop_rgb.size == 0:
                        return []
                    if self.raw_batch_detector_fn is not None:
                        res_b = self.raw_batch_detector_fn([crop_rgb], floor_val)
                        c_dets = list(res_b[0]) if res_b else []
                    else:
                        c_dets = [d for d in self.detector_fn(crop_rgb) if float(d.confidence) >= floor_val]
                    target_c = np.array([cx_p - x0_c, cy_p - y0_c], dtype=float)
                    tol = max(24.0, 0.85 * max(max(xs_p) - min(xs_p), max(ys_p) - min(ys_p)))
                    layout_ids = {0, 12, 13, 34}
                    return [
                        d for d in c_dets
                        if int(d.class_index) not in layout_ids
                        and np.isfinite(float(d.confidence))
                        and float(d.confidence) >= floor_val
                        and float(np.linalg.norm(np.asarray(d.polygon, dtype=float).mean(axis=0) - target_c)) <= tol
                    ]
                except InferenceCancelled:
                    raise
                except Exception:
                    logging.getLogger(__name__).debug("Single-frame neighbor redetection failed for %s", img_path_str, exc_info=True)
                    return []

            raw_lookup = {str(Path(r.asset_path)): r for r in original_raw_results}
            primary_image, triage_map, hybrid_triangulation_summary = run_pass2_and_triangulation(
                primary_detections=pass1_high,
                pass2_candidates=pass2_low,
                registered_frames=registered_frame_records_early,
                raw_results_by_path=raw_lookup,
                conf_thresh=self.config.conf_thresh,
                pass2_conf_floor=self.config.pass2_conf_floor,
                pass2_min_delta_t_c=self.config.pass2_min_delta_t_c,
                redetect_crop_fn=_redetect_single_frame_neighbor,
            )
            if isinstance(hybrid_triangulation_summary, dict) and isinstance(triage_map, dict):
                hybrid_triangulation_summary["triage_map"] = triage_map
                hybrid_triangulation_summary["triage_count"] = len(triage_map)
            consensus_promoted_count = int(hybrid_triangulation_summary.get("pass2_recovered_count", 0))
        else:
            primary_image, consensus_promoted_count = apply_multiview_consensus(
                primary_image,
                confidence_threshold=self.config.conf_thresh,
                minimum_frames=self.config.multi_view_consensus_min_frames,
                strict_verification=bool(self.config.multi_view_verification),
                boost_confidence=bool(self.config.multi_view_verification),
                covering_frames_fn=_covering_registered_count if bool(self.config.multi_view_verification) else None,
            )

        retained_ortho: list[OBBDetection] = []
        suppressed_ortho = 0
        if ortho_res.coordinate_space == "georeferenced":
            # Compare registered raw and orthomosaic detections in the same
            # native ground coordinate system, without changing exported pixels.
            from shapely.affinity import affine_transform
            transform = ortho_res.transform
            def ground_polygon(item):
                polygon = _valid_polygon(item.polygon)
                if polygon is None or transform is None:
                    return polygon
                a, b, _, d, e, _ = transform[:6]
                return affine_transform(polygon, [a, b, d, e, 0, 0])
            image_polygons = [ground_polygon(item) for item in primary_image]
            tree, identity_map, wkb_map, tree_indices = _spatial_index(image_polygons)
            for detection in ortho_res.detections:
                ortho_polygon = ground_polygon(detection)
                candidate_indexes = (
                    _spatial_candidates(tree, identity_map, wkb_map, tree_indices,
                                        ortho_polygon, len(primary_image))
                    if ortho_polygon is not None else set()
                )
                duplicate = any(
                    self._same_issue_on_map(
                        detection, primary_image[index], ortho_polygon, image_polygons[index],
                        class_agnostic=self.config.class_agnostic_nms,
                    )
                    for index in sorted(candidate_indexes)
                    if image_polygons[index] is not None
                )
                if duplicate:
                    suppressed_ortho += 1
                else:
                    retained_ortho.append(replace(detection, source_id="orthomosaic_gap_fill"))

        from .radiometry import (
            is_mechanical_zero_class,
            mechanical_zero_measurement,
            measure_raw_frame_temperatures,
            reconcile_multiframe_glare_temperatures,
        )
        registered_frame_records = [row for row in registration_rows if row.get("homography") and row.get("width") and row.get("height")]
        enriched_fused: list[OBBDetection] = []
        # Measure across BOTH nearest raw frames per detection so view-dependent sun glare is filtered out!
        per_raw_image_queries: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        post_fused = list(primary_image) + list(retained_ortho)
        if len(post_fused) >= 2:
            post_fused = deduplicate_tile_detections(
                post_fused,
                iou_threshold=self.config.iou_thresh,
                class_agnostic=self.config.class_agnostic_nms,
                ground_transform=ortho_res.transform if ortho_res.coordinate_space == "georeferenced" and ortho_res.crs else None,
            )
        for det in post_fused:
            pref_names: set[str] = set()
            if det.source_id and str(det.source_id).startswith("raw:"):
                pref_names.add(str(det.source_id).split("raw:", 1)[1])
            near_paths, near_markers = project_ortho_box_to_nearest_raw_frames(
                det.polygon,
                registered_frame_records,
                preferred_image_names=pref_names,
                top_k=4,
                ortho_transform=ortho_res.transform if ortho_res.coordinate_space == "georeferenced" else None,
                ortho_crs=(ortho_res.crs_wkt or ortho_res.crs) if ortho_res.coordinate_space == "georeferenced" else None,
            )
            det_updated = replace(det, nearest_raw_images=near_paths, raw_image_markers=near_markers)
            if is_mechanical_zero_class(det_updated.class_index):
                det_updated = replace(det_updated, **mechanical_zero_measurement())
                enriched_fused.append(det_updated)
                continue
            idx_in_fused = len(enriched_fused)
            enriched_fused.append(det_updated)
            for m in near_markers:
                if m.get("inside_frame") and m.get("image_path") and m.get("polygon_px"):
                    per_raw_image_queries.setdefault(str(m["image_path"]), []).append(
                        (idx_in_fused, {"class_index": det_updated.class_index, "polygon_px": m["polygon_px"]})
                    )
        if per_raw_image_queries:
            self._progress(
                phase="fusing_option2_results",
                asset_current=len(raw_results),
                asset_total=len(raw_results),
                message=f"Option 2 fusion & glare-filtered radiometry across {len(per_raw_image_queries)} registered raw frame(s) ({len(enriched_fused)} fused detection(s))…",
            )
            collected_by_fused: dict[int, list[dict[str, object]]] = {}
            try:
                query_entries = list(per_raw_image_queries.items())
                rad_workers = min(len(query_entries), max(1, min(8, int(self.config.raw_workers))))

                def _measure_projected_entry(entry: tuple[str, list[tuple[int, dict[str, Any]]]]):
                    r_img_path, items_for_img = entry
                    pseudo_dets = [q_dict for _, q_dict in items_for_img]
                    return items_for_img, measure_raw_frame_temperatures(r_img_path, pseudo_dets, include_traceability=True)

                if rad_workers <= 1:
                    measured_batches = [_measure_projected_entry(entry) for entry in query_entries]
                else:
                    with ThreadPoolExecutor(max_workers=rad_workers, thread_name_prefix="opt2-glare-rad") as rad_pool:
                        measured_batches = list(rad_pool.map(_measure_projected_entry, query_entries))

                uncal_by_fused: dict[int, dict[str, object]] = {}
                for items_for_img, t_list in measured_batches:
                    if len(t_list) == len(items_for_img):
                        for (f_idx, _), tm in zip(items_for_img, t_list):
                            if tm and tm.get("t_max_c") is not None:
                                collected_by_fused.setdefault(f_idx, []).append(tm)
                            elif tm and tm.get("radiometric_traceability") is not None and f_idx not in uncal_by_fused:
                                uncal_by_fused[f_idx] = tm
                for f_idx, tm_views in collected_by_fused.items():
                    reconciled = reconcile_multiframe_glare_temperatures(tm_views)
                    if reconciled:
                        enriched_fused[f_idx] = replace(
                            enriched_fused[f_idx],
                            **{k: v for k, v in reconciled.items() if hasattr(enriched_fused[f_idx], k)},
                        )
                for f_idx, uncal_tm in uncal_by_fused.items():
                    if f_idx not in collected_by_fused and enriched_fused[f_idx].t_max_c is None:
                        enriched_fused[f_idx] = replace(
                            enriched_fused[f_idx],
                            measurement_state="unavailable",
                            measurement_quality=str(uncal_tm.get("measurement_quality") or "unavailable"),
                            radiometric_traceability=uncal_tm.get("radiometric_traceability"),  # type: ignore[arg-type]
                        )
            except Exception:
                logging.debug("Multi-view glare-filtered raw temperature projection skipped safely", exc_info=True)

        if self.config.reflectance_map_path and enriched_fused:
            unmeasured_indices = [
                idx_u for idx_u, d_u in enumerate(enriched_fused)
                if d_u.t_max_c is None and not is_mechanical_zero_class(d_u.class_index)
            ]
            if unmeasured_indices:
                try:
                    from .radiometry import measure_reflectance_map_temperatures
                    refl_fallback = measure_reflectance_map_temperatures(
                        self.config.reflectance_map_path,
                        [enriched_fused[idx_u] for idx_u in unmeasured_indices],
                        ortho_transform=ortho_res.transform,
                        ortho_crs=ortho_res.crs_wkt or ortho_res.crs,
                        ortho_width=ortho_res.width,
                        ortho_height=ortho_res.height,
                    )
                    for idx_u, tm_u in zip(unmeasured_indices, refl_fallback):
                        if tm_u and tm_u.get("t_max_c") is not None:
                            enriched_fused[idx_u] = replace(
                                enriched_fused[idx_u],
                                **{k: v for k, v in tm_u.items() if hasattr(enriched_fused[idx_u], k)},
                            )
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback at line 3563", exc_info=True)
        fused_detections = tuple(enriched_fused)
        primary_map = None
        if ortho_res.coordinate_space == "georeferenced":
            primary_map = replace(
                ortho_res, status="needs_review" if fused_detections else ortho_res.status,
                detections=fused_detections, source_type="primary_map",
                display_name=f"Option 2 primary map — {Path(ortho_path).name}", detail_only=False,
            )

        mapped_count = len(primary_image)
        unmapped_raw_count = (
            sum(len(result.detections) for result in raw_results if result.detections and not result.detail_only)
            + sum(len(result.detections) for result in unmapped_raw_assets)
        )
        # Preserve every full-frame source result before removing mapped image
        # previews from the ordinary review layer. The image-coordinate archive
        # needs the original pixel polygons; map-layer polygons cannot be
        # transformed back reliably after registration and deduplication.
        mapped_source_ids: set[str] = pre_size_mapped_ids | {
            str(d.source_detection_id) for d in mapped_image_detections if d.source_detection_id
        }
        accepted_source_ids: set[str] = set()
        for detection in primary_image:
            if detection.source_detection_id:
                accepted_source_ids.add(detection.source_detection_id)
            accepted_source_ids.update(detection.source_detection_aliases)
        strict_mv = bool(
            self.config.multi_view_verification
            or self.config.class_agnostic_nms
            or (self.config.use_module_dimensions and self.config.module_dimensions)
        )
        raw_image_results = [
            replace(result, detections=tuple([
                *(
                    detection for detection in result.detections
                    if np.isfinite(float(detection.confidence)) and (
                        (detection.source_detection_id in accepted_source_ids)
                        if (strict_mv and detection.source_detection_id and detection.source_detection_id in mapped_source_ids)
                        else (
                            float(detection.confidence) >= self.config.conf_thresh
                            or (detection.source_detection_id and detection.source_detection_id in accepted_source_ids)
                        )
                    )
                ),
                *(
                    inj for inj in surrounding_injected_by_path.get(str(Path(result.asset_path)), ())
                    if inj.source_detection_id in accepted_source_ids
                ),
            ]))
            for result in raw_results
        ]

        # Mapped raw detections now exist only once on the primary map review
        # layer. Remove their duplicate preview from the ordinary editable
        # result list, but retain the source-frame records separately for export.
        raw_results = [result for result in raw_results if not result.detail_only]
        raw_results.extend(unmapped_raw_assets)
        from .thermal_contrast import active_profile_name
        manifest["thermal_contrast_profile"] = active_profile_name()
        manifest["option2_source_priority"] = "raw_image_primary_orthomosaic_gap_fill"
        manifest["raw_image_count"] = len(raw_image_paths)
        manifest["image_registration"] = {
            "calibration_input": str(calibration_path) if calibration_path else None,
            "camera_pose_summary": pose_summary,
            "registration_workers": registration_workers_used,
            "registration_attempts": registration_rows,
            "registered_image_count": sum(1 for row in registration_rows if row.get("status") == "registered"),
            "registered_without_map_detections_count": sum(1 for row in registration_rows if row.get("status") == "registered_no_detections_inside_orthomosaic"),
            "unregistered_image_count": sum(1 for row in registration_rows if str(row.get("status", "")).startswith("unregistered") or row.get("status") == "unavailable"),
            "mapped_raw_detection_count_before_deduplication": len(mapped_image_detections),
            "mapped_raw_detection_count_in_primary_layer": mapped_count,
            "multi_view_consensus_promoted_count": consensus_promoted_count,
            "multi_view_consensus_min_frames": self.config.multi_view_consensus_min_frames,
            "raw_consensus_confidence_floor": self.config.raw_consensus_floor,
            "orthomosaic_gap_fill_count": len(retained_ortho),
            "orthomosaic_duplicates_suppressed": suppressed_ortho,
            "unmapped_raw_detection_count": unmapped_raw_count,
            "registration_warning": registrar_error,
        }
        return {
            "mode": InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK.value,
            "raw_images_always_processed": True,
            "used_fallback": bool(orthomosaic_error or ortho_res.status in {"decode_error", "inference_error"}),
            "orthomosaic": ortho_res,
            "primary_map": primary_map,
            "raw_batch": {"results": raw_results, "image_results": raw_image_results, "manifest": manifest},
            "registration": manifest["image_registration"],
            "mapped_raw_detection_count": mapped_count,
            "orthomosaic_gap_fill_count": len(retained_ortho),
            "orthomosaic_duplicates_suppressed": suppressed_ortho,
            "unmapped_raw_detection_count": unmapped_raw_count,
            "hybrid_triangulation": hybrid_triangulation_summary,
        }

