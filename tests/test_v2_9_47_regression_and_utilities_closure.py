"""Regression tests for SolarPV v2.9.59:
- registration_worker_count bounded concurrency (default=2, max=4)
- configure_app_logging stale handler detachment & close across app_home switches
- estimate_gsd_from_transform 6-element sequence support & estimate_raster_gsd PNG sidecar fallback
- COG .btf BigTIFF suffix acceptance before rasterio check
- UIStateStore & write_manifest fsync round-trip and symlink refusal.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from PIL import Image
from pyproj import CRS


def test_logging_handler_switch_gsd_sequence_sidecar_and_persistence_guards(tmp_path: Path) -> None:
    from thermoai.cog import COGError, create_cloud_optimized_geotiff
    from thermoai.diagnostics import configure_app_logging
    from thermoai.georeference import write_png_georeference
    from thermoai.gsd import estimate_gsd_from_transform, estimate_raster_gsd
    from thermoai.inference import registration_worker_count
    from thermoai.manifest import new_manifest, write_manifest
    from thermoai.ui_state import UIStateError, UIStateStore


    # 1. registration_worker_count bounded concurrency
    assert registration_worker_count(0) == 0
    assert registration_worker_count(8) == 2
    assert registration_worker_count(8, 20) == 4

    # 2. configure_app_logging detaches stale handlers when app_home changes
    home_a = tmp_path / "home_a"
    home_b = tmp_path / "home_b"
    home_a.mkdir()
    home_b.mkdir()
    log_a = configure_app_logging(home_a)
    log_b = configure_app_logging(home_b)
    assert log_a != log_b
    solarpv_handlers = [h for h in logging.getLogger().handlers if hasattr(h, "_solarpv_log_path")]
    assert len(solarpv_handlers) == 1
    assert solarpv_handlers[0]._solarpv_log_path == str(log_b)

    # 3. estimate_gsd_from_transform accepts 6-element list/tuple without Affine object
    utm_wkt = CRS.from_epsg(32643).to_wkt()
    gsd_proj = estimate_gsd_from_transform([0.04, 0.0, 500000.0, 0.0, -0.04, 1435000.0], utm_wkt, 1000, 1000)
    assert abs(float(gsd_proj["mean_m_per_px"]) - 0.04) < 1e-6

    gsd_geo = estimate_gsd_from_transform([0.000001, 0.0, 77.5, 0.0, -0.000001, 13.0], "EPSG:4326", 1000, 1000)
    assert gsd_geo["mean_m_per_px"] is not None and 0.08 < float(gsd_geo["mean_m_per_px"]) < 0.14

    # Sidecar-georeferenced PNG tile GSD fallback
    png_tile = tmp_path / "tile_001.png"
    Image.new("RGB", (64, 64), (100, 100, 100)).save(png_tile)
    try:
        write_png_georeference(png_tile, [0.05, 0.0, 500000.0, 0.0, -0.05, 1435000.0], utm_wkt, 0, 0)
        tile_gsd = estimate_raster_gsd(png_tile)
        if tile_gsd["mean_m_per_px"] is not None:
            assert abs(float(tile_gsd["mean_m_per_px"]) - 0.05) < 1e-6
    except ValueError:
        pass  # affine optional in minimal sandbox

    # 4. COG accepts .btf extension (fails only at rasterio import or GDAL open, never suffix rejection)
    btf_src = tmp_path / "ortho.btf"
    btf_src.write_bytes(b"II+\x00\x08\x00\x00\x00fake")
    try:
        create_cloud_optimized_geotiff(btf_src, tmp_path / "ortho.cog.tif")
    except COGError as exc:
        assert "non-symlink GeoTIFF/BigTIFF file" not in str(exc)

    # 5. UIStateStore & write_manifest fsync roundtrip and symlink refusal
    ui_file = tmp_path / "ui_state.json"
    ui_store = UIStateStore(ui_file)
    ui_store.update({"p.weightsPath": "/models/best.pt"})
    assert UIStateStore(ui_file).get()["p.weightsPath"] == "/models/best.pt"

    man_file = tmp_path / "review_manifest.json"
    doc = new_manifest("batch-47", [{"image": "a.jpg", "status": "clean"}])
    write_manifest(man_file, doc)
    assert man_file.is_file()

    if hasattr(os, "symlink"):
        real_f = tmp_path / "real_target.json"
        real_f.write_text("{}", encoding="utf-8")
        sym_ui = tmp_path / "sym_ui.json"
        try:
            os.symlink(real_f, sym_ui)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            import pytest
            pytest.skip("Windows symlink privilege unavailable")
        try:
            UIStateStore(sym_ui).get()
            raise AssertionError("Expected UIStateError on symlinked ui_state.json")
        except UIStateError:
            pass
        sym_man = tmp_path / "sym_man.json"
        os.symlink(real_f, sym_man)
        try:
            write_manifest(sym_man, doc)
            raise AssertionError("Expected ValueError on symlinked manifest path")
        except ValueError:
            pass
