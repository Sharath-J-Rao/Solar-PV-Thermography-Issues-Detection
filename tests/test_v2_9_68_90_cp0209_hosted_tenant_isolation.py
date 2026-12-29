"""HR-AUD-09 regression tests: hosted multi-tenant object-level ownership & SQLiteStore.get_project() closure (cp0209)."""
from __future__ import annotations

from pathlib import Path

from thermoai import auth, object_storage
from thermoai.store import SQLiteStore


def test_hr_aud_09_sqlite_get_project_and_cross_tenant_negative_matrix(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    proj_default = store.ensure_default_project()
    proj_a = store.create_project("Alpha Solar Plant", {"tenant_id": "tenant-alpha"})
    _proj_b = store.create_project("Beta Solar Plant", {"tenant_id": "tenant-beta"})

    assert store.get_project(proj_a["id"])["name"] == "Alpha Solar Plant"
    assert store.get_project("nonexistent-project-id") is None
    assert auth.extract_project_tenant(store.get_project(proj_a["id"])) == "tenant-alpha"
    assert auth.extract_project_tenant(store.get_project(proj_default["id"])) == "default"

    run_a = store.create_run(proj_a["id"], "ortho_only", {"conf": 0.25})
    _job_res = store.create_job("job-alpha-001", proj_a["id"], run_a, "inference", {"input_path": "alpha.tif"})
    job_a = _job_res["id"] if isinstance(_job_res, dict) else str(_job_res or "job-alpha-001")
    with store.transaction() as conn:
        conn.execute(
            "INSERT INTO detections(id, run_id, asset_id, model_index, class_id, confidence, geometry_json, measurement_json, review_status, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("det-alpha-001", run_a, None, 0, 1, 0.91, "[[0,0],[10,0],[10,10],[0,10]]", "{}", "needs_review", "2026-12-26T00:00:00Z"),
        )
    assert store.get_detection_project_id("det-alpha-001") == proj_a["id"]
    assert store.get_detection_project_id("det-missing") is None

    p_alpha = auth.AuthenticatedPrincipal(subject="user-a", role="admin", tenant_id="tenant-alpha", auth_method="jwt")
    p_beta = auth.AuthenticatedPrincipal(subject="user-b", role="admin", tenant_id="tenant-beta", auth_method="jwt")
    p_default = auth.AuthenticatedPrincipal(subject="host-admin", role="admin", tenant_id="default", auth_method="static_token")

    for path, qp, body in (
        (f"/api/v1/projects/{proj_a['id']}/summary", None, None),
        (f"/api/v1/jobs/{job_a}", None, None),
        (f"/api/v1/runs/{run_a}/export/geojson", None, None),
        ("/api/v1/detections/det-alpha-001/review", None, {"status": "confirmed"}),
        ("/api/v1/vlm/rag/rules", {"project_id": proj_a["id"]}, None),
        ("/api/v1/vlm/rag/rules", None, {"project_id": proj_a["id"], "title": "SOP", "guidance": "Rule"}),
    ):
        ok, err = auth.enforce_hosted_tenant_object_access(store=store, principal=p_alpha, path=path, query_params=qp, body_json=body)
        assert ok is True and err is None, f"Expected allow for same-tenant {path}, got {err}"

    for path, qp, body in (
        (f"/api/v1/projects/{proj_a['id']}/summary", None, None),
        (f"/api/v1/projects/{proj_a['id']}/runs", None, None),
        (f"/api/v1/jobs/{job_a}", None, None),
        (f"/api/v1/detect/{job_a}/save-all", None, {"edits": []}),
        (f"/api/v1/runs/{run_a}/export/geojson", None, None),
        (f"/api/v1/plugin/jobs/{job_a}/geojson", None, None),
        ("/api/v1/detections/det-alpha-001/review", None, {"status": "rejected"}),
        ("/api/v1/vlm/rag/rules", {"project_id": proj_a["id"]}, None),
        ("/api/v1/vlm/rag/rules", None, {"project_id": proj_a["id"], "title": "Inject", "guidance": "Bad"}),
        ("/api/v1/events/stream", {"project_id": proj_a["id"]}, None),
    ):
        ok, err = auth.enforce_hosted_tenant_object_access(store=store, principal=p_beta, path=path, query_params=qp, body_json=body)
        assert ok is False and err and "different tenant" in err, f"Cross-tenant bypass on {path}"

    ok_desk, _ = auth.enforce_hosted_tenant_object_access(store=store, principal=None, path=f"/api/v1/projects/{proj_a['id']}/summary")
    assert ok_desk is True
    ok_def, _ = auth.enforce_hosted_tenant_object_access(store=store, principal=p_default, path=f"/api/v1/projects/{proj_default['id']}/summary")
    assert ok_def is True
    ok_b_def, _ = auth.enforce_hosted_tenant_object_access(store=store, principal=p_beta, path=f"/api/v1/projects/{proj_default['id']}/summary")
    assert ok_b_def is False

    loc_a_tenant = object_storage.parse_object_uri("s3://solar-bucket/tenants/tenant-alpha/ortho.tif")
    loc_a_proj = object_storage.parse_object_uri(f"s3://solar-bucket/projects/{proj_a['id']}/ortho.tif")
    loc_b_tenant = object_storage.parse_object_uri("s3://solar-bucket/tenants/tenant-beta/ortho.tif")
    assert auth.tenant_allows_storage_uri(p_alpha, loc_a_tenant, store=store)[0] is True
    assert auth.tenant_allows_storage_uri(p_alpha, loc_a_proj, store=store)[0] is True
    assert auth.tenant_allows_storage_uri(p_beta, loc_a_tenant, store=store)[0] is False
    assert auth.tenant_allows_storage_uri(p_beta, loc_a_proj, store=store)[0] is False
    assert auth.tenant_allows_storage_uri(p_beta, loc_b_tenant, store=store)[0] is True
    assert auth.tenant_allows_storage_uri(p_default, loc_a_tenant, store=store)[0] is True
