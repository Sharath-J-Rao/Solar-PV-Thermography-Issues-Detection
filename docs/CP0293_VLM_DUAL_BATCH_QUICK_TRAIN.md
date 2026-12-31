# CP0293 — batch VLM label separation and quick training
- VLM corpus export uses original annotated GeoJSON labels when available; YOLO feedback is unchanged.
- GeoJSON-graded batch rows are collected after comparison instead of collecting unverified predictions first.
- Quick Train VLM runs a 50-step Qwen2.5-VL-7B QLoRA experiment using reviewed positives, with the existing site-held-out split and no automatic model merge. Advanced settings remain accessible.
- Existing completed runs without original annotation provenance require reprocessing in the default GeoJSON-reference-only mode for fully detailed labels.
- Thermal-only visual evidence qualification, full learning-chat workspace, and orchestration of both model training runs remain pending.
- Validation: 11 targeted tests passed; bundled JavaScript passed node --check. Live training time and accuracy are not yet measured.
