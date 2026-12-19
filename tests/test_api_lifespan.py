from __future__ import annotations

from fastapi.testclient import TestClient

from thermoai.api import create_app


class _FakeInferenceChannel:
    def __init__(self):
        self.calls = []

    def stop(self, *, grace_seconds: float):
        self.calls.append(grace_seconds)


def test_lifespan_stops_worker_reaper_and_persistent_inference_channel(tmp_path):
    app = create_app(tmp_path / "lifespan.sqlite3")
    channel = _FakeInferenceChannel()
    app.state.inference_worker_channel = channel
    app.state.inference_worker_process = object()
    stop_event = app.state.worker_reaper_stop
    reaper_thread = app.state.worker_reaper_thread
    assert reaper_thread.is_alive()

    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200
        assert not stop_event.is_set()

    assert stop_event.is_set()
    assert not reaper_thread.is_alive()
    assert channel.calls == [2.0]
    assert app.state.inference_worker_process is None


def test_lifespan_cleanup_error_does_not_escape_shutdown(tmp_path):
    app = create_app(tmp_path / "lifespan-error.sqlite3")

    class BrokenChannel:
        def stop(self, *, grace_seconds: float):
            raise RuntimeError("simulated child shutdown failure")

    app.state.inference_worker_channel = BrokenChannel()
    app.state.inference_worker_process = object()
    stop_event = app.state.worker_reaper_stop
    reaper_thread = app.state.worker_reaper_thread

    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200

    assert stop_event.is_set()
    assert not reaper_thread.is_alive()
    assert app.state.inference_worker_process is None
