# SolarPV status — v2.1.10.43

Current source release: **2.1.10.43**.

The `.43` batch adds a FastAPI-free persisted-job dispatch boundary, duplicate-job dispatch protection for the warm worker and optional pose-weighted Geo-NMS driven only by explicit off-nadir metadata.

Validation: **73 focused tests passed**, 26 warnings; Python compilation passed. The next complete pytest checkpoint is `.45`.

The inference pipeline is not yet fully extracted from API-owned construction. Native Windows process acceptance, CUDA hardware parity, large-site performance and real-site accuracy remain unverified. TensorRT remains optional/deferred.

The user-supplied `reference/defects-and-remediations.pdf` remains included in release archives. Its field guidance is advisory; it does not alter detector taxonomy or model decisions.
