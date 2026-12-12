from pathlib import Path
from fastapi.testclient import TestClient
from thermoai.api import create_app


def test_ui_and_review_endpoint(tmp_path: Path) -> None:
    app = create_app(tmp_path / "test.sqlite")
    client = TestClient(app)

    ui = client.get("/")
    assert ui.status_code == 200
    assert "Solar PV Thermography AI" in ui.text
    assert "Severity" not in ui.text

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
