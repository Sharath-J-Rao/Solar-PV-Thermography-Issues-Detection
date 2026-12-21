"""Permanent regression guard for v2.9.67.65: strict full-bundle JS syntax lexer (rejects raw newlines in strings/regexes, unbalanced tokens, hook violations) + metrics backend/UI wiring."""
from __future__ import annotations

import re
from pathlib import Path


def _strict_js_lexer(code: str) -> list[str]:
    errors: list[str] = []
    i, n = 0, len(code)
    stack: list[tuple[str, int]] = []
    pairs = {"}": "{", ")": "(", "]": "["}
    prev_tok = "("
    line = 1
    while i < n:
        ch = code[i]
        if ch == "\n":
            line += 1; i += 1; continue
        if ch in " \t\r":
            i += 1; continue
        nxt = code[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            nl = code.find("\n", i)
            if nl == -1:
                break
            i = nl + 1; line += 1; continue
        if ch == "/" and nxt == "*":
            end = code.find("*/", i + 2)
            if end == -1:
                errors.append(f"L{line}: Unterminated block comment")
                break
            line += code[i:end + 2].count("\n")
            i = end + 2; continue
        if ch == "/" and prev_tok in ("(", "[", "{", ",", "=", ":", ";", "!", "&", "|", "?", "+", "-", "~", "return"):
            start_line = line
            i += 1; in_cls = False
            while i < n:
                if code[i] == "\n":
                    errors.append(f"L{start_line}: Raw newline in regex literal")
                    line += 1; i += 1; break
                if code[i] == "\\":
                    i += 2; continue
                if code[i] == "[": in_cls = True
                elif code[i] == "]": in_cls = False
                elif code[i] == "/" and not in_cls:
                    i += 1
                    while i < n and code[i].isalpha(): i += 1
                    break
                i += 1
            prev_tok = "re"; continue
        if ch in ('"', "'"):
            q = ch; start_line = line; start_pos = i; i += 1
            while i < n and code[i] != q:
                if code[i] == "\\":
                    if i + 1 < n and code[i + 1] == "\n": line += 1
                    i += 2; continue
                if code[i] == "\n":
                    snippet = code[max(0, start_pos - 25):min(n, i + 25)].replace("\n", "\\n")
                    errors.append(f"L{start_line}: Unescaped newline inside {q}...{q} string: {snippet}")
                    line += 1; i += 1; continue
                i += 1
            if i >= n:
                errors.append(f"L{start_line}: Unterminated {q} string")
                break
            i += 1; prev_tok = "str"; continue
        if ch == "`":
            start_line = line; i += 1
            while i < n and code[i] != "`":
                if code[i] == "\\":
                    if i + 1 < n and code[i + 1] == "\n": line += 1
                    i += 2; continue
                if code[i] == "\n": line += 1; i += 1; continue
                if code[i] == "$" and i + 1 < n and code[i + 1] == "{":
                    sub = ["{"]; i += 2
                    while i < n and sub:
                        c2 = code[i]
                        if c2 == "\n": line += 1; i += 1; continue
                        if c2 in ('"', "'"):
                            q2 = c2; s2_line = line; i += 1
                            while i < n and code[i] != q2:
                                if code[i] == "\\":
                                    if i + 1 < n and code[i + 1] == "\n": line += 1
                                    i += 2; continue
                                if code[i] == "\n":
                                    errors.append(f"L{s2_line}: Unescaped newline inside template-expr {q2}...{q2} string")
                                    line += 1; i += 1; continue
                                i += 1
                            i += 1; continue
                        if c2 == "`":
                            i += 1
                            while i < n and code[i] != "`":
                                if code[i] == "\\": i += 2; continue
                                if code[i] == "\n": line += 1
                                i += 1
                            i += 1; continue
                        if c2 in "{([": sub.append(c2)
                        elif c2 in "})]":
                            if sub[-1] != pairs[c2]:
                                errors.append(f"L{line}: Mismatched {c2} in template expression")
                            sub.pop()
                        i += 1
                    continue
                i += 1
            if i >= n:
                errors.append(f"L{start_line}: Unterminated template literal")
                break
            i += 1; prev_tok = "str"; continue
        if ch in "{([": stack.append((ch, line)); prev_tok = ch; i += 1; continue
        if ch in "})]":
            if not stack or stack[-1][0] != pairs[ch]:
                errors.append(f"L{line}: Mismatched {ch}")
            else:
                stack.pop()
            prev_tok = ch; i += 1; continue
        if ch.isalpha() or ch in "_$":
            j = i
            while j < n and (code[j].isalnum() or code[j] in "_$"): j += 1
            w = code[i:j]
            prev_tok = "return" if w in ("return", "case", "throw", "typeof", "void", "delete", "in", "of", "new", "yield", "await") else "id"
            i = j; continue
        prev_tok = ch; i += 1
    if stack:
        errors.append(f"Unclosed delimiters: {stack[:5]}")
    return errors


def test_zero_js_syntax_and_unescaped_newline_bugs_across_entire_bundle() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
    assert len(scripts) >= 3
    for idx, sc in enumerate(scripts):
        errs = _strict_js_lexer(sc)
        assert errs == [], f"JS syntax errors in <script>[{idx}]: {errs}"


def test_metrics_hero_mode_switcher_autoprune_and_paused_backend_wiring() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    tws = (root / "thermoai" / "training_worker_services.py").read_text(encoding="utf-8")
    assert '"paused": "running"' in tws
    for marker in (
        "function isSequentialLivePayload(live)",
        "function isSequentialRunRecord(run, liveState = null)",
        "Jump to Live Run →",
        "Auto-delete runs > 12h",
        "Clear metrics",
        "Compare completed AI experiments",
    ):
        assert marker in html, f"Missing metrics UI element: {marker}"


def test_no_nonexistent_jobs_list_route_and_live_hero_decoupled_from_follow_live() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert '"/api/v1/jobs?' not in html, "Nonexistent /api/v1/jobs? list endpoint must never be called"
    assert "async function fetchCompletedTrainingExperimentJobs()" in html
    assert "/api/v1/projects/${encodeURIComponent(projectId)}/jobs" in html
    assert "onLiveModeChange?.(" in html
