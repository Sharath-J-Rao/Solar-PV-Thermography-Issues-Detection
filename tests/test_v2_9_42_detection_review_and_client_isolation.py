"""Regression tests for SolarPV v2.9.42:
- Isolated external client adapter boundary (SOLARPV_ENABLE_EXTERNAL_CLIENT_API) with no RGB-to-Thermal coupling
- SQLite review store thermal re-measurement / mechanical_zero sync on edit & batch_reclassify + edited=True flag
- Undo restoration for 3..16 vertex Option-2 boundary-clipped polygons + pre-edit thermal restoration + PID display alias
- Action-layer edit_detection_action re-measurement against raw thermal frames / reflectance maps
- Option-2 Pass-2 low-confidence floor preservation, stitched defect thermal consistency & Option-3 non-overlapping decode_error preservation
- AABB-accelerated geospatial_nms parity & sub-millipixel boundary jitter tolerance in build_inference_geojson
- Detect & Review UI tokens (quickStatusAndAdvance, Ctrl+Z pending snapshot, CSV/JSON thermal columns, live stats).
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image
from pyproj import CRS


def test_reclassify_edit_thermal_sync_and_undo_on_clipped_option2_polygons(tmp_path: Path) -> None:
    from thermoai import __version__
    from thermoai.routes.detection_actions import edit_detection_action
    from thermoai.schemas import DetectionEditRequest
    from thermoai.store import SQLiteStore

    assert __version__ == "2.9.59"

    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    proj = store.ensure_default_project()
    pid = proj["id"]

    # Create a calibrated 16-bit centi-Kelvin Sentera LWIR thermal image with a 62.0C hotspot at [60..80, 60..80]
    # and 40.0C healthy panels elsewhere
    temp_c = np.full((160, 160), 40.0, dtype=np.float32)
    temp_c[60:80, 60:80] = 62.0
    ck_u16 = np.round((temp_c + 273.15) * 100.0).astype(np.uint16)
    img_path = tmp_path / "thermal_frame.tif"
    Image.fromarray(ck_u16, mode="I;16").save(img_path, description="Sentera 6X Thermal LWIR")

    aid = store.register_asset(pid, {"path": str(img_path), "kind": "image", "width": 160, "height": 160})
    jid = "job-dr42-edit-undo"
    rid = store.create_inference_run_job_if_idle(jid, pid, "images_only_batch", None, {"mode": "standalone_thermal_batch"})
    store.link_run_asset(rid, aid, role="inference_input")

    # Persist a 5-vertex Option-2 style boundary-clipped polygon initially classified as PID (model_index=7, class_id=107)
    pentagon = [[10.0, 10.0], [35.0, 10.0], [40.0, 22.0], [32.0, 36.0], [10.0, 36.0]]
    result_doc = {
        "assets": [{
            "asset_id": aid,
            "asset_path": str(img_path),
            "coordinate_space": "image_pixels",
            "width": 160,
            "height": 160,
            "detections": [{
                "id": "det-pent-1",
                "class_index": 7,  # potential_induced_degradation -> Suspected Crack Module
                "class_id": 107,
                "confidence": 0.87,
                "polygon": pentagon,
                "t_max_c": 58.0,
                "t_min_c": 40.0,
                "delta_t_c": 18.0,
                "measurement_state": "radiometric_calibrated",
                "measurement_quality": "nearest_healthy_module_core",
            }],
        }]
    }
    store.persist_inference_result(jid, result_doc)
    store.update_job(jid, status="completed", phase="completed", result=result_doc)

    # 1. Reclassify thermal detection -> mechanical class (tracker_malfunction, index 10)
    edited_mech = edit_detection_action(
        store,
        jid,
        "det-pent-1",
        DetectionEditRequest(
            asset_path=str(img_path),
            class_index=10,
            polygon=[[10.0, 10.0], [40.0, 10.0], [40.0, 36.0], [10.0, 36.0]],
        ),
        lambda _j, _d: None,
    )
    assert edited_mech["edited"] is True
    assert edited_mech["t_max_c"] == 0.0 and edited_mech["delta_t_c"] == 0.0
    assert edited_mech["measurement_state"] == "mechanical_zero"

    row_mech = store.list_detections_by_ids(rid, ["det-pent-1"])[0]
    assert row_mech["edited"] is True
    assert row_mech["t_max_c"] == 0.0 and row_mech["measurement_state"] == "mechanical_zero"

    # 2. Undo restores the 5-vertex polygon, PID "Suspected Crack Module" alias, edited=False, and 58.0C thermal stats!
    undone = store.undo_last_detection_action("det-pent-1")
    restored = undone["restored"]
    assert len(restored["polygon"]) == 5
    assert restored["class_index"] == 7
    assert restored["class_display_name"] == "Suspected Crack Module"
    assert restored["t_max_c"] == 58.0 and restored["delta_t_c"] == 18.0
    assert restored["edited"] is False

    # 3. Move OBB onto the 62.0C hotspot [60..80, 60..80] as Hotspot (index 1) -> re-measures ~62.0C automatically!
    edited_hot = edit_detection_action(
        store,
        jid,
        "det-pent-1",
        DetectionEditRequest(
            asset_path=str(img_path),
            class_index=1,
            polygon=[[60.0, 60.0], [80.0, 60.0], [80.0, 80.0], [60.0, 80.0]],
        ),
        lambda _j, _d: None,
    )
    assert abs(float(edited_hot["t_max_c"]) - 62.0) < 0.5
    assert float(edited_hot["delta_t_c"]) >= 20.0
    assert edited_hot["measurement_state"] == "radiometric_calibrated"

    # 4. Batch reclassification from Hotspot (1) -> Missing Module (19, mechanical) zeroes temperatures and supports Undo
    batch_res = store.batch_reclassify_detections(jid, [{
        "detection_id": "det-pent-1",
        "class_index": 19,
        "expected_class_index": 1,
        "class_id": 304,
        "class_name": "missing_module",
        "class_display_name": "Missing Module",
    }])
    assert batch_res["changed_count"] == 1
    row_after_batch = store.list_detections_by_ids(rid, ["det-pent-1"])[0]
    assert row_after_batch["t_max_c"] == 0.0 and row_after_batch["measurement_state"] == "mechanical_zero"

    undone_batch = store.undo_last_detection_action("det-pent-1")
    assert undone_batch["restored"]["class_index"] == 1
    row_restored_hot = store.list_detections_by_ids(rid, ["det-pent-1"])[0]
    assert abs(float(row_restored_hot["t_max_c"]) - 62.0) < 0.5


def test_multiview_error_preservation_stitch_thermal_geo_nms_and_export_jitter(tmp_path: Path) -> None:
    from thermoai.defect_stitching import stitch_tile_spanning_detections
    from thermoai.export import ExportError, build_inference_geojson
    from thermoai.geo_nms import GeoNMSConfig, geospatial_nms
    from thermoai.inference import AssetInferenceResult, _verify_standalone_raw_multiview
    from thermoai.obb import OBBDetection

    # 1. _verify_standalone_raw_multiview preserves decode_error when no homographies exist
    err_res = AssetInferenceResult(
        asset_path=str(tmp_path / "corrupt.jpg"),
        coordinate_space="image_pixels",
        status="decode_error",
        detections=(),
        error="Corrupt JPEG stream",
    )
    ok_res = AssetInferenceResult(
        asset_path=str(tmp_path / "valid.jpg"),
        coordinate_space="image_pixels",
        status="needs_review",
        detections=(OBBDetection(((10.0, 10.0), (30.0, 10.0), (30.0, 30.0), (10.0, 30.0)), 0.85, 1),),
    )
    verified, _ = _verify_standalone_raw_multiview([err_res, ok_res], conf_thresh=0.25, minimum_frames=3)
    assert verified[0].status == "decode_error"
    assert verified[1].status == "needs_review" and len(verified[1].detections) == 1

    # 2. Stitched multi-tile string_failure keeps t_max_c - t_min_c == delta_t_c
    frag1 = OBBDetection(((100.0, 100.0), (180.0, 100.0), (180.0, 114.0), (100.0, 114.0)), 0.90, 5, source_id="t1", t_max_c=46.0, t_min_c=42.0, delta_t_c=4.0)
    frag2 = OBBDetection(((182.0, 100.0), (260.0, 100.0), (260.0, 114.0), (182.0, 114.0)), 0.82, 5, source_id="t2", t_max_c=50.0, t_min_c=41.0, delta_t_c=9.0)
    stitched = stitch_tile_spanning_detections([frag1, frag2])
    assert len(stitched) == 1
    assert stitched[0].t_max_c == 50.0 and stitched[0].t_min_c == 41.0 and stitched[0].delta_t_c == 9.0

    # 3. AABB-accelerated geospatial_nms deduplicates overlapping boxes while preserving disjoint boxes
    g_in = [
        {"id": "a", "class_index": 1, "confidence": 0.92, "geo_polygon": [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]},
        {"id": "b", "class_index": 1, "confidence": 0.75, "geo_polygon": [[0.1, 0.1], [2.0, 0.1], [2.0, 2.0], [0.1, 2.0]]},
        {"id": "c", "class_index": 4, "confidence": 0.88, "geo_polygon": [[50.0, 50.0], [52.0, 50.0], [52.0, 52.0], [50.0, 52.0]]},
    ]
    kept = geospatial_nms(g_in, config=GeoNMSConfig(iou_threshold=0.45, class_agnostic=True))
    assert [x["id"] for x in kept] == ["a", "c"]

    # 4. Sub-millipixel float scaling jitter (1000.0002 on width=1000) succeeds, while real out-of-bounds (1005.0) fails
    wkt_utm32 = CRS.from_epsg(32632).to_wkt()
    base_asset = {
        "run_id": "r1",
        "asset_id": "a1",
        "asset_name": "ortho.tif",
        "coordinate_space": "georeferenced",
        "crs": None,
        "crs_wkt": wkt_utm32,
        "transform": [0.05, 0.0, 500000.0, 0.0, -0.05, 5000000.0],
        "width": 1000,
        "height": 1000,
        "measurement_state": "radiometric_calibrated",
    }
    fc = build_inference_geojson([{
        **base_asset,
        "detections": [{
            "id": "det-edge",
            "class_index": 1,
            "confidence": 0.90,
            "polygon": [[-0.0002, 10.0], [1000.0003, 10.0], [1000.0003, 40.0], [-0.0002, 40.0]],
            "review_status": "confirmed",
        }],
    }])
    assert len(fc["features"]) == 1

    try:
        build_inference_geojson([{
            **base_asset,
            "detections": [{
                "id": "det-oob",
                "class_index": 1,
                "confidence": 0.90,
                "polygon": [[980.0, 10.0], [1005.0, 10.0], [1005.0, 40.0], [980.0, 40.0]],
                "review_status": "confirmed",
            }],
        }])
        raise AssertionError("Expected ExportError for genuine out-of-bounds polygon")
    except ExportError:
        pass


def test_ui_and_external_client_isolation_contracts() -> None:
    from thermoai.ui import render_ui_html

    render_ui_html.cache_clear()
    html = render_ui_html()
    for token in (
        "quickStatusAndAdvance('confirmed')",
        "quickStatusAndAdvance('rejected')",
        "refreshDetectionFacetsQuiet",
        "t_max_c,t_min_c,delta_t_c,measurement_state",
        "pending: D.pendingById ? [...D.pendingById.entries()] : []",
        "v2.9.59",
    ):
        assert token in html, f"Missing v2.9.42 UI contract token: {token}"

    api_src = (Path(__file__).resolve().parents[1] / "thermoai" / "api.py").read_text(encoding="utf-8")
    assert "SOLARPV_ENABLE_EXTERNAL_CLIENT_API" in api_src
    assert "External client integration API is disabled for this deployment." in api_src
