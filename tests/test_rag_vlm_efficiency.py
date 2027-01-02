"""Tests for RAG module_type hard-filtering, dead cat1/2/3 removal, and VLM prompt caching layout."""
from __future__ import annotations

from pathlib import Path
import ast


def test_module_type_bucket_and_class_filtering() -> None:
    from thermoai.hybrid_pipeline import filter_classes_for_module_type, module_type_bucket

    assert module_type_bucket("crystalline_silicon") == "csi"
    assert module_type_bucket("mono PERC") == "csi"
    assert module_type_bucket("thin_film") == "thin_film"
    assert module_type_bucket("CdTe") == "thin_film"
    assert module_type_bucket("other") is None
    assert module_type_bucket(None) is None

    sample = [
        {"name": "hotspot"},
        {"name": "diode_failure"},
        {"name": "cell_failure"},
        {"name": "full_edge_cell_hot"},
        {"name": "string_failure"},
    ]
    csi = [c["name"] for c in filter_classes_for_module_type(sample, "crystalline_silicon")]
    assert "hotspot" in csi and "diode_failure" in csi and "string_failure" in csi
    assert "cell_failure" not in csi and "full_edge_cell_hot" not in csi

    tf = [c["name"] for c in filter_classes_for_module_type(sample, "thin_film")]
    assert "cell_failure" in tf and "full_edge_cell_hot" in tf and "string_failure" in tf
    assert "hotspot" not in tf and "diode_failure" not in tf

    # Unknown tech keeps all classes; exclusive-only fallback keeps list non-empty.
    assert len(filter_classes_for_module_type(sample, "other")) == len(sample)
    assert [c["name"] for c in filter_classes_for_module_type([{"name": "cell_failure"}], "csi")] == ["cell_failure"]


def test_retrieve_context_filters_opposite_tech_and_keeps_shared(tmp_path: Path) -> None:
    from thermoai.hybrid_pipeline import HybridRAGStore

    rag = HybridRAGStore(tmp_path)
    rag.upsert_rule(
        "p1",
        rule_id="sot-v2-csi-signatures",
        standard="Internal QC (All c-Si)",
        title="c-Si Classification Rules",
        guidance="c-Si bypass diode rule",
        classes=["hotspot", "diode_failure"],
    )
    rag.upsert_rule(
        "p1",
        rule_id="sot-v2-thinfilm-signatures",
        standard="Internal QC (Thin-Film)",
        title="Thin-Film Classification Rules",
        guidance="CdTe cell_failure rule",
        classes=["cell_failure"],
    )
    rag.upsert_rule(
        "p1",
        rule_id="sot-v2-multimodule-and-capture",
        standard="HelioRise Multi-Module Rules",
        title="String/Tracker Separation",
        guidance="String hot rule",
        classes=["string_failure"],
    )

    csi_ids = {r["rule_id"] for r in rag.retrieve_context(project_id="p1", module_type="crystalline_silicon", top_k=5)}
    assert csi_ids == {"sot-v2-csi-signatures", "sot-v2-multimodule-and-capture"}

    tf_ids = {r["rule_id"] for r in rag.retrieve_context(project_id="p1", module_type="thin_film", top_k=5)}
    assert tf_ids == {"sot-v2-thinfilm-signatures", "sot-v2-multimodule-and-capture"}

    all_ids = {r["rule_id"] for r in rag.retrieve_context(project_id="p1", module_type=None, top_k=5)}
    assert len(all_ids) == 3


def test_vlm_prompts_move_static_rag_into_system_and_drop_dead_cat_scoring() -> None:
    root = Path(__file__).resolve().parents[1] / "thermoai"
    hp_src = (root / "hybrid_pipeline.py").read_text(encoding="utf-8")
    assert '"cat3" in str(' not in hp_src and '"cat2" in str(' not in hp_src and '"cat1" in str(' not in hp_src

    vs_src = (root / "vlm_service.py").read_text(encoding="utf-8")
    ast.parse(vs_src, filename="vlm_service.py")
    assert "Relevant IEC TS 62446-3 & Site RAG rules:" not in vs_src
    assert 'f"{mem_block}"' in vs_src and 'f"{crop_meta_line}\\n\\n"' in vs_src

    vr_src = (root / "vlm_review.py").read_text(encoding="utf-8")
    ast.parse(vr_src, filename="vlm_review.py")
    assert "Retrieved IEC TS 62446-3 & Site RAG Triage Rules:" not in vr_src
    assert "Site RAG Classification Rules:" in vr_src and "_filtered_taxonomy" in vr_src
