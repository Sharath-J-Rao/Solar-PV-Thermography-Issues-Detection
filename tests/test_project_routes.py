from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from thermoai.routes.projects import build_router


class FakeStore:
    def list_projects(self):
        return [{"id": "p1", "name": "Solar site"}]

    def create_project(self, name, settings):
        return {"id": "p2", "name": name, "settings": settings}

    def list_project_records(self, project_id, collection):
        return [{"project_id": project_id, "collection": collection}]

    def create_run(self, project_id, mode, config, model_id):
        return "run-1"

    def get_project_summary(self, project_id):
        return {
            "project": {"id": project_id, "name": "Solar site"},
            "counts": {"assets": 1, "datasets": 1, "models": 0, "runs": 1, "jobs": 1, "exports": 0},
            "jobs_by_status": {"completed": 1},
            "detections": {"total_active": 2, "confirmed": 1, "rejected": 0, "needs_review": 1, "excluded": 0},
        }


def test_project_registry_routes_use_explicit_store_dependency():
    app = FastAPI()
    app.include_router(build_router(FakeStore()))
    client = TestClient(app)

    assert client.get("/api/v1/projects").json()[0]["id"] == "p1"
    created = client.post("/api/v1/projects", json={"name": "New site"})
    assert created.status_code == 201
    assert created.json()["name"] == "New site"
    records = client.get("/api/v1/projects/p2/datasets")
    assert records.json() == [{"project_id": "p2", "collection": "datasets"}]
    run = client.post("/api/v1/projects/p2/runs", json={"mode": "training", "config": {}})
    assert run.status_code == 202
    assert run.json() == {"run_id": "run-1", "status": "queued"}
    summary = client.get("/api/v1/projects/p2/summary")
    assert summary.status_code == 200
    assert summary.json()["detections"]["total_active"] == 2
