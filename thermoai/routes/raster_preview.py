"""Windowed raster overview, XYZ map tile rendering, and coordinate readout HTTP routes."""
import os
"""Image preview and native-pixel raster tile endpoints."""

import math
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from ..filesystem import (PathBoundaryError, is_regular_nonsymlink_file,
                         reject_linked_path_components, resolve_within_root)


from ..raster_cache import RasterCacheLifecycle


def build_router(*, store: Any, raster_cache: RasterCacheLifecycle | None = None,
                 allowed_root: str | Path | None = None) -> APIRouter:
    """Build image endpoints with the hosted-data-root path boundary."""
    raster_cache = raster_cache if raster_cache is not None else RasterCacheLifecycle()
    router = APIRouter()

    def linked_raster_source(value: str | Path) -> Path:
        """Refuse paths outside the hosted root and linked/reparse ancestors."""
        source = Path(value).expanduser()
        if allowed_root is not None:
            try:
                reject_linked_path_components(allowed_root, source, label="Raster preview")
                source = resolve_within_root(allowed_root, source, label="Raster preview", must_exist=True)
            except PathBoundaryError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        if not is_regular_nonsymlink_file(source):
            raise HTTPException(status_code=404, detail="The raster is not available as a regular file.")
        return source

    @router.get("/api/v1/image")
    def preview_image(path: str = Query(..., min_length=1), max_edge: int = Query(default=4096, ge=256, le=8192)) -> Response:
        """Return a full-extent thumbnail and source dimensions in response headers."""
        import numpy as np
        from PIL import Image
        from ..ingest import inspect_asset
        from ..inference import raster_window_to_rgb, get_raster_display_profile, _apply_raster_display_scaling

        try:
            asset = linked_raster_source(path)
            info = inspect_asset(asset, calculate_hash=False)
            scale = min(1.0, float(max_edge) / max(info.width, info.height))
            out_w = max(1, int(round(info.width * scale)))
            out_h = max(1, int(round(info.height * scale)))
            if info.kind == "raster":
                import rasterio
                from rasterio.enums import Resampling
                indexes, value_range, palette_values = get_raster_display_profile(asset)
                from ..inference import _fast_gdal_env, _safe_rasterio_open
                with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, asset) as ds:
                    data = ds.read(indexes=list(indexes), out_shape=(len(indexes), out_h, out_w),
                                   resampling=Resampling.nearest if palette_values is not None else Resampling.bilinear, masked=True)
                    dataset_valid = ds.dataset_mask(out_shape=(out_h, out_w), resampling=Resampling.nearest) > 0
                    valid = ~np.ma.getmaskarray(data)
                    valid &= dataset_valid[None, :, :]
                    values = np.asarray(data.data)
                    if palette_values is None:
                        values = _apply_raster_display_scaling(values, indexes, ds.scales, ds.offsets)
                        valid &= np.isfinite(values)
                    rgb = raster_window_to_rgb(
                        values, valid, value_range, palette_values, channel_first=True
                    )
                preview = Image.fromarray(rgb)
            else:
                with Image.open(asset) as source:
                    if source.mode in {"I", "F"} or source.mode.startswith("I;16"):
                        from ..vlm_review import _scale_channel
                        scaled = _scale_channel(np.asarray(source, dtype=np.float32))
                        preview = Image.fromarray(scaled, mode="L").convert("RGB")
                        preview.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                    else:
                        # Thumbnail before copying; JPEG can use decoder-level downsampling.
                        source.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                        preview = source.convert("RGB")
            buf = BytesIO()
            preview.save(buf, format="JPEG", quality=88, optimize=True)
            headers = {
                "X-Source-Width": str(info.width),
                "X-Source-Height": str(info.height),
                "X-Preview-Width": str(preview.width),
                "X-Preview-Height": str(preview.height),
                "Cache-Control": "no-store",
            }
            return Response(content=buf.getvalue(), media_type="image/jpeg", headers=headers)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/runs/{run_id}/tiles/info")
    def get_native_tile_info(run_id: str, asset_path: str = Query(..., min_length=1, max_length=4096)) -> dict[str, Any]:
        """Return a native-pixel XYZ tile pyramid descriptor for a run-linked raster."""
        try:
            import rasterio
        except ImportError as exc:
            raise HTTPException(
                status_code=503,
                detail="Native-resolution raster viewing requires the optional raster dependencies. Install the app's raster extra first.",
            ) from exc

        asset_record = store.get_run_asset_by_path(run_id, asset_path)
        if asset_record is None and hasattr(store, "get_run"):
            try:
                run_doc = store.get_run(run_id)
                cfg_ap = str(((run_doc or {}).get("config") or {}).get("asset_path") or "").strip()
                if run_doc and cfg_ap:
                    norm_req = os.path.normcase(str(Path(asset_path).expanduser().resolve(strict=False)))
                    norm_cfg = os.path.normcase(str(Path(cfg_ap).expanduser().resolve(strict=False)))
                    if norm_req == norm_cfg:
                        src_checked = linked_raster_source(cfg_ap)
                        aid = store.register_asset(
                            str(run_doc["project_id"]),
                            {"path": str(src_checked), "asset_path": str(src_checked), "source_type": "orthomosaic"},
                        )
                        store.link_run_asset(run_id, aid, "inference_input")
                        asset_record = store.get_run_asset_by_path(run_id, str(src_checked))
            except HTTPException:
                raise
            except Exception:
                asset_record = None
        if asset_record is None:
            raise HTTPException(status_code=404, detail="The requested raster is not linked to this inference run.")
        source = linked_raster_source(asset_record["asset_path"])
        try:
            from ..inference import _fast_gdal_env, _safe_rasterio_open
            with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, source) as dataset:
                if not dataset.count or dataset.width < 1 or dataset.height < 1:
                    raise ValueError("The raster has no readable image bands.")
                max_zoom = max(0, int(math.ceil(math.log2(max(dataset.width, dataset.height) / 256.0))))
                virtual_size = 256 * (1 << max_zoom)
                return {
                    "run_id": run_id, "asset_id": asset_record["asset_id"],
                    "asset_path": asset_record["asset_path"], "width": int(dataset.width),
                    "height": int(dataset.height), "band_count": int(dataset.count),
                    "crs": str(dataset.crs) if dataset.crs else None,
                    "transform": list(dataset.transform)[:6], "max_zoom": max_zoom,
                    "tile_size": 256, "virtual_size": virtual_size,
                    "padded_width": virtual_size, "padded_height": virtual_size,
                    "scheme": "native-pixel-xyz",
                    "description": "XYZ tiles are cut from native raster pixels; no reprojection or resampling of source geometry is performed.",
                }
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Could not inspect raster for tiled viewing: {exc}") from exc

    @router.get("/api/v1/runs/{run_id}/tiles/{asset_id}/coordinates")
    def get_native_pixel_coordinates(
        run_id: str, asset_id: str,
        pixel_x: float | None = Query(default=None),
        pixel_y: float | None = Query(default=None),
        x: float | None = Query(default=None),
        y: float | None = Query(default=None),
    ) -> dict[str, Any]:
        """Resolve a clicked source pixel to its native CRS and WGS84 coordinates.

        Accepts canonical `pixel_x`/`pixel_y` as well as `x`/`y` query aliases.
        Reuse the run/asset authorization boundary of the tile endpoint. A
        non-georeferenced image has native pixel coordinates but no lon/lat.
        """
        eff_px = pixel_x if pixel_x is not None else x
        eff_py = pixel_y if pixel_y is not None else y
        if eff_px is None or eff_py is None or not all(math.isfinite(float(value)) for value in (eff_px, eff_py)):
            raise HTTPException(status_code=422, detail="Pixel coordinates (pixel_x, pixel_y) are required and must be finite.")
        pixel_x, pixel_y = float(eff_px), float(eff_py)
        asset_record = store.get_run_asset(run_id, asset_id)
        if asset_record is None:
            raise HTTPException(status_code=404, detail="The raster is not linked to this inference run.")
        source = linked_raster_source(asset_record["asset_path"])
        try:
            with raster_cache.borrow(source) as dataset:
                if not (0 <= pixel_x < dataset.width and 0 <= pixel_y < dataset.height):
                    raise HTTPException(status_code=422, detail="Pixel location is outside the source raster.")
                native_x, native_y = dataset.transform * (pixel_x, pixel_y)
                center_native_x, center_native_y = dataset.transform * (pixel_x + 0.5, pixel_y + 0.5)
                if not all(math.isfinite(float(value)) for value in (native_x, native_y, center_native_x, center_native_y)):
                    raise ValueError("Raster transform returned non-finite map coordinates.")
                result = {
                    "pixel_x": pixel_x, "pixel_y": pixel_y,
                    "native_x": float(native_x), "native_y": float(native_y),
                    "pixel_center_native_x": float(center_native_x),
                    "pixel_center_native_y": float(center_native_y),
                    "crs": str(dataset.crs) if dataset.crs else None,
                    "longitude": None, "latitude": None,
                }
                if dataset.crs:
                    from rasterio.warp import transform as transform_coords
                    lons, lats = transform_coords(dataset.crs, "EPSG:4326", [native_x], [native_y])
                    lon, lat = float(lons[0]), float(lats[0])
                    if not (math.isfinite(lon) and math.isfinite(lat) and -180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
                        raise ValueError("Raster CRS transformation returned invalid geographic coordinates.")
                    result["longitude"], result["latitude"] = lon, lat
                return result
        except HTTPException:
            raise
        except Exception as exc:
            # Rasterio/PROJ can raise driver-specific errors outside OSError.
            raise HTTPException(status_code=422, detail=f"Could not locate pixel: {type(exc).__name__}: {exc}") from exc

    @router.get("/api/v1/runs/{run_id}/tiles/{asset_id}/{z}/{x}/{y}.png", response_model=None)
    def get_native_raster_tile(run_id: str, asset_id: str, z: int, x: int, y: int, enhance: bool = Query(default=False)) -> Response:
        """Render one bounded 256px tile from the run-linked raster at native-pixel XYZ coordinates."""
        try:
            import numpy as np
            import rasterio
            from rasterio.enums import Resampling
            from rasterio.windows import Window
            from PIL import Image
            from ..inference import raster_window_to_rgb, get_raster_display_profile, _apply_raster_display_scaling
        except ImportError as exc:
            raise HTTPException(
                status_code=503,
                detail="Native-resolution raster tiles require the optional raster and image dependencies. Install the app's raster and image extras first.",
            ) from exc

        if not 0 <= z <= 24:
            raise HTTPException(status_code=404, detail="Tile zoom is outside the supported range.")
        tile_count = 1 << z
        if x < 0 or y < 0 or x >= tile_count or y >= tile_count:
            raise HTTPException(status_code=404, detail="Tile coordinates are outside the XYZ matrix.")
        asset_record = store.get_run_asset(run_id, asset_id)
        if asset_record is None:
            raise HTTPException(status_code=404, detail="The requested raster is not linked to this inference run.")
        source = linked_raster_source(asset_record["asset_path"])
        try:
            with raster_cache.borrow(source) as dataset:
                indexes, value_range, palette_values = get_raster_display_profile(source)
                if dataset.closed:
                    raise RuntimeError("Cached raster handle was closed unexpectedly.")
                if not dataset.count or dataset.width < 1 or dataset.height < 1:
                    raise ValueError("The linked raster has no readable image bands.")
                max_zoom = max(0, int(math.ceil(math.log2(max(dataset.width, dataset.height) / 256.0))))
                if z > max_zoom:
                    raise HTTPException(status_code=404, detail="Tile zoom exceeds this raster's native pyramid.")
                tile_span = 256 * (1 << (max_zoom - z))
                col_off, row_off = x * tile_span, y * tile_span
                if col_off >= dataset.width or row_off >= dataset.height:
                    raise HTTPException(status_code=404, detail="Tile does not intersect the source raster.")
                window = Window(col_off, row_off, tile_span, tile_span)
                # Palette rasters store categorical color-table indices, not
                # continuous measurements. Interpolating index values can create
                # synthetic palette entries/colors, so always use nearest-neighbor
                # for palette data and bilinear only for continuous raster bands.
                tile_resampling = Resampling.nearest if palette_values is not None else Resampling.bilinear
                data = dataset.read(
                    indexes=list(indexes), window=window,
                    out_shape=(len(indexes), 256, 256),
                    boundless=True, masked=True, resampling=tile_resampling,
                )
                dataset_valid = dataset.dataset_mask(
                    window=window, out_shape=(256, 256), boundless=True,
                    resampling=Resampling.nearest,
                ) > 0
                # Explicitly exclude boundless padding even when a source has
                # no nodata metadata or its driver returns an all-valid mask.
                pixel_centers = (np.arange(256, dtype=np.float64) + 0.5) * (tile_span / 256)
                dataset_valid &= (
                    (row_off + pixel_centers[:, None] < dataset.height)
                    & (col_off + pixel_centers[None, :] < dataset.width)
                )
                valid = ~np.ma.getmaskarray(data)
                valid &= dataset_valid[None, :, :]
                values = np.asarray(data.data)
                if palette_values is None:
                    values = _apply_raster_display_scaling(values, indexes, dataset.scales, dataset.offsets)
                    valid &= np.isfinite(values)
                rgb = raster_window_to_rgb(
                    values, valid, value_range, palette_values, channel_first=True
                )
                if palette_values is None:
                    from ..annotation import auto_lift_crushed_dark_rgb, enhance_display_rgb_uint8
                    eff_valid_2d = dataset_valid & np.any(valid, axis=0)
                    rgb = enhance_display_rgb_uint8(rgb, eff_valid_2d) if enhance else auto_lift_crushed_dark_rgb(rgb, eff_valid_2d)
                # Pixels with no valid selected band must remain transparent.
                alpha = (dataset_valid & np.any(valid, axis=0)).astype(np.uint8) * 255
                rgba = np.dstack((rgb, alpha))
                image = Image.fromarray(rgba, mode="RGBA")
                output = BytesIO()
                image.save(output, format="PNG", compress_level=1)
                import hashlib as _hl
                try:
                    st_src = source.stat()
                    etag_seed = f"{source.name}:{st_src.st_mtime_ns}:{st_src.st_size}:{z}:{x}:{y}:{int(bool(enhance))}"
                except OSError:
                    etag_seed = f"{source.name}:{z}:{x}:{y}:{int(bool(enhance))}"
                etag_val = '"' + _hl.sha256(etag_seed.encode("utf-8")).hexdigest()[:24] + '"'
                headers = {
                    "X-Source-Width": str(dataset.width), "X-Source-Height": str(dataset.height),
                    "X-Tile-Source-X": str(col_off), "X-Tile-Source-Y": str(row_off),
                    "X-Tile-Source-Span": str(tile_span),
                    "ETag": etag_val,
                    "Cache-Control": "private, max-age=3600",
                }
                return Response(content=output.getvalue(), media_type="image/png", headers=headers)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Could not render raster tile: {exc}") from exc

    return router
