# Phase 2 Architecture Outline — Co-Registered RGB + VLM Visual Defect Reclassification

## Status
**Planned / Architecture Outline Only** (intentionally inactive until RGB imagery ingestion is enabled).

## Core Principle
Thermal infrared imagery alone cannot separate visually similar localized heating causes (`dirt`, `suspected_soiling`, `vegetation`, `shadow`, `cracked_modules`) from internal cell/hotspot heating without visual confirmation:
- **Stage 1 (Active Today in v2.9.57):** YOLO26-OBB predicts generalized thermal classes for visually ambiguous localized anomalies:
  - **Poly / Crystalline Silicon (`crystalline_silicon`):** Consolidates `dirt`, `suspected_soiling`, `vegetation`, `shadow`, `cracked_modules`, `single_cell_hotspot`, `multicell_hotspot`, `suspected_hotspot`, `shade_induced_module_short_circuit`, and `junction_box_hot` into **`hotspot`** (`Hotspot`, index `1`).
  - **Thin-Film (`thin_film`):** Consolidates `dirt`, `vegetation`, `shadow`, `cracked_modules`, `suspected_hotspot`, and positional cell-hot classes (`36..39`) into **`cell_failure`** (`Cell Failure`, index `21`).
  - Distinct electrical/structural signatures (`diode_failure`, `module_failure`, `module_reverse_polarity`, `string_failure`, `string_reverse_polarity`, `tracker_malfunction`, `table_disorientation`, `combiner_box_offline`, `potential_induced_degradation` / Suspected Crack Module, `coldspot`) remain separate.

## Planned Stage 2 Pipeline (Once RGB Support Is Enabled)
1. **Automatic RGB Co-Registration:**
   - **RGB Orthomosaic Path:** Align RGB GeoTIFFs directly to the thermal orthomosaic via native CRS + affine transformation (`pyproj` + windowed crop reader).
   - **Raw RGB Drone Frame Path:** Match synchronized/overlapping RGB drone frames to the thermal orthomosaic using EXIF/RTK pose priors + `ALIKED/LightGlue` or `SIFT/ORB` homography registration (`raw_frame_registration.py`).
2. **Synchronized Thermal + RGB Evidence Extraction:**
   - For every Stage-1 generalized `hotspot` (Poly) or `cell_failure` (Thin-Film) OBB, project the polygon into the co-registered RGB orthomosaic and top-2 nadir RGB raw frames to build a paired `[Thermal Crop | RGB Visual Crop]` composite strip with calibrated `T_max` and `Delta_T`.
3. **VLM Visual Cause Classification (`qwen2.5vl:7b` / Fine-Tuned LoRA):**
   - Pass the synchronized `[Thermal | RGB]` strip + IEC/Site RAG rules to the standalone VLM Auditor (`/api/v1/vlm/chat`) to inspect the module surface:
     - Visible bird droppings / dust layer -> reclassify to `dirt` or `suspected_soiling`.
     - Visible plant / grass / branch overhang -> reclassify to `vegetation`.
     - Visible pole / cable / tracker shadow -> reclassify to `shadow`.
     - Visible shattered/spiderweb glass -> reclassify to `cracked_modules`.
     - Clean unobstructed glass over heated cell(s) -> confirm electrical `hotspot` (Poly) or `cell_failure` (Thin-Film).
4. **Human Approval & Audit Trail:**
   - Stage VLM visual reclassifications as approval-gated proposals (`vlm_pending_actions`) or batch-triage cards before exporting final WGS84 GeoJSON / KML deliverables.
