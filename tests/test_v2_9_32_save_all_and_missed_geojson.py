"""Regression tests for v2.9.32 Detect & Review Save All (latest-change-wins), in-place manual box updates in Reviewed Missed Issues, and importing only missed issues from a manual GeoJSON."""
from __future__ import annotations

from pathlib import Path
from PIL import Image


def test_modified_manual_box_updates_reviewed_missed_issues_in_place_and_deletes_cleanly(tmp_path: Path) -> None:
    from thermoai.annotation import (
        delete_reviewed_missed_issue,
        export_reviewed_missed_issue,
        list_review_dataset_yamls,
    )
    from thermoai.config import canonical_class_entries, canonical_class_taxonomy

    img_path = tmp_path / "thermal_frame.png"
    Image.new("RGB", (512, 512), (90, 90, 90)).save(img_path)
    out_root = tmp_path / "reviewed_missed_issues" / "proj-1"

    entries = {int(c["model_index"]): int(c["class_id"]) for c in canonical_class_entries()}
    tax = canonical_class_taxonomy()

    first = export_reviewed_missed_issue(
        asset_path=img_path,
        polygon=[[40, 40], [120, 40], [120, 140], [40, 140]],
        class_id=entries[1],
        class_index=1,
        output_root=out_root,
        annotation_id="man-box123456",
        project_id="proj-1",
        job_id="job-1",
        taxonomy=tax,
    )
    assert first["created"] is True
    assert first["updated"] is False
    assert first["sample_count"] == 1
    first_dir = Path(first["dataset_dir"])
    assert first_dir.is_dir()

    second = export_reviewed_missed_issue(
        asset_path=img_path,
        polygon=[[60, 50], [150, 50], [150, 170], [60, 170]],
        class_id=entries[2],
        class_index=2,
        output_root=out_root,
        annotation_id="man-box123456",
        project_id="proj-1",
        job_id="job-1",
        taxonomy=tax,
    )
    assert second["created"] is False
    assert second["updated"] is True
    assert second["sample_count"] == 1
    assert not first_dir.exists()
    yamls = list_review_dataset_yamls(out_root)
    assert len(yamls) == 1
    label_files = list((yamls[0].parent / "labels").glob("*.txt"))
    assert len(label_files) == 1
    assert label_files[0].read_text(encoding="utf-8").strip().startswith("2 ")

    removed = delete_reviewed_missed_issue(output_root=out_root, annotation_id="man-box123456")
    assert removed is True
    assert list_review_dataset_yamls(out_root) == []


def test_import_missed_issues_from_manual_geojson_skips_detected_and_adds_only_missed(tmp_path: Path) -> None:
    from thermoai.annotation import list_review_dataset_yamls
    from thermoai.missed_geojson_import import import_missed_issues_from_geojson
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "app_home"
    app_home.mkdir(parents=True)
    store = SQLiteStore(app_home / "app.sqlite3")
    proj = store.ensure_default_project()
    pid = proj["id"]

    ortho_path = tmp_path / "site_ortho.png"
    Image.new("RGB", (600, 400), (110, 110, 110)).save(ortho_path)
    transform = [0.10, 0.0, 500000.0, 0.0, -0.10, 1435000.0]

    asset_id = store.register_asset(pid, {"path": str(ortho_path), "kind": "image", "width": 600, "height": 400})
    run_id = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(run_id, asset_id, role="inference_input")

    job_id = "job-ortho-geojson-01"
    store.create_job(job_id, pid, run_id, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    initial_result = {
        "module_type": "crystalline_silicon",
        "assets": [{
            "asset_id": asset_id,
            "asset_path": str(ortho_path),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:32643",
            "transform": transform,
            "width": 600,
            "height": 400,
            "detections": [{
                "id": "det-already-01",
                "class_index": 1,
                "class_id": 101,
                "confidence": 0.89,
                "polygon": [[50.0, 50.0], [70.0, 50.0], [70.0, 90.0], [50.0, 90.0]],
                "detection_source": "orthomosaic",
            }],
        }],
    }
    store.persist_inference_result(job_id, initial_result)
    store.update_job(job_id, status="completed", phase="completed", result={
        "detections_compacted": True,
        "module_type": "crystalline_silicon",
        "assets": [{
            "asset_id": asset_id,
            "asset_path": str(ortho_path),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:32643",
            "transform": transform,
            "width": 600,
            "height": 400,
            "detection_count": 1,
        }],
    })

    manual_geojson = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
        "features": [
            {
                "type": "Feature",
                "properties": {"class_display_name": "Bypass Diode Active"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[500005.1, 1434994.9], [500006.9, 1434994.9], [500006.9, 1434991.1], [500005.1, 1434991.1], [500005.1, 1434994.9]]],
                },
            },
            {
                "type": "Feature",
                "properties": {"class_name": "diode_failure", "notes": "Manual QC missed diode"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[500020.0, 1434990.0], [500022.0, 1434990.0], [500022.0, 1434986.0], [500020.0, 1434986.0], [500020.0, 1434990.0]]],
                },
            },
            {
                "type": "Feature",
                "properties": {"class_name": "table"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[500001.0, 1434999.0], [500050.0, 1434999.0], [500050.0, 1434970.0], [500001.0, 1434970.0], [500001.0, 1434999.0]]],
                },
            },
        ],
    }

    report = import_missed_issues_from_geojson(
        store=store,
        app_home=app_home,
        job_id=job_id,
        asset_path=str(ortho_path),
        geojson_data=manual_geojson,
    )
    assert report["total_geojson_features"] == 3
    assert report["already_detected_skipped"] == 1
    assert report["layout_features_skipped"] == 1
    assert report["imported_missed_count"] == 1
    imported_id = report["imported_ids"][0]
    assert imported_id.startswith("man-geo-")

    page = store.list_detections_page(run_id, limit=50)
    by_id = {d["id"]: d for d in page["items"]}
    assert set(by_id) == {"det-already-01", imported_id}
    assert by_id[imported_id]["manual"] is True
    assert by_id[imported_id]["saved_to_training"] is True
    assert by_id[imported_id]["model_index"] == 2
    assert "Manual QC missed diode" in by_id[imported_id]["notes"]

    yamls = list_review_dataset_yamls(app_home / "reviewed_missed_issues" / pid)
    assert len(yamls) == 1

    report_repeat = import_missed_issues_from_geojson(
        store=store,
        app_home=app_home,
        job_id=job_id,
        asset_path=str(ortho_path),
        geojson_data=manual_geojson,
    )
    assert report_repeat["imported_missed_count"] == 0
    assert report_repeat["already_detected_skipped"] == 2


def test_ui_exposes_save_all_and_missed_geojson_importer() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="btnSaveAllDetections"' in html
    assert 'id="btnSaveAllReviewPanel"' in html
    assert 'onclick="saveAllDetectionChanges()"' in html
    assert "/save-all" in html
    assert 'id="missedGeojsonImportDetails"' in html
    assert 'id="btnImportMissedGeojson"' in html
    assert "/import-missed-geojson" in html
    assert "importMissedIssuesFromGeoJSON()" in html
