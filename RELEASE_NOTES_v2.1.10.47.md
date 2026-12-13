# SolarPV v2.1.10.47 — stabilized training build

This increment prepares the local YOLO training workflow and integrates the requested AI-controlled training and MCP Co-Pilot as optional capabilities. The AI advisor only proposes constrained training settings; a recommendation must be explicitly confirmed before it starts a training job. MCP mutating actions require client elicitation/confirmation.

## Verification

- `python -m pytest -q`: 312 passed, 6 skipped on Windows/Python 3.10.11.
- `python -m compileall -q thermoai run_api.py run_training_worker.py`: passed.
- Symlink tests were skipped because the environment could not create symlinks. Rasterio emitted native `0xc0000139` diagnostic traces despite pytest completing.

## Known limitations

This ZIP is suitable for beginning local YOLO training after following `TRAINING_QUICKSTART.md`, subject to installing the optional training dependencies. It does not certify hosted production. The training worker still partially depends on API app construction; multi-service Compose, durable queue, OIDC/tenant RBAC, object storage, GPU hardware qualification, and real-site accuracy benchmarks remain open. Model inputs remain three-channel uint8. Live AI-provider credentials and MCP client interoperability were not available for end-to-end validation.
