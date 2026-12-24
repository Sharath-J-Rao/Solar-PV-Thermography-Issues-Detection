"""Regression & speedup guards for v2.9.68.7 (cp0093) — HR-93 Option 2 Fast Registration."""
from __future__ import annotations

import numpy as np
from pathlib import Path

from thermoai.plugins import raw_frame_registration as rfr


def test_hr93_match_homography_extracts_ortho_sift_once_and_reuses_lg_cache_across_rotations() -> None:
    rng = np.random.default_rng(93)
    raw = rng.integers(20, 230, size=(120, 160, 3), dtype=np.uint8)
    ortho = rng.integers(20, 230, size=(180, 180, 3), dtype=np.uint8)

    ortho_sift_calls = 0
    lg_cache_ids: list[int] = []
    orig_extract = rfr._extract_sift_features
    orig_lg = rfr._lightglue_correspondences

    def _counting_extract(rgb: np.ndarray, **kw):
        nonlocal ortho_sift_calls
        if rgb.shape == ortho.shape and np.array_equal(rgb, ortho):
            ortho_sift_calls += 1
        return orig_extract(rgb, **kw)

    def _counting_lg(r_img: np.ndarray, o_img: np.ndarray, *, ortho_lg_cache=None):
        assert ortho_lg_cache is not None
        lg_cache_ids.append(id(ortho_lg_cache))
        ortho_lg_cache["populated"] = True
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), {"matches": 0, "reason": "none"}

    rfr._extract_sift_features = _counting_extract
    rfr._lightglue_correspondences = _counting_lg
    try:
        H, meta = rfr._match_homography(raw, ortho, allow_pycolmap=False)
        assert H is None
        assert ortho_sift_calls == 1, f"Expected 1 ortho SIFT call, got {ortho_sift_calls}"
        assert len(lg_cache_ids) >= 3
        assert len(set(lg_cache_ids)) == 1
    finally:
        rfr._extract_sift_features = orig_extract
        rfr._lightglue_correspondences = orig_lg


def test_hr93_registrar_crop_cache_reuses_overlapping_crops_and_skips_overview_when_pose_inside_bounds() -> None:
    import threading

    inst = object.__new__(rfr.OrthomosaicRegistrar)
    inst.width = 10000
    inst.height = 10000
    inst.local_search_radius = 2048
    inst.support_image_paths = ()
    inst._crop_cache = {}
    inst._crop_cache_lock = threading.Lock()
    inst._overview_lg_cache = {}
    inst._batch_allow_pycolmap = False

    read_calls = 0

    def _fake_read_raster(x0, y0, w, h, max_dim):
        nonlocal read_calls
        read_calls += 1
        arr = np.zeros((64, 64, 3), dtype=np.uint8)
        return arr, float(w) / 64.0, float(h) / 64.0

    inst._read_raster = _fake_read_raster
    e1 = inst._get_cached_crop_and_features(1024, 1024, 4096, 4096, 1280)
    e2 = inst._get_cached_crop_and_features(1024, 1024, 4096, 4096, 1280)
    assert read_calls == 1
    assert e1 is e2

    overview_called = False

    def _fail_if_overview():
        nonlocal overview_called
        overview_called = True
        raise AssertionError("Overview fallback must be skipped when GPS/POS pose_pixel is inside ortho bounds!")

    inst._overview_image = _fail_if_overview
    inst._read_raw = staticmethod(lambda p, max_dim=1600: (np.zeros((64, 80, 3), dtype=np.uint8), 80, 64, 1.0, 1.0))
    inst.camera_pose_for = lambda p: rfr.CameraPose(image_name="f.jpg", x=5000.0, y=5000.0, yaw=0.0, source_file=None)
    inst._camera_pixel = lambda pose: (5000.0, 5000.0)
    inst._pose_summary_lock = threading.Lock()
    inst.pose_summary = {"matched_pose_records": 0}

    orig_mh = rfr._match_homography
    rfr._match_homography = lambda *a, **k: (None, {"matches": 0, "inliers": 0, "inlier_ratio": 0.0, "reason": "no_match"})
    try:
        reg = inst.register(Path("frame_01.jpg"))
        assert reg.status == "unregistered"
        assert overview_called is False
    finally:
        rfr._match_homography = orig_mh
