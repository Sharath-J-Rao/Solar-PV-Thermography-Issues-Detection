# Implementation log — v2.1.10.40

## Three PDF-derived implementation items

1. **Read-only defect guidance registry** (`thermoai/defect_reference.py`)
   - Separates crystalline-silicon and thin-film advisory guidance.
   - Maps PDF recommendations to existing canonical class names without editing `config/classes.json`.
   - Includes thin-film cell-hot subcategories (ARC variation, connector damage, glass breakage, scratches, voids, scribes, P4 categories and soiling).
   - Returns defensive copies and no guidance for unknown or unsupported technology/class combinations.

2. **Validated guidance API** (`GET /api/v1/defect-guidance`)
   - Normalizes the module type and validates class names against the canonical 41-class map.
   - Returns advisory guidance only; unknown technology/class combinations do not trigger category guesses.

3. **Detect & Review guidance panel** (`thermoai/ui.py`)
   - Displays thermal-pattern notes, field-check recommendations, thin-film reference severity and applicable cell-hot subcategories.
   - Binds the lookup to the technology saved for the inference run, avoiding selector changes affecting prior detections.
   - Labels guidance as advisory and not an automated diagnosis or class remapping.

## PDF interpretation safeguards

- The guide's thin-film `>40 °C` note is surfaced as text only. It is not used to auto-assign severity because a verified radiometric measurement is not guaranteed for every image.
- Potential causes and action recommendations are displayed as things to investigate, not asserted diagnoses.
- The reference PDF's production-loss ranges are not converted into app calculations.
- The document's sample subcategories are optional reviewer descriptors, not new detector classes.

## Validation

- Focused reference/API/UI/module tests: 16 passed.
- Full pytest suite: 215 passed, 3 skipped, 88 warnings (16.95 s).
- Rendered browser script `node --check`: passed.
- Python compileall: passed.
- Skips are three tests requiring optional `ultralytics`.
