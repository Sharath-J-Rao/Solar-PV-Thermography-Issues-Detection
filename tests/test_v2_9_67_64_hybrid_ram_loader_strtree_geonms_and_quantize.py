"""Behavioral & performance regression tests for v2.9.67.64 (cp0030):
- HR-64-HYBRID-RAM-LOADER: Optional single-read RAM slicing + 1-site RAM cache + automatic windowed fallback
- HR-64-STRTREE-GEONMS: STRtree-accelerated geospatial_nms parity & speed (O(N log N) vs O(N^2))
- HR-64-PARALLEL-TILE-POST: Parallel CPU post-processing across Option 1 tiles & Option 2/3 raw frames
- HR-64-QUANTIZE-HALF: Adaptive Ultralytics `quantize` kwarg resolution (zero `half` deprecation spam)
- HR-64-FAST-BATCH-EXPORT: Optional lightweight batch ZIP export (<50 ms) with full GeoJSON/KML/CSV + on-demand upgrade.
"""
from __future__ import annotations

from pathlib import Path
import time
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
from PIL import Image

from thermoai.batch_detect_compare import export_batch_site
from thermoai.geo_nms import GeoNMSConfig, geospatial_nms
from thermoai.inference import (
    InferenceConfig,
    InferencePipeline,
    OBBDetection,
    _ACTIVE_ORTHO_RAM_CACHE,
    _ACTIVE_ORTHO_RAM_CACHE_LOCK,
    _open_asset_window_reader,
    clear_cached_in_memory_orthomosaic,
    get_cached_in_memory_orthomosaic,
)
from thermoai.schemas import DetectRequest
from thermoai.settings import defaults as settings_defaults
from thermoai.store import SQLiteStore
from thermoai.yolo26_obb import YOLO26OBBAdapter, YOLO26OBBConfig


def test_optional_settings_and_schema_toggles_wired() -> None:
    det_defs = settings_defaults()["DETECTION"]
    assert det_defs["HybridInMemoryLoader"] is False
    assert det_defs["HybridMaxRamMB"] == 2048
    assert det_defs["FastBatchLightweightZip"] is True

    req_default = DetectRequest()
    assert req_default.hybrid_in_memory_loader is None
    assert req_default.fast_batch_export is None

    req_explicit = DetectRequest(hybrid_in_memory_loader=False, hybrid_max_ram_mb=1024, fast_batch_export=False)
    assert req_explicit.hybrid_in_memory_loader is False
    assert req_explicit.hybrid_max_ram_mb == 1024
    assert req_explicit.fast_batch_export is False

    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "hybrid_in_memory_loader: Boolean(hybridRamLoader)" in html
    assert "fast_batch_export: Boolean(fastBatchExport)" in html
    assert "Hybrid in-memory ortho loader" in html
    assert "Fast batch export (instant GeoJSON/KML/CSV; render 500 crop JPEGs on demand)" in html


def test_hybrid_in_memory_cache_serves_windows_and_clears_cleanly(tmp_path: Path) -> None:
    fake_tif = tmp_path / "site_ram.tif"
    fake_tif.write_bytes(b"FAKE_TIFF_HEADER")
    st = fake_tif.stat()

    rgb_mem = np.full((640, 800, 3), 120, dtype=np.uint8)
    rgb_mem[100:200, 150:250] = [250, 40, 20]
    val_mem = np.ones((640, 800), dtype=bool)
    val_mem[:32, :32] = False

    clear_cached_in_memory_orthomosaic()
    try:
        with _ACTIVE_ORTHO_RAM_CACHE_LOCK:
            _ACTIVE_ORTHO_RAM_CACHE["key"] = (str(fake_tif.resolve()), int(st.st_mtime_ns), int(st.st_size))
            _ACTIVE_ORTHO_RAM_CACHE["rgb"] = rgb_mem
            _ACTIVE_ORTHO_RAM_CACHE["valid_2d"] = val_mem

        assert get_cached_in_memory_orthomosaic(fake_tif) is not None
        info = SimpleNamespace(kind="raster", width=800, height=640)
        with _open_asset_window_reader(fake_tif, info) as (rw, vr):
            assert vr is None
            chw, valid = rw(140, 90, 128, 128)
            assert chw.shape == (3, 128, 128)
            assert int(chw[0, 20, 20]) == 250
            assert valid.shape == (3, 128, 128) and bool(valid.all())

        from thermoai.annotation import render_overview_png
        ov_bytes = render_overview_png(str(fake_tif), 800, 640, 400)
        assert ov_bytes.startswith(b"\x89PNG")
    finally:
        clear_cached_in_memory_orthomosaic()
    assert get_cached_in_memory_orthomosaic(fake_tif) is None


def test_parallel_tile_and_raw_pass2_pipeline_parity(tmp_path: Path) -> None:
    ortho_png = tmp_path / "ortho_tiles.png"
    arr = np.full((1200, 1200, 3), 85, dtype=np.uint8)
    arr[220:270, 300:350] = [245, 220, 180]
    arr[820:870, 740:790] = [248, 210, 170]
    Image.fromarray(arr).save(ortho_png)

    def _batch_det(imgs):
        out = []
        for im in imgs:
            if int(im[:, :, 0].max()) >= 240:
                out.append([
                    OBBDetection(
                        polygon=((40.0, 40.0), (80.0, 40.0), (80.0, 80.0), (40.0, 80.0)),
                        confidence=0.89,
                        class_index=1,
                    )
                ])
            else:
                out.append([])
        return out

    cfg = InferenceConfig(
        tile_width=512,
        tile_height=512,
        overlap_fraction=0.2,
        tile_batch_size=16,
        hybrid_missed_defect_pipeline=True,
        hybrid_in_memory_loader=True,
    )
    pipe = InferencePipeline(lambda im: _batch_det([im])[0], cfg, batch_detector_fn=_batch_det)
    res = pipe.run_asset(ortho_png, coordinate_space="image_pixels")
    assert res.status == "needs_review"
    assert res.processed_tile_count == 9
    assert len(res.detections) >= 2


def test_strtree_geospatial_nms_speed_and_exact_suppression() -> None:
    dets = []
    for i in range(600):
        gx = float((i % 30) * 10)
        gy = float((i // 30) * 10)
        poly = [[gx, gy], [gx + 4.0, gy], [gx + 4.0, gy + 2.0], [gx, gy + 2.0]]
        dets.append({"id": f"m-{i}", "class_index": 1, "confidence": 0.85, "geo_polygon": poly})
        if i < 120:
            poly_dup = [[gx + 0.2, gy + 0.1], [gx + 4.2, gy + 0.1], [gx + 4.2, gy + 2.1], [gx + 0.2, gy + 2.1]]
            dets.append({"id": f"dup-{i}", "class_index": 1, "confidence": 0.62, "geo_polygon": poly_dup})

    dets.append({
        "id": "string-hot-1",
        "class_index": 5,
        "confidence": 0.91,
        "geo_polygon": [[0.0, -20.0], [30.0, -20.0], [30.0, -17.0], [0.0, -17.0]],
    })
    for k in range(3):
        sx = float(k * 8 + 1)
        dets.append({
            "id": f"nested-sub-{k}",
            "class_index": 2,
            "confidence": 0.75,
            "geo_polygon": [[sx, -19.8], [sx + 3.0, -19.8], [sx + 3.0, -17.2], [sx, -17.2]],
        })

    t0 = time.perf_counter()
    kept = geospatial_nms(dets, config=GeoNMSConfig(iou_threshold=0.40, class_agnostic=True))
    elapsed = time.perf_counter() - t0
    kept_ids = {d["id"] for d in kept}

    assert elapsed < 1.5, f"STRtree geospatial_nms took {elapsed:.2f}s on 724 boxes (expected <1.5s)"
    assert len(kept) == 601
    assert "string-hot-1" in kept_ids
    assert not any(k.startswith("dup-") or k.startswith("nested-sub-") for k in kept_ids)


def test_ultralytics_quantize_kwarg_fallback_and_fast_batch_lightweight_export(tmp_path: Path) -> None:
    seen_kwargs: list[dict] = []

    class _MockModel:
        def predict(self, inputs, **kwargs):
            if "quantize" in kwargs:
                raise TypeError("legacy mock without quantize")
            seen_kwargs.append(kwargs)
            return [SimpleNamespace(obb=None) for _ in inputs]

    adapter = object.__new__(YOLO26OBBAdapter)
    adapter.config = YOLO26OBBConfig(device="cpu")
    adapter.model = _MockModel()
    adapter.predict_imgsz = (640, 640)
    adapter._legacy_unused_index = False
    out = adapter.predict_batch([np.zeros((64, 64, 3), dtype=np.uint8)])
    assert out == [[]]
    assert len(seen_kwargs) == 1 and "half" not in seen_kwargs[0]

    app_home = tmp_path / "home_fast_zip"
    app_home.mkdir()
    store = SQLiteStore(app_home / "fast.sqlite3")
    pid = store.ensure_default_project()["id"]
    img_p = tmp_path / "block_fast.png"
    Image.new("RGB", (512, 512), (90, 90, 90)).save(img_p)
    aid = store.register_asset(pid, {"path": str(img_p), "kind": "image", "width": 512, "height": 512})
    rid = store.create_run(pid, "ortho_only", {"asset_path": str(img_p), "batch_id": "batch-fast"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-fast-zip-64"
    store.create_job(jid, pid, rid, "inference", {"asset_path": str(img_p), "batch_id": "batch-fast"})
    asset_doc = {
        "asset_id": aid,
        "asset_path": str(img_p),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [0.05, 0.0, 500000.0, 0.0, -0.05, 1435000.0],
        "width": 512,
        "height": 512,
        "detections": [
            {"id": "d-fast-1", "class_index": 1, "class_id": 101, "confidence": 0.92, "polygon": [[40.0, 40.0], [80.0, 40.0], [80.0, 80.0], [40.0, 80.0]]}
        ],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    desc = export_batch_site(store, app_home, pid, rid, jid, asset_doc, "block_fast.png", fast_batch_export=True)
    assert desc["lightweight_batch_export"] is True
    assert desc["detection_count"] == 1
    assert desc["annotated_image_count"] == 0
    zip_file = app_home / "projects" / pid / "exports" / desc["storage_name"]
    with ZipFile(zip_file, "r") as zf:
        names = zf.namelist()
        assert any(n.endswith(".geojson") for n in names)
        assert any(n.endswith(".kml") for n in names)
        assert any(n.endswith(".csv") for n in names)
        assert not any("/crops/" in n or "/issue_images/" in n for n in names)
