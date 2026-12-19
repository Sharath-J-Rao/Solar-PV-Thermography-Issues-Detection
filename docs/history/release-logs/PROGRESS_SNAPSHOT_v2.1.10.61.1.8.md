# Progress snapshot — v2.1.10.61.1.8

**Track:** audit/progress build `.61.1.x`. Main implementation numbering resumes at **v2.1.10.62**.

## Newly completed

- Fixed automatic training DataLoader worker selection for explicit `cuda:N` and torch-style CUDA device objects.
- Prevented Python booleans from being treated as integer GPU IDs.
- Preserved existing CPU-quota, manual override and Windows worker caps; no unmeasured worker count was imposed for the RTX 4090.

## Cumulative progress

Includes .61.1.7 worker-reaper lifespan join, palette GeoTIFF correctness, FastAPI lifespan migration, worker process identity and context hardening, training/inference worker separation, accelerator reservations, training telemetry optimization, durable Co-Pilot approvals, MCP/API security, backup/restore repair, resumable disk-streamed hosted uploads, Origin/proxy trust and COG linked-path protections.

## Validation

- Focused regression suite: **113 passed** (2 synthetic raster georeferencing warnings).
- Compileall, AST parsing, ten version markers, Compose YAML and ZIP integrity: see validation report.
- RTX 4090 throughput and AMP parity require the target machine and are not asserted as complete.

See `EXPERT_AUDIT_v2.1.10.61.1.8.md`, `VALIDATION_v2.1.10.61.1.8.md` and `IMPLEMENTATION_GAPS_v2.1.10.73.md`.
