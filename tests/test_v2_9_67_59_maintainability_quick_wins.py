"""Regression guards for v2.9.67.59 (cp0025) quick-win maintainability fixes."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import torch

from thermoai.folder_supervision import FolderMaskedE2ELoss


def test_branch_telemetry_sampling_and_docs_index() -> None:
    class _Stub:
        def __init__(self, vals):
            self._vals = torch.tensor(vals, dtype=torch.float32)
        def loss(self, preds, batch):
            return self._vals.sum(), self._vals.clone()

    base = SimpleNamespace(model=[SimpleNamespace(nc=41)])
    e2e = object.__new__(FolderMaskedE2ELoss)
    e2e.one2many = _Stub([1.0, 2.0, 0.1, 0.01])
    e2e.one2one = _Stub([0.5, 1.0, 0.05, 0.01])
    e2e.o2m = 0.8
    e2e.o2o = 0.2
    e2e._base_model_ref = lambda: base
    e2e._o2m_nonfinite_count = 0
    e2e._o2o_nonfinite_count = 0
    e2e._telemetry_call_count = 0
    e2e._telemetry_sample_interval = 25

    e2e({"one2many": None, "one2one": None}, {})
    assert base._last_branch_loss_telemetry["sampled_call"] == 1

    root = Path(__file__).resolve().parents[1]
    assert (root / "docs" / "CANONICAL_DOCS_INDEX.md").is_file()
    assert "resolved_run_config.json" in (root / "thermoai/training_job_runner.py").read_text(encoding="utf-8")
