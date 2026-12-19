"""Regression tests for v2.9.27 inference radiometry/multiview parity, reviewed export CRS/reclassification, and review UI fixes."""
from __future__ import annotations

from pathlib import Path

import numpy as np


def test_map_raw_detection_to_orthomosaic_preserves_t_min_c_and_t_mean_c() -> None:
    from thermoai.inference import InferencePipeline
    from thermoai.obb import OBBDetection

    raw_det = OBBDetection(
        polygon=((100.0, 100.0), (140.0, 100.0), (140.0, 130.0), (100.0, 130.0)),
        confidence=0.86,
        class_index=26,  # hotspot
        source_id="raw:DJI_0001_T.JPG",
        source_detection_id="frame1-00001",
        source_frame_id="frame1",
        t_max_c=64.5,
        t_min_c=42.1,
        t_mean_c=51.3,
        t_hot_statistic_c=63.2,
        t_ref_c=42.1,
        delta_t_c=22.4,
        measurement_state="radiometric_calibrated",
        measurement_quality="nearest_healthy_module_core",
    )
    identity_h = np.eye(3, dtype=np.float64)
    mapped = InferencePipeline._map_raw_detection_to_orthomosaic(
        raw_det, identity_h, width=1024, height=1024, source_name="DJI_0001_T.JPG"
    )
    assert mapped is not None
    assert mapped.t_max_c == 64.5
    assert mapped.t_min_c == 42.1
    assert mapped.t_mean_c == 51.3
    assert mapped.delta_t_c == 22.4
    assert mapped.measurement_state == "radiometric_calibrated"


def test_standalone_batch_copies_anomaly_images_only_after_multiview_verification(tmp_path: Path) -> None:
    from PIL import Image
    from thermoai.inference import InferenceConfig, InferenceMode, InferencePipeline
    from thermoai.obb import OBBDetection

    raw_dir = tmp_path / "raw_survey"
    raw_dir.mkdir()
    img1 = raw_dir / "IMG_0001.png"
    img2 = raw_dir / "IMG_0002.png"
    Image.new("RGB", (128, 128), (90, 90, 90)).save(img1)
    Image.new("RGB", (128, 128), (90, 90, 90)).save(img2)

    # Return only a sub-threshold 0.14 noise box on IMG_0001 (below conf_thresh=0.30).
    # Without multi-view promotion across overlapping frames, IMG_0001 becomes clean and
    # must NOT be copied into the anomaly output folder.
    def fake_batch_detector(images):
        poly = ((20.0, 20.0), (50.0, 20.0), (50.0, 50.0), (20.0, 50.0))
        out = []
        for idx, _ in enumerate(images):
            if idx == 0:
                out.append([OBBDetection(polygon=poly, confidence=0.14, class_index=26)])
            else:
                out.append([])
        return out

    anomaly_out = tmp_path / "images detected with anomaly"
    pipeline = InferencePipeline(
        lambda img: fake_batch_detector([img])[0],
        InferenceConfig(
            mode=InferenceMode.STANDALONE_THERMAL_BATCH,
            conf_thresh=0.30,
            multi_view_verification=True,
            multi_view_consensus_min_frames=3,
        ),
        raw_batch_detector_fn=lambda imgs, _conf: fake_batch_detector(imgs),
    )
    results, manifest = pipeline.run_standalone_batch(
        [img1, img2], batch_id="mv_clean_test", source_root=raw_dir, anomaly_output_folder=anomaly_out
    )
    assert len(results) == 2
    assert results[0].detections == ()
    assert results[0].anomaly_copy_path is None
    assert manifest["anomaly_image_count"] == 0
    assert not (anomaly_out / "IMG_0001.png").exists()


def test_export_geojson_accepts_mechanical_zero_measurement_state() -> None:
    from pyproj import CRS
    from thermoai.export import build_inference_geojson

    wkt_utm32 = CRS.from_epsg(32632).to_wkt()
    assets = [
        {
            "run_id": "run-1",
            "asset_id": "asset-001",
            "asset_name": "site_ortho.tif",
            "coordinate_space": "georeferenced",
            "crs": None,
            "crs_wkt": wkt_utm32,
            "transform": [0.05, 0.0, 500000.0, 0.0, -0.05, 5000000.0],
            "width": 1000,
            "height": 1000,
            "measurement_state": "mechanical_zero",
            "detections": [
                {
                    "id": "det-mech-1",
                    "class_index": 10,  # tracker_malfunction
                    "confidence": 0.91,
                    "polygon": [[10.0, 10.0], [60.0, 10.0], [60.0, 40.0], [10.0, 40.0]],
                    "review_status": "confirmed",
                    "t_max_c": 0.0,
                    "t_min_c": 0.0,
                    "delta_t_c": 0.0,
                    "measurement_state": "mechanical_zero",
                }
            ],
        }
    ]
    fc = build_inference_geojson(assets)
    assert len(fc["features"]) == 1
    props = fc["features"][0]["properties"]
    assert props["max"] == 0.0 and props["min"] == 0.0 and props["delta"] == 0.0
    assert props["measurement_state"] == "mechanical_zero"


def test_review_ui_submit_review_and_manual_export_dedup_guards_present() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "esc(savedStatus)" in html
    assert "esc(res.status)" not in html
    assert "const existingIds = new Set(results.map(r => String(r.id)));" in html
    assert html.count("allDets.filter(det => !(D.deletedIds && D.deletedIds.has(det.id)))") >= 2
