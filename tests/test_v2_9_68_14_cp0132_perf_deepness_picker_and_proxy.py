"""Regression guards for v2.9.68.14 (cp0132) — SQLite Pooling, Scheduler Poll Dedup, WEB-02 Picker, QGIS Deepness & AUD-09."""
from __future__ import annotations

import json
import re
import threading
import time
from contextlib import closing
from pathlib import Path

from thermoai.config import load_class_map
from thermoai.routes.onnx_export import build_qgis_deepness_metadata_props
from thermoai.schemas import ExportONNXRequest
from thermoai.store import SQLiteStore
from thermoai.training_models import TrainRequest
from thermoai.training_scheduler import TrainingSchedulerService


def test_sqlite_thread_local_pooling_pragmas_and_drain(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    with closing(store.connect()) as c1:
        raw1 = c1._conn
        assert int(c1.execute("PRAGMA cache_size").fetchone()[0]) == -65536
        assert int(c1.execute("PRAGMA mmap_size").fetchone()[0]) >= 0
    with closing(store.connect()) as c2:
        assert c2._conn is raw1, "Same thread must reuse pooled SQLite connection"

    store.close_pooled_connections()
    with closing(store.connect()) as c3:
        assert c3._conn is not raw1, "Draining pool must allocate a fresh connection"
    store.close_pooled_connections()


def test_scheduler_deduplicates_live_metrics_polling(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "jobs.sqlite3")
    pid = store.ensure_default_project()["id"]
    ds_dir = tmp_path / "ds"
    ds_dir.mkdir()
    run_dir = tmp_path / "run_01"
    run_dir.mkdir()
    (run_dir / "live_metrics.json").write_text(json.dumps({"epoch": 1, "batch": 1}), encoding="utf-8")

    live_calls = [0]
    def _live_metrics() -> dict:
        live_calls[0] += 1
        return {"job_id": "j1", "current_epoch": 1, "rows": [{"epoch": 1, "map50": 0.5, "map50_95": 0.3}]}

    def _start(req: TrainRequest) -> dict:
        rid = store.create_run(pid, "training", {})
        store.create_job("j1", pid, rid, "training", req.model_dump())
        store.update_job("j1", status="running", phase="training", progress={"run_dir": str(run_dir)})
        def _finish():
            time.sleep(0.22)
            store.update_job("j1", status="completed", phase="completed", result={"run_dir": str(run_dir)})
        threading.Thread(target=_finish, daemon=True).start()
        return {"job_id": "j1", "run_name": "run_01"}

    svc = TrainingSchedulerService(
        app_home=app_home,
        store=store,
        settings=None,
        start_training_fn=_start,
        cancel_job_fn=lambda _: {"status": "cancelled"},
        get_live_metrics_fn=_live_metrics,
        use_default_ai_advisor=False,
        poll_interval_seconds=0.05,
    )
    svc.copilot_supervisor.min_poll_interval_seconds = 60.0
    try:
        svc.start({"dataset_parent": str(ds_dir), "items": [{"label": "R1", "epochs": 2}]})
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and svc.get_status()["active"]["status"] == "running":
            time.sleep(0.03)
    finally:
        svc.shutdown()
        store.close_pooled_connections()

    # With unchanged live_metrics.json mtime and 60s poll throttle, live_metrics is fetched only once!
    assert live_calls[0] <= 2, f"Expected deduplicated polling (<=2 calls), saw {live_calls[0]}"


def test_qgis_deepness_metadata_props_and_request_schema() -> None:
    req = ExportONNXRequest(
        weights_path="/models/best.pt",
        output_dir="/exports",
        dynamic=True,
        qgis_deepness=True,
        deepness_resolution_cm=2.5,
        deepness_tile_size=1024,
        deepness_tile_overlap=25,
        deepness_det_conf=0.30,
        deepness_det_iou_thresh=0.40,
    )
    assert req.qgis_deepness is True
    props = build_qgis_deepness_metadata_props(
        load_class_map(),
        input_size_hw=(1024, 1024),
        resolution_cm=req.deepness_resolution_cm,
        tile_size=req.deepness_tile_size,
        tile_overlap=req.deepness_tile_overlap,
        det_conf=req.deepness_det_conf,
        det_iou_thresh=req.deepness_det_iou_thresh,
    )
    assert props["model_type"] == "Detector"
    assert props["det_type"] == "YOLO_Ultralytics_obb"
    assert props["tiles_size"] == "1024"
    assert props["tiles_overlap"] == "25"
    assert props["batch_size"] == "1"
    assert props["nms"] == "none"
    names = json.loads(props["class_names"])
    assert len(names) == 41


def test_web02_picker_wiring_zero_missing_css_and_aud09_docker_uvicorn() -> None:
    repo = Path(__file__).resolve().parents[1]
    html = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "/api/v1/workspace/browse" in html
    assert "WORKSPACE_BROWSE_CACHE" in html
    style_start = html.index("<style")
    css_pat = re.compile(r"\.((?:\\[0-9a-fA-F]{1,6}\s?|\\.|[A-Za-z0-9_-])+)")
    unesc_pat = re.compile(r"\\(.)")
    defined = {unesc_pat.sub(r"\1", m.group(1)) for m in css_pat.finditer(html[style_start:])}
    js_text = html[html.index("// src/lib/api.ts") : style_start]
    cls_pat = re.compile(r"className\s*:\s*['\"]([^'\"]+)['\"]")
    missing = {tok for cm in cls_pat.finditer(js_text) for tok in cm.group(1).split() if tok not in defined}
    assert sorted(missing) == []

    dc = (repo / "docker-compose.yml").read_text(encoding="utf-8")
    assert "stop_grace_period: ${SOLARPV_STOP_GRACE_PERIOD:-120s}" in dc
    dc_https = (repo / "docker-compose.https.yml").read_text(encoding="utf-8")
    assert "172.29.83.0/24" in dc_https
    ra = (repo / "run_api.py").read_text(encoding="utf-8")
    assert "limit_concurrency=limit_concurrency" in ra
    assert "timeout_keep_alive=timeout_keep_alive" in ra
