"""Regression guards for v2.9.68.10 (cp0113) — Recent-Change UI CSS Parity, Wiring & Framework Inventory Audit."""
from __future__ import annotations

import re
from pathlib import Path


def test_hr113_recent_ui_components_have_zero_missing_inline_css_utilities() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    css = html[html.index("<style>"):]

    required_classes = (
        "bg-black/40",
        "bg-black/50",
        "bg-black/60",
        "bg-black/70",
        "bg-rose-500/10",
        "bg-rose-500/15",
        "border-rose-500/40",
        "border-rose-500/45",
        "text-rose-200",
        "text-rose-300",
        "max-h-72",
        "max-h-80",
        "select-all",
        "line-clamp-2",
        "mt-4",
        "top-4",
        "lg:col-span-4",
        "lg:col-span-8",
        "hover:border-[var(--border-default)]",
    )
    for cls in required_classes:
        esc = re.sub(r"([:/.\[\]%\(\)])", r"\\\1", cls)
        assert f".{esc}" in css, f"Inline CSS missing utility selector for {cls!r}"

    # Verify Run Console still exposes 1-click Full Log download & TestRunnerWindow exposes Escape-close + Refresh
    assert 'title: "Download full training log file from server"' in html
    assert 'title: "Refresh Test Runner status"' in html
    assert 'ev.key === "Escape" && !isRunning' in html


def test_hr113_framework_inventory_contract() -> None:
    """Confirm exact AI/data framework footprint: Pydantic + optional Unsloth only (no LangChain, LlamaIndex, PydanticAI)."""
    root = Path(__file__).resolve().parents[1]
    pyp = (root / "pyproject.toml").read_text(encoding="utf-8").casefold()
    assert "pydantic" in pyp
    assert "langchain" not in pyp
    assert "llama-index" not in pyp and "llama_index" not in pyp
    assert "pydantic-ai" not in pyp and "pydantic_ai" not in pyp
    assert "unsloth" in (root / "thermoai/vlm_trainer.py").read_text(encoding="utf-8").casefold()
