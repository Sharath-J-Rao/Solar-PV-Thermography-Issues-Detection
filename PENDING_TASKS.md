# PENDING_TASKS.md — HelioRise

1. **`HR-WS14-BOOT` | Workstation Launcher Confirmation (Priority 0)**
   - **Dependencies:** `HelioRise_v2.9.67.88_cp0054.zip` extracted on Windows workstation WS14.
   - **Acceptance criteria:** `Launch_Solar_PV_Thermography_Detection_App.bat` completes `[4/6]` (`deployment_preflight.py --pip-check-only` ignores `llamafactory`/`gradio` conflict while enforcing HelioRise runtime consistency), `[5/6]` preflight passes, and `[6/6]` starts local API on `127.0.0.1:8765`.
   - **First command to resume:** Run `Launch_Solar_PV_Thermography_Detection_App.bat` from the extracted `HelioRise_v2.9.67.88_cp0054.zip` folder.

2. **`HR-P1` | Raw-Frame Registration Rejected Indices & Absolute Panel Identity (Priority 1 — `docs/HelioRise_Pending.md`)**
   - **Context:** Investigate M1 rejected indices `0, 799, 899, 1099` (`8/12` sampled originals registered; max return error `0.776 px` measures reversibility only).
   - **Acceptance criteria:** Independently validate panel identity, absolute position, multi-frame selection, and full-flight coverage without silently mapping weak matches.
   - **First action to resume:** Audit `thermoai/plugins/raw_frame_registration.py` (`_match_homography`, `OrthomosaicRegistrar.register`, support-hull gates) and add deterministic edge/repetitive-grid registration fixtures.

3. **`HR-P2` | Detector Technology Remapping, Persistence, CRS Exports & UI Switching (Priority 2 — `docs/HelioRise_Pending.md`)**
   - **Acceptance criteria:** Verify real detector remapping before Review, SQLite persistence, and exported coordinates across `1:1` and `1:many` folders, adjacent footprints, nodata, holes, partial overlaps, differing CRS, rapid site switching, and startup selection.
   - **First action to resume:** Trace `thermoai/inference.py` -> `thermoai/store.py` -> `thermoai/export.py` and `thermoai/web/index.html` run-switching lifecycle.

4. **`HR-P3` | Windows Rasterio Diagnostic & Live GPU Training Lifecycle (Priority 3 — `docs/HelioRise_Pending.md`)**
   - **Acceptance criteria:** Diagnose Windows Rasterio native initialization message and 24 skipped tests; validate fresh and fine-tune 24 GB GPU runs, pause/resume/cancel, and UI chart parity against worker logs and exports.
   - **First action to resume:** Capture Windows `pytest` skip reasons and Rasterio/GDAL DLL load diagnostics on WS14.

5. **`HR-P4` | Supervision Mask & VLM / AI Advisor Benchmarking (Priority 4 — `docs/HelioRise_Pending.md`)**
   - **Acceptance criteria:** Measure all four protected supervision masks and optional collar masking on independently labeled data; benchmark VLM and AI Advisor latency, token cost, and accuracy on repeatable tasks.
   - **First action to resume:** Build repeatable offline evaluation harness over labeled validation fixtures.
