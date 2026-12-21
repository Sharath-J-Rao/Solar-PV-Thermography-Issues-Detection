"""Regression guards for v2.9.67.65: Live Epoch-1 batch/loss streaming, stale-port UI version guard, Windows cache=disk lock guard, replay-bank eviction protection, and 24GB Fast (<2.5h) preset."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import run_api
from thermoai import __version__
from thermoai.settings import FIELDS, PRESETS, coerce, defaults, training_overrides
from thermoai.training_live_metrics import write_live_batch_metrics


def test_fast_2h_preset_and_fresh_preset_clean_all_poisoned_fields() -> None:
    for preset_id in ("ir_gpu_fast_2h", "ir_gpu_fresh", "ir_gpu_finetune"):
        assert preset_id in PRESETS
        p = PRESETS[preset_id]
        for k, v in p.items():
            assert coerce(FIELDS["TRAINING"][k], v) == v
        assert p["Cache"] == "False"
        assert p["Cls"] == 0.5
        assert p["Box"] == 7.5
        assert p["AutoAugment"] == "None"
        assert p["Erasing"] == 0.0

    fast = PRESETS["ir_gpu_fast_2h"]
    assert fast["FineTune"] is False and fast["BaseModel"] == ""
    assert fast["Epochs"] == 60 and fast["Batch"] == 16 and fast["Warmup_Epochs"] == 3.0 and fast["AMP"] is True

    # Untouched Label_Smoothing=0.0 is omitted from overrides so Ultralytics emits no deprecation warning
    ov = training_overrides(defaults()["TRAINING"])
    assert "label_smoothing" not in ov


def test_write_live_batch_metrics_uses_batch_overrides_train_loader_len_and_label_loss_items(tmp_path: Path) -> None:
    fake_trainer = SimpleNamespace(
        epoch=0,
        epochs=60,
        tloss=[1.825, 2.410, 0.915, 0.312],
        train_loader=list(range(200)),
        lr={"lr/pg0": 0.00045},
        label_loss_items=lambda vals, prefix="train": {
            f"{prefix}/box_loss": vals[0],
            f"{prefix}/cls_loss": vals[1],
            f"{prefix}/dfl_loss": vals[2],
            f"{prefix}/angle_loss": vals[3],
        },
    )
    out = write_live_batch_metrics(fake_trainer, run_dir=tmp_path, batch_override=50)
    assert out is not None
    assert out["epoch"] == 1 and out["epochs"] == 60
    assert out["batch"] == 50 and out["batches"] == 200
    assert out["progress_percent"] == 25.0
    assert out["losses"]["train/box_loss"] == 1.825
    assert out["losses"]["train/angle_loss"] == 0.312
    saved = json.loads((tmp_path / "live_metrics.json").read_text(encoding="utf-8"))
    assert saved["progress_percent"] == 25.0


def test_probe_existing_instance_rejects_stale_app_version_and_accepts_matching_version() -> None:
    class _FakeResp:
        status = 200
        headers = {"Content-Type": "text/html; charset=utf-8"}
        def __init__(self, body: bytes): self._body = body
        def __enter__(self): return self
        def __exit__(self, *_a): return False
        def read(self, _n=-1): return self._body

    class _FakeOpener:
        def __init__(self, health_b: bytes, html_b: bytes):
            self._health = health_b
            self._html = html_b
        def open(self, req, timeout=0):
            return _FakeResp(self._health if req.full_url.endswith("/api/v1/health") else self._html)

    orig_builder = run_api.urllib.request.build_opener
    try:
        health_ok = b'{"status":"ok","profile":"solar_pv_qc_full_taxonomy_v2","class_count":41,"storage":"sqlite"}'
        stale_html = b'<html><script>window.__SOLARPV_CONFIG__ = {"aiCopilotEnabled": true, "appVersion": "2.9.67.30"};</script></html>'
        fresh_html = f'<html><script>window.__SOLARPV_CONFIG__ = {{"aiCopilotEnabled": true, "appVersion": "{__version__}"}};</script></html>'.encode("utf-8")

        run_api.urllib.request.build_opener = lambda *_a: _FakeOpener(health_ok, stale_html)
        assert run_api._probe_existing_instance(8765) is None

        run_api.urllib.request.build_opener = lambda *_a: _FakeOpener(health_ok, fresh_html)
        assert run_api._probe_existing_instance(8765) == "http://127.0.0.1:8765/"
    finally:
        run_api.urllib.request.build_opener = orig_builder
