# SolarPV status — 2.1.10.62

This is the main implementation release for Batch 4 (AI and automation).

Focused validation is recorded in `VALIDATION_v2.1.10.62.md`. Actual RTX 4090 speedup and solar-defect precision/recall parity remain unmeasured and require target GPU and labelled validation data.

Per-band GeoTIFF scale/offset tags affect display/inference values but do not prove Celsius calibration; overflowed transformed samples are now invalidated rather than counted as usable pixels.

See `IMPLEMENTATION_LOG_v2.1.10.62.md`, `EXPERT_AUDIT_v2.1.10.62.md`, `RELEASE_NOTES_v2.1.10.62.md`, `IMPLEMENTATION_GAPS_v2.1.10.62.md` and `TRAINING_PERFORMANCE_DIAGNOSTICS.md`.
