"""Regression tests for SolarPV v2.9.59:
- P for Draw Polygon (`poly4`) and H for Pan Map (`toggleHand('D')`) mutual-exclusion shortcuts in Detect & Review
- Centered 1024x1024 TileWindow export when a user draws a missed-issue OBB straddling an internal tile seam
- Automatic `missed_diagnosis` root-cause attribution + `[Why missed: ...]` tagging + persistent diagnostic logs
  (`logs/missed_detections_diagnostics.log` and `.jsonl`) when user adds manual boxes or imports missed GeoJSON issues
- On-demand `check_issue_in_raw_images` verifying whether an orthomosaic missed issue is physically present in covering raw thermal images.
"""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
from PIL import Image


def test_p_draw_polygon_h_pan_shortcuts_and_missed_log_ui_wiring() -> None:
    from thermoai import __version__

    assert __version__ == "2.9.59"
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")

    assert 'id="btnDetPoly4Tool" onclick="setDetVectorTool(\'poly4\')"' in html
    assert "if (k === 'p') { e.preventDefault(); setDetVectorTool('poly4'); }" in html
    assert "if (D.vectorTool === 'poly4')" in html
    assert "toggleHand('D')" in html

    assert 'id="detMissedDiagCard"' in html
    assert 'id="btnCheckIssueInRaw"' in html
    assert "checkSelectedIssueInRawImages()" in html
    assert "viewWorkerLog('missed','detectWorkerLogBox')" in html


def test_missed_issue_root_cause_diagnosis_logs_and_raw_image_presence_check(tmp_path: Path) -> None:
    from thermoai.export import build_inference_geojson
    from thermoai.missed_diagnostics import (
        check_issue_in_raw_images,
        missed_diagnostics_log_paths,
    )
    from thermoai.missed_geojson_import import import_missed_issues_from_geojson
    from thermoai.routes.detection_actions import save_reviewed_missed_issue
    from thermoai.schemas import ReviewedMissedIssueRequest
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "app_home"
    app_home.mkdir(parents=True)
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    # 2048x1200 orthomosaic -> 1024x1024 overlap=0.2 has fixed tiles [0..1024], [819..1843], [1024..2048]
    ortho_arr = np.full((1200, 2048, 3), 110, dtype=np.uint8)
    ortho_arr[250:290, 250:290] = (235, 220, 200)
    ortho_arr[300:340, 500:540] = (113, 112, 111)
    ortho_path = tmp_path / "site_ortho.png"
    Image.fromarray(ortho_arr).save(ortho_path)

    raw_dir = tmp_path / "raw_frames"
    raw_dir.mkdir()
    raw1_ck = np.full((512, 640), 31815, dtype=np.uint16)
    raw1_ck[120:150, 120:150] = 33315  # +15.0°C hotspot at projected raw box (125..145, 125..145)
    raw1_path = raw_dir / "DJI_0001_T.tif"
    Image.fromarray(raw1_ck, mode="I;16").save(raw1_path)

    # Healthy second raw frame with gentle normal 0.3°C ambient variation (no hotspot)
    raw2_ck = np.full((512, 640), 31815, dtype=np.uint16)
    raw2_ck[:256, :] = 31785
    raw2_path = raw_dir / "DJI_0002_T.tif"
    Image.fromarray(raw2_ck, mode="I;16").save(raw2_path)

    h_raw_to_ortho = [[2.0, 0.0, 0.0], [0.0, 2.0, 0.0], [0.0, 0.0, 1.0]]
    transform = [0.05, 0.0, 500000.0, 0.0, -0.05, 1500000.0]

    aid = store.register_asset(pid, {"path": str(ortho_path), "kind": "image", "width": 2048, "height": 1200})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    job_id = "job-diag-51"
    store.create_job(job_id, pid, rid, "inference", {
        "mode": "orthomosaic_with_raw_fallback",
        "module_type": "crystalline_silicon",
        "conf": 0.25,
        "iou": 0.45,
        "tile_profile": "1024x1024",
        "overlap": 0.20,
    })
    run_result = {
        "module_type": "crystalline_silicon",
        "registration": {
            "registration_attempts": [
                {"image_path": str(raw1_path), "image_name": raw1_path.name, "status": "registered", "homography": h_raw_to_ortho, "width": 640, "height": 512},
                {"image_path": str(raw2_path), "image_name": raw2_path.name, "status": "registered", "homography": h_raw_to_ortho, "width": 640, "height": 512},
            ],
        },
        "assets": [{
            "asset_id": aid,
            "asset_path": str(ortho_path),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:32643",
            "transform": transform,
            "width": 2048,
            "height": 1200,
            "detections": [],
        }],
    }
    store.persist_inference_result(job_id, run_result)
    store.update_job(job_id, status="completed", phase="completed", result=run_result)

    # 1. User draws a manual polygon across the tile seam (x=805..1040 straddles Tile 0 [0..1024] & Tile 1 [819..1843])
    saved_seam = save_reviewed_missed_issue(
        store, app_home, job_id,
        ReviewedMissedIssueRequest(
            asset_path=str(ortho_path),
            annotation_id="man-seam-001",
            class_index=1,
            polygon=[[805.0, 200.0], [1040.0, 200.0], [1040.0, 260.0], [805.0, 260.0]],
            notes="Found missed row issue",
        ),
    )
    assert saved_seam["missed_diagnosis"]["reason_code"] == "tile_boundary_split"
    assert "[Why missed:" in saved_seam["notes"]
    assert Path(saved_seam["image_path"]).is_file()

    # 2. User imports a missed GeoJSON issue (vegetation -> consolidated to hotspot on Poly!) at faint low-contrast spot
    imp = import_missed_issues_from_geojson(
        store=store,
        app_home=app_home,
        job_id=job_id,
        asset_path=str(ortho_path),
        geojson_data={
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
            "features": [{
                "type": "Feature",
                "properties": {"class_name": "vegetation"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[500025.0, 1499985.0], [500027.0, 1499985.0], [500027.0, 1499983.0], [500025.0, 1499983.0], [500025.0, 1499985.0]]],
                },
            }],
        },
    )
    assert imp["imported_missed_count"] == 1
    imp_id = imp["imported_ids"][0]
    page_items = {d["id"]: d for d in store.list_detections_page(rid, limit=20)["items"]}
    assert page_items[imp_id]["class_name"] == "hotspot"
    assert page_items[imp_id]["missed_diagnosis"]["reason_code"] == "low_orthomosaic_thermal_contrast"
    assert "[Why missed:" in page_items[imp_id]["notes"]

    # 3. Check in Raw Images #1: at (500..540, 300..340 -> raw 250..270, 150..170), neither raw frame is hot -> NOT PRESENT!
    chk_absent = check_issue_in_raw_images(
        app_home=app_home, store=store, job_id=job_id,
        detection_id=imp_id, asset_path=str(ortho_path),
        polygon=[[500.0, 300.0], [540.0, 300.0], [540.0, 340.0], [500.0, 340.0]],
        class_index=1, probe_model=False,
    )
    assert chk_absent["checked_frame_count"] == 2
    assert chk_absent["present_in_raw_images"] is False
    assert chk_absent["missed_diagnosis"]["reason_code"] == "not_present_in_covering_raw_images"

    # 4. Check in Raw Images #2: at (250..290, 250..290 -> raw 125..145, 125..145), raw1_ck has +15.0°C hotspot -> PRESENT!
    chk_present = check_issue_in_raw_images(
        app_home=app_home, store=store, job_id=job_id,
        asset_path=str(ortho_path),
        polygon=[[250.0, 250.0], [290.0, 250.0], [290.0, 290.0], [250.0, 290.0]],
        class_index=1, probe_model=False,
    )
    assert chk_present["checked_frame_count"] == 2
    assert chk_present["present_in_raw_images"] is True
    assert chk_present["max_raw_delta_t_c"] is not None and chk_present["max_raw_delta_t_c"] >= 10.0
    assert "PRESENT in 1/2" in chk_present["verdict_summary"]

    # 5. GeoJSON export preserves missed_reason_code and missed_reason on diagnosed defects!
    refreshed_items = store.list_detections_page(rid, limit=20)["items"]
    fc = build_inference_geojson([{
        "asset_id": aid,
        "asset_path": str(ortho_path),
        "run_id": rid,
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": transform,
        "width": 2048,
        "height": 1200,
        "detections": [
            {**d, "class_index": d["model_index"], "polygon": d["geometry"]["polygon"]}
            for d in refreshed_items
        ],
    }])
    props_by_id = {f["id"]: f["properties"] for f in fc["features"]}
    assert props_by_id["man-seam-001"]["missed_reason_code"] == "tile_boundary_split"
    assert props_by_id[imp_id]["missed_reason_code"] == "not_present_in_covering_raw_images"

    # 6. Persistent diagnostic log files exist and contain all root-cause entries
    txt_log, jsonl_log = missed_diagnostics_log_paths(app_home)
    assert txt_log.is_file() and jsonl_log.is_file()
    lines_j = [json.loads(line) for line in jsonl_log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines_j) >= 4
    codes_logged = {entry["reason_code"] for entry in lines_j}
    assert {"tile_boundary_split", "low_orthomosaic_thermal_contrast", "not_present_in_covering_raw_images"}.issubset(codes_logged)
