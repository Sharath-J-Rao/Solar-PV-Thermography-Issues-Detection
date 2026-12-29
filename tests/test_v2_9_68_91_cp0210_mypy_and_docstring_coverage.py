"""REM-01b regression guards: [tool.mypy] >= 85% module coverage (0 blanket type:ignore, 0 implicit optionals) & >= 90% public docstrings (cp0210)."""
from __future__ import annotations

import ast
import re
from pathlib import Path


def test_rem01b_mypy_coverage_above_85_percent_and_strict_annotation_hygiene() -> None:
    repo = Path(__file__).resolve().parents[1]
    pyproj = (repo / "pyproject.toml").read_text(encoding="utf-8")
    mypy_sec = pyproj[pyproj.index("[tool.mypy]") :]
    configured = re.findall(r'"(thermoai/[^"]+\.py)"', mypy_sec)
    all_mods = sorted(p.relative_to(repo).as_posix() for p in (repo / "thermoai").rglob("*.py"))

    assert len(configured) == len(set(configured)), "Duplicate entries in [tool.mypy] files"
    coverage_ratio = len(configured) / max(1, len(all_mods))
    assert len(configured) >= 127 and coverage_ratio >= 0.85, (
        f"[tool.mypy] covers {len(configured)}/{len(all_mods)} ({coverage_ratio:.1%}), expected >= 85%"
    )

    blanket_ignores: list[str] = []
    implicit_optionals: list[str] = []
    for rel in configured:
        fp = repo / rel
        assert fp.is_file(), f"Missing [tool.mypy] target file: {rel}"
        src = fp.read_text(encoding="utf-8")
        for lineno, ln in enumerate(src.splitlines(), 1):
            if re.search(r"#\s*type:\s*ignore\s*(?:$|#)", ln):
                blanket_ignores.append(f"{rel}:{lineno}")
        tree = ast.parse(src, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                pos_args = list(node.args.posonlyargs) + list(node.args.args)
                pos_defs = [None] * (len(pos_args) - len(node.args.defaults)) + list(node.args.defaults)
                kw_pairs = list(zip(node.args.kwonlyargs, node.args.kw_defaults))
                for arg, dflt in list(zip(pos_args, pos_defs)) + kw_pairs:
                    if arg.annotation is not None and isinstance(dflt, ast.Constant) and dflt.value is None:
                        ann = ast.get_source_segment(src, arg.annotation) or ""
                        if not any(tok in ann for tok in ("None", "Any", "Optional", "object")):
                            implicit_optionals.append(f"{rel}:{node.lineno}:{node.name}({arg.arg}: {ann} = None)")

    assert blanket_ignores == [], f"Blanket # type: ignore comments found in [tool.mypy] files: {blanket_ignores}"
    assert implicit_optionals == [], f"Implicit optional defaults violating no_implicit_optional: {implicit_optionals}"


def test_rem01b_public_docstring_coverage_above_90_percent() -> None:
    repo = Path(__file__).resolve().parents[1]
    mod_total = 0
    mod_documented = 0
    pub_total = 0
    pub_documented = 0

    for fp in sorted((repo / "thermoai").rglob("*.py")):
        if fp.name == "__init__.py":
            continue
        rel = fp.relative_to(repo).as_posix()
        tree = ast.parse(fp.read_text(encoding="utf-8"), filename=rel)
        mod_total += 1
        if ast.get_docstring(tree):
            mod_documented += 1
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
                pub_total += 1
                if ast.get_docstring(node):
                    pub_documented += 1
            elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                pub_total += 1
                if ast.get_docstring(node):
                    pub_documented += 1
                for ch in node.body:
                    if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) and not ch.name.startswith("_"):
                        pub_total += 1
                        if ast.get_docstring(ch):
                            pub_documented += 1

    assert mod_documented == mod_total, f"Modules missing module docstrings: {mod_total - mod_documented}"
    ratio = pub_documented / max(1, pub_total)
    assert ratio >= 0.90, f"Public docstring coverage {pub_documented}/{pub_total} ({ratio:.1%}) < 90%"
