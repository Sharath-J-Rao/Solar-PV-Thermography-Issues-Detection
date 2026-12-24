"""Static browser UI loader for HelioRise."""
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
        start, marker, rest = html.partition('<script id="solarpv-runtime-config">')
        _, end, tail = rest.partition("</script>")
        if not marker or not end:
            raise RuntimeError("HelioRise runtime configuration tag is missing or incomplete")
        config = f'window.__SOLARPV_CONFIG__ = {{"aiCopilotEnabled": {flag}, "appVersion": "{__version__}"}};'
        return "".join((start, marker, config, end, tail))
    except OSError as exc:
        raise RuntimeError(f"HelioRise web UI asset is missing or unreadable: {asset}") from exc
