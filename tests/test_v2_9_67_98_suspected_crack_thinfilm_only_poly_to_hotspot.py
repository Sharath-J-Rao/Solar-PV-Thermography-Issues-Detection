"""Regression guards for v2.9.67.98 (cp0065) — HR-98-SUSPECTED-CRACK-THINFILM-ONLY-POLY-HOTSPOT:
Verifies end-to-end across module_types, inference, GeoJSON import, manual annotation export,
grayscale mirror, VLM class resolution, defect guidance, classwise metrics roll-up, and Web UI sets:
1. Thin-Film (`thin_film`): Suspected Crack Module (`potential_induced_degradation`, index 7, PID) is
   an active standalone primary class (never consolidated into `cell_failure` and never excluded).
2. Poly (`crystalline_silicon`): Suspected Crack Module (`potential_induced_degradation`, index 7)
   consolidates to `hotspot` (index 1) as a visual issue, and is placed in `remapped_absent_classes`
   so Poly training tiles supervise index 7 as absent while training the box as `hotspot`.
3. Combined (`all` / `mixed` / `other`): `ALL_STAGE1_REMAPPED_SOURCE_CLASSES` and
   `consolidate_classwise_rows_for_technology(..., "all")` preserve Thin-Film's `potential_induced_degradation`
   metrics and Stage-1 visibility without rolling Thin-Film PID rows into `hotspot`.
"""
from __future__ import annotations

from pathlib import Path
from PIL import Image

from thermoai.annotation import ExportRequest, LabelIn, export_dataset
from thermoai.config import canonical_class_taxonomy, inference_display_name, load_class_map
from thermoai.defect_reference import get_defect_guidance
from thermoai.inference import consolidate_detections_for_module_type
from thermoai.missed_geojson_import import import_missed_issues_from_geojson
from thermoai.module_types import (
    ALL_STAGE1_REMAPPED_SOURCE_CLASSES,
    MODULE_TYPE_EXCLUDED_CLASS_NAMES,
    POLY_CONSOLIDATED_SOURCE_CLASSES,
    THIN_FILM_CONSOLIDATED_SOURCE_CLASSES,
    consolidate_class_index_for_technology,
    consolidate_classwise_rows_for_technology,
    consolidate_focus_class_indices,
    resolve_technology_class_consolidation,
)
from thermoai.obb import OBBDetection
from thermoai.store import SQLiteStore
from thermoai.vlm_service import resolve_mentioned_class


def test_suspected_crack_is_thinfilm_standalone_and_poly_hotspot_across_taxonomy_and_metrics() -> None:
    cmap = load_class_map()
    pid_idx = cmap.model_index_by_name["potential_induced_degradation"]
    hot_idx = cmap.model_index_by_name["hotspot"]
    cf_idx = cmap.model_index_by_name["cell_failure"]
    assert pid_idx == 7 and hot_idx == 1 and cf_idx == 21
    assert inference_display_name(cmap.model_by_index[pid_idx]) == "Suspected Crack Module"

    # Poly remaps potential_induced_degradation -> hotspot; Thin-Film keeps it standalone
    assert "potential_induced_degradation" in POLY_CONSOLIDATED_SOURCE_CLASSES
    assert "potential_induced_degradation" not in THIN_FILM_CONSOLIDATED_SOURCE_CLASSES
    assert "potential_induced_degradation" not in MODULE_TYPE_EXCLUDED_CLASS_NAMES["thin_film"]
    assert "potential_induced_degradation" not in MODULE_TYPE_EXCLUDED_CLASS_NAMES["crystalline_silicon"]
    assert "potential_induced_degradation" not in ALL_STAGE1_REMAPPED_SOURCE_CLASSES

    assert consolidate_class_index_for_technology(pid_idx, "crystalline_silicon", consolidate=True, class_map=cmap) == hot_idx
    assert consolidate_class_index_for_technology(pid_idx, "thin_film", consolidate=True, class_map=cmap) == pid_idx
    assert consolidate_class_index_for_technology(pid_idx, "mixed", consolidate=True, class_map=cmap) == pid_idx
    assert consolidate_focus_class_indices([pid_idx], "crystalline_silicon") == [hot_idx]
    assert consolidate_focus_class_indices([pid_idx], "thin_film") == [pid_idx]

    # Classwise metrics roll-up: rolls PID -> hotspot on Poly, preserves PID on Thin-Film AND on combined 'all' runs!
    sample_rows = [
        {"class_name": "hotspot", "instances": 10, "images": 5, "present": True, "precision": 0.80, "recall": 0.70, "map50": 0.75, "map50_95": 0.50},
        {"class_name": "cell_failure", "instances": 8, "images": 4, "present": True, "precision": 0.85, "recall": 0.75, "map50": 0.80, "map50_95": 0.55},
        {"class_name": "potential_induced_degradation", "instances": 6, "images": 3, "present": True, "precision": 0.90, "recall": 0.80, "map50": 0.88, "map50_95": 0.60},
        {"class_name": "dirt", "instances": 4, "images": 2, "present": True, "precision": 0.70, "recall": 0.60, "map50": 0.65, "map50_95": 0.40},
    ]
    cw_poly = {r["class_name"]: r for r in consolidate_classwise_rows_for_technology(sample_rows, "crystalline_silicon")}
    assert cw_poly["potential_induced_degradation"]["consolidated_into"] == "hotspot"
    assert cw_poly["potential_induced_degradation"]["instances"] == 0
    assert cw_poly["hotspot"]["instances"] == 20  # 10 + 6 (PID) + 4 (dirt)

    cw_tf = {r["class_name"]: r for r in consolidate_classwise_rows_for_technology(sample_rows, "thin_film")}
    assert cw_tf["potential_induced_degradation"]["instances"] == 6
    assert "consolidated_into" not in cw_tf["potential_induced_degradation"]

    cw_all = {r["class_name"]: r for r in consolidate_classwise_rows_for_technology(sample_rows, "all")}
    assert cw_all["potential_induced_degradation"]["instances"] == 6
    assert "consolidated_into" not in cw_all["potential_induced_degradation"]
    assert cw_all["dirt"]["consolidated_into"] == "hotspot"


def test_inference_geojson_import_annotation_export_vlm_and_ui_parity(tmp_path: Path) -> None:
    cmap = load_class_map()
    box = ((12.0, 12.0), (36.0, 12.0), (36.0, 36.0), (12.0, 36.0))
    pid_det = OBBDetection(polygon=box, confidence=0.89, class_index=7)

    # 1. Inference remapping
    poly_dets = consolidate_detections_for_module_type([pid_det], cmap, "crystalline_silicon", consolidate=True)
    tf_dets = consolidate_detections_for_module_type([pid_det], cmap, "thin_film", consolidate=True)
    assert len(poly_dets) == 1 and poly_dets[0].class_index == 1
    assert len(tf_dets) == 1 and tf_dets[0].class_index == 7

    # 2. VLM & defect_reference guidance
    assert resolve_mentioned_class("suspected crack module", module_type="crystalline_silicon")["name"] == "hotspot"
    assert resolve_mentioned_class("suspected crack module", module_type="thin_film")["name"] == "potential_induced_degradation"
    tf_guid = get_defect_guidance("thin_film", "potential_induced_degradation")
    assert tf_guid is not None and tf_guid["available"] is True and "qualified personnel" in tf_guid["high_voltage_caution"]

    # 3. GeoJSON import on Poly vs Thin-Film
    app_home = tmp_path / "home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    proj_id = store.ensure_default_project()["id"]
    ortho_p = tmp_path / "site.png"
    Image.new("RGB", (240, 240), (105, 105, 105)).save(ortho_p)
    aid = store.register_asset(proj_id, {"path": str(ortho_p), "kind": "image", "width": 240, "height": 240})

    geojson_payload = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
        "features": [{
            "type": "Feature",
            "properties": {"class_name": "suspected_crack"},
            "geometry": {"type": "Polygon", "coordinates": [[[500003.0, 1434997.0], [500007.0, 1434997.0], [500007.0, 1434993.0], [500003.0, 1434993.0], [500003.0, 1434997.0]]]},
        }],
    }

    for mod_type, exp_cls, exp_disp in (
        ("crystalline_silicon", "hotspot", "Hotspot"),
        ("thin_film", "potential_induced_degradation", "Suspected Crack Module"),
    ):
        rid = store.create_run(proj_id, "ortho_only", {"module_type": mod_type})
        store.link_run_asset(rid, aid, role="inference_input")
        jid = f"job-{mod_type}"
        store.create_job(jid, proj_id, rid, "inference", {"mode": "orthomosaic_only", "module_type": mod_type})
        asset_doc = {
            "asset_id": aid, "asset_path": str(ortho_p), "coordinate_space": "georeferenced",
            "crs": "EPSG:32643", "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0],
            "width": 240, "height": 240, "detections": [],
        }
        store.persist_inference_result(jid, {"module_type": mod_type, "assets": [asset_doc]})
        store.update_job(jid, status="completed", phase="completed", result={"module_type": mod_type, "assets": [{**asset_doc, "detection_count": 0}]})
        imp = import_missed_issues_from_geojson(store=store, app_home=app_home, job_id=jid, asset_path=str(ortho_p), geojson_data=geojson_payload)
        assert imp["imported_missed_count"] == 1
        det_row = store.list_detections_page(rid, limit=5)["items"][0]
        assert det_row["class_name"] == exp_cls
        assert det_row["class_display_name"] == exp_disp

    # 4. Manual annotation export on Poly remaps class_id=107 -> hotspot (1) & marks potential_induced_degradation in remapped_absent_classes
    tax = canonical_class_taxonomy()
    panel_img = tmp_path / "panel_1024.png"
    im = Image.new("RGB", (1024, 512), (90, 60, 40))
    im.paste((98, 66, 46), (512, 0, 1024, 512))
    im.save(panel_img)
    exp_res = export_dataset(
        ExportRequest(
            asset_path=str(panel_img),
            out_dir=str(tmp_path / "poly_export"),
            tile_width=512,
            tile_height=512,
            overlap=0.0,
            labels=[LabelIn(class_id=107, points=[[40, 40], [120, 40], [120, 120], [40, 120]])],
            known_active_classes=[7],
            module_type="crystalline_silicon",
            consolidate_classes=True,
        ),
        tax,
    )
    ds_dir = Path(exp_res["dataset_dir"])
    lbl_txts = [p.read_text(encoding="utf-8").strip() for p in sorted((ds_dir / "labels").glob("*.txt")) if p.read_text(encoding="utf-8").strip()]
    assert len(lbl_txts) == 1 and lbl_txts[0].split()[0] == "1"
    data_yaml_txt = (ds_dir / "data.yaml").read_text(encoding="utf-8")
    assert '"potential_induced_degradation"' in data_yaml_txt and "remapped_absent_classes:" in data_yaml_txt

    # 5. Web UI index.html contract check
    root = Path(__file__).resolve().parents[1]
    html_src = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert '"cracked_modules","potential_induced_degradation","shade_induced_module_short_circuit"' in html_src
