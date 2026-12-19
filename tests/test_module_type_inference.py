from __future__ import annotations

from fastapi.testclient import TestClient

from thermoai.api import create_app
from thermoai.config import canonical_class_entries
from thermoai.inference import (
    InferenceError,
    filter_detections_for_module_type,
    module_type_excluded_class_indices,
)
from thermoai.module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, module_type_warning
from thermoai.obb import OBBDetection


class _ClassMap:
    # Use the real taxonomy so the tests cover all technology-specific indices.
    model_by_index = {
        int(item["model_index"]): {"name": str(item["name"])}
        for item in canonical_class_entries()
    }


def _index(name: str) -> int:
    return next(index for index, entry in _ClassMap.model_by_index.items() if entry["name"] == name)


def _detection(class_name: str) -> OBBDetection:
    return OBBDetection(((10, 10), (20, 10), (20, 20), (10, 20)), 0.9, _index(class_name))


def test_thin_film_suppresses_only_the_defined_inapplicable_issue_classes() -> None:
    excluded_names = MODULE_TYPE_EXCLUDED_CLASS_NAMES["thin_film"]
    applicable_names = {"dirt", "vegetation", "shadow", "suspected_hotspot", "central_harness_hot"}
    detections = [_detection(name) for name in sorted(excluded_names | applicable_names)]

    filtered = filter_detections_for_module_type(detections, _ClassMap(), "thin_film")

    assert {next(name for name, index in ((n, _index(n)) for n in applicable_names) if index == item.class_index)
            for item in filtered} == applicable_names
    assert module_type_excluded_class_indices("thin_film", _ClassMap()) == frozenset(
        _index(name) for name in excluded_names
    )


def test_poly_suppresses_only_the_five_cell_failure_classes() -> None:
    excluded_names = MODULE_TYPE_EXCLUDED_CLASS_NAMES["crystalline_silicon"]
    applicable_names = {"hotspot", "diode_failure", "suspected_soiling", "junction_box_hot", "dirt"}
    detections = [_detection(name) for name in sorted(excluded_names | applicable_names)]

    filtered = filter_detections_for_module_type(detections, _ClassMap(), "crystalline_silicon")

    assert {entry["name"] for entry in _ClassMap.model_by_index.values()
            if any(item.class_index == _index(entry["name"]) for item in filtered)} == applicable_names
    assert module_type_excluded_class_indices("poly", _ClassMap()) == frozenset(
        _index(name) for name in excluded_names
    )


def test_mixed_and_other_inference_keep_all_classes_and_mixed_warning() -> None:
    detections = [_detection(name) for name in sorted(
        MODULE_TYPE_EXCLUDED_CLASS_NAMES["thin_film"] | MODULE_TYPE_EXCLUDED_CLASS_NAMES["crystalline_silicon"]
    )]
    assert filter_detections_for_module_type(detections, _ClassMap(), "mixed") == detections
    assert filter_detections_for_module_type(detections, _ClassMap(), "other") == detections
    assert "detections may vary" in module_type_warning("mixed").casefold()
    assert module_type_warning("thin_film") is None


def test_incomplete_taxonomy_does_not_silently_omit_required_filter() -> None:
    from types import SimpleNamespace

    incomplete = SimpleNamespace(model_by_index={1: {"name": "hotspot"}})
    try:
        module_type_excluded_class_indices("thin_film", incomplete)
    except InferenceError as exc:
        assert "diode_failure" in str(exc)
    else:
        raise AssertionError("A partial module taxonomy must not silently skip a required filter")


def test_inference_endpoint_requires_module_type_before_queueing(tmp_path) -> None:
    app = create_app(tmp_path / "module-type.sqlite")
    client = TestClient(app)

    missing = client.post("/api/v1/detect", json={})
    assert missing.status_code == 422
    assert "Select the PV module technology" in missing.json()["detail"]
    assert app.state.store.list_active_worker_jobs() == []

    invalid = client.post("/api/v1/detect", json={"module_type": "amorphous_guess"})
    assert invalid.status_code == 422
    assert "Select the PV module technology" in invalid.json()["detail"]


def test_ui_exposes_required_module_type_and_folder_dataset_mode() -> None:
    from thermoai.ui import render_ui_html

    html = render_ui_html()
    assert 'id="moduleType" required' in html
    assert 'value="thin_film"' in html
    assert 'value="mixed"' in html
    assert 'id="mdInputMode"' in html
    assert 'id="mdSourceRoot"' in html
    assert 'id="mdModuleType"' in html
    assert "/api/v1/dataset/make-folder" in html
    assert "module_type" in html


def test_ui_uses_sse_progress_with_a_compatibility_polling_fallback():
    from thermoai.ui import render_ui_html

    html = render_ui_html()
    assert "function waitForJobEvents(jobId, onUpdate)" in html
    assert "/events/stream" in html
    assert "EventSource automatically reconnects" in html or "EventSource.CLOSED" in html
    assert "compatibility status polling" in html
