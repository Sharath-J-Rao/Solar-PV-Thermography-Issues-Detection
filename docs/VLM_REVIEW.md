# Visual Language Model (VLM) Review

## Purpose and UI boundary

VLM Review is a separate subtab inside Detect & Review. It is a conversational, operator-directed review surface; it is not a replacement for the detector and does not silently edit detections. The operator describes a visual pattern or asks for a comparison. The VLM returns evidence-backed suggestions and, when appropriate, stages an approval-bound batch action.

The workflow is taxonomy-agnostic. It must not assume a specific defect class such as junction-box hot. It can compare candidate detections across their current source classes and propose a target class only when the visual evidence is sufficiently clear.

## Image evidence and source geometry

For each selected detection, the service reads a crop from the original source thermal raster using a windowed read rather than loading a large orthomosaic into memory. The crop adds a 20% buffer on each side of the detection bounds, clipped to the available raster extent. The crop is resized and bounded before being sent to the configured vision-capable model. Original detection IDs, source classes, confidence values and geometry remain the authority in SolarPV.

A review pass accepts at most 100 detection IDs. Crop requests are sent in bounded groups of 16. The UI selects a class-diverse sample of up to 100 candidates from the read-only detection results; when a result page reports more records, the UI must say that the full run has not been searched rather than imply complete coverage.

## Pattern Library

Saved visual patterns are stored in the SolarPV SQLite sidecar database, scoped to the active project. Each saved pattern has a name, visual description, optional target canonical class, and representative evidence crops. The database is included in application backup and restore.

Pattern matching is a proposal mechanism, not an automatic reclassification system. Saving a pattern requires an explicit operator approval. For separate site pattern memories, use a separate SolarPV project for each site; pattern records are keyed by project, not by a separate site table.

The library has bounded storage: a project can contain at most 100 patterns and evidence images are subject to a 100 MiB project budget. Evidence is compressed before it is stored.

## Approval and batch reclassification

The VLM can stage a batch reclassification proposal after comparing candidate detections. A proposed change includes the detection ID, the expected source class and the proposed canonical target class. Before execution the API verifies that the detection is still active and its class has not changed since analysis. The operator must approve the action. Stale, duplicate, excluded or retired detections are not changed.

Saving a reusable pattern also requires its own approval. Read-only analysis may inspect and summarize detections, but it cannot mutate a project. MCP AI Advisor uses the same approval boundary.

## Configuration and privacy

The configured AI provider must support image input. Configure `SOLARPV_AI_API_KEY`, `SOLARPV_AI_MODEL` and optionally `SOLARPV_AI_BASE_URL` in the server process environment. The key is not placed in source control or request bodies. Only bounded thermal crops and the prompt/context necessary for the requested review are sent to the configured provider; raw orthomosaics and the entire source dataset are not uploaded.

AI features are optional. Normal detection, export and training remain available without a VLM provider configuration.

## Limits and operator guidance

- A VLM suggestion is not ground truth. Low-confidence or conflicting comparisons remain uncertain and are not applied.
- A review pass is bounded to 100 detections; ask for further passes to cover additional pages or subsets. Do not interpret a sample as a complete run-wide audit.
- Pattern memory is project-scoped. Keep sites in separate projects when cross-site visual memory must be isolated.
- The saved pattern library is application data and should be included in scheduled backups.
