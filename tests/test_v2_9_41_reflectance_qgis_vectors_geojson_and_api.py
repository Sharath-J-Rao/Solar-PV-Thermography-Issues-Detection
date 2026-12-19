"""Regression tests for v2.9.41:
- Strict temperature policy: temperatures taken ONLY from raw thermal images or an explicit Thermal Reflectance Map (never from visual RGB orthomosaics), with Combiner-Box-Hot far-field plateau escape
- Single String Hot preservation against cross-class Hotspot containment NMS + thermal linear-strip recovery
- Clear All detections, Open Manual Workspace, Attach Reflectance Map API, SQLite sha256 path sync, QGIS Plugin v1.1, Co-Pilot/MCP reflectance_map_path, and upgraded API Endpoints catalog & UI.
"""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
from PIL import Image


def test_strict_reflectance_map_temperatures_combiner_box_hot_escape_and_no_rgb_fabrication(tmp_path: Path) -> None:
    from thermoai.inference import InferenceConfig, InferencePipeline
    from thermoai.obb import OBBDetection
    from thermoai.radiometry import measure_raw_frame_temperatures, measure_reflectance_map_temperatures

    # 1. Visual 8-bit RGB orthomosaic WITHOUT a reflectance map -> thermal detections MUST leave temperatures as None!
    rgb_ortho = tmp_path / "visual_colored_ortho.png"
    Image.fromarray(np.full((256, 256, 3), (220, 140, 40), dtype=np.uint8), mode="RGB").save(rgb_ortho, format="PNG")

    def fake_detector(_tile: np.ndarray):
        return [
            OBBDetection(((40.0, 40.0), (80.0, 40.0), (80.0, 80.0), (40.0, 80.0)), 0.91, 1),   # Hotspot (thermal)
            OBBDetection(((120.0, 40.0), (160.0, 40.0), (160.0, 180.0), (120.0, 180.0)), 0.89, 10),  # Tracker Malfunction (mechanical -> 0.0)
        ]

    pipe_no_refl = InferencePipeline(fake_detector, InferenceConfig(tile_width=256, tile_height=256, reflectance_map_path=None))
    res_no_refl = pipe_no_refl.run_asset(rgb_ortho, coordinate_space="image_pixels")
    by_cls_no_refl = {d.class_index: d for d in res_no_refl.detections}
    assert by_cls_no_refl[1].t_max_c is None and by_cls_no_refl[1].delta_t_c is None
    assert by_cls_no_refl[10].t_max_c == 0.0 and by_cls_no_refl[10].measurement_state == "mechanical_zero"

    # 2. Explicit Thermal Reflectance Map with Combiner-Box-Hot top block (53.0°C), bare soil perimeter (64.0°C),
    #    warm 45.0°C inter-row aisles, and healthy load-carrying bottom PV block (41.5°C)
    H, W = 340, 360
    temp_c = np.full((H, W), 64.0, dtype=np.float32)
    temp_c[25:318, 25:335] = 45.0
    for col_i in range(16):
        x0 = 32 + col_i * 18
        x1 = x0 + 12
        temp_c[30:155, x0:x1] = 53.0   # Top block = Combiner Box Hot plateau (53°C)
        temp_c[180:310, x0:x1] = 41.5  # Bottom block = Healthy PV block (41.5°C)
    temp_c[70:95, 158:170] = 56.5      # 56.5°C Module Hot inside the unmasked top Combiner Box Hot block

    ck_u16 = np.round((temp_c + 273.15) * 100.0).astype(np.uint16)
    refl_tif = tmp_path / "plant_reflectance_lwir.tif"
    Image.fromarray(ck_u16, mode="I;16").save(refl_tif, description="Sentera 6X Thermal LWIR")

    dets = [{"class_index": 4, "class_name": "module_failure", "polygon": [[158.0, 70.0], [170.0, 70.0], [170.0, 95.0], [158.0, 95.0]]}]
    raw_tm = measure_raw_frame_temperatures(refl_tif, dets)
    assert len(raw_tm) == 1 and raw_tm[0]
    t_min = float(raw_tm[0]["t_min_c"])
    assert 40.5 <= t_min <= 43.2, f"Expected ~41.5C healthy bottom block minimum, got {t_min} ({raw_tm[0]})"
    assert float(raw_tm[0]["delta_t_c"]) >= 12.5
    assert raw_tm[0]["measurement_quality"] == "far_field_healthy_block_core"

    # Cross-resolution test: visual orthomosaic is 2x higher resolution (720x680) than reflectance map (360x340)!
    dets_2x = [{"class_index": 4, "class_name": "module_failure", "polygon": [[316.0, 140.0], [340.0, 140.0], [340.0, 190.0], [316.0, 190.0]]}]
    refl_tm = measure_reflectance_map_temperatures(refl_tif, dets_2x, ortho_width=720, ortho_height=680)
    assert len(refl_tm) == 1 and refl_tm[0]
    assert abs(float(refl_tm[0]["t_max_c"]) - 56.5) < 0.8
    assert 40.5 <= float(refl_tm[0]["t_min_c"]) <= 43.2
    assert str(refl_tm[0]["measurement_quality"]).startswith("reflectance_map_")


def test_single_string_hot_not_suppressed_by_point_hotspot_and_thermal_strip_recovery() -> None:
    from thermoai.geo_nms import GeoNMSConfig, geospatial_nms
    from thermoai.hybrid_pipeline import detect_thermal_linear_string_anomalies, run_pass2_and_triangulation
    from thermoai.obb import OBBDetection, deduplicate_tile_detections

    pt_hotspot = OBBDetection(((100.0, 140.0), (114.0, 140.0), (114.0, 156.0), (100.0, 156.0)), 0.91, 1, source_id="t1")
    str_hot = OBBDetection(((100.0, 80.0), (114.0, 80.0), (114.0, 260.0), (100.0, 260.0)), 0.58, 5, source_id="t1")

    kept_obb = deduplicate_tile_detections([pt_hotspot, str_hot], iou_threshold=0.45, class_agnostic=True)
    assert len(kept_obb) == 2 and {d.class_index for d in kept_obb} == {1, 5}

    kept_geo = geospatial_nms(
        [
            {"id": "hs", "class_index": 1, "confidence": 0.91, "geo_polygon": [list(p) for p in pt_hotspot.polygon]},
            {"id": "sh", "class_index": 5, "confidence": 0.58, "geo_polygon": [list(p) for p in str_hot.polygon]},
        ],
        config=GeoNMSConfig(iou_threshold=0.45, class_agnostic=True),
    )
    assert {item["id"] for item in kept_geo} == {"hs", "sh"}

    p2_str = OBBDetection(((100.0, 80.0), (114.0, 80.0), (114.0, 260.0), (100.0, 260.0)), 0.19, 5, source_detection_id="p2-str", source_frame_id="f1")
    out_p2, _, _ = run_pass2_and_triangulation(
        primary_detections=[pt_hotspot],
        pass2_candidates=[p2_str],
        registered_frames=[],
        raw_results_by_path={},
        conf_thresh=0.25,
        pass2_conf_floor=0.12,
    )
    assert {d.class_index for d in out_p2} == {1, 5}

    tile = np.zeros((320, 320, 3), dtype=np.uint8)
    for col in range(12):
        x0 = 24 + col * 22
        tile[30:290, x0 : x0 + 14] = (145, 65, 95)
    tile[150:275, 24 + 5 * 22 : 24 + 5 * 22 + 13] = (252, 225, 70)
    tile[90:102, 24 + 9 * 22 : 24 + 9 * 22 + 12] = (255, 240, 90)

    synth = detect_thermal_linear_string_anomalies(tile, [])
    assert len(synth) == 1 and synth[0].class_index == 5


def test_clear_all_reflectance_store_api_copilot_rbac_and_ui_controls(tmp_path: Path) -> None:
    from thermoai.ai_copilot import UI_CONTEXT_KEYS, apply_detection_context
    from thermoai.auth import required_role_for_request
    from thermoai.routes.qgis_plugin import _PLUGIN_API_VERSION
    from thermoai.schemas import AttachReflectanceMapRequest, DetectRequest, ImportMissedGeoJSONRequest, OpenManualWorkspaceRequest
    from thermoai.store import SQLiteStore
    from thermoai.ui import render_ui_html

    assert _PLUGIN_API_VERSION == "1.1"
    assert "reflectance_map_path" in UI_CONTEXT_KEYS
    assert DetectRequest(reflectance_map_path="/tmp/refl.tif").reflectance_map_path == "/tmp/refl.tif"
    assert ImportMissedGeoJSONRequest().include_layout_features is True
    assert OpenManualWorkspaceRequest(asset_path="/tmp/o.tif", reflectance_map_path="/tmp/r.tif").reflectance_map_path == "/tmp/r.tif"
    assert AttachReflectanceMapRequest(reflectance_map_path="/tmp/r.tif").overwrite_raw_image_temperatures is False

    assert required_role_for_request("POST", "/api/v1/detect/job-1/clear-all") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/detect/job-1/reflectance-map") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/detect/open-manual-workspace") == "reviewer"

    staged = apply_detection_context(
        {},
        {
            "weights_path": "/models/best.pt",
            "module_type": "crystalline_silicon",
            "mode": "orthomosaic_only",
            "asset_path": "/data/ortho.tif",
            "reflectance_map_path": "/data/reflectance_thermal.tif",
        },
        "Run detection now",
        has_attachments=False,
    )
    assert staged["reflectance_map_path"] == "/data/reflectance_thermal.tif"

    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    proj = store.ensure_default_project()
    pid = proj["id"]

    old_p = tmp_path / "old_dir" / "ortho.tif"
    old_p.parent.mkdir()
    old_p.write_bytes(b"fake-tiff-bytes")
    aid1 = store.register_asset(pid, {"path": str(old_p), "sha256": "deadbeef" * 8, "kind": "raster", "width": 500, "height": 400})

    new_p = tmp_path / "new_dir" / "ortho.tif"
    new_p.parent.mkdir()
    new_p.write_bytes(b"fake-tiff-bytes")
    aid2 = store.register_asset(pid, {"path": str(new_p), "sha256": "deadbeef" * 8, "kind": "raster", "width": 500, "height": 400})
    assert aid1 == aid2

    rid = store.create_run(pid, "ortho_only", {})
    store.link_run_asset(rid, aid2, role="inference_input")
    jid = "job-refl-clear-01"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only"})
    store.persist_inference_result(jid, {
        "assets": [{
            "asset_id": aid2, "asset_path": str(new_p), "coordinate_space": "georeferenced", "width": 500, "height": 400,
            "detections": [
                {"id": "d-1", "class_index": 1, "class_id": 101, "confidence": 0.88, "polygon": [[10, 10], [40, 10], [40, 40], [10, 40]]},
            ],
        }]
    })
    store.update_job(jid, status="completed", phase="completed")

    upd = store.update_detections_temperatures(
        jid,
        {"d-1": {"t_max_c": 58.4, "t_min_c": 42.1, "delta_t_c": 16.3, "measurement_state": "radiometric_calibrated", "measurement_quality": "reflectance_map_far_field_healthy_block_core"}},
        reflectance_map_path="/tmp/site_reflectance.tif",
    )
    assert upd["updated_count"] == 1
    page_after_refl = store.list_detections_page(rid, asset_path=str(new_p))
    assert page_after_refl["total_count"] == 1
    assert page_after_refl["items"][0]["t_max_c"] == 58.4
    assert page_after_refl["items"][0]["delta_t_c"] == 16.3

    cleared = store.clear_all_detections(jid, asset_path=str(new_p))
    assert cleared["cleared_count"] == 1
    assert store.list_detections_page(rid, asset_path=str(new_p))["total_count"] == 0

    render_ui_html.cache_clear()
    html = render_ui_html()
    for token in (
        "reflectanceMapPath",
        "reflectanceUploadFile",
        "attachReflectancePath",
        "btnApplyReflectanceMap",
        "applyReflectanceMapToActiveJob",
        "btnClearAllDetections",
        "clearAllDetectionsOnRun",
        "openOrthomosaicManualWorkspace",
        "missedGeojsonIncludeLayout",
        "missedGeojsonReplaceExisting",
        "btnReplaceWithGeojson",
        "btnDetVertexMode",
        "toggleVertexFreeMode",
        "btnDet3PtTool",
        "btnDetSplitTool",
        "btnDetMergeBtn",
        "btnDetOrthoBtn",
        "btnDetNegTool",
        "saveSelectedBoxAsNegativeSample",
        "detQuickReviewHud",
        "detThermalSummaryCard",
        "epCategoryFilter",
        "copyEndpointCurl",
    ):
        assert token in html, f"Missing UI token in v2.9.41: {token}"
