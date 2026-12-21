"""Regression guard for v2.9.67.57 (cp0023)."""
from __future__ import annotations

from pathlib import Path


def test_pass2_delta_t_hover_info_button() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "Pass-2 min ΔT info" in html
    assert "companion rasters or GeoJSON" in html
