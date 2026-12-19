# Release notes — v2.1.10.20

## Highlights

- Backup and restore reject symbolic links/non-regular managed DB and settings files.
- Support bundles skip linked log paths, verify opened file identity before tail reads, and keep their output beneath the selected application home.
- Added CodeQL Python and GitHub Actions security analysis, a high-confidence Bandit source scan, pip-audit dependency checks for inference/imaging, training and localization profiles, and weekly Dependabot updates.
- Updated all active application/installer version markers to `2.1.10.20`.

## Preserved

The v2.1.10.2+ feature baseline and all `.19` features remain unchanged: canonical 41-class taxonomy, YOLO26-OBB N/S/M/L/X, seven optimizer choices, folder-level automatic training supervision, three inference modes, raw-image-primary Option 2, orthomosaic gap-fill, geospatial outputs, review history, Make Dataset validation, Reviewed Missed Issues training supplement and original/annotated image ZIP export.

## Deferred

AI Review Assistant/chat integration and Gemini-assisted reclassification remain scheduled for the final implementation stage; this release adds no AI code or credentials.

## Validation boundary

Python compilation, YAML/TOML parsing, version metadata checks and ZIP integrity passed. No tests were executed or changed. New security workflows are configured but their GitHub Actions results are pending. Windows symlink/reparse-point behavior, runtime and field acceptance remain open.
