"""Regression guards for cp0219 line-by-line audit of recent implementations: BUG-219-01 (HR-AUD-09 list/nested/HPP/route tenant enforcement) & BUG-219-02 (0 unused imports across all REM-01c extracted + parent modules)."""
from __future__ import annotations

import ast
import re
from pathlib import Path

from thermoai.auth import AuthenticatedPrincipal, enforce_hosted_tenant_object_access
from thermoai.store import SQLiteStore


def test_bug219_01_tenant_enforcement_blocks_batch_arrays_nested_dicts_hpp_and_all_object_routes(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "tenant_cp0219.sqlite3")
    proj_a = store.create_project("Alpha", "poly")["id"]
    proj_b = store.create_project("Beta", "poly")["id"]
    with store.connect() as conn, conn:
        conn.execute("UPDATE projects SET settings_json=? WHERE id=?", ('{"tenant_id":"tenant-alpha"}', proj_a))
        conn.execute("UPDATE projects SET settings_json=? WHERE id=?", ('{"tenant_id":"tenant-beta"}', proj_b))
    run_a = store.create_run(proj_a, "ortho_only", {"conf": 0.25})
    store.create_job("job-alpha-99", proj_a, run_a, "inference", {"input_path": "a.tif"})
    with store.connect() as conn, conn:
        conn.execute(
            "INSERT INTO detections(id, run_id, asset_id, model_index, class_id, confidence, geometry_json, measurement_json, review_status, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("det-alpha-99", run_a, None, 0, 1, 0.90, "[[0,0],[10,0],[10,10],[0,10]]", "{}", "needs_review", "2026-12-26T00:00:00Z"),
        )

    p_alpha = AuthenticatedPrincipal(subject="u-a", role="operator", tenant_id="tenant-alpha", auth_method="jwt")
    p_beta = AuthenticatedPrincipal(subject="u-b", role="operator", tenant_id="tenant-beta", auth_method="jwt")

    # 1. Previously missed URL patterns: /api/v1/dataset/jobs/{job_id}, /api/v1/detect/batch-folder-job/{job_id}, /api/v1/plugin/detections/{det_id}
    for rt in (
        "/api/v1/dataset/jobs/job-alpha-99/train",
        "/api/v1/detect/batch-folder-job/job-alpha-99/status",
        "/api/v1/plugin/detections/det-alpha-99/review",
    ):
        assert enforce_hosted_tenant_object_access(store=store, principal=p_alpha, path=rt)[0] is True
        ok_b, reason_b = enforce_hosted_tenant_object_access(store=store, principal=p_beta, path=rt)
        assert ok_b is False and reason_b is not None

    # 2. Batch list payloads (job_ids, run_ids, project_ids, detection_ids)
    for body in (
        {"job_ids": ["job-alpha-99"]},
        {"run_ids": [run_a]},
        {"project_ids": [proj_b, proj_a]},
        {"detection_ids": ["det-alpha-99"]},
        {"filter": {"nested": {"project_id": proj_a}}},
    ):
        assert enforce_hosted_tenant_object_access(store=store, principal=p_beta, path="/api/v1/jobs/batch-summary", body_json=body)[0] is False
        assert enforce_hosted_tenant_object_access(store=store, principal=p_alpha, path="/api/v1/jobs/batch-summary", body_json=body)[0] is (proj_b not in str(body))

    # 3. HTTP Parameter Pollution (HPP): duplicate ?project_id=proj_a&project_id=proj_b must deny tenant-beta!
    hpp_q = [("project_id", proj_a), ("project_id", proj_b)]
    assert enforce_hosted_tenant_object_access(store=store, principal=p_beta, path="/api/v1/vlm/rag/rules", query_params=hpp_q)[0] is False


def test_bug219_02_zero_unused_imports_in_rem01c_extracted_and_parent_modules() -> None:
    repo = Path(__file__).resolve().parents[1]
    reexp_mods = {"training_math", "export_metadata", "geojson_import_helpers", "dataset_discovery", "auto_vlm_review"}
    targets = (
        "thermoai/training_math.py",
        "thermoai/folder_supervision.py",
        "thermoai/export_metadata.py",
        "thermoai/export.py",
        "thermoai/geojson_import_helpers.py",
        "thermoai/missed_geojson_import.py",
        "thermoai/dataset_discovery.py",
        "thermoai/dataset_builder.py",
        "thermoai/auto_vlm_review.py",
        "thermoai/inference_job_runner.py",
    )
    unused_hits: list[str] = []
    for rel in targets:
        src = (repo / rel).read_text(encoding="utf-8")
        tree = ast.parse(src, filename=rel)
        lines = src.splitlines()
        imported: dict[str, int] = {}
        import_lns: set[int] = set()
        for n in tree.body:
            if isinstance(n, ast.Import):
                for ln in range(n.lineno, (n.end_lineno or n.lineno) + 1):
                    import_lns.add(ln)
                for a in n.names:
                    imported[a.asname or a.name.split(".")[0]] = n.lineno
            elif isinstance(n, ast.ImportFrom) and n.module != "__future__":
                for ln in range(n.lineno, (n.end_lineno or n.lineno) + 1):
                    import_lns.add(ln)
                if (n.module or "").split(".")[-1] in reexp_mods:
                    continue
                for a in n.names:
                    if a.name != "*":
                        imported[a.asname or a.name] = n.lineno
        body_text = "\n".join(ln for i, ln in enumerate(lines, 1) if i not in import_lns)
        for k, ln in imported.items():
            if not re.search(rf"\b{re.escape(k)}\b", body_text):
                unused_hits.append(f"{rel}:{ln}:{k}")
    assert unused_hits == [], f"Unused imports found in REM-01c modules: {unused_hits}"
