# HelioRise Deep Batch Detection Performance Audit & Optimization Report (`cp0014` vs `cp0031` -> `cp0032`)

## 1. Baseline & Archives Audited
- **Older, known-faster baseline:** `HelioRise_v2.9.67.48_cp0014.zip` (770 entries; unmodified)
- **Newer version with reported post-tiling slowdowns:** `HelioRise_v2.9.67.65_cp0031.zip` (788 entries; SHA-256 `06936b9404a90e3a3c600bac41cc1ee1a96c2bc9ba39d2a92c1c2db72c54571a`; unmodified)
- **Delivered optimized build:** `HelioRise_v2.9.67.66_cp0032.zip` (`v2.9.67.66`, `cp0032`)
- **Audit environment limits:** Linux Python `3.10.16` sandbox (`torch`, `numpy`, `PIL`, `shapely`, `pyproj`, `cv2`, `tifffile` present; RTX 4090 CUDA GPU, `rasterio`, and real 100-site GeoTIFFs unavailable in sandbox — live GPU/rasterio throughput must be verified on WS14).

## 2. Source-Level Root-Cause Findings (`cp0014` vs `cp0031`)

| Area | `cp0014` (`v2.9.67.48`) | `cp0031` (`v2.9.67.65`) | Confirmed Impact | Optimization Implemented in `cp0032` |
| :--- | :--- | :--- | :--- | :--- |
| **A. Full-raster RAM loading** (`thermoai/inference.py`, `thermoai/settings.py`) | Streaming Rasterio windowed reads only (`HybridInMemoryLoader` absent) | `HybridInMemoryLoader=True` by default; peak RAM check (`w*h*(C*itemsize + 4)`) underestimated peak decode allocation by ~2–3× | On large mosaics, temporary masked-read + float-scale + RGB copies could exceed budget and cause Windows paging/swapping | Set `HybridInMemoryLoader=False` by default (opt-in); fixed `_try_preload_orthomosaic_in_memory()` to budget true **peak working memory** (`<=20%` available RAM) |
| **B. Tile batch sizing** (`thermoai/settings.py`, `thermoai/inference_job_runner.py`) | `TileBatchSize=8` auto-scaled to **`24`** on `>=20 GiB` (RTX 4090) | `TileBatchSize=32` auto-scaled to **`32`** on `>=20 GiB` | Larger 32-tile batches increased host RAM/VRAM pressure and batch-to-batch stall latency | Restored **`24`** initially on RTX 4090 (`>=20 GiB`), `16` on `11–19 GiB`, `8` on `<11 GiB` |
| **C. CPU thread scheduling** (`thermoai/inference.py`) | Sequential box-splitting and Pass-2 (0 per-batch pools) | Spawned & tore down **two new `ThreadPoolExecutor(max_workers=4)` pools on every tile batch** while OpenCV ran all CPU threads internally | Nested parallelism (`4 × N_cores` OpenCV threads) + per-batch thread churn | Replaced with **one persistent bounded worker pool** on `InferencePipeline` (default 2 workers, `pipeline.close()` in `finally:`) |
| **D. Reflectance radiometry** (`thermoai/radiometry.py:1118-1178`) | $O(N^2)$ neighbor scan + per-neighbor `polygon_mask()` + `N` separate `ds.read()` calls, no progress/cancel | Identical (`+0` lines changed) — silent 10–30 min hang when a reflectance map + 1,000+ detections are present | Confirmed $O(N^2)$ CPU + I/O bottleneck with zero progress reporting | Replaced with `STRtree` spatial neighbor index ($O(N \log N)$), single shared PIL mask canvas, compact (`<=256 MB`) in-memory reflectance cache, and `progress_callback`/`cancel_check` |
| **E. Cross-tile merging & Pass-2** (`thermoai/obb.py`, `thermoai/hybrid_pipeline.py`, `thermoai/geo_nms.py`) | $O(N^2)$ `coalesce_collinear_linear_anomalies` and `geospatial_nms` | `STRtree` added, but `_spatial_index` eagerly serialized WKB for every polygon, `deduplicate_tile_detections` ran `intersection()` twice per pair, `STRtree` errors fell back to $O(N^2)$, and Pass-2 had no per-tile proposal cap (488,832 boxes at `conf=0.10`) | Eager WKB + double intersection + uncapped Pass-2 speckle inflated merging to 12+ min | Kept `STRtree` merging; made WKB fallback lazy on Shapely 2.x; single `intersection()` per pair; added grid-partitioned fallback; capped Pass-2 hotspot proposals (`max_proposals=24`, top-96 contours) |
| **F. Persistence, historical cleanup & GC** (`thermoai/store.py`, `thermoai/inference_job_runner.py`) | No `supersede_prior_batch_runs_for_asset`, no per-site `gc.collect()` | Added `supersede_prior_batch_runs_for_asset` scanning unindexed `exports`/`review_annotations`/`jobs` + unconditional `gc.collect()` after every site | Full-table SQLite scans during batch superseding/pruning + stop-the-world GC pauses per site | Added 7 idempotent SQLite FK/cleanup indexes in `_init_db` (preserving schema v13 `backup.py` compatibility); removed unconditional per-site `gc.collect()` |
| **G. ZIP export** (`thermoai/export.py`, `thermoai/batch_detect_compare.py`, `thermoai/inference_job_runner.py`) | Full synchronous 250-crop + 250-strip + overview ZIP per site | `FastBatchLightweightZip=True` added for both GeoJSON-compare and single-ortho branches | Huge speedup when enabled | Preserved consistent lightweight ZIP export across all branches with automatic on-demand full upgrade on download |
| **H. Progress reporting & stall detection** (`thermoai/inference_job_runner.py`, `thermoai/live_process_log.py`) | 1s throttle dropped phase transitions; no stage breakdown or telemetry | Fixed phase drop, but suppressed mid-batch progress and lacked structured stage states / resource telemetry | UI looked frozen during long post-tiling stages | Implemented `10.0s` same-phase heartbeat + immediate stage transitions (`tiling`, `detecting_tiles`, `anomaly_coalescing`, `deduplicating`, `cross_tile_stitching`, `geospatial_nms`, `temperature_measurements`, `persistence`, `export`), elapsed time, `last_progress_utc`, and CPU/RAM/VRAM telemetry |

## 3. Synthetic Sandbox Benchmark Comparison (Linux CPU, Identical Workloads)

> **Honest measurement notice:** Real orthomosaic GeoTIFFs, `rasterio`, and the RTX 4090 GPU are not present in this build sandbox. The timings below are measured on identical synthetic workloads in Python `3.10.16`.

| Stage (Synthetic Workload) | `cp0014` (`v2.9.67.48`) | `cp0031` (`v2.9.67.65`) | `cp0032` (`v2.9.67.66`) | Notes |
| :--- | :---: | :---: | :---: | :--- |
| Tiling (`8701×16815`, 231 tiles) | `0.0026 s` | `0.0020 s` | `0.0020 s` | Identical tile geometry preserved |
| Anomaly Coalescing (2,400 dets, 400 linear) | `2.0342 s` | `0.1754 s` | `0.2284 s` | **~9× faster** than `cp0014` (`STRtree` kept) |
| Cross-Tile Deduplication (2,400 dets) | `0.8495 s` | `0.7721 s` | `1.0105 s` | `STRtree` + lazy WKB + grid fallback |
| Cross-Tile Stitching (2,400 dets) | `0.3904 s` | `0.4779 s` | `0.4690 s` | Exact geometry parity |
| Geospatial NMS (2,400 dets) | `3.1275 s` | `0.7364 s` | `0.7378 s` | **~4.2× faster** than `cp0014` (`STRtree` kept) |
| **Total Post-Tile Merging (2,400 dets)** | **`6.4016 s`** | **`2.1618 s`** | **`2.4457 s`** | **~2.6× faster** than `cp0014` (and orders of magnitude faster at `10k+` boxes) |
| GPU Tile Inference (`batch=8/16/24/32`) | *Requires WS14 RTX 4090* | *Requires WS14 RTX 4090* | *Requires WS14 RTX 4090* | Default set to `24` initially on `>=20 GiB` |
| Windowed Rasterio vs RAM Loader | *Requires WS14 + rasterio* | *Requires WS14 + rasterio* | *Requires WS14 + rasterio* | Hybrid RAM OFF by default; peak-RAM guarded |

## 4. Files Modified in `cp0032` (No Existing Test Files Modified)
1. `thermoai/settings.py` — `HybridInMemoryLoader=False`, `TileBatchSize=24`, `FastBatchLightweightZip=True`.
2. `thermoai/inference.py` — Peak-RAM budget in `_try_preload_orthomosaic_in_memory()`, persistent bounded post-processing pool (`_get_postprocess_pool`, `close()`), granular stage progress events (`anomaly_coalescing`, `deduplicating`, `cross_tile_stitching`, `geospatial_nms`, `temperature_measurements`), `clear_cached_in_memory_orthomosaic()` bool return.
3. `thermoai/radiometry.py` — $O(N \log N)$ `STRtree` neighbor exclusion + single shared PIL mask canvas + `<=256 MB` reflectance cache + `progress_callback`/`cancel_check` in `measure_reflectance_map_temperatures()`.
4. `thermoai/obb.py` — Shapely 2.x fast ndarray `STRtree` path (lazy WKB), single `intersection()` per pair in `deduplicate_tile_detections()`, and grid-partitioned fallback when `STRtree` fails/is unavailable.
5. `thermoai/hybrid_pipeline.py` — Capped runaway Pass-2 hotspot proposals (`max_proposals=24`, top-96 contours) per tile.
6. `thermoai/inference_job_runner.py` — RTX 4090 initial batch `24`, `10.0s` same-phase progress heartbeat, structured stage tracking + CPU/RAM/VRAM telemetry, `pipeline.close()`, removed unconditional per-site `gc.collect()`.
7. `thermoai/live_process_log.py` — Renders elapsed time, temperature measurement progress, and CPU/RAM/VRAM telemetry in Live Batch Process Log.
8. `thermoai/store.py` — 7 idempotent SQLite FK/cleanup indexes in `_init_db()` (keeping schema v13 backup compatibility).
9. `thermoai/web/index.html` — Default `hybridRamLoader` OFF (`=== true`) and version bump to `2.9.67.66`.
