from thermoai.defect_reference import get_defect_guidance
import pytest


def test_crystalline_guidance_is_advisory_and_does_not_change_class_ids():
    guidance = get_defect_guidance("crystalline_silicon", "substring_short_circuit")
    assert guidance is not None
    assert "electrical" in guidance["recommended_check"].casefold()
    assert "reference_severity" not in guidance


def test_thin_film_cell_hot_exposes_field_subcategories_without_severity():
    guidance = get_defect_guidance("thin_film", "full_edge_cell_hot")
    assert "reference_severity" not in guidance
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
    assert body["available"] is True
    assert "reference_severity" not in body

    unknown = client.get("/api/v1/defect-guidance", params={
        "module_type": "thin_film", "class_name": "not_a_real_class"
    })
    assert unknown.status_code == 422

    unsupported = client.get("/api/v1/defect-guidance", params={
        "module_type": "mixed", "class_name": "hotspot"
    })
    assert unsupported.status_code == 200
    assert unsupported.json()["available"] is False


def test_defect_guidance_never_assigns_severity_or_uses_temperature_thresholds():
    guidance = get_defect_guidance("thin_film", "full_edge_cell_hot")
    assert guidance is not None
    assert "reference_severity" not in guidance
    assert "severity_meaning" not in guidance
    assert "temperature_delta_severity_advisory" not in guidance
    assert "temperature_delta_note" not in guidance

def test_crystalline_pdf_priority_tiers_are_exposed_for_canonical_detector_names():
    assert get_defect_guidance("crystalline_silicon", "string_failure")["reference_priority"] == 1
    assert get_defect_guidance("crystalline_silicon", "module_reverse_polarity")["reference_priority"] == 2
    assert get_defect_guidance("crystalline_silicon", "suspected_soiling")["reference_priority"] == 3
    assert get_defect_guidance("crystalline_silicon", "missing_module")["reference_priority"] == 1
    assert get_defect_guidance("crystalline_silicon", "table") is None


def test_thin_film_subcategory_glossary_has_definitions_and_source_disclaimer():
    guidance = get_defect_guidance("thin_film", "full_interior_cell_hot")
    glossary = {item["name"]: item for item in guidance["cell_hot_subcategory_guidance"]}
    assert glossary["Light visible through scribes"]["category"] == "Thin-film / process"
    assert "cosmetic" in glossary["Light visible through scribes"]["definition"].casefold()
    assert "manufacturer warranty" in glossary["Light visible through scribes"]["definition"]
    assert "another client" in guidance["source_disclaimer"]
    assert guidance["impact_is_site_specific"] is True


def test_high_voltage_guidance_includes_qualified_personnel_caution():
    for module_type, class_name in (
        ("crystalline_silicon", "junction_box_hot"),
        ("crystalline_silicon", "potential_induced_degradation"),
        ("thin_film", "centre_brace_hot"),
    ):
        guidance = get_defect_guidance(module_type, class_name)
        assert "qualified personnel" in guidance["high_voltage_caution"]


def test_thin_film_reference_impact_is_not_a_production_loss_calculation():
    guidance = get_defect_guidance("thin_film", "string_failure")
    assert "100% loss" in guidance["reference_impact_note"]
    assert guidance["impact_is_site_specific"] is True
    assert "quantify generation loss" in guidance["diagnosis_warning"]


