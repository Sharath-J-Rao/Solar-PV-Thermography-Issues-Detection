"""Robust tests for batch_feedback 0.0-ECE/NaN fixes, snapshot/reset, worker stage, and QGIS contract."""
from __future__ import annotations

from pathlib import Path

from thermoai.auth import enforce_hosted_tenant_object_access, AuthenticatedPrincipal, required_role_for_request
from thermoai.batch_feedback import (
    apply_calibration,
    build_calibration,
    get_batch_feedback_snapshot,
    reset_batch_feedback,
)
from thermoai.inference_job_runner import _record_batch_feedback_stage
from thermoai.store import SQLiteStore
from thermoai.training import _append_reviewed_missed_repeats
from thermoai.training_job_runner import _load_batch_feedback_class_repeat_extra


def test_batch_feedback_zero_prob_ece_nan_sanitization_and_reset(tmp_path: Path, monkeypatch) -> None:
    outcomes = [[1, 0.35, 0]] * 30 + [[1, 0.95, 1]] * 10 + [[1, float("nan"), 1], [1, 1.5, 0]]
    cal = build_calibration(outcomes, min_samples=30)
    assert cal["quality"]["1"]["status"] == "fitted"
    assert apply_calibration(cal, 1, 0.35) == 0.0
    assert cal["quality"]["1"]["ece_calibrated"] < 1e-6

    app_home = tmp_path / "home"
    app_home.mkdir()
    res = _record_batch_feedback_stage(
        app_home=app_home,
        project_id="proj-a",
        site_label="Site1",
        tif_path=tmp_path / "s1.tif",
        geojson_path=tmp_path / "s1.geojson",
        strict_metrics={"classes": {"1": {"tp": 1, "fp": 0, "fn": 9}}, "outcomes": outcomes},
    )
    assert res is not None and res["added"] == ["Site1"] and res["calibrated_classes"] == ["1"]
    snap = get_batch_feedback_snapshot(app_home, "proj-a")
    assert snap["sites_scored"] == 1 and snap["boosted_classes"] == {"1": 2}
    assert _load_batch_feedback_class_repeat_extra(app_home, "proj-a") == {1: 2}
    monkeypatch.setenv("SOLARPV_BATCH_FEEDBACK_BOOST", "0")
    assert _load_batch_feedback_class_repeat_extra(app_home, "proj-a") is None

    imgs = [Path("x.png")]
    tr = list(imgs)
    added = _append_reviewed_missed_repeats(tr, imgs, {"reviewed_missed_issues": True, "per_image_class_counts": {Path("x.png"): [(1, 2)]}}, {1: 2})
    assert added == 2 and len(tr) == 4

    rst = reset_batch_feedback(app_home, "proj-a")
    assert rst["ok"] is True and len(rst["removed_files"]) == 4
    assert get_batch_feedback_snapshot(app_home, "proj-a")["sites_scored"] == 0


def test_qgis_contract_rbac_and_tenant_static_token_skip(tmp_path: Path) -> None:
    assert required_role_for_request("POST", "/api/v1/plugin/jobs/j1/review-batch") == "reviewer"
    assert required_role_for_request("GET", "/api/v1/plugin/jobs/j1/quality-report") == "viewer"
    assert required_role_for_request("GET", "/api/v1/detect/batch-feedback") == "viewer"
    assert required_role_for_request("POST", "/api/v1/detect/batch-feedback/reset") == "operator"

    store = SQLiteStore(tmp_path / "t.sqlite3")
    principal = AuthenticatedPrincipal(subject="op", tenant_id="tenant-a", role="operator")
    ok, err = enforce_hosted_tenant_object_access(
        store=store, principal=principal, path="/api/v1/detect/batch-feedback"
    )
    assert ok is True and err is None

    root = Path(__file__).resolve().parents[1]
    qp_src = (root / "thermoai" / "routes" / "qgis_plugin.py").read_text(encoding="utf-8")
    assert 'meta.get("quality_engine")' in qp_src
    assert 'meta.get("geojson_quality")' not in qp_src
