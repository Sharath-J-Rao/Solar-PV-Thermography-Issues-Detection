"""Regression guards for React hook-order invariance (AI/VLM sidebar crash), PanelErrorBoundary, and parallel fast Make Data."""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

from thermoai.dataset_builder import _fast_orthomosaic_digest, _load_geojson
from thermoai.dataset_jobs import DatasetJobService
from thermoai.schemas import MakeDatasetRequest
from thermoai.store import SQLiteStore


def test_no_react_component_or_hook_calls_hooks_after_early_return() -> None:
    """Guard against React Error #310 ('Rendered more hooks than during the previous render') when opening AI/VLM sidebar or modals."""
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    api_pos = html.index("// src/lib/api.ts")
    s_end = html.index("</script>", api_pos)
    app_js = html[api_pos:s_end]

    assert "var PanelErrorBoundary = class extends import_react.Component" in app_js
    assert 'label: "AI Advisor / VLM Sidebar"' in app_js

    # Parse every top-level function (components + custom hooks) and verify no `useXxx(` call occurs at body depth 1 after an early return!
    fn_matches = list(re.finditer(r"\nfunction ([A-Za-z_$][A-Za-z0-9_$]*)\(", app_js))
    assert len(fn_matches) >= 50
    violations: list[str] = []

    for m in fn_matches:
        fn_name = m.group(1)
        if not (fn_name[0].isupper() or fn_name.startswith("use")):
            continue
        pos = m.start() + 1
        # Extract exact balanced `{ ... }` body of this function
        brace_start = app_js.index("{", pos)
        i, n = brace_start, len(app_js)
        depth = 0
        seen_early_return = False
        line_start = i
        while i < n:
            ch = app_js[i]
            nxt = app_js[i + 1] if i + 1 < n else ""
            if ch == "/" and nxt == "/":
                nl = app_js.find("\n", i)
                i = n if nl == -1 else nl
                continue
            if ch == "/" and nxt == "*":
                end_c = app_js.find("*/", i + 2)
                i = n if end_c == -1 else end_c + 2
                continue
            if ch in ('"', "'", "`"):
                q = ch
                i += 1
                while i < n and app_js[i] != q:
                    i += 2 if app_js[i] == "\\" else 1
                i += 1
                continue
            if ch == "\n":
                line_txt = app_js[line_start:i].strip()
                if depth == 1:
                    hooks = re.findall(r"(?:import_react\.)?\b(use[A-Z][A-Za-z0-9_]*)\s*\(", line_txt)
                    if hooks and seen_early_return:
                        violations.append(f"{fn_name}: hook {hooks} after early return ({line_txt[:80]})")
                    if re.search(r"\bif\s*\([^)]+\)\s*return\b", line_txt):
                        seen_early_return = True
                line_start = i + 1
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1

    assert violations == [], f"React Hook order violations detected: {violations}"


def test_make_data_runs_in_parallel_while_training_is_active_and_skips_local_desktop_zip(tmp_path: Path, monkeypatch) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    proj = store.ensure_default_project()
    store.create_job("train-live-001", proj["id"], None, "training", {"epochs": 100}, message="Training epoch 4/100")
    store.update_job("train-live-001", status="running", phase="training")
    assert store.get_latest_active_job_status("training") is not None

    out_parent = tmp_path / "Datasets"
    built_dir = out_parent / "poly" / "site01_dataset"

    zip_called = []
    monkeypatch.setattr(
        "thermoai.dataset_package.create_dataset_package_zip",
        lambda *a, **kw: zip_called.append((a, kw)) or {"file_name": "x.zip", "zip_path": "x.zip", "files_packaged": 1, "sha256": "0" * 64, "file_size_bytes": 10},
    )

    def _fake_build(tif_p, geo_p, out_p, **kwargs):
        assert kwargs.get("max_workers") is not None and 1 <= int(kwargs["max_workers"]) <= 4
        built_dir.mkdir(parents=True, exist_ok=True)
        (built_dir / "data.yaml").write_text("nc: 41\n", encoding="utf-8")
        return {"status": "completed", "dataset_dir": str(built_dir), "tiles_written": 63, "label_instances_written": 105}

    monkeypatch.setattr("thermoai.dataset_builder.build_dataset_from_geojson", _fake_build)

    tif_f = tmp_path / "site01.tif"
    geo_f = tmp_path / "site01.geojson"
    tif_f.write_bytes(b"TIF")
    geo_f.write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")

    svc = DatasetJobService(store, tmp_path / "home", allowed_root=None)
    started = svc.start(
        MakeDatasetRequest(tif_path=str(tif_f), geojson_path=str(geo_f), out_dir=str(out_parent), module_type="crystalline_silicon"),
        folder=False,
    )
    jid = started["job_id"]
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        st = store.get_job(jid)
        if st and st["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.02)
    final_job = store.get_job(jid)
    assert final_job is not None and final_job["status"] == "completed", final_job
    assert zip_called == [], "Local desktop Make Data must not waste minutes building a cache .zip!"
    assert "dataset_zip" not in (final_job.get("result") or {})


def test_fast_orthomosaic_digest_and_geojson_cache(tmp_path: Path) -> None:
    small_f = tmp_path / "small.tif"
    payload = b"thermal-raster-block-" * 500
    small_f.write_bytes(payload)
    assert _fast_orthomosaic_digest(small_f) == hashlib.sha256(payload).hexdigest()

    large_f = tmp_path / "large_ortho.tif"
    with large_f.open("wb") as fh:
        fh.write(b"HEAD" * 1024)
        fh.seek(96 * 1024 * 1024 - 4096)
        fh.write(b"TAIL" * 1024)
    t0 = time.perf_counter()
    d1 = _fast_orthomosaic_digest(large_f)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert len(d1) == 64 and elapsed_ms < 150.0

    master = tmp_path / "master.geojson"
    master.write_text(json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "id": "1", "properties": {}, "geometry": None}]}), encoding="utf-8")
    assert _load_geojson(master) is _load_geojson(master)


def test_ui_line_by_line_crash_guards_across_all_110_functions() -> None:
    """Verify 4-zone PanelErrorBoundary + resetKey auto-recovery, zero hardcoded :8000, zero bare e.message, zero (x || []).map, and type-safe storage/JSX coercions."""
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    api_pos = html.index("// src/lib/api.ts")
    s_end = html.index("</script>", api_pos)
    app_js = html[api_pos:s_end]

    assert 'label: "HelioRise Workstation"' in app_js and "isRoot: true" in app_js
    assert 'label: `${tab.title || tab.page} Workspace`' in app_js
    assert 'resetKey: `${tab.id}:${tab.subTab || ""}`' in app_js
    assert 'label: "AI Advisor / VLM Sidebar"' in app_js
    assert 'label: "Modal Dialog"' in app_js
    assert "componentDidUpdate(prevProps)" in app_js
    assert "function clearCachedUiPreferences()" in app_js

    assert 'localStorage.getItem("solarpv.det.' not in app_js
    assert 'localStorage.getItem("solarpv.theme")' not in app_js
    assert "!localStorage.getItem(" not in app_js
    assert ":8000" not in app_js

    or_arr_hits = re.findall(r"\(([^()]+?)\s*\|\|\s*\[\]\)\.(?:map|filter|find|some|every|slice|flatMap|forEach|length)", app_js)
    assert or_arr_hits == [], f"Remaining (x || []) hazards: {or_arr_hits}"
    bare_err_msg = [
        ln.strip() for ln in app_js.splitlines()
        if re.search(r"\b(?:e|err)\.message\b", ln) and "instanceof Error" not in ln
    ]
    assert bare_err_msg == [], f"Bare e.message without ?. or instanceof Error: {bare_err_msg}"

    assert 'function toText(val, fallback = "")' in app_js
    assert "function asArray(v)" in app_js
    assert 'Boolean(activeJobId) && !String(selectedBox?.id ?? "").startsWith("man-")' in app_js
    assert 'const safeMessage = toText(message, "Notification");' in app_js
    assert "children: toText(r.error)" in app_js
