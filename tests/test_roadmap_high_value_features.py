from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from thermoai.api import create_app
from thermoai.geo_nms import GeoNMSConfig, geospatial_nms
from thermoai.ui import render_ui_html


def test_geospatial_nms_suppresses_ground_duplicates() -> None:
    detections = [
        {
            "id": "d1",
            "class_index": 0,
            "confidence": 0.90,
            "geo_polygon": [[100.0, 200.0], [102.0, 200.0], [102.0, 202.0], [100.0, 202.0]],
            "camera_pose": {"pitch_deg": 2.0, "roll_deg": 1.0},
        },
        {
            "id": "d2",
            "class_index": 0,
            "confidence": 0.85,
            "geo_polygon": [[100.2, 200.1], [102.1, 200.1], [102.1, 202.1], [100.2, 202.1]],
            "camera_pose": {"pitch_deg": 15.0, "roll_deg": 10.0},
        },
        {
            "id": "d3",
            "class_index": 1,
            "confidence": 0.70,
            "geo_polygon": [[100.1, 200.1], [102.0, 200.1], [102.0, 202.0], [100.1, 202.0]],
        },
    ]
    kept = geospatial_nms(detections, config=GeoNMSConfig(iou_threshold=0.4, class_agnostic=False))
    assert [item["id"] for item in kept] == ["d1", "d3"]

    kept_agnostic = geospatial_nms(detections, config=GeoNMSConfig(iou_threshold=0.4, class_agnostic=True))
    assert [item["id"] for item in kept_agnostic] == ["d1"]


def test_vlm_detection_ui_is_linked_to_selected_issue() -> None:
    html = render_ui_html()
    assert "vlmFocusedCrop" in html
    assert "updateVlmFocusedIssue" in html
    assert "analyzeFocusedDetectionWithVLM" in html
    assert "/detections/' + encodeURIComponent(d.id) + '/crop" in html


def test_detection_crop_project_report_and_page_filters(tmp_path: Path) -> None:
    app = create_app(tmp_path / "app.sqlite3")
    client = TestClient(app)

    proj = client.post("/api/v1/projects", json={"name": "Site Alpha"})
    assert proj.status_code == 201
    project_id = proj.json()["id"]

    report_json = client.get(f"/api/v1/projects/{project_id}/report?format=json")
    assert report_json.status_code == 200
    assert report_json.json()["project_id"] == project_id

    report_csv = client.get(f"/api/v1/projects/{project_id}/report?format=csv")
    assert report_csv.status_code == 200
    assert "run_id,mode,status,created_at,detection_count" in report_csv.text

    # Verify detection crop endpoint works on persisted detection
    img_path = tmp_path / "thermal.png"
    Image.new("RGB", (64, 64), color=(255, 120, 40)).save(img_path)

    import json as _json
    store = app.state.store
    run_id = store.create_run(project_id, "images_only_batch", {})
    asset_id = store.register_asset(project_id, {"path": str(img_path), "coordinate_space": "pixel"})
    store.link_run_asset(run_id, asset_id, "source")
    with store.transaction() as conn:
        conn.execute(
            "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,measurement_json,notes,review_status,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                "det-crop-1",
                run_id,
                asset_id,
                0,
                "cell_hot",
                0.91,
                _json.dumps({"polygon": [[10, 10], [30, 10], [30, 30], [10, 30]]}),
                "{}",
                "",
                "needs_review",
                "2026-12-14T00:00:00Z",
            ),
        )
    job_id = "job-crop-1"
    store.create_job(job_id, project_id, run_id, "inference", {"mode": "standalone_thermal_batch"})
    store.update_job(job_id, status="completed", result={"run_id": run_id})

    crop_resp = client.get(f"/api/v1/detect/{job_id}/detections/det-crop-1/crop")
    assert crop_resp.status_code == 200
    assert crop_resp.headers["content-type"].startswith("image/jpeg")
    assert len(crop_resp.content) > 100

    page_filtered = client.get(f"/api/v1/runs/{run_id}/detections/page?min_confidence=0.9&search=cell_hot")
    assert page_filtered.status_code == 200
    assert len(page_filtered.json()["items"]) == 1

    page_empty = client.get(f"/api/v1/runs/{run_id}/detections/page?min_confidence=0.95")
    assert page_empty.status_code == 200
    assert page_empty.json()["items"] == []
