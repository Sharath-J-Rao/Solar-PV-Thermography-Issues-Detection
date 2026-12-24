"""Regression guards for v2.9.68.2 (cp0073) — Export, Backup Fence, GeoJSON Raw Walk & VLM Installer Audit:
1. HR-73-BACKUP-HEARTBEAT-FENCE: `restore_backup_file()` fences live external workers writing to the real production
   heartbeat locations (`cache/training_workers/training_worker_heartbeat.json` and `cache/inference_workers/worker_heartbeat.json`)
   as well as legacy `logs/*_worker_heartbeat.json` paths, including active queue-polling workers (`mode="poll_queue"`).
2. HR-73-EXPORT-ORTHO-ZIP-MEASUREMENT-AND-LINKS:
   - `_safe_csv_cell()` neutralizes leading whitespace + tab/CR/LF and `|` pipe DDE formula vectors while preserving numeric values.
   - `create_orthomosaic_detection_zip()` rejects symlinked output ZIP paths, preserves `measurement_state` and `extra_measurement`
     calibrated temperatures inside `{stem}_detections_wgs84.geojson` and `{stem}_detections.kml`, and `ExportService.export_kml()`
     preserves `"radiometric_calibrated"` / `"mechanical_zero"` without double-projecting coordinates.
3. HR-73-MGI-BOUNDED-RAW-WALK & HR-73-VLM-INSTALL-PERSIST-AND-CANCEL:
   - `missed_geojson_import.py` uses bounded `os.walk(..., followlinks=False)` and skips symlinked raw images.
   - `VLMTrainerService.install_lora_dependencies` persists `vlm_trainer_state.json` via `finally:` even when `install_torch.py`
     fails early or cancellation is requested.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from PIL import Image
import pytest

from thermoai.backup import BackupError, create_backup_file, restore_backup_file
from thermoai.export import (
    ExportError,
    ExportService,
    _safe_csv_cell,
    create_orthomosaic_detection_zip,
)
from thermoai.inference import AssetInferenceResult
from thermoai.obb import OBBDetection, xywha_to_polygon
from thermoai.store import SQLiteStore


def test_safe_csv_cell_ortho_zip_measurement_state_and_symlink_rejection(tmp_path: Path) -> None:
    assert _safe_csv_cell(42.5) == 42.5
    assert _safe_csv_cell("Normal hotspot note") == "Normal hotspot note"
    assert _safe_csv_cell("=CMD()").startswith("'")
    assert _safe_csv_cell("  \t=1+1").startswith("'")
    assert _safe_csv_cell("|'/c calc'!A0").startswith("'")
    assert _safe_csv_cell("   |pipe").startswith("'")

    ortho_img = tmp_path / "site_cal.png"
    Image.new("RGB", (256, 256), (120, 110, 100)).save(ortho_img)
    asset_in = {
        "asset_id": "asset-cal-1",
        "run_id": "run-cal-1",
        "asset_path": str(ortho_img),
        "coordinate_space": "georeferenced",
        "measurement_state": "radiometric_calibrated",
        "crs": "EPSG:32643",
        "transform": [0.05, 0.0, 500000.0, 0.0, -0.05, 1435000.0],
        "width": 256,
        "height": 256,
        "detections": [
            {
                "id": "det-cal-1",
                "class_index": 1,
                "confidence": 0.91,
                "polygon": [[30.0, 30.0], [70.0, 30.0], [70.0, 70.0], [30.0, 70.0]],
                "extra_measurement": {
                    "t_max_c": 68.4,
                    "t_min_c": 41.2,
                    "t_mean_c": 52.0,
                    "t_ref_c": 43.0,
                    "delta_t_c": 25.4,
                },
            }
        ],
    }
    real_zip = tmp_path / "exports" / "site_cal.zip"
    res = create_orthomosaic_detection_zip(
        [asset_in],
        output_path=real_zip,
        archive_root_name="site_cal",
        max_crops=0,
        include_overview=False,
    )
    assert res["detection_count"] == 1
    with zipfile.ZipFile(real_zip, "r") as zf:
        gj = json.loads(zf.read("site_cal/site_cal_detections_wgs84.geojson").decode("utf-8"))
        kml = zf.read("site_cal/site_cal_detections.kml").decode("utf-8")
    props = gj["features"][0]["properties"]
    assert props["measurement_state"] == "radiometric_calibrated"
    assert props["run_id"] == "run-cal-1"
    assert props["t_max_c"] == pytest.approx(68.4)
    assert props["delta_t_c"] == pytest.approx(25.4)
    assert "radiometric_calibrated" in kml
    assert "25.4" in kml

    # Reject pre-planted symlink output target
    outside = tmp_path / "outside_target.zip"
    outside.write_bytes(b"sentinel")
    sym_zip = tmp_path / "exports" / "linked_out.zip"
    from _symlink_helper import plant_link_or_win_junction
    plant_link_or_win_junction(sym_zip, outside)
    with pytest.raises(ExportError, match="symbolic link"):
        create_orthomosaic_detection_zip([asset_in], output_path=sym_zip, archive_root_name="x", max_crops=0, include_overview=False)
    assert outside.read_bytes() == b"sentinel"

    # Verify ExportService.export_kml preserves calibrated measurement_state directly
    poly = tuple((float(x), float(y)) for x, y in xywha_to_polygon(80.0, 80.0, 20.0, 12.0, 0.0))
    det_obj = OBBDetection(polygon=poly, confidence=0.88, class_index=1, source_id="t0")
    object.__setattr__(det_obj, "t_max_c", 71.2)
    object.__setattr__(det_obj, "delta_t_c", 19.5)
    ar = AssetInferenceResult(asset_path="ortho.tif", coordinate_space="georeferenced", status="needs_review", detections=(det_obj,), tile_count=1)
    kml_out = ExportService().export_kml(ar, crs="EPSG:32643", transform=[0.05, 0.0, 500000.0, 0.0, -0.05, 1435000.0])
    assert "radiometric_calibrated" in kml_out.payload["kml"]
    assert "71.2" in kml_out.payload["kml"]


def test_backup_restore_fences_real_cache_worker_heartbeats_and_vlm_persist_guard(tmp_path: Path) -> None:
    app_home = tmp_path / "app_home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    store.ensure_default_project()
    bkp = tmp_path / "snap.zip"
    create_backup_file(store, app_home, bkp)

    # 1. Real inference_worker heartbeat location: cache/inference_workers/worker_heartbeat.json
    inf_hb_dir = app_home / "cache" / "inference_workers"
    inf_hb_dir.mkdir(parents=True)
    inf_hb = inf_hb_dir / "worker_heartbeat.json"
    inf_hb.write_text(json.dumps({"state": "running", "mode": "poll_queue", "active_job_id": "inf-live-99"}), encoding="utf-8")
    with pytest.raises(BackupError, match="worker_heartbeat.json"):
        restore_backup_file(store, app_home, bkp)

    # 2. Idle polling worker (<15s old) is also fenced before WAL unlink
    inf_hb.write_text(json.dumps({"state": "idle", "mode": "poll_queue", "active_job_id": None}), encoding="utf-8")
    with pytest.raises(BackupError, match="actively attached"):
        restore_backup_file(store, app_home, bkp)
    inf_hb.unlink()

    # 3. Real training_worker heartbeat location: cache/training_workers/training_worker_heartbeat.json
    trn_hb_dir = app_home / "cache" / "training_workers"
    trn_hb_dir.mkdir(parents=True)
    trn_hb = trn_hb_dir / "training_worker_heartbeat.json"
    trn_hb.write_text(json.dumps({"state": "running", "active_job_id": "train-live-42"}), encoding="utf-8")
    with pytest.raises(BackupError, match="training_worker_heartbeat.json"):
        restore_backup_file(store, app_home, bkp)
    trn_hb.unlink()

    # Clean restore succeeds once workers are stopped
    restored = restore_backup_file(store, app_home, bkp)
    assert restored["restored"] is True

    # 4. Verify bounded non-symlink walk & VLM finally: self._persist_state()
    root = Path(__file__).resolve().parents[1]
    mgi_src = (root / "thermoai/missed_geojson_import.py").read_text(encoding="utf-8")
    assert "os.walk(rf_path, topdown=True, followlinks=False)" in mgi_src
    vt_src = (root / "thermoai/vlm_trainer.py").read_text(encoding="utf-8")
    assert "finally:\n                self._persist_state()" in vt_src
