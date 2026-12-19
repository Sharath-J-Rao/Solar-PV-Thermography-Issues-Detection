# Remaining implementation gaps — v2.1.10.67

## Closed in this release

- Make Dataset clips and labels internal tile-seam fragments for Tracker Malfunction, String Hot, String Short Circuit and Table Disorientation instead of omitting those tiles solely because these issue geometries cross a seam.
- PNG tile output format is unchanged.

- Poly and Thin-film source-folder holdout now applies the validation fraction independently by technology.
- Whole source folders remain intact, with technology-local class-coverage protection and per-technology split reporting.
- Single and batch Make Dataset create `_gray` mirrors under `gray scale/<technology>/`.
- Mirrored images/labels/sidecars are renamed consistently; YAML roots, train/val lists and export-manifest image/label paths are rewritten.
- Already-grayscale images are copied unchanged; colour and colour-palette images are converted to luminance.
- Completed mirrors are skipped; incomplete or changed mirrors are rebuilt using staged atomic promotion.
- Normal dataset scans do not accidentally include the grayscale mirror; users can explicitly select the mirror root.
- Train scan reports grayscale/palette image modes; tests verify OpenCV three-channel decoding.
- Default batch size and built-in presets are 8. Thermal-safe HSV defaults are hue=0, saturation=0 and value=0.2.

## Still open — independent workstreams

1. **MCP Co-Pilot:** full end-to-end orchestration and live approved detection mutation acceptance; user/session identity, CSRF, RBAC and tenant isolation; official MCP SDK and supported Windows desktop-host interoperability.
2. **AI-controlled training:** automated experiment management/scheduling, broader history-based performance analysis, model comparison, controlled retraining decisions and validation-gated candidate selection/deployment workflow against expert protocols and labelled solar datasets.
3. **API modularization:** complete extraction of request/response schemas, orchestration, job lifecycle, app configuration, dependencies, executor management and storage/database services; eliminate remaining function-scoped service closures and hidden API-initialization dependencies.
4. **Independent worker architecture:** remove remaining API application composition from worker entrypoints/runtime paths; standalone service initialization; three-process API/inference/training acceptance; target Windows/CUDA crash/restart, cancellation, timeout, health, graceful shutdown, telemetry and orphan recovery.
5. **RTX 4090 training acceptance:** steady-state images/sec, step time, DataLoader wait, GPU utilization, VRAM, host RAM, CPU and validation quality, including AMP comparisons.
6. **Thermal/vision accuracy:** held-out precision/recall, calibration, normalization, hard negatives, boundary/tile validation and unseen-site generalization using labelled orthomosaics.
7. **Windows and hosted deployment:** clean install/update/uninstall, Windows filesystem ACL/reparse behavior, CUDA provider parity, 100 GiB upload soak, object-storage leases, multi-node coordination, backups/restore and disaster recovery.
8. **Production operations:** durable distributed queues, object storage, OIDC/RBAC, monitoring, tracing, alerting, rollback and disaster recovery.

## Acceptance boundaries

CPU-side tests in this build verify algorithmic behavior but do not certify the user's RTX 4090, supported Windows/CUDA host, external MCP host, real solar-site dataset or multi-node storage. The full test suite timed out in this environment; the report lists only completed focused selections.
