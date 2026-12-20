# HelioRise 2.9.67.22 · Cycle 41

Audit in progress on codex/solar-pv-2.9.67.22. Local 2.9.67.21 superseded GitHub 8198e6a. Sync commit 1ba6c92 preserved the repository README structure and GitHub-only checks. Corrections 1496543 and 8e91d57. [CI](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/50568946645) and [security](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/50568946692) passed.

Windows Python 3.10 CPU suite passed 728 with 24 skipped, zero failed, 406 warnings. Rasterio emitted a Windows native diagnostic during initialization although raster checks and pytest finished successfully. Investigate that environment before deployment. Ruff and scoped mypy passed. Review displayed actual raster pixels in headless Chrome. High zoom and rapid site switching need separate verification.

Two real surveys produced 58 valid polygons, 63 tiles and 105 overlapping OBB labels. Training preparation split 50/13 with no shared file hashes. This does not measure spatial independence or accuracy. Known crops from three mosaics registered with SIFT within 0.012 px forward and rounded to zero reverse error. Independent drone frames require separate confirmation.

Local median timings on equal outputs were 884.4 to 2.526 ms for a 1024-square collar mask (five runs), 300.28 to 2.46 ms for 600 exact pairs (three runs, sequential lookup comparison). No GPU benchmark.

Next inspect thermoai/plugins/raw_frame_registration.py and the Review tile lifecycle in thermoai/web/index.html. Verify camera-frame registration, manual edits, zoom and reload on matching surveys. CUDA training, real inference, external delivery and two clean whole-application passes remain pending. Automated checks do not establish line-by-line coverage.

[Change record](docs/HelioRise_changes_2.9.67.22.md) · [Coverage](docs/AUDIT_COVERAGE.tsv)
