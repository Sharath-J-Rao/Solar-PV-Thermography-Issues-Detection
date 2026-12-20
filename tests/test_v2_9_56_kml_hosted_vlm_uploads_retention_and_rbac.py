"""Regression tests for SolarPV v2.9.59 (Cycle 14–15 audit & completeness pass)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image


def test_kml_export_core_route_plugin_and_ui_wiring(tmp_path: Path) -> None:
    from thermoai import __version__
    from thermoai.export import ExportService
    from thermoai.inference import AssetInferenceResult
    from thermoai.obb import OBBDetection
    from thermoai.routes.detection_exports import build_router as build_exports_router
    from thermoai.routes.qgis_plugin import build_qgis_plugin_router
    from thermoai.schemas import GeoJSONExportRequest
    from thermoai.store import SQLiteStore

    assert __version__ == "2.9.67.22"
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert 'onclick="exportKML()"' in html
    assert "async function exportKML()" in html

    svc = ExportService()
    asset_res = AssetInferenceResult(
        asset_path=str(tmp_path / "ortho.tif"),
        source_type="orthomosaic",
        coordinate_space="georeferenced",
        status="ok",
        width=400,
        height=400,
        crs="EPSG:32643",
        transform=(0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0),
        tile_count=1,
        processed_tile_count=1,
        detections=[
            OBBDetection(((10.0, 10.0), (40.0, 10.0), (40.0, 50.0), (10.0, 50.0)), 0.92, 7, source_detection_id="pid-01"),
            OBBDetection(((80.0, 10.0), (140.0, 10.0), (140.0, 50.0), (80.0, 50.0)), 0.89, 10, source_detection_id="trk-02"),
        ],
    )
    kml_out_file = tmp_path / "exported.kml"
    exp_res = svc.export_kml(
        asset_res,
        crs="EPSG:32643",
        transform=(0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0),
        output_path=kml_out_file,
    )
    assert exp_res.format == "kml" and exp_res.feature_count == 2
    assert kml_out_file.is_file()

    ns = {"k": "http://www.opengis.net/kml/2.2"}
    xml_root = ET.fromstring(kml_out_file.read_text(encoding="utf-8"))
    placemarks = xml_root.findall(".//k:Placemark", ns)
    assert len(placemarks) == 2
    names = [pm.findtext("k:name", default="", namespaces=ns) for pm in placemarks]
    assert any("Suspected Crack Module" in n for n in names)
    assert any("Tracker Malfunction" in n for n in names)
    coords_txt = placemarks[0].findtext(".//k:coordinates", default="", namespaces=ns).strip()
    first_lon, first_lat, first_alt = [float(x) for x in coords_txt.split()[0].split(",")]
    assert 70.0 < first_lon < 85.0 and 10.0 < first_lat < 16.0 and first_alt == 0.0

    app_home = tmp_path / "app_home"
    app_home.mkdir(parents=True)
    store = SQLiteStore(app_home / "data" / "app.sqlite3")
    pid = store.ensure_default_project()["id"]
    ortho_p = tmp_path / "ortho56.png"
    Image.new("RGB", (300, 300), (110, 110, 110)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 300, "height": 300})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-kml-56"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    asset_doc = {
        "asset_id": aid,
        "asset_name": "ortho56.png",
        "asset_path": str(ortho_p),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0],
        "width": 300,
        "height": 300,
        "detections": [{
            "id": "det-kml-1",
            "class_index": 1,
            "class_id": 101,
            "confidence": 0.94,
            "t_max_c": 58.5,
            "delta_t_c": 14.2,
            "measurement_state": "radiometric_calibrated",
            "polygon": [[20.0, 20.0], [60.0, 20.0], [60.0, 60.0], [20.0, 60.0]],
        }],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    exp_router = build_exports_router(store=store, app_home=app_home, state=None)
    kml_ep = next(r.endpoint for r in exp_router.routes if r.path == "/api/v1/detect/{job_id}/export-kml")
    kml_payload = kml_ep(
        jid,
        GeoJSONExportRequest.model_validate({
            "assets": [{
                "asset_id": aid,
                "detections": [{
                    "id": "det-kml-1",
                    "class_index": 1,
                    "confidence": 0.94,
                    "polygon": [[20.0, 20.0], [60.0, 20.0], [60.0, 60.0], [20.0, 60.0]],
                }],
            }]
        }),
    )
    assert kml_payload["format"] == "kml" and kml_payload["feature_count"] == 1
    parsed_route_kml = ET.fromstring(kml_payload["kml"])
    ext_map = {
        d.attrib["name"]: d.findtext("k:value", default="", namespaces=ns)
        for d in parsed_route_kml.findall(".//k:Data", ns)
    }
    assert ext_map["detection_id"] == "det-kml-1"
    assert ext_map["delta_t_c"] == "14.2"

    exports_registered = store.list_project_records(pid, "exports")
    assert any(e.get("export_type") == "kml" for e in exports_registered)

    plug_router = build_qgis_plugin_router(
        store=store, app_home=app_home, upload_root=app_home / "uploads",
        hosted_data_root=None, run_detection_fn=lambda req: {},
    )
    plug_status_ep = next(r.endpoint for r in plug_router.routes if r.path == "/api/v1/plugin/jobs/{job_id}")
    assert plug_status_ep(jid)["kml_url"] == f"/api/v1/plugin/jobs/{jid}/kml"


def test_hosted_copilot_disabled_ui_vlm_attachment_isolation_and_rbac() -> None:
    from thermoai.auth import required_role_for_request
    from thermoai.routes.copilot_support import build_router as build_copilot_support_router
    from thermoai.ui import render_ui_html

    assert required_role_for_request("POST", "/api/v1/detect/job-1/check-issue-in-raw-images") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/detect/job-1/export-kml") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/vlm/attachments") == "reviewer"
    assert required_role_for_request("DELETE", "/api/v1/vlm/attachments/a1b2c3d4e5f60718293a4b5c6d7e8f90") == "reviewer"

    cs_router = build_copilot_support_router(app_home=Path("/tmp"), sweep_copilot_attachments=lambda: None)
    cs_paths = {r.path for r in cs_router.routes}
    assert "/api/v1/vlm/attachments" in cs_paths
    assert "/api/v1/vlm/attachments/{attachment_id}" in cs_paths

    render_ui_html.cache_clear()
    html_on = render_ui_html(ai_copilot_enabled=True)
    html_off = render_ui_html(ai_copilot_enabled=False)

    assert "let sidebarMode = 'vlm';" in html_on
    assert "'/api/v1/vlm/attachments'" in html_on
    assert "if (+e.key <= TABS.length)" in html_on
    for persisted_id in ("mdSourceRoot", "negativeCropSource", "negativeFolder", "onnxWeightsPath", "onnxOutputFolder", "split3OutputDir", "replaySourceDir"):
        assert f"'{persisted_id}'" in html_on

    assert 'id="sideTabCopilot" role="tab" hidden' in html_off
    assert "sidebarMode = 'vlm';" in html_off
    assert "const TABS = ['projects', 'annotate', 'dataset', 'training', 'detection', 'inspector', 'settings'];" in html_off


def test_hosted_data_root_upload_retention_sweeps_separate_data_root(tmp_path: Path) -> None:
    from thermoai.retention import cleanup_managed_artifacts
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "app_home"
    hosted_root = tmp_path / "hosted_data_root"
    app_home.mkdir()
    (hosted_root / "uploads" / "complete").mkdir(parents=True)
    (hosted_root / "uploads" / "plugin").mkdir(parents=True)

    store = SQLiteStore(app_home / "data" / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    old_unreferenced = hosted_root / "uploads" / "complete" / ("a" * 32 + "_stale.tif")
    old_referenced = hosted_root / "uploads" / "complete" / ("b" * 32 + "_keep.tif")
    old_unreferenced.write_bytes(b"stale")
    old_referenced.write_bytes(b"keep")

    plug_dir = hosted_root / "uploads" / "plugin" / ("c" * 32)
    plug_dir.mkdir()
    (plug_dir / ".solarpv-plugin-upload").write_bytes(b"SolarPV plugin upload v1\n")
    (plug_dir / "frame.jpg").write_bytes(b"jpg")

    past_ts = (datetime.now(timezone.utc) - timedelta(days=120)).timestamp()
    for p in (old_unreferenced, old_referenced, plug_dir, plug_dir / ".solarpv-plugin-upload", plug_dir / "frame.jpg"):
        os.utime(p, (past_ts, past_ts))

    store.register_asset(pid, {"path": str(old_referenced), "kind": "raster", "width": 10, "height": 10})

    summary = cleanup_managed_artifacts(
        app_home,
        store,
        completed_upload_retention_days=90,
        hosted_data_root=hosted_root,
    )
    assert not old_unreferenced.exists()
    assert not plug_dir.exists()
    assert old_referenced.is_file()
    assert str(old_referenced.resolve()) in summary["completed_uploads_preserved"]
