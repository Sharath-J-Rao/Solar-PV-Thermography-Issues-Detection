"""Regression guards for v2.9.68.7 (cp0092) — HR-92 PyCOLMAP PER_IMAGE Fix, Thread Cap, CardinalRot Priority & Option 2 Cancel."""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing
import sys
import types
from pathlib import Path
import numpy as np

from thermoai.inference import registration_worker_count
from thermoai.plugins import raw_frame_registration as rfr


def test_hr92_pycolmap_uses_per_image_mode_bounded_threads_and_skips_unused_support_frames(tmp_path: Path) -> None:
    calls: dict = {"extract_kwargs": None, "match_kwargs": None, "files_in_dir": []}

    class _FakeCameraMode:
        SINGLE = "SINGLE"
        PER_IMAGE = "PER_IMAGE"
        AUTO = "AUTO"

    class _FakeSiftSub:
        max_num_features = 8192

    class _FakeExtOpts:
        num_threads = -1
        max_image_size = 3200
        use_gpu = True
        sift = _FakeSiftSub()

    class _FakeMatchOpts:
        num_threads = -1
        use_gpu = True

    def _fake_extract(db_path: str, img_dir: str, **kwargs) -> None:
        calls["extract_kwargs"] = dict(kwargs)
        calls["files_in_dir"] = sorted(p.name for p in Path(img_dir).iterdir())
        with closing(sqlite3.connect(db_path)) as conn, conn:
            conn.execute("CREATE TABLE images (image_id INTEGER PRIMARY KEY, name TEXT)")
            conn.execute("CREATE TABLE keypoints (image_id INTEGER PRIMARY KEY, rows INTEGER, cols INTEGER, data BLOB)")
            conn.execute("CREATE TABLE two_view_geometries (pair_id INTEGER PRIMARY KEY, rows INTEGER, cols INTEGER, data BLOB)")
            conn.execute("INSERT INTO images VALUES (1, 'raw_frame.png'), (2, 'orthomosaic_window.png')")
            kp = np.array([[float(i * 10), float(i * 10), 1.0, 0.0] for i in range(20)], dtype=np.float32)
            conn.execute("INSERT INTO keypoints VALUES (1, 20, 4, ?), (2, 20, 4, ?)", (kp.tobytes(), kp.tobytes()))
            pairs = np.array([[i, i] for i in range(20)], dtype=np.uint32)
            pair_id = 1 * 2147483647 + 2
            conn.execute("INSERT INTO two_view_geometries VALUES (?, 20, 2, ?)", (pair_id, pairs.tobytes()))

    def _fake_match(db_path: str, **kwargs) -> None:
        calls["match_kwargs"] = dict(kwargs)

    fake_mod = types.ModuleType("pycolmap")
    fake_mod.CameraMode = _FakeCameraMode
    fake_mod.FeatureExtractionOptions = _FakeExtOpts
    fake_mod.FeatureMatchingOptions = _FakeMatchOpts
    fake_mod.extract_features = _fake_extract
    fake_mod.match_exhaustive = _fake_match

    prev_mod = sys.modules.get("pycolmap")
    prev_sfm = os.environ.pop("THERMOAI_ENABLE_COLMAP_SFM_DIAGNOSTICS", None)
    sys.modules["pycolmap"] = fake_mod
    try:
        raw_img = np.zeros((64, 80, 3), dtype=np.uint8)
        ortho_img = np.zeros((180, 180, 3), dtype=np.uint8)
        support = [np.zeros((64, 80, 3), dtype=np.uint8) for _ in range(6)]
        r_ties, o_ties, meta = rfr._pycolmap_filter_correspondences(raw_img, ortho_img, support_images=support)
        assert len(r_ties) == 20 and len(o_ties) == 20
        assert meta["reason"] is None
        assert calls["extract_kwargs"]["camera_mode"] == "PER_IMAGE"
        assert calls["extract_kwargs"]["camera_mode"] != "SINGLE"
        ext_o = calls["extract_kwargs"]["extraction_options"]
        assert 1 <= ext_o.num_threads <= 4
        assert ext_o.max_image_size == 1280
        assert ext_o.sift.max_num_features == 4096
        m_o = calls["match_kwargs"]["matching_options"]
        assert 1 <= m_o.num_threads <= 4
        assert calls["files_in_dir"] == ["orthomosaic_window.png", "raw_frame.png"]
    finally:
        if prev_mod is None:
            sys.modules.pop("pycolmap", None)
        else:
            sys.modules["pycolmap"] = prev_mod
        if prev_sfm is not None:
            os.environ["THERMOAI_ENABLE_COLMAP_SFM_DIAGNOSTICS"] = prev_sfm


def test_hr92_cardinal_rot_runs_before_pycolmap_and_wide_overview_disables_pycolmap() -> None:
    repo = Path(__file__).resolve().parents[1]
    rfr_src = (repo / "thermoai" / "plugins" / "raw_frame_registration.py").read_text(encoding="utf-8")
    assert 'getattr(getattr(pycolmap, "CameraMode", object), "SINGLE"' not in rfr_src
    assert 'getattr(cm_enum, "PER_IMAGE", None)' in rfr_src
    mh_body = rfr_src[rfr_src.index("def _match_homography("):rfr_src.index("class OrthomosaicRegistrar:")]
    assert mh_body.index("if allow_cardinal_rotations:") < mh_body.index("_pycolmap_filter_correspondences(")
    assert rfr_src.count("allow_pycolmap=False") >= 2
    assert "_embedded_pose_cache" in rfr_src

    assert 1 <= registration_worker_count(100) <= 8
    inf_src = (repo / "thermoai" / "inference.py").read_text(encoding="utf-8")
    assert "reg_pool.shutdown(wait=False, cancel_futures=True)" in inf_src
    assert "while pending_futures:" in inf_src and "FIRST_COMPLETED" in inf_src
