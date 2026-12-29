"""Regression guards for v2.9.68.17 (cp0135) — Plug-and-Play ConnectorRegistry, Standalone Adapter & CALC-04."""
from __future__ import annotations

import builtins
import json
import math
from pathlib import Path

from thermoai.auth import required_role_for_request
from thermoai.connectors import (
    ConnectorRegistry,
    DetectorConnector,
    ExportSinkConnector,
    IngestConnector,
    ModuleDescriptor,
    SpatialEnricherConnector,
    TrainingAdvisorConnector,
    VerifierConnector,
    build_default_connector_registry,
)
from thermoai.export import build_inference_geojson
from thermoai.geo import polygon_area_m2_any_crs
from thermoai.gsd import estimate_gsd_from_transform


def test_connector_registry_lazy_toggle_circuit_breaker_webhook_ssrf_and_rbac(tmp_path: Path) -> None:
    # 1. All 6 standard connector protocols are runtime-checkable
    for proto in (IngestConnector, DetectorConnector, VerifierConnector, SpatialEnricherConnector, TrainingAdvisorConnector, ExportSinkConnector):
        assert getattr(proto, "_is_runtime_protocol", False) is True

    # 2. Lazy toggle & persistence + zero load while disabled
    reg = build_default_connector_registry(app_home=tmp_path)
    mods = {m["module_id"]: m for m in reg.list_modules()}
    assert "yoloe_pass2" in mods and mods["yoloe_pass2"]["enabled"] is False
    assert mods["yoloe_pass2"]["loaded"] is False
    assert reg.load_instance("yoloe_pass2") is None

    updated = reg.set_enabled("yoloe_pass2", True)
    assert updated["enabled"] is True
    # Persisted across restart
    reg2 = build_default_connector_registry(app_home=tmp_path)
    assert reg2.is_enabled("yoloe_pass2") is True

    # 3. Circuit breaker trips after 2 consecutive failures and opens during cooldown
    now = [100.0]
    cb_reg = ConnectorRegistry(app_home=tmp_path / "cb", failure_threshold=2, cooldown_seconds=30.0, clock_fn=lambda: now[0])
    cb_reg.register_module(ModuleDescriptor(module_id="flaky", display_name="Flaky", category="test", connector_slot="VerifierConnector"))

    def _boom():
        raise RuntimeError("upstream timeout")

    r1 = cb_reg.invoke_sandboxed("flaky", _boom)
    assert r1.ok is False and r1.circuit_open is False
    r2 = cb_reg.invoke_sandboxed("flaky", _boom)
    assert r2.ok is False and r2.circuit_open is True
    r3 = cb_reg.invoke_sandboxed("flaky", lambda: "should-not-run")
    assert r3.skipped is True and r3.circuit_open is True
    now[0] += 35.0
    r4 = cb_reg.invoke_sandboxed("flaky", lambda: "recovered")
    assert r4.ok is True and r4.value == "recovered"

    # 4. Outbound webhook SSRF rejection & HMAC signing
    rejected = False
    try:
        cb_reg.register_webhook_connector(
            module_id="wh_bad", display_name="Bad", connector_slot="ExportSinkConnector",
            url="https://169.254.169.254.nip.io/hook",
        )
    except ValueError:
        rejected = True
    assert rejected is True
    sig = ConnectorRegistry.sign_webhook_payload(b'{"ok":true}', "secret")
    assert sig.startswith("sha256=") and len(sig) == 71

    # 5. RBAC for /api/v1/modules
    assert required_role_for_request("GET", "/api/v1/modules") == "operator"
    assert required_role_for_request("PATCH", "/api/v1/modules/yoloe_pass2") == "admin"
    assert required_role_for_request("POST", "/api/v1/modules/yoloe_pass2/health") == "admin"


def test_standalone_runner_is_asgi_free_and_executes_in_memory(tmp_path: Path) -> None:
    original_import = builtins.__import__

    def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        top = name.split(".", 1)[0]
        if name == "thermoai.api" or top in {"fastapi", "starlette", "uvicorn"}:
            raise AssertionError(f"standalone_runner attempted forbidden ASGI import: {name}")
        return original_import(name, globals, locals, fromlist, level)

    builtins.__import__ = _guarded_import
    try:
        from thermoai.standalone_runner import InMemoryPersistenceAdapter, PersistencePort, run_standalone_detection

        adapter = InMemoryPersistenceAdapter()
        assert isinstance(adapter, PersistencePort)
        out_gj = tmp_path / "reviewed.geojson"
        res = run_standalone_detection(
            assets=[{
                "asset_id": "a1",
                "asset_name": "site.tif",
                "coordinate_space": "georeferenced",
                "crs": "EPSG:32643",
                "transform": [0.05, 0.0, 500000.0, 0.0, -0.05, 1400000.0],
                "width": 500,
                "height": 500,
                "detections": [{
                    "id": "d1",
                    "class_index": 1,
                    "class_name": "hotspot",
                    "confidence": 0.45,
                    "polygon": [[10, 10], [30, 10], [30, 30], [10, 30]],
                }],
            }],
            store=adapter,
            enable_yoloe_pass2=False,
            auto_vlm_review=True,
            vlm_verifier_fn=lambda _a, _d: {"vlm_action": "confirmed", "confidence": 0.92, "model": "mock-vlm", "rationale": "Verified hotspot"},
            export_geojson_path=out_gj,
        )
        assert res["persisted_detection_count"] == 1
        assert res["geojson_feature_count"] == 1
        assert out_gj.is_file()
        loaded = json.loads(out_gj.read_text(encoding="utf-8"))
        assert loaded["features"][0]["properties"]["vlm_action"] == "confirmed"
    finally:
        builtins.__import__ = original_import

    # Verify dormant standalone export manifest script reports zero missing core files
    repo = Path(__file__).resolve().parents[1]
    import importlib.util
    spec = importlib.util.spec_from_file_location("export_standalone_inference", repo / "tools" / "export_standalone_inference.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mf = mod.build_standalone_manifest(repo)
    assert mf["missing"] == [] and mf["asgi_free"] is True


def test_calc04_geographic_crs_gsd_cos_lat_and_geodesic_area_in_geojson() -> None:
    # At lat=45 deg, 0.00001 deg lon is ~cos(45 deg) (~0.7071x) of 0.00001 deg lat!
    gsd = estimate_gsd_from_transform((0.00001, 0.0, 10.0, 0.0, -0.00001, 45.0), "EPSG:4326", 1000, 1000)
    assert gsd["method"] == "geodesic_affine_vectors_at_raster_centre"
    ratio = gsd["x_m_per_px"] / gsd["y_m_per_px"]
    assert 0.69 < ratio < 0.72, f"Expected ~cos(45 deg)=0.707, got {ratio:.4f}"

    # polygon_area_m2_any_crs handles EPSG:4326 geodesically
    area_m2, area_crs = polygon_area_m2_any_crs(
        [(10.0, 45.0), (10.0001, 45.0), (10.0001, 45.0001), (10.0, 45.0001)],
        "EPSG:4326",
    )
    assert area_crs == "EPSG:4326 (geodesic)"
    assert 80.0 < area_m2 < 95.0, f"Unexpected 0.0001 deg sq area at 45N: {area_m2}"

    # GeoJSON export on EPSG:4326 asset now emits accurate geodesic area_m2 instead of None
    gj = build_inference_geojson([{
        "asset_id": "geo1",
        "asset_name": "wgs84_ortho.tif",
        "coordinate_space": "georeferenced",
        "crs": "EPSG:4326",
        "transform": [0.000001, 0.0, 10.0, 0.0, -0.000001, 45.0],
        "width": 500,
        "height": 500,
        "detections": [{
            "id": "d-geo",
            "class_index": 1,
            "class_name": "hotspot",
            "confidence": 0.90,
            "polygon": [[10, 10], [110, 10], [110, 110], [10, 110]],
        }],
    }])
    props = gj["features"][0]["properties"]
    assert props["area_m2"] is not None and 80.0 < float(props["area_m2"]) < 95.0
    assert props["area_crs"] == "EPSG:4326 (geodesic)"
