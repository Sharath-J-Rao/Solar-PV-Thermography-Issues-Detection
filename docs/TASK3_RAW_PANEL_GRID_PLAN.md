# Task 3 Architecture & Implementation Blueprint — Site-Adaptive Raw-Frame Panel-Grid Detection (`thermoai/panel_grid.py`)

## Status
**Design Finalized & Ready for Implementation** (held off from active inference until approved so weekend YOLO26-OBB + VLM training stays decoupled).

## Core Multi-Site Principle (Every Site Is Unique)
Solar plants vary across module technology (framed Poly/Mono/Bifacial vs frameless Thin-Film CdTe), racking (`1P`/`2P` trackers with slew-drive posts, `3P`–`6P` fixed-tilt, east-west dual-tilt, irregular C&I roofs), flight altitude/GSD (`3 cm/px` to `12 cm/px`), thermal camera AGC/palette, and ambient soil temperature. Therefore, **zero site-specific constants** (row width, pixel pitch, brightness percentile, or fixed temperature) may be hardcoded:
- Every threshold derives dynamically per frame from **16-bit calibrated Celsius (`extract_celsius_map`)** + **Median Absolute Deviation (`MAD`)** and **scale-free 1D autocorrelation**, with automatic confidence-gated fallback to unmasked YOLO26-OBB whenever periodic grid confidence is low (frameless thin-film, irregular roofs, or coarse GSD).

## 5-Stage Site-Adaptive Parallel Architecture (`~5–8 ms` per `640×512` Raw Frame on CPU)
1. **Stage 1 — Calibrated Celsius Input & Multi-Angle Rail Deskew:**
   - Operate on calibrated Celsius (`extract_celsius_map()`) when available so camera AGC/DDE tone-mapping (which correlated only `0.60–0.83` with true `°C` on real `MAVIC2-ENTERPRISE-ADVANCED` R-JPEGs) never hides `+10°C..+24°C` anomalies; auto-detect 1 or more dominant row orientations via length-weighted Hough angle clusters.
2. **Stage 2 — Upper-Unbounded Smooth-Glass Ribbon Extraction (Zero Hot-String Clipping):**
   - Separate smooth PV glass from chaotic 2D speckled bare soil/gravel using directional gradient coherence without any upper temperature ceiling so `+20°C` hot modules/strings stay inside the ribbon.
3. **Stage 3 — Scale-Free Autocorrelation Pitch Lock & Self-Scored Grid Confidence (`1P`..`6P` Adaptive):**
   - Lock onto periodic inter-panel frame dips via 1D high-pass autocorrelation (cross-checked against EXIF/XMP altitude + sensor focal-length GSD & `ModuleDimensions` when provided) and compute a `grid_confidence` score (`0..1`). If `grid_confidence < 0.65` (e.g., frameless thin-film or irregular roof), disable geometric pruning automatically so recall is never harmed.
4. **Stage 4 — Post-YOLO Soil False-Positive Suppression & Rung-Seam Box Snapping:**
   - Run full-frame YOLO26-OBB unmasked in parallel. Only when `grid_confidence >= 0.75`, demote low-confidence single-module predictions landing `> 70%` on high-roughness off-ribbon soil/motor posts, and snap 2-panel bridged boxes along detected rung seams.
5. **Stage 5 — Peer-Rung `°C` Anomaly Proposals + 4–6 View Sun-Glare Consensus:**
   - Compare each panel's inset `°C` core against peer panels in the same row, then require multi-view raw overlap consensus (rejecting 1-frame specular sun glare when >= 3 other views measure `< 1.0°C` `ΔT`) before 3-panel VLM (`qwen2.5vl:7b`) review.
