"""Regression suite for v2.13.0.20 (cp0280) CP255 specification parity."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from thermoai.inference_job_runner import _run_optional_vlm_macro_stage
from thermoai.routes.qgis_plugin import PluginDetectRequest, _resolve_and_validate_qgis_detect_request
from thermoai.schemas import DetectRequest
from thermoai.store import SQLiteStore
from thermoai.training_job_runner import _reconcile_completed_training_metadata
from thermoai.vlm_corpus_collector import SiteVLMCorpusCollector


def test_ui_no2_default_and_vlm_extensible_positive_only_schema(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'usePersistedState("det.inferMode", "orthomosaic_with_raw_fallback")' in html
    assert 'children: "2. Raw primary + orthomosaic gap-fill"' in html

    collector = SiteVLMCorpusCollector(tmp_path / "home")
    img_p = tmp_path / "site_tf_2026-03-01.png"
    Image.new("RGB", (120, 120), (100, 100, 100)).save(img_p)
    res = collector.collect_from_assets(
        [{
            "asset_path": str(img_p),
            "detections": [
                {
                    "id": "det-tf-1",
                    "class_index": 21,
                    "class_name": "cell_failure",
                    "raw_yolo_class_index": 36,
                    "raw_yolo_class_name": "full_interior_cell_hot",
                    "review_status": "confirmed",
                    "polygon": [[10, 10], [40, 10], [40, 40], [10, 40]],
                },
                {
                    "id": "det-tf-rej",
                    "class_index": 21,
                    "class_name": "cell_failure",
                    "review_status": "rejected",
                    "excluded": True,
                    "polygon": [[50, 50], [80, 50], [80, 80], [50, 80]],
                },
            ],
        }],
        project_id="proj-1",
        job_id="job-1",
        module_type="thin_film",
    )
    assert res["added"] == 1 and res["excluded_rejected_operational"] == 1
    summary = collector.summary()
    assert summary["negative_learning_enabled"] is False
    assert summary["provenance_tier_counts"] == {"verified_positive": 1}
    assert summary["class_by_technology"] == {"full_interior_cell_hot": {"thin_film": 1}}

    saved_sample = json.loads(collector.positives_jsonl.read_text(encoding="utf-8").splitlines()[0])
    assert saved_sample["sample_type"] == "positive"
    assert saved_sample["provenance_tier"] == "verified_positive"
    assert saved_sample["module_technology"] == "thin_film"
    assert saved_sample["module_technology_display"] == "Thin-film"
    assert saved_sample["raw_yolo_class_name"] == "full_interior_cell_hot"


def test_b1_20_t_epoch_csv_stop_reason_reconciliation_and_optional_macro_stage(tmp_path: Path) -> None:
    run_dir = tmp_path / "Run_B1_20_T"
    (run_dir / "weights").mkdir(parents=True)
    best_pt = run_dir / "weights" / "best.pt"
    best_pt.write_bytes(b"FAKE_BEST_PT")
    (run_dir / "results.csv").write_text("epoch,train/box_loss\n" + "\n".join(f"{i},0.4" for i in range(1, 8)) + "\n", encoding="utf-8")

    class _FakeStopper:
        possible_stop = True

    class _FakeTrainer:
        epoch = 7
        stop = True
        stopper = _FakeStopper()

    rec_meta = _reconcile_completed_training_metadata(
        {"status": "completed", "run_name": "Run_B1_20_T"},
        run_dir=run_dir,
        trainer=_FakeTrainer(),
        metrics={"history": [{}] * 7},
        requested_epochs=12,
        selected_weights=best_pt,
        selected_sha256="abc123sha",
    )
    assert rec_meta["requested_epochs"] == 12
    assert rec_meta["completed_epochs_csv"] == 7
    assert rec_meta["trainer_epoch_reached"] == 8
    assert rec_meta["epoch_csv_reconciled"] is False
    assert rec_meta["stop_reason"] == "early_stopping_patience"
    assert rec_meta["selected_checkpoint_kind"] == "best"
    assert rec_meta["best_checkpoint_sha256"] == "abc123sha"

    req_default = DetectRequest()
    assert req_default.enable_vlm_macro_scan is False
    comp_res: dict = {}
    _run_optional_vlm_macro_stage(None, job_id="j1", request=req_default, completed_result=comp_res)
    assert comp_res["macro_recovery"] == {"status": "not_requested", "enabled": False}


def test_qgis_sensehawk_paired_inputs_refuse_silent_ortho_only_and_honor_idempotency(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_f = tmp_path / "site_ortho.tif"
    ortho_f.write_bytes(b"FAKE_GEOTIFF_BYTES")
    zip_f = tmp_path / "raw_images.zip"
    zip_f.write_bytes(b"PK\x03\x04FAKE_ZIP")

    bad_req = PluginDetectRequest(ortho=str(ortho_f), project_uid="sh-proj-1", organization_uid="sh-org-1")
    try:
        _resolve_and_validate_qgis_detect_request(bad_req, app_home=app_home, store=store, allowed_root=tmp_path)
        raise AssertionError("Expected 422 when compressedImages is missing in paired SenseHawk request")
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 422 and "compressedImages" in str(getattr(exc, "detail", exc))

    good_req = PluginDetectRequest(
        client="qgis",
        client_version="2.8.6",
        project_uid="sh-proj-1",
        organization_uid="sh-org-1",
        scan_id="scan-2026-12",
        ortho=str(ortho_f),
        compressedImages=str(zip_f),
        calibratedParameters={"emissivity": 0.96, "reflected_temp_c": 22.0},
        idempotency_key="idem-sh-001",
    )
    det_req, sh_ctx, reused = _resolve_and_validate_qgis_detect_request(
        good_req, app_home=app_home, store=store, allowed_root=tmp_path
    )
    assert reused is None
    assert det_req.mode == "orthomosaic_with_raw_fallback"
    assert det_req.asset_path == str(ortho_f)
    assert det_req.raw_folder_path == str(zip_f)
    assert det_req.calibration_path and Path(det_req.calibration_path).is_file()
    assert sh_ctx["paired_inputs"] is True and sh_ctx["calibration_attached"] is True

    rid = store.create_run(pid, "ortho_only", {})
    store.create_job("job-idem-1", pid, rid, "inference", {"sensehawk_context": sh_ctx})
    _, _, reused2 = _resolve_and_validate_qgis_detect_request(
        good_req, app_home=app_home, store=store, allowed_root=tmp_path
    )
    assert reused2 is not None and reused2["job_id"] == "job-idem-1" and reused2["reused_idempotent"] is True


def test_hosted_calibration_and_owner_scoped_reuse(tmp_path):
    from types import SimpleNamespace
    import pytest

    hosted = tmp_path / "hosted"
    hosted.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    store = SQLiteStore(home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]
    ortho = hosted / "ortho.tif"
    raw = hosted / "raw.zip"
    ortho.write_bytes(b"tiff")
    raw.write_bytes(b"zip")
    req = PluginDetectRequest(ortho=str(ortho), compressedImages=str(raw),
                              calibratedParameters={"emissivity": 0.95},
                              project_uid="mission", idempotency_key="key")
    alice = SimpleNamespace(tenant_id="default", subject="alice")
    bob = SimpleNamespace(tenant_id="default", subject="bob")
    def resolve(request, principal):
        return _resolve_and_validate_qgis_detect_request(
            request, app_home=home, store=store, allowed_root=hosted, principal=principal)
    det, ctx, reused = resolve(req, alice)
    assert reused is None and Path(det.calibration_path).is_relative_to(hosted)
    rid = store.create_run(pid, "ortho_only", {})
    store.create_job("job", pid, rid, "inference", {"sensehawk_context": ctx})
    assert resolve(req, alice)[2]["job_id"] == "job"
    assert resolve(req, bob)[2] is None
    assert resolve(req.model_copy(update={"project_uid": "other"}), alice)[2] is None
    with pytest.raises(Exception) as exc:
        resolve(req.model_copy(update={"calibration_path": "https://example.com/cal.json"}), alice)
    assert exc.value.status_code == 422


def test_qgis_txt_calibration_reaches_pose_reader(tmp_path):
    from thermoai.plugins.raw_frame_registration import load_camera_pose_index
    store = SQLiteStore(tmp_path / "app.sqlite3")
    ortho, raw = tmp_path / "ortho.tif", tmp_path / "images.zip"
    ortho.write_bytes(b"tiff")
    raw.write_bytes(b"zip")
    text = "Image Name X Y Z Omega Phi Kappa\nframe.jpg 500000 1400000 110 1 2 3\n"
    req = PluginDetectRequest(ortho=str(ortho), compressedImages=str(raw),
        calibratedParameters={"file_text": "internal calibration"},
        externalCalibratedParameters={"file_text": text})
    det, ctx, _ = _resolve_and_validate_qgis_detect_request(
        req, app_home=tmp_path, store=store, allowed_root=tmp_path)
    folder = Path(det.calibration_path)
    assert folder.is_dir()
    assert (folder / "calibrated_camera_parameters.txt").read_text() == "internal calibration"
    assert (folder / "calibrated_external_camera_parameters.txt").read_text() == text
    poses, summary = load_camera_pose_index(folder, target_crs="EPSG:32643")
    assert poses and summary["pose_records"] == 1
    assert ctx["calibration_attached"]
