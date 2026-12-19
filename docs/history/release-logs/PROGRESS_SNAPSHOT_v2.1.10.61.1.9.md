# Progress snapshot — v2.1.10.61.1.9

This is an audit/progress build. Main implementation numbering remains reserved for v2.1.10.62+.

## Training changes

- New settings default `Deterministic` off for CUDA throughput; existing saved values are preserved.
- Training logs and metadata explain when deterministic CUDA mode remains enabled.
- Resume metadata uses the checkpoint's persisted deterministic setting, and warns when the checkpoint keeps deterministic mode on.
- Explicit CUDA device indices are reported accurately in run metadata.

## Validation boundary

The build includes focused settings/worker tests, source compile/AST checks, version marker checks and archive integrity results in the companion validation report. RTX 4090 throughput and thermal-defect metric acceptance remain open.


## Checks

131 focused regression tests passed; compileall and AST parsing of 152 Python files passed; 10 active version markers and Docker Compose YAML validation passed. The two pytest warnings are synthetic-raster georeferencing warnings. ZIP integrity is checked in the release packaging step.
