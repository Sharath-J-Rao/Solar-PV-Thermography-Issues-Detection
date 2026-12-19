"""Regression tests for v2.9.33 full-asset canvas rendering of imported GeoJSON missed issues (>100 boxes) + Cycle 5/6 audit fixes (email delivery hydration, hosted RBAC/path-jail, GeoJSON excluded/rejected filter, VLM NoData scaling)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image


def test_full_asset_canvas_loads_all_imported_geojson_boxes_beyond_100_page_limit() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "pageSize: 2000" in html
    assert "while (allRawItems.length < 20000)" in html
    assert "v.slice(start, start + DETECTION_TABLE_PAGE_SIZE)" in html
    assert 'id="fSource"' in html
    assert "#ff2bf2" in html or "#fbbf24" in html


def test_email_enqueue_rehydrates_compacted_detections_and_ignores_excluded(tmp_path: Path) -> None:
    from thermoai.email_delivery import connect, enqueue
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "home"
    app_home.mkdir(parents=True)
    store = SQLiteStore(app_home / "app.sqlite3")
    proj = store.ensure_default_project()
    pid = proj["id"]

    ortho_path = tmp_path / "ortho.png"
    Image.new("RGB", (200, 200), (100, 100, 100)).save(ortho_path)
    asset_id = store.register_asset(pid, {"path": str(ortho_path), "kind": "image", "width": 200, "height": 200})
    run_id = store.create_run(pid, "ortho_only", {})
    store.link_run_asset(run_id, asset_id, role="inference_input")

    job_id = "job-email-01"
    store.create_job(job_id, pid, run_id, "inference", {"mode": "orthomosaic_only"})
    store.persist_inference_result(job_id, {
        "assets": [{
            "asset_id": asset_id,
            "asset_path": str(ortho_path),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:32643",
            "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0],
            "width": 200,
            "height": 200,
            "detections": [
                {"id": "det-keep", "class_index": 1, "class_id": 101, "confidence": 0.91, "polygon": [[10.0, 10.0], [30.0, 10.0], [30.0, 40.0], [10.0, 40.0]], "detection_source": "orthomosaic"},
                {"id": "det-excl", "class_index": 2, "class_id": 102, "confidence": 0.72, "polygon": [[60.0, 10.0], [80.0, 10.0], [80.0, 40.0], [60.0, 40.0]], "detection_source": "orthomosaic"},
            ],
        }],
    })
    store.set_detection_excluded("det-excl", True)

    compacted_result = {
        "detections_compacted": True,
        "assets": [{
            "asset_id": asset_id,
            "asset_path": str(ortho_path),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:32643",
            "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0],
            "width": 200,
            "height": 200,
            "detection_count": 2,
        }],
    }

    delivery_id = enqueue(
        app_home, job_id, compacted_result,
        manual=True, project_id=pid, store=store, run_id=run_id,
    )
    with connect(app_home) as db:
        row = db.execute("SELECT payload FROM deliveries WHERE id=?", (delivery_id,)).fetchone()
    assert row is not None
    parsed = json.loads(bytes(row[0]).decode("utf-8"))
    assert parsed["type"] == "FeatureCollection"
    assert len(parsed["features"]) == 1
    assert parsed["features"][0]["id"] == "det-keep"

    inline_result = {
        "assets": [{
            "asset_id": asset_id,
            "asset_path": str(ortho_path),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:32643",
            "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0],
            "width": 200,
            "height": 200,
            "detections": [
                {"id": "d1", "class_index": 1, "confidence": 0.9, "polygon": [[10, 10], [30, 10], [30, 40], [10, 40]], "excluded": False},
                {"id": "d2", "class_index": 2, "confidence": 0.7, "polygon": [[60, 10], [80, 10], [80, 40], [60, 40]], "excluded": True},
            ],
        }],
    }
    inline_id = enqueue(app_home, "job-email-02", inline_result, manual=True)
    with connect(app_home) as db:
        row2 = db.execute("SELECT payload FROM deliveries WHERE id=?", (inline_id,)).fetchone()
    parsed2 = json.loads(bytes(row2[0]).decode("utf-8"))
    assert len(parsed2["features"]) == 1


def test_hosted_rbac_and_hosted_input_path_confinement(tmp_path: Path) -> None:
    from thermoai.auth import required_role_for_request
    from thermoai.routes.detection_actions import _constrain_hosted_input_path

    assert required_role_for_request("POST", "/api/v1/detect/job-1/save-all") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/detect/job-1/import-missed-geojson") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/detect/job-1/project-single-issue") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/train/ai/review/mutate") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/train/ai/review/batch") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/plugin/detections/det-1/review") == "reviewer"

    data_root = tmp_path / "data_root"
    data_root.mkdir(parents=True)
    inside = data_root / "site_manual.geojson"
    inside.write_text("{}", encoding="utf-8")
    outside = tmp_path / "secret_outside.geojson"
    outside.write_text("{}", encoding="utf-8")

    resolved = _constrain_hosted_input_path("site_manual.geojson", hosted_data_root=data_root)
    assert Path(resolved) == inside.resolve()

    for bad in ("../secret_outside.geojson", str(outside)):
        blocked = False
        try:
            _constrain_hosted_input_path(bad, hosted_data_root=data_root)
        except ValueError:
            blocked = True
        assert blocked, f"Expected hosted path jail to block {bad}"


def test_missed_geojson_importer_skips_excluded_and_rejected_features(tmp_path: Path) -> None:
    from thermoai.missed_geojson_import import import_missed_issues_from_geojson
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "home"
    app_home.mkdir(parents=True)
    store = SQLiteStore(app_home / "app.sqlite3")
    proj = store.ensure_default_project()
    pid = proj["id"]

    ortho_path = tmp_path / "ortho.png"
    Image.new("RGB", (400, 300), (105, 105, 105)).save(ortho_path)
    asset_id = store.register_asset(pid, {"path": str(ortho_path), "kind": "image", "width": 400, "height": 300})
    run_id = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(run_id, asset_id, role="inference_input")

    job_id = "job-geo-skip-01"
    store.create_job(job_id, pid, run_id, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    store.update_job(job_id, status="completed", phase="completed", result={
        "detections_compacted": True,
        "module_type": "crystalline_silicon",
        "assets": [{
            "asset_id": asset_id,
            "asset_path": str(ortho_path),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:32643",
            "transform": [0.10, 0.0, 500000.0, 0.0, -0.10, 1435000.0],
            "width": 400,
            "height": 300,
            "detection_count": 0,
        }],
    })

    geojson_doc = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
        "features": [
            {
                "type": "Feature",
                "properties": {"class_name": "hotspot", "review_status": "rejected"},
                "geometry": {"type": "Polygon", "coordinates": [[[500004.0, 1434996.0], [500006.0, 1434996.0], [500006.0, 1434992.0], [500004.0, 1434992.0], [500004.0, 1434996.0]]]},
            },
            {
                "type": "Feature",
                "properties": {"class_name": "diode_failure", "excluded": True},
                "geometry": {"type": "Polygon", "coordinates": [[[500010.0, 1434996.0], [500012.0, 1434996.0], [500012.0, 1434992.0], [500010.0, 1434992.0], [500010.0, 1434996.0]]]},
            },
            {
                "type": "Feature",
                "properties": {"class_name": "hotspot", "review_status": "confirmed"},
                "geometry": {"type": "Polygon", "coordinates": [[[500020.0, 1434996.0], [500022.0, 1434996.0], [500022.0, 1434992.0], [500020.0, 1434992.0], [500020.0, 1434996.0]]]},
            },
        ],
    }

    res = import_missed_issues_from_geojson(
        store=store, app_home=app_home, job_id=job_id,
        asset_path=str(ortho_path), geojson_data=geojson_doc,
    )
    assert res["excluded_or_rejected_skipped"] == 2
    assert res["imported_missed_count"] == 1


def test_vlm_scale_channel_ignores_masked_nodata_sentinels() -> None:
    from thermoai.vlm_review import _scale_channel

    raw = np.linspace(30.0, 60.0, 400, dtype=np.float32).reshape(20, 20)
    raw[:3, :] = -9999.0
    masked = np.ma.masked_equal(raw, -9999.0)

    scaled = _scale_channel(masked)
    assert np.all(scaled[:3, :] == 0)
    valid_pixels = scaled[3:, :]
    assert int(valid_pixels.min()) < 25
    assert int(valid_pixels.max()) > 235
