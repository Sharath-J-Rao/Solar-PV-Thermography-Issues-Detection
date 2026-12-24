"""Regression guards for v2.9.67.90 (cp0056):
1. HR-90-MAKEDATA-LOG-PANEL: Make Dataset Build Output & Download Job Log stay visible immediately
   while starting and on error; formatMakeDataLog and /api/v1/jobs/{job_id}/log report real
   tiles_written / label_instances_written and separate completed, skipped, and failed items.
2. HR-90-HOTSPOT-MINING-OFF: Hotspot mining defaults to False in backend schemas/configs and UI.
3. HR-90-GRAYSCALE-MIRROR-DISCOVERY: _discover_grayscale_mirror_yamls finds direct, sibling
   (../gray scale/<tech>), nested gray scale/, and co-located _gray mirrors.
4. HR-90-BATCH-SUBMIT-FAST-REUSE & HR-90-GDAL-CACHE-BUDGET: Batch Detect skips synchronous
   GeoJSON clipping/hashing when no prior run matches batch_reuse_key, and _fast_gdal_env defaults
   to 128 MiB per handle.
"""
from __future__ import annotations

import inspect
from pathlib import Path

from thermoai.dataset_builder import _MAX_DISCOVERY_GEOJSON_BYTES
from thermoai.folder_supervision import active_training_model_options
from thermoai.inference import _fast_gdal_env
from thermoai.training import _discover_grayscale_mirror_yamls, discover_dataset_yamls
from thermoai.training_models import TrainRequest
from thermoai.yolo26_obb import YOLO26OBBConfig


def test_hotspot_mining_defaults_off_across_backend_and_ui() -> None:
    assert TrainRequest(dataset_parent="/tmp/ds").hotspot_mining is False
    assert YOLO26OBBConfig().hotspot_mining is False
    assert inspect.signature(active_training_model_options).parameters["hotspot_mining"].default is False

    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'usePersistedState("train.hotspotMining.v2", false)' in html
    runner_src = (root / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    assert 'getattr(request, "hotspot_mining", False)' in runner_src


def test_grayscale_mirror_discovery_direct_sibling_nested_and_colocated(tmp_path: Path) -> None:
    root = tmp_path / "Datasets"
    poly = root / "poly"
    site_a = poly / "site_a_dataset"
    gray_sibling = root / "gray scale" / "poly" / "site_a_dataset_gray"
    nested_batch = poly / "batch_sub"
    nested_site = nested_batch / "site_b_dataset"
    nested_gray = nested_batch / "gray scale" / "site_b_dataset_gray"
    coloc_gray = poly / "site_c_dataset_gray"

    for d in (site_a, gray_sibling, nested_site, nested_gray, coloc_gray):
        d.mkdir(parents=True)

    (site_a / "data.yaml").write_text("path: .\ntrain: images\nval: images\n", encoding="utf-8")
    (nested_site / "data.yaml").write_text("path: .\ntrain: images\nval: images\n", encoding="utf-8")
    (gray_sibling / "data.yaml").write_text(
        f'path: .\ntrain: images\nval: images\nis_grayscale_mirror: true\nmirror_source_dataset: "{site_a.as_posix()}"\n',
        encoding="utf-8",
    )
    (nested_gray / "data.yaml").write_text(
        f'path: .\ntrain: images\nval: images\nis_grayscale_mirror: true\nmirror_source_dataset: "{nested_site.as_posix()}"\n',
        encoding="utf-8",
    )
    (coloc_gray / "DATA.YAML").write_text(
        'path: .\ntrain: images\nval: images\nis_grayscale_mirror: true\n',
        encoding="utf-8",
    )

    assert discover_dataset_yamls(root) == sorted(
        [(site_a / "data.yaml").resolve(), (nested_site / "data.yaml").resolve(), (coloc_gray / "DATA.YAML").resolve()],
        key=lambda p: str(p).casefold(),
    )

    from_root = _discover_grayscale_mirror_yamls(root)
    assert (gray_sibling / "data.yaml").resolve() in from_root
    assert (nested_gray / "data.yaml").resolve() in from_root
    assert (coloc_gray / "DATA.YAML").resolve() in from_root

    from_poly = _discover_grayscale_mirror_yamls(poly)
    assert (gray_sibling / "data.yaml").resolve() in from_poly
    assert (nested_gray / "data.yaml").resolve() in from_poly
    assert (coloc_gray / "DATA.YAML").resolve() in from_poly


def test_makedata_ui_log_panel_and_api_tiles_written_and_batch_perf_contracts() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    api_src = (root / "thermoai" / "api.py").read_text(encoding="utf-8")
    da_src = (root / "thermoai" / "routes" / "detection_actions.py").read_text(encoding="utf-8")

    assert "(result || busy || jobId) && import_jsx_runtime.jsx(Panel" in html
    assert "disabled: !jobId" in html
    assert "[STARTING] Submitting Make Dataset" in html
    assert "tiles_written" in html
    assert "label_instances_written" in html

    assert "tiles_written" in api_src
    assert "label_instances_written" in api_src
    assert "built={len(built_list)}, tiles={tot_tiles}, labels={tot_labels}" in api_src

    assert "HR-90-BATCH-SUBMIT-FAST-REUSE" in da_src
    assert da_src.index("matching_reuse_cands =") < da_src.index("_filter_geojson_to_raster_bounds")

    assert _MAX_DISCOVERY_GEOJSON_BYTES == 1024 * 1024 * 1024
    assert inspect.signature(_fast_gdal_env).parameters["cache_mb"].default == 128
