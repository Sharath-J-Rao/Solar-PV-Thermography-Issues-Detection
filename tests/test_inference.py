from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from thermoai.inference import InferenceConfig, InferencePipeline
from thermoai.obb import OBBDetection, xywha_to_polygon


def _write_rgb_geotiff(path: Path, width: int, height: int) -> None:
    data = np.full((3, height, width), 128, dtype=np.uint8)  # Valid RGB coverage for geometry tests.
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=height,
        width=width,
        count=3,
        dtype="uint8",
        crs="EPSG:32632",
        transform=from_origin(500000.0, 5000000.0, 0.05, 0.05),
    ) as dst:
        dst.write(data)


def test_orthomosaic_tile_merge_and_dedup(tmp_path: Path) -> None:
    ortho = tmp_path / "ortho.tif"
    _write_rgb_geotiff(ortho, width=900, height=700)

    # Emit a detection at parent (500, 300) whenever a tile covers it
    call_idx = {"n": 0}

    def fake_detector(tile_rgb: np.ndarray) -> list[OBBDetection]:
        assert tile_rgb.shape == (512, 640, 3)
        call_idx["n"] += 1
        # Tile 1 (x_off=0, y_off=0) -> parent (500, 300) is local (500, 300)
        if call_idx["n"] == 1:
            poly = tuple((float(x), float(y)) for x, y in xywha_to_polygon(500.0, 300.0, 20.0, 20.0, 0.0))
            return [OBBDetection(polygon=poly, confidence=0.9, class_index=0)]
        # Tile 2 (x_off=260, y_off=0) -> parent (500, 300) is local (240, 300)
        if call_idx["n"] == 2:
            poly = tuple((float(x), float(y)) for x, y in xywha_to_polygon(240.0, 300.0, 20.0, 20.0, 0.0))
            return [OBBDetection(polygon=poly, confidence=0.85, class_index=0)]
        return []

    pipeline = InferencePipeline(fake_detector, InferenceConfig(tile_width=640, tile_height=512, overlap_fraction=0.2))
    res = pipeline.run_orthomosaic(ortho)
    assert res.coordinate_space == "georeferenced"
    assert res.status == "needs_review", res.error
    assert res.tile_count == 4
    assert len(res.detections) == 1
    assert res.detections[0].confidence == 0.9


def test_standalone_batch_no_failed_as_clean(tmp_path: Path) -> None:
    valid = tmp_path / "valid.tif"
    _write_rgb_geotiff(valid, width=640, height=512)
    missing = tmp_path / "missing.tif"

    pipeline = InferencePipeline(lambda _tile: [])
    results, manifest = pipeline.run_standalone_batch([valid, missing], batch_id="batch-01")
    assert len(results) == 2
    assert results[0].status == "clean"
    assert results[0].coordinate_space == "image_pixels"
    assert results[1].status == "decode_error"
    assert manifest["items"][1]["status"] == "decode_error"


def test_orthomosaic_with_raw_fallback(tmp_path: Path) -> None:
    missing_ortho = tmp_path / "missing_ortho.tif"
    raw_img = tmp_path / "raw_01.tif"
    _write_rgb_geotiff(raw_img, width=640, height=512)

    pipeline = InferencePipeline(lambda _tile: [])
    out = pipeline.run_orthomosaic_with_raw_fallback(missing_ortho, [raw_img], batch_id="fb-01")
    assert out["used_fallback"] is True
    assert out["orthomosaic"].status == "decode_error"
    assert out["raw_batch"]["results"][0].status == "clean"


def test_rgb_normalization_ignores_invalid_pixels():
    from thermoai.inference import _to_rgb_uint8
    import numpy as np

    values = np.array([[[10, 10], [20, 20]], [[9999, 9999], [9999, 9999]], [[30, 30], [40, 40]]], dtype=np.uint16)
    valid = np.array([[[True, True], [True, True]], [[False, False], [False, False]], [[True, True], [True, True]]])
    rgb = _to_rgb_uint8(values, valid)
    assert rgb.shape == (2, 2, 3)
    # The second input band is invalid at every pixel; valid red/blue channels are retained.
    assert rgb[1, 1, 1] == 0
    assert rgb[1, 1, 0] > 0 and rgb[1, 1, 2] > 0
    assert np.any(rgb[0, 0] != 0)  # Valid pixels remain available to the model
    assert rgb.max() == 255


def test_inference_cancelled_from_tile_producer_is_not_wrapped_as_tile_error(tmp_path, monkeypatch):
    from contextlib import contextmanager
    import pytest
    import thermoai.inference as inference_module

    ortho = tmp_path / "cancel-producer.tif"
    _write_rgb_geotiff(ortho, width=64, height=64)

    @contextmanager
    def cancelled_reader(_asset, _info):
        def read_window(*_args):
            raise inference_module.InferenceCancelled("cancel requested")
        yield read_window, None

    monkeypatch.setattr(inference_module, "_open_asset_window_reader", cancelled_reader)
    pipeline = InferencePipeline(lambda _tile: [], InferenceConfig(tile_width=64, tile_height=64))
    with pytest.raises(inference_module.InferenceCancelled, match="cancel requested"):
        pipeline.run_orthomosaic(ortho)


def test_orthomosaic_inference_stitches_adjacent_string_hot_tile_fragments(tmp_path: Path):
    ortho = tmp_path / "string-hot-seam.tif"
    _write_rgb_geotiff(ortho, width=900, height=700)
    calls = {"n": 0}

    def fake_detector(tile_rgb: np.ndarray) -> list[OBBDetection]:
        calls["n"] += 1
        # First tile begins at x=0. Second tile begins at x=260. The two
        # detections map to [450,520] and [523,593] in parent pixels.
        if calls["n"] == 1:
            poly = tuple((float(x), float(y)) for x, y in xywha_to_polygon(485, 250, 70, 20, 0))
            return [OBBDetection(poly, 0.88, 5)]  # canonical String Hot class
        if calls["n"] == 2:
            poly = tuple((float(x), float(y)) for x, y in xywha_to_polygon(298, 250, 70, 20, 0))
            return [OBBDetection(poly, 0.91, 5)]
        return []

    pipeline = InferencePipeline(fake_detector, InferenceConfig(
        tile_width=640, tile_height=512, overlap_fraction=0.2,
    ))
    result = pipeline.run_orthomosaic(ortho)
    assert result.status == "needs_review", result.error
    assert len(result.detections) == 1
    detection = result.detections[0]
    assert detection.stitched_fragment_count == 2
    assert detection.logical_defect_id and detection.logical_defect_id.startswith("ld-")
    assert set(detection.stitched_source_ids) == {"r0000_c0000", "r0000_c0001"}

def test_pose_view_weight_is_imported_for_hybrid_raw_frame_registration():
    from thermoai.inference import pose_view_weight

    polygon = [[40, 40], [60, 40], [60, 60], [40, 60]]
    assert pose_view_weight(0.0, polygon, 100, 100) == 1.0
    assert pose_view_weight(None, polygon, 100, 100) is None


def test_anomaly_output_copies_to_run_directory_for_sibling_and_managed_modes(tmp_path: Path) -> None:
    raw_root = tmp_path / "source"
    raw_root.mkdir()
    image_path = raw_root / "frame.tif"
    _write_rgb_geotiff(image_path, width=64, height=64)
    polygon = tuple((float(x), float(y)) for x, y in xywha_to_polygon(32, 32, 12, 12, 0))
    pipeline = InferencePipeline(lambda _image: [OBBDetection(polygon=polygon, confidence=0.9, class_index=0)])

    sibling = tmp_path / "images detected with anomaly"
    result, report = pipeline.run_standalone_batch(
        [image_path], batch_id="sibling", source_root=raw_root, anomaly_output_folder=sibling
    )
    assert report["anomaly_image_count"] == 1
    assert result[0].anomaly_copy_error is None
    assert Path(result[0].anomaly_copy_path).read_bytes() == image_path.read_bytes()
    assert Path(result[0].anomaly_copy_path).parent.parent == sibling

    managed = tmp_path / "application" / "images detected with anomaly"
    result, report = pipeline.run_standalone_batch(
        [image_path], batch_id="managed", source_root=raw_root,
        anomaly_output_folder=managed, allowed_anomaly_output_root=managed
    )
    assert report["anomaly_image_count"] == 1
    assert Path(result[0].anomaly_copy_path).read_bytes() == image_path.read_bytes()
    assert Path(result[0].anomaly_copy_path).parent.parent == managed


def test_unapproved_anomaly_copy_destination_is_rejected(tmp_path: Path) -> None:
    from thermoai.inference import InferenceError

    root = tmp_path / "source"
    root.mkdir()
    path = root / "frame.tif"
    _write_rgb_geotiff(path, width=64, height=64)
    other = tmp_path / "unapproved" / "images detected with anomaly"
    pipeline = InferencePipeline(lambda _image: [])
    try:
        pipeline.run_standalone_batch(
            [path], batch_id="deny", source_root=root, anomaly_output_folder=other
        )
    except InferenceError:
        pass
    else:
        raise AssertionError("Unapproved anomaly output folder must be rejected")


def test_option2_preserves_cancellation_in_orthomosaic_pass(tmp_path, monkeypatch):
    """A user cancellation must not silently turn into a successful raw fallback."""
    import pytest
    from thermoai.inference import InferenceCancelled

    pipeline = InferencePipeline(lambda _tile: [])
    def cancel_orthomosaic(*_args, **_kwargs):
        raise InferenceCancelled("stopped by user")
    monkeypatch.setattr(pipeline, "run_orthomosaic", cancel_orthomosaic)
    with pytest.raises(InferenceCancelled, match="stopped by user"):
        pipeline.run_orthomosaic_with_raw_fallback(
            tmp_path / "ortho.tif", [tmp_path / "frame.jpg"], batch_id="cancelled"
        )


def test_option2_keeps_raw_primary_when_registrar_errors_mid_start(tmp_path, monkeypatch):
    """A registrar error after initialization must retain full raw-image review."""
    import thermoai.inference as inference_module
    from thermoai.inference import AssetInferenceResult
    from thermoai import photo_registration

    ortho = tmp_path / "ortho.tif"
    raw = tmp_path / "frame.tif"
    _write_rgb_geotiff(ortho, 64, 64)
    _write_rgb_geotiff(raw, 64, 64)
    polygon = tuple((float(x), float(y)) for x, y in xywha_to_polygon(30, 30, 8, 8, 0))
    detection = OBBDetection(polygon=polygon, confidence=.9, class_index=0)
    pipeline = InferencePipeline(lambda _tile: [], InferenceConfig(tile_width=64, tile_height=64))
    class Registrar:
        def __init__(self, *_args, **_kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            pass
    monkeypatch.setattr(photo_registration, "OrthomosaicRegistrar", Registrar)
    def failed_registration_workers(*_args):
        raise RuntimeError("registrar unavailable")
    monkeypatch.setattr(inference_module, "registration_worker_count", failed_registration_workers)
    def raw_batch(*_args, **_kwargs):
        result = AssetInferenceResult(str(raw), "image_pixels", "needs_review", (detection,), width=64, height=64)
        return [result], {"items": []}
    monkeypatch.setattr(pipeline, "run_standalone_batch", raw_batch)
    answer = pipeline.run_orthomosaic_with_raw_fallback(ortho, [raw], batch_id="recovered")
    assert answer["mapped_raw_detection_count"] == 0
    assert answer["unmapped_raw_detection_count"] == 1
    assert len(answer["raw_batch"]["results"]) == 1
    assert len(answer["raw_batch"]["results"][0].detections) == 1
    assert answer["raw_batch"]["results"][0].registration_status == "unavailable"
    assert "registrar unavailable" in answer["registration"]["registration_warning"]


def test_option2_registered_raw_is_primary_ortho_only_fills_gaps(tmp_path, monkeypatch):
    """Mapped raw wins, matching ortho is suppressed, unmatched ortho fills gap."""
    from thermoai.inference import AssetInferenceResult
    from thermoai.photo_registration import ImageRegistration
    from thermoai import photo_registration

    ortho = tmp_path / "survey.tif"
    raw = tmp_path / "frame.tif"
    raw_polygon = tuple((float(x), float(y)) for x, y in xywha_to_polygon(28, 28, 14, 14, 0))
    gap_polygon = tuple((float(x), float(y)) for x, y in xywha_to_polygon(90, 90, 14, 14, 0))
    raw_detection = OBBDetection(raw_polygon, .95, 0,
                                 source_detection_id="raw-frame-1", source_frame_id="frame-1")
    overlapping_ortho = OBBDetection(raw_polygon, .80, 0)
    gap_detection = OBBDetection(gap_polygon, .90, 0)
    pipeline = InferencePipeline(lambda _image: [], InferenceConfig(tile_width=64, tile_height=64))
    ortho_result = AssetInferenceResult(
        asset_path=str(ortho), coordinate_space="georeferenced", status="needs_review",
        detections=(overlapping_ortho, gap_detection), width=128, height=128,
        crs="EPSG:32632", transform=(.05, 0, 500000, 0, -.05, 5000000),
    )
    raw_result = AssetInferenceResult(
        asset_path=str(raw), coordinate_space="image_pixels", status="needs_review",
        detections=(raw_detection,), width=128, height=128,
    )
    monkeypatch.setattr(pipeline, "run_orthomosaic", lambda *_a, **_kw: ortho_result)
    monkeypatch.setattr(pipeline, "run_standalone_batch",
                        lambda *_a, **_kw: ([raw_result], {"items": []}))

    class Registrar:
        pose_summary = {}
        def __init__(self, *_a, **_kw):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *_a):
            return False
        def register(self, _path):
            return ImageRegistration(
                "registered", method="identity-test",
                homography=((1., 0., 0.), (0., 1., 0.), (0., 0., 1.)),
                inliers=30, matches=35, inlier_ratio=.85, absolute_anchor_verified=True,
            )
        def camera_pose_for(self, _path):
            return None

    monkeypatch.setattr(photo_registration, "OrthomosaicRegistrar", Registrar)
    outcome = pipeline.run_orthomosaic_with_raw_fallback(
        ortho, [raw], batch_id="registered", raw_source_root=tmp_path,
    )
    assert outcome["raw_images_always_processed"] is True
    assert outcome["mapped_raw_detection_count"] == 1
    assert outcome["orthomosaic_duplicates_suppressed"] == 1
    assert outcome["orthomosaic_gap_fill_count"] == 1
    primary = outcome["primary_map"]
    assert primary is not None and len(primary.detections) == 2
    assert {d.source_id for d in primary.detections} == {"raw:frame.tif", "orthomosaic_gap_fill"}
    assert outcome["raw_batch"]["results"] == []  # Mapped raw findings are not double editable.
    assert len(outcome["raw_batch"]["image_results"]) == 1
    assert outcome["raw_batch"]["image_results"][0].detections[0].source_detection_id == "raw-frame-1"
