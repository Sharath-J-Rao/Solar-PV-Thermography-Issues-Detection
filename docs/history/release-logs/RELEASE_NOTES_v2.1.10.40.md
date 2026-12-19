# SolarPV v2.1.10.40 — PDF-derived reviewer guidance

## Added

- Added a read-only advisory field-guidance registry sourced from the supplied `reference/defects-and-remediations.pdf`.
- Added `GET /api/v1/defect-guidance`, validating module technology and class name against the canonical 41-class taxonomy.
- Added a Detect & Review guidance panel that displays matching thermal-pattern notes, recommended field checks, thin-film reference severity and thin-film cell-hot subcategories.
- Thin-film guidance notes the source guide's `>40 °C` severity-3 threshold, but explicitly requires a confirmed radiometric Celsius measurement. The application does not infer temperature delta from a palette or raw digital numbers.
- Guidance is tied to the module technology selected for the inference run.

## Safety and compatibility

- Guidance is advisory only. It never changes detection class, confidence, stable class ID, model output, training annotation, supervision mask or augmentation.
- No cause, production-loss percentage or severity is automatically diagnosed.
- Unknown and technology-inapplicable class combinations return no specific guidance instead of guessing.
- Existing detector taxonomy and older review/API consumers remain unchanged.
- TensorRT remains optional/deferred.

## Validation

- Full pytest suite: 215 passed, 3 skipped, 88 warnings.
- Skips: three Ultralytics-dependent tests; Ultralytics is not installed in this environment.
- Browser JavaScript: `node --check` passed.
- Python compilation: `compileall` passed.
- No native Windows, CUDA hardware or real-site production validation is claimed.
