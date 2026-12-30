"""Robust tests for AUD-16 missing-module gap discovery, AUD-21 resume RBAC, AUD-27 profiles, and company_website_sink."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from thermoai.auth import required_role_for_request
from thermoai.config import load_class_map
from thermoai.connectors.company_website_sink import CompanyWebsiteExportSink
from thermoai.connectors.registry import build_default_connector_registry
from thermoai.deployment import get_deployment_profile_matrix
from thermoai.export import build_inference_geojson
from thermoai.module_association import discover_missing_module_gaps, load_module_catalog


def test_aud16_missing_module_gap_discovery_and_geojson_export_compatibility(tmp_path: Path) -> None:
    rng = np.random.default_rng(7)
    raster = rng.integers(145, 195, size=(3, 120, 240), dtype=np.uint8)
    raster[:, 20:60, 130:160] = 28
    tf_ortho = (0.1, 0.0, 500000.0, 0.0, -0.1, 1500000.0)
    feats = []
    for i, x0 in enumerate([10, 50, 90, 130, 170, 205], start=1):
        mx0, mx1 = 500000.0 + x0 * 0.1, 500000.0 + (x0 + 30) * 0.1
        my1, my0 = 1500000.0 - 20 * 0.1, 1500000.0 - 60 * 0.1
        feats.append({
            "type": "Feature",
            "id": f"M{i}",
            "properties": {"module_id": f"M{i}"},
            "geometry": {"type": "Polygon", "coordinates": [[[mx0, my0], [mx1, my0], [mx1, my1], [mx0, my1], [mx0, my0]]]},
        })
    cat_gj = tmp_path / "modules.geojson"
    cat_gj.write_text(json.dumps({
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
        "features": feats,
    }), encoding="utf-8")
    cat = load_module_catalog(cat_gj, "EPSG:32643")
    disc = discover_missing_module_gaps(None, cat, ortho_array=raster, ortho_transform=tf_ortho)
    assert disc["evaluated_footprints"] == 6 and disc["candidate_count"] == 1
    cand = disc["candidates"][0]
    assert cand["module_id"] == "M4" and cand["class_index"] == 19 and cand["class_id"] > 0
    assert cand["review_status"] == "needs_review" and cand["detection_source"] == "layout_gap_discovery"

    # Candidate must export cleanly through GeoJSON Quality Engine!
    gj = build_inference_geojson([{
        "asset_id": "a1", "asset_path": str(tmp_path / "site.tif"), "asset_name": "site.tif",
        "coordinate_space": "georeferenced", "crs": "EPSG:32643", "transform": list(tf_ortho),
        "width": 240, "height": 120, "detections": [cand],
    }], class_map=load_class_map())
    assert len(gj["features"]) == 1 and gj["metadata"]["quality_engine"]["passed_structural_validation"] is True

    # Already-detected module is skipped idempotently
    disc2 = discover_missing_module_gaps(None, cat, existing_detections=[cand], ortho_array=raster, ortho_transform=tf_ortho)
    assert disc2["candidate_count"] == 0


def test_aud21_aud27_and_company_website_sink(tmp_path: Path) -> None:
    assert required_role_for_request("POST", "/api/v1/detect/j1/discover-missing-modules") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/detect/j1/resume") == "operator"
    assert required_role_for_request("POST", "/api/v1/detect/batch-folder-job/batch-1234/resume") == "operator"
    assert required_role_for_request("GET", "/api/v1/system/deployment-profiles") == "operator"

    root = Path(__file__).resolve().parents[1]
    mat = get_deployment_profile_matrix(root, tmp_path)
    assert len(mat["profiles"]) == 4 and all(p["files_present"] is True for p in mat["profiles"])

    reg = build_default_connector_registry(app_home=tmp_path)
    assert reg.is_enabled("company_website_sink") is False
    reg.set_enabled("company_website_sink", True)
    assert reg.is_enabled("company_website_sink") is True
    assert CompanyWebsiteExportSink("http://169.254.169.254/latest/meta-data").healthcheck()["ok"] is False
    dry = CompanyWebsiteExportSink("https://93.184.216.34/api/ingest", signing_secret="s3cr3t").export(
        {"type": "FeatureCollection", "metadata": {"api_key": "raw-secret"}, "features": []},
        {"dry_run": True},
    )
    assert dry["ok"] is True and dry["dry_run"] is True and dry["redacted_fields"] >= 1 and dry["signed"] is True
