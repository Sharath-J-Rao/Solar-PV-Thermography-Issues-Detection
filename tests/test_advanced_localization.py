from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from thermoai import photo_registration as registration


def _points(width=1600, height=1200, count=240, seed=7):
    rng = np.random.default_rng(seed)
    raw = np.column_stack((rng.uniform(20, width - 20, count),
                           rng.uniform(20, height - 20, count))).astype(np.float32)
    ortho = raw + np.array([31.0, 17.0], dtype=np.float32)
    return raw, ortho


def test_shared_homography_gate_accepts_wide_spread_tie_points():
    raw_points, ortho_points = _points()
    rgb = np.zeros((1200, 1600, 3), dtype=np.uint8)
    homography, metrics = registration._estimate_homography_from_pairs(rgb, raw_points, ortho_points)
    assert homography is not None
    assert metrics["inliers"] >= 14
    assert metrics["raw_feature_coverage"] >= 0.012


def test_shared_homography_gate_rejects_collinear_points():
    x = np.linspace(10, 1500, 80, dtype=np.float32)
    raw_points = np.column_stack((x, 0.5 * x + 20))
    ortho_points = raw_points + np.array([20, 10], dtype=np.float32)
    rgb = np.zeros((1200, 1600, 3), dtype=np.uint8)
    homography, metrics = registration._estimate_homography_from_pairs(rgb, raw_points, ortho_points)
    assert homography is None
    assert metrics["reason"]


def test_lightglue_aliked_is_used_after_sift_failure(monkeypatch):
    raw_points, ortho_points = _points()
    rgb = np.zeros((1200, 1600, 3), dtype=np.uint8)
    monkeypatch.setattr(registration, "_sift_correspondences", lambda *a, **k: (
        np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), {"reason": "synthetic SIFT miss"}
    ))
    monkeypatch.setattr(registration, "_lightglue_correspondences", lambda *a, **k: (
        raw_points, ortho_points, {"device": "cpu", "extractor": "ALIKED", "matcher": "LightGlue"}
    ))
    homography, metrics = registration._match_homography(rgb, rgb)
    assert homography is not None
    assert metrics["feature_engine"] == "LightGlue/ALIKED"
    assert metrics["fallback_chain"] == ["SIFT", "LightGlue/ALIKED"]


def test_pycolmap_is_last_fallback_and_cannot_bypass_quality_gate(monkeypatch):
    raw_points, ortho_points = _points()
    rgb = np.zeros((1200, 1600, 3), dtype=np.uint8)
    sift_calls = {"count": 0}

    def _sift_primary_only(*_a, **_k):
        sift_calls["count"] += 1
        # Primary 0-deg SIFT returns candidate pairs (which fail initial geometry gate);
        # subsequent CardinalRot 180/90/270-deg passes find no matches so fallback reaches PyCOLMAP.
        if sift_calls["count"] == 1:
            return raw_points, ortho_points, {"matches": len(raw_points)}
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), {"reason": "no rotated SIFT match"}

    monkeypatch.setattr(registration, "_sift_correspondences", _sift_primary_only)
    monkeypatch.setattr(registration, "_lightglue_correspondences", lambda *a, **k: (
        np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), {"reason": "not installed"}
    ))
    monkeypatch.setattr(registration, "_pycolmap_filter_correspondences", lambda *a, **k: (
        raw_points, ortho_points, {"inliers": len(raw_points), "triangulated_points": len(raw_points)}
    ))
    real_estimator = registration._estimate_homography_from_pairs
    calls = {"count": 0}

    def controlled_estimator(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            return None, {"reason": "synthetic initial SIFT geometry rejection"}
        return real_estimator(*args, **kwargs)

    monkeypatch.setattr(registration, "_estimate_homography_from_pairs", controlled_estimator)
    homography, metrics = registration._match_homography(rgb, rgb)
    assert homography is not None
    assert metrics["feature_engine"] == "PyCOLMAP two-view geometry"
    assert metrics["fallback_chain"] == ["SIFT", "LightGlue/ALIKED", "CardinalRot", "PyCOLMAP"]
    assert metrics["pycolmap_inliers"] >= 14

    # Also prove PyCOLMAP cannot bypass the shared homography quality gate when estimator rejects it.
    sift_calls["count"] = 0
    monkeypatch.setattr(registration, "_estimate_homography_from_pairs", lambda *a, **k: (None, {"reason": "gate rejected"}))
    rejected_h, rejected_m = registration._match_homography(rgb, rgb)
    assert rejected_h is None
    assert "PyCOLMAP: gate rejected" in rejected_m["reason"]


def test_no_crs_orthomosaic_is_not_accepted_as_geographic_anchor(tmp_path: Path):
    path = tmp_path / "no_crs.tif"
    with rasterio.open(path, "w", driver="GTiff", width=100, height=100,
                       count=1, dtype="uint8", transform=from_origin(0, 100, 1, 1)) as dst:
        dst.write(np.zeros((1, 100, 100), dtype=np.uint8))
    try:
        registration.OrthomosaicRegistrar(path, target_crs="EPSG:32632")
    except ValueError as exc:
        assert "no CRS" in str(exc)
    else:
        raise AssertionError("An orthomosaic without a CRS must not anchor geographic registration")


def test_accepted_transform_is_marked_as_orthomosaic_anchored(tmp_path: Path, monkeypatch):
    path = tmp_path / "ortho.tif"
    with rasterio.open(path, "w", driver="GTiff", width=1000, height=1000,
                       count=1, dtype="uint8", crs="EPSG:32632",
                       transform=from_origin(500000, 5000000, 0.1, 0.1)) as dst:
        dst.write(np.zeros((1, 1000, 1000), dtype=np.uint8))
    monkeypatch.setattr(registration, "_match_homography", lambda *a, **k: (
        np.array([[1.0, 0.0, 5.0], [0.0, 1.0, 7.0], [0.0, 0.0, 1.0]]),
        {"inliers": 100, "matches": 120, "inlier_ratio": 100 / 120,
         "median_reprojection_error": 0.5, "raw_inlier_hull": [[20, 20], [800, 20], [800, 800], [20, 800]],
         "feature_engine": "SIFT", "fallback_chain": ["SIFT"]},
    ))
    with registration.OrthomosaicRegistrar(path, target_crs="EPSG:32632") as registrar:
        result = registrar._register_against_crop(
            np.zeros((900, 900, 3), dtype=np.uint8), 1.0, 1.0,
            0, 0, np.zeros((900, 900, 3), dtype=np.uint8), 1.0, 1.0,
            "synthetic", False,
        )
    assert result.status == "registered"
    assert result.absolute_anchor_verified is True
    assert result.feature_engine == "SIFT"


def test_optional_engines_missing_fail_soft(monkeypatch):
    import builtins
    original_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "lightglue" or name == "pycolmap":
            raise ModuleNotFoundError(f"synthetic missing optional module: {name}")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked)
    rgb = np.zeros((64, 64, 3), dtype=np.uint8)
    raw, ortho, lightglue_meta = registration._lightglue_correspondences(rgb, rgb)
    assert raw.shape == (0, 2) and ortho.shape == (0, 2)
    assert "not installed" in lightglue_meta["reason"]
    raw, ortho, colmap_meta = registration._pycolmap_filter_correspondences(rgb, rgb)
    assert raw.shape == (0, 2) and ortho.shape == (0, 2)
    assert "not installed" in colmap_meta["reason"]


def test_registration_rejects_crs_mismatch(tmp_path: Path):
    path = tmp_path / "ortho_epsg32632.tif"
    with rasterio.open(path, "w", driver="GTiff", width=100, height=100,
                       count=1, dtype="uint8", crs="EPSG:32632",
                       transform=from_origin(500000, 5000000, 1, 1)) as dst:
        dst.write(np.zeros((1, 100, 100), dtype=np.uint8))
    try:
        registration.OrthomosaicRegistrar(path, target_crs="EPSG:4326")
    except ValueError as exc:
        assert "does not match" in str(exc)
    else:
        raise AssertionError("A mismatched CRS must not be accepted as a geographic anchor")


def test_registrar_overview_is_initialized_once_under_concurrent_access(monkeypatch):
    import threading
    import time
    from thermoai.photo_registration import OrthomosaicRegistrar
    import thermoai.photo_registration as registration

    registrar = object.__new__(OrthomosaicRegistrar)
    registrar._overview = None
    registrar._overview_features = None
    registrar._overview_lock = threading.Lock()
    registrar.width = 100
    registrar.height = 80
    registrar.max_overview_dimension = 4096
    reads = []
    feature_calls = []

    def read_raster(*_args):
        reads.append(1)
        time.sleep(0.01)
        return (np.zeros((8, 10, 3), dtype=np.uint8), 10.0, 10.0)

    monkeypatch.setattr(registrar, "_read_raster", read_raster)
    monkeypatch.setattr(registration, "_extract_sift_features", lambda _image: feature_calls.append(1) or object())

    results = []
    threads = [threading.Thread(target=lambda: results.append(registrar._overview_image())) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)

    assert len(results) == 6
    assert len(reads) == 1
    assert len(feature_calls) == 1
