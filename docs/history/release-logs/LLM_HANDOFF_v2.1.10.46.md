# SolarPV LLM handoff — v2.1.10.46

Start from this release. Read `STATUS.md`, `AUDIT_v2.1.10.46.md`, `IMPLEMENTATION_LOG_v2.1.10.46.md`, `RELEASE_NOTES_v2.1.10.46.md`, `VALIDATION_v2.1.10.46.md` and `DUPLICATION_AUDIT_v2.1.10.46.md`.

## Hard user constraints
- Do not run pytest or modify test files further unless the user explicitly asks. `.46` adds test cases but the suite was not run.
- TensorRT remains optional and must not become a default dependency.
- Do not add severity scoring or Delta-T severity automation.
- Thin-film hotspot-like to PID (class ID 7) remapping is on hold; if later authorized, it is inference-only and must not alter dataset labels/training masks.
- Poly and Thin-film datasets remain physically and augmentation-group separated; mixed inference remains supported with the detection variability warning.
- Desktop mode remains the default; hosted mode is opt-in.

## What .46 adds
- Bounded inference raster reader pool (1–4 worker threads, bounded four-batch prefetch), persistent thread-owned readers, deterministic source order and cleanup.
- Shared palette/alpha/global-contrast conversion helper for inference, preview, XYZ tiles and annotation overview.
- Duplication scan and test-related edits documented; no test execution.
- Versioned audit/release/validation/implementation log/LLM handoff and preserved historical PDF/log files.

## Continue next (priority order)
1. Finish independent inference/training service extraction so child processes no longer import/build API runtime closures.
2. Continue modularizing API and store into domain routers/repositories; preserve endpoints and database migration compatibility.
3. Complete optional hosted deployment: multi-service topology, durable shared storage/queue, object-store access and tenant-aware auth. Do not present single-service Compose as full scale-out hosting.
4. Complete Windows worker lifecycle acceptance on target Windows versions.
5. Validate CUDA/ONNX numerical parity on NVIDIA hardware; CUDA remains optional.
6. Decide a separate ModalityConfig/multi-band architecture only when user authorizes it; current model remains 3-channel uint8. Do not silently reinterpret float reflectance.
7. Implement PIX4Dmapper/PIX4Dmatic/Metashape calibrated ray–DSM projection after core production hardening; use calibration/pose metadata ingestion and avoid homography-only fallback on repetitive PV rows.
8. Implement MCP Co-Pilot and AI-controlled training as separate future workstreams, approval-gated and auditable.
9. Add large-footprint cross-tile OBB handling while preserving strict internal seam rejection.
10. Continue source/production qualification using representative Poly, Thin-film and Mixed site data.

## Known partial/deferred items
- Training and inference runners use a headless host but execution closure/dependency setup is still owned by `api.py`; extraction is partial.
- Full API/UI/store decomposition is incomplete; route split is incremental.
- Docker Compose currently provides one hosted app service, not isolated API/inference/training services.
- Direct S3/GCS streaming and Postgres/PostGIS are not implemented.
- Full RGB/reflectance/multiband tensors and WarpedVRT fusion are not implemented; current detector is 3-channel uint8.
- PIX4D/Metashape, MCP co-pilot, AI-controlled training and TensorRT remain planned/deferred.
- No production certification: Windows, GPU, real-site and cloud security acceptance remain external work.

## Reference files
- `reference/SolarPV_v2.1.10.38_Production_Code_Audit_Blueprint.pdf`
- `reference/defects-and-remediations.pdf`
