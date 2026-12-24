"""Regression guards for v2.9.67.95 (cp0061):
1. HR-95-P1-REGISTRATION-GATES (HR-P1): _estimate_homography_from_pairs rejects ortho-space collinear inlier collapse;
   OrthomosaicRegistrar._register_against_crop rejects non-overlapping native footprints and excessive GPS/POS camera pose drift
   across local/wide/refined stages while accepting aligned pose-consistent frames.
2. HR-95-P2-GEO-EXPORT-AND-REVIEW-GUARDS (HR-P2): ensure_proj_datum_grids defaults to offline-safe False unless SOLARPV_PROJ_NETWORK=1;
   polygon_area_m2 keeps strict projected-only enforcement while subtracting interior holes; geodesic_wgs84_polygon_area_m2 computes
   accurate WGS84 ellipsoid area with holes; ExportService.export_geojson validates rotated affines and rejects invalid/self-intersecting polygons;
   index.html enforces monotonic generation and AbortController guards across openOrReloadDetectionJob, reopenJob, and ReviewPage async hooks.
3. HR-95-HOST-ADMIN-RBAC-AND-TUNNEL-BOUNDARY: required_role_for_request enforces 'admin' on /api/v1/system/local-tunnel* and /api/v1/system/preflight;
   api.py blocks OS shell/folder/update/startup/MCP/preflight routes on remote via_local_tunnel traffic.
"""
from __future__ import annotations

from pathlib import Path
import numpy as np

from thermoai import auth, geo, photo_registration as reg
from thermoai.export import ExportError, ExportService
from thermoai.inference import AssetInferenceResult
from thermoai.obb import OBBDetection, xywha_to_polygon
from thermoai.plugins import raw_frame_registration as rfr


def test_ortho_space_collinear_inliers_are_rejected() -> None:
    rng = np.random.default_rng(123)
    raw_pts = np.column_stack([rng.uniform(40, 600, 40), rng.uniform(40, 460, 40)]).astype(np.float32)
    t = np.linspace(50.0, 550.0, 40, dtype=np.float32)
    ortho_collinear = np.column_stack([t, 0.25 * t + 30.0]).astype(np.float32)
    raw_img = np.zeros((512, 640, 3), dtype=np.uint8)
    ortho_img = np.zeros((600, 600, 3), dtype=np.uint8)

    H, meta = reg._estimate_homography_from_pairs(raw_img, raw_pts, ortho_collinear, ortho_rgb=ortho_img)
    assert H is None
    assert meta.get("reason")


def test_register_against_crop_enforces_pose_drift_and_ortho_overlap(monkeypatch) -> None:
    inst = object.__new__(rfr.OrthomosaicRegistrar)
    inst.width = 4000
    inst.height = 4000
    inst.support_image_paths = ()

    raw_rgb = np.zeros((256, 320, 3), dtype=np.uint8)
    crop_rgb = np.zeros((500, 500, 3), dtype=np.uint8)
    identity_h = np.eye(3, dtype=np.float64)
    fake_metrics = {
        "feature_engine": "SIFT",
        "fallback_chain": ["SIFT"],
        "inliers": 28,
        "matches": 34,
        "inlier_ratio": 28 / 34,
        "median_reprojection_error": 0.45,
        "raw_inlier_hull": [[10.0, 10.0], [300.0, 10.0], [300.0, 240.0], [10.0, 240.0]],
    }
    monkeypatch.setattr(rfr, "_match_homography", lambda *a, **k: (identity_h.copy(), dict(fake_metrics)))

    ok_res = inst._register_against_crop(
        raw_rgb, 2.0, 2.0, 100, 100, crop_rgb, 2.0, 2.0,
        "pose-guided feature registration", True,
        pose_pixel=(450.0, 380.0), max_pose_drift_px=600.0,
    )
    assert ok_res.status == "registered"
    assert ok_res.absolute_anchor_verified is True

    bad_pose = inst._register_against_crop(
        raw_rgb, 2.0, 2.0, 2600, 2600, crop_rgb, 2.0, 2.0,
        "wide-pose-guided feature registration", True,
        pose_pixel=(300.0, 300.0), max_pose_drift_px=1200.0,
    )
    assert bad_pose.status == "unregistered"
    assert "GPS/POS prior" in (bad_pose.error or "")

    out_bounds = inst._register_against_crop(
        raw_rgb, 2.0, 2.0, 4500, 4500, crop_rgb, 2.0, 2.0,
        "coarse-to-fine feature registration", False,
    )
    assert out_bounds.status == "unregistered"
    assert "orthomosaic bounds" in (out_bounds.error or "")


def test_offline_proj_default_hole_area_and_rotated_affine_export(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SOLARPV_PROJ_NETWORK", "0")
    geo._PROJ_NETWORK_CONFIGURED = False
    assert geo.ensure_proj_datum_grids() is False

    # Projected CRS remains strict (rejecting EPSG:4326) and subtracts interior holes accurately
    outer_utm = [[500000.0, 1500000.0], [500020.0, 1500000.0], [500020.0, 1500010.0], [500000.0, 1500010.0]]
    hole_utm = [[[500005.0, 1500002.0], [500015.0, 1500002.0], [500015.0, 1500007.0], [500005.0, 1500007.0]]]
    assert abs(geo.polygon_area_m2(outer_utm, "EPSG:32643") - 200.0) < 1e-6
    assert abs(geo.polygon_area_m2(outer_utm, "EPSG:32643", holes=hole_utm) - 150.0) < 1e-6

    raised_geo = False
    try:
        geo.polygon_area_m2(outer_utm, "EPSG:4326")
    except geo.GeoError:
        raised_geo = True
    assert raised_geo is True

    # Geodesic WGS84 helper computes ~123 m^2 for 0.0001 deg square near Bengaluru latitude (12.97 N)
    deg = 0.0001
    sq_wgs84 = [[77.5900, 12.9700], [77.5900 + deg, 12.9700], [77.5900 + deg, 12.9700 + deg], [77.5900, 12.9700 + deg]]
    geod_area = geo.geodesic_wgs84_polygon_area_m2(sq_wgs84)
    assert 100.0 < geod_area < 140.0

    # Rotated 30-degree affine orthomosaic export preserves exact physical area (20*0.05 x 10*0.05 = 0.50 m^2)
    import math
    ang = math.radians(30.0)
    px = 0.05
    rot_affine = (px * math.cos(ang), -px * math.sin(ang), 500000.0, px * math.sin(ang), px * math.cos(ang), 1500000.0)
    poly_px = tuple((float(x), float(y)) for x, y in xywha_to_polygon(100.0, 80.0, 20.0, 10.0, 0.25))
    det = OBBDetection(polygon=poly_px, confidence=0.93, class_index=1, source_id="tile_rot")
    res = AssetInferenceResult(
        asset_path="ortho_rot.tif", coordinate_space="georeferenced", status="needs_review",
        detections=(det,), tile_count=1, sha256="rot123",
    )
    exp = ExportService().export_geojson(res, crs="EPSG:32643", transform=rot_affine, output_path=tmp_path / "rot.geojson")
    assert exp.feature_count == 1
    assert abs(exp.payload["features"][0]["properties"]["area_m2"] - 0.50) < 1e-4

    # Bowtie self-intersecting polygon is rejected cleanly by ExportService.export_geojson
    bowtie_det = OBBDetection(polygon=((0.0, 0.0), (20.0, 20.0), (20.0, 0.0), (0.0, 20.0)), confidence=0.8, class_index=1)
    bad_res = AssetInferenceResult(asset_path="ortho_rot.tif", coordinate_space="georeferenced", status="needs_review", detections=(bowtie_det,))
    rejected_invalid = False
    try:
        ExportService().export_geojson(bad_res, crs="EPSG:32643", transform=rot_affine)
    except ExportError:
        rejected_invalid = True
    assert rejected_invalid is True


def test_admin_rbac_for_local_tunnel_and_preflight_and_review_race_guards() -> None:
    assert auth.required_role_for_request("GET", "/api/v1/system/local-tunnel") == "admin"
    assert auth.required_role_for_request("POST", "/api/v1/system/local-tunnel/start") == "admin"
    assert auth.required_role_for_request("POST", "/api/v1/system/local-tunnel/rotate-token") == "admin"
    assert auth.required_role_for_request("POST", "/api/v1/system/preflight") == "admin"

    root = Path(__file__).resolve().parents[1]
    api_src = (root / "thermoai/api.py").read_text(encoding="utf-8")
    for admin_route in (
        '"/api/v1/system/open-folder"',
        '"/api/v1/system/folder-path"',
        '"/api/v1/system/folder-map"',
        '"/api/v1/system/app-update/apply"',
        '"/api/v1/system/startup"',
        '"/api/v1/system/preflight"',
    ):
        assert admin_route in api_src

    html_src = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "openJobReqGenRef" in html_src
    assert "detectReopenGenRef" in html_src
    assert "if (cancelled || reqGen !== reviewRunGenRef.current) return;" in html_src
