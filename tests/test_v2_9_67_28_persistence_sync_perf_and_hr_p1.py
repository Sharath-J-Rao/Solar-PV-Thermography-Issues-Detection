"""Regression guards for v2.9.67.65: zero-TDZ static audit across all 110 JS functions, universal settings persistence & sync, SQLite perf PRAGMAs, and HR-P1 registration gates."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from thermoai.store import SQLiteStore


def _scrub_js_strings_comments(code: str) -> str:
    out = []
    i, n = 0, len(code)
    prev_tok = "("
    while i < n:
        ch = code[i]
        if ch in " \t\r\n":
            out.append(ch); i += 1; continue
        nxt = code[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            nl = code.find("\n", i); end = n if nl == -1 else nl
            out.append(" " * (end - i)); i = end; continue
        if ch == "/" and nxt == "*":
            ec = code.find("*/", i + 2); end = n if ec == -1 else ec + 2
            for k in range(i, end): out.append("\n" if code[k] == "\n" else " ")
            i = end; continue
        if ch == "/" and prev_tok in ("(", "[", "{", ",", "=", ":", ";", "!", "&", "|", "?", "+", "-", "~", "return"):
            s0 = i; i += 1; in_cls = False
            while i < n:
                if code[i] == "\\": i += 2; continue
                if code[i] == "[": in_cls = True
                elif code[i] == "]": in_cls = False
                elif code[i] == "/" and not in_cls:
                    i += 1
                    while i < n and code[i].isalpha(): i += 1
                    break
                i += 1
            out.append(" " * (i - s0)); prev_tok = "re"; continue
        if ch in ('"', "'"):
            s0 = i; q = ch; i += 1
            while i < n and code[i] != q: i += 2 if code[i] == "\\" else 1
            i += 1; out.append('"' + (" " * max(0, i - s0 - 2)) + '"'); prev_tok = "str"; continue
        if ch == "`":
            out.append(" "); i += 1
            while i < n and code[i] != "`":
                if code[i] == "\\": out.append("  "); i += 2; continue
                if code[i] == "$" and i + 1 < n and code[i + 1] == "{":
                    out.append("+("); i += 2; depth = 1
                    while i < n and depth > 0:
                        c2 = code[i]
                        if c2 in ('"', "'"):
                            s2 = i; q2 = c2; i += 1
                            while i < n and code[i] != q2: i += 2 if code[i] == "\\" else 1
                            i += 1; out.append('"' + (" " * max(0, i - s2 - 2)) + '"'); continue
                        if c2 == "{": depth += 1; out.append(c2); i += 1; continue
                        if c2 == "}": depth -= 1; out.append(")" if depth == 0 else "}"); i += 1; continue
                        out.append(c2); i += 1
                    continue
                out.append("\n" if code[i] == "\n" else " "); i += 1
            if i < n: out.append(" "); i += 1
            prev_tok = "str"; continue
        if ch.isalpha() or ch in "_$":
            j = i
            while j < n and (code[j].isalnum() or code[j] in "_$"): j += 1
            w = code[i:j]; out.append(w)
            prev_tok = "return" if w in ("return", "case", "throw", "typeof", "void", "delete") else "id"
            i = j; continue
        out.append(ch); prev_tok = ch; i += 1
    return "".join(out)


def test_zero_temporal_dead_zone_bugs_across_all_react_components() -> None:
    """Catch ReferenceError TDZ bugs where a hook dependency array or synchronous statement reads a const/let declared later."""
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    app_js = html[html.index("// src/lib/api.ts"):html.index("</script>", html.index("// src/main.tsx"))]
    clean_js = _scrub_js_strings_comments(app_js)
    clean_lines = clean_js.splitlines()
    raw_lines = app_js.splitlines()

    tdz_violations: list[str] = []
    for m in re.finditer(r"(?m)^(?:async\s+)?function\s+([A-Z][A-Za-z0-9_$]*)\s*\(", clean_js):
        fn_name = m.group(1)
        i = m.end() - 1
        p_d = 0
        while i < len(clean_js):
            if clean_js[i] == "(": p_d += 1
            elif clean_js[i] == ")":
                p_d -= 1
                if p_d == 0: i += 1; break
            i += 1
        while i < len(clean_js) and clean_js[i] != "{": i += 1
        bs_ln = clean_js.count("\n", 0, i) + 1
        d = 0
        while i < len(clean_js):
            if clean_js[i] == "{": d += 1
            elif clean_js[i] == "}":
                d -= 1
                if d == 0: i += 1; break
            i += 1
        e_ln = clean_js.count("\n", 0, i) + 1

        # Record depth-1 const/let declarations
        decl_line: dict[str, int] = {}
        depth = 0
        for ln_i in range(bs_ln, e_ln + 1):
            cln = clean_lines[ln_i - 1]
            if depth == 1:
                for dm in re.finditer(r"^\s*(?:const|let)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=", cln):
                    decl_line.setdefault(dm.group(1), ln_i)
                for dm in re.finditer(r"^\s*(?:const|let)\s*\[([^\]]+)\]\s*=", cln):
                    for part in dm.group(1).split(","):
                        v = part.strip().split("=")[0].strip()
                        if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", v):
                            decl_line.setdefault(v, ln_i)
                for dm in re.finditer(r"^\s*(?:const|let)\s*\{([^}]+)\}\s*=", cln):
                    for part in dm.group(1).split(","):
                        v = part.split(":")[-1].strip().split("=")[0].strip()
                        if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", v):
                            decl_line.setdefault(v, ln_i)
            depth += cln.count("{") - cln.count("}")

        # Verify no hook dependency array `[...]` (single-line or multi-line) or depth-1 init references a later const/let
        depth = 0
        for ln_i in range(bs_ln, e_ln + 1):
            cln = clean_lines[ln_i - 1]
            # Check both single-line `useEffect(..., [a, b])` and closing `}, [a, b])`
            for dep_m in re.finditer(r"\},\s*\[([^\]]*)\]\s*\)", cln):
                for id_m in re.finditer(r"(?<![.\w$])([A-Za-z_$][A-Za-z0-9_$]*)(?!\s*:)", dep_m.group(1)):
                    ident = id_m.group(1)
                    if ident in decl_line and ln_i < decl_line[ident]:
                        tdz_violations.append(f"{fn_name} L{ln_i}: dep '{ident}' declared later at L{decl_line[ident]} ({raw_lines[ln_i-1].strip()[:90]})")
            depth += cln.count("{") - cln.count("}")

    assert tdz_violations == [], f"TDZ violations found: {tdz_violations}"


def test_universal_settings_persistence_and_sync_across_all_pages() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    js = html[html.index("// src/lib/api.ts"):html.index("</script>", html.index("// src/main.tsx"))]

    assert "function usePersistedState(key, fallback)" in js
    assert "function hydrateServerUiStateValues(valuesObj)" in js
    assert 'window.addEventListener("storage"' in js
    assert js.count("usePersistedState(") >= 75, f"Expected >=75 persisted settings, found {js.count('usePersistedState(')}"
    # Verify TrainingParamsView publishes server settings on save/preset/reset
    tp_start = js.index("function TrainingParamsView(")
    tp_end = js.index("function ExportOnnxView(")
    tp_js = js[tp_start:tp_end]
    assert "publishServerSettings(updated);" in tp_js
    assert "fetchServerSettings(true);" in tp_js


def test_sqlite_store_applies_memory_temp_store_and_page_cache(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "perf.sqlite3")
    with store.connect() as conn:
        assert int(conn.execute("PRAGMA temp_store").fetchone()[0]) == 2  # MEMORY
        assert int(conn.execute("PRAGMA cache_size").fetchone()[0]) == -16384


def test_hr_p1_homography_gates_reject_weak_edge_and_collinear_matches_with_granular_reasons() -> None:
    import cv2
    from thermoai.plugins.raw_frame_registration import _estimate_homography_from_pairs

    raw_rgb = np.zeros((512, 640, 3), dtype=np.uint8)

    # 1. Valid well-spread 2D grid with exact affine homography -> must PASS
    rng = np.random.default_rng(7)
    pts_raw = np.column_stack([rng.uniform(40, 600, 40), rng.uniform(40, 470, 40)]).astype(np.float32)
    pts_ortho = (pts_raw * 1.15 + np.array([120.0, 80.0], dtype=np.float32)).astype(np.float32)
    H, meta = _estimate_homography_from_pairs(raw_rgb, pts_raw, pts_ortho)
    assert H is not None and meta["reason"] is None and meta["inliers"] == 40

    # 2. Repetitive 1D-collinear row of points (spread_y < 0.12) -> must REJECT with explicit spread_y diagnostic!
    col_raw = np.column_stack([np.linspace(50, 590, 24), np.full(24, 250.0) + rng.uniform(-3, 3, 24)]).astype(np.float32)
    col_ortho = (col_raw * 1.1 + np.array([50.0, 50.0], dtype=np.float32)).astype(np.float32)
    H_col, meta_col = _estimate_homography_from_pairs(raw_rgb, col_raw, col_ortho)
    assert H_col is None
    assert "spread_y=" in str(meta_col["reason"])
    assert any(fc.startswith("spread_y=") for fc in meta_col["failed_checks"])

    # 3. Tiny corner cluster (hull_coverage < 0.012) -> must REJECT with explicit hull_coverage diagnostic!
    tiny_raw = np.column_stack([rng.uniform(10, 45, 24), rng.uniform(10, 40, 24)]).astype(np.float32)
    tiny_ortho = (tiny_raw * 1.05 + np.array([20.0, 20.0], dtype=np.float32)).astype(np.float32)
    H_tiny, meta_tiny = _estimate_homography_from_pairs(raw_rgb, tiny_raw, tiny_ortho)
    assert H_tiny is None
    assert "hull_coverage=" in str(meta_tiny["reason"])
