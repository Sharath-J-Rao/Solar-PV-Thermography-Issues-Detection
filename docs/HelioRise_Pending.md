# HelioRise handoff for Gemini Carbon

Use alongside the reusable prompt only for this project. Confirm the latest input before changing it. Last reviewed version 2.9.67.22, branch codex/solar-pv-2.9.67.22, commit 395db2d. Do not replace it with stale main. Read output/HelioRise_verification.md when available.

Verified at that checkpoint: GitHub CI and security, ZIP extraction and startup, Review overview and zoom on three mosaics, mixed local and shared master GeoJSON discovery and one retained label per synthetic block. The batch fixture used an empty detector. Keep private imagery local.

## Priorities
1. Investigate M1 rejected indices 0, 799, 899 and 1099. Only 8/12 sampled originals registered. Maximum return error 0.776 px measures reversibility. Independently validate panel identity, absolute position, multi-frame selection and full-flight coverage. Never silently map weak matches.
2. Verify real detector remapping before Review, persistence and exported coordinates. Compare IDs and geometries across 1:1 and 1:many folders, adjacent footprints, nodata, holes, partial overlaps and differing CRS. Check rapid switching, startup selection and remaining UI controls.
3. Investigate Windows Rasterio diagnostic and skipped tests. Validate fresh and fine-tune GPU runs, pause, resume, cancellation and chart values against worker logs and exports.
4. Measure all four supervision masks and optional masking against independently labeled data. Benchmark VLM and AI Advisor latency, token cost and correctness on repeatable tasks. Identify required data and hardware before claiming accuracy.
