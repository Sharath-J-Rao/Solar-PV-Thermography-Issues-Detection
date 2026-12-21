"""Behavioral & performance regression tests for v2.9.67.65 (cp0031):
- HR-65-POST-TILE-HANG-FIX: STRtree `coalesce_collinear_linear_anomalies` at conf=0.10 (1,500+ fragments < 1.5s)
  + unthrottled phase transitions in `InferenceJobRunner._job_update` + single-ortho fast export parity.
- HR-65-FAST-CANCEL: Immediate cooperative cancellation inside merging, stitching, geo-NMS, and ZIP export.
- HR-65-VAL-SPEEDUP-AND-CLEANUP: Post-use-only cleanup order in training & inference runners.
- HR-65-ISSUE-DUP-VALIDITY: Same ortho/site name with DIFFERENT issues is preserved (not falsely deduplicated/purged),
  while identical issues supersede & deduplicate cleanly.
"""
from __future__ import annotations

from pathlib import Path
import time

from PIL import Image

from thermoai.annotation import export_reviewed_missed_issues_batch, purge_reviewed_exports_for_asset
from thermoai.defect_stitching import stitch_tile_spanning_detections
from thermoai.geo_nms import GeoNMSConfig, geospatial_nms
from thermoai.hybrid_pipeline import coalesce_collinear_linear_anomalies
from thermoai.inference import InferenceCancelled
from thermoai.inference_job_runner import InferenceJobRunner
from thermoai.missed_geojson_import import compute_geojson_issues_sha256
from thermoai.obb import OBBDetection, deduplicate_tile_detections
from thermoai.store import SQLiteStore


def test_coalesce_collinear_linear_anomalies_strtree_speed_and_fast_cancel() -> None:
    """1,500 linear fragments at conf=0.10 must coalesce in <1.5s (not 30-50 min O(N^2)) and abort instantly on cancel."""
    dets = []
    for i in range(1500):
        x = float((i % 50) * 120)
        y = float((i // 50) * 120)
        dets.append(
            OBBDetection(
                polygon=((x, y), (x + 80.0, y), (x + 80.0, y + 12.0), (x, y + 12.0)),
                confidence=0.15,
                class_index=5,
                source_id=f"r0_c{i % 10}",
            )
        )
    dets.append(OBBDetection(polygon=((0.0, -50.0), (80.0, -50.0), (80.0, -38.0), (0.0, -38.0)), confidence=0.22, class_index=5, source_id="r0_c0"))
    dets.append(OBBDetection(polygon=((88.0, -50.0), (168.0, -50.0), (168.0, -38.0), (88.0, -38.0)), confidence=0.18, class_index=5, source_id="r0_c1"))

    t0 = time.perf_counter()
    out = coalesce_collinear_linear_anomalies(dets, conf_floor=0.10, conf_thresh=0.25)
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.5, f"STRtree coalesce took {elapsed:.2f}s on 1502 boxes (expected <1.5s)"
    assert any(d.stitch_method == "hybrid_pass2_collinear_linear_recovery" for d in out)

    def _abort_now() -> None:
        raise InferenceCancelled("cancelled mid-merge")

    for fn_call in (
        lambda: coalesce_collinear_linear_anomalies(dets, conf_floor=0.10, conf_thresh=0.25, cancel_check=_abort_now),
        lambda: deduplicate_tile_detections(dets, cancel_check=_abort_now),
        lambda: stitch_tile_spanning_detections(dets, cancel_check=_abort_now),
        lambda: geospatial_nms(
            [{"class_index": 5, "confidence": 0.8, "geo_polygon": [[0, 0], [5, 0], [5, 2], [0, 2]]} for _ in range(10)],
            config=GeoNMSConfig(),
            cancel_check=_abort_now,
        ),
    ):
        raised = False
        try:
            fn_call()
        except InferenceCancelled:
            raised = True
        assert raised, "Expected InferenceCancelled to propagate immediately from merging stage"


def test_job_update_never_drops_phase_transitions_within_1s(tmp_path: Path) -> None:
    """Phase changes (e.g. detecting_tiles -> merging -> export) within 10ms must ALWAYS persist to SQLite."""
    store = SQLiteStore(tmp_path / "phase_test.sqlite3")
    pid = store.ensure_default_project()["id"]
    rid = store.create_run(pid, "ortho_only", {"asset_path": "/tmp/a.tif"})
    jid = "job-phase-65"
    store.create_job(jid, pid, rid, "inference", {"asset_path": "/tmp/a.tif"})
    store.update_job(jid, status="running", phase="detecting_tiles", message="Starting")

    from thermoai.settings import SettingsStore
    runner = InferenceJobRunner(store=store, app_home=tmp_path, settings=SettingsStore(tmp_path / 'settings.json'))
    runner._job_update(jid, phase="detecting_tiles", message="Processed 231 of 231 orthomosaic tiles.")
    runner._job_update(jid, phase="merging", message="Merging duplicate OBB detections across overlapping tiles.")
    st_now = store.get_job_status(jid)
    assert st_now["phase"] == "merging"
    assert "Merging" in st_now["message"]


def test_issue_based_duplication_validity_preserves_different_issues_on_same_ortho(tmp_path: Path) -> None:
    """Same orthomosaic/site name with DIFFERENT issues must NOT purge or supersede each other; identical issues MUST."""
    app_home = tmp_path / "app_home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "issue_dup.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "Site_A_Ortho.png"
    Image.new("RGB", (1024, 1024), (100, 100, 100)).save(ortho_p)

    geo_set_1 = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"class_name": "hotspot"},
            "geometry": {"type": "Polygon", "coordinates": [[[10, 10], [40, 10], [40, 40], [10, 40], [10, 10]]]},
        }],
    }
    geo_set_2 = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"class_name": "diode_failure"},
            "geometry": {"type": "Polygon", "coordinates": [[[200, 200], [260, 200], [260, 260], [200, 260], [200, 200]]]},
        }],
    }
    sha1 = compute_geojson_issues_sha256(geojson_data=geo_set_1)
    sha2 = compute_geojson_issues_sha256(geojson_data=geo_set_2)
    assert sha1 and sha2 and sha1 != sha2
    assert sha1 == compute_geojson_issues_sha256(geojson_data=geo_set_1)

    missed_root = app_home / "reviewed_missed_issues" / pid
    export_reviewed_missed_issues_batch(
        asset_path=ortho_p,
        items=[{"annotation_id": "man-set1-aaaa1111", "class_index": 1, "training_polygon": [[10, 10], [40, 10], [40, 40], [10, 40]]}],
        output_root=missed_root, project_id=pid, job_id="job-1", identity_scope=f"issues_{sha1[:16]}", issues_sha256=sha1,
    )
    assert purge_reviewed_exports_for_asset(output_root=missed_root, asset_path=ortho_p, issues_sha256=sha2) == 0
    assert purge_reviewed_exports_for_asset(output_root=missed_root, asset_path=ortho_p, issues_sha256=sha1) == 1

    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 1024, "height": 1024})
    r1 = store.create_run(pid, "ortho_only", {"asset_path": str(ortho_p), "batch_id": "b1", "issues_sha256": sha1})
    store.link_run_asset(r1, aid, role="inference_input")
    store.create_job("job-b1", pid, r1, "inference", {"asset_path": str(ortho_p), "batch_id": "b1", "issues_sha256": sha1})
    store.update_job("job-b1", status="completed", phase="completed", message="Done")

    r2 = store.create_run(pid, "ortho_only", {"asset_path": str(ortho_p), "batch_id": "b2", "issues_sha256": sha2})
    store.link_run_asset(r2, aid, role="inference_input")
    store.create_job("job-b2", pid, r2, "inference", {"asset_path": str(ortho_p), "batch_id": "b2", "issues_sha256": sha2})
    store.update_job("job-b2", status="completed", phase="completed", message="Done")

    sup_diff = store.supersede_prior_batch_runs_for_asset(pid, ortho_p, keep_run_id=r2, keep_job_id="job-b2", issues_sha256=sha2)
    assert sup_diff["superseded_jobs"] == 0
    assert store.get_job_status("job-b1") is not None

    r3 = store.create_run(pid, "ortho_only", {"asset_path": str(ortho_p), "batch_id": "b3", "issues_sha256": sha1})
    store.link_run_asset(r3, aid, role="inference_input")
    store.create_job("job-b3", pid, r3, "inference", {"asset_path": str(ortho_p), "batch_id": "b3", "issues_sha256": sha1})
    store.update_job("job-b3", status="completed", phase="completed", message="Done")
    sup_same = store.supersede_prior_batch_runs_for_asset(pid, ortho_p, keep_run_id=r3, keep_job_id="job-b3", issues_sha256=sha1)
    assert sup_same["superseded_jobs"] == 1
    assert store.get_job_status("job-b1") is None
    assert store.get_job_status("job-b2") is not None


def test_post_use_training_cleanup_order_and_ui_stop_button() -> None:
    root = Path(__file__).resolve().parents[1]
    tjr_src = (root / "thermoai/training_job_runner.py").read_text(encoding="utf-8")
    idx_commit = tjr_src.index('store.update_job(training_job_id, status="completed"')
    idx_cleanup = tjr_src.index("cache_cleanup = cleanup_virtual_dataset_cache()", idx_commit - 100)
    assert idx_cleanup > idx_commit, "Virtual dataset cache cleanup must run strictly AFTER terminal job commit!"

    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert 'onClick: () => void cancelDetection(),' in html
    assert '" Stop"' in html
