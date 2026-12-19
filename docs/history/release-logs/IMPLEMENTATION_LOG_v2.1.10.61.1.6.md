# Implementation log — v2.1.10.61.1.6

## Change 1 — palette-indexed raster correctness

**Files:** `thermoai/inference.py`, `thermoai/ingest.py`, `thermoai/api.py`, `tests/test_ingest.py`, `tests/test_raster_display_parity.py`, `tests/test_palette_native_tiles.py`.

Rasterio enum stringification was not a safe way to identify a color interpretation: in the current runtime `str(ColorInterp.palette)` resolves to a numeric form while `.name` returns `palette`. The prior path could fail to load the color table and render an indexed raster as grayscale. Detection now uses the enum name, the LUT is retained in the display profile, and the tile route uses nearest-neighbor for palette indices. Continuous imagery still uses bilinear display resampling.

## Change 2 — FastAPI lifespan cleanup

**Files:** `thermoai/api.py`, `tests/test_api_lifespan.py`.

Application shutdown now uses the FastAPI lifespan API rather than deprecated `on_event`. It signals the worker reaper, asks the persistent inference channel to stop gracefully, logs cleanup errors and clears the process reference in a `finally` block.

## Regression coverage
- `tests/test_palette_native_tiles.py`: palette tile output must use only colors present in the source palette.
- `tests/test_ingest.py`: palette ColorInterp is recognized and reported.
- `tests/test_raster_display_parity.py`: the palette LUT is applied in the display profile.
- `tests/test_api_lifespan.py`: normal shutdown and child-stop failure paths.

No existing test assertions were weakened or deleted. New regression tests were added.
