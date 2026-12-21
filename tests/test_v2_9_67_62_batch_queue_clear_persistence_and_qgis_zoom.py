"""Behavioral regression tests for v2.9.67.62 (cp0028):
- HR-62-BATCH-QUEUE-CLEAR: Clearing queued inference jobs in SQLite & `/api/v1/detect/batch-folder-job/clear-queue`
- HR-62-QUEUE-PERSIST-REFRESH: Hard-refresh persistence of Batch & GPU Queue windows + string-safe UIStateStore cleared flag
- HR-62-QGIS-CANVAS-ZOOM: Cursor-anchored wheel zoom invariance, marquee box-zoom framing, & UI wiring across canvases.
"""
from __future__ import annotations

import math
from pathlib import Path

from thermoai.store import SQLiteStore
from thermoai.ui_state import UIStateStore


def _js_qgis_wheel_zoom(
    prev_zoom: float,
    prev_pan: tuple[float, float],
    rect_left: float,
    rect_top: float,
    rect_w: float,
    rect_h: float,
    client_x: float,
    client_y: float,
    delta_y: float,
    delta_mode: int = 0,
    min_zoom: float = 0.15,
    max_zoom: float = 32.0,
) -> tuple[float, tuple[float, float]]:
    """Mirror `computeQgisWheelZoom` in `thermoai/web/index.html` and verify cursor-point stationarity."""
    norm_delta = delta_y * 36.0 if delta_mode == 1 else (delta_y * 320.0 if delta_mode == 2 else delta_y)
    clamped = max(-240.0, min(240.0, norm_delta))
    factor = math.pow(1.0018, -clamped)
    z1 = max(min_zoom, min(max_zoom, round(prev_zoom * factor, 5)))
    dx = client_x - (rect_left + rect_w * 0.5)
    dy = client_y - (rect_top + rect_h * 0.5)
    ratio = z1 / prev_zoom
    p1x = round(dx - (dx - prev_pan[0]) * ratio, 2)
    p1y = round(dy - (dy - prev_pan[1]) * ratio, 2)
    return z1, (p1x, p1y)


def _js_qgis_box_zoom(
    stage_w: float,
    stage_h: float,
    disp_w: float,
    disp_h: float,
    domain_w: float,
    domain_h: float,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    min_zoom: float = 0.15,
    max_zoom: float = 32.0,
    margin: float = 0.80,
) -> tuple[float, tuple[float, float]]:
    """Mirror `computeQgisBoxZoom` in `thermoai/web/index.html` and verify box center lands at viewport center."""
    cx_disp = (((min(x1, x2) + max(x1, x2)) * 0.5) / domain_w) * disp_w
    cy_disp = (((min(y1, y2) + max(y1, y2)) * 0.5) / domain_h) * disp_h
    bw_disp = max(8.0, (abs(x2 - x1) / domain_w) * disp_w)
    bh_disp = max(8.0, (abs(y2 - y1) / domain_h) * disp_h)
    target_zoom = min((stage_w * margin) / bw_disp, (stage_h * margin) / bh_disp)
    z1 = max(min_zoom, min(max_zoom, round(target_zoom, 4)))
    return z1, (round(-(cx_disp - disp_w * 0.5) * z1, 2), round(-(cy_disp - disp_h * 0.5) * z1, 2))


def test_sqlite_clear_queued_inference_jobs_preserves_running_and_completed(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "queue_clear.sqlite3")
    pid = store.ensure_default_project()["id"]

    j_q1, r_q1, _ = store.enqueue_hosted_inference_job("job-q-1", pid, "ortho_only", None, {"asset_path": "/a/1.tif", "batch_id": "batch-qtest"})
    j_q2, r_q2, _ = store.enqueue_hosted_inference_job("job-q-2", pid, "ortho_only", None, {"asset_path": "/a/2.tif", "batch_id": "batch-qtest"})
    j_run, _r_run, _ = store.enqueue_hosted_inference_job("job-run-1", pid, "ortho_only", None, {"asset_path": "/a/3.tif", "batch_id": "batch-qtest"})
    store.update_job(j_run, status="running", phase="tiling", message="Processing tiles")

    j_done, _r_done, _ = store.enqueue_hosted_inference_job("job-done-1", pid, "ortho_only", None, {"asset_path": "/a/4.tif", "batch_id": "batch-qtest"})
    store.update_job(j_done, status="completed", phase="completed", message="Done")

    q_before = store.get_accelerator_queue(limit=50)
    assert q_before["queued_count"] == 2
    assert q_before["running_count"] == 1

    drained = store.clear_queued_inference_jobs(pid)
    assert drained["cancelled_count"] == 2
    assert set(drained["cancelled_job_ids"]) == {j_q1, j_q2}

    assert store.get_job_status(j_q1)["status"] == "cancelled"
    assert store.get_job_status(j_q2)["status"] == "cancelled"
    assert store.get_run(r_q1)["status"] == "cancelled"
    assert store.get_run(r_q2)["status"] == "cancelled"
    assert store.get_job_status(j_run)["status"] == "running"
    assert store.get_job_status(j_done)["status"] == "completed"

    q_after = store.get_accelerator_queue(limit=50)
    assert q_after["queued_count"] == 0
    assert q_after["running_count"] == 1


def test_ui_state_string_contract_and_frontend_queue_persistence_and_qgis_zoom(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    da_src = (root / "thermoai/routes/detection_actions.py").read_text(encoding="utf-8")

    # 1. Clear Queue route & UI wiring
    assert '@router.post("/api/v1/detect/batch-folder-job/clear-queue")' in da_src
    assert "cleared_from_queue_view" in da_src
    assert '"batchQueueCleared": "true"' in da_src
    assert '"batchQueueCleared": "false"' in da_src
    assert 'post("/api/v1/detect/batch-folder-job/clear-queue"' in html
    assert "function clearBatchQueue(" in html
    assert "Clear Queue" in html
    assert "Clear Queued Jobs" in html

    # 2. Hard-refresh persistence of Batch & GPU Queue windows + string-safe UIStateStore writes
    assert '"data-testid": "batch-queue-window"' in html
    assert 'loadLocal("det.batchSites", [])' in html
    assert 'saveLocal("det.batchSites",' in html
    assert 'usePersistedState("det.batchStatus", "")' in html
    assert 'usePersistedState("det.batchSkipped", [])' in html
    assert 'usePersistedState("det.queueWindowOpen", true)' in html
    assert 'usePersistedState("det.gpuQueueEntries", [])' in html

    ui_store = UIStateStore(tmp_path / "ui_state.json")
    ui_store.update({"activeBatchId": "batch-persist99", "batchQueueCleared": "false"})
    assert ui_store.get()["activeBatchId"] == "batch-persist99"
    assert ui_store.get()["batchQueueCleared"] == "false"
    ui_store.update({
        "activeBatchId": "",
        "batchQueueCleared": "true",
        "det.activeBatchId": '""',
        "det.batchSites": "[]",
        "det.batchStatus": '""',
        "det.batchSkipped": "[]",
    })
    assert ui_store.get()["batchQueueCleared"] == "true"
    assert ui_store.get()["activeBatchId"] == ""
    assert ui_store.get()["det.batchSites"] == "[]"

    # 3. QGIS-style cursor-anchored wheel zoom, marquee box-zoom, & Zoom-to-Selection wiring
    assert "function computeQgisWheelZoom(" in html
    assert "function computeQgisBoxZoom(" in html
    assert "function useQgisCanvasWheel(" in html
    assert 'addEventListener("wheel", handleWheel, { passive: false })' in html
    assert "function zoomToActiveSelection()" in html
    assert '["zoom_box", "Zoom Box (B)"' in html


def test_qgis_cursor_anchored_wheel_zoom_and_marquee_box_zoom_math() -> None:
    """Verify off-center cursor stationarity during wheel zoom and exact center framing during marquee box zoom."""
    rect_left, rect_top, rect_w, rect_h = 120.0, 80.0, 1200.0, 800.0
    disp_w, disp_h, raster_w, raster_h = 1000.0, 750.0, 16000.0, 12000.0

    def to_raster_px(cx: float, cy: float, z: float, pan: tuple[float, float]) -> tuple[float, float]:
        lx = (cx - rect_left - rect_w * 0.5 - pan[0]) / z + disp_w * 0.5
        ly = (cy - rect_top - rect_h * 0.5 - pan[1]) / z + disp_h * 0.5
        return (lx / disp_w) * raster_w, (ly / disp_h) * raster_h

    zoom = 1.35
    pan = (210.0, -145.0)
    cursor_x, cursor_y = 415.0, 265.0
    anchor_before = to_raster_px(cursor_x, cursor_y, zoom, pan)

    for dy in (-120.0, -120.0, -100.0, -120.0, -80.0, -120.0, 120.0, 100.0, 120.0, 90.0):
        zoom, pan = _js_qgis_wheel_zoom(zoom, pan, rect_left, rect_top, rect_w, rect_h, cursor_x, cursor_y, dy)
        anchor_now = to_raster_px(cursor_x, cursor_y, zoom, pan)
        err_px = math.hypot(anchor_now[0] - anchor_before[0], anchor_now[1] - anchor_before[1])
        assert err_px < 0.25, f"Cursor pixel drifted by {err_px:.4f} raster px at zoom={zoom}"

    # Marquee box zoom around defect region [3200..4000, 1800..2400] centers (3600, 2100) at viewport center
    z_box, pan_box = _js_qgis_box_zoom(rect_w, rect_h, disp_w, disp_h, raster_w, raster_h, 3200.0, 1800.0, 4000.0, 2400.0)
    assert z_box > 15.0
    viewport_center_raster = to_raster_px(rect_left + rect_w * 0.5, rect_top + rect_h * 0.5, z_box, pan_box)
    assert math.hypot(viewport_center_raster[0] - 3600.0, viewport_center_raster[1] - 2100.0) < 0.5
