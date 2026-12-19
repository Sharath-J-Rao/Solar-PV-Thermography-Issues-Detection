"""Regression tests for v2.9.8 sequential live metrics, focus classes, log download & detection fixes."""
from __future__ import annotations

import json
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from thermoai.api import create_app
from thermoai.config import canonical_class_entries
from thermoai.training import prepare_virtual_dataset, read_run_metrics
from thermoai.training_live_metrics import extract_classwise_metrics, write_live_batch_metrics
from thermoai.ui import render_ui_html


def test_ui_includes_focus_catalog_and_download_log_button() -> None:
    html = render_ui_html()
    assert "getFocusClassCatalog" in html
    assert "btnDownloadTrainingLog" in html
    assert "downloadTrainingLog()" in html
    assert "onTechnologyFilterChanged()" in html


def test_sequential_stage_metrics_aggregate_and_clamp_epoch(tmp_path: Path) -> None:
    run_dir = tmp_path / "Run_Seq_Test"
    s1 = run_dir / "stage_01_cls_2"
    s2 = run_dir / "stage_final_consolidation"
    s1.mkdir(parents=True)
    s2.mkdir(parents=True)
    (s1 / "results.csv").write_text("epoch,train/box_loss,metrics/mAP50(B)\n1,0.85,0.40\n2,0.75,0.52\n", encoding="utf-8")
    (s2 / "results.csv").write_text("epoch,train/box_loss,metrics/mAP50(B)\n1,0.70,0.58\n", encoding="utf-8")

    class _DummyTrainer:
        epoch = 15
        epochs = 15
        batch_i = 9
        nb = 10
        loss_names = ("box_loss", "cls_loss")
        tloss = [0.71, 1.12]
        lr = {"lr/pg0": 1e-4}
        save_dir = s2

    write_live_batch_metrics(_DummyTrainer(), run_dir=run_dir, stage_info={"index": 2, "total": 2, "label": "All-class consolidation"})
    metrics = read_run_metrics(run_dir)
    assert metrics["epochs_recorded"] == 3
    assert [r["epoch"] for r in metrics["rows"]] == [1, 2, 3]
    assert metrics["live_batch"]["epoch"] == 15
    assert metrics["live_batch"]["stage"]["index"] == 2


def test_training_log_download_endpoint_serves_run_or_app_log(tmp_path: Path) -> None:
    app_home = tmp_path / "app_home"
    runs_dir = app_home / "runs" / "obb"
    run_dir = runs_dir / "Run_Log_Check"
    run_dir.mkdir(parents=True)
    (run_dir / "results.csv").write_text("epoch,metrics/mAP50(B)\n1,0.5\n", encoding="utf-8")
    logs_dir = app_home / "logs"
    logs_dir.mkdir(parents=True)
    active_log = logs_dir / "training_Run_Log_Check_20261216_120000_000001.log"
    active_log.write_text("Stage 1/2: diode_failure\nEpoch 1 completed\n", encoding="utf-8")
    (run_dir / "run_metadata.json").write_text(json.dumps({"log_file": active_log.name}), encoding="utf-8")

    app = create_app(app_home / "app.sqlite3")
    app.state.settings.update({"TRAINING": {"RunsDir": str(runs_dir)}})
    client = TestClient(app)
    resp = client.get("/api/v1/train/log", params={"run_name": "Run_Log_Check"})
    assert resp.status_code == 200
    assert "diode_failure" in resp.text
    assert 'filename="Run_Log_Check_training.log"' in resp.headers.get("content-disposition", "")
