"""Behavioral checks for HelioRise data preparation, review and durable output."""
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from affine import Affine
from fastapi.testclient import TestClient

from thermoai import __version__
from thermoai.api import create_app
from thermoai.batch_detect_compare import (
    _filter_geojson_to_raster_bounds,
    discover_batch_detect_pairs,
    run_batch_folder_detect_and_compare,
)
from thermoai.dataset_builder import discover_orthomosaic_geojson_pairs
from thermoai.missed_geojson_import import _exterior_pixels, _exterior_pixels_python
from thermoai.store import SQLiteStore
from thermoai.vlm_review import resize_pil_dynamic_qwen_vl


def test_release_identity_and_mcp_route(tmp_path):
    import sys
    if sys.version_info >= (3, 11):
        import tomllib
    else:
        import tomli as tomllib
    root = Path(__file__).parents[1]
    meta = tomllib.loads((root / "pyproject.toml").read_text("utf8"))
    info = json.loads((root / f"BUILD_INFO_v{__version__}.json").read_text("utf8"))
    with TestClient(create_app(tmp_path / "hr.sqlite")) as client:
        html = client.get("/").text
        schema = client.get("/openapi.json").json()
        assert schema["info"]["version"] == meta["project"]["version"] == info["version"] == __version__
        assert schema["info"]["title"] == "HelioRise — Solar PV Thermography Workstation"
        assert f'<title>{schema["info"]["title"]}</title>' in html
        assert f'"appVersion": "{__version__}"' in html
        path = "/api/v1/system/mcp/status"
        assert "requestBody" not in schema["paths"][path]["get"]
        assert client.get(path).status_code == 200


def test_discovery_pairs_blocks_without_guessing(tmp_path):
    for name in ("M12-B12", "M13-B13", "M14-B14", "M15-B16"):
        (tmp_path / f"{name}.tif").touch()
    for name in ("M12-actual issues", "M13-actual issues", "M14-actual issues", "M14_actual issues", "M15-actual issues"):
        (tmp_path / f"{name}.json").write_text('{"type":"FeatureCollection","features":[]}')
    (tmp_path / "settings.json").write_text('{"foo":1}')
    for result in (discover_orthomosaic_geojson_pairs(tmp_path),
                   discover_batch_detect_pairs(tmp_path, default_module_type="other")):
        pairs = [(Path(r["tif_path"]).stem, Path(r["geojson_path"]).stem) for r in result["pairs"]]
        assert sorted(pairs) == [("M12-B12", "M12-actual issues"), ("M13-B13", "M13-actual issues")]
        assert result["skipped_folders"]


def test_rotation_and_distinct_master_files(tmp_path):
    image = tmp_path / "block.tif"
    transform = Affine.translation(500000, 3000000) * Affine.rotation(45) * Affine.scale(1, -1)
    with rasterio.open(image, "w", driver="GTiff", width=64, height=64,
                       crs="EPSG:32632", transform=transform, count=1, dtype="uint8") as ds:
        ds.write(np.ones((1, 64, 64), dtype="uint8"))
    outputs = []
    for tag in ("a", "b"):
        source = tmp_path / tag / "master.geojson"
        source.parent.mkdir()
        features = [{"type": "Feature", "id": tag + str(i), "properties": {},
                     "geometry": {"type": "Point", "coordinates": transform * pixel}}
                    for i, pixel in enumerate([(20, 20), (-8, 20)])]
        source.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
        out = _filter_geojson_to_raster_bounds(source, image, tmp_path, geojson_crs="EPSG:32632")
        outputs.append(out)
        assert [f["id"] for f in json.loads(out.read_text())["features"]] == [tag + "0"]
    assert outputs[0] != outputs[1]


def test_exterior_mask_preserves_isolated_black_pixels():
    rng = np.random.default_rng(46)
    for fraction in (0.0, 0.3, 0.65, 1.0):
        mask = rng.random((100, 120)) < fraction
        mask[40:50, 40:50] = False
        mask[45, 45] = True
        result = _exterior_pixels(mask)
        assert not result[45, 45]
        np.testing.assert_array_equal(result, _exterior_pixels_python(mask))


def test_crop_grid_preserves_native_detail():
    from PIL import Image
    raw = Image.fromarray(np.random.default_rng(42).integers(0, 256, (112, 140), dtype=np.uint8))
    aligned = resize_pil_dynamic_qwen_vl(raw)
    assert aligned.size == (160, 128)
    np.testing.assert_array_equal(np.asarray(aligned)[8:120, 10:150], np.asarray(raw))


@pytest.mark.parametrize("stage", ["geojson_compare", "export"])
def test_failed_batch_stage_is_persistent(tmp_path, monkeypatch, stage):
    from test_batch_dataset_creation import _write_source_pair
    root = tmp_path / "input"
    _write_source_pair(root / "poly", "test")
    store = SQLiteStore(tmp_path / "database.sqlite")

    def fail(*args, **kwargs):
        raise OSError("output unavailable")

    monkeypatch.setattr("thermoai.batch_detect_compare.import_missed_issues_from_geojson"
                        if stage == "geojson_compare" else "thermoai.export.create_orthomosaic_detection_zip", fail)
    report = run_batch_folder_detect_and_compare(
        store=store, app_home=tmp_path, source_root=root,
        detector_fn=lambda tile: [], geojson_crs="EPSG:32632",
    )
    assert report["status"] == "failed"
    failed = store.get_job_summary(report["failed_sites"][0]["job_id"])
    assert failed["status"] == "failed" and failed["phase"] == stage
    assert "output unavailable" in failed["error"]["message"]


def test_batch_archive_includes_imported_rows(tmp_path):
    import csv
    from io import StringIO
    from xml.etree import ElementTree
    from zipfile import ZipFile

    from test_batch_dataset_creation import _write_source_pair

    root = tmp_path / "incoming"
    _write_source_pair(root / "poly", "new")
    store = SQLiteStore(tmp_path / "hr.db")
    report = run_batch_folder_detect_and_compare(
        store=store, app_home=tmp_path, source_root=root,
        detector_fn=lambda tile: [], geojson_crs="EPSG:32632",
    )
    assert report["status"] == "completed", report["failed_sites"]
    site = report["sites"][0]
    assert site["model_detected_count"] == 0
    assert site["missed_issues_added"] == site["final_total_issues"] == 1
    saved = store.get_job_summary(site["job_id"])
    assert saved["status"] == "completed"
    assert saved["result"]["image_detection_zip"]["detection_count"] == 1
    path = next((tmp_path / "projects").rglob(site["export_zip"]["storage_name"]))
    with ZipFile(path) as z:
        assert z.testzip() is None

        def read(suffix):
            return z.read(next(p for p in z.namelist() if p.endswith(suffix))).decode("utf8")

        assert len(json.loads(read(".geojson"))["features"]) == 1
        assert len(ElementTree.fromstring(read(".kml")).findall(".//{*}Placemark")) == 1
        assert len(list(csv.DictReader(StringIO(read(".csv"))))) == 1
        assert json.loads(read("manifest.json"))["detection_count"] == 1


def test_nested_local_and_shared_geojson(tmp_path):
    from rasterio.transform import from_origin
    from shapely.geometry import box, mapping

    from thermoai.dataset_builder import build_dataset_from_geojson

    root = tmp_path / "parent"
    local = root / "poly" / "site"
    shared = root / "thin_film" / "group"
    crs = "EPSG:32632"
    labels = []
    expected = {}
    for i, folder in enumerate([local, shared / "a", shared / "b"]):
        folder.mkdir(parents=True)
        tif = folder / f"block{i}.tif"
        x = 500000 + 128 * i
        with rasterio.open(tif, "w", driver="GTiff", width=128, height=128,
                           count=3, dtype="uint8", crs=crs,
                           transform=from_origin(x, 5000000, 1, 1)) as dst:
            dst.write(np.full((3, 128, 128), 120, dtype=np.uint8))
        labels.append({"type": "Feature", "id": str(i), "properties": {"class_name": "dirt"},
                       "geometry": mapping(box(x + 40, 4999920, x + 80, 4999960))})
        expected[tif] = (local / "issues.geojson" if i == 0 else shared / "master.geojson")
    for path, features in [(local / "issues.geojson", labels[:1]), (shared / "master.geojson", labels)]:
        path.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf8")

    for result in (discover_orthomosaic_geojson_pairs(root, allow_folder_master_geojson=True),
                   discover_batch_detect_pairs(root)):
        assert len(result["pairs"]) == 3
        assert {Path(p["tif_path"]): Path(p["geojson_path"]) for p in result["pairs"]} == expected

    for i, (tif, geo) in enumerate(expected.items()):
        filtered = _filter_geojson_to_raster_bounds(geo, tif, tmp_path, geojson_crs=crs)
        assert [f["id"] for f in json.loads(filtered.read_text())["features"]] == [str(i)]
        built = build_dataset_from_geojson(tif, geo, tmp_path / f"data{i}", geojson_crs=crs)
        assert built["label_instances_written"] == 1

    report = run_batch_folder_detect_and_compare(
        store=SQLiteStore(tmp_path / "hr.db"), app_home=tmp_path, source_root=root,
        detector_fn=lambda tile: [], geojson_crs=crs,
    )
    assert report["status"] == "completed", report["failed_sites"]
    assert len(report["sites"]) == 3
    for site in report["sites"]:
        assert site["missed_issues_added"] == site["final_total_issues"] == 1
