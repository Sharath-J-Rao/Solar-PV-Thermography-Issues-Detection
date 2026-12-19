# v2.1.10.0 validation record

## Static checks completed

- `python -m compileall -q thermoai` completed successfully.
- The embedded browser JavaScript block in `thermoai/ui.py` was extracted and checked with `node --check`; no syntax errors were reported.
- `pyproject.toml` parsed successfully and reports package version `2.1.10.0`.
- Source-level review confirmed that Option 2 dispatches raw-image inference even after an orthomosaic runtime failure, that registered raw vectors precede orthomosaic gap-fill vectors, and that unregistered raw detections retain image-pixel coordinate space.
- The no-position fallback caches the orthomosaic overview SIFT features for reuse within a run.
- Review CSV/JSON and GeoJSON include raw-image versus orthomosaic-gap-fill provenance; geographic source metadata is taken from the server-side inference record.
- The Detect & Review table displays an explicit source label for image-primary and orthomosaic gap-fill vectors.

## Not executed / not proven

- The automated test suite was not run. Existing test files were not modified.
- No Windows GUI run, target Python 3.10 runtime test, GPU inference run, or production-scale batch benchmark was performed.
- No H30T/FLIR sample dataset or known ground-control point dataset was available to validate raw-image-to-orthomosaic registration accuracy.
- Synthetic format smoke checks passed for DJI Terra-style CSV, PIX4D external-parameter whitespace TXT, OpenDroneMap `geo.txt`, and a Metashape-style XML camera-reference record. No actual software-generated export bundle was available for end-to-end parser verification; representative customer-export verification is still required.
- No full camera-ray projection from internal calibration, extrinsics and DSM/DTM is implemented. Current georeferencing is feature-matched image registration, with safe image-pixel fallback when matching fails.

**Operational caution:** review registration overlays against known features/control points from the relevant site before using mapped raw-image polygons as final survey vectors. The code's geometric acceptance checks reduce risk but do not establish survey-grade accuracy on their own.
