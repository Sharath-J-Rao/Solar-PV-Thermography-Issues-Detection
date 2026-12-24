"""Regression tests for SolarPV v2.9.59:
1. All 4 positional Thin-Film cell-hot classes (36..39: full/partial interior & edge cell hot)
   remap to `cell_failure` (index 21) across module_types, inference, GeoJSON import, and VLM class resolution.
2. Suspected Crack Module / PID (`potential_induced_degradation`, index 7) is strictly NOT consolidated
   in Thin-Film or Poly, and `"suspected_crack"` / `"suspected crack"` resolves strictly to `potential_induced_degradation` (never `cracked_modules`).
3. Backup restore purges unconsumed `vlm_pending_actions` tokens so stale VLM tokens cannot execute post-restore.
4. Deployment preflight (`run_preflight`) passes version consistency and tree integrity across the repository.
"""
from __future__ import annotations

import uuid
from pathlib import Path

from PIL import Image


def test_thinfilm_positional_cell_hot_remap_to_cell_failure_and_pid_suspected_crack_excluded(tmp_path: Path) -> None:
    from thermoai.config import inference_display_name, load_class_map
    from thermoai.inference import consolidate_detections_for_module_type
    from thermoai.missed_geojson_import import import_missed_issues_from_geojson
    from thermoai.module_types import (
        POLY_CONSOLIDATED_SOURCE_CLASSES,
        THIN_FILM_CONSOLIDATED_SOURCE_CLASSES,
        resolve_technology_class_consolidation,
    )
    from thermoai.obb import OBBDetection
    from thermoai.store import SQLiteStore
    from thermoai.vlm_service import resolve_mentioned_class

    cmap = load_class_map()

    # 1. All 4 positional thin-film cell-hot classes are in THIN_FILM_CONSOLIDATED_SOURCE_CLASSES
    for pos_name in (
        "full_interior_cell_hot",
        "partial_interior_cell_hot",
        "full_edge_cell_hot",
        "partial_edge_cell_hot",
    ):
        assert pos_name in THIN_FILM_CONSOLIDATED_SOURCE_CLASSES

    # 2. Suspected Crack Module / PID (potential_induced_degradation, index 7) is Thin-Film only (standalone in Thin-Film, consolidated to hotspot in Poly)!
    assert "potential_induced_degradation" not in THIN_FILM_CONSOLIDATED_SOURCE_CLASSES
    assert "potential_induced_degradation" in POLY_CONSOLIDATED_SOURCE_CLASSES
    tf_target, tf_sources = resolve_technology_class_consolidation("thin_film")
    poly_target, poly_sources = resolve_technology_class_consolidation("crystalline_silicon")
    assert tf_target == "cell_failure" and "potential_induced_degradation" not in tf_sources
    assert poly_target == "hotspot" and "potential_induced_degradation" in poly_sources

    # 3. Inference remaps 36..39 -> cell_failure (21) on thin_film while keeping PID (7) untouched as index 7!
    dets_in = [
        OBBDetection(((10, 10), (30, 10), (30, 30), (10, 30)), 0.90, cmap.model_index_by_name[nm])
        for nm in (
            "full_interior_cell_hot",
            "partial_interior_cell_hot",
            "full_edge_cell_hot",
            "partial_edge_cell_hot",
            "potential_induced_degradation",
        )
    ]
    tf_dets_out = consolidate_detections_for_module_type(dets_in, cmap, "thin_film", consolidate=True)
    assert [d.class_index for d in tf_dets_out] == [21, 21, 21, 21, 7]
    assert inference_display_name(cmap.model_by_index[7]) == "Suspected Crack Module"

    poly_pid_out = consolidate_detections_for_module_type([dets_in[-1]], cmap, "crystalline_silicon", consolidate=True)
    assert len(poly_pid_out) == 1 and poly_pid_out[0].class_index == cmap.model_index_by_name["hotspot"]

    # 4. VLM class resolver maps "partial interior cell hot" -> cell_failure on thin_film,
    #    keeps "suspected crack" / "pid" as potential_induced_degradation (index 7) on thin_film, and maps to hotspot on Poly!
    vlm_pos = resolve_mentioned_class("this is partial interior cell hot", module_type="thin_film")
    assert vlm_pos is not None and vlm_pos["name"] == "cell_failure"
    for pid_phrase in ("this is suspected crack", "suspected crack module", "this is pid"):
        resolved_tf = resolve_mentioned_class(pid_phrase, module_type="thin_film")
        assert resolved_tf is not None and resolved_tf["name"] == "potential_induced_degradation"
        resolved_poly = resolve_mentioned_class(pid_phrase, module_type="crystalline_silicon")
        assert resolved_poly is not None and resolved_poly["name"] == "hotspot"

    # 5. GeoJSON missed-issue importer on Thin-Film maps partial_interior_cell_hot -> cell_failure
    #    and keeps Suspected Crack / PID as potential_induced_degradation (display: Suspected Crack Module)!
    app_home = tmp_path / "home_54"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]
    ortho_p = tmp_path / "tf54.png"
    Image.new("RGB", (300, 300), (110, 110, 110)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 300, "height": 300})
    rid = store.create_run(pid, "ortho_only", {"module_type": "thin_film"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-tf-54"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "thin_film"})
    asset_doc = {
        "asset_id": aid, "asset_path": str(ortho_p), "coordinate_space": "georeferenced",
        "crs": "EPSG:32643", "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0],
        "width": 300, "height": 300, "detections": [],
    }
    store.persist_inference_result(jid, {"module_type": "thin_film", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "thin_film", "assets": [{**asset_doc, "detection_count": 0}]})

    imp = import_missed_issues_from_geojson(
        store=store,
        app_home=app_home,
        job_id=jid,
        asset_path=str(ortho_p),
        geojson_data={
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
            "features": [
                {
                    "type": "Feature",
                    "properties": {"class_name": "partial_interior_cell_hot"},
                    "geometry": {"type": "Polygon", "coordinates": [[[500002.0, 1434998.0], [500005.0, 1434998.0], [500005.0, 1434995.0], [500002.0, 1434995.0], [500002.0, 1434998.0]]]},
                },
                {
                    "type": "Feature",
                    "properties": {"class_name": "suspected_crack"},
                    "geometry": {"type": "Polygon", "coordinates": [[[500012.0, 1434998.0], [500015.0, 1434998.0], [500015.0, 1434995.0], [500012.0, 1434995.0], [500012.0, 1434998.0]]]},
                },
            ],
        },
    )
    assert imp["imported_missed_count"] == 2
    items = store.list_detections_page(rid, limit=10)["items"]
    names_imported = sorted(d["class_name"] for d in items)
    assert names_imported == ["cell_failure", "potential_induced_degradation"]
    pid_item = next(d for d in items if d["class_name"] == "potential_induced_degradation")
    assert pid_item["class_display_name"] == "Suspected Crack Module"


def test_backup_restore_purges_stale_vlm_pending_action_tokens_and_preflight_passes(tmp_path: Path) -> None:
    from thermoai.backup import create_backup_file, restore_backup_file
    from thermoai.deployment import run_preflight
    from thermoai.store import SQLiteStore
    from thermoai.vlm_review import VLMReviewLedger
    from thermoai.vlm_service import consume_vlm_pending_action, stage_vlm_pending_action

    home = tmp_path / "app_home"
    home.mkdir(parents=True)
    store = SQLiteStore(home / "data" / "app.sqlite3")
    store.ensure_default_project()
    ledger = VLMReviewLedger(home / "vlm_review_proposals.sqlite3")
    conv_id = str(uuid.uuid4())

    # Stage an unconsumed VLM action BEFORE backup
    staged = stage_vlm_pending_action(
        ledger.path,
        conversation_id=conv_id,
        tool="review_detection",
        summary="Confirm det-1",
        arguments={"job_id": "j1", "detection_id": "det-1", "status": "confirmed"},
    )
    dest_zip = tmp_path / "test_backup_54.zip"
    backup_zip_path = create_backup_file(store, home, dest_zip)
    try:
        restore_res = restore_backup_file(store, home, backup_zip_path)
    finally:
        Path(backup_zip_path).unlink(missing_ok=True)
    assert restore_res["restored"] is True
    # Stale VLM pending action token from pre-restore snapshot MUST be purged on restore!
    assert consume_vlm_pending_action(ledger.path, token=staged["token"], conversation_id=conv_id) is None

    # Verify deployment preflight passes version_consistency & application_tree checks
    repo_root = Path(__file__).resolve().parents[1]
    preflight = run_preflight(repo_root, tmp_path / "preflight_home", skip_pip_check=True)
    by_name = {c["name"]: c for c in preflight["checks"]}
    assert by_name["application_tree"]["status"] == "passed"
    assert by_name["version_consistency"]["status"] == "passed", by_name["version_consistency"]
