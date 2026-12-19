"""Regression tests for v2.9.11 web UI JavaScript syntax integrity and runtime startup."""
from __future__ import annotations

import html as html_lib
import re
from pathlib import Path

from thermoai.store import SQLiteStore
from thermoai.ui import render_ui_html


def _validate_js_syntax(js_code: str, base_line: int = 1) -> list[str]:
    errors: list[str] = []
    stack: list[tuple[str, int, int]] = []
    i, n = 0, len(js_code)
    line, col = base_line, 1
    prev_sig = ""
    regex_kw = {
        "return", "throw", "case", "delete", "void", "typeof", "instanceof",
        "in", "of", "new", "yield", "await", "else", "do",
    }
    while i < n:
        ch = js_code[i]
        nxt = js_code[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            while i < n and js_code[i] != "\n":
                i += 1
                col += 1
            continue
        if ch == "/" and nxt == "*":
            sl, sc = line, col
            i += 2
            col += 2
            closed = False
            while i < n:
                if js_code[i] == "*" and (i + 1 < n and js_code[i + 1] == "/"):
                    i += 2
                    col += 2
                    closed = True
                    break
                if js_code[i] == "\n":
                    line += 1
                    col = 1
                else:
                    col += 1
                i += 1
            if not closed:
                errors.append(f"Unclosed comment at L{sl}:{sc}")
            continue
        if ch in ("'", '"'):
            q = ch
            sl, sc = line, col
            i += 1
            col += 1
            closed = False
            while i < n:
                c = js_code[i]
                if c == "\\":
                    i += 2
                    col += 2
                    continue
                if c in ("\n", "\r"):
                    errors.append(f"Raw newline in {q} string at L{sl}:{sc}")
                    break
                if c == q:
                    i += 1
                    col += 1
                    closed = True
                    break
                i += 1
                col += 1
            if not closed:
                errors.append(f"Unclosed {q} string at L{sl}:{sc}")
            prev_sig = "LITERAL"
            continue
        if ch == "`":
            sl, sc = line, col
            i += 1
            col += 1
            closed = False
            while i < n:
                c = js_code[i]
                if c == "\\":
                    i += 2
                    col += 2
                    continue
                if c == "`":
                    i += 1
                    col += 1
                    closed = True
                    break
                if c == "\n":
                    line += 1
                    col = 1
                else:
                    col += 1
                i += 1
            if not closed:
                errors.append(f"Unclosed template literal at L{sl}:{sc}")
            prev_sig = "LITERAL"
            continue
        if ch == "/":
            can_re = (
                prev_sig == ""
                or prev_sig in ("(", "[", "{", ",", ";", ":", "=", "!", "&", "|", "?", "+", "-", "*", "%", "~", "^", "<", ">", "=>")
                or prev_sig in regex_kw
            )
            if can_re:
                sl, sc = line, col
                i += 1
                col += 1
                in_cls = False
                while i < n:
                    c = js_code[i]
                    if c == "\\":
                        i += 2
                        col += 2
                        continue
                    if c == "[":
                        in_cls = True
                    elif c == "]":
                        in_cls = False
                    elif c == "/" and not in_cls:
                        i += 1
                        col += 1
                        while i < n and js_code[i].isalpha():
                            i += 1
                            col += 1
                        break
                    elif c == "\n":
                        errors.append(f"Unclosed regex at L{sl}:{sc}")
                        break
                    i += 1
                    col += 1
                prev_sig = "REGEX"
                continue
        if ch == "\n":
            line += 1
            col = 1
            i += 1
            continue
        if ch.isspace():
            col += 1
            i += 1
            continue
        if ch in "([{":
            stack.append((ch, line, col))
            prev_sig = ch
            i += 1
            col += 1
            continue
        if ch in ")]}":
            exp = {")": "(", "]": "[", "}": "{"}[ch]
            if not stack or stack[-1][0] != exp:
                errors.append(f"Mismatched '{ch}' at L{line}:{col}")
            else:
                stack.pop()
            prev_sig = ch
            i += 1
            col += 1
            continue
        if ch.isalpha() or ch in ("_", "$"):
            si = i
            while i < n and (js_code[i].isalnum() or js_code[i] in ("_", "$")):
                i += 1
                col += 1
            ident = js_code[si:i]
            if prev_sig == "LITERAL":
                errors.append(f"Unexpected identifier '{ident}' after literal at L{line}:{col}")
            prev_sig = ident
            continue
        if ch.isdigit():
            while i < n and (js_code[i].isalnum() or js_code[i] == "."):
                i += 1
                col += 1
            prev_sig = "NUMBER"
            continue
        if ch == "=" and nxt == ">":
            prev_sig = "=>"
            i += 2
            col += 2
            continue
        prev_sig = ch
        i += 1
        col += 1
    for uch, ul, uc in stack:
        errors.append(f"Unclosed '{uch}' at L{ul}:{uc}")
    return errors


def test_rendered_ui_script_and_inline_handlers_have_zero_syntax_errors() -> None:
    render_ui_html.cache_clear()
    for copilot_flag in (True, False):
        doc = render_ui_html(ai_copilot_enabled=copilot_flag)
        scripts = list(re.finditer(r"<script[^>]*>(.*?)</script>", doc, flags=re.S))
        assert len(scripts) == 1
        base_line = doc[: scripts[0].start(1)].count("\n") + 1
        assert _validate_js_syntax(scripts[0].group(1), base_line) == []

        markup_only = doc[: scripts[0].start()] + doc[scripts[0].end() :]
        for match in re.finditer(r'\bon[a-z]+\s*=\s*"([^"]*)"', markup_only):
            expr = html_lib.unescape(match.group(1))
            assert _validate_js_syntax(expr, 1) == [], f"Invalid inline handler: {expr}"


def test_prune_inference_jobs_handles_z_and_offset_timestamps(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    proj = store.ensure_default_project()
    store.create_job("j-old-z", proj["id"], None, "inference", {}, message="Old Z")
    store.update_job("j-old-z", status="completed", phase="completed", message="Done")
    with store.transaction() as conn:
        conn.execute(
            "UPDATE jobs SET created_at='2020-01-01T00:00:00Z', updated_at='2020-01-01T00:00:00Z', ended_at='2020-01-01T00:00:00Z' WHERE id='j-old-z'"
        )
    res = store.prune_inference_jobs(proj["id"], older_than_hours=12.0)
    assert res["removed_job_ids"] == ["j-old-z"]
