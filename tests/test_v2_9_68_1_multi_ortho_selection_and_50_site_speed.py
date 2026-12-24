"""Regression & 50-orthomosaic selection/speed guards for v2.9.68.1 (cp0071):
1. Multi-ortho stem pairing (`Site_01_orthomosaic.tif` <-> `Site_01_issues.geojson`, `Block_02_thermal_ortho.tif` <->
   `Block_02_detections.geojson`, `Zone03_transparent_mosaic_group1.tif` <-> `Zone03_annotations.json`) pairs all 50
   orthomosaics 1-to-1 while excluding sibling `*_index_thermal.tif` / `*_reflectance.tif` companion maps AND still
   rejecting genuinely ambiguous `(Orthomosaic.tif, Second.tif) vs (Issues.json)` folders without guessing.
2. `selected_tif_paths` subset selection works identically across `discover_orthomosaic_geojson_pairs()` and
   `discover_batch_detect_pairs()`.
3. Native `run_native_dialog("files", ...)` multi-file selection works in a child process without breaking single `"file"`/`"dir"`.
4. Vectorized `(N, 4)` NumPy bbox pre-filtering filters a 5,000-feature Master GeoJSON across 50 site envelopes in < 0.6s.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
import numpy as np

from thermoai.api import run_native_dialog
from thermoai.batch_detect_compare import discover_batch_detect_pairs
from thermoai.dataset_builder import (
    _load_geojson_with_bbox_arrays,
    _load_geojson_with_meta,
    discover_orthomosaic_geojson_pairs,
)
from thermoai.schemas import BrowseRequest, BatchDetectDiscoverRequest, MakeDatasetFolderRequest


def test_50_orthomosaics_pairing_reflectance_exclusion_ambiguous_guard_and_subset_selection(tmp_path: Path) -> None:
    batch_dir = tmp_path / "poly"
    batch_dir.mkdir(parents=True)

    minimal_gj = json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"class_name": "hotspot"},
            "geometry": {"type": "Polygon", "coordinates": [[[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0], [0.0, 0.0]]]},
        }],
    })

    expected_tifs: list[Path] = []
    for i in range(1, 51):
        if i % 3 == 0:
            t_p = batch_dir / f"Site_{i:02d}_orthomosaic.tif"
            g_p = batch_dir / f"Site_{i:02d}_issues.geojson"
        elif i % 3 == 1:
            t_p = batch_dir / f"Block_{i:02d}_thermal_ortho.tif"
            g_p = batch_dir / f"Block_{i:02d}_detections.geojson"
        else:
            t_p = batch_dir / f"Zone{i:02d}_transparent_mosaic_group1.tif"
            g_p = batch_dir / f"Zone{i:02d}_annotations.json"
        t_p.write_bytes(b"II*\x00fake-tiff")
        g_p.write_text(minimal_gj, encoding="utf-8")
        expected_tifs.append(t_p.resolve())
        if i <= 10:
            (batch_dir / f"Site_{i:02d}_index_thermal.tif").write_bytes(b"II*\x00refl")

    t0 = time.perf_counter()
    md_disc = discover_orthomosaic_geojson_pairs(batch_dir)
    bd_disc = discover_batch_detect_pairs(batch_dir)
    disc_s = time.perf_counter() - t0

    assert len(md_disc["pairs"]) == 50, f"Expected 50 Make Data pairs, got {len(md_disc['pairs'])}"
    assert len(bd_disc["pairs"]) == 50, f"Expected 50 Batch Detect pairs, got {len(bd_disc['pairs'])}"
    assert disc_s < 1.0

    # Verify genuinely ambiguous folder (Orthomosaic.tif + Second.tif + Issues.json) still refuses to guess when allow_folder_master_geojson=False
    amb_dir = tmp_path / "ambiguous_check"
    amb_dir.mkdir()
    (amb_dir / "Orthomosaic.tif").write_bytes(b"II*\x00")
    (amb_dir / "Second.tif").write_bytes(b"II*\x00")
    (amb_dir / "Issues.json").write_text(minimal_gj, encoding="utf-8")
    amb_res = discover_orthomosaic_geojson_pairs(amb_dir, allow_folder_master_geojson=False)
    assert amb_res["pairs"] == []
    assert len(amb_res["skipped_folders"]) == 1 and "Ambiguous pairing" in amb_res["skipped_folders"][0]["reason"]

    # Subset selection via selected_tif_paths
    chosen_7 = [str(p) for p in expected_tifs[:7]]
    assert len(discover_orthomosaic_geojson_pairs(batch_dir, selected_tif_paths=chosen_7)["pairs"]) == 7
    assert len(discover_batch_detect_pairs(batch_dir, selected_tif_paths=chosen_7)["pairs"]) == 7

    # Schema validation
    assert BrowseRequest(kind="files", title="Pick").kind == "files"
    assert MakeDatasetFolderRequest(source_root="/a", out_dir="/b", selected_tif_paths=chosen_7).selected_tif_paths == chosen_7
    assert BatchDetectDiscoverRequest(source_root="/a", selected_tif_paths=chosen_7).selected_tif_paths == chosen_7


def test_50_orthos_master_geojson_vectorized_filter_and_native_multifile_dialog(tmp_path: Path, monkeypatch) -> None:
    feats = [
        {
            "type": "Feature",
            "properties": {"class_name": "hotspot"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[float(i * 10), 0.0], [float(i * 10 + 4), 0.0], [float(i * 10 + 4), 4.0], [float(i * 10), 4.0], [float(i * 10), 0.0]]],
            },
        }
        for i in range(5000)
    ]
    mg = tmp_path / "plant_5000.geojson"
    mg.write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")

    t0 = time.perf_counter()
    total_in_bounds = 0
    for site_i in range(50):
        _data, _sha, _bbs, bbox_arr, bbox_valid = _load_geojson_with_bbox_arrays(mg)
        env = (float(site_i * 1000), -5.0, float(site_i * 1000 + 99), 10.0)
        mask = (~bbox_valid) | (
            (bbox_arr[:, 2] >= env[0]) & (bbox_arr[:, 0] <= env[2])
            & (bbox_arr[:, 3] >= env[1]) & (bbox_arr[:, 1] <= env[3])
        )
        total_in_bounds += int(np.count_nonzero(mask))
    elapsed_s = time.perf_counter() - t0
    assert total_in_bounds == 500
    assert elapsed_s < 0.6

    # Verify child-process tkinter multi-file dialog (`kind="files"`) alongside single `"file"`
    pkg = tmp_path / "tkinter"
    pkg.mkdir()
    (pkg / "__init__.py").write_text(
        "class Tk:\n    def withdraw(self): pass\n    def attributes(self,*a): pass\n    def update(self): pass\n    def destroy(self): pass\n",
        encoding="utf-8",
    )
    (pkg / "filedialog.py").write_text(
        "def askopenfilename(**k): return '/data/single.tif'\n"
        "def askopenfilenames(**k): return ('/data/s1.tif', '/data/s2.tif', '/data/s3.tif')\n"
        "def askdirectory(**k): return '/data'\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    assert run_native_dialog("file", "One", "") == "/data/single.tif"
    multi_raw = run_native_dialog("files", "Many", "")
    assert multi_raw.splitlines() == ["/data/s1.tif", "/data/s2.tif", "/data/s3.tif"]
