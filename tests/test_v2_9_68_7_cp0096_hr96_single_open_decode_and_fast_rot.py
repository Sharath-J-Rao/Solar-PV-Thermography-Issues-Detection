"""Regression & negative-case guards for v2.9.68.7 (cp0096) — HR-96 Single-Open Raw Decode, Parallel Anomaly Copy & Yaw-Aware LightGlue."""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
from PIL import Image

from thermoai.inference import InferenceConfig, InferenceError, InferenceMode, InferencePipeline
from thermoai.obb import OBBDetection
from thermoai.plugins import raw_frame_registration as rfr


def test_hr96_prepare_full_image_opens_jpeg_once_and_fails_cleanly_on_corrupt_jpeg(tmp_path: Path) -> None:
    jpg = tmp_path / "thermal_01.jpg"
    arr = np.full((64, 80, 3), 140, dtype=np.uint8)
    Image.fromarray(arr).save(jpg, format="JPEG", quality=95)

    open_calls = 0
    orig_open = Image.open

    def _counting_open(*args, **kwargs):
        nonlocal open_calls
        open_calls += 1
        return orig_open(*args, **kwargs)

    Image.open = _counting_open
    try:
        asset, info, rgb, err = InferencePipeline._prepare_full_image(jpg)
    finally:
        Image.open = orig_open

    assert err is None
    assert open_calls == 1, f"Expected single Image.open() per raw JPEG, got {open_calls}"
    assert asset == jpg
    assert info is not None and info.width == 80 and info.height == 64 and info.kind == "image"
    assert isinstance(rgb, np.ndarray) and rgb.shape == (64, 80, 3) and rgb.dtype == np.uint8

    # Negative case: corrupt/truncated JPEG must return error cleanly (never raise unhandled or return stale pixels)
    bad_jpg = tmp_path / "corrupt.jpg"
    bad_jpg.write_bytes(b"\xff\xd8\xff\xe0truncated_garbage")
    _ba, b_info, b_rgb, b_err = InferencePipeline._prepare_full_image(bad_jpg)
    assert b_info is None and b_rgb is None and b_err is not None


def test_hr96_yaw_hint_skips_orthogonal_lightglue_passes_and_parallel_anomaly_copy_preserves_order(tmp_path: Path) -> None:
    rng = np.random.default_rng(96)
    raw = rng.integers(20, 220, size=(100, 120, 3), dtype=np.uint8)
    ortho = rng.integers(20, 220, size=(140, 140, 3), dtype=np.uint8)

    lg_calls_with_yaw = 0
    lg_calls_180 = 0
    lg_calls_no_yaw = 0
    orig_lg = rfr._lightglue_correspondences

    def _mk_stub(counter_name: str):
        def _stub(r_img, o_img, *, ortho_lg_cache=None):
            nonlocal lg_calls_with_yaw, lg_calls_180, lg_calls_no_yaw
            if counter_name == "yaw0":
                lg_calls_with_yaw += 1
            elif counter_name == "yaw180":
                lg_calls_180 += 1
            else:
                lg_calls_no_yaw += 1
            return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), {"matches": 0, "reason": "none"}
        return _stub

    try:
        rfr._lightglue_correspondences = _mk_stub("yaw0")
        rfr._match_homography(raw, ortho, yaw_hint_deg=0.0, allow_pycolmap=False)
        assert lg_calls_with_yaw == 2, f"Expected 2 LightGlue calls (0° & 180°) for yaw=0, got {lg_calls_with_yaw}"

        rfr._lightglue_correspondences = _mk_stub("yaw180")
        rfr._match_homography(raw, ortho, yaw_hint_deg=180.0, allow_pycolmap=False)
        assert lg_calls_180 == 2, f"Expected 2 LightGlue calls (180° & 0°) for yaw=180, got {lg_calls_180}"

        rfr._lightglue_correspondences = _mk_stub("none")
        rfr._match_homography(raw, ortho, yaw_hint_deg=None, allow_pycolmap=False)
        assert lg_calls_no_yaw == 4, f"Expected 4 LightGlue calls when yaw_hint_deg is None, got {lg_calls_no_yaw}"
    finally:
        rfr._lightglue_correspondences = orig_lg

    # Parallel anomaly copy (>= 16 files) preserves exact deterministic input order and byte-identical copies
    in_dir = tmp_path / "raw_in"
    out_dir = tmp_path / "managed_app" / "images detected with anomaly"
    in_dir.mkdir()
    paths = []
    for i in range(18):
        p = in_dir / f"img_{i:02d}.png"
        Image.fromarray(np.full((48, 48, 3), 100 + i, dtype=np.uint8)).save(p)
        paths.append(p)
    det_box = OBBDetection(class_index=1, confidence=0.9, polygon=((5.0, 5.0), (20.0, 5.0), (20.0, 20.0), (5.0, 20.0)))
    pipe = InferencePipeline(
        lambda img: [det_box],
        InferenceConfig(
            mode=InferenceMode.STANDALONE_THERMAL_BATCH,
            tile_raw_images=False,
            raw_batch_size=6,
            raw_workers=4,
            multi_view_verification=False,
            grayscale_fallback=False,
        ),
        batch_detector_fn=lambda imgs: [[det_box] for _ in imgs],
    )
    results, manifest = pipe.run_standalone_batch(
        paths,
        batch_id="copy-par",
        source_root=in_dir,
        anomaly_output_folder=out_dir,
        allowed_anomaly_output_root=out_dir,
    )
    assert len(results) == 18
    assert manifest["anomaly_image_count"] == 18
    run_out_dir = Path(manifest["anomaly_output_folder"])
    anom_manifest = json.loads((run_out_dir / ".solar_pv_anomaly_manifest.json").read_text(encoding="utf-8"))
    assert anom_manifest["generated_files"] == [f"img_{i:02d}.png" for i in range(18)]
    for orig_p, res in zip(paths, results):
        assert res.anomaly_copy_error is None
        assert res.anomaly_copy_path and Path(res.anomaly_copy_path).read_bytes() == orig_p.read_bytes()

    # Negative security case: unapproved anomaly output folder outside allowed root must still be rejected
    outside_dir = tmp_path / "outside_root" / "evil_out"
    rejected = False
    try:
        pipe.run_standalone_batch(
            paths[:2],
            batch_id="copy-reject",
            source_root=in_dir,
            anomaly_output_folder=outside_dir,
        )
    except InferenceError:
        rejected = True
    assert rejected is True
