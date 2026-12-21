"""Regression guard for v2.9.67.54 (cp0020)."""
from __future__ import annotations

from pathlib import Path


def test_reviewed_feedback_zoom_modal_wired() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "setZoomItem" in html
    assert "cursor-zoom-in" in html
    assert "Click to zoom crop" in html
    assert "setZoomScale" in html
