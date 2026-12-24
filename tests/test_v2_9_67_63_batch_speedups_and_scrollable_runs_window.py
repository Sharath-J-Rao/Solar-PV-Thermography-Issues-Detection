"""Behavioral & performance regression tests for v2.9.67.63 (cp0029):
- HR-63-BATCH-PERF: Single open reader across site ZIP crops/strips, bulk SQLite missed/TP/retire commits,
  batched diagnostic log flushes, fast integer `_to_rgb_uint8`, and Master GeoJSON STRtree spatial cache.
- HR-63-RUNS-SCROLL-LIVE-TOP: Scrollable `Completed Detection Runs` window (`max-h-72 overflow-y-auto` + sticky `thead`)
  with live (`running`) and `queued` runs pinned at the top so `GPU Queue & Worker Logs` remains visible.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import time
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
from PIL import Image

from thermoai.config import load_class_map
from thermoai.export import create_orthomosaic_detection_zip
from thermoai.inference import _to_rgb_uint8
from thermoai.missed_diagnostics import append_missed_diagnostic_logs_batch
from thermoai.missed_geojson_import import import_missed_issues_from_geojson
from thermoai.store import SQLiteStore


def test_single_reader_reuse_in_orthomosaic_zip_export(tmp_path: Path, monkeypatch) -> None:
    """Exporting 30 detections into an orthomosaic site ZIP must open the raster reader ONCE (not 60-90 times)."""
    import thermoai.inference as inf_mod
    import thermoai.ingest as ing_mod

    img_p = tmp_path / "site_block_01.png"
    arr = np.full((600, 800, 3), 95, dtype=np.uint8)
    arr[200:260, 300:360, 0] = 240
    Image.fromarray(arr).save(img_p)

    open_count = {"inspect": 0, "reader": 0, "windows_read": 0}
    real_inspect = ing_mod.inspect_asset
    real_open_reader = inf_mod._open_asset_window_reader

    def _spy_inspect(path, *a, **kw):
        open_count["inspect"] += 1
        return real_inspect(path, *a, **kw)

    @contextmanager
    def _spy_open_reader(path, info, *a, **kw):
        open_count["reader"] += 1
        with real_open_reader(path, info, *a, **kw) as (rw, vr):
            def _spy_rw(x0, y0, w, h):
                open_count["windows_read"] += 1
                return rw(x0, y0, w, h)
            yield _spy_rw, vr

    monkeypatch.setattr(ing_mod, "inspect_asset", _spy_inspect)
    monkeypatch.setattr(inf_mod, "_open_asset_window_reader", _spy_open_reader)

    dets = [
        {
            "id": f"det-{i:03d}",
            "model_index": 1,
            "class_name": "hotspot",
            "confidence": 0.88,
            "review_status": "confirmed",
            "geometry": {
                "polygon": [
                    [float(40 + (i % 10) * 60), float(40 + (i // 10) * 120)],
                    [float(80 + (i % 10) * 60), float(40 + (i // 10) * 120)],
                    [float(80 + (i % 10) * 60), float(80 + (i // 10) * 120)],
                    [float(40 + (i % 10) * 60), float(80 + (i // 10) * 120)],
                ]
            },
        }
        for i in range(30)
    ]
    out_zip = tmp_path / "site_block_01_batch_detections.zip"
    res = create_orthomosaic_detection_zip(
        [{
            "asset_id": "a1",
            "asset_path": str(img_p),
            "crs": "EPSG:32643",
            "transform": [0.05, 0.0, 500000.0, 0.0, -0.05, 1435000.0],
            "width": 800,
            "height": 600,
            "detections": dets,
        }],
        output_path=out_zip,
        archive_root_name="site_block_01",
        class_map=load_class_map(),
    )
    assert res["detection_count"] == 30
    assert res["annotated_image_count"] == 30
    assert open_count["reader"] == 1, f"Expected exactly 1 shared window-reader open for 30 detections, got {open_count['reader']}"
    assert open_count["windows_read"] == 60  # 30 crops + 30 512x512 strips
    with ZipFile(out_zip, "r") as zf:
        names = zf.namelist()
        assert len([n for n in names if "/crops/" in n]) == 30
        assert len([n for n in names if "/issue_images/" in n]) == 30


def test_bulk_sqlite_missed_tp_and_retire_persistence_speed_and_parity(tmp_path: Path) -> None:
    """Importing 40 GeoJSON features (20 matched TPs + 20 missed) & retiring 30 raw boxes runs via bulk SQLite commits."""
    app_home = tmp_path / "app_home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "bulk_perf.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "ortho_fast.png"
    Image.new("RGB", (1024, 1024), (110, 110, 110)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 1024, "height": 1024})
    req = {"mode": "orthomosaic_only", "module_type": "crystalline_silicon", "asset_path": str(ortho_p), "batch_id": "batch-fast"}
    rid = store.create_run(pid, "ortho_only", req)
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-fast-63"
    store.create_job(jid, pid, rid, "inference", req)

    cmap = load_class_map()
    diode_entry = next(v for v in cmap.model_by_index.values() if v["name"] == "diode_failure")

    # 20 model detections that match first 20 GeoJSON boxes + 10 extra raw detections to be retired
    raw_dets = []
    for i in range(30):
        x0 = 20.0 + (i % 10) * 95.0
        y0 = 20.0 + (i // 10) * 95.0
        raw_dets.append({
            "id": f"raw-det-{i:03d}",
            "class_index": int(diode_entry["model_index"]),
            "class_id": int(diode_entry["class_id"]),
            "confidence": 0.90,
            "polygon": [[x0, y0], [x0 + 40.0, y0], [x0 + 40.0, y0 + 40.0], [x0, y0 + 40.0]],
        })

    asset_doc = {
        "asset_id": aid,
        "asset_path": str(ortho_p),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [1.0, 0.0, 500000.0, 0.0, -1.0, 1435000.0],
        "width": 1024,
        "height": 1024,
        "detections": raw_dets,
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="running", phase="geojson_compare", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    # Build 40 GeoJSON features: 0..19 match raw_dets[0..19]; 20..39 are missed (placed at y >= 400)
    features = []
    for i in range(40):
        if i < 20:
            px0 = 20.0 + (i % 10) * 95.0
            py0 = 20.0 + (i // 10) * 95.0
        else:
            k = i - 20
            px0 = 20.0 + (k % 10) * 95.0
            py0 = 420.0 + (k // 10) * 95.0
        gx0, gx1 = 500000.0 + px0, 500000.0 + px0 + 40.0
        gy_top, gy_bot = 1435000.0 - py0, 1435000.0 - (py0 + 40.0)
        features.append({
            "type": "Feature",
            "id": f"gf-{i}",
            "properties": {"class_name": "diode_failure"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[gx0, gy_top], [gx1, gy_top], [gx1, gy_bot], [gx0, gy_bot], [gx0, gy_top]]],
            },
        })

    t0 = time.perf_counter()
    rep = import_missed_issues_from_geojson(
        _batch_in_progress=True,
        store=store,
        app_home=app_home,
        job_id=jid,
        asset_path=str(ortho_p),
        geojson_data={
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
            "features": features,
        },
        review_geojson_only=True,
        match_same_class_only=True,
    )
    elapsed = time.perf_counter() - t0
    assert rep["imported_missed_count"] == 20
    assert rep["matched_geojson_imported_count"] == 20
    assert rep["retired_raw_model_detections_count"] == 30
    assert elapsed < 4.0, f"Expected fast bulk GeoJSON compare + harvest (<4s), took {elapsed:.2f}s"

    active_rows = store.list_detections(rid, limit=-1, include_retired=False, include_excluded=False)
    assert len(active_rows) == 40
    # Verify batch diagnostic log flushed all 20 missed issues cleanly
    jsonl_p = app_home / "logs" / "missed_detections_diagnostics.jsonl"
    assert jsonl_p.is_file()
    lines = [ln for ln in jsonl_p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 20


def test_fast_uint8_rgb_and_scrollable_runs_window_with_live_queued_pinned_top() -> None:
    # 1. Fast integer _to_rgb_uint8 parity
    chw = np.zeros((3, 32, 32), dtype=np.uint8)
    chw[0, :, :] = 200
    valid = np.ones((3, 32, 32), dtype=bool)
    valid[:, 0, 0] = False
    rgb = _to_rgb_uint8(chw, valid, value_range=None, channel_first=True)
    assert rgb.shape == (32, 32, 3) and rgb.dtype == np.uint8
    assert tuple(rgb[0, 0]) == (0, 0, 0)
    assert tuple(rgb[5, 5]) == (200, 0, 0)

    # 2. Frontend contracts for scrollable runs table + live/queued pinned at top
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert '"data-testid": "detection-runs-scroll-window"' in html
    assert 'className: "max-h-72 overflow-y-auto overflow-x-auto"' in html
    assert 'className: "sticky top-0 z-10 border-b border-[var(--border-hairline)] bg-[var(--surface-primary)]' in html
    assert "const statusRank = (s) =>" in html
    assert '"LIVE · RUNNING"' in html
    assert '`QUEUED #${qEntry.queue_position}`' in html
