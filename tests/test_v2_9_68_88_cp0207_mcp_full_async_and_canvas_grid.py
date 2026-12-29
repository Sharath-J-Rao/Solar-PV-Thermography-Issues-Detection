"""Regression guards for cp0207: 100% async non-blocking MCP tools (99/99), ReviewPage Ctrl+A/performUndo/multi-delete & 32x32 flat spatial grid."""
from __future__ import annotations

import ast
from pathlib import Path


def test_bug207_02_all_99_mcp_tools_are_async_and_offload_to_thread() -> None:
    repo = Path(__file__).resolve().parents[1]
    mcp_src = (repo / "thermoai/mcp_server.py").read_text(encoding="utf-8")
    tree = ast.parse(mcp_src, filename="thermoai/mcp_server.py")

    sync_tools: list[str] = []
    async_tools: list[str] = []
    direct_blocking: list[str] = []

    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "create_mcp_server":
            for ch in node.body:
                if isinstance(ch, ast.FunctionDef) and ch.name.startswith("solarpv_"):
                    sync_tools.append(ch.name)
                elif isinstance(ch, ast.AsyncFunctionDef) and ch.name.startswith("solarpv_"):
                    async_tools.append(ch.name)
                    def _scan(n: ast.AST) -> None:
                        # Skip lambdas passed to asyncio.to_thread or run_with_mcp_keepalive
                        if isinstance(n, ast.Lambda):
                            return
                        if isinstance(n, ast.Call):
                            if isinstance(n.func, ast.Name) and n.func.id == "run_with_mcp_keepalive":
                                return
                            if isinstance(n.func, ast.Attribute) and n.func.attr == "to_thread":
                                return
                            if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "service":
                                direct_blocking.append(f"{ch.name}:{n.lineno}:service.{n.func.attr}")
                                return
                            if isinstance(n.func, ast.Name) and n.func.id == "_require_full_connector_mode":
                                direct_blocking.append(f"{ch.name}:{n.lineno}:_require_full_connector_mode")
                                return
                        for sub in ast.iter_child_nodes(n):
                            _scan(sub)
                    for stmt in ch.body:
                        _scan(stmt)

    assert sync_tools == [], f"Synchronous blocking MCP tools remain: {sync_tools}"
    assert len(async_tools) >= 99, f"Expected >= 99 async MCP tools, found {len(async_tools)}"
    assert direct_blocking == [], f"Direct blocking calls in async MCP tools: {direct_blocking}"


def test_bug207_01_and_rev33_canvas_01a_review_shortcuts_and_spatial_grid() -> None:
    repo = Path(__file__).resolve().parents[1]
    html = (repo / "thermoai/web/index.html").read_text(encoding="utf-8")
    rev_start = html.index("function ReviewPage(")
    rev_section = html[rev_start : rev_start + 90000]

    # BUG-207-01: No dead/undefined `undo()` call inside ReviewPage; shared deleteSelectedBoxes() + working Ctrl+A before early return
    assert "				undo();" not in rev_section
    assert "function deleteSelectedBoxes()" in rev_section
    assert 'onClick: () => { deleteSelectedBoxes(); }' in rev_section
    p_ctrl_a = rev_section.index('e.key.toLowerCase() === "a"')
    p_early_ret = rev_section.index('if (inInput || e.ctrlKey || e.metaKey || e.altKey || subTab !== "map") return;')
    assert p_ctrl_a < p_early_ret, "Ctrl+A handler must execute before the e.ctrlKey early-return guard"

    # REV33-CANVAS-01a: 32x32 flat spatial grid index used for both viewport culling and click hit-testing
    assert "const reviewSpatialGrid = import_react.useMemo(() => {" in rev_section
    assert "const cells = new Array(cols * rows);" in rev_section
    assert "if (reviewSpatialGrid) {" in rev_section
