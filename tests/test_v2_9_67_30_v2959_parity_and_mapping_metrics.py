"""Regression guards for v2.9.67.65: additive v2.9.59 UI parity, Review map coordinates/issues/undo/missed/VLM patterns, and Training/Metrics full wiring."""
from __future__ import annotations

from pathlib import Path


def test_v2959_additive_ui_parity_mapping_and_metrics_wiring() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    js = html[html.index("// src/lib/api.ts"):html.index("</script>", html.index("// src/main.tsx"))]

    # 1. Review Mapping restored controls & coordinate wiring (without removing anything!)
    assert 'usePersistedState("rev.showIssues", true)' in js
    assert 'showIssues ? "Issues: On" : "Issues: Off"' in js
    assert "(showIssues ? filteredDetections : []).map(" in js
    assert "/tiles/${encodeURIComponent(reviewXyz.tileInfo.asset_id)}/coordinates" in js
    assert "/reviewed-missed-issues" in js
    assert "/api/v1/detections/${encodeURIComponent(selectedBox.id)}/undo" in js
    assert "/vlm-patterns" in js
    assert "Compare Issue Patterns with VLM" in js

    # 2. Training & Metrics full wiring (LIVE badges, Metrics -> button, Pause/Resume phase sync, Epoch CSV, Copy Link, Clear All, Compare Runs)
    assert "Standard Metrics · LIVE" in js
    assert "Sequential Metrics · LIVE" in js
    assert "onOpenMetrics" in js and 'children: ["Metrics →"]' in js
    assert 'const pausedNow = ["paused", "pause_requested"].includes(phaseLow);' in js
    assert 'jobControl(isPausedState ? "resume" : "pause")' in js
    assert "Epoch CSV" in js
    assert "Copy Link" in js
    assert "Clear All" in js and "clear_all: true" in js
    assert "/api/v1/train/ai/experiments/compare" in js
    assert "Compare Selected Runs" in js

    # 3. AI/VLM conversation persistence, Make Dataset -> Train handoff, Hosted Files, and Annotate/Inspector key isolation
    assert "/api/v1/vlm/conversation/" in js and "/clear" in js
    assert "/api/v1/train/ai/conversation/" in js
    assert "Copy install command" in js
    assert "Use in Train" in js
    assert "/api/v1/hosted/files" in js
    assert 'usePersistedState("ann.showBoxes", true)' in js
    assert 'usePersistedState("insp.showBoxes", true)' in js
