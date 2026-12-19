# Validation record — v2.1.10.70

No tests executed for this release; prior validation below is historical.

# Validation - v2.1.10.69.4

This file is intentionally conservative. The package artifact is emitted by CI only after the automated release dependencies pass.

## Checks required by the release workflow

- Python 3.10, Python 3.12 and Windows Python 3.10 dependency installation, pip check, compileall and full pytest.
- Pinned YOLO26-OBB runtime contract tests.
- Ruff critical rules and mypy on the selected typed modules.
- Permanent-source installer checks on Windows.
- Source ZIP artifact generation after the test, YOLO runtime and static-quality jobs pass.

## Status

At the time this validation record was authored, CI was still running. The first static-quality attempt had Ruff passing but mypy failed while parsing NumPy 2.5 type stubs with its default target. The mypy invocation is now explicitly configured for Python 3.12; a new CI run must confirm this correction.

No real orthomosaic acceptance, VLM provider acceptance, external MCP host elicitation acceptance, production hosted multi-user acceptance or target hardware performance is claimed by this automated validation.
