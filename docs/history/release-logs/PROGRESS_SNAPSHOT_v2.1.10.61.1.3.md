# Progress snapshot — v2.1.10.61.1.3

**Release track:** audit/remediation progress build. Main feature implementation numbering resumes at **v2.1.10.62**.

## New audit finding and remediation

Hosted-mode API middleware used `await request.body()` on every mutating request before checking path-like JSON fields. This silently buffered binary GeoTIFF chunks and raw image attachments in memory, bypassing the intended disk-backed streaming path. The middleware now parses request bodies only when the declared media type is `application/json` or a `+json` type. It still checks JSON path fields and query path fields; binary uploads remain streaming.

A new hosted-mode regression patches Starlette `Request.body()` to fail for binary chunk PUTs and confirms the upload succeeds via streaming without prebuffering.

## Cumulative progress retained

This package includes earlier audit-progress work: training/inference worker isolation and efficiency; worker path confinement; Co-Pilot approval persistence and conversation binding; MCP transport safeguards; backup/restore request injection fixes; accelerator reservation; large-raster upload disk/memory controls; and PID/PGID identity rechecks before process-tree force escalation.

## Validation

- Hosted binary streaming + existing hosted/upload regressions: **15 passed** in the targeted run; combined focused selection: **79 passed**.
- The broader process, worker, backup, deployment, upload and API focused selection is recorded in `VALIDATION_v2.1.10.61.1.3.md`.
- Python AST/compile checks and ZIP CRC validation are performed on the final archive.

## Remaining acceptance gates

RTX 4090/AMP throughput, Windows process-tree/installer acceptance, production thermal precision/recall, external MCP host interop, production-scale 100 GiB uploads, multi-node storage, identity/RBAC/tenant isolation and disaster recovery remain open.

## Version convention

Audit/progress builds: `v2.1.10.61.1.x`. Main implementation releases: `v2.1.10.62` onward.
