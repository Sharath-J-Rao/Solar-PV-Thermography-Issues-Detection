"""Regression tests for v2.9.36 Cycle 7 audit fixes: detached training worker timeout/terminal-state/marker cleanup, BigTIFF (.btf) dataset indexing, atomic JSON export with symlink refusal, grayscale manifest absolute/relative path remapping & RGBA alpha compositing, and MCP *_dir/source_root path redaction."""
from __future__ import annotations

import json
from pathlib import Path
from PIL import Image


def test_dataset_index_classifies_btf_bigtiff_as_raster() -> None:
    from thermoai.dataset_index import _RASTER_SUFFIXES, _kind

    assert ".btf" in _RASTER_SUFFIXES
    assert _kind(Path("orthomosaic_large.btf")) == "raster"
    assert _kind(Path("ORTHO.BTF")) == "raster"


def test_atomic_write_json_writes_cleanly_and_refuses_symlinks(tmp_path: Path) -> None:
    from thermoai.export import ExportError, _atomic_write_json

    out = tmp_path / "exports" / "detections.geojson"
    _atomic_write_json(out, {"type": "FeatureCollection", "features": []})
    assert json.loads(out.read_text(encoding="utf-8"))["type"] == "FeatureCollection"
    # Ensure no leftover .tmp files
    assert list(out.parent.glob("*.tmp")) == []

    real_target = tmp_path / "protected.json"
    real_target.write_text('{"keep": true}', encoding="utf-8")
    symlink_out = tmp_path / "exports" / "linked.geojson"
    try:
        symlink_out.symlink_to(real_target)
    except OSError as exc:
        if getattr(exc, "winerror", None) != 1314:
            raise
        import pytest
        pytest.skip("Windows symlink privilege unavailable")
    blocked = False
    try:
        _atomic_write_json(symlink_out, {"overwrite": True})
    except ExportError:
        blocked = True
    assert blocked
    assert json.loads(real_target.read_text(encoding="utf-8")) == {"keep": True}


def test_grayscale_mirror_remaps_absolute_and_relative_manifest_paths_and_composites_rgba_nodata(tmp_path: Path) -> None:
    from thermoai.grayscale_dataset import _rewrite_manifest, _save_grayscale

    src_dir = tmp_path / "src_ds"
    dst_dir = tmp_path / "dst_ds_gray"
    (src_dir / "images").mkdir(parents=True)
    (src_dir / "labels").mkdir(parents=True)

    # RGBA tile where left half is bright white-transparent NoData (255, 255, 255, 0) and right half is opaque hot orange (240, 120, 20, 255)
    rgba = Image.new("RGBA", (20, 20), (255, 255, 255, 0))
    for x in range(10, 20):
        for y in range(20):
            rgba.putpixel((x, y), (240, 120, 20, 255))
    src_img = src_dir / "images" / "tile_01.png"
    rgba.save(src_img)

    dst_img = dst_dir / "images" / "tile_01_gray.png"
    mode_used = _save_grayscale(src_img, dst_img)
    assert mode_used == "converted_to_grayscale"
    with Image.open(dst_img) as out_im:
        assert out_im.mode == "L"
        # Transparent NoData pixel must become 0 (black), NOT 255 (bright white)!
        assert out_im.getpixel((2, 2)) == 0
        assert out_im.getpixel((15, 10)) > 100

    src_lbl = src_dir / "labels" / "tile_01.txt"
    src_lbl.write_text("1 0.5 0.5 0.6 0.5 0.6 0.6 0.5 0.6\n", encoding="utf-8")
    manifest_in = src_dir / "export_manifest.json"
    manifest_in.write_text(json.dumps({
        "tiles": [{
            "image": "images/tile_01.png",
            "label": "labels/tile_01.txt",
            "image_path": str(src_img.resolve()),
            "label_path": str(src_lbl.resolve()),
        }],
        "image_paths": [str(src_img.resolve())],
        "label_paths": [str(src_lbl.resolve())],
    }), encoding="utf-8")

    manifest_out = dst_dir / "export_manifest.json"
    _rewrite_manifest(manifest_in, manifest_out, "_gray", source_dir=src_dir, target_dir=dst_dir)
    rewritten = json.loads(manifest_out.read_text(encoding="utf-8"))
    t0 = rewritten["tiles"][0]
    assert t0["image"] == "images/tile_01_gray.png"
    assert t0["label"] == "labels/tile_01_gray.txt"
    assert Path(t0["image_path"]) == (dst_dir / "images" / "tile_01_gray.png").resolve()
    assert Path(t0["label_path"]) == (dst_dir / "labels" / "tile_01_gray.txt").resolve()
    assert Path(rewritten["image_paths"][0]) == (dst_dir / "images" / "tile_01_gray.png").resolve()


def test_mcp_sanitizer_omits_dir_and_source_root_keys_and_worker_enforces_terminal_state() -> None:
    from thermoai.mcp_server import _sanitize_mcp_value

    sanitized = _sanitize_mcp_value({
        "job_id": "job-123",
        "status": "completed",
        "dataset_dir": "/srv/custom_mount/site_a",
        "out_dir": "/media/nvme0/exports",
        "source_root": "/mnt/nas/solar",
        "virtual_dataset_dir": "/srv/cache/virtual_merge_1",
    })
    assert sanitized == {"job_id": "job-123", "status": "completed"}

    worker_src = (Path(__file__).resolve().parents[1] / "run_training_worker.py").read_text(encoding="utf-8")
    assert "SOLARPV_TRAINING_JOB_TIMEOUT_SECONDS" in worker_src
    assert "worker_incomplete" in worker_src
    assert "marker.unlink(missing_ok=True)" in worker_src
