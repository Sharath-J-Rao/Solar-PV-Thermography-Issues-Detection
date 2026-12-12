# SolarPV status — v2.1.10.44

Current source/package increment: **2.1.10.44**.

This patch consolidates the source changes recorded in the v2.1.10.39–.43 work and the subsequent code-audit remediation work. See `RELEASE_NOTES_v2.1.10.44.md` and `IMPLEMENTATION_LOG_v2.1.10.44.md`.

**Testing:** No test suite was run or modified for `.44`, per user instruction. Only archive CRC/SHA checks are permitted in this release workflow unless the user changes that instruction.

**Still open:** full inference-service extraction; Windows process acceptance; GeoTIFF parallel prefetch/export reader reuse; directory-walk/index caching; complete hosted container/object-storage stack; API/UI/store modularization; formal multi-band model tensors; large-footprint cross-tile detection; calibrated PIX4D/Metashape projection; MCP Co-Pilot; AI-controlled training.

TensorRT remains optional/deferred. The detector remains 3-channel uint8. Severity scoring is not required and is not part of reviewer guidance. Thin-film hotspot-to-PID inference remapping remains on hold. Desktop launch is the default; hosted mode is opt-in and not production-certified.
