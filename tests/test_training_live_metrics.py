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
