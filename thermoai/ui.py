"""Static browser UI loader for SolarPV Thermography Detection App."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def render_ui_html() -> str:
    """Load the versioned frontend asset packaged beside this module."""
    asset = Path(__file__).with_name("web") / "index.html"
    try:
        return asset.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(f"SolarPV web UI asset is missing or unreadable: {asset}") from exc
