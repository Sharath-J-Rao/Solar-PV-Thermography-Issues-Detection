"""Regression guards for v2.9.67.41 (cp0007):
1. HR-41-COORD-01: ReviewPage map-click `/coordinates` query contract (`pixel_x`/`pixel_y` + `x`/`y` alias support).
2. HR-41-MOD-SPLIT-01: `split_multi_module_footprint_detections` preserves original detection ID & full polygon when an adjacent footprint touches at a degenerate 1D line/point (only 1 valid polygon fragment).
3. HR-41-KML-CRS-01: Rotated-affine multi-CRS GeoJSON & KML export across differing UTM zones (`EPSG:32643` + `EPSG:32644`) with interior hole rings (`<innerBoundaryIs>`) and per-feature `geometry_source_crs`.
4. HR-41-TOK-BENCH-01: Unified token usage (`prompt_tokens`, `completion_tokens`, `total_tokens`) normalization across OpenAI, Anthropic, and native Ollama responses (`HR-P4`).
5. HR-41-SILENT-01: Zero silent `except Exception: pass` across all 123 `thermoai/*.py` modules.
"""
from __future__ import annotations

import ast
import xml.etree.ElementTree as ET
from pathlib import Path

from shapely.geometry import Polygon
from shapely.strtree import STRtree

from thermoai.ai_provider import Provider, _normalize_response
from thermoai.export import build_inference_geojson, build_inference_kml
from thermoai.module_association import ModuleCatalog, ModuleFootprint, split_multi_module_footprint_detections


def test_package_wide_zero_silent_except_exception_pass() -> None:
    root = Path(__file__).resolve().parents[1]
    checked = 0
    for py_p in sorted((root / "thermoai").rglob("*.py")):
        checked += 1
        rel = py_p.relative_to(root).as_posix()
        tree = ast.parse(py_p.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if (node.type is None or ast.unparse(node.type) == "Exception") and len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    raise AssertionError(f"Silent `except Exception: pass` found in {rel}:{node.lineno}")
    assert checked >= 120


def test_review_map_coordinates_query_contract_and_alias_wiring() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    rp_src = (root / "thermoai" / "routes" / "raster_preview.py").read_text(encoding="utf-8")

    # Both NativeModal and ReviewPage pass pixel_x & pixel_y, and backend accepts x/y aliases too
    assert html.count("/coordinates?${qs({ pixel_x:") == 2
    assert "eff_px = pixel_x if pixel_x is not None else x" in rp_src
    assert "-180.0 <= lon <= 180.0" in rp_src


def test_module_footprint_split_preserves_original_detection_when_second_hit_is_degenerate() -> None:
    # Module 1 covers the full box; Module 2 only touches/clips a degenerate line with area/share trigger via tiny sliver
    # Verify that if only 1 valid Polygon rectangle can be formed, the original detection is NOT dropped or renamed `-m2`!
    mod1 = ModuleFootprint("M-01", Polygon([(0.0, 0.0), (2.0, 0.0), (2.0, 1.0), (0.0, 1.0)]), {}, "property:id")
    # Degenerate zero-width line geometry as second STRtree hit
    from shapely.geometry import LineString
    mod2_line = ModuleFootprint("M-02-LINE", LineString([(2.0, 0.0), (2.0, 1.0)]), {}, "property:id")
    geoms = [mod1.geometry, mod2_line.geometry]
    cat = ModuleCatalog(
        source_path="modules.geojson",
        source_crs="EPSG:32643",
        target_crs="EPSG:32643",
        modules=[mod1, mod2_line],
        tree=STRtree(geoms),
        geom_id_to_index={id(g): i for i, g in enumerate(geoms)},
    )
    orig_poly = [[1.0, 1.0], [19.0, 1.0], [19.0, 9.0], [1.0, 9.0]]
    asset = {
        "coordinate_space": "georeferenced",
        "transform": [0.1, 0.0, 0.0, 0.0, 0.1, 0.0],
        "detections": [{"id": "det-keep-1", "class_index": 1, "polygon": orig_poly}],
    }
    splits = split_multi_module_footprint_detections(asset, cat, min_per_module_share=0.0)
    assert splits == 0
    assert len(asset["detections"]) == 1
    assert asset["detections"][0]["id"] == "det-keep-1"
    assert asset["detections"][0]["polygon"] == orig_poly

    # Conversely, when a hotspot genuinely spans 2 real adjacent module polygons, it splits into det & det-m2!
    mod2_poly = ModuleFootprint("M-02", Polygon([(2.0, 0.0), (4.0, 0.0), (4.0, 1.0), (2.0, 1.0)]), {}, "property:id")
    geoms2 = [mod1.geometry, mod2_poly.geometry]
    cat2 = ModuleCatalog("modules.geojson", "EPSG:32643", "EPSG:32643", [mod1, mod2_poly], STRtree(geoms2), {id(g): i for i, g in enumerate(geoms2)})
    asset2 = {
        "coordinate_space": "georeferenced",
        "transform": [0.1, 0.0, 0.0, 0.0, 0.1, 0.0],
        "detections": [{"id": "det-span", "class_index": 1, "polygon": [[5.0, 1.0], [35.0, 1.0], [35.0, 9.0], [5.0, 9.0]]}],
    }
    assert split_multi_module_footprint_detections(asset2, cat2) == 1
    assert [d["id"] for d in asset2["detections"]] == ["det-span", "det-span-m2"]


def test_rotated_affine_multi_crs_geojson_and_kml_export_with_interior_hole_rings() -> None:
    # Two assets in DIFFERING projected CRSs (UTM 43N & UTM 44N), first with rotated affine (b!=0, d!=0) & an interior hole!
    theta = 0.20
    gsd = 0.05
    rot_transform = [
        gsd * __import__("math").cos(theta),
        -gsd * __import__("math").sin(theta),
        775000.0,
        gsd * __import__("math").sin(theta),
        -gsd * __import__("math").cos(theta),
        1435000.0,
    ]
    assets = [
        {
            "asset_id": "a-utm43-rot",
            "asset_name": "block_utm43.tif",
            "run_id": "run-multi-crs",
            "coordinate_space": "georeferenced",
            "crs": "EPSG:32643",
            "width": 500,
            "height": 500,
            "transform": rot_transform,
            "detections": [{
                "id": "det-rot-hole",
                "class_index": 1,
                "confidence": 0.93,
                "review_status": "confirmed",
                "polygon": [[20.0, 20.0], [120.0, 20.0], [120.0, 100.0], [20.0, 100.0]],
                "interior_rings": [[[50.0, 40.0], [80.0, 40.0], [80.0, 70.0], [50.0, 70.0]]],
            }],
        },
        {
            "asset_id": "a-utm44",
            "asset_name": "block_utm44.tif",
            "run_id": "run-multi-crs",
            "coordinate_space": "georeferenced",
            "crs_wkt": "EPSG:32644",
            "width": 500,
            "height": 500,
            "transform": [0.05, 0.0, 250000.0, 0.0, -0.05, 1435000.0],
            "detections": [{
                "id": "det-utm44",
                "class_index": 21,
                "confidence": 0.88,
                "review_status": "confirmed",
                "polygon": [[10.0, 10.0], [60.0, 10.0], [60.0, 40.0], [10.0, 40.0]],
            }],
        },
    ]
    fc = build_inference_geojson(assets)
    assert fc["metadata"]["crs"] == "EPSG:4326"
    assert fc["metadata"]["orthomosaic_crs"] == ["EPSG:32643", "EPSG:32644"]
    assert len(fc["features"]) == 2
    f0, f1 = fc["features"]
    assert f0["properties"]["geometry_source_crs"] == "EPSG:32643"
    assert f1["properties"]["geometry_source_crs"] == "EPSG:32644"
    # f0 has 1 exterior ring + 1 interior hole ring!
    assert len(f0["geometry"]["coordinates"]) == 2
    assert f0["properties"]["area_m2"] > 0

    kml_xml = build_inference_kml(assets)
    root_el = ET.fromstring(kml_xml)
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    inner_els = root_el.findall(".//k:innerBoundaryIs/k:LinearRing/k:coordinates", ns)
    assert len(inner_els) == 1 and "," in (inner_els[0].text or "")


def test_unified_token_usage_telemetry_across_openai_anthropic_and_ollama() -> None:
    p_openai = Provider("openai", "sk-x", "gpt-4o", "https://api.openai.com/v1")
    norm_oa = _normalize_response(p_openai, {
        "choices": [{"message": {"content": "ok", "tool_calls": []}}],
        "usage": {"prompt_tokens": 412, "completion_tokens": 88, "total_tokens": 500},
    })
    assert norm_oa["usage"] == {"prompt_tokens": 412, "completion_tokens": 88, "total_tokens": 500}

    p_anth = Provider("anthropic", "sk-a", "claude-3-7-sonnet", "https://api.anthropic.com/v1")
    norm_an = _normalize_response(p_anth, {
        "content": [{"type": "text", "text": "ok"}],
        "usage": {"input_tokens": 310, "output_tokens": 90},
    })
    assert norm_an["usage"] == {"prompt_tokens": 310, "completion_tokens": 90, "total_tokens": 400}

    p_ollama = Provider("local", "local-no-key-required", "qwen3-vl:8b-instruct", "http://127.0.0.1:11434/v1")
    norm_ol = _normalize_response(p_ollama, {
        "choices": [{"message": {"content": "ok"}}],
        "prompt_eval_count": 620,
        "eval_count": 95,
    })
    assert norm_ol["usage"] == {"prompt_tokens": 620, "completion_tokens": 95, "total_tokens": 715}
