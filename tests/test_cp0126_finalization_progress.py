"""Regression tests for intra-epoch progress and checkpoint finalization ordering."""
import json
from pathlib import Path

from thermoai.training_scheduler import TrainingSchedulerService


def test_watchdog_tracks_batch_progress_not_telemetry_timestamp(tmp_path):
    scheduler = object.__new__(TrainingSchedulerService)
    scheduler.get_live_metrics_fn = None
    job = {"id": "job-1", "status": "running", "progress": {"run_dir": str(tmp_path)}}
    telemetry = tmp_path / "live_metrics.json"
    payload = {"epoch": 2, "batch": 5, "stage": {"index": 1}, "updated_utc": "first"}
    telemetry.write_text(json.dumps(payload), encoding="utf-8")
    first = scheduler._progress_signature(job)
    payload["updated_utc"] = "later"
    telemetry.write_text(json.dumps(payload), encoding="utf-8")
    assert scheduler._progress_signature(job) == first
    payload["batch"] = 6
    telemetry.write_text(json.dumps(payload), encoding="utf-8")
    assert scheduler._progress_signature(job) != first
    telemetry.write_text("invalid JSON", encoding="utf-8")
    assert scheduler._progress_signature(job)[-1] is None


def test_checkpoint_completion_does_not_wait_for_bundle_compression():
    runner = (Path(__file__).parents[1] / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    assert "if stage_idx < total_stages:\n                                _release_trainer_memory(adapter)" in runner
    assert "create_training_run_bundle_zip(run_dir" not in runner
    assert 'store.update_job(training_job_id, status="completed", phase="completed"' in runner
