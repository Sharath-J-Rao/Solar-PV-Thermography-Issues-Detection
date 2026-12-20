"""Regression tests for SolarPV v2.9.59:
- Make Data BigTIFF (.btf) batch pair discovery & strict FeatureCollection JSON pairing (ignoring non-GeoJSON list JSONs)
- Fast stat-cached single-pass OBB label validation & image-mode inspection (accepting valid convex OBBs, rejecting self-intersecting bowties)
- Email delivery GeoJSON excluding reviewer-rejected false positives across inline and SQLite-hydrated jobs
- Label Inspector self-crossing bowtie rejection in Python & JS UI + .webp/.btf extension support
- Retention deduplicated _collect_referenced_top_entries upload preservation & cleanup.
"""
from __future__ import annotations

import json
from pathlib import Path
from PIL import Image
from pyproj import CRS


def test_makedata_bigtiff_discovery_and_strict_featurecollection_json_pairing(tmp_path: Path) -> None:
    from thermoai import __version__
    from thermoai.dataset_builder import discover_orthomosaic_geojson_pairs

    assert __version__ == "2.9.67.22"

    src_root = tmp_path / "sources"
    site_dir = src_root / "poly" / "site_alpha"
    site_dir.mkdir(parents=True)
    btf_file = site_dir / "plant_ortho.btf"
    btf_file.write_bytes(b"II+\x00\x08\x00\x00\x00fake-bigtiff")

    # A stray JSON array (e.g. telemetry or raw list) must NOT be mistaken for a FeatureCollection
    (site_dir / "camera_telemetry.json").write_text(
        json.dumps([{"frame": 1, "geometry": {"type": "Point", "coordinates": [0, 0]}}]),
        encoding="utf-8",
    )
    fc_file = site_dir / "plant_ortho_issues.json"
    fc_file.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {"class_name": "hotspot", "class_id": 101},
                "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]},
            }],
        }),
        encoding="utf-8",
    )

    out_dir = tmp_path / "output_datasets"
    found = discover_orthomosaic_geojson_pairs(src_root, exclude_root=out_dir)
    assert len(found["pairs"]) == 1
    assert Path(found["pairs"][0]["tif_path"]).name == "plant_ortho.btf"
    assert Path(found["pairs"][0]["geojson_path"]).name == "plant_ortho_issues.json"
    assert found["skipped_folders"] == []


def test_fast_obb_validation_cache_and_bowtie_rejection(tmp_path: Path) -> None:
    from thermoai.training import (
        TrainingDataError,
        _inspect_training_image_modes,
        _validate_and_count_single_obb_label,
        _validate_obb_labels,
    )

    good_lbl = tmp_path / "good.txt"
    good_lbl.write_text(
        "1 0.10 0.10 0.30 0.12 0.28 0.32 0.08 0.30\n"
        "5 0.40 0.40 0.80 0.40 0.80 0.55 0.40 0.55\n"
        "1 0.50 0.10 0.60 0.10 0.60 0.20 0.50 0.20\n",
        encoding="utf-8",
    )
    labelled, missing = _validate_obb_labels([good_lbl, tmp_path / "absent.txt"], 41, tmp_path / "data.yaml")
    assert labelled == 1 and missing == 1
    st = good_lbl.stat()
    counts = dict(_validate_and_count_single_obb_label(str(good_lbl), int(st.st_mtime_ns), int(st.st_size), 41))
    assert counts == {1: 2, 5: 1}

    # Asymmetric bowtie (non-zero shoelace difference, but self-crossing edges) MUST be rejected!
    bowtie_lbl = tmp_path / "bowtie.txt"
    bowtie_lbl.write_text("1 0.10 0.10 0.60 0.50 0.60 0.10 0.10 0.30\n", encoding="utf-8")
    try:
        _validate_obb_labels([bowtie_lbl], 41, tmp_path / "data.yaml")
        raise AssertionError("Expected TrainingDataError for self-intersecting bowtie OBB")
    except TrainingDataError:
        pass

    img_rgb = tmp_path / "rgb.png"
    img_gray = tmp_path / "gray.tif"
    Image.new("RGB", (32, 32), (100, 120, 140)).save(img_rgb)
    Image.new("I;16", (32, 32), 31000).save(img_gray)
    modes = _inspect_training_image_modes([img_rgb, img_gray])
    assert modes == {"color": 1, "grayscale": 1}


def test_email_enqueue_excludes_rejected_and_excluded_detections(tmp_path: Path) -> None:
    import sqlite3
    from thermoai import email_delivery as mail
    from thermoai.store import SQLiteStore

    home = tmp_path / "app_home"
    home.mkdir()
    store = SQLiteStore(home / "app.sqlite3")
    proj = store.ensure_default_project()
    pid = proj["id"]

    ortho_p = tmp_path / "plant.tif"
    ortho_p.write_bytes(b"fake-ortho")
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "raster", "width": 500, "height": 500})
    jid = "job-email-rej-43"
    rid = store.create_inference_run_job_if_idle(jid, pid, "ortho_only", None, {"mode": "orthomosaic_only"})
    store.link_run_asset(rid, aid, role="inference_input")

    wkt_utm32 = CRS.from_epsg(32632).to_wkt()
    res_doc = {
        "assets": [{
            "asset_id": aid,
            "asset_path": str(ortho_p),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:32632",
            "crs_wkt": wkt_utm32,
            "transform": [0.05, 0.0, 500000.0, 0.0, -0.05, 5000000.0],
            "width": 500,
            "height": 500,
            "measurement_state": "radiometric_calibrated",
            "detections": [
                {"id": "d-keep", "class_index": 1, "class_id": 101, "confidence": 0.91, "review_status": "confirmed", "polygon": [[10.0, 10.0], [30.0, 10.0], [30.0, 30.0], [10.0, 30.0]]},
                {"id": "d-rej", "class_index": 1, "class_id": 101, "confidence": 0.64, "review_status": "rejected", "polygon": [[50.0, 50.0], [70.0, 50.0], [70.0, 70.0], [50.0, 70.0]]},
                {"id": "d-excl", "class_index": 1, "class_id": 101, "confidence": 0.55, "review_status": "needs_review", "polygon": [[90.0, 90.0], [110.0, 90.0], [110.0, 110.0], [90.0, 110.0]]},
            ],
        }]
    }
    store.persist_inference_result(jid, res_doc)
    store.set_detection_excluded("d-excl", True)
    compacted_doc = {
        **res_doc,
        "detections_compacted": True,
        "assets": [{k: v for k, v in res_doc["assets"][0].items() if k != "detections"}],
    }
    store.update_job(jid, status="completed", phase="completed", result=compacted_doc)

    delivery_id = mail.enqueue(home, jid, compacted_doc, manual=True, project_id=pid, store=store, run_id=rid)
    with sqlite3.connect(home / "email_outbox.sqlite3") as db:
        raw_payload = db.execute("SELECT payload FROM deliveries WHERE id=?", (delivery_id,)).fetchone()[0]
    emailed_fc = json.loads(raw_payload.decode("utf-8"))
    exported_ids = [f["id"] for f in emailed_fc["features"]]
    assert exported_ids == ["d-keep"], f"Expected only d-keep in emailed GeoJSON, got {exported_ids}"


def test_label_inspector_bowtie_guard_and_retention_dedup_walker(tmp_path: Path) -> None:
    from thermoai.labelinspector import IMG_EXTS, parse_label_text
    from thermoai.retention import _collect_referenced_top_entries
    from thermoai.ui import render_ui_html

    assert ".webp" in IMG_EXTS and ".btf" in IMG_EXTS
    boxes_ok, errs_ok = parse_label_text("0 0.1 0.1 0.5 0.1 0.5 0.4 0.1 0.4\n", nc=41)
    assert len(boxes_ok) == 1 and not errs_ok

    boxes_bad, errs_bad = parse_label_text("0 0.10 0.10 0.60 0.50 0.60 0.10 0.10 0.30\n", nc=41)
    assert len(boxes_bad) == 0 and len(errs_bad) == 1 and "self-intersecting" in errs_bad[0]

    up_root = (tmp_path / "uploads" / "complete").resolve()
    up_root.mkdir(parents=True)
    f_ref = up_root / ("a" * 32 + "_site.tif")
    f_ref.write_bytes(b"tif")
    refs, preserve_all = _collect_referenced_top_entries(
        [{"request": {"asset_path": str(f_ref)}, "detections": [{"polygon": [[0, 0]]}]}],
        up_root,
        tmp_path,
    )
    assert f_ref.name in refs and preserve_all is False

    render_ui_html.cache_clear()
    html = render_ui_html()
    assert "self-intersecting polygon corners" in html
    assert f"v{__version__}" in html
