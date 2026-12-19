# Validation report — v2.1.10.62

## Focused regression selection

Command:

```bash
PYTHONPATH=. SOLARPV_AI_MAX_RPM=60 python -m pytest -q \
  tests/test_mcp_server.py \
  tests/test_ai_training_advisor.py \
  tests/test_ai_copilot_inheritance_and_cleanup.py \
  tests/test_ai_provider_security.py \
  tests/test_postprocess_store_api.py \
  tests/test_api_lifespan.py
```

Result: **51 passed, 2 skipped**.

The two skips are `test_official_mcp_protocol_lists_and_calls_allowlisted_tools` and `test_protocol_mutations_fail_closed_when_user_declines`, both skipped because the optional `mcp` SDK is not installed in the offline audit runtime. The CI test installation now includes `.[mcp]` so these in-memory protocol/elicitation tests are exercised in CI.

Additional targeted checks (run separately):

- Worker lifecycle/process-tree, training worker isolation/selection, inference worker runtime and YOLO26-OBB compatibility: **60 passed, 3 skipped**. The three skips require optional Ultralytics, which is not installed in this environment.
- Dataset-index migration regression: **4 passed** after updating the expected schema version to 13.

The test groups were run as separate commands; totals above are reported per command rather than presented as one deduplicated suite count.

## Static and packaging checks

Verified during this release build:

- `python -m compileall -q thermoai tests run_api.py run_training_worker.py deployment_preflight.py`: passed.
- AST parsing: **154 Python files** parsed successfully.
- Active package/launcher version markers: **12/12** match `2.1.10.62`.
- Docker Compose YAML: parsed successfully.
- CI YAML: configured to install the optional MCP SDK via `.[mcp]` in the standard test job.
- ZIP integrity: verified with `unzip -t`.

## Full suite

A full-suite run did not complete within the environment's execution limit. The first run exposed one stale test expectation (`SCHEMA_VERSION == 12`) after the deliberate v13 migration; that expectation was updated. A subsequent full run progressed into the final suite tail but again timed out without a final summary. Therefore **no full-suite pass is claimed**.

## External acceptance not performed

- No RTX 4090/GPU benchmark.
- No real Windows desktop MCP host or live host elicitation/reconnect handshake.
- No OIDC/RBAC/tenant-isolation hosted deployment.
- No production labelled solar-site precision/recall run.
- No multi-node object-storage or 100 GiB upload acceptance.
