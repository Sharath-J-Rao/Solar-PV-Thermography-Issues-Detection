# Validation — v2.1.10.72

## Focused regression selections

- Critical API/worker/inference/security/upload regression selection: **114 passed, 2 skipped**.
- Additional training taxonomy, API workflow and training-advisor selection: **34 passed**.
- Focused worker/runtime/selection selection: **18 passed**.
- Skips are official MCP SDK integration cases; `mcp` is not installed in this environment.

Selections overlap in some focused runs; do not sum all three runs as a unique test count.

## Static checks

- Python compilation/AST validation is recorded after final packaging.
- Training worker runtime import guard verified no new API/ASGI import is attempted during direct composition.
- Worker context tests reject an out-of-application database path.
- Startup composition benchmark: median 7.56 ms direct versus 42.08 ms previous headless app, 40 fewer imported modules and about 2.3 MiB lower peak RSS in this container.

## Validation limitations

- No RTX 4090 or target Windows desktop is available in this runtime. No claim is made about GPU epoch throughput, Windows process-tree behavior or AMP numerical effects.
- No labelled held-out site dataset is available to establish model precision/recall.
- Official MCP protocol tests requiring the optional SDK are skipped.
- `ruff` and `mypy` are not installed.
