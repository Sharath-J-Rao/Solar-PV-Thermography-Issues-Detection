"""Regression guards for cp0213: BUG-213-01 (/cleanup-bounds crash & UI field parity), BUG-213-02 (GPU active queue count), and whole-repo interprocedural signature hygiene."""
from __future__ import annotations

import ast
from pathlib import Path

from thermoai import label_cleanup, labelinspector, mcp_vlm_eval
from thermoai.store import SQLiteStore


def test_bug213_01_cleanup_bounds_signature_grayscale_sync_and_ui_toast(tmp_path: Path) -> None:
    ds_root = tmp_path / "site_ds"
    (ds_root / "images").mkdir(parents=True)
    (ds_root / "labels").mkdir(parents=True)
    img = ds_root / "images" / "tile_001.png"
    lbl = ds_root / "labels" / "tile_001.txt"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")
    lbl.write_text(
        "1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n"
        "1 -0.2 0.1 0.2 0.1 0.2 0.2 -0.2 0.2\n",
        encoding="utf-8",
    )

    # Paired grayscale mirror
    gray_root = tmp_path / "site_ds_grayscale"
    (gray_root / "images").mkdir(parents=True)
    (gray_root / "labels").mkdir(parents=True)
    (gray_root / "images" / "tile_001.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (gray_root / "labels" / "tile_001.txt").write_text(
        "1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n"
        "1 1.4 0.1 1.5 0.1 1.5 0.2 1.4 0.2\n",
        encoding="utf-8",
    )

    pairs = labelinspector.scan_dataset(ds_root)
    res = label_cleanup.clean_out_of_bounds_pairs(pairs, ds_root)
    assert res["files_modified"] == 1 and res["rows_removed"] == 1
    assert len(lbl.read_text(encoding="utf-8").splitlines()) == 1

    # Verify labelinspector.py calls clean_out_of_bounds_pairs(pairs, r_dir) with zero invalid yaml_path kwargs
    repo = Path(__file__).resolve().parents[1]
    li_src = (repo / "thermoai/labelinspector.py").read_text(encoding="utf-8")
    assert "clean_out_of_bounds_pairs(pairs, r_dir)" in li_src
    assert "clean_out_of_bounds_pairs(m_pairs, m_root)" in li_src
    assert "yaml_path=" not in li_src[li_src.index("def cleanup_out_of_bounds"):]
    assert 'res["modified_label_files"] = int(res.get("files_modified", 0) or 0)' in li_src

    # Verify UI reads files_modified with fallback to modified_label_files
    html = (repo / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "rep?.files_modified ?? rep?.modified_label_files ?? 0" in html


def test_bug213_02_gpu_status_reports_real_sqlite_active_queue_jobs(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    proj = store.ensure_default_project()
    run_id = store.create_run(proj["id"], "ortho_only", {"conf": 0.25})
    store.create_job("job-q-1", proj["id"], run_id, "inference", {"input_path": "a.tif"})

    status = mcp_vlm_eval.collect_gpu_status(store=store)
    assert status["active_queue_jobs"] >= 1


def test_cp0213_interprocedural_thermoai_call_signatures_have_zero_invalid_kwargs() -> None:
    repo = Path(__file__).resolve().parents[1]
    prod_pys = sorted(p for p in repo.rglob("*.py") if not p.relative_to(repo).as_posix().startswith("tests/"))
    func_sigs: dict[tuple[str, str], tuple[int, bool, bool, set[str], set[str]]] = {}
    for p in prod_pys:
        rel = p.relative_to(repo).as_posix()
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=rel)
        mod_name = rel[:-3].replace("/", ".")
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = node.args
                pos_cnt = len(a.posonlyargs) + len(a.args)
                all_kw = {x.arg for x in a.args} | {x.arg for x in a.kwonlyargs}
                req_kwo = {k.arg for k, d in zip(a.kwonlyargs, a.kw_defaults) if d is None}
                func_sigs[(mod_name, node.name)] = (pos_cnt, a.vararg is not None, a.kwarg is not None, all_kw, req_kwo)

    bugs: list[str] = []
    for p in prod_pys:
        rel = p.relative_to(repo).as_posix()
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=rel)
        pkg = rel[:-3].replace("/", ".").rsplit(".", 1)[0] if "/" in rel else ""
        mod_name = rel[:-3].replace("/", ".")
        imported = {n.name: (mod_name, n.name) for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                base = ""
                if node.level > 0:
                    parts = pkg.split(".") if pkg else []
                    up = parts[: len(parts) - (node.level - 1)] if node.level <= len(parts) else []
                    base = ".".join(up + ([node.module] if node.module else []))
                elif node.module:
                    base = node.module
                if base.startswith("thermoai"):
                    for alias in node.names:
                        if (base, alias.name) in func_sigs:
                            imported[alias.asname or alias.name] = (base, alias.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in imported:
                if any(isinstance(arg, ast.Starred) for arg in node.args) or any(kw.arg is None for kw in node.keywords):
                    continue
                tgt_mod, tgt_fn = imported[node.func.id]
                pos_cnt, has_va, has_vk, all_kw, req_kwo = func_sigs[(tgt_mod, tgt_fn)]
                kw_names = {kw.arg for kw in node.keywords if kw.arg is not None}
                if not has_va and len(node.args) > pos_cnt:
                    bugs.append(f"{rel}:{node.lineno} {tgt_mod}.{tgt_fn} too many pos args")
                if not has_vk and (kw_names - all_kw):
                    bugs.append(f"{rel}:{node.lineno} {tgt_mod}.{tgt_fn} unknown kwargs {sorted(kw_names - all_kw)}")
                if req_kwo - kw_names:
                    bugs.append(f"{rel}:{node.lineno} {tgt_mod}.{tgt_fn} missing kwonly {sorted(req_kwo - kw_names)}")
    assert bugs == [], f"Interprocedural call signature bugs found: {bugs}"
