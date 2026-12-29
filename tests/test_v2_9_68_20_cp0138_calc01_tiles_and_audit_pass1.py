"""Regression guards for v2.9.68.20 (cp0138) — CALC-01 XYZ Tile Pyramid, SEC-03 Complete Raster Sweep & Whole-Codebase Audit Pass #1."""
from __future__ import annotations

import ast
import symtable
from pathlib import Path


def test_calc01_tile_pyramid_metadata_etag_and_sec03_rasterio_open_sweep() -> None:
    repo = Path(__file__).resolve().parents[1]
    rp_src = (repo / "thermoai" / "routes" / "raster_preview.py").read_text(encoding="utf-8")
    assert "virtual_size = 256 * (1 << max_zoom)" in rp_src
    assert '"padded_width": virtual_size' in rp_src
    assert "center_native_x, center_native_y = dataset.transform * (pixel_x + 0.5, pixel_y + 0.5)" in rp_src
    assert '"ETag": etag_val' in rp_src
    assert "compress_level=1" in rp_src

    for rel in (
        "thermoai/raster_cache.py",
        "thermoai/routes/raster_preview.py",
        "thermoai/negative_samples.py",
        "thermoai/ingest.py",
        "thermoai/routes/chunked_uploads.py",
        "thermoai/inference.py",
        "thermoai/dataset_builder.py",
        "thermoai/gsd.py",
    ):
        txt = (repo / rel).read_text(encoding="utf-8")
        assert "_safe_rasterio_open(" in txt, f"Missing _safe_rasterio_open in {rel}"
        assert "rasterio.open(" not in txt, f"Unprotected rasterio.open() remains in {rel}"


def test_whole_codebase_static_security_and_hygiene_pass1() -> None:
    repo = Path(__file__).resolve().parents[1]
    prod_files = sorted(p for p in repo.rglob("*.py") if "tests" not in p.relative_to(repo).parts)
    assert len(prod_files) >= 150
    for py_path in prod_files:
        rel = py_path.relative_to(repo).as_posix()
        txt = py_path.read_text(encoding="utf-8")
        tree = ast.parse(txt, filename=rel)
        symtable.symtable(txt, rel, "exec")
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                assert node.type is not None, f"Bare except in {rel}:{node.lineno}"
                assert not (len(node.body) == 1 and isinstance(node.body[0], ast.Pass)), f"Silent except pass in {rel}:{node.lineno}"
            elif isinstance(node, ast.Call):
                fn_s = ast.unparse(node.func)
                kws = {kw.arg for kw in node.keywords if kw.arg}
                if fn_s.endswith("subprocess.run"):
                    assert "timeout" in kws, f"Untimed subprocess.run in {rel}:{node.lineno}"
                if fn_s.endswith("torch.load"):
                    assert "weights_only" in kws, f"Unsafe torch.load without weights_only in {rel}:{node.lineno}"
                assert fn_s != "yaml.load", f"Unsafe yaml.load in {rel}:{node.lineno}"
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for default in list(node.args.defaults) + [x for x in node.args.kw_defaults if x is not None]:
                    assert not isinstance(default, (ast.List, ast.Dict, ast.Set)), f"Mutable default in {rel}:{node.lineno}"
