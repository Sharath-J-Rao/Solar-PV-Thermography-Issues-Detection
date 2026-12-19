# Release v2.1.10.69 = merge of v2.1.10.62 + v2.1.10.68

Both lines grew from v2.1.10.61. Base for the three-way merge: v2.1.10.61.

**Kept from v2.1.10.62:** worker/runtime extraction (no `create_app()` in workers), hardened chunked uploads, conversation-bound approval ledger, raster display hardening in `inference.py`, MCP/AI-advisor work.

**Taken from v2.1.10.68:** `defect_stitching.py` and tile-spanning defect consolidation (called from `inference.py`), `grayscale_dataset.py`, thermal-safe HSV defaults and batch size 8 in `settings.py`, dataset/export/web changes. Stitching fields were added to the extracted `inference_job_runner.py` result payload.

**Judgement calls:** version markers set to 2.1.10.69; `tests/test_settings_labels.py` now expects the v68 batch default (8, was 24); v68's same-named release docs are archived in `docs/v2.1.10.68-line/`.

**Validation:** 461 tests pass, 1 skipped (torch absent). 2 MCP SDK protocol tests fail on the pure v2.1.10.62 tree too (installed `mcp` SDK lacks `create_connected_server_and_client_session`).
