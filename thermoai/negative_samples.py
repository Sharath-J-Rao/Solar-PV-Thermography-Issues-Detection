"""Persistent registry for background-only images shared by all training runs."""
from __future__ import annotations

import hashlib
import json
import os
import base64
import io
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .training import IMAGE_EXTENSIONS, EXCLUDED_DIRS

NEGATIVE_SOURCE_EXTENSIONS = IMAGE_EXTENSIONS | {".btf"}

NEGATIVE_COUNT_CACHE_TTL = timedelta(minutes=10)

NEGATIVE_CATEGORIES = {
    "ground": "Ground",
    "sky": "Sky",
    "vegetation": "Vegetation",
    "reflections_glare": "Reflections / glare",
    "tracker_structure": "Tracker / mounting structures",
    "normal_pv": "Normal PV modules / non-defect surfaces",
    "other": "Other background",
}


def _iter_images(folder: Path):
    """Yield supported images recursively without entering cache, model or hidden folders."""
    for current, dirs, files in os.walk(folder, followlinks=False):
        dirs[:] = [name for name in dirs if name.lower() not in EXCLUDED_DIRS and not name.startswith(".")]
        current_path = Path(current)
        for name in files:
            candidate = current_path / name
            if candidate.suffix.lower() in IMAGE_EXTENSIONS and not candidate.is_symlink():
                yield candidate.resolve()


def _validate_crop_bounds(x: int, y: int, width: int, height: int, image_width: int, image_height: int) -> tuple[int, int, int, int]:
    """Validate and clip no coordinates: selected crop must be fully inside its source image."""
    values = (int(x), int(y), int(width), int(height))
    x, y, width, height = values
    if width < 16 or height < 16:
        raise ValueError("The selected negative region must be at least 16 × 16 pixels")
    if x < 0 or y < 0 or x + width > image_width or y + height > image_height:
        raise ValueError("The selected crop extends outside the source image")
    return x, y, width, height


def _raster_preview(path: Path, max_side: int = 2400) -> tuple[str, int, int, bool, dict[str, Any] | None]:
    """Create a small display preview from a raster without loading the full orthomosaic."""
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    with rasterio.open(path) as dataset:
        width, height = int(dataset.width), int(dataset.height)
        scale = min(1.0, float(max_side) / max(width, height))
        out_width = max(1, int(round(width * scale)))
        out_height = max(1, int(round(height * scale)))
        from .inference import (
            get_raster_display_profile, _apply_raster_display_scaling, raster_window_to_rgb,
        )
        indexes, value_range, palette_values = get_raster_display_profile(path)
        data = dataset.read(
            indexes=list(indexes), out_shape=(len(indexes), out_height, out_width),
            resampling=Resampling.nearest if palette_values is not None else Resampling.bilinear,
            masked=True,
        )
        valid = ~np.ma.getmaskarray(data)
        valid &= (dataset.dataset_mask(out_shape=(out_height, out_width),
                                       resampling=Resampling.nearest) > 0)[None, :, :]
        values = np.asarray(data.data)
        if palette_values is None:
            values = _apply_raster_display_scaling(values, indexes, dataset.scales, dataset.offsets)
            valid &= np.isfinite(values)
        rgb = raster_window_to_rgb(values, valid, value_range, palette_values, channel_first=True)
        from PIL import Image
        output = io.BytesIO()
        Image.fromarray(rgb, mode="RGB").save(output, format="JPEG", quality=92, optimize=True)
        is_georeferenced = bool(dataset.crs)
        geo_ref: dict[str, Any] | None = None
        if is_georeferenced and dataset.transform is not None:
            try:
                from rasterio.warp import transform as warp_transform, transform_bounds
                x0, y0 = dataset.transform * (0.0, 0.0)
                x1, y1 = dataset.transform * (float(width), 0.0)
                x2, y2 = dataset.transform * (0.0, float(height))
                lons, lats = warp_transform(dataset.crs, "EPSG:4326", [x0, x1, x2], [y0, y1, y2])
                wgs84_bounds = list(transform_bounds(dataset.crs, "EPSG:4326", *dataset.bounds))
                geo_ref = {
                    "crs": str(dataset.crs),
                    "wgs84_bounds": [float(v) for v in wgs84_bounds],
                    "wgs84_basis": {
                        "origin": [float(lons[0]), float(lats[0])],
                        "u_vec": [float(lons[1] - lons[0]), float(lats[1] - lats[0])],
                        "v_vec": [float(lons[2] - lons[0]), float(lats[2] - lats[0])],
                    },
                }
            except Exception:
                geo_ref = None
        return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii"), width, height, is_georeferenced, geo_ref


def preview_negative_source(path_value: str) -> dict[str, Any]:
    """Return a display preview and original pixel dimensions for an image or orthomosaic."""
    source = Path(path_value).expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in NEGATIVE_SOURCE_EXTENSIONS:
        raise ValueError(f"Unsupported or missing image: {source}")
    if source.suffix.lower() in {".tif", ".tiff", ".btf"}:
        try:
            import math
            data_uri, width, height, is_georeferenced, geo_ref = _raster_preview(source)
            max_zoom = max(0, int(math.ceil(math.log2(max(width, height) / 256.0))))
            return {"preview": data_uri, "width": width, "height": height,
                    "is_orthomosaic": is_georeferenced, "preview_kind": "raster",
                    "geo_ref": geo_ref, "max_zoom": max_zoom, "tile_size": 256}
        except ImportError:
            pass
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("Pillow is required for the Negative Samples crop editor. Install the app image dependencies.") from exc
    with Image.open(source) as image:
        width, height = image.size
        image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        display = image.convert("RGB")
        output = io.BytesIO()
        display.save(output, format="JPEG", quality=88, optimize=True)
    return {"preview": "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii"),
            "width": width, "height": height, "is_orthomosaic": False, "preview_kind": "image"}


def render_negative_raster_tile(path_value: str, z: int, x: int, y: int) -> bytes:
    """Render one bounded 256px native-pixel PNG tile for Negative Samples zoom clarity."""
    import math
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.windows import Window
    from PIL import Image
    from .inference import raster_window_to_rgb, get_raster_display_profile, _apply_raster_display_scaling

    source = Path(path_value).expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in {".tif", ".tiff", ".btf"}:
        raise ValueError(f"Unsupported raster for tiled preview: {source}")
    if not 0 <= z <= 24:
        raise ValueError("Tile zoom is outside the supported range.")
    tile_count = 1 << z
    if x < 0 or y < 0 or x >= tile_count or y >= tile_count:
        raise ValueError("Tile coordinates are outside the XYZ matrix.")

    with rasterio.open(source) as dataset:
        if not dataset.count or dataset.width < 1 or dataset.height < 1:
            raise ValueError("The raster has no readable image bands.")
        max_zoom = max(0, int(math.ceil(math.log2(max(dataset.width, dataset.height) / 256.0))))
        if z > max_zoom:
            raise ValueError("Tile zoom exceeds this raster's native pyramid.")
        indexes, value_range, palette_values = get_raster_display_profile(source)
        tile_span = 256 * (1 << (max_zoom - z))
        col_off, row_off = x * tile_span, y * tile_span
        if col_off >= dataset.width or row_off >= dataset.height:
            raise ValueError("Tile does not intersect the source raster.")
        window = Window(col_off, row_off, tile_span, tile_span)
        resampling = Resampling.nearest if palette_values is not None else Resampling.bilinear
        data = dataset.read(
            indexes=list(indexes), window=window,
            out_shape=(len(indexes), 256, 256),
            boundless=True, masked=True, resampling=resampling,
        )
        dataset_valid = dataset.dataset_mask(
            window=window, out_shape=(256, 256), boundless=True,
            resampling=Resampling.nearest,
        ) > 0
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
        rgb = raster_window_to_rgb(values, valid, value_range, palette_values, channel_first=True)
        alpha = (dataset_valid & np.any(valid, axis=0)).astype(np.uint8) * 255
        rgba = np.dstack((rgb, alpha))
        buf = io.BytesIO()
        Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")
        return buf.getvalue()


def _tile_offsets(length: int, tile_size: int, overlap: float) -> list[int]:
    """Return aligned tile starts that cover a dimension without tiny trailing slivers."""
    if length <= tile_size:
        return [0]
    step = max(1, int(round(tile_size * (1.0 - overlap))))
    starts = [0]
    while starts[-1] + tile_size < length:
        next_start = starts[-1] + step
        if next_start + tile_size >= length:
            next_start = length - tile_size
        if next_start <= starts[-1]:
            break
        starts.append(next_start)
    return starts


class NegativeSampleStore:
    """Read/write global background-sample folder references under the permanent Files directory."""

    def __init__(self, manifest_path: str | Path):
        self.path = Path(manifest_path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _read(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            sources = data.get("sources", []) if isinstance(data, dict) else []
            if not isinstance(sources, list):
                raise ValueError("The negative-sample manifest must contain a sources list")
            return [item for item in sources if isinstance(item, dict)]
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            raise ValueError(f"Cannot read the negative-sample registry {self.path}: {exc}") from exc

    def _write(self, sources: list[dict[str, Any]]) -> None:
        payload = {"schema_version": 1, "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "sources": sources}
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(temporary, self.path)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    def list_sources(self, *, refresh_counts: bool = False) -> list[dict[str, Any]]:
        """Return registered sources using manifest-cached counts for ordinary settings reads.

        Counts are refreshed on explicit request, when missing, or after a short TTL;
        this prevents a recursive walk of every background folder on every UI refresh.
        """
        result: list[dict[str, Any]] = []
        sources = self._read()
        changed = False
        now = datetime.now(timezone.utc)
        for item in sources:
            folder = Path(str(item.get("path", ""))).expanduser()
            cached_at = None
            try:
                cached_at = datetime.fromisoformat(str(item.get("count_scanned_utc", "")).replace("Z", "+00:00"))
                if cached_at.tzinfo is None:
                    cached_at = cached_at.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                pass
            cached_count = item.get("image_count")
            fresh = (
                not refresh_counts and isinstance(cached_count, int) and cached_count >= 0
                and cached_at is not None and now - cached_at <= NEGATIVE_COUNT_CACHE_TTL
            )
            if fresh:
                count = int(cached_count)
            else:
                count = sum(1 for _ in _iter_images(folder)) if folder.is_dir() else 0
                item["image_count"] = count
                item["count_scanned_utc"] = now.isoformat(timespec="seconds")
                changed = True
            category = str(item.get("category", "other"))
            result.append({"id": str(item.get("id", "")), "path": str(folder),
                           "category": category, "category_label": NEGATIVE_CATEGORIES.get(category, "Other background"),
                           "image_count": count, "added_utc": item.get("added_utc", "")})
        if changed:
            self._write(sources)
        return result

    def add_folder(self, folder_value: str, category: str) -> dict[str, Any]:
        if category not in NEGATIVE_CATEGORIES:
            raise ValueError(f"Unsupported negative-sample category: {category}")
        folder = Path(folder_value).expanduser().resolve()
        cache_root = (self.path.parent.parent / "cache").resolve()
        if folder == cache_root or folder.is_relative_to(cache_root):
            raise ValueError("Negative-sample source folders cannot be inside the temporary application cache")
        if not folder.is_dir():
            raise ValueError(f"Negative-sample folder does not exist: {folder}")
        image_count = sum(1 for _ in _iter_images(folder))
        if image_count == 0:
            raise ValueError(f"No supported images were found in: {folder}")
        normalized = str(folder).casefold()
        sources = self._read()
        for item in sources:
            if str(item.get("path", "")).casefold() == normalized:
                item["category"] = category
                item["id"] = hashlib.sha256((normalized + "|" + category).encode("utf-8")).hexdigest()[:16]
                item["image_count"] = image_count
                item["count_scanned_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                self._write(sources)
                return {"id": item["id"], "path": str(folder), "category": category,
                        "category_label": NEGATIVE_CATEGORIES[category], "image_count": image_count,
                        "already_registered": True}
        source_id = hashlib.sha256((normalized + "|" + category).encode("utf-8")).hexdigest()[:16]
        scanned_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        sources.append({"id": source_id, "path": str(folder), "category": category,
                        "added_utc": scanned_at, "image_count": image_count,
                        "count_scanned_utc": scanned_at})
        self._write(sources)
        return {"id": source_id, "path": str(folder), "category": category,
                "category_label": NEGATIVE_CATEGORIES[category], "image_count": image_count,
                "already_registered": False}

    def clip_region(
        self, source_value: str, x: int, y: int, width: int, height: int, category: str,
        *, tile_orthomosaic: bool = False, tile_width: int = 1024, tile_height: int = 1024,
        overlap: float = 0.10,
    ) -> dict[str, Any]:
        """Save only a selected clean region, optionally splitting orthomosaics into training tiles."""
        if category not in NEGATIVE_CATEGORIES:
            raise ValueError(f"Unsupported negative-sample category: {category}")
        if tile_width < 64 or tile_height < 64 or tile_width > 8192 or tile_height > 8192:
            raise ValueError("Tile dimensions must be between 64 and 8192 pixels")
        if not 0.0 <= float(overlap) < 0.5:
            raise ValueError("Tile overlap must be between 0% and less than 50%")
        source = Path(source_value).expanduser().resolve(strict=True)
        if not source.is_file() or source.suffix.lower() not in NEGATIVE_SOURCE_EXTENSIONS:
            raise ValueError(f"Unsupported or missing image: {source}")
        x, y, width, height = (int(x), int(y), int(width), int(height))
        output_dir = self.path.parent / "clipped" / category
        output_dir.mkdir(parents=True, exist_ok=True)
        clip_id = uuid.uuid4().hex[:12]
        saved: list[dict[str, Any]] = []
        georeferenced = False

        if source.suffix.lower() in {".tif", ".tiff", ".btf"}:
            # Raster negatives must use the same global display normalization as
            # positive PNG tiles; raw uint16/float32 TIFFs create a training shortcut.
            from PIL import Image
            from .ingest import inspect_asset
            from .inference import _open_asset_window_reader, _to_rgb_uint8
            info = inspect_asset(source, calculate_hash=False)
            x, y, width, height = _validate_crop_bounds(x, y, width, height, info.width, info.height)
            georeferenced = bool(info.crs)
            do_tile = bool(tile_orthomosaic or georeferenced)
            offsets_x = _tile_offsets(width, tile_width, overlap) if do_tile else [0]
            offsets_y = _tile_offsets(height, tile_height, overlap) if do_tile else [0]
            with _open_asset_window_reader(source, info) as (read_window, value_range):
                for row_index, offset_y in enumerate(offsets_y):
                    for col_index, offset_x in enumerate(offsets_x):
                        tile_w = min(tile_width, width - offset_x) if do_tile else width
                        tile_h = min(tile_height, height - offset_y) if do_tile else height
                        crop_x, crop_y = x + offset_x, y + offset_y
                        array, valid = read_window(crop_x, crop_y, tile_w, tile_h)
                        rgb = _to_rgb_uint8(
                            array, valid, value_range=value_range, channel_first=True
                        )
                        out_path = output_dir / f"{clip_id}_{row_index:04d}_{col_index:04d}.png"
                        Image.fromarray(rgb).save(out_path, format="PNG", optimize=True)
                        saved.append({
                            "path": str(out_path), "x": crop_x, "y": crop_y,
                            "width": tile_w, "height": tile_h,
                            "source_crs": info.crs, "source_transform": list(info.transform),
                            "source_dtype": list(info.dtypes), "normalization": "shared_asset_percentile_rgb_uint8",
                        })
        else:
            try:
                from PIL import Image
            except ImportError as exc:
                raise ValueError("Pillow is required for the Negative Samples crop editor. Install the app image dependencies.") from exc
            with Image.open(source) as image:
                x, y, width, height = _validate_crop_bounds(x, y, width, height, image.width, image.height)
                region = image.crop((x, y, x + width, y + height))
                do_tile = bool(tile_orthomosaic)
                offsets_x = _tile_offsets(width, tile_width, overlap) if do_tile else [0]
                offsets_y = _tile_offsets(height, tile_height, overlap) if do_tile else [0]
                for row_index, offset_y in enumerate(offsets_y):
                    for col_index, offset_x in enumerate(offsets_x):
                        tile_w = min(tile_width, width - offset_x) if do_tile else width
                        tile_h = min(tile_height, height - offset_y) if do_tile else height
                        tile = region.crop((offset_x, offset_y, offset_x + tile_w, offset_y + tile_h))
                        # PNG keeps the decoded source pixels losslessly, regardless of the original JPEG compression.
                        out_path = output_dir / f"{clip_id}_{row_index:04d}_{col_index:04d}.png"
                        if tile.mode not in {"1", "L", "LA", "P", "RGB", "RGBA", "I", "I;16", "F"}:
                            tile = tile.convert("RGB")
                        if tile.mode == "P":
                            tile = tile.convert("RGBA" if "transparency" in tile.info else "RGB")
                        tile.save(out_path, format="PNG", optimize=True)
                        saved.append({"path": str(out_path), "x": x + offset_x, "y": y + offset_y,
                                      "width": tile_w, "height": tile_h})

        if not saved:
            raise ValueError("The selected region did not produce any negative-sample images")
        registration = self.add_folder(str(output_dir), category)
        record = {
            "clip_id": clip_id, "source_image": str(source), "source_name": source.name,
            "category": category, "category_label": NEGATIVE_CATEGORIES[category],
            "selection": {"x": x, "y": y, "width": width, "height": height},
            "tiled": len(saved) > 1 or bool(tile_orthomosaic or georeferenced),
            "tile_size": {"width": tile_width, "height": tile_height}, "overlap": float(overlap),
            "georeferenced_source": georeferenced, "saved_images": saved,
            "source_normalization": "shared_asset_percentile_rgb_uint8" if source.suffix.lower() in {".tif", ".tiff", ".btf"} else "decoded_rgb_png",
            "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        manifest_path = self.path.parent / "clipped_samples.json"
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"schema_version": 1, "clips": []}
            clips = existing.get("clips", []) if isinstance(existing, dict) else []
            clips.append(record)
            temporary = manifest_path.with_name(manifest_path.name + ".tmp")
            temporary.write_text(json.dumps({"schema_version": 1, "clips": clips}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(temporary, manifest_path)
        except (OSError, json.JSONDecodeError, TypeError):
            # The images and registry are authoritative; metadata is supplementary.
            pass
        return {"clip_id": clip_id, "source_image": str(source), "category": category,
                "saved_count": len(saved), "saved_images": saved, "output_folder": str(output_dir),
                "registered_source": registration, "tiled": record["tiled"],
                "georeferenced_source": georeferenced, "tile_width": tile_width,
                "tile_height": tile_height, "overlap": float(overlap)}

    def remove(self, source_id: str) -> bool:
        sources = self._read()
        retained = [item for item in sources if str(item.get("id", "")) != source_id]
        if len(retained) == len(sources):
            return False
        self._write(retained)
        return True

    def collect_images(self) -> list[dict[str, str]]:
        """Return a deduplicated list of source image paths and their background category."""
        output: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in self._read():
            folder = Path(str(item.get("path", ""))).expanduser()
            if not folder.is_dir():
                raise ValueError(f"Registered negative-sample folder is missing: {folder}")
            category = str(item.get("category", "other"))
            for image_path in _iter_images(folder):
                key = str(image_path).casefold()
                if key in seen:
                    continue
                seen.add(key)
                output.append({"path": str(image_path), "category": category, "source": str(folder)})
        return output


def export_excluded_detection_crops(
    records: list[dict[str, Any]], output_dir: str | Path, *, run_id: str, module_type: str,
    padding_fraction: float = 0.20,
) -> dict[str, Any]:
    """Export only reviewer-excluded detections as technology-separated hard negatives.

    All persisted detection polygons use source-pixel coordinates, including those
    associated with georeferenced rasters. The affine is retained as provenance.
    Unsupported or unsafe records are skipped rather than assigned guessed coordinates.
    """
    import math
    import re
    from .module_types import normalize_module_type, module_type_folder_name

    technology = normalize_module_type(module_type, allow_mixed=False)
    folder_name = module_type_folder_name(technology)
    if not math.isfinite(float(padding_fraction)) or not 0.0 <= float(padding_fraction) <= 1.0:
        raise ValueError("Crop padding must be between 0 and 1")
    output = Path(output_dir).expanduser()
    if output.exists() and output.is_symlink():
        raise ValueError("Hard-negative output cannot be a symbolic link")
    output.mkdir(parents=True, exist_ok=False)
    images_dir = output / "images"
    images_dir.mkdir()
    exported: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for record in records:
        detection_id = str(record.get("id") or "")
        if not record.get("excluded") or not record.get("excluded_at"):
            skipped.append({"detection_id": detection_id, "reason": "Detection was not explicitly excluded by a reviewer."})
            continue
        asset_value = str(record.get("asset_path") or "")
        try:
            asset = Path(asset_value).expanduser()
            if asset.is_symlink() or not asset.is_file():
                raise ValueError("Source asset is missing or linked")
            asset = asset.resolve(strict=True)
            geometry = record.get("geometry") if isinstance(record.get("geometry"), dict) else {}
            polygon = geometry.get("polygon") or []
            points = [(float(point[0]), float(point[1])) for point in polygon]
            if len(points) < 3 or not all(math.isfinite(value) for point in points for value in point):
                raise ValueError("Detection polygon is invalid")
            measurement = record.get("measurement") if isinstance(record.get("measurement"), dict) else {}
            coordinate_space = str(geometry.get("coordinate_space") or measurement.get("coordinate_space") or "")
            stem = re.sub(r"[^A-Za-z0-9_-]+", "_", detection_id)[:80] or uuid.uuid4().hex
            xs, ys = [point[0] for point in points], [point[1] for point in points]
            source_crs = None
            source_transform = None
            crop_window_px = None
            if asset.suffix.lower() in {".tif", ".tiff", ".btf"}:
                from PIL import Image
                from .ingest import inspect_asset
                from .inference import _open_asset_window_reader, _to_rgb_uint8
                info = inspect_asset(asset, calculate_hash=False)
                source_crs, source_transform = info.crs, list(info.transform)
                # Persisted OBB polygons use source pixels even for georeferenced assets.
                if coordinate_space not in {"georeferenced", "image_pixels"}:
                    raise ValueError("Unsupported coordinate space; refusing to guess crop coordinates")
                px, py = xs, ys
                pad_x = max(8, int((max(px) - min(px)) * padding_fraction))
                pad_y = max(8, int((max(py) - min(py)) * padding_fraction))
                left = max(0, int(math.floor(min(px) - pad_x)))
                top = max(0, int(math.floor(min(py) - pad_y)))
                right = min(info.width, int(math.ceil(max(px) + pad_x)))
                bottom = min(info.height, int(math.ceil(max(py) + pad_y)))
                if right - left < 16 or bottom - top < 16:
                    raise ValueError("Detection crop is smaller than 16 pixels")
                crop_window_px = [left, top, right - left, bottom - top]
                with _open_asset_window_reader(asset, info) as (read_window, value_range):
                    data, valid = read_window(left, top, right - left, bottom - top)
                rgb = _to_rgb_uint8(data, valid, value_range=value_range, channel_first=True)
                crop_path = images_dir / f"{stem}.png"
                Image.fromarray(rgb).save(crop_path, format="PNG", optimize=True)
            else:
                from PIL import Image
                if coordinate_space != "image_pixels":
                    raise ValueError("Non-raster crop requires image-pixel coordinates")
                with Image.open(asset) as image:
                    pad_x = max(8, int((max(xs) - min(xs)) * padding_fraction))
                    pad_y = max(8, int((max(ys) - min(ys)) * padding_fraction))
                    left = max(0, int(math.floor(min(xs) - pad_x)))
                    top = max(0, int(math.floor(min(ys) - pad_y)))
                    right = min(image.width, int(math.ceil(max(xs) + pad_x)))
                    bottom = min(image.height, int(math.ceil(max(ys) + pad_y)))
                    if right - left < 16 or bottom - top < 16:
                        raise ValueError("Detection crop is smaller than 16 pixels")
                    crop = image.crop((left, top, right, bottom))
                    if crop.mode == "RGBA":
                        crop = crop.convert("RGB")
                    crop_path = images_dir / f"{stem}.png"
                    crop.save(crop_path, format="PNG")
            exported.append({
                "detection_id": detection_id, "source_asset": str(asset),
                "crop": crop_path.relative_to(output).as_posix(), "excluded_at": record.get("excluded_at"),
                "review_status": record.get("review_status"), "notes": record.get("notes", ""),
                "coordinate_space": coordinate_space, "crop_window_px": crop_window_px,
                "source_crs": source_crs, "source_transform": source_transform,
                "normalization": "shared_asset_percentile_rgb_uint8" if source_crs is not None or asset.suffix.lower() in {".tif", ".tiff", ".btf"} else "decoded_rgb_png",
            })
        except Exception as exc:
            skipped.append({"detection_id": detection_id, "reason": f"{type(exc).__name__}: {exc}"})

    manifest = {
        "schema_version": 1, "run_id": str(run_id), "module_type": technology,
        "dataset_folder": folder_name, "purpose": "reviewer_verified_false_positive_hard_negatives",
        "images": exported, "skipped": skipped,
    }
    (output / "hard_negative_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return {"output_dir": str(output), "module_type": technology, "exported_count": len(exported),
            "skipped_count": len(skipped), "exported": exported, "skipped": skipped,
            "manifest_path": str(output / "hard_negative_manifest.json")}
