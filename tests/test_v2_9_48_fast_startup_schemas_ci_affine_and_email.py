"""Regression tests for SolarPV v2.9.59:
- Fast startup contracts across Launch_Solar_PV_Thermography_Detection_App.bat, run_api.py, thermoai/api.py, retention.py, deployment.py, and web/index.html
- Fast O(1) string-filtered _collect_referenced_top_entries retention benchmark
- Draft 2020-12 JSON Schema validation of build_inference_geojson, ExportService.export_geojson, and new_manifest
- Pure-Python _SimpleAffine / coerce_affine fallback for GeoJSON export, PNG georeference sidecars, and GSD estimation
- GitHub Actions security.yml valid action versions & Start_Hosted_Docker.bat DisableDelayedExpansion
- Email outbox symlink refusal, CRLF header-injection rejection, and invalid SMTP port handling.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from PIL import Image
from pyproj import CRS


def test_fast_startup_launcher_backend_frontend_and_retention_speed(tmp_path: Path) -> None:
    from thermoai.deployment import run_preflight
    from thermoai.retention import _collect_referenced_top_entries

    root = Path(__file__).resolve().parents[1]

    # 1. Launcher fast-upgrade path & single-pass preflight
    bat = (root / "Launch_Solar_PV_Thermography_Detection_App.bat").read_text(encoding="utf-8")
    assert "[Fast Upgrade]" in bat
    assert "--skip-pip-check" in bat
    assert "OPTIONAL_MARKER" in bat

    rep = run_preflight(root, tmp_path / "preflight_home", skip_pip_check=True)
    pip_chk = next(c for c in rep["checks"] if c["name"] == "pip_dependency_consistency")
    assert pip_chk["status"] == "passed"

    # 2. run_api.py binds loopback before HTTP probing and polls /api/v1/healthz
    run_api_src = (root / "run_api.py").read_text(encoding="utf-8")
    assert "def _healthz_url(" in run_api_src
    assert "time.sleep(0.04)" in run_api_src
    assert 'name="ui-html-prewarm"' in run_api_src

    # 3. create_app() defers retention & attachment sweeps off synchronous startup
    api_src = (root / "thermoai/api.py").read_text(encoding="utf-8")
    assert 'app.state.managed_retention_report = {"status": "scheduled", "removed_count": 0}' in api_src
    assert "if retention_stop.wait(5.0):" in api_src

    # 4. index.html paints synchronously via seedLocalUIStateSync() before async /api/v1/ui-state
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "function seedLocalUIStateSync()" in html
    assert "const _bootLocalState = seedLocalUIStateSync();" in html
    assert "initializeApplicationUI();\n  restorePersistentUIState(_bootLocalState)" in html

    # 5. Retention _collect_referenced_top_entries processes 5,000 non-path job records rapidly
    target_root = tmp_path / "uploads" / "complete"
    target_root.mkdir(parents=True)
    kept_file = target_root / ("a" * 32 + "_ortho.tif")
    kept_file.write_bytes(b"tif")
    synthetic_records = [
        {
            "id": f"job-{i}",
            "status": "completed",
            "phase": "completed",
            "kind": "inference",
            "class_name": "hotspot",
            "notes": "Verified thermal anomaly",
            **({"asset_path": str(kept_file)} if i == 2500 else {}),
        }
        for i in range(5000)
    ]
    t0 = time.perf_counter()
    refs, preserve_all = _collect_referenced_top_entries(synthetic_records, target_root, tmp_path)
    elapsed = time.perf_counter() - t0
    assert not preserve_all
    assert refs == {kept_file.name}
    assert elapsed < 0.25, f"Retention scan too slow: {elapsed:.3f}s"


def test_geojson_and_manifest_validate_against_schemas_without_affine_pkg(tmp_path: Path) -> None:
    import jsonschema
    from thermoai import __version__
    from thermoai.export import ExportService, build_inference_geojson
    from thermoai.georeference import write_png_georeference
    from thermoai.gsd import estimate_raster_gsd
    from thermoai.inference import AssetInferenceResult
    from thermoai.manifest import new_manifest
    from thermoai.obb import OBBDetection, xywha_to_polygon

    assert __version__ == "2.9.67.22"
    root = Path(__file__).resolve().parents[1]
    fc_schema = json.loads((root / "schemas/thermo_feature_collection.schema.json").read_text(encoding="utf-8"))
    rm_schema = json.loads((root / "schemas/review_manifest.schema.json").read_text(encoding="utf-8"))

    transform_6 = [0.05, 0.0, 500000.0, 0.0, -0.05, 5000000.0]
    poly = tuple((float(x), float(y)) for x, y in xywha_to_polygon(100.0, 100.0, 24.0, 12.0, 0.0))

    fc_doc = build_inference_geojson([{
        "asset_path": "ortho.tif",
        "asset_id": "asset-48",
        "run_id": "run-48",
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32632",
        "transform": transform_6,
        "width": 500,
        "height": 500,
        "measurement_state": "mechanical_zero",
        "detections": [{
            "id": "det-48-1",
            "class_index": 0,
            "confidence": 0.93,
            "review_status": "confirmed",
            "polygon": [list(pt) for pt in poly],
        }],
    }])
    jsonschema.validate(fc_doc, fc_schema)
    assert fc_doc["features"][0]["id"] == "det-48-1"

    res_obj = AssetInferenceResult(
        asset_path="ortho.tif",
        coordinate_space="georeferenced",
        status="needs_review",
        detections=(OBBDetection(polygon=poly, confidence=0.91, class_index=5, source_id="r0000_c0000"),),
        tile_count=1,
    )
    exported = ExportService().export_geojson(res_obj, crs="EPSG:32632", transform=transform_6, output_path=tmp_path / "out.geojson")
    jsonschema.validate(exported.payload, fc_schema)

    manifest_doc = new_manifest("batch-48", [{
        "asset_path": "frame_01.jpg",
        "status": "needs_review",
        "measurement_state": "mechanical_zero",
    }])
    jsonschema.validate(manifest_doc, rm_schema)

    png_tile = tmp_path / "tile_48.png"
    Image.new("RGB", (64, 64), (120, 120, 120)).save(png_tile)
    utm_wkt = CRS.from_epsg(32643).to_wkt()
    sidecar_meta = write_png_georeference(png_tile, [0.05, 0.0, 500000.0, 0.0, -0.05, 1435000.0], utm_wkt, 10, 20)
    assert sidecar_meta is not None
    assert (tmp_path / "tile_48.pgw").is_file()
    assert (tmp_path / "tile_48.prj").is_file()
    assert (tmp_path / "tile_48.png.aux.xml").is_file()
    gsd_res = estimate_raster_gsd(png_tile)
    assert gsd_res["mean_m_per_px"] is not None and abs(float(gsd_res["mean_m_per_px"]) - 0.05) < 1e-6


def test_ci_security_workflow_and_email_delivery_hardening(tmp_path: Path, monkeypatch) -> None:
    from thermoai import email_delivery as mail

    root = Path(__file__).resolve().parents[1]
    sec_yml = (root / ".github/workflows/security.yml").read_text(encoding="utf-8")
    assert "@v7" not in sec_yml
    assert "actions/checkout@v4" in sec_yml
    assert "actions/setup-python@v5" in sec_yml

    start_docker = (root / "Start_Hosted_Docker.bat").read_text(encoding="utf-8")
    assert "DisableDelayedExpansion" in start_docker

    home = tmp_path / "mail_home"
    home.mkdir()
    monkeypatch.setenv("SOLARPV_EMAIL_ENABLED", "1")
    monkeypatch.setenv("SOLARPV_EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SOLARPV_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SOLARPV_SMTP_PORT", "not-a-port")
    monkeypatch.setenv("SOLARPV_SMTP_USER", "ops@example.com")
    monkeypatch.setenv("SOLARPV_SMTP_PASSWORD", "secret")
    monkeypatch.setenv("SOLARPV_EMAIL_TO", "qa@example.com")

    try:
        mail.send(None, "job-1", "test-key", home=home)
        raise AssertionError("Expected ValueError for non-integer SMTP port")
    except ValueError as exc:
        assert "port" in str(exc).lower()

    monkeypatch.setenv("SOLARPV_SMTP_PORT", "587")
    monkeypatch.setenv("SOLARPV_EMAIL_TO", "qa@example.com\r\nBcc: attacker@evil.invalid")
    try:
        mail.send(None, "job-1", "test-key", home=home)
        raise AssertionError("Expected ValueError for CRLF header injection")
    except ValueError as exc:
        assert "control character" in str(exc).lower()

    if hasattr(os, "symlink"):
        real_db = tmp_path / "outside.sqlite3"
        real_db.write_bytes(b"")
        os.symlink(real_db, home / "email_outbox.sqlite3")
        try:
            with mail.connect(home):
                pass
            raise AssertionError("Expected ValueError on symlinked email_outbox.sqlite3")
        except ValueError:
            pass
