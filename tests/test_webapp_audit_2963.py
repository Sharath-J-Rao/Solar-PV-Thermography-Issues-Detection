"""Behavior checks for the v2.9.63.1 archive using local fixtures only."""
import json  # Encode test data just as the training worker does.
import pytest  # Exercise both module technologies.
from PIL import Image  # Create a small image without production data.
from thermoai import ai_provider, labelinspector  # Replace only the remote provider.
from thermoai.api import create_app  # Use the real route registration.
from thermoai.training import list_training_runs, read_run_metrics  # Exercise public readers.
from thermoai.module_types import resolve_technology_class_consolidation  # Read canonical mapping.


def test_schema_builds_with_label_routes(tmp_path):
    app = create_app(tmp_path / "probe.sqlite")  # Use an isolated database.
    assert "/api/v1/labels/label" in app.openapi()["paths"]  # Resolve all response types.


def test_ground_review_keeps_positive_verdict(tmp_path, monkeypatch):
    for folder in ("images", "labels"):  # Prepare paired YOLO paths.
        (tmp_path / folder).mkdir()  # Avoid changing real annotations.
    Image.new("RGB", (128, 128), "white").save(tmp_path / "images/a.png")  # Uniform background.
    (tmp_path / "labels/a.txt").write_text("0 0.2 0.2 0.7 0.2 0.7 0.7 0.2 0.7\n", encoding="utf-8")  # Valid box.
    monkeypatch.setattr(ai_provider, "configured_vlm_only_providers", lambda: ["fixture"])  # No credentials.
    monkeypatch.setattr(ai_provider, "chat", lambda *args, **kwargs: {"content": '{"covers_ground":true}'})  # Local reply.
    result = labelinspector.audit_dataset_labels_for_ground(tmp_path)  # Run actual parsing.
    assert any(item["verdict"] == "ground_overlap" for item in result["flagged"])  # Preserve the finding.


@pytest.mark.parametrize("tech", ["crystalline_silicon", "thin_film"])
def test_sequential_summary_and_history(tmp_path, tech):
    run = tmp_path / "Run_Seq_Test"  # Create a recognizable run.
    stage = run / "stage_01_cls_2"  # Include one real stage directory.
    stage.mkdir(parents=True)  # The parent is the run root.
    (run / "run_metadata.json").write_text(json.dumps({"technology_filter": tech}), encoding="utf-8")  # Set technology.
    (stage / "results.csv").write_text("epoch,train/box_loss\n1,0.5\n", encoding="utf-8")  # One completed epoch.
    target, donors = resolve_technology_class_consolidation(tech)  # Derive the intended destination.
    rows = [{"class_name": name, "instances": 1, "images": 1, "present": True} for name in (target, sorted(donors)[0])]  # Two objects.
    (stage / "classwise_metrics.json").write_text(json.dumps({"classes": rows}), encoding="utf-8")  # Save per-stage results.
    assert read_run_metrics(run, summary_only=True)["metadata"]["technology_filter"] == tech  # History reads metadata.
    assert any(item["run_name"] == run.name for item in list_training_runs(tmp_path))  # History includes the run.
    result = read_run_metrics(run)  # Inspect the aggregate and stage.
    for view in (result, result["stages"][0]):  # Both must agree.
        counts = {row["class_name"]: row["instances"] for row in view["classwise"]["classes"]}  # Collect class totals.
        assert counts[target] == sum(counts.values()) == 2  # Avoid missing and double-counted objects.


def test_mask_identity_and_invalid_absence(tmp_path):
    from thermoai.training import folder_supervision_group_id as group  # Compare grouping policy.
    from thermoai.supervision import validate_manifest_payload, SupervisionManifestError  # Validate real masks.
    from thermoai.config import canonical_class_entries  # Keep stable class order.
    assert group("poly", [1, 2], [2]) != group("poly", [1, 2], [])  # Strict negatives cannot mix.
    data = {"schema_version": "1.0.0", "class_count": 41, "classes": [c["name"] for c in canonical_class_entries()],
            "group_masks": {"g": [1, 2]}, "image_groups": {"a.png": "g"}}  # Single source sample.
    for invalid in ([2, 2], [3], [-1], [True]):  # Test malformed and unknown IDs.
        with pytest.raises(SupervisionManifestError):
            validate_manifest_payload(dict(data, group_absent_masks={"g": invalid}))


def test_failed_batch_never_creates_missed_feedback(tmp_path):
    from test_batch_dataset_creation import _write_source_pair  # Real georeferenced raster and matching JSON.
    from thermoai.batch_detect_compare import run_batch_folder_detect_and_compare  # Exercise the comparison path.
    from thermoai.store import SQLiteStore  # Inspect persisted state.
    root = tmp_path / "data"  # Separate source and output folders.
    _write_source_pair(root / "poly/sample", "test")  # One source reference.
    store = SQLiteStore(tmp_path / "test.sqlite")  # No external services.
    def broken_detector(tile):
        raise RuntimeError("intentional detector failure")  # Verify error propagation.
    result = run_batch_folder_detect_and_compare(store=store, app_home=tmp_path, source_root=root,
        detector_fn=broken_detector, geojson_crs="EPSG:32632")  # Keep automatic feedback enabled.
    assert result["status"] == "failed" and result["total_missed_issues_added"] == 0  # No invented misses.
    assert store.get_job_status(result["failed_sites"][0]["job_id"])["status"] == "failed"  # Durable result.


def test_polling_health_requires_live_heartbeat(tmp_path, monkeypatch):
    import sys  # Invoke CLI in process.
    from thermoai import inference_worker as worker  # Test the real service probe.
    from types import SimpleNamespace  # Supply only the isolated worker home.
    monkeypatch.setenv("SOLARPV_HOME", str(tmp_path))  # Keep health data isolated.
    monkeypatch.setattr(sys, "argv", ["worker", "--database", str(tmp_path / "app.sqlite3"), "--healthcheck"])
    assert worker.main() == 1  # Database availability alone is insufficient.
    runtime = SimpleNamespace(state=SimpleNamespace(home_dir=tmp_path))  # Real writer with temporary paths.
    worker._write_heartbeat(runtime, mode="poll_queue", state="idle")  # Simulate an active polling process.
    assert worker.main() == 0  # Fresh heartbeat accepted.


def test_resume_ignore_mask_warmup():
    from thermoai.training_job_runner import _effective_ignore_warmup as resolve  # Test actual precedence.
    saved = {"incomplete_label_warmup_epochs": 9}  # Simulate saved metadata.
    assert resolve(None, saved) == 9 and resolve(0, saved) == 0  # An explicit zero matters.
    assert resolve(None, {}) is None  # Keep auto mode for fresh runs.
    with pytest.raises(ValueError):
        resolve(None, {"incomplete_label_warmup_epochs": -1})  # Reject corrupt settings.
