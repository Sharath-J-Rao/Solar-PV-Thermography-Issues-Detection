"""REM-01c regression guards: dataset_discovery & auto_vlm_review extraction + re-export parity & live tests (cp0216)."""
from __future__ import annotations

import json
from pathlib import Path

from thermoai import auto_vlm_review, dataset_builder, dataset_discovery, inference_job_runner


def test_rem01c_dataset_discovery_extraction_reexports_and_live_pairing(tmp_path: Path) -> None:
    for sym in (
        "DatasetBuildError",
        "_RASTER_SUFFIXES",
        "_JSON_SUFFIXES",
        "_MAX_DISCOVERY_GEOJSON_BYTES",
        "_REFLECTANCE_COMPANION_TOKENS",
        "_is_reflectance_companion_tif",
        "_normalised_pair_stem",
        "_ortho_and_issue_stripped_stem",
        "_block_stem",
        "_match_issue_files",
        "_is_issue_geojson",
        "_explicit_folder_technology",
        "discover_orthomosaic_geojson_pairs",
        "_module_type_for_source_pair",
    ):
        assert getattr(dataset_builder, sym) is getattr(dataset_discovery, sym), f"Re-export mismatch: {sym}"

    site = tmp_path / "Poly"
    site.mkdir()
    ortho = site / "Site01_orthomosaic.tif"
    refl = site / "Site01_reflectance.tif"
    issues = site / "Site01_issues.geojson"
    meta = site / "camera_meta.json"
    ortho.write_bytes(b"II*\x00")
    refl.write_bytes(b"II*\x00")
    issues.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {"class_name": "hotspot"},
                "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]},
            }],
        }),
        encoding="utf-8",
    )
    meta.write_text(json.dumps({"camera": "M30T"}), encoding="utf-8")

    assert dataset_discovery._is_reflectance_companion_tif(refl) is True
    assert dataset_discovery._is_reflectance_companion_tif(ortho) is False
    assert dataset_discovery._is_issue_geojson(issues) is True
    assert dataset_discovery._is_issue_geojson(meta) is False
    assert dataset_discovery._explicit_folder_technology(site.name) == "crystalline_silicon"
    assert dataset_discovery._explicit_folder_technology("thin_film") == "thin_film"

    disc = dataset_discovery.discover_orthomosaic_geojson_pairs(tmp_path)
    pairs = disc["pairs"]
    assert len(pairs) == 1
    assert Path(pairs[0]["tif_path"]).resolve() == ortho.resolve()
    assert Path(pairs[0]["geojson_path"]).resolve() == issues.resolve()


def test_rem01c_auto_vlm_review_extraction_reexports_and_live_verifier_hook() -> None:
    for sym in (
        "_VLM_HIGH_CONFUSION_CLASSES",
        "_VALID_VLM_ACTIONS",
        "_encode_auto_vlm_crop_data_uris",
        "build_default_auto_vlm_verifier",
        "run_automated_vlm_review_on_assets",
    ):
        assert getattr(inference_job_runner, sym) is getattr(auto_vlm_review, sym), f"Re-export mismatch: {sym}"

    assets = [{
        "asset_path": "/virtual/site_ortho.tif",
        "detections": [{
            "id": "det-001",
            "class_index": 1,
            "class_name": "hotspot",
            "confidence": 0.42,
            "review_status": "needs_review",
            "polygon": [[10, 10], [30, 10], [30, 30], [10, 30]],
        }],
    }]

    def _stub_verifier(*args, **kwargs) -> dict:
        return {
            "action": "confirmed",
            "confidence": 0.91,
            "rationale": "Consistent thermal signature.",
            "model": "stub-vlm",
        }

    summary = auto_vlm_review.run_automated_vlm_review_on_assets(
        assets,
        auto_vlm_review=True,
        gate_mode="all",
        vlm_verifier_fn=_stub_verifier,
    )
    assert isinstance(summary, dict)
    assert int(summary.get("reviewed", 0) or summary.get("evaluated", 0) or 0) >= 1
    assert assets[0]["detections"][0].get("vlm_reviewed") is True
