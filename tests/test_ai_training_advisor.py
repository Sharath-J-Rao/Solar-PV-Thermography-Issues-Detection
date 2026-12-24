from __future__ import annotations

from contextlib import closing

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from thermoai.ai_training import AITrainingError, summarize_dataset, validate_recommendation
from thermoai.api import create_app


def _dataset(root: Path) -> Path:
    (root / "images" / "train").mkdir(parents=True)
    (root / "images" / "val").mkdir(parents=True)
    (root / "labels" / "train").mkdir(parents=True)
    (root / "labels" / "val").mkdir(parents=True)
    for split in ("train", "val"):
        (root / "images" / split / "tile.png").write_bytes(b"synthetic")
        (root / "labels" / split / "tile.txt").write_text(
            "0 0.1 0.1 0.4 0.1 0.4 0.4 0.1 0.4\n", encoding="utf-8"
        )
    yaml_path = root / "data.yaml"
    yaml_path.write_text(
        "path: .\ntrain: images/train\nval: images/val\nnc: 1\nnames: [hotspot]\n", encoding="utf-8"
    )
    return yaml_path


def _recommendation() -> dict:
    return {
        "epochs": 80, "batch": 4, "imgsz_h": 512, "imgsz_w": 640,
        "rationale": "The labeled image count supports a moderate training run.",
        "quality_warnings": [],
    }


class _ProviderResponse:
    def __init__(self, payload: dict):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit=-1):
        return self.payload


def test_dataset_summary_is_aggregate_and_reports_label_quality(tmp_path):
    yaml_path = _dataset(tmp_path)
    summary = summarize_dataset(yaml_path)
    assert summary["train_image_count"] == 1
    assert summary["validation_image_count"] == 1
    assert summary["class_instance_counts"] == [2]
    assert summary["missing_label_file_count"] == 0
    assert summary["malformed_label_row_count"] == 0
    assert "images" not in json.dumps(summary)
    assert len(summary["dataset_fingerprint"]) == 64


@pytest.mark.parametrize("change", [
    {"epochs": True},
    {"epochs": 0},
    {"batch": 999},
    {"learning_rate": 0.1},
    {"rationale": "ok", "extra": "untrusted"},
])
def test_recommendation_validation_rejects_unsafe_output(change):
    value = {**_recommendation(), **change}
    with pytest.raises(AITrainingError):
        validate_recommendation(value)


def test_api_persists_recommendation_and_requires_confirmation_before_start(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_AI_API_KEY", "test-key")
    monkeypatch.setenv("SOLARPV_AI_MODEL", "test-model")
    response = {"choices": [{"message": {"content": json.dumps(_recommendation())}}]}
    monkeypatch.setattr("thermoai.ai_provider._open_provider_request", lambda *_a, **_k: _ProviderResponse(response))

    app = create_app(tmp_path / "app.sqlite3")
    client = TestClient(app)
    project = app.state.store.ensure_default_project()
    dataset_yaml = _dataset(tmp_path / "dataset")
    generated = client.post("/api/v1/train/ai/recommendations", json={
        "project_id": project["id"], "data_yaml": str(dataset_yaml),
        "current_config": {"epochs": 40, "batch": 2, "imgsz_h": 512, "imgsz_w": 640},
    })
    assert generated.status_code == 201, generated.text
    payload = generated.json()
    assert payload["requires_confirmation"] is True
    assert payload["recommendation"]["epochs"] == 80
    recommendation_id = payload["recommendation_id"]

    started = []
    def fake_start(request):
        started.append(request)
        job_id = "ai-approved-training-job"
        app.state.store.create_training_run_job_if_idle(job_id, project["id"], request.model_dump())
        return {"status": "queued", "job_id": job_id}

    app.state.start_training_handler = fake_start
    unconfirmed = client.post("/api/v1/train/ai/start", json={"recommendation_id": recommendation_id})
    assert unconfirmed.status_code == 400
    assert started == []

    approval = client.post("/api/v1/train/ai/start", json={
        "recommendation_id": recommendation_id, "confirmed": True,
    })
    assert approval.status_code == 202, approval.text
    assert approval.json()["ai_recommendation_status"] == "started"
    assert started[0].epochs == 80 and started[0].batch == 4
    stored = app.state.store.get_ai_training_recommendation(recommendation_id)
    assert stored["status"] == "started"
    assert stored["job_id"] == "ai-approved-training-job"
    replay = client.post("/api/v1/train/ai/start", json={
        "recommendation_id": recommendation_id, "confirmed": True,
    })
    assert replay.status_code == 409


def test_ai_start_rejects_dataset_changed_after_recommendation(tmp_path, monkeypatch):
    monkeypatch.setenv("SOLARPV_AI_API_KEY", "test-key")
    monkeypatch.setenv("SOLARPV_AI_MODEL", "test-model")
    response = {"choices": [{"message": {"content": json.dumps(_recommendation())}}]}
    monkeypatch.setattr("thermoai.ai_provider._open_provider_request", lambda *_a, **_k: _ProviderResponse(response))
    app = create_app(tmp_path / "app.sqlite3")
    client = TestClient(app)
    project = app.state.store.ensure_default_project()
    yaml_path = _dataset(tmp_path / "dataset")
    result = client.post("/api/v1/train/ai/recommendations", json={
        "project_id": project["id"], "data_yaml": str(yaml_path),
    }).json()
    yaml_path.write_text(yaml_path.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")
    response = client.post("/api/v1/train/ai/start", json={
        "recommendation_id": result["recommendation_id"], "confirmed": True,
    })
    assert response.status_code == 409


def test_ai_recommendation_concurrent_approval_starts_only_one_job(tmp_path, monkeypatch):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setenv("SOLARPV_AI_API_KEY", "test-key")
    monkeypatch.setenv("SOLARPV_AI_MODEL", "test-model")
    response = {"choices": [{"message": {"content": json.dumps(_recommendation())}}]}
    monkeypatch.setattr("thermoai.ai_provider._open_provider_request", lambda *_a, **_k: _ProviderResponse(response))

    app = create_app(tmp_path / "app.sqlite3")
    project = app.state.store.ensure_default_project()
    yaml_path = _dataset(tmp_path / "dataset")
    with TestClient(app) as client:
        generated = client.post("/api/v1/train/ai/recommendations", json={
            "project_id": project["id"], "data_yaml": str(yaml_path),
        })
    assert generated.status_code == 201, generated.text
    recommendation_id = generated.json()["recommendation_id"]

    started = []
    lock = threading.Lock()

    def fake_start(request):
        time.sleep(0.1)
        with lock:
            job_id = f"ai-job-{len(started) + 1}"
            started.append(job_id)
        app.state.store.create_training_run_job_if_idle(job_id, project["id"], request.model_dump())
        return {"status": "queued", "job_id": job_id}

    app.state.start_training_handler = fake_start

    def approve_once():
        with TestClient(app) as client:
            return client.post("/api/v1/train/ai/start", json={
                "recommendation_id": recommendation_id, "confirmed": True,
            })

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _index: approve_once(), range(2)))

    assert sorted(item.status_code for item in results) == [202, 409]
    assert len(started) == 1
    record = app.state.store.get_ai_training_recommendation(recommendation_id)
    assert record["status"] == "started"
    assert record["job_id"] == started[0]


def test_ai_training_start_marks_claim_failed_when_launcher_rejects_start(tmp_path, monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setenv("SOLARPV_AI_API_KEY", "test-key")
    monkeypatch.setenv("SOLARPV_AI_MODEL", "test-model")
    response = {"choices": [{"message": {"content": json.dumps(_recommendation())}}]}
    monkeypatch.setattr("thermoai.ai_provider._open_provider_request", lambda *_a, **_k: _ProviderResponse(response))
    app = create_app(tmp_path / "app.sqlite3")
    with TestClient(app) as client:
        project = app.state.store.ensure_default_project()
        yaml_path = _dataset(tmp_path / "dataset")
        generated = client.post("/api/v1/train/ai/recommendations", json={
            "project_id": project["id"], "data_yaml": str(yaml_path),
        })
        recommendation_id = generated.json()["recommendation_id"]

        def reject_start(_request):
            raise HTTPException(status_code=409, detail="Accelerator is busy")

        app.state.start_training_handler = reject_start
        failed = client.post("/api/v1/train/ai/start", json={
            "recommendation_id": recommendation_id, "confirmed": True,
        })
        assert failed.status_code == 409
        record = app.state.store.get_ai_training_recommendation(recommendation_id)
        assert record["status"] == "rejected"
        with closing(app.state.store.connect()) as conn:
            claim = conn.execute(
                "SELECT status FROM ai_training_recommendation_claims WHERE recommendation_id=?",
                (recommendation_id,),
            ).fetchone()
        assert claim["status"] == "failed"
