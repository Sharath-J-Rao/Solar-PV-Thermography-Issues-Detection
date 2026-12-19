# Implementation log — Solar PV Thermography Detection App v2.1.10.3

## Scope and preservation rules
- The current 41-class taxonomy remains authoritative; no class IDs, names or ordering are changed.
- v2.1.10.1 selectable training variants, optimizers and virtual split strategies are retained.
- v2.1.10.2 Negative Samples region clipping and 1024×1024 orthomosaic crop tiling are retained.
- Option 2 remains raw-image-primary with unmatched orthomosaic detections used only as gap-fill.
- The future external production-platform adapter is not bound to an unknown destination.

## Production persistence work in this working copy
- Database schema v2 adds 41-class support, datasets, model versions, jobs, run-assets and exports while preserving prior records.
- Inference results, review decisions, training runs, model outputs and exports are wired to persistent project/run/job records.
- API recovery rebuilds review state from persisted detections; active in-process jobs are marked interrupted after restart.

## User-directed change: remove severity
- Removed severity from the review UI, API request/response, inference result payload, GeoJSON/CSV/JSON exports, application settings and active schemas.
- Review now records only status and inspector notes.
- Database schema v3 removes the severity column and stores notes directly in `detections.notes`. Existing status, geometry, class, confidence and measurement records are preserved; existing notes are extracted from the prior review JSON.
- Historical review-event JSON is scrubbed of severity keys while preserving review status and notes.
- Removed the unused severity policy and unused severity post-processing module.

## Verification status
- Static source compilation, JSON schema/config parsing, UI JavaScript syntax and fresh/upgrade SQLite migration checks are to be recorded after the current patch is complete.
- Windows GUI and site-level production workflows are not claimed as tested by this working environment.
