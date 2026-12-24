"""Regression guards for v2.9.67.99 (cp0066):
1. HR-99-INFER-PASS2-CLASS-FILTER: Hybrid Pass-2 synthetic proposals respect InferenceConfig.allowed_output_classes
   when explicit model_classes filtering is active across orthomosaic tile, full-image, and raw-frame batch inference.
2. HR-99-OPT3-MULTIVIEW-HOMOGRAPHY-GUARD: Option-3 standalone raw multi-view verification rejects mirror-flipped
   (det(H) <= 0) and non-convex pairwise homographies while preserving valid thresholded detections safely.
3. HR-99-RETENTION-FAST-JSON1: SQLiteStore.list_jobs_for_retention uses C-level JSON1 projection on >32 KiB result_json
   rows without loading multi-MB detection arrays into Python, while preserving all upload/ZIP/evidence references.
4. HR-99-INFER-ZIP-WARN-AND-RUN-STOP-PARITY & HR-99-TENANT-ALLOWLIST-ISOLATION (HR-AUD-09):
   InferenceJobRunner does not exit before batch superseding/email on optional image_zip_error, DatasetJobService queues
   deduplicated run-stopped emails when configured, remote Antigravity MCP JSON retains SOLARPV_API_TOKEN, and
   SOLARPV_ALLOWED_TENANT_ID blocks cross-tenant JWTs with HTTP 403.
"""
from __future__ import annotations

import json
import os
import sys
import time
import types
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from thermoai import auth
from thermoai import email_delivery as mail
from thermoai.dataset_jobs import DatasetJobService
from thermoai.inference import (
    AssetInferenceResult,
    InferenceConfig,
    InferenceMode,
    InferencePipeline,
    _verify_standalone_raw_multiview,
)
from thermoai.obb import OBBDetection
from thermoai.retention import cleanup_managed_artifacts
from thermoai.store import SQLiteStore


def test_pass2_synthetic_proposals_respect_allowed_output_classes(monkeypatch, tmp_path: Path) -> None:
    import thermoai.hybrid_pipeline as hp

    called = {"strings": 0, "spots": 0}

    def fake_strings(*args, **kwargs):
        called["strings"] += 1
        return [OBBDetection(((10.0, 10.0), (120.0, 10.0), (120.0, 26.0), (10.0, 26.0)), 0.42, 5)]

    def fake_spots(*args, **kwargs):
        called["spots"] += 1
        return [OBBDetection(((40.0, 40.0), (64.0, 40.0), (64.0, 64.0), (40.0, 64.0)), 0.38, int(kwargs.get("target_class_index", 1)))]

    monkeypatch.setattr(hp, "detect_thermal_linear_string_anomalies", fake_strings)
    monkeypatch.setattr(hp, "detect_thermal_hotspot_proposals", fake_spots)

    # 1. Batched raw frames restricted strictly to string_failure (class 5) -> synthetic hotspot (class 1) skipped!
    cfg_only_strings = InferenceConfig(
        mode=InferenceMode.STANDALONE_THERMAL_BATCH,
        hybrid_missed_defect_pipeline=True,
        module_type="crystalline_silicon",
        allowed_output_classes=(5,),
    )
    pipe = InferencePipeline(lambda _im: [], cfg_only_strings, batch_detector_fn=lambda imgs: [[] for _ in imgs])
    sample_img = np.full((128, 128, 3), 120, dtype=np.uint8)
    dets, err = pipe._predict_raw_batch([sample_img])[0]
    assert err is None and dets is not None
    assert [d.class_index for d in dets] == [5]
    assert called["strings"] == 1 and called["spots"] == 0

    # 2. Single full raw image restricted strictly to hotspot (class 1) -> synthetic string_failure (class 5) skipped!
    raw_file = tmp_path / "raw_full.png"
    Image.fromarray(sample_img).save(raw_file)
    cfg_only_spots = InferenceConfig(
        mode=InferenceMode.STANDALONE_THERMAL_BATCH,
        hybrid_missed_defect_pipeline=True,
        module_type="crystalline_silicon",
        allowed_output_classes=(1,),
    )
    pipe_full = InferencePipeline(lambda _im: [], cfg_only_spots)
    full_res = pipe_full.run_full_image(raw_file)
    assert [d.class_index for d in full_res.detections] == [1]
    assert called["strings"] == 1 and called["spots"] == 1

    # 3. Unrestricted (allowed_output_classes=None) runs both linear string and hotspot Pass-2 proposals
    cfg_unrestricted = InferenceConfig(
        mode=InferenceMode.STANDALONE_THERMAL_BATCH,
        hybrid_missed_defect_pipeline=True,
        module_type="crystalline_silicon",
        allowed_output_classes=None,
    )
    pipe_all = InferencePipeline(lambda _im: [], cfg_unrestricted, batch_detector_fn=lambda imgs: [[] for _ in imgs])
    dets_all, err_all = pipe_all._predict_raw_batch([sample_img])[0]
    assert err_all is None and dets_all is not None
    assert sorted(d.class_index for d in dets_all) == [1, 5]


def test_opt3_multiview_rejects_mirror_flipped_homography(monkeypatch, tmp_path: Path) -> None:
    rng = np.random.default_rng(7)
    arr = rng.integers(30, 225, size=(180, 240, 3), dtype=np.uint8)
    p1 = tmp_path / "f1.png"
    p2 = tmp_path / "f2.png"
    Image.fromarray(arr).save(p1)
    Image.fromarray(arr[:, ::-1, :]).save(p2)

    mirror_h = np.array([[-1.0, 0.0, 239.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    inlier_mask = np.ones((20, 1), dtype=np.uint8)
    monkeypatch.setattr(cv2, "findHomography", lambda *a, **k: (mirror_h, inlier_mask))

    d_strong = OBBDetection(((20.0, 20.0), (50.0, 20.0), (50.0, 50.0), (20.0, 50.0)), 0.85, 1)
    d_sub = OBBDetection(((60.0, 60.0), (90.0, 60.0), (90.0, 90.0), (60.0, 90.0)), 0.16, 1)
    r1 = AssetInferenceResult(asset_path=str(p1), coordinate_space="image_pixels", status="needs_review", detections=(d_strong, d_sub), width=240, height=180)
    r2 = AssetInferenceResult(asset_path=str(p2), coordinate_space="image_pixels", status="clean", detections=(), width=240, height=180)

    out, stats = _verify_standalone_raw_multiview([r1, r2], conf_thresh=0.25, minimum_frames=2)
    assert stats["promoted_in_neighbors"] == 0
    assert len(out[0].detections) == 1 and out[0].detections[0].confidence == 0.85
    assert len(out[1].detections) == 0


def test_list_jobs_for_retention_json1_projection_and_run_stop_and_tenant_fence(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / "home"
    (home / "uploads" / "complete").mkdir(parents=True)
    store = SQLiteStore(home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    kept_upload = home / "uploads" / "complete" / ("a" * 32 + "_ortho_site.tif")
    orphan_upload = home / "uploads" / "complete" / ("b" * 32 + "_orphan_old.tif")
    kept_upload.write_bytes(b"tiff-kept")
    orphan_upload.write_bytes(b"tiff-orphan")
    old_ts = time.time() - 120 * 86400
    os.utime(kept_upload, (old_ts, old_ts))
    os.utime(orphan_upload, (old_ts, old_ts))

    huge_dets = [{"id": f"d-{i}", "polygon": [[1.0, 2.0], [3.0, 2.0], [3.0, 4.0], [1.0, 4.0]]} for i in range(700)]
    big_result = {
        "image_detection_zip": {"storage_name": "detections_reviewed_keep.zip"},
        "assets": [{"asset_path": str(kept_upload), "detections": huge_dets}],
        "detections": huge_dets,
    }
    assert len(json.dumps(big_result)) > 40000
    store.create_job("big-job-1", pid, None, "inference", {})
    store.update_job("big-job-1", status="completed", phase="completed", message="ok", result=big_result)

    slim = store.list_jobs_for_retention(pid)
    assert len(slim) == 1 and "detections" not in slim[0]["result"]
    assert str(kept_upload) in slim[0]["result"]["asset_paths"]

    rep = cleanup_managed_artifacts(home, store, completed_upload_retention_days=30)
    assert kept_upload.is_file() and not orphan_upload.exists()
    assert str(orphan_upload.resolve()) in rep["completed_uploads_removed"]

    root = Path(__file__).resolve().parents[1]
    ijr_src = (root / "thermoai/inference_job_runner.py").read_text(encoding="utf-8")
    assert ijr_src.index("Inference completed with export warning:") > ijr_src.index("supersede_prior_batch_runs_for_asset")
    si_src = (root / "thermoai/routes/system_integrations.py").read_text(encoding="utf-8")
    assert "if access_token and (require_token or is_remote):" in si_src

    mail.save_email_config(
        home,
        {
            "SOLARPV_EMAIL_ENABLED": "1",
            "SOLARPV_EMAIL_PROVIDER": "smtp",
            "SOLARPV_EMAIL_TO": "qa@example.com",
            "SOLARPV_EMAIL_FROM": "alerts@example.com",
            "SOLARPV_SMTP_HOST": "smtp.example.com",
            "SOLARPV_SMTP_PORT": "587",
            "SOLARPV_SMTP_USER": "alerts@example.com",
            "SOLARPV_SMTP_PASSWORD": "unit-test-placeholder-password",
        },
    )
    ds_svc = DatasetJobService(store=store, app_home=home)
    ds_svc._notify_run_stopped("ds-99", status="completed", payload={"out_dir": "/data/Out"}, message="Make Data completed.")
    ds_svc._notify_run_stopped("ds-99", status="completed", payload={"out_dir": "/data/Out"}, message="Make Data completed.")
    assert [h["id"] for h in mail.history(home)] == ["runstop-ds-99-completed"]

    fake_jwt = types.ModuleType("jwt")

    class _Exp(Exception):
        pass

    class _Inv(Exception):
        pass

    fake_jwt.ExpiredSignatureError = _Exp
    fake_jwt.InvalidTokenError = _Inv
    fake_jwt.decode = lambda tok, key, **kw: (
        {"sub": "u1", "role": "operator", "tenant_id": "tenant-alpha", "exp": 9999999999}
        if tok == "tok-alpha"
        else {"sub": "u2", "role": "admin", "tenant_id": "tenant-beta", "exp": 9999999999}
    )
    monkeypatch.setitem(sys.modules, "jwt", fake_jwt)
    monkeypatch.setenv("SOLARPV_JWT_SECRET", "unit-test-hmac-secret-key-32bytes!!")
    monkeypatch.setenv("SOLARPV_ALLOWED_TENANT_ID", "tenant-alpha")

    assert auth.authenticate_bearer_token("tok-alpha").tenant_id == "tenant-alpha"
    denied = False
    try:
        auth.authenticate_bearer_token("tok-beta")
    except auth.AuthError as exc:
        denied = (exc.status_code == 403 and "tenant" in exc.detail.lower())
    assert denied is True
