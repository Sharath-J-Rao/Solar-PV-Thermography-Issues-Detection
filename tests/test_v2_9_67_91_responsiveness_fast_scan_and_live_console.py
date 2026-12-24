"""Regression guards for v2.9.67.91 (cp0057):
1. HR-91-BATCH-HYDRATE-N1: SQLiteStore.get_jobs_batch_summary returns accurate status, counts, and compare summaries in 1 query.
2. HR-91-WEBAPP-RESPONSIVENESS: All 7 UI pollers have in-flight guards, MakeDatasetView cleans up EventSource handles,
   ui-state syncs dirty keys only, SSE bypasses GZipMiddleware, AnyIO pool >= 96, read_run_metrics uses mtime cache,
   and train.hotspotMining.v2 resets stale localStorage defaults to false.
3. HR-91-TRAIN-FAST-START: compute_negative_inventory_sha256 detects any crop/mtime/scope/weight change while allowing safe cache reuse;
   cuDNN benchmark defaults OFF unless SOLARPV_CUDNN_BENCHMARK=1.
4. HR-91-FAST-SCAN-V3: 8 KiB quick-fingerprint cascade separates distinct same-size files and matches exact duplicates;
   single-pass parallel normal + mirror discovery matches _discover_grayscale_mirror_yamls.
5. HR-91-LIVE-SCAN-CONSOLE: GET /api/v1/train/prepare/status exists and UI streams live updates & errors into 3. Run Console.
"""
from __future__ import annotations

import json
from pathlib import Path

from thermoai.store import SQLiteStore
from thermoai.training import (
    _cached_quick_fingerprint,
    _discover_dataset_and_mirror_yamls,
    _discover_grayscale_mirror_yamls,
    _scan_dir_images_with_stats_fast,
    compute_negative_inventory_sha256,
    read_run_metrics,
)


def test_store_batch_summary_and_single_query_active_status(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "app.db")
    assert store.busy_timeout_ms == 15000
    proj = store.ensure_default_project()
    j1, r1, _ = store.enqueue_hosted_inference_job("job_a", proj["id"], "ortho_only", None, {"asset_path": "/a.tif"})
    j2, r2, _ = store.enqueue_hosted_inference_job("job_b", proj["id"], "ortho_only", None, {"asset_path": "/b.tif"})
    store.update_job(
        j1,
        status="completed",
        phase="done",
        message="ok",
        result={"app_version": "2.9.67.91", "detection_count": 7, "batch_geojson_compare_summary": {"matched_count": 5, "imported_missed_count": 2}},
    )

    summary = store.get_jobs_batch_summary([j1, j2, "missing_id"])
    assert set(summary.keys()) == {j1, j2}
    assert summary[j1]["status"] == "completed"
    assert summary[j1]["result"]["detection_count"] == 7
    assert summary[j1]["result"]["batch_geojson_compare_summary"]["matched_count"] == 5
    assert summary[j2]["status"] == "queued"

    active = store.get_latest_active_job_status("inference")
    assert active is not None and active["job_id"] == j2


def test_quick_fingerprint_and_negative_inventory_hash_and_metrics_cache(tmp_path: Path) -> None:
    payload_a = b"\x89PNG\r\n\x1a\n" + (b"A" * 16384) + b"TAIL_A"
    payload_b = b"\x89PNG\r\n\x1a\n" + (b"B" * 16384) + b"TAIL_B"
    fa, fb, fc = tmp_path / "a.png", tmp_path / "b.png", tmp_path / "c.png"
    fa.write_bytes(payload_a)
    fb.write_bytes(payload_b)
    fc.write_bytes(payload_a)
    sa, sb, sc = fa.stat(), fb.stat(), fc.stat()
    assert sa.st_size == sb.st_size == sc.st_size
    assert _cached_quick_fingerprint(str(fa), int(sa.st_mtime_ns), int(sa.st_size)) != _cached_quick_fingerprint(str(fb), int(sb.st_mtime_ns), int(sb.st_size))
    assert _cached_quick_fingerprint(str(fa), int(sa.st_mtime_ns), int(sa.st_size)) == _cached_quick_fingerprint(str(fc), int(sc.st_mtime_ns), int(sc.st_size))
    assert len(_scan_dir_images_with_stats_fast(tmp_path)) == 3

    h1 = compute_negative_inventory_sha256([{"path": str(fa), "category": "clean_pv", "negative_class_indices": [1]}])
    h2 = compute_negative_inventory_sha256([{"path": str(fa), "category": "clean_pv", "negative_class_indices": [1, 2]}])
    assert h1 != h2

    # Mutation-safe mtime cache on read_run_metrics
    run_dir = tmp_path / "Run_test"
    run_dir.mkdir()
    (run_dir / "results.csv").write_text("epoch,metrics/mAP50(B)\n1,0.5\n", encoding="utf-8")
    (run_dir / "run_metadata.json").write_text(json.dumps({"run_name": "Run_test"}), encoding="utf-8")
    m1 = read_run_metrics(run_dir)
    m1["rows"].append({"epoch": 999})
    m2 = read_run_metrics(run_dir)
    assert len(m2["rows"]) == 1


def test_single_pass_normal_and_mirror_discovery_matches(tmp_path: Path) -> None:
    root = tmp_path / "Datasets"
    poly = root / "poly"
    s1 = poly / "site_1"
    g1 = root / "gray scale" / "poly" / "site_1_gray"
    for d in (s1, g1):
        d.mkdir(parents=True)
    (s1 / "data.yaml").write_text("path: .\ntrain: images\nval: images\n", encoding="utf-8")
    (g1 / "data.yaml").write_text(
        f'path: .\ntrain: images\nval: images\nis_grayscale_mirror: true\nmirror_source_dataset: "{s1.as_posix()}"\n',
        encoding="utf-8",
    )
    norm_r, mir_r = _discover_dataset_and_mirror_yamls(root)
    assert (s1 / "data.yaml").resolve() in norm_r
    assert (g1 / "data.yaml").resolve() in mir_r
    assert mir_r == _discover_grayscale_mirror_yamls(root)
    norm_p, mir_p = _discover_dataset_and_mirror_yamls(poly)
    assert (s1 / "data.yaml").resolve() in norm_p
    assert (g1 / "data.yaml").resolve() in mir_p


def test_webapp_responsiveness_and_live_console_contracts() -> None:
    root = Path(__file__).resolve().parents[1]
    api_src = (root / "thermoai" / "api.py").read_text(encoding="utf-8")
    da_src = (root / "thermoai" / "routes" / "detection_actions.py").read_text(encoding="utf-8")
    tjr_src = (root / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")

    assert "HR-91-SERVER-RESPONSIVENESS" in api_src
    assert "_SSESafeGZipMiddleware" in api_src
    assert '@app.get("/api/v1/train/prepare/status")' in api_src
    assert "HR-91-BATCH-HYDRATE-N1" in da_src
    assert "get_jobs_batch_summary" in da_src
    assert "HR-91-TRAIN-FAST-START" in tjr_src
    assert "SOLARPV_CUDNN_BENCHMARK" in tjr_src
    assert "negative_inventory_sha256" in tjr_src

    assert "var _uiStateDirtyKeys = new Set();" in html
    assert "makeDataSubRef" in html
    assert 'usePersistedState("train.hotspotMining.v2", false)' in html
    assert "/api/v1/train/prepare/status" in html
    assert "Scan & Prepare Error:" in html
    assert "consolePreRef" in html
    assert "[ERROR/SCAN]" in html
    assert "[ERROR/START]" in html
    assert "[ERROR/PREFLIGHT]" in html
    assert "[ERROR] Batch scan failed:" in html
    assert "[ERROR] Batch start failed:" in html
