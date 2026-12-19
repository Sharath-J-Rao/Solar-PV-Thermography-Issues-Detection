"""Static browser UI loader for SolarPV Thermography Detection App."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=2)
def render_ui_html(*, ai_copilot_enabled: bool = True) -> str:
    """Load the versioned frontend asset packaged beside this module."""
    from . import __version__
    from .bundle_paths import resolve_bundled_path

    asset = resolve_bundled_path("thermoai", "web", "index.html")
    if not asset.is_file():
        asset = Path(__file__).with_name("web") / "index.html"
    try:
        html = asset.read_text(encoding="utf-8")
        flag = "true" if ai_copilot_enabled else "false"
        html = html.replace(
            'window.__SOLARPV_CONFIG__ = {"aiCopilotEnabled": true, "appVersion": "2.9.67.2"};',
            f'window.__SOLARPV_CONFIG__ = {{"aiCopilotEnabled": {flag}, "appVersion": "{__version__}"}};',
        )
        return html
    except OSError as exc:
        raise RuntimeError(f"SolarPV web UI asset is missing or unreadable: {asset}") from exc
