"""Regression guards for v2.9.68.9 (cp0104) — Whole-Codebase Zero-NameError (F821) Audit & MGI Hole Preservation:
1. HR-104-WHOLE-REPO-ZERO-UNDEFINED-NAMES:
   - Runs a full lexical AST undefined-name (F821) check across EVERY non-test Python module in the repository
     (thermoai/**/*.py + root entrypoints) and asserts 0 undefined names, locking down:
     * thermoai/api.py: TrainingSchedulerService uses `get_training_snapshot` (not undefined `_current_training_snapshot`)
     * thermoai/job_lifecycle.py: `import logging` present
     * thermoai/missed_geojson_import.py: `import os` present
     * thermoai/routes/qgis_plugin.py: `import logging` present
2. HR-104-MGI-PRESERVES-HOLES-AND-OS-WALK:
   - Confirms `missed_geojson_import.py` preserves polygon interior rings (`part.interiors` -> `Polygon(px_ring, px_holes)`),
     and confirms `os` is bound in module globals for `os.walk` raw-frame discovery.
"""
from __future__ import annotations

import ast
import builtins
from pathlib import Path

import thermoai.job_lifecycle as jl_mod
import thermoai.missed_geojson_import as mgi_mod


_BUILTINS = set(dir(builtins)) | {
    "__name__", "__file__", "__doc__", "__package__", "__spec__", "__annotations__"
}


def _scan_undefined_names(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    issues: list[tuple[int, str]] = []

    def targets(node: ast.AST) -> set[str]:
        out: set[str] = set()
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, (ast.Tuple, ast.List)):
            for e in node.elts:
                out.update(targets(e))
        elif isinstance(node, ast.Starred):
            out.update(targets(node.value))
        return out

    def direct_bound(stmts: list[ast.stmt]) -> set[str]:
        bound: set[str] = set()

        def walk_walrus(expr: ast.AST | None) -> None:
            if expr is None:
                return
            if isinstance(expr, ast.NamedExpr):
                bound.add(expr.target.id)
            for ch in ast.iter_child_nodes(expr):
                if not isinstance(
                    ch,
                    (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda,
                     ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp),
                ):
                    walk_walrus(ch)

        def walk_block(body: list[ast.stmt]) -> None:
            for s in body:
                if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    bound.add(s.name)
                elif isinstance(s, ast.Import):
                    for a in s.names:
                        bound.add(a.asname or a.name.split(".")[0])
                elif isinstance(s, ast.ImportFrom):
                    for a in s.names:
                        if a.name != "*":
                            bound.add(a.asname or a.name)
                elif isinstance(s, ast.Assign):
                    for t in s.targets:
                        bound.update(targets(t))
                    walk_walrus(s.value)
                elif isinstance(s, ast.AnnAssign):
                    bound.update(targets(s.target))
                    walk_walrus(s.value)
                elif isinstance(s, ast.AugAssign):
                    bound.update(targets(s.target))
                    walk_walrus(s.value)
                elif isinstance(s, (ast.For, ast.AsyncFor)):
                    bound.update(targets(s.target))
                    walk_walrus(s.iter)
                    walk_block(s.body)
                    walk_block(s.orelse)
                elif isinstance(s, (ast.With, ast.AsyncWith)):
                    for item in s.items:
                        walk_walrus(item.context_expr)
                        if item.optional_vars is not None:
                            bound.update(targets(item.optional_vars))
                    walk_block(s.body)
                elif isinstance(s, ast.If):
                    walk_walrus(s.test)
                    walk_block(s.body)
                    walk_block(s.orelse)
                elif isinstance(s, ast.While):
                    walk_walrus(s.test)
                    walk_block(s.body)
                    walk_block(s.orelse)
                elif isinstance(s, ast.Try):
                    walk_block(s.body)
                    walk_block(s.orelse)
                    walk_block(s.finalbody)
                    for h in s.handlers:
                        if h.name:
                            bound.add(h.name)
                        walk_block(h.body)
                else:
                    walk_walrus(s)

        walk_block(stmts)
        return bound

    def check_fn(node: ast.FunctionDef | ast.AsyncFunctionDef, enclosing: set[str]) -> None:
        local = set(enclosing)
        for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            local.add(a.arg)
        if node.args.vararg:
            local.add(node.args.vararg.arg)
        if node.args.kwarg:
            local.add(node.args.kwarg.arg)
        local.update(direct_bound(node.body))

        def visit(n: ast.AST | None, scope: set[str]) -> None:
            if n is None:
                return
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                if n.id not in scope and n.id not in _BUILTINS:
                    issues.append((n.lineno, n.id))
            elif isinstance(n, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                cs = set(scope)
                for g in n.generators:
                    visit(g.iter, cs)
                    cs.update(targets(g.target))
                    for ic in g.ifs:
                        visit(ic, cs)
                if isinstance(n, ast.DictComp):
                    visit(n.key, cs)
                    visit(n.value, cs)
                else:
                    visit(n.elt, cs)
            elif isinstance(n, ast.Lambda):
                ls = set(scope)
                for a in n.args.posonlyargs + n.args.args + n.args.kwonlyargs:
                    ls.add(a.arg)
                if n.args.vararg:
                    ls.add(n.args.vararg.arg)
                if n.args.kwarg:
                    ls.add(n.args.kwarg.arg)
                visit(n.body, ls)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in n.decorator_list:
                    visit(dec, scope)
                for d in n.args.defaults:
                    visit(d, scope)
                for d in n.args.kw_defaults:
                    if d is not None:
                        visit(d, scope)
                check_fn(n, scope)
            elif isinstance(n, ast.ClassDef):
                for dec in n.decorator_list:
                    visit(dec, scope)
                for bs in n.bases:
                    visit(bs, scope)
                for kw in n.keywords:
                    visit(kw.value, scope)
                cs = set(scope) | direct_bound(n.body)
                for s in n.body:
                    visit(s, cs)
            elif isinstance(n, ast.AnnAssign):
                if n.value is not None:
                    visit(n.value, scope)
                if isinstance(n.target, (ast.Attribute, ast.Subscript)):
                    visit(n.target, scope)
            else:
                for ch in ast.iter_child_nodes(n):
                    visit(ch, scope)

        for s in node.body:
            visit(s, local)

    ms = direct_bound(tree.body)
    for s in tree.body:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
            check_fn(s, ms)
        elif isinstance(s, ast.ClassDef):
            cs = set(ms) | direct_bound(s.body)
            for m in s.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    check_fn(m, cs)
    return issues


def test_hr104_whole_codebase_has_zero_undefined_names_and_mgi_holes_preserved() -> None:
    root = Path(__file__).resolve().parents[1]
    all_undef: list[tuple[str, int, str]] = []
    for py_file in sorted(root.rglob("*.py")):
        rel = py_file.relative_to(root).as_posix()
        if rel.startswith("tests/"):
            continue
        for ln, name in _scan_undefined_names(py_file):
            all_undef.append((rel, ln, name))
    assert all_undef == [], f"Undefined names found in production code: {all_undef}"

    assert hasattr(jl_mod, "logging")
    assert hasattr(mgi_mod, "os")
    mgi_src = (root / "thermoai/missed_geojson_import.py").read_text(encoding="utf-8")
    assert "for interior in part.interiors:" in mgi_src
    assert "px_poly = Polygon(px_ring, px_holes)" in mgi_src

    api_src = (root / "thermoai/api.py").read_text(encoding="utf-8")
    assert "get_live_metrics_fn=get_training_snapshot" in api_src
    assert "_current_training_snapshot" not in api_src
