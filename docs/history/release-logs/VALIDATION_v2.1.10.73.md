# Validation — v2.1.10.73

## Focused regression selection

| Selection | Result |
|---|---:|
| New chunked-upload resource-safety regressions | Included below |
| Upload assembly/resume and validation | Included below |
| Production security acceptance | Included below |
| Hosted auth and path guards | Included below |
| Storage guard | Included below |
| Hosted/upload/security/API/worker selection | **93 passed** |
| Deployment/training-control/raster/geometry selection | **70 passed** |
| **Combined unique focused selections** | **163 passed** |

The 93-test selection includes the 29 upload/resource, hosted-mode, backup/security and storage tests. The selections do not overlap. The runs emitted only existing FastAPI `on_event` deprecation warnings from app startup/shutdown registration; no test failures or application exceptions occurred.

## Static/package checks

- `py_compile` passed for the modified upload module and new regression module.
- Whole-project Python compile/AST check is run separately for packaging.
- Deployment version checks include the MCP installer and critical worker/upload runtime files.
- ZIP CRC/integrity validation is run after archive creation.

## Hardware/production limits

- No RTX 4090 or target Windows desktop was available; no GPU training throughput or Windows process-tree claim is made.
- No 100 GiB production orthomosaic was uploaded in this environment. Disk-capacity failure paths were exercised using controlled free-space reports and small valid GeoTIFF fixtures.
- COG output estimation uses raster dimensions and dtype sizes plus an overview/safety allowance; actual COG size remains data-dependent.
- The upload lock remains same-host/local-filesystem only; object-store leases and multi-node coordination remain open.
- MCP SDK host-interoperability, real-site thermal precision/recall and multi-node operations remain open.
