"""Regression guards for v2.9.67.53 (cp0019)."""
from __future__ import annotations

from pathlib import Path

from thermoai.inference import InferenceConfig
from thermoai.settings import FIELDS


def test_tile_batch_size_defaults_to_24() -> None:
    assert FIELDS["DETECTION"]["TileBatchSize"]["default"] == 24
    assert InferenceConfig().tile_batch_size == 24


def test_dtype_norm_and_512_strip_guards_present() -> None:
    root = Path(__file__).resolve().parents[1]
    fs_src = (root / "thermoai/folder_supervision.py").read_text(encoding="utf-8")
    exp_src = (root / "thermoai/export.py").read_text(encoding="utf-8")
    assert "_parameters" in fs_src and "_buffers" in fs_src
    assert "crop_size = 512" in exp_src
