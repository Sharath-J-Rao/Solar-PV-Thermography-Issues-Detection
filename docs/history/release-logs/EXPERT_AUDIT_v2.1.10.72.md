# Multidiscipline source audit — v2.1.10.72

## Review approach and limits

This is an AI-assisted multidisciplinary code review using separate computer-vision/thermography, PyTorch/GPU-performance, geospatial/raster, backend/concurrency, security, Windows-deployment, QA/reliability and architecture review lenses. No external human reviewers were engaged, and this must not be represented as a human team with ten years of professional experience or as a formal certification.

The active source tree was checked for Python parse/compile failures, import-boundary regressions, path-boundary issues and API/worker orchestration. High-risk workflows received focused regression and manual fault-path testing. Automated checks are not equivalent to a human reading every line or proving absence of all defects.

## Findings resolved in v2.1.10.72

### High — training child unnecessarily created a full API composition

The previous `run_training_worker.py` called `create_app(..., worker_mode=True)` only to obtain `app.state.training_executor` and a store. That evaluated route-composition code and loaded dependencies unused by the child. The training execution handler is now in `thermoai/training_job_runner.py`; API routes retain request preflight, job creation and dispatch. `thermoai/training_worker_runtime.py` constructs a small worker host, SQLite store, settings and injected runner directly. The child no longer imports `thermoai.api`, FastAPI or Starlette.

### High — worker database path trusted serialized context

The persisted training context checked job-specific cancellation and pause paths but did not independently constrain the database path to the application home. Context read and direct runtime composition now reject a database outside app home, linked/reparse-point roots/parents/database files and unsafe parent components. The parent is checked again after directory creation immediately before SQLite initialization.

### Medium — worker count used host-wide CPU count

The CUDA AutoWorkers path previously used `os.cpu_count()`, which can report the host count rather than a process/container CPU quota. It now prefers `os.process_cpu_count()` and process affinity, falls back safely, and selects approximately half the available CPUs bounded to 1–8 and four on Windows. Manual override and CPU-only behavior are preserved.

## Resource benchmark

Three fresh-process measurements per path, with SQLite/job/context setup completed before timing, showed median runtime composition of 7.56 ms for the direct runtime vs 42.08 ms for the prior headless API composition. The direct path imported 40 fewer modules and showed about 2.3 MiB less peak RSS in this container. This is a composition/startup comparison only; it says nothing about GPU epoch performance.

## Specialist review summary

| Review lens | v2.1.10.72 assessment | Acceptance still needed |
|---|---|---|
| Thermography / computer vision | OBB/thermal class-map and geometry guardrails retained; no confidence gates were loosened for speed. | Held-out, labelled site-level precision/recall and unseen-site generalization. |
| PyTorch / GPU performance | Removed API composition from the training child; CUDA loader workers now respect process quota/affinity; live telemetry remains rate-limited. | 4090 images/sec, data wait, utilization, VRAM and AMP numerical/accuracy comparison. |
| Geospatial / raster | Existing tile/NMS/raster regressions remain in the critical suite. | Large, rotated, multiband and nodata orthomosaic acceptance. |
| Backend / concurrency | Execution runner is injectable and API-free; persistent job state remains the worker authority. | Windows process-tree/recovery and cross-host coordination. |
| Security | Serialized worker database path now has an application-home boundary and non-link checks. | Wider Windows ACL/reparse review and full hosted tenant isolation. |
| Windows deployment | Source remains Python 3.10 compatible and installer markers are versioned. | Actual Windows spawn, CUDA install, pause/cancel and upgrade/uninstall. |
| QA / reliability | 113 critical regressions pass; 2 SDK tests skip; extra 34 API/training tests pass. | Full MCP SDK suite and target-host fault injection. |
| Architecture | Inference and training child runtimes no longer need API route composition. | Durable distributed job broker, object storage and multi-node scale. |

## Tooling and hardware limits

- `ruff`, `mypy` and the optional MCP SDK are absent; no results are claimed for them.
- The current container has an unrelated `moviepy`/Pillow dependency conflict; `moviepy` is not a SolarPV dependency.
- No RTX 4090, target Windows workstation, labelled real-site dataset or external MCP host was available.
