"""Regression coverage for one-host persistent inference scheduling.

No GPU, network service, or model checkpoint is required for these database tests.
The independent hosted worker is the only consumer of the external inference queue.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from thermoai.job_lifecycle import JobLifecycleService
from thermoai.store import SQLiteStore, StoreError


def _store(tmp_path):
    store = SQLiteStore(tmp_path / "queue.sqlite3")
    project = store.ensure_default_project()
    return store, project["id"]


def test_hosted_queue_deduplicates_equivalent_requests_and_preserves_submit_order(tmp_path):
    # Use reverse alphabetical IDs to catch accidental UUID/alphabetical scheduling.
    store, project_id = _store(tmp_path)
    request = {"weights_path": "model.onnx", "mode": "orthomosaic_only", "conf": 0.25}
    first_id, first_run, duplicate = store.enqueue_hosted_inference_job(
        "z-first", project_id, "ortho_only", None, request
    )
    assert (first_id, duplicate) == ("z-first", False)

    retried_id, retried_run, duplicate = store.enqueue_hosted_inference_job(
        "retry", project_id, "ortho_only", None,
        {"mode": "orthomosaic_only", "conf": 0.25, "weights_path": "model.onnx"}
    )
    assert (retried_id, retried_run, duplicate) == (first_id, first_run, True)

    second_id, _, duplicate = store.enqueue_hosted_inference_job(
        "a-second", project_id, "ortho_only", None, {**request, "conf": 0.5}
    )
    assert second_id == "a-second" and not duplicate
    queue = store.get_accelerator_queue()
    assert [entry["job_id"] for entry in queue["jobs"]] == ["z-first", "a-second"]
    assert [entry["queue_position"] for entry in queue["jobs"]] == [1, 2]
    assert (queue["queued_count"], queue["running_count"]) == (2, 0)
    assert store.claim_queued_worker_job("inference", "worker-1") == first_id
    assert store.claim_queued_worker_job("inference", "worker-2") is None
    queue = store.get_accelerator_queue(limit=1)
    assert queue["queued_count"] == 1 and queue["running_count"] == 1
    assert queue["has_more"] is True


def test_hosted_queue_cancel_before_claim_does_not_launch_worker(tmp_path):
    store, project_id = _store(tmp_path)
    first, run_id, duplicate = store.enqueue_hosted_inference_job(
        "pending-inference", project_id, "ortho_only", None, {"model": "m1"}
    )
    assert first == "pending-inference" and not duplicate
    service = JobLifecycleService(store=store, app_home=tmp_path)
    cancelled = service.cancel(first)
    assert cancelled["status"] == "cancelled"
    assert store.get_job_status(first)["status"] == "cancelled"
    assert store.claim_queued_worker_job("inference", "worker-after-cancel") is None
    assert store.get_accelerator_queue()["jobs"] == []
    assert not (tmp_path / "cache" / "inference_workers" / f"{first}.cancel").exists()
    # Different active submissions can still proceed after the cancellation.
    new_id, new_run, reused = store.enqueue_hosted_inference_job(
        "fresh-inference", project_id, "ortho_only", None, {"model": "m1"}
    )
    assert new_id != first and new_run != run_id and not reused


def test_one_shared_accelerator_training_guard_and_cross_kind_fifo(tmp_path):
    store, project_id = _store(tmp_path)
    # Training starts must not bypass an existing inference reservation.
    store.enqueue_hosted_inference_job("infer-first", project_id, "ortho_only", None, {"m": 1})
    with pytest.raises(StoreError, match="reserved"):
        store.create_training_run_job_if_idle("train-forbidden", project_id, {"epochs": 1})

    # A previously queued training job takes priority over later submitted inference.
    # create_job() is used to model an independent worker's durable queued training.
    assert store.cancel_queued_inference_job("infer-first")
    store.create_job("train-first", project_id, None, "training", {"epochs": 1})
    store.enqueue_hosted_inference_job("infer-second", project_id, "ortho_only", None, {"m": 2})
    assert store.claim_queued_worker_job("inference", "infer-worker") is None
    assert store.claim_queued_worker_job("training", "train-worker") == "train-first"
    assert store.claim_queued_worker_job("inference", "infer-worker") is None
    store.update_job("train-first", status="completed", phase="completed", message="Done")
    assert store.claim_queued_worker_job("inference", "infer-worker") == "infer-second"


def test_concurrent_same_request_is_inserted_once_across_store_connections(tmp_path):
    store, project_id = _store(tmp_path)
    # A different SQLiteStore instance represents each hosted API process.
    stores = [SQLiteStore(store.path) for _ in range(4)]

    def submit(index):
        return stores[index].enqueue_hosted_inference_job(
            f"attempt-{index}", project_id, "ortho_only", None,
            {"asset": "A.tif", "conf": 0.3},
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        submissions = list(pool.map(submit, range(4)))
    assert len({result[0] for result in submissions}) == 1
    assert len({result[1] for result in submissions}) == 1
    assert sum(bool(result[2]) for result in submissions) == 3
    assert store.get_accelerator_queue()["queued_count"] == 1
