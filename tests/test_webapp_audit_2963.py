"""Behavior checks for the v2.9.63 archive using local fixtures only."""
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
