from __future__ import annotations

import json

from fastapi.testclient import TestClient

from thermoai.api import create_app
from thermoai.store import SQLiteStore


def _create_job(store: SQLiteStore, job_id: str = "sse-job-1") -> None:
    project = store.create_project("SSE regression project")
    store.create_job(job_id, project["id"], None, "inference", {"mode": "test"})


def test_store_returns_only_events_after_same_job_cursor(tmp_path):
    store = SQLiteStore(tmp_path / "events.sqlite3")
    _create_job(store)
    created_id = store.get_latest_job_event_id("sse-job-1")
    assert created_id

    store.update_job("sse-job-1", status="running", phase="inference", message="Running")
    store.update_job("sse-job-1", status="completed", phase="completed", message="Finished")

    events = store.get_job_events_after("sse-job-1", created_id)
    assert [event["status"] for event in events] == ["running", "completed"]
    assert events[-1]["message"] == "Finished"


def test_store_recovers_recent_events_when_cursor_was_pruned_or_is_unknown(tmp_path):
    store = SQLiteStore(tmp_path / "events.sqlite3")
    _create_job(store)
    store.update_job("sse-job-1", status="running", phase="inference", message="Running")
    store.update_job("sse-job-1", status="completed", phase="completed", message="Finished")

    events = store.get_job_events_after("sse-job-1", "pruned-or-foreign-event-id")
    assert [event["status"] for event in events][-2:] == ["running", "completed"]


def test_sse_route_sends_terminal_job_snapshot_and_no_cache_headers(tmp_path):
    app = create_app(tmp_path / "sse-api.sqlite3")
    store = app.state.store
    _create_job(store, "sse-job-api")
    store.update_job("sse-job-api", status="completed", phase="completed", message="Done")

    with TestClient(app) as client:
        response = client.get("/api/v1/jobs/sse-job-api/events/stream")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache, no-transform"
    assert "event: snapshot" in response.text
    payload = response.text.split("data: ", 1)[1].split("\n", 1)[0]
    snapshot = json.loads(payload)
    assert snapshot["job_id"] == "sse-job-api"
    assert snapshot["status"] == "completed"
    assert snapshot["message"] == "Done"


def test_sse_route_returns_404_for_unknown_job(tmp_path):
    client = TestClient(create_app(tmp_path / "sse-missing.sqlite3"))
    response = client.get("/api/v1/jobs/not-a-job/events/stream")
    assert response.status_code == 404


def test_sse_route_streams_events_created_after_connection(tmp_path):
    import threading
    import time

    app = create_app(tmp_path / "sse-live.sqlite3")
    store = app.state.store
    _create_job(store, "sse-job-live")

    def complete_job():
        time.sleep(0.2)
        store.update_job("sse-job-live", status="running", phase="inference", message="Started")
        store.update_job("sse-job-live", status="completed", phase="completed", message="Finished")

    updater = threading.Thread(target=complete_job, daemon=True)
    updater.start()
    with TestClient(app) as client:
        response = client.get("/api/v1/jobs/sse-job-live/events/stream")
    updater.join(timeout=2)

    assert response.status_code == 200
    assert "event: snapshot" in response.text
    assert "event: job" in response.text
    assert '"message":"Finished"' in response.text
