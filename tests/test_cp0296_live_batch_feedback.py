"""CP0296 regression coverage for long detection identities and feedback reset."""
from types import SimpleNamespace
from thermoai.inference import AssetInferenceResult
from thermoai.inference_job_runner import _asset_result_payload
from thermoai.feedback_manager import clear_harvested_feedback
from thermoai.negative_samples import NegativeSampleStore


def test_cp0296_long_source_identity_is_bounded_and_stable():
    entry = {"name": "hotspot", "display_name": "Hotspot", "class_id": 1}
    source = "D:/" + "VeryLongSiteFolder/" * 20 + "PCS01.tif:tile:123"
    def payload(identity):
        det = SimpleNamespace(class_index=0, confidence=0.9, polygon=((0, 0), (2, 0), (2, 2), (0, 2)), source_detection_id=identity)
        result = AssetInferenceResult(asset_path="ortho.tif", coordinate_space="georeferenced", status="clean", detections=(det,), tile_count=1)
        return _asset_result_payload(1, result, [entry], "job-runtime-1234")["detections"][0]
    item = payload(source)
    assert 0 < len(item["id"]) <= 200
    assert item["source_detection_id"] == source
    assert item["id"] == payload(source)["id"]
    assert item["id"] != payload(source + "2")["id"]
    assert payload("short")["id"] == "det-job-runtime--src-short"


def test_cp0296_clear_all_keeps_nonfeedback_negative_registry(tmp_path):
    pid = "project"
    for parent in ("reviewed_missed_issues", "reviewed_confirmed_positives"):
        root = tmp_path / parent / pid
        root.mkdir(parents=True)
        (root / "generated.txt").write_text("crop")
    hard = tmp_path / "negative_samples" / "hard_negatives"
    hard.mkdir(parents=True)
    (hard / "generated.png").write_bytes(b"crop")
    original = tmp_path / "original_negative"
    original.mkdir()
    registry = NegativeSampleStore(tmp_path / "negative_samples" / "negative_samples.json")
    registry._write([{"id": "generated", "path": str(hard)}, {"id": "original", "path": str(original)}])
    result = clear_harvested_feedback(app_home=tmp_path, project_id=pid)
    assert result["counts"]["total"] == 0
    assert not hard.exists()
    assert original.exists()
    assert [item["id"] for item in registry._read()] == ["original"]
    assert clear_harvested_feedback(app_home=tmp_path, project_id=pid)["counts"]["total"] == 0
