from contextlib import closing
from pathlib import Path
from fastapi.testclient import TestClient
from thermoai.api import create_app


def test_ui_and_review_endpoint(tmp_path: Path) -> None:
    app = create_app(tmp_path / "test.sqlite")
    client = TestClient(app)

    ui = client.get("/")
    assert ui.status_code == 200
    assert f"<title>{app.title}</title>" in ui.text
    assert app.title == "HelioRise — Solar PV Thermography Workstation"
    # A VLM rule category is distinct from a per-detection severity field.
    assert 'label: "Severity"' not in ui.text
    assert 'name="severity"' not in ui.text

    # Create a real persisted detection so the review endpoint exercises the database path.
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "images_only_batch", {})
    with store.transaction() as conn:
        conn.execute(
            "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,measurement_json,notes,review_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            ("det-00001", run_id, None, 0, 100, 0.95, "{}", "{}", "", "needs_review", "2026-12-11T00:00:00+00:00"),
        )

    rev = client.post(
        "/api/v1/detections/det-00001/review",
        json={"status": "confirmed", "notes": "Verified hotspot"},
    )
    assert rev.status_code == 200
    data = rev.json()
    assert data["detection_id"] == "det-00001"
    assert "severity" not in data
    assert data["notes"] == "Verified hotspot"
    assert data["status"] == "confirmed"
    assert store.list_detections(run_id)[0]["notes"] == "Verified hotspot"


def test_inference_model_registration_preserves_training_gsd_metadata(tmp_path: Path) -> None:
    app = create_app(tmp_path / "model-gsd-metadata.sqlite")
    store = app.state.store
    project = store.ensure_default_project()
    weights = tmp_path / "model.pt"
    weights.write_bytes(b"test checkpoint bytes")
    training_gsd = {
        "median_m_per_px": 0.045, "min_m_per_px": 0.04, "max_m_per_px": 0.05,
        "source_count": 2, "method": "test_dataset_metadata",
    }

    model_id = store.register_model_version(
        project["id"], "test-model", weights, framework="ultralytics-yolo26-obb",
        metadata={"role": "trained_model", "training_gsd": training_gsd},
    )
    repeated_id = store.register_model_version(
        project["id"], "test-model", weights, framework="ultralytics-yolo26-obb",
        metadata={"role": "inference_checkpoint", "class_count": 41},
    )

    assert repeated_id == model_id
    stored = store.get_model_version(model_id)
    assert stored["metadata"]["training_gsd"] == training_gsd
    assert stored["metadata"]["role"] == "inference_checkpoint"
    assert stored["metadata"]["class_count"] == 41


def test_training_endpoint_validates_class_names_without_nameerror(tmp_path: Path) -> None:
    """An invalid one-class YAML should return a validation error, not NameError."""
    app = create_app(tmp_path / "training-validation.sqlite")
    client = TestClient(app)
    data_yaml = tmp_path / "invalid_classes.yaml"
    data_yaml.write_text("nc: 1\nnames: [hotspot]\n", encoding="utf-8")

    response = client.post(
        "/api/v1/train",
        json={"data_yaml": str(data_yaml), "imgsz_h": 640, "imgsz_w": 512},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "complete configured QC taxonomy" in detail
    assert "validate_class_names" not in detail
    # Invalid standalone YAML must be rejected synchronously, before the worker
    # launcher persists a queued job or reserves the training slot.
    assert app.state.active_training_job_id is None
    assert app.state.training_run_lock.locked() is False


def test_training_endpoint_rejects_missing_standalone_yaml_before_worker_start(tmp_path: Path) -> None:
    app = create_app(tmp_path / "missing-training-yaml.sqlite")
    client = TestClient(app)

    response = client.post(
        "/api/v1/train",
        json={"data_yaml": str(tmp_path / "missing.yaml"), "imgsz_h": 640, "imgsz_w": 512},
    )

    assert response.status_code == 422
    assert "Standalone dataset YAML does not exist" in response.json()["detail"]
    assert app.state.active_training_job_id is None
    assert app.state.training_run_lock.locked() is False


def test_onnx_provider_setting_is_wired_and_status_endpoint_is_available(tmp_path: Path) -> None:
    app = create_app(tmp_path / "onnx-provider.sqlite")
    client = TestClient(app)
    schema = client.get("/api/v1/settings/schema").json()
    detection = next(section for section in schema["sections"] if section["id"] == "DETECTION")
    provider = next(field for group in detection["groups"] for field in group["fields"] if field["key"] == "Provider")
    assert provider["wired"] is True
    assert "DmlExecutionProvider" in provider["options"]
    update = client.put("/api/v1/settings", json={"values": {"DETECTION": {"Provider": "DmlExecutionProvider"}}})
    assert update.status_code == 200
    assert update.json()["DETECTION"]["Provider"] == "DmlExecutionProvider"
    status = client.get("/api/v1/system/onnx-providers")
    assert status.status_code == 200
    assert status.json()["configured_provider"] == "DmlExecutionProvider"


def test_paginated_run_detections_use_stable_keyset_cursor(tmp_path: Path) -> None:
    app = create_app(tmp_path / "detection-pages.sqlite")
    client = TestClient(app)
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "images_only_batch", {})
    with store.transaction() as conn:
        for index in range(7):
            conn.execute(
                "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,measurement_json,notes,review_status,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (f"page-{index:02d}", run_id, None, 0, 100, 0.9, "{}", "{}", "", "needs_review",
                 "2026-12-12T00:00:00+00:00"),
            )

    with closing(store.connect()) as conn:
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE id=9").fetchone() is not None
        indexes = {row["name"] for row in conn.execute("PRAGMA index_list(detections)")}
        assert "idx_detections_run_created" in indexes

    first = client.get(f"/api/v1/runs/{run_id}/detections/page?limit=3")
    assert first.status_code == 200
    first_page = first.json()
    assert [item["id"] for item in first_page["items"]] == ["page-00", "page-01", "page-02"]
    assert first_page["total_count"] == 7
    assert first_page["has_more"] is True
    assert first_page["next_cursor"]

    second = client.get(
        f"/api/v1/runs/{run_id}/detections/page?limit=3&cursor={first_page['next_cursor']}"
    )
    assert second.status_code == 200
    second_page = second.json()
    assert [item["id"] for item in second_page["items"]] == ["page-03", "page-04", "page-05"]
    assert second_page["total_count"] == 7
    assert second_page["has_more"] is True

    third = client.get(
        f"/api/v1/runs/{run_id}/detections/page?limit=3&cursor={second_page['next_cursor']}"
    )
    assert [item["id"] for item in third.json()["items"]] == ["page-06"]
    assert third.json()["has_more"] is False
    assert third.json()["next_cursor"] is None


def test_paginated_run_detections_reject_invalid_cursor(tmp_path: Path) -> None:
    app = create_app(tmp_path / "detection-cursor.sqlite")
    client = TestClient(app)
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "images_only_batch", {})

    response = client.get(f"/api/v1/runs/{run_id}/detections/page?cursor=not-a-valid-cursor")

    assert response.status_code == 422
    assert "Invalid detection pagination cursor" in response.json()["detail"]


def test_paginated_detection_api_supports_asset_class_and_review_filters(tmp_path: Path) -> None:
    """Filtered pages must count and return only detections matching every filter."""
    app = create_app(tmp_path / "filtered-detection-pages.sqlite")
    client = TestClient(app)
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "images_only_batch", {})

    asset_paths = [tmp_path / "first.tif", tmp_path / "second.tif"]
    for path in asset_paths:
        path.write_bytes(b"test")
    asset_ids = [
        store.register_asset(project["id"], {"asset_path": str(path), "source_type": "raw_image"})
        for path in asset_paths
    ]
    for asset_id in asset_ids:
        store.link_run_asset(run_id, asset_id, "inference_input")

    with store.transaction() as conn:
        records = [
            ("filter-a", asset_ids[0], 0, 100, "needs_review"),
            ("filter-b", asset_ids[0], 1, 101, "confirmed"),
            ("filter-c", asset_ids[1], 0, 100, "needs_review"),
        ]
        for detection_id, asset_id, model_index, class_id, review_status in records:
            conn.execute(
                "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,"
                "measurement_json,notes,review_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (detection_id, run_id, asset_id, model_index, class_id, 0.9,
                 '{"polygon": [[1,1],[2,1],[2,2],[1,2]]}', "{}", "", review_status,
                 "2026-12-12T00:00:00+00:00"),
            )

    response = client.get(
        f"/api/v1/runs/{run_id}/detections/page",
        params={"limit": 10, "asset_path": str(asset_paths[0]), "model_index": 1,
                "review_status": "confirmed"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_count"] == 1
    assert [item["id"] for item in payload["items"]] == ["filter-b"]
    assert payload["items"][0]["asset_path"] == str(asset_paths[0])
    assert payload["items"][0]["model_index"] == 1


def test_detection_job_summary_omits_geometry_arrays_but_keeps_asset_metadata(tmp_path: Path) -> None:
    """The summary bootstrap endpoint must not serialize polygon/detection arrays."""
    app = create_app(tmp_path / "compact-job-summary.sqlite")
    client = TestClient(app)
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "images_only_batch", {})
    job_id = "summary-job-001"
    store.create_job(job_id, project["id"], run_id, "inference", {"mode": "images_only_batch"})
    store.update_job(
        job_id, status="completed", phase="completed", message="Finished",
        result={
            "detection_count": 1,
            "assets": [{"asset_id": "asset-1", "asset_path": str(tmp_path / "a.tif"),
                        "width": 100, "height": 80, "detection_count": 1,
                        "detections": [{"id": "det-1", "polygon": [[1, 1], [2, 1], [2, 2], [1, 2]]}]}],
            "image_detection_assets": [{"asset_path": str(tmp_path / "raw.jpg"),
                                         "detections": [{"id": "det-raw"}]}],
            "image_zip_source_root": str(tmp_path),
        },
    )

    response = client.get(f"/api/v1/detect/{job_id}/summary")
    assert response.status_code == 200
    payload = response.json()
    assert payload["result"]["assets"][0]["asset_id"] == "asset-1"
    assert payload["result"]["assets"][0]["detection_count"] == 1
    assert "detections" not in payload["result"]["assets"][0]
    assert "image_detection_assets" not in payload["result"]
    assert payload["result"]["image_detection_asset_count"] == 1
    assert "image_zip_source_root" not in payload["result"]


def test_detection_summary_endpoint_returns_database_side_facets(tmp_path: Path) -> None:
    app = create_app(tmp_path / "detection-summary.sqlite")
    client = TestClient(app)
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "images_only_batch", {})
    source_path = tmp_path / "summary.tif"
    source_path.write_bytes(b"source")
    asset_id = store.register_asset(project["id"], {"asset_path": str(source_path), "source_type": "orthomosaic"})
    store.link_run_asset(run_id, asset_id, "inference_input")

    with store.transaction() as conn:
        rows = [
            ("summary-a", 0, 100, "needs_review", None),
            ("summary-b", 0, 100, "confirmed", None),
            ("summary-c", 1, 101, "needs_review", "2026-12-12T01:00:00+00:00"),
        ]
        for detection_id, model_index, class_id, review_status, excluded_at in rows:
            conn.execute(
                "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,"
                "measurement_json,notes,review_status,created_at,excluded_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (detection_id, run_id, asset_id, model_index, class_id, 0.9, "{}", "{}", "",
                 review_status, "2026-12-12T00:00:00+00:00", excluded_at),
            )

    response = client.get(f"/api/v1/runs/{run_id}/detections/summary", params={"asset_path": str(source_path)})
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_count"] == 3
    assert payload["active_count"] == 2
    assert payload["excluded_count"] == 1
    assert payload["status_counts"] == {"confirmed": 1, "needs_review": 1}
    assert payload["class_counts"] == [
        {"model_index": 0, "class_id": 100, "count": 2,
         "confirmed_count": 1, "needs_review_count": 1, "rejected_count": 0,
         "min_confidence": 0.9, "avg_confidence": 0.9, "max_confidence": 0.9,
         "confidence_buckets": {"lt_15": 0, "15_25": 0, "25_50": 0, "ge_50": 2}},
    ]
    assert payload["asset_counts"][0]["asset_path"] == str(source_path)
    assert payload["asset_counts"][0]["count"] == 2


def test_native_pixel_xyz_tile_api_returns_png_for_run_linked_raster(tmp_path: Path) -> None:
    import numpy as np
    import rasterio
    from PIL import Image
    from rasterio.transform import from_origin
    from io import BytesIO

    app = create_app(tmp_path / "native-tiles.sqlite")
    client = TestClient(app)
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "ortho_only", {})
    raster_path = tmp_path / "site-native.tif"
    values = np.zeros((3, 300, 280), dtype=np.uint8)
    values[0, :, :] = 220
    values[1, :, :] = 80
    values[2, :, :] = 20
    with rasterio.open(
        raster_path, "w", driver="GTiff", width=280, height=300, count=3,
        dtype="uint8", crs="EPSG:32643", transform=from_origin(500000, 1500000, 0.05, 0.05),
    ) as dataset:
        dataset.write(values)

    asset_id = store.register_asset(project["id"], {"asset_path": str(raster_path), "source_type": "orthomosaic"})
    store.link_run_asset(run_id, asset_id, "inference_input")

    info_response = client.get(
        f"/api/v1/runs/{run_id}/tiles/info", params={"asset_path": str(raster_path)}
    )
    assert info_response.status_code == 200
    info = info_response.json()
    assert info["scheme"] == "native-pixel-xyz"
    assert info["width"] == 280 and info["height"] == 300
    assert info["max_zoom"] == 1

    tile_response = client.get(f"/api/v1/runs/{run_id}/tiles/{asset_id}/1/0/0.png")
    assert tile_response.status_code == 200
    assert tile_response.headers["content-type"].startswith("image/png")
    assert tile_response.headers["x-tile-source-span"] == "256"
    tile = Image.open(BytesIO(tile_response.content))
    assert tile.size == (256, 256)
    assert tile.mode == "RGBA"


def test_native_pixel_xyz_tile_api_rejects_unlinked_assets_and_invalid_coordinates(tmp_path: Path) -> None:
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    app = create_app(tmp_path / "native-tiles-access.sqlite")
    client = TestClient(app)
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "ortho_only", {})
    raster_path = tmp_path / "unlinked.tif"
    with rasterio.open(
        raster_path, "w", driver="GTiff", width=256, height=256, count=1,
        dtype="uint8", crs="EPSG:32643", transform=from_origin(500000, 1500000, 0.05, 0.05),
    ) as dataset:
        dataset.write(np.ones((1, 256, 256), dtype=np.uint8))
    asset_id = store.register_asset(project["id"], {"asset_path": str(raster_path), "source_type": "orthomosaic"})

    unlinked = client.get(f"/api/v1/runs/{run_id}/tiles/{asset_id}/0/0/0.png")
    assert unlinked.status_code == 404

    store.link_run_asset(run_id, asset_id, "inference_input")
    invalid = client.get(f"/api/v1/runs/{run_id}/tiles/{asset_id}/0/1/0.png")
    assert invalid.status_code == 404


def test_compacted_job_restores_raw_frame_evidence_only_for_legacy_full_job_route(tmp_path: Path) -> None:
    from thermoai.inference_evidence import write_image_detection_evidence

    app = create_app(tmp_path / "evidence-restore.sqlite")
    client = TestClient(app)
    store = app.state.store
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "images_only_batch", {})
    job_id = "evidence-restore-001"
    store.create_job(job_id, project["id"], run_id, "inference", {"mode": "images_only_batch"})
    evidence = [{"asset_path": "frame-01.tif", "detections": [{"id": "raw-frame-detection"}]}]
    relative = write_image_detection_evidence(tmp_path, project["id"], job_id, evidence)
    store.update_job(job_id, status="completed", phase="completed", message="Done", result={
        "assets": [], "image_detection_evidence_ref": relative,
        "image_detection_asset_count": 1, "source_image_evidence_compacted": True,
    })

    summary = client.get(f"/api/v1/detect/{job_id}/summary")
    assert summary.status_code == 200
    assert "image_detection_assets" not in summary.json()["result"]
    assert summary.json()["result"]["image_detection_asset_count"] == 1

    full = client.get(f"/api/v1/detect/{job_id}")
    assert full.status_code == 200
    assert full.json()["result"]["image_detection_assets"] == evidence


def test_training_pause_resume_routes_use_worker_scoped_signal_files(tmp_path: Path) -> None:
    import os
    from thermoai.store import process_identity_for_pid

    app = create_app(tmp_path / "training-pause.sqlite")
    client = TestClient(app)
    store = app.state.store
    project = store.ensure_default_project()
    job_id = "pause-resume-job"
    run_id = store.create_training_run_job_if_idle(job_id, project["id"], {"dataset_parent": "dataset"})
    worker_root = app.state.home_dir / "cache" / "training_workers"
    worker_root.mkdir(parents=True, exist_ok=True)
    pause_file = worker_root / f"{job_id}.pause"
    cancel_file = worker_root / f"{job_id}.cancel"
    store.attach_worker_process(
        job_id, "training_process", os.getpid(), process_identity_for_pid(os.getpid()),
        metadata={"pause_file": str(pause_file), "cancel_file": str(cancel_file)},
    )

    paused = client.post(f"/api/v1/jobs/{job_id}/pause")
    assert paused.status_code == 200, paused.text
    assert paused.json()["status"] == "pause_requested"
    assert pause_file.is_file()
    latest = store.get_job_status(job_id)
    assert latest["progress"]["pause_state"] == "pause_requested"

    resumed = client.post(f"/api/v1/jobs/{job_id}/resume")
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["status"] == "running"
    assert not pause_file.exists()
    assert store.get_job_status(job_id)["progress"]["pause_state"] == "running"


def test_training_pause_resume_rejects_non_training_and_tampered_worker_paths(tmp_path: Path) -> None:
    import os
    from thermoai.store import process_identity_for_pid

    app = create_app(tmp_path / "training-pause-boundary.sqlite")
    client = TestClient(app)
    store = app.state.store
    project = store.ensure_default_project()
    other_job = "not-training-job"
    run_id = store.create_inference_run_job_if_idle(other_job, project["id"], "images_only_batch", None, {})
    store.attach_worker_process(other_job, "inference_process", os.getpid(), process_identity_for_pid(os.getpid()))
    response = client.post(f"/api/v1/jobs/{other_job}/pause")
    assert response.status_code == 409
    store.update_job(other_job, status="completed", phase="completed", message="Test complete")

    job_id = "tampered-pause-job"
    store.create_training_run_job_if_idle(job_id, project["id"], {})
    store.attach_worker_process(
        job_id, "training_process", os.getpid(), process_identity_for_pid(os.getpid()),
        metadata={"pause_file": str(tmp_path / "outside.pause")},
    )
    response = client.post(f"/api/v1/jobs/{job_id}/pause")
    assert response.status_code == 422
    assert not (tmp_path / "outside.pause").exists()
