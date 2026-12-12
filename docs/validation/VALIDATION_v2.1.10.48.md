# Validation record — v2.1.10.48

- Per user request, no tests were run and no dependencies were installed in the build environment.
- Source regression baseline from v2.1.10.47: 312 passed, 6 skipped on Windows/Python 3.10.11. That result does not validate these installer changes.
- The packaged installer selects CUDA only when `nvidia-smi` reports a driver supporting one of the included PyTorch 2.9.1 CUDA wheel channels (12.6, 12.8, or 13.0); otherwise it selects the CPU wheel. It verifies the chosen build and falls back to CPU if CUDA cannot initialize.
- Actual installation, GPU selection, folder fallback, and dependency verification must be exercised on the target computer.
