from thermoai.defect_reference import get_defect_guidance


def test_crystalline_guidance_is_advisory_and_does_not_change_class_ids():
    guidance = get_defect_guidance("crystalline_silicon", "substring_short_circuit")
    assert guidance and guidance["severity_is_advisory"] is True
    assert "electrical" in guidance["recommended_check"].casefold()
    assert guidance["reference_severity"] is None


def test_thin_film_cell_hot_exposes_field_subcategories_and_reference_severity():
    guidance = get_defect_guidance("thin_film", "full_edge_cell_hot")
    assert guidance["reference_severity"] == 2
    assert "ARC Variation" in guidance["cell_hot_subcategories"]
    assert "Light visible through scribes" in guidance["cell_hot_subcategories"]


def test_guidance_does_not_guess_unknown_or_cross_technology_classes():
    assert get_defect_guidance("thin_film", "hotspot") is None
    assert get_defect_guidance("crystalline_silicon", "full_edge_cell_hot") is None
    assert get_defect_guidance("mixed", "hotspot") is None


def test_guidance_results_are_defensive_copies():
    first = get_defect_guidance("thin_film", "partial_edge_cell_hot")
    first["cell_hot_subcategories"].append("FAKE")
    second = get_defect_guidance("thin_film", "partial_edge_cell_hot")
    assert "FAKE" not in second["cell_hot_subcategories"]


def test_defect_guidance_api_validates_taxonomy_and_returns_advisory_only(tmp_path):
    from fastapi.testclient import TestClient
    from thermoai.api import create_app

    client = TestClient(create_app(tmp_path / "defect-guidance.sqlite"))
    thin_film = client.get("/api/v1/defect-guidance", params={
        "module_type": "thin_film", "class_name": "full_edge_cell_hot"
    })
    assert thin_film.status_code == 200
    body = thin_film.json()
    assert body["reference_severity"] == 2
    assert body["severity_is_advisory"] is True

    unknown = client.get("/api/v1/defect-guidance", params={
        "module_type": "thin_film", "class_name": "not_a_real_class"
    })
    assert unknown.status_code == 422

    unsupported = client.get("/api/v1/defect-guidance", params={
        "module_type": "mixed", "class_name": "hotspot"
    })
    assert unsupported.status_code == 200
    assert unsupported.json()["available"] is False


def test_thin_film_delta_threshold_is_advisory_and_requires_radiometric_confirmation():
    guidance = get_defect_guidance("thin_film", "full_interior_cell_hot")
    note = guidance["temperature_delta_note"]
    assert ">40 °C" in note
    assert "confirmed radiometric Celsius measurement" in note
    assert guidance["reference_severity"] == 2
