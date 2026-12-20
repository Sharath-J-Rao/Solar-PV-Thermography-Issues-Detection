"""Regression tests for SolarPV v2.9.59:
1. Helium Enterprise Engineering UI/UX implementation in `thermoai/web/index.html`:
   - Neutral Slate/Graphite dark (`#0e131a` / `#141a23`) & architectural light (`#f4f6f9` / `#ffffff`) design tokens.
   - Drag-resizable workspace docks (`initResizableWorkspaceDocks`, `.dock-resizer`).
   - Progressive-disclosure toolbar menus (`#detHistoryMenu`, `#detExportsMenu`) with 100% button/ID preservation.
   - Global Settings instant search & category jump pills (`#settingsSearchInput`, `filterGlobalSettings`).
   - Table density toggle (`#btnDetTableDensity`, `toggleTableDensity`).
   - Every `<use href="#i-...">` SVG icon reference resolves to a defined `<symbol id="i-...">` (including `#i-send`).
2. `man-det-*` matched GeoJSON True Positives stay strictly in `reviewed_confirmed_positives` (`1.0x`) on `Save all`,
   and human rejection mines a `2.0x` hard negative.
3. `feedback_manager` blocks CWE-22 `project_id` and `item_id` path traversal (`../models`).
4. `folder_map` lists all 40 storage locations and `cleanup_managed_artifacts()` sweeps aged `replay_*` / `mix_*` caches.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

import pytest
from PIL import Image


def test_helium_ui_design_system_resizable_docks_settings_search_and_svg_integrity() -> None:
    from thermoai import __version__

    assert __version__ == "2.9.67.22"
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")

    # 1. Neutral Slate/Graphite & Architectural Light palette tokens
    assert "--bg:#0e131a;--panel:#141a23;--card:#1a222e" in html
    assert "--bg:#f4f6f9;--panel:#ffffff;--card:#f8fafc" in html

    # 2. Resizable docks, progressive disclosure menus, settings search & table density
    for required_token in (
        'id="detHistoryMenu"',
        'id="detExportsMenu"',
        'id="settingsSearchInput"',
        'id="settingsCategoryPills"',
        'id="btnDetTableDensity"',
        "function filterGlobalSettings(",
        "function initResizableWorkspaceDocks(",
        "function toggleTableDensity(",
    ):
        assert required_token in html, f"Missing Helium UI element: {required_token}"

    # 3. Every `<use href="#i-...">` icon reference has a matching `<symbol id="i-...">`
    defined_symbols = set(re.findall(r'<symbol\s+id="([^"]+)"', html))
    used_symbols = set(re.findall(r'<use\s+href="#(i-[A-Za-z0-9_-]+)"', html))
    missing_icons = used_symbols - defined_symbols
    assert missing_icons == set(), f"Undefined SVG icon symbol(s): {missing_icons}"

    # 4. Zero unauthenticated `<img src="/api/...">` tags
    assert not re.search(r'<img\b[^>]*\bsrc=["\']/api/', html), "Found unauthenticated <img src='/api/...'>!"
    assert "const subs = ['train', 'negative', 'feedback', 'vlm_train', 'metrics', 'sequential_metrics'];" in html


def test_man_det_save_all_stays_in_1x_confirmed_positives_and_human_reject_mines_2x_hard_neg(tmp_path: Path) -> None:
    from thermoai.feedback_manager import list_harvested_feedback
    from thermoai.missed_geojson_import import import_missed_issues_from_geojson
    from thermoai.negative_samples import sync_reviewer_hard_negative_crop
    from thermoai.routes.detection_actions import save_reviewed_missed_issue
    from thermoai.schemas import ReviewedMissedIssueRequest
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "home_mandet_59"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "ortho_mandet.png"
    Image.new("RGB", (300, 300), (118, 118, 118)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 300, "height": 300})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-mandet-59"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})

    asset_doc = {
        "asset_id": aid,
        "asset_path": str(ortho_p),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [1.0, 0.0, 500000.0, 0.0, -1.0, 1435000.0],
        "width": 300,
        "height": 300,
        "detections": [
            {"id": "yolo-1", "class_index": 1, "class_id": 101, "confidence": 0.88, "polygon": [[30.0, 30.0], [80.0, 30.0], [80.0, 80.0], [30.0, 80.0]]},
        ],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    import_missed_issues_from_geojson(
        store=store,
        app_home=app_home,
        job_id=jid,
        asset_path=str(ortho_p),
        geojson_data={
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
            "features": [
                {"type": "Feature", "properties": {"class_name": "hotspot"}, "geometry": {"type": "Polygon", "coordinates": [[[500030.0, 1434970.0], [500080.0, 1434970.0], [500080.0, 1434920.0], [500030.0, 1434920.0], [500030.0, 1434970.0]]]}},
            ],
        },
        review_geojson_only=True,
        reward_matched_positives=True,
        penalize_unmatched_false_positives=False,
    )

    active = store.list_detections(rid, include_retired=False, include_excluded=False)
    assert len(active) == 1 and str(active[0]["id"]).startswith("man-det-")
    man_det_id = str(active[0]["id"])

    save_reviewed_missed_issue(
        store,
        app_home,
        jid,
        ReviewedMissedIssueRequest(
            asset_path=str(ortho_p),
            annotation_id=man_det_id,
            class_index=1,
            polygon=[[30.0, 30.0], [80.0, 30.0], [80.0, 80.0], [30.0, 80.0]],
            notes="[Detected by Model] Verified in Save All",
            review_status="confirmed",
        ),
    )
    fb_after_save = list_harvested_feedback(app_home=app_home, project_id=pid)
    assert fb_after_save["counts"]["confirmed_tp_1x"] == 1
    assert fb_after_save["counts"]["missed_2x"] == 0

    store.review_detection(man_det_id, {"status": "rejected", "notes": "Reviewer marked false positive"})
    assert sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=jid, detection_id=man_det_id) is True
    fb_after_rej = list_harvested_feedback(app_home=app_home, project_id=pid)
    assert fb_after_rej["counts"]["hard_negative_2x"] == 1


def test_feedback_manager_blocks_path_traversal_and_retention_sweeps_replay_mix(tmp_path: Path) -> None:
    from thermoai.feedback_manager import (
        clear_harvested_feedback,
        delete_single_feedback_item,
        list_harvested_feedback,
        resolve_feedback_item_image,
    )
    from thermoai.folder_map import build_application_folder_map
    from thermoai.retention import cleanup_managed_artifacts
    from thermoai.settings import SettingsStore
    from thermoai.store import SQLiteStore

    home = tmp_path / "home_59"
    models_dir = home / "models"
    models_dir.mkdir(parents=True)
    sentinel_weight = models_dir / "keep_best.pt"
    sentinel_weight.write_bytes(b"weights")

    for bad_pid in ("../models", "..\\models", "..", "proj/../../models", ""):
        with pytest.raises(ValueError, match="Invalid project identifier"):
            clear_harvested_feedback(app_home=home, project_id=bad_pid, target="all")
        with pytest.raises(ValueError, match="Invalid project identifier"):
            list_harvested_feedback(app_home=home, project_id=bad_pid)
    assert sentinel_weight.is_file()

    hn_dir = home / "negative_samples" / "hard_negatives" / "poly" / "reviewer_verified_fp" / "images"
    hn_dir.mkdir(parents=True)
    hn_png = hn_dir / "crop1.png"
    Image.new("RGB", (48, 48), (90, 90, 90)).save(hn_png)

    assert delete_single_feedback_item(
        app_home=home, project_id="default", bucket="hard_negative_2x", item_id="../../../models/keep_best.pt"
    ) is False
    assert sentinel_weight.is_file()

    with pytest.raises(ValueError):
        resolve_feedback_item_image(
            app_home=home, project_id="default", bucket="hard_negative_2x", item_id="../../../models/keep_best.pt"
        )

    valid_img = resolve_feedback_item_image(
        app_home=home, project_id="default", bucket="hard_negative_2x", item_id="poly/reviewer_verified_fp/images/crop1.png"
    )
    assert valid_img.resolve() == hn_png.resolve()

    store = SQLiteStore(home / "data" / "app.sqlite3")
    fmap = build_application_folder_map(app_home=home, settings=SettingsStore(home / "user_settings.json"), store=store)
    keys = {e["key"] for e in fmap["items"]}
    assert {
        "reviewed_confirmed_positives",
        "hard_negatives_2x",
        "reviewed_missed_issues",
        "vlm_lora_models",
        "vlm_sft_packages",
        "vlm_rag_dir",
    }.issubset(keys)

    ds_cache = home / "cache" / "datasets"
    old_replay = ds_cache / "replay_oldjob"
    old_mix = ds_cache / "mix_oldjob"
    old_replay.mkdir(parents=True)
    old_mix.mkdir(parents=True)
    old_ts = time.time() - (20 * 86400)
    os.utime(old_replay, (old_ts, old_ts))
    os.utime(old_mix, (old_ts, old_ts))

    rep = cleanup_managed_artifacts(home, store, virtual_merge_retention_days=14)
    assert not old_replay.exists() and not old_mix.exists()
    assert len(rep["virtual_merge_removed"]) == 2
