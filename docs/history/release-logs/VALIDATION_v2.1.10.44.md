# Validation record — v2.1.10.44

## User-directed validation restriction
The user explicitly instructed that the test suite must not be run or modified unless they later request it.

- Pytest suite: **NOT RUN**.
- Files under `tests/`: **NOT MODIFIED** for this release.
- Hardware/site integration tests: **NOT RUN**.
- Windows native deployment acceptance: **NOT RUN**.
- CUDA/provider parity: **NOT RUN**.

## Packaging checks
ZIP CRC and SHA-256 checks are archive-integrity checks, not application tests. Their results are recorded only after the release archive is created.

## Important
Do not interpret previous `.40` test results as validation of `.44`.
