from __future__ import annotations

import json
from types import SimpleNamespace

from thermoai.training import read_run_metrics
from thermoai.training_live_metrics import write_live_batch_metrics


class _Tensor:
    def __init__(self, values):
        self.values = values

    def detach(self):
        return self

    def cpu(self):
        return self

    def tolist(self):
        return self.values


def test_live_batch_metrics_are_published_and_read_with_epoch_metrics(tmp_path):
    trainer = SimpleNamespace(
        save_dir=tmp_path,
        epoch=2,
        epochs=40,
        batch_i=4,
        nb=10,
        loss_names=["box_loss", "cls_loss", "dfl_loss"],
        tloss=_Tensor([0.31, 0.22, 0.17]),
        lr={"pg0": 0.0005, "pg1": 0.0005},
    )

    written = write_live_batch_metrics(trainer)
    assert written["epoch"] == 3
    assert written["batch"] == 5
    assert written["batches"] == 10
    assert written["progress_percent"] == 50.0
    assert written["losses"] == {"box_loss": 0.31, "cls_loss": 0.22, "dfl_loss": 0.17}
    assert written["learning_rates"] == {"pg0": 0.0005, "pg1": 0.0005}

    metrics = read_run_metrics(tmp_path)
    assert metrics["metrics_available"] is True
    assert metrics["rows"] == []
    assert metrics["live_batch"]["epoch"] == 3
    assert metrics["live_batch"]["losses"]["box_loss"] == 0.31


def test_live_metrics_file_rejects_nan_and_ignores_malformed_values(tmp_path):
    (tmp_path / "live_metrics.json").write_text(json.dumps({
        "epoch": 1, "epochs": 5, "batch": 1, "batches": 4,
        "progress_percent": 25, "losses": {"box": 0.1, "bad": "not-a-number"},
        "learning_rates": {"pg0": 0.0001}, "updated_utc": "2026-12-12T12:00:00+00:00",
    }), encoding="utf-8")
    metrics = read_run_metrics(tmp_path)
    assert metrics["live_batch"]["losses"] == {"box": 0.1}
    assert metrics["live_batch"]["learning_rates"] == {"pg0": 0.0001}


class _FakeValMetrics:
    def __init__(self):
        self.ap_class_index = [0, 2]
        self.names = {0: "hotspot", 1: "diode", 2: "noisy_class"}
        self.nt_per_image = [10, 0, 4]
        self.nt_per_class = [25, 0, 8]
        self._per_pos = {
            0: (0.90, 0.88, 0.92, 0.72),
            1: (0.20, 0.12, 0.16, 0.08),
        }

    def class_result(self, pos: int):
        return self._per_pos[pos]


def test_classwise_metrics_written_logged_and_filtered_by_classes(tmp_path):
    from fastapi.testclient import TestClient
    from thermoai.api import create_app
    from thermoai.training_live_metrics import format_classwise_log, write_classwise_metrics

    runs_dir = tmp_path / "runs"
    run_dir = runs_dir / "run_001"
    run_dir.mkdir(parents=True)
    (run_dir / "results.csv").write_text("epoch,metrics/mAP50(B),metrics/mAP50-95(B)\n1,0.54,0.40\n", encoding="utf-8")

    trainer = SimpleNamespace(
        save_dir=run_dir,
        epoch=0,
        validator=SimpleNamespace(metrics=_FakeValMetrics()),
    )
    payload = write_classwise_metrics(trainer)
    assert payload is not None
    assert payload["epoch"] == 1
    assert len(payload["classes"]) == 3
    assert payload["classes"][1]["class_name"] == "diode"
    assert payload["classes"][1]["instances"] == 0
    assert payload["classes"][1]["map50"] is None
    assert payload["summary_active"]["class_count"] == 2
    assert round(payload["summary_active"]["map50"], 4) == 0.54

    log_text = format_classwise_log(payload)
    assert "hotspot" in log_text
    assert "noisy_class" in log_text
    assert "Active-classes mean" in log_text

    filtered = read_run_metrics(run_dir, classes=["hotspot"])
    assert filtered["classwise"]["summary_selected"]["class_count"] == 1
    assert filtered["classwise"]["summary_selected"]["map50"] == 0.92
    assert filtered["classwise"]["summary_selected"]["map50_95"] == 0.72

    app = create_app(tmp_path / "app.sqlite")
    app.state.settings.update({"TRAINING": {"RunsDir": str(runs_dir)}})
    resp = TestClient(app).get("/api/v1/train/metrics", params={"run_name": "run_001", "classes": "hotspot"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["classwise"]["summary_selected"]["map50"] == 0.92
    assert body["classwise"]["summary_selected"]["map50_95"] == 0.72
