"""Robust tests for GeoJSON Quality Engine, compact calibration metadata, and live multi-scan reconciliation."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from thermoai.config import load_class_map
from thermoai.export import build_inference_geojson
from thermoai.geojson_quality import run_geojson_quality_engine
from thermoai.multiscan_reconciliation import reconcile_job_with_previous_scan
from thermoai.store import SQLiteStore


def test_geojson_quality_engine_dedup_cross_class_overlap_and_compact_calibration(tmp_path: Path) -> None:
    cmap = load_class_map()
    asset = {
        "asset_id": "a1",
        "asset_path": str(tmp_path / "site.tif"),
        "asset_name": "site.tif",
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1500000.0],
        "width": 500,
        "height": 500,
        "detections": [
            {"id": "d1", "class_index": 1, "confidence": 0.91, "polygon": [[10, 10], [50, 10], [50, 50], [10, 50]], "review_status": "confirmed"},
            {"id": "d1_dup", "class_index": 1, "confidence": 0.65, "polygon": [[10, 10], [50, 10], [50, 50], [10, 50]], "review_status": "needs_review"},
            {"id": "d2_other_cls", "class_index": 2, "confidence": 0.80, "polygon": [[12, 12], [48, 12], [48, 48], [12, 48]], "review_status": "needs_review"},
        ],
    }
    cal = {"classes": {"1": [[0.5, 0.2], [1.0, 0.85]]}}
    gj = build_inference_geojson([asset], class_map=cmap, metadata={"confidence_calibration": cal})
    # Raw curve table must NOT bloat metadata; compact summary fields must be present!
    assert "confidence_calibration" not in gj["metadata"]
    assert gj["metadata"]["confidence_calibration_applied"] is True
    assert gj["metadata"]["calibrated_class_count"] == 1
    qe = gj["metadata"]["quality_engine"]
    assert qe["passed_structural_validation"] is True
    assert qe["same_class_duplicates_suppressed"] == 1
    assert qe["cross_class_overlaps_flagged"] == 1
    assert len(gj["features"]) == 2
    by_id = {f["id"]: f["properties"] for f in gj["features"]}
    assert by_id["d1"]["calibrated_confidence"] == 0.85
    assert "cross_class_spatial_overlap" in by_id["d1"]["qc_flags"]

    # Verified-human status when all remaining features are confirmed with zero blocking flags
    single_ok = build_inference_geojson([{**asset, "detections": [asset["detections"][0]]}], class_map=cmap)
    assert single_ok["metadata"]["quality_engine"]["inspection_status"] == "verified"


def test_multiscan_reconciliation_works_during_running_job_finalization(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    pid = store.ensure_default_project()["id"]
    img1 = tmp_path / "site_alpha_2026-01-01.png"
    img2 = tmp_path / "site_alpha_2026-02-01.png"
    Image.new("RGB", (200, 200), (100, 100, 100)).save(img1)
    Image.new("RGB", (200, 200), (100, 100, 100)).save(img2)

    tf = [0.1, 0.0, 500000.0, 0.0, -0.1, 1500000.0]
    rid1 = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.create_job("job-scan-1", pid, rid1, "inference", {"mode": "orthomosaic_only", "site_name": "Site Alpha", "scan_date": "2026-01-01"})
    res1 = {
        "mode": "orthomosaic_only",
        "assets": [{
            "asset_id": "a1", "asset_path": str(img1), "asset_name": img1.name,
            "coordinate_space": "georeferenced", "crs": "EPSG:32643", "transform": tf, "width": 200, "height": 200,
            "detections": [
                {"id": "p-persist", "class_index": 1, "class_id": 101, "confidence": 0.88, "polygon": [[20, 20], [50, 20], [50, 50], [20, 50]], "review_status": "confirmed"},
                {"id": "p-unverified-missed", "class_index": 2, "class_id": 102, "confidence": 0.72, "polygon": [[120, 120], [150, 120], [150, 150], [120, 150]], "review_status": "needs_review"},
            ],
        }],
    }
    store.persist_inference_result("job-scan-1", res1)
    store.update_job("job-scan-1", status="completed", phase="completed", result=res1)

    # Scan 2 is still RUNNING when _run_optional_multiscan_reconciliation_stage runs!
    rid2 = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.create_job("job-scan-2", pid, rid2, "inference", {"mode": "orthomosaic_only", "site_name": "Site Alpha", "scan_date": "2026-02-01"})
    store.update_job("job-scan-2", status="running", phase="finalizing")
    res2 = {
        "mode": "orthomosaic_only",
        "assets": [{
            "asset_id": "a2", "asset_path": str(img2), "asset_name": img2.name,
            "coordinate_space": "georeferenced", "crs": "EPSG:32643", "transform": tf, "width": 200, "height": 200,
            "detections": [
                {"id": "c-match", "class_index": 1, "class_id": 101, "confidence": 0.90, "polygon": [[21, 21], [51, 21], [51, 51], [21, 51]], "review_status": "needs_review"},
            ],
        }],
    }
    store.persist_inference_result("job-scan-2", res2)
    rec = reconcile_job_with_previous_scan(
        store, "job-scan-2", mode_policy="conservative_retain", persist=True, result_override=res2
    )
    assert rec["applied"] is True
    assert rec["persistent_across_scans_count"] == 1
    assert rec["conservatively_retained_count"] == 1
    assert len(res2["assets"][0]["detections"]) == 2
    retained = next(d for d in res2["assets"][0]["detections"] if d["id"] != "c-match")
    assert retained["review_status"] == "needs_review"
    assert retained["reconciliation_state"] == "retained_unverified_from_prior_scan"
