# Release notes — v2.1.10.6

This stage connects the existing Detect & Review Draw Box workflow to a separate review-derived training source. It does not replace the existing annotation tool or dataset builder.

### Changes
- Added “Add existing drawn box to Reviewed Missed Issues” beside the existing review controls.
- Saves the already-drawn manual OBB through the canonical annotation exporter.
- Creates one 1024×1024 sample with the correct full 41-class ordering and one active class for folder-level supervision.
- Registers the correction as training-only so it never enters validation.
- Repeat saves reuse the same sample and do not create duplicate crops, labels or review-event records.
- Removed the duplicate review-dataset exporter module.

### Preserved
- N/S/M/L/X model selection; seven optimizer choices; both virtual split strategies.
- Folder-level selective supervision.
- Negative Samples clipping and 1024×1024 orthomosaic tiling.
- Existing OBB tools, annotation workspace and three inference modes.
- Raw-image-primary Option 2 with orthomosaic gap-fill.
- Full 41-class taxonomy and zero-based model indices 0–40.

### Known outstanding work
See `IMPLEMENTATION_LOG_v2.1.10.6.md` and `BUILDER_PACK_V2.1_IMPLEMENTATION_REGISTER.md`. This is a staged implementation build, not the complete production release.
