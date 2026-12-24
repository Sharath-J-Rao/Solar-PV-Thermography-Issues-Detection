"""Regression guards for v2.9.68.7 (cp0091) — HR-91 Live Logs, Clear Cursor, Option 2/3 Speed Parity, Map Refresh & Batch/Detect Isolation."""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
from PIL import Image

from thermoai.inference import InferenceConfig, InferenceMode, InferencePipeline
from thermoai.live_process_log import build_live_detection_and_batch_log
from thermoai.obb import OBBDetection
from thermoai.store import SQLiteStore


def test_hr91_live_log_clear_watermark_worker_fallback_and_batch_isolation(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs" / "inference_workers"
    log_dir.mkdir(parents=True, exist_ok=True)
    wlog = log_dir / "persistent_worker.log"
    wlog.write_text("OLD_WORKER_LINE_1\nOLD_WORKER_LINE_2\n", encoding="utf-8")

    class _FakeStore:
        def __init__(self) -> None:
            self.full_get_calls = 0
            self.events = [
                {
                    "id": "e1", "event_type": "progress", "status": "running",
                    "phase": "raw_batch_inferred", "message": "GPU batch 1/2: 8 raw image(s)",
                    "payload": {"asset_current": 8, "asset_total": 16, "tile_total": 99},
                    "created_at": "2026-12-23T10:00:01+00:00",
                },
                {
                    "id": "e2", "event_type": "progress", "status": "running",
                    "phase": "registering_raw_images", "message": "Registered raw frame 4/16",
                    "payload": {"asset_current": 4, "asset_total": 16, "tile_total": 99},
                    "created_at": "2026-12-23T10:00:05+00:00",
                },
            ]
            self.job = {
                "job_id": "job_opt2_1234",
                "status": "completed",
                "phase": "completed",
                "message": "Completed",
                "progress": {"mode": "orthomosaic_with_raw_fallback", "asset_current": 16, "asset_total": 16},
            }

        def get_job_status(self, _jid: str) -> dict:
            return dict(self.job)

        def get_job(self, _jid: str) -> dict:
            self.full_get_calls += 1
            return dict(self.job)

        def get_job_events(self, _jid: str, limit: int = 160) -> list[dict]:
            return list(self.events)[-limit:]

    store = _FakeStore()
    r1 = build_live_detection_and_batch_log(store=store, app_home=tmp_path, job_id="job_opt2_1234", scope="detect", source="all")
    assert "[frame 8/16]" in r1["content"]
    assert "[tile " not in r1["content"]
    assert "OLD_WORKER_LINE_1" in r1["content"]
    cur = r1["cursor"]
    assert cur["worker_log_bytes"] == wlog.stat().st_size

    r2 = build_live_detection_and_batch_log(
        store=store, app_home=tmp_path, job_id="job_opt2_1234", scope="detect", source="all",
        since_utc=cur["max_event_ts"], after_worker_bytes=cur["worker_log_bytes"], after_missed_bytes=cur["missed_log_bytes"],
    )
    assert "OLD_WORKER_LINE_1" not in r2["content"]
    assert "GPU batch 1/2" not in r2["content"]
    assert "Console cleared" in r2["content"]

    store.events.append({
        "id": "e3", "event_type": "progress", "status": "running",
        "phase": "fusing_option2_results", "message": "Option 2 fusion complete",
        "payload": {"asset_current": 16, "asset_total": 16},
        "created_at": "2026-12-23T10:00:12+00:00",
    })
    with wlog.open("a", encoding="utf-8") as fh:
        fh.write("NEW_WORKER_LINE_3\n")

    r3 = build_live_detection_and_batch_log(
        store=store, app_home=tmp_path, job_id="job_opt2_1234", scope="detect", source="all",
        since_utc=cur["max_event_ts"], after_worker_bytes=cur["worker_log_bytes"], after_missed_bytes=cur["missed_log_bytes"],
    )
    assert "OLD_WORKER_LINE_1" not in r3["content"]
    assert "Option 2 fusion complete" in r3["content"]
    assert "NEW_WORKER_LINE_3" in r3["content"]

    bdir = tmp_path / "batch_jobs"
    bdir.mkdir(parents=True, exist_ok=True)
    (bdir / "batch_001.json").write_text(json.dumps({
        "batch_id": "batch_001",
        "sites": [{"job_id": "job_opt2_1234", "tif_name": "site1.tif", "status": "completed", "detection_count": 5}],
    }), encoding="utf-8")
    store.full_get_calls = 0
    rb = build_live_detection_and_batch_log(store=store, app_home=tmp_path, batch_id="batch_001", scope="batch", source="events")
    assert "Batch Process batch_001" in rb["content"]
    assert store.full_get_calls == 0

    rd_iso = build_live_detection_and_batch_log(store=store, app_home=tmp_path, job_id=None, batch_id="batch_001", scope="detect", source="events")
    assert "Batch Process batch_001" not in rd_iso["content"]


def test_hr91_option3_live_logs_overlapped_prefetch_and_adaptive_grayscale_parity(tmp_path: Path) -> None:
    img_dir = tmp_path / "raw_imgs"
    img_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    rng = np.random.default_rng(91)
    for i in range(6):
        arr = rng.integers(40, 220, size=(96, 96, 3), dtype=np.uint8)
        arr[:, :, 0] = np.clip(arr[:, :, 0].astype(int) + 30, 0, 255).astype(np.uint8)
        p = img_dir / f"frame_{i:02d}.png"
        Image.fromarray(arr).save(p)
        paths.append(p)

    det_box = OBBDetection(
        class_index=1, confidence=0.88,
        polygon=((15.0, 15.0), (40.0, 15.0), (40.0, 40.0), (15.0, 40.0)),
    )
    gpu_batch_calls: list[int] = []
    progress_phases: list[str] = []

    def batch_det(imgs: list[np.ndarray]) -> list[list[OBBDetection]]:
        gpu_batch_calls.append(len(imgs))
        return [[det_box] if (len(gpu_batch_calls) == 1 and idx == 0) else [] for idx in range(len(imgs))]

    pipe = InferencePipeline(
        lambda img: [det_box],
        InferenceConfig(
            mode=InferenceMode.STANDALONE_THERMAL_BATCH,
            tile_raw_images=False,
            raw_batch_size=3,
            raw_workers=2,
            multi_view_verification=True,
            grayscale_fallback=True,
            force_grayscale=False,
        ),
        progress_callback=lambda ev: progress_phases.append(str(ev.get("phase") or "")),
        batch_detector_fn=batch_det,
    )
    results, manifest = pipe.run_standalone_batch(paths, batch_id="opt3-test")
    assert len(results) == 6
    assert (manifest.get("image_count") or len(manifest.get("items") or [])) == 6
    assert gpu_batch_calls == [3, 3]
    for expected_phase in ("raw_batch_start", "raw_batch_prepared", "raw_batch_inferred", "raw_image_complete", "multiview_verification"):
        assert expected_phase in progress_phases


def test_hr91_fresh_site_manual_box_persists_in_sqlite_without_training_dataset_link(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    proj = store.ensure_default_project()
    pid = str(proj["id"])
    img_p = tmp_path / "fresh_site.png"
    Image.fromarray(np.full((128, 128, 3), 120, dtype=np.uint8)).save(img_p)

    jid, rid, _dup = store.enqueue_hosted_inference_job(
        "fresh-job-1", pid, "ortho_only", None,
        {"mode": "orthomosaic_only", "asset_path": str(img_p), "module_type": "crystalline_silicon"},
    )
    store.update_job(jid, status="running", phase="running", message="Running fresh detection")
    asset_doc = {
        "asset_path": str(img_p),
        "coordinate_space": "image_pixels",
        "width": 128,
        "height": 128,
        "detections": [],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})
    ctx = store.get_review_asset_context(jid, img_p)

    rec = store.record_reviewed_missed_issue(
        job_id=jid,
        asset_id=ctx["asset_id"],
        dataset_id=None,
        annotation_id="man-fresh-box-001",
        model_index=1,
        class_id=101,
        class_name="hotspot",
        class_display_name="Hotspot",
        polygon=[[10.0, 10.0], [40.0, 10.0], [40.0, 40.0], [10.0, 40.0]],
        coordinate_space="image_pixels",
        width=128,
        height=128,
        sample_image_path="",
        sample_label_path="",
        notes="Fresh site operator edit only",
        review_status="confirmed",
    )
    assert (rec.get("client_annotation_id") or rec.get("detection_id") or rec.get("id")) == "man-fresh-box-001"
    assert rec.get("dataset_id") is None
    dets = store.list_detections(rid, include_retired=False, include_excluded=False)
    assert any(d["id"] == "man-fresh-box-001" for d in dets)
    assert not (tmp_path / "reviewed_missed_issues").exists()
    assert not (tmp_path / "reviewed_confirmed_positives").exists()


def test_hr91_batch_vs_detection_training_isolation_and_map_refresh_contracts() -> None:
    repo = Path(__file__).resolve().parents[1]
    da_src = (repo / "thermoai" / "routes" / "detection_actions.py").read_text(encoding="utf-8")
    assert "def is_batch_training_feedback_job(" in da_src
    assert "allow_training_sync = is_batch_training_feedback_job(job)" in da_src
    assert "export_to_training=allow_training_sync" in da_src
    assert "def _detection_allows_training_feedback(" in da_src

    from thermoai.routes.detection_actions import is_batch_training_feedback_job as is_batch_fn
    assert is_batch_fn({"job_id": "j1", "request": {"mode": "orthomosaic_only", "asset_path": "/fresh/site.tif"}}) is False
    assert is_batch_fn({"job_id": "j2", "request": {"mode": "orthomosaic_with_raw_fallback"}}) is False
    assert is_batch_fn({"job_id": "j3", "request": {"batch_id": "batch-1234", "asset_path": "/reviewed/site.tif"}}) is True
    assert is_batch_fn({"job_id": "j4", "request": {"batch_geojson_compare": {"auto_add_missed": True}}}) is True

    html_src = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'cache: "no-store"' in html_src
    assert "HR-91-MAP-REFRESH" in html_src
    assert "setNatImgDims(null);" in html_src
    assert "if (allowAutoOpen && bs.last_completed_job_id) void reopenJob" not in html_src
    assert "function clearLiveProcessLog(" in html_src
    assert "onClick: () => clearLiveProcessLog(scopeMode)" in html_src

    api_src = (repo / "thermoai" / "api.py").read_text(encoding="utf-8")
    assert 'worker_env["PYTHONUNBUFFERED"] = "1"' in api_src
    ijr_src = (repo / "thermoai" / "inference_job_runner.py").read_text(encoding="utf-8")
    assert "HR-91-WORKER-CONSOLE-LIVE" in ijr_src
    assert "max_batch=24" in ijr_src
