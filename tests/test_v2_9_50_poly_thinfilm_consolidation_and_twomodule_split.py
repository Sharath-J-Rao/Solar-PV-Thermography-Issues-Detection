"""Regression tests for SolarPV v2.9.59:
- Default-ON remapping in Data Maker, schemas, and UI for BOTH Poly (-> hotspot, index 1) and Thin-Film (-> cell_failure, index 21, keeping 'Cell Failure' / 'cell_failure' name unchanged)
- Suspected Soiling enforced as Poly-only (excluded in Thin-Film, mapped to hotspot in Poly)
- 4 positional Thin-Film cell-hot classes (36..39) consolidated to cell_failure (21) in Thin-Film (with Suspected Crack / PID excluded from consolidation) and excluded in Poly alongside cell_failure (21)
- Pre-NMS umbrella suppression (`deduplicate_detections`), image-driven 2-module dark-gap vector splitting & trimming
  (`split_or_trim_multi_module_boxes`), and multi-footprint OBB splitting (`split_multi_module_footprint_detections`).
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image
from shapely.geometry import box


def test_default_on_poly_hotspot_and_thinfilm_cell_failure_remapping_and_detection_parity(tmp_path: Path) -> None:
    from thermoai import __version__
    from thermoai.config import canonical_class_entries, inference_display_name, load_class_map
    from thermoai.defect_reference import get_defect_guidance
    from thermoai.inference import consolidate_detections_for_module_type
    from thermoai.missed_geojson_import import import_missed_issues_from_geojson
    from thermoai.module_types import (
        MODULE_TYPE_EXCLUDED_CLASS_NAMES,
        resolve_technology_class_consolidation,
    )
    from thermoai.obb import OBBDetection
    from thermoai.schemas import DetectRequest, MakeDatasetFolderRequest, MakeDatasetRequest
    from thermoai.store import SQLiteStore
    from thermoai.training import _known_absent_indices

    assert __version__ == "2.9.67.22"

    req_single = MakeDatasetRequest(tif_path="a.tif", geojson_path="a.geojson", out_dir="out")
    req_folder = MakeDatasetFolderRequest(source_root="src", out_dir="out")
    req_detect = DetectRequest(mode="orthomosaic_only", module_type="crystalline_silicon", asset_path="a.tif", weights_path="m.pt")
    assert req_single.map_selected_classes_to_hotspot is True
    assert req_folder.map_selected_classes_to_hotspot is True
    assert req_detect.consolidate_technology_classes is True

    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert '<input id="mdMapHotspot" type="checkbox" checked />' in html

    cmap = load_class_map()
    assert cmap.model_by_index[21]["name"] == "cell_failure"
    assert cmap.model_by_index[21]["display_name"] == "Cell Failure"
    assert inference_display_name(cmap.model_by_index[21]) == "Cell Failure"
    guidance_tf = get_defect_guidance("thin_film", "cell_failure")
    assert guidance_tf is not None and guidance_tf["available"] is True

    assert "suspected_soiling" in MODULE_TYPE_EXCLUDED_CLASS_NAMES["thin_film"]
    assert {
        "cell_failure", "full_interior_cell_hot", "partial_interior_cell_hot",
        "full_edge_cell_hot", "partial_edge_cell_hot",
    } == set(MODULE_TYPE_EXCLUDED_CLASS_NAMES["crystalline_silicon"])

    poly_target, poly_sources = resolve_technology_class_consolidation("crystalline_silicon")
    tf_target, tf_sources = resolve_technology_class_consolidation("thin_film")
    assert poly_target == "hotspot"
    assert {
        "vegetation", "dirt", "shadow", "cracked_modules",
        "suspected_soiling", "single_cell_hotspot", "multicell_hotspot",
    }.issubset(poly_sources)
    assert tf_target == "cell_failure"
    assert {
        "vegetation", "dirt", "shadow", "cracked_modules", "suspected_hotspot",
        "full_interior_cell_hot", "partial_interior_cell_hot", "full_edge_cell_hot", "partial_edge_cell_hot",
    } == set(tf_sources)
    assert "suspected_soiling" not in tf_sources
    assert "potential_induced_degradation" not in tf_sources
    assert "potential_induced_degradation" not in poly_sources

    poly_in = [
        OBBDetection(((10, 10), (30, 10), (30, 30), (10, 30)), 0.88, cmap.model_index_by_name[nm])
        for nm in (
            "vegetation", "dirt", "shadow", "cracked_modules", "suspected_soiling",
            "single_cell_hotspot", "cell_failure", "full_interior_cell_hot",
        )
    ]
    poly_out = consolidate_detections_for_module_type(poly_in, cmap, "crystalline_silicon", consolidate=True)
    assert len(poly_out) == 6
    assert all(d.class_index == cmap.model_index_by_name["hotspot"] for d in poly_out)

    tf_in = [
        OBBDetection(((10, 10), (30, 10), (30, 30), (10, 30)), 0.86, cmap.model_index_by_name[nm])
        for nm in (
            "vegetation", "dirt", "shadow", "cracked_modules", "full_interior_cell_hot",
            "hotspot", "diode_failure", "suspected_soiling", "single_cell_hotspot",
        )
    ]
    tf_out = consolidate_detections_for_module_type(tf_in, cmap, "thin_film", consolidate=True)
    assert len(tf_out) == 5
    assert [d.class_index for d in tf_out] == [cmap.model_index_by_name["cell_failure"]] * 5

    names = [c["name"] for c in canonical_class_entries()]
    absent_tf = _known_absent_indices(
        {
            "known_absent_classes": sorted(MODULE_TYPE_EXCLUDED_CLASS_NAMES["thin_film"]),
            "remapped_absent_classes": sorted(tf_sources),
        },
        names,
        tmp_path / "data.yaml",
    )
    assert cmap.model_index_by_name["suspected_soiling"] in absent_tf
    assert cmap.model_index_by_name["vegetation"] in absent_tf
    assert cmap.model_index_by_name["full_interior_cell_hot"] in absent_tf
    assert cmap.model_index_by_name["cell_failure"] not in absent_tf
    assert cmap.model_index_by_name["potential_induced_degradation"] not in absent_tf

    app_home = tmp_path / "home_tf"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]
    ortho_p = tmp_path / "tf_ortho.png"
    Image.new("RGB", (200, 200), (100, 100, 100)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 200, "height": 200})
    rid = store.create_run(pid, "ortho_only", {"module_type": "thin_film"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-tf-import"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "thin_film"})
    store.persist_inference_result(jid, {
        "module_type": "thin_film",
        "assets": [{
            "asset_id": aid, "asset_path": str(ortho_p), "coordinate_space": "georeferenced",
            "crs": "EPSG:32643", "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0],
            "width": 200, "height": 200, "detections": [],
        }],
    })
    store.update_job(jid, status="completed", phase="completed", result={
        "module_type": "thin_film",
        "assets": [{
            "asset_id": aid, "asset_path": str(ortho_p), "coordinate_space": "georeferenced",
            "crs": "EPSG:32643", "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0],
            "width": 200, "height": 200, "detection_count": 0,
        }],
    })
    imp = import_missed_issues_from_geojson(
        store=store, app_home=app_home, job_id=jid, asset_path=str(ortho_p),
        geojson_data={
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
            "features": [
                {"type": "Feature", "properties": {"class_name": "vegetation"}, "geometry": {"type": "Polygon", "coordinates": [[[500002.0, 1434998.0], [500004.0, 1434998.0], [500004.0, 1434995.0], [500002.0, 1434995.0], [500002.0, 1434998.0]]]}},
                {"type": "Feature", "properties": {"class_name": "suspected_soiling"}, "geometry": {"type": "Polygon", "coordinates": [[[500008.0, 1434998.0], [500010.0, 1434998.0], [500010.0, 1434995.0], [500008.0, 1434995.0], [500008.0, 1434998.0]]]}},
            ],
        },
    )
    assert imp["imported_missed_count"] == 1
    assert imp["inapplicable_technology_skipped"] == 1
    dets = store.list_detections_page(rid, limit=10)["items"]
    assert len(dets) == 1 and dets[0]["class_name"] == "cell_failure"


def test_two_module_and_two_issue_vector_splitting_trimming_and_umbrella_suppression() -> None:
    from thermoai.inference import split_or_trim_multi_module_boxes
    from thermoai.module_association import ModuleCatalog, ModuleFootprint, associate_asset_detections
    from thermoai.obb import OBBDetection, deduplicate_detections
    from shapely.strtree import STRtree

    umbrella = OBBDetection(((100.0, 100.0), (210.0, 100.0), (210.0, 160.0), (100.0, 160.0)), 0.91, 1)
    mod_left = OBBDetection(((100.0, 100.0), (150.0, 100.0), (150.0, 160.0), (100.0, 160.0)), 0.78, 1)
    mod_right = OBBDetection(((160.0, 100.0), (210.0, 100.0), (210.0, 160.0), (160.0, 160.0)), 0.75, 1)
    kept_nms = deduplicate_detections([umbrella, mod_left, mod_right], iou_threshold=0.40, class_aware=True)
    assert len(kept_nms) == 2
    assert umbrella not in kept_nms

    canvas = np.full((220, 300, 3), 25, dtype=np.uint8)
    canvas[40:170, 50:115] = (180, 170, 160)
    canvas[80:115, 70:100] = (255, 250, 245)
    canvas[40:170, 130:195] = (180, 170, 160)
    canvas[85:120, 148:178] = (252, 248, 240)

    two_mod_box = OBBDetection(((52.0, 65.0), (192.0, 65.0), (192.0, 135.0), (52.0, 135.0)), 0.89, 1, source_detection_id="d2m")
    split_both = split_or_trim_multi_module_boxes([two_mod_box], canvas)
    assert len(split_both) == 2
    assert max(pt[0] for pt in split_both[0].polygon) <= 120.0
    assert min(pt[0] for pt in split_both[1].polygon) >= 125.0

    canvas_one_hot = np.full((220, 300, 3), 25, dtype=np.uint8)
    canvas_one_hot[40:170, 50:115] = (175, 165, 155)
    canvas_one_hot[80:115, 70:100] = (255, 250, 245)
    canvas_one_hot[40:170, 130:195] = (175, 165, 155)
    trimmed = split_or_trim_multi_module_boxes([two_mod_box], canvas_one_hot)
    assert len(trimmed) == 1
    assert max(pt[0] for pt in trimmed[0].polygon) <= 120.0

    string_box = OBBDetection(((52.0, 65.0), (192.0, 65.0), (192.0, 135.0), (52.0, 135.0)), 0.92, 5)
    assert split_or_trim_multi_module_boxes([string_box], canvas) == [string_box]

    fp_left = ModuleFootprint("MOD-L", box(500000.0, 1499990.0, 500001.1, 1499992.2), {}, "property:module_id")
    fp_right = ModuleFootprint("MOD-R", box(500001.2, 1499990.0, 500002.3, 1499992.2), {}, "property:module_id")
    geoms = [fp_left.geometry, fp_right.geometry]
    catalog = ModuleCatalog("footprints.geojson", "EPSG:32643", "EPSG:32643", [fp_left, fp_right], STRtree(geoms), {id(g): i for i, g in enumerate(geoms)})

    asset_payload = {
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1500000.0],
        "detections": [{
            "id": "det-span-2",
            "class_index": 1,
            "confidence": 0.87,
            "polygon": [[1.0, 82.0], [22.0, 82.0], [22.0, 96.0], [1.0, 96.0]],
        }],
    }
    summary = associate_asset_detections(asset_payload, catalog)
    assert summary["matched"] == 2 and summary["ambiguous"] == 0
    assert {d["module_id"] for d in asset_payload["detections"]} == {"MOD-L", "MOD-R"}
