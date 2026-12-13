"""Static browser UI loader for SolarPV Thermography Detection App."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=2)
def render_ui_html(*, ai_copilot_enabled: bool = True) -> str:
    """Load the versioned frontend asset packaged beside this module."""
    asset = Path(__file__).with_name("web") / "index.html"
    try:
        html = asset.read_text(encoding="utf-8")
        if not ai_copilot_enabled:
            # Remove the navigation entry and reject restored '#ai' deep-links.
            html = html.replace('data-tab="ai" title="AI Co-Pilot and MCP connector"', 'data-tab="ai" title="AI Co-Pilot and MCP connector" hidden')
            html = html.replace(
                "const TABS = ['projects', 'annotate', 'dataset', 'training', 'ai', 'detection', 'inspector', 'settings'];",
                "const TABS = ['projects', 'annotate', 'dataset', 'training', 'detection', 'inspector', 'settings'];",
            )
            html = html.replace('<section id="tab-ai" class="ws page" role="tabpanel">', '<section id="tab-ai" class="ws page" role="tabpanel" hidden>')
            # Mark the AI settings section as feature-disabled without modifying saved values.
            html = html.replace("renderSettingsUI(); applyDerived();", "renderSettingsUI(); document.querySelectorAll('[data-section=\"AI_COPILOT\"]').forEach(el => el.hidden = true); applyDerived();")
        return html
    except OSError as exc:
        raise RuntimeError(f"SolarPV web UI asset is missing or unreadable: {asset}") from exc
