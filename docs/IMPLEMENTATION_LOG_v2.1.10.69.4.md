# Implementation log - v2.1.10.69.4

## Scope

This integration brings the VLM Review and AI training experiment work into the existing worker-service branch and fixes application source installation so that the launched application is not tied to the extracted ZIP directory.

## Implemented in source

- Added a separate conversational VLM Review subtab inside Detect & Review.
- Added bounded, 20%-buffered thermal crops using windowed reads for TIFF sources; a VLM pass accepts up to 100 selected detections and sends crops to the vision provider in batches of 16.
- Added project-scoped visual Pattern Library metadata and representative JPEG evidence in a separate SQLite database; application backup/restore now includes this sidecar.
- Added read-only VLM pattern analysis, proposal-bound batch reclassification with expected-source-class checks, and operator-approved pattern saving.
- Added MCP Co-Pilot tools for visual pattern listing/analysis and approval-bound batch reclassification/pattern saving.
- Added source dataset experiment planning, per-run confirmation, dataset fingerprint checks, and validation-artifact comparison for completed planned runs.
- Added hosted browser bearer-token entry for the existing single-host token model and authenticated request handling in the UI.
- Added a versioned source-copy helper at `<permanent app folder>/app/<version>`; main and optional installers install packages non-editably from that permanent copy into the permanent `venv` and launch from it.
- Added CI checks for the source installer and a release ZIP artifact job that runs only after test, YOLO runtime and static-quality jobs succeed.

## Explicit limitations

- Experiment planning currently supports the default training project only.
- The hosted configuration remains single-host/single trusted-operator oriented; it does not implement multi-tenant isolation, enterprise identity or per-user RBAC.
- VLM analysis is bounded to 100 detections per pass. The UI uses a class-diverse candidate sample and must not imply that later pages were inspected when more detections remain.
- Provider credentials remain server-side environment secrets. The configured provider model must accept image input for VLM Review.
- Real-site data acceptance, full hosted security acceptance and target-machine Windows hardware installation remain operator validation tasks.
