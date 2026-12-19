from __future__ import annotations

from pathlib import Path

import pytest

from thermoai.job_lifecycle import JobLifecycleError, JobLifecycleService


class FakeStore:
    def __init__(self, item):
        self.item = item
        self.updates = []

    def get_job_status(self, _job_id):
        return self.item

    def get_job(self, _job_id):
        return self.item

    def update_job(self, job_id, **updates):
        self.updates.append((job_id, updates))


def test_pause_and_resume_are_owned_by_framework_free_service(tmp_path):
    store = FakeStore({
        "job_id": "train-1", "kind": "training", "status": "running",
        "phase": "training", "progress": {},
    })
    service = JobLifecycleService(store=store, app_home=tmp_path)

    paused = service.pause("train-1")
    pause_path = tmp_path / "cache" / "training_workers" / "train-1.pause"
    assert paused["status"] == "pause_requested"
    assert pause_path.is_file()
    assert store.updates[-1][1]["phase"] == "pause_requested"

    resumed = service.resume("train-1")
    assert resumed["status"] == "running"
    assert not pause_path.exists()
    assert store.updates[-1][1]["phase"] == "training"


def test_cancel_creates_confined_signal_and_persists_request(tmp_path):
    store = FakeStore({
        "job_id": "infer-1", "kind": "inference", "status": "queued",
        "phase": "queued", "progress": {},
    })
    service = JobLifecycleService(store=store, app_home=tmp_path)

    result = service.cancel("infer-1")

    cancel_path = tmp_path / "cache" / "inference_workers" / "infer-1.cancel"
    assert result["status"] == "cancelling"
    assert cancel_path.is_file()
    update = store.updates[-1][1]
    assert update["phase"] == "cancelling"
    assert update["progress"]["cancel_requested"] is True


def test_lifecycle_service_rejects_path_escape_in_persisted_control_metadata(tmp_path):
    store = FakeStore({
        "kind": "training", "status": "running", "phase": "training",
        "progress": {"pause_file": str(Path(tmp_path).parent / "outside.pause")},
    })
    service = JobLifecycleService(store=store, app_home=tmp_path)

    with pytest.raises(JobLifecycleError) as exc:
        service.pause("train-2")

    assert exc.value.status_code == 422
    assert "outside" in exc.value.detail


def test_lifecycle_service_rejects_invalid_job_id_before_filesystem_access(tmp_path):
    service = JobLifecycleService(store=FakeStore(None), app_home=tmp_path)

    with pytest.raises(JobLifecycleError) as exc:
        service.cancel("../escape")

    assert exc.value.status_code == 422
    assert not (tmp_path / "cache").exists()


def test_lifecycle_service_rejects_pause_for_non_training_job(tmp_path):
    service = JobLifecycleService(store=FakeStore({
        "kind": "inference", "status": "running", "phase": "inference", "progress": {},
    }), app_home=tmp_path)

    with pytest.raises(JobLifecycleError) as exc:
        service.pause("infer-1")

    assert exc.value.status_code == 409

@pytest.mark.parametrize(
    ("action", "kind", "status", "expected"),
    [
        ("cancel_job", "inference", "queued", "cancelling"),
        ("pause_job", "training", "running", "pause_requested"),
        ("resume_job", "training", "running", "running"),
    ],
)
def test_copilot_job_controls_dispatch_through_shared_lifecycle_service(
    tmp_path, action, kind, status, expected,
):
    from thermoai.api import _execute_copilot_job_lifecycle_action

    store = FakeStore({
        "job_id": "copilot-job-1",
        "kind": kind,
        "status": status,
        "phase": "training" if kind == "training" else "queued",
        "progress": {"pause_state": "paused"} if action == "resume_job" else {},
    })
    result = _execute_copilot_job_lifecycle_action(
        store, tmp_path, action, {"job_id": "copilot-job-1"},
    )

    assert result["status"] == expected
    assert store.updates
