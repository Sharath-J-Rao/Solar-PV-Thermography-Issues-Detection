"""Regression tests for v2.9.35 Cycle 7 audit fixes: hosted path-jail & symlink confinement on annotation/negative-samples/object-storage/hosted-picker, active run detection_count & CSV formula neutralization in project reports, admin RBAC + secret redaction on worker logs, and module association nonlinear transform resilience."""
from __future__ import annotations

import json
from pathlib import Path
from PIL import Image


def test_annotation_and_negative_samples_hosted_path_jails_reject_traversal_and_symlinks(tmp_path: Path) -> None:
    from thermoai.annotation import _constrain_annotation_path
    from thermoai.filesystem import PathBoundaryError
    from thermoai.object_storage import LocalObjectStorage, parse_object_uri
    from thermoai.routes.negative_samples import _constrain_negative_sample_path

    data_root = tmp_path / "data_root"
    app_home = tmp_path / "app_home"
    (app_home / "negative_samples").mkdir(parents=True)
    data_root.mkdir(parents=True)

    inside_img = data_root / "ortho.png"
    Image.new("RGB", (32, 32), (80, 80, 80)).save(inside_img)
    outside_img = tmp_path / "outside_secret.png"
    Image.new("RGB", (32, 32), (90, 90, 90)).save(outside_img)

    assert Path(_constrain_annotation_path("ortho.png", allowed_root=data_root)) == inside_img.resolve()
    assert Path(_constrain_negative_sample_path("ortho.png", allowed_root=data_root, app_home=app_home)) == inside_img.resolve()

    app_neg = app_home / "negative_samples" / "clip1.png"
    Image.new("RGB", (32, 32), (40, 40, 40)).save(app_neg)
    assert Path(_constrain_negative_sample_path(str(app_neg), allowed_root=data_root, app_home=app_home)) == app_neg.resolve()

    for bad in ("../outside_secret.png", str(outside_img)):
        for fn in (
            lambda p: _constrain_annotation_path(p, allowed_root=data_root),
            lambda p: _constrain_negative_sample_path(p, allowed_root=data_root, app_home=app_home),
        ):
            raised = False
            try:
                fn(bad)
            except PathBoundaryError:
                raised = True
            assert raised, f"Expected PathBoundaryError for {bad}"

    link_inside = data_root / "linked_ortho.png"
    try:
        link_inside.symlink_to(inside_img)
    except OSError as exc:
        if getattr(exc, "winerror", None) != 1314:
            raise
        import pytest
        pytest.skip("Windows symlink privilege unavailable")
    local_storage = LocalObjectStorage(data_root)
    assert local_storage.exists(parse_object_uri("ortho.png")) is True
    assert local_storage.exists(parse_object_uri("linked_ortho.png")) is False


def test_store_list_project_runs_populates_active_detection_count_and_csv_neutralizes_formulas(tmp_path: Path) -> None:
    from thermoai.routes.projects import _safe_csv_cell
    from thermoai.store import SQLiteStore

    store = SQLiteStore(tmp_path / "app.sqlite3")
    proj = store.ensure_default_project()
    pid = proj["id"]

    img_path = tmp_path / "site.png"
    Image.new("RGB", (128, 128), (100, 100, 100)).save(img_path)
    asset_id = store.register_asset(pid, {"path": str(img_path), "kind": "image", "width": 128, "height": 128})
    run_id = store.create_run(pid, "ortho_only", {})
    store.link_run_asset(run_id, asset_id, role="inference_input")
    job_id = "job-proj-counts-01"
    store.create_job(job_id, pid, run_id, "inference", {"mode": "orthomosaic_only"})
    store.persist_inference_result(job_id, {
        "assets": [{
            "asset_id": asset_id,
            "asset_path": str(img_path),
            "coordinate_space": "image_pixels",
            "width": 128,
            "height": 128,
            "detections": [
                {"id": "d-active-1", "class_index": 1, "class_id": 101, "confidence": 0.9, "polygon": [[10, 10], [30, 10], [30, 30], [10, 30]]},
                {"id": "d-active-2", "class_index": 2, "class_id": 102, "confidence": 0.8, "polygon": [[40, 10], [60, 10], [60, 30], [40, 30]]},
                {"id": "d-excluded-3", "class_index": 1, "class_id": 101, "confidence": 0.7, "polygon": [[70, 10], [90, 10], [90, 30], [70, 30]]},
            ],
        }],
    })
    store.set_detection_excluded("d-excluded-3", True)

    runs = store.list_project_records(pid, "runs")
    assert len(runs) == 1
    assert runs[0]["id"] == run_id
    assert runs[0]["detection_count"] == 2

    assert _safe_csv_cell(2) == 2
    assert _safe_csv_cell("=1+1") == "'=1+1"
    assert _safe_csv_cell(" +SUM(A1:A2)") == "' +SUM(A1:A2)"
    assert _safe_csv_cell("ortho_only") == "ortho_only"


def test_worker_logs_and_email_config_require_admin_role_and_redact_secrets(tmp_path: Path) -> None:
    from thermoai.auth import required_role_for_request
    from thermoai.diagnostics import _read_log_tail

    assert required_role_for_request("GET", "/api/v1/system/worker-logs") == "admin"
    assert required_role_for_request("GET", "/api/v1/system/email/config") == "admin"
    assert required_role_for_request("GET", "/api/v1/system/docker-host") == "admin"
    assert required_role_for_request("GET", "/api/v1/projects") == "viewer"

    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True)
    log_file = log_dir / "worker-test.log"
    log_file.write_text(
        "Starting worker\nAuthorization: Bearer super-secret-jwt-token-value\napi_key=sk-live-987654321\nDone\n",
        encoding="utf-8",
    )
    redacted = _read_log_tail(log_file, tmp_path).decode("utf-8")
    assert "super-secret-jwt-token-value" not in redacted
    assert "sk-live-987654321" not in redacted
    assert "[REDACTED]" in redacted


def test_module_association_catalog_populates_o1_geometry_index_and_associates_cleanly(tmp_path: Path) -> None:
    from thermoai.module_association import associate_detection, load_module_catalog

    footprints = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
        "features": [
            {
                "type": "Feature",
                "properties": {"module_id": "MOD-R01-C01"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[500010.0, 1434990.0], [500012.0, 1434990.0], [500012.0, 1434986.0], [500010.0, 1434986.0], [500010.0, 1434990.0]]],
                },
            },
        ],
    }
    fp_path = tmp_path / "modules.geojson"
    fp_path.write_text(json.dumps(footprints), encoding="utf-8")

    catalog = load_module_catalog(fp_path, "EPSG:32643")
    assert len(catalog.modules) == 1
    assert len(catalog.geom_id_to_index) == 1

    transform = [0.10, 0.0, 500000.0, 0.0, -0.10, 1435000.0]
    assoc = associate_detection({"polygon": [[102.0, 102.0], [118.0, 102.0], [118.0, 138.0], [102.0, 138.0]]}, catalog, transform)
    assert assoc["state"] == "matched"
    assert assoc["module_id"] == "MOD-R01-C01"
