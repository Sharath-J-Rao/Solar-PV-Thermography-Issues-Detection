# Progress snapshot — v2.1.10.61.1.15

Audit/progress build only; main implementation numbering remains reserved for v2.1.10.62+.

This checkpoint adds finite-value validity after applying GeoTIFF per-band scale/offset metadata so overflow samples cannot enter detection-quality counts. It retains the scale/offset display transform, raw-DN calibration gate, RAM-aware prefetch and palette/cache fixes.

See `RELEASE_NOTES_v2.1.10.61.1.15.md`, `EXPERT_AUDIT_v2.1.10.61.1.15.md`, `VALIDATION_v2.1.10.61.1.15.md` and `IMPLEMENTATION_GAPS_v2.1.10.61.1.15.md`.
