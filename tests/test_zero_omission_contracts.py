"""Zero-omission contract parity gate (Rev 2.5 Sections 13.4 & 17.3).

Ensures no refactor or upgrade can silently drop any existing FastAPI route,
MCP tool, SQLite table/column, SettingsStore key, or canonical 41-class mapping.
"""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import re
import tempfile

from thermoai.config import load_class_map
from thermoai.settings import FIELDS
from thermoai.store import SQLiteStore


def _load_baseline() -> dict:
    snap_path = Path(__file__).resolve().parent / "contracts" / "baseline_snapshot.json"
    return json.loads(snap_path.read_text(encoding="utf-8"))


def test_zero_omission_api_routes_and_mcp_tools() -> None:
    repo = Path(__file__).resolve().parents[1]
    base = _load_baseline()

    current_routes: set[str] = set()
    for py_file in sorted((repo / "thermoai").rglob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        prefs = re.findall(r'APIRouter\([^)]*prefix\s*=\s*["\']([^"\']+)["\']', src)
        pref = prefs[0] if prefs else ""
        for m in re.finditer(r'@(?:app|router)\.(get|post|put|patch|delete|options|head)\(\s*["\']([^"\']+)["\']', src):
            meth = m.group(1).upper()
            rt = m.group(2)
            full_rt = (pref.rstrip("/") + "/" + rt.lstrip("/")) if (pref and not rt.startswith(pref)) else rt
            current_routes.add(f"{meth} {full_rt}")

    missing_routes = sorted(set(base["routes"]) - current_routes)
    assert missing_routes == [], f"Dropped FastAPI routes vs baseline: {missing_routes}"

    mcp_src = (repo / "thermoai" / "mcp_server.py").read_text(encoding="utf-8")
    current_mcp = set(re.findall(r"def (solarpv_[a-z0-9_]+)\(", mcp_src))
    missing_mcp = sorted(set(base["mcp_tools"]) - current_mcp)
    assert missing_mcp == [], f"Dropped MCP tools vs baseline: {missing_mcp}"


def test_zero_omission_sqlite_schema_settings_and_41_class_taxonomy() -> None:
    base = _load_baseline()

    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(Path(td) / "verify.sqlite3")
        with closing(st.connect()) as conn:
            cur_tables = {
                str(r[0]): sorted(str(c["name"]) for c in conn.execute(f"PRAGMA table_info({r[0]})").fetchall())
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
            }
        st.close_pooled_connections()

    for tbl, req_cols in base["sqlite_tables"].items():
        assert tbl in cur_tables, f"Dropped SQLite table: {tbl}"
        missing_cols = sorted(set(req_cols) - set(cur_tables[tbl]))
        assert missing_cols == [], f"Dropped SQLite columns in {tbl}: {missing_cols}"

    for sec, req_keys in base["settings_keys"].items():
        assert sec in FIELDS, f"Dropped Settings section: {sec}"
        missing_keys = sorted(set(req_keys) - set(FIELDS[sec].keys()))
        assert missing_keys == [], f"Dropped Settings keys in {sec}: {missing_keys}"

    cmap = load_class_map()
    cur_classes = [
        {"index": int(idx), "class_id": int(info["class_id"]), "name": str(info["name"])}
        for idx, info in sorted(cmap.model_by_index.items())
    ]
    assert cur_classes == base["canonical_classes"], "Canonical 41-class taxonomy drifted!"
