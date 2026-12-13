from __future__ import annotations

import base64
import json
import uuid
from pathlib import Path

import pytest

from thermoai.vlm_review import (
    VLMReviewError,
    VLMReviewLedger,
    analyze_detection_patterns,
    padded_crop_bounds,
    _encode_crop,
)


def _source_image(path: Path) -> Path:
    pillow = pytest.importorskip("PIL.Image")
    image = pillow.new("RGB", (300, 240), (90, 90, 90))
    image.save(path, format="PNG")
    return path


def _detection(image: Path, detection_id: str = "d-1", class_index: int = 0) -> dict:
    return {
        "id": detection_id,
        "asset_path": str(image),
        "class_index": class_index,
        "class_name": "Hotspot" if class_index == 0 else "Junction Box Hot",
        "confidence": 0.91,
        "geometry": {
            "polygon": [[100, 100], [200, 100], [200, 180], [100, 180]],
        },
    }


_TAXONOMY = [
    {"model_index": 0, "class_id": 100, "name": "hotspot", "display_name": "Hotspot"},
    {"model_index": 1, "class_id": 101, "name": "junction_box_hot", "display_name": "Junction Box Hot"},
]


def test_padded_crop_bounds_add_twenty_percent_per_side_and_clip_to_image():
    bounds = padded_crop_bounds(
        [[100, 100], [200, 100], [200, 180], [100, 180]],
        300, 240,
    )
    assert (bounds.left, bounds.top, bounds.right, bounds.bottom) == (80, 84, 220, 196)
    assert (bounds.width, bounds.height) == (140, 112)

    clipped = padded_crop_bounds(
        [[2, 3], [22, 3], [22, 13], [2, 13]],
        100, 100,
    )
    assert (clipped.left, clipped.top, clipped.right, clipped.bottom) == (0, 1, 26, 15)


def test_padded_crop_bounds_rejects_invalid_geometry_and_fraction():
    with pytest.raises(VLMReviewError):
        padded_crop_bounds([[1, 1], [1, 1], [1, 1]], 100, 100)
    with pytest.raises(VLMReviewError):
        padded_crop_bounds([[1, 1], [10, 1], [10, 10]], 100, 100, padding_fraction=1.1)


def test_vlm_analysis_sends_only_bounded_padded_crop_and_returns_canonical_change(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    image_path = _source_image(tmp_path / "thermal.png")
    captured = {}

    def fake_provider(messages, **kwargs):
        captured["messages"] = messages
        captured["kwargs"] = kwargs
        return {
            "content": json.dumps({
                "items": [{
                    "detection_id": "d-1",
                    "matches_pattern": True,
                    "pattern": "Narrow heating area along one module edge",
                    "suggested_class": "Junction Box Hot",
                    "confidence": 0.93,
                    "uncertain": False,
                    "explanation": "The crop visibly matches the described edge-adjacent pattern.",
                }]
            })
        }

    result = analyze_detection_patterns(
        job_id="job-1",
        detections=[_detection(image_path)],
        instruction="Find narrow edge-adjacent heating and reclassify only matching examples.",
        class_taxonomy=_TAXONOMY,
        provider=fake_provider,
    )

    assert result["analysed_count"] == 1
    assert result["suggested_change_count"] == 1
    assert result["suggested_changes"] == [{
        "detection_id": "d-1", "class_index": 1, "expected_class_index": 0
    }]
    user_content = captured["messages"][1]["content"]
    image_parts = [part for part in user_content if part.get("type") == "image_url"]
    assert len(image_parts) == 1
    data_uri = image_parts[0]["image_url"]["url"]
    assert data_uri.startswith("data:image/jpeg;base64,")
    crop_bytes = base64.b64decode(data_uri.split(",", 1)[1], validate=True)
    import io
    with Image.open(io.BytesIO(crop_bytes)) as crop:
        assert crop.size == (140, 112)
    assert captured["kwargs"]["max_tokens"] <= 2400


def test_vlm_uncertain_or_unknown_class_never_becomes_reclassification(tmp_path):
    image_path = _source_image(tmp_path / "thermal.png")

    def fake_provider(_messages, **_kwargs):
        return {
            "content": json.dumps({
                "items": [{
                    "detection_id": "d-1", "matches_pattern": True,
                    "pattern": "Could be a reflection", "suggested_class": "Unknown label",
                    "confidence": 0.98, "uncertain": False,
                    "explanation": "The suggested class is not part of the canonical taxonomy.",
                }]
            })
        }

    result = analyze_detection_patterns(
        job_id="job-2", detections=[_detection(image_path)],
        instruction="Find matching thermal patterns.", class_taxonomy=_TAXONOMY,
        provider=fake_provider,
    )
    assert result["suggested_changes"] == []
    assert result["findings"][0]["uncertain"] is True
    assert result["findings"][0]["suggested_class"] is None


def test_vlm_batches_more_than_sixteen_crops_into_bounded_provider_requests(tmp_path):
    image_path = _source_image(tmp_path / "thermal.png")
    calls = []

    def fake_provider(messages, **_kwargs):
        content = messages[1]["content"]
        ids = [
            part["text"].split("Detection ID: ", 1)[1].split(";", 1)[0]
            for part in content if part.get("type") == "text" and part.get("text", "").startswith("Detection ID: ")
        ]
        calls.append(ids)
        return {"content": json.dumps({"items": [
            {"detection_id": item, "matches_pattern": False, "pattern": "No match",
             "suggested_class": None, "confidence": 0.9, "uncertain": False,
             "explanation": "No visual match."}
            for item in ids
        ]})}

    result = analyze_detection_patterns(
        job_id="job-3",
        detections=[_detection(image_path, f"d-{index}") for index in range(17)],
        instruction="Compare these patterns.",
        class_taxonomy=_TAXONOMY,
        provider=fake_provider,
    )
    assert [len(batch) for batch in calls] == [16, 1]
    assert result["analysed_count"] == 17
    assert result["provider_batch_count"] == 2


def test_vlm_rejects_more_than_one_hundred_selected_detections():
    with pytest.raises(VLMReviewError, match="1–100"):
        analyze_detection_patterns(
            job_id="job-3",
            detections=[{"id": f"d-{index}"} for index in range(101)],
            instruction="Compare these patterns.",
            class_taxonomy=_TAXONOMY,
            provider=lambda *_args, **_kwargs: {"content": "{}"},
        )


def test_georeferenced_orthomosaic_vlm_crop_uses_source_image_pixel_geometry(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    np = pytest.importorskip("numpy")
    Image = pytest.importorskip("PIL.Image")
    from rasterio.transform import from_origin

    path = tmp_path / "georeferenced-thermal.tif"
    # The raster has a large map-coordinate origin. Detection polygons stored by
    # SolarPV are nevertheless source-raster pixel coordinates; CRS/affine are
    # asset metadata and must not be applied a second time to these polygons.
    transform = from_origin(500000.0, 4100000.0, 1.0, 1.0)
    data = np.arange(240 * 300, dtype=np.uint16).reshape((240, 300))
    with rasterio.open(
        path, "w", driver="GTiff", width=300, height=240, count=1,
        dtype="uint16", crs="EPSG:32643", transform=transform,
    ) as dataset:
        dataset.write(data, 1)

    data_uri, bounds = _encode_crop(
        path,
        {"polygon": [[100, 100], [200, 100], [200, 180], [100, 180]],
         "coordinate_space": "georeferenced", "crs": "EPSG:32643",
         "transform": list(transform)[:6]},
    )
    assert (bounds.left, bounds.top, bounds.right, bounds.bottom) == (80, 84, 220, 196)
    crop_bytes = base64.b64decode(data_uri.split(",", 1)[1], validate=True)
    import io
    with Image.open(io.BytesIO(crop_bytes)) as image:
        assert image.size == (140, 112)


def test_non_tiff_georeferenced_flag_does_not_reinterpret_pixel_geometry(tmp_path):
    image_path = _source_image(tmp_path / "thermal.png")
    data_uri, bounds = _encode_crop(
        image_path,
        {"polygon": [[100, 100], [200, 100], [200, 180], [100, 180]],
         "coordinate_space": "georeferenced", "crs": "EPSG:32643"},
    )
    assert (bounds.left, bounds.top, bounds.right, bounds.bottom) == (80, 84, 220, 196)


def test_non_tiff_georeferenced_vlm_crop_fails_closed(tmp_path):
    image_path = _source_image(tmp_path / "thermal.png")
    with pytest.raises(VLMReviewError, match="GeoTIFF affine"):
        _encode_crop(
            image_path,
            {"polygon": [[500100, 4099900], [500200, 4099900], [500200, 4099820], [500100, 4099820]],
             "coordinate_space": "georeferenced"},
        )

def test_project_pattern_memory_survives_new_run_and_is_isolated_between_projects(tmp_path):
    _source_image(tmp_path / "reference.png")
    ledger_path = tmp_path / "vlm-memory.sqlite3"
    ledger = VLMReviewLedger(ledger_path)
    saved = ledger.save_pattern(
        project_id="site-project-a",
        job_id="job-orthomosaic-a",
        name="Narrow edge heating",
        description="A narrow thermal region along the outside edge of a PV module.",
        target_class_index=1,
        target_class_name="Junction Box Hot",
        detections=[_detection(tmp_path / "reference.png")],
    )

    reopened = VLMReviewLedger(ledger_path)
    patterns = reopened.list_patterns("site-project-a")
    assert len(patterns) == 1
    assert patterns[0]["pattern_id"] == saved["pattern_id"]
    assert patterns[0]["example_count"] == 1
    assert reopened.list_patterns("another-site-project") == []

    memory = reopened.get_pattern("site-project-a", saved["pattern_id"])
    assert memory is not None
    assert memory["examples"][0]["image_url"].startswith("data:image/jpeg;base64,")
    assert reopened.get_pattern("another-site-project", saved["pattern_id"]) is None


def test_pattern_proposals_are_conversation_bound_exact_and_single_use(tmp_path):
    ledger = VLMReviewLedger(tmp_path / "vlm-proposals.sqlite3")
    conversation_id = str(uuid.uuid4())
    changes = [{
        "detection_id": "d-10", "class_index": 2, "expected_class_index": 0,
    }]
    proposal_id = ledger.create(
        conversation_id=conversation_id, job_id="job-10", changes=changes,
    )
    assert proposal_id

    ledger.validate(proposal_id, conversation_id=conversation_id, job_id="job-10", changes=changes)
    with pytest.raises(VLMReviewError):
        ledger.validate(
            proposal_id, conversation_id=str(uuid.uuid4()), job_id="job-10", changes=changes,
        )
    with pytest.raises(VLMReviewError):
        ledger.validate(
            proposal_id, conversation_id=conversation_id, job_id="job-10",
            changes=[{"detection_id": "d-10", "class_index": 2, "expected_class_index": 1}],
        )

    ledger.validate(
        proposal_id, conversation_id=conversation_id, job_id="job-10", changes=changes, consume=True,
    )
    with pytest.raises(VLMReviewError):
        ledger.validate(
            proposal_id, conversation_id=conversation_id, job_id="job-10", changes=changes,
        )



def test_store_batch_reclassification_is_atomic_audited_and_rejects_stale_source_class(tmp_path):
    from thermoai.store import SQLiteStore, StoreError

    store = SQLiteStore(tmp_path / "store.sqlite3")
    project = store.create_project("VLM site")
    source = tmp_path / "thermal.png"
    source.write_bytes(b"synthetic image fixture")
    job_id = "vlm-inference-job"
    run_id = store.create_inference_run_job_if_idle(
        job_id, project["id"], "ortho_only", None, {"source": "test"},
    )
    store.persist_inference_result(job_id, {
        "assets": [{
            "asset_path": str(source), "status": "completed", "coordinate_space": "source_pixels",
            "width": 300, "height": 240,
            "detections": [{
                "id": "det-1", "class_index": 0, "class_id": 100,
                "class_name": "hotspot", "class_display_name": "Hotspot",
                "confidence": 0.9,
                "polygon": [[100, 100], [200, 100], [200, 180], [100, 180]],
            }],
        }]
    })
    store.update_job(job_id, status="completed", phase="completed", message="Inference complete")

    result = store.batch_reclassify_detections(job_id, [{
        "detection_id": "det-1", "class_index": 1, "expected_class_index": 0,
        "class_id": 101, "class_name": "junction_box_hot",
        "class_display_name": "Junction Box Hot",
    }], rationale="Operator-approved visual pattern correction")
    assert result["changed_count"] == 1
    records = store.list_detections(run_id, limit=10)
    assert records[0]["class_index"] == 1
    with store.connect() as conn:
        events = conn.execute(
            "SELECT action,old_value_json,new_value_json FROM review_events WHERE detection_id=?",
            ("det-1",),
        ).fetchall()
    assert len(events) == 1
    assert events[0]["action"] == "batch_reclassify"
    assert json.loads(events[0]["old_value_json"])["class_index"] == 0
    assert json.loads(events[0]["new_value_json"])["class_index"] == 1

    with pytest.raises(StoreError, match="changed class"):
        store.batch_reclassify_detections(job_id, [{
            "detection_id": "det-1", "class_index": 2, "expected_class_index": 0,
            "class_id": 102, "class_name": "module_hot",
            "class_display_name": "Module Hot",
        }])
    records_after = store.list_detections(run_id, limit=10)
    assert records_after[0]["class_index"] == 1
    with store.connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM review_events WHERE detection_id=?", ("det-1",)
        ).fetchone()[0] == 1
