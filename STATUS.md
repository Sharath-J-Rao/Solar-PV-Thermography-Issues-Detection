# SolarPV status — 2.1.10.61.1.15

This is an audit/progress build. Main implementation numbering resumes at v2.1.10.62.

Focused validation is recorded in `VALIDATION_v2.1.10.61.1.15.md`. Actual RTX 4090 speedup and solar-defect precision/recall parity remain unmeasured and require target GPU and labelled validation data.

Per-band GeoTIFF scale/offset tags affect display/inference values but do not prove Celsius calibration; overflowed transformed samples are now invalidated rather than counted as usable pixels.

See `PROGRESS_SNAPSHOT_v2.1.10.61.1.15.md`, `EXPERT_AUDIT_v2.1.10.61.1.15.md`, `RELEASE_NOTES_v2.1.10.61.1.15.md` and `TRAINING_PERFORMANCE_DIAGNOSTICS.md`.
