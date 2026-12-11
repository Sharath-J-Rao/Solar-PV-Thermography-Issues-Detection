"""Persistent registry for background-only images shared by all training runs."""
from __future__ import annotations

import hashlib
import json
import os
import base64
import io
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .training import IMAGE_EXTENSIONS, EXCLUDED_DIRS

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


def _raster_preview(path: Path, max_side: int = 1600) -> tuple[str, int, int, bool]:
    """Create a small display preview from a raster without loading the full orthomosaic."""
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    with rasterio.open(path) as dataset:
        width, height = int(dataset.width), int(dataset.height)
        scale = min(1.0, float(max_side) / max(width, height))
        out_width = max(1, int(round(width * scale)))
        out_height = max(1, int(round(height * scale)))
        band_count = min(3, int(dataset.count))
        if band_count < 1:
            raise ValueError("The raster has no readable bands")
        data = dataset.read(
            indexes=list(range(1, band_count + 1)),
            out_shape=(band_count, out_height, out_width),
            resampling=Resampling.bilinear,
        )
        def scale_band(band):
            values = band.astype(np.float32, copy=False)
            finite = np.isfinite(values)
            if not finite.any():
                return np.zeros(values.shape, dtype=np.uint8)
            low, high = np.percentile(values[finite], (2, 98))
            if high <= low:
                low, high = float(np.min(values[finite])), float(np.max(values[finite]))
            if high <= low:
                return np.zeros(values.shape, dtype=np.uint8)
            return np.clip((values - low) * (255.0 / (high - low)), 0, 255).astype(np.uint8)
        if band_count == 1:
            gray = scale_band(data[0])
            rgb = np.repeat(gray[:, :, None], 3, axis=2)
        else:
            rgb = np.stack([scale_band(data[index]) for index in range(3)], axis=2)
        from PIL import Image
        output = io.BytesIO()
        Image.fromarray(rgb, mode="RGB").save(output, format="JPEG", quality=88, optimize=True)
        is_georeferenced = bool(dataset.crs)
        return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii"), width, height, is_georeferenced


def preview_negative_source(path_value: str) -> dict[str, Any]:
    """Return a display preview and original pixel dimensions for an image or orthomosaic."""
    source = Path(path_value).expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in IMAGE_EXTENSIONS:
        raise ValueError(f"Unsupported or missing image: {source}")
    if source.suffix.lower() in {".tif", ".tiff"}:
        try:
            data_uri, width, height, is_georeferenced = _raster_preview(source)
            return {"preview": data_uri, "width": width, "height": height,
                    "is_orthomosaic": is_georeferenced, "preview_kind": "raster"}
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

    def list_sources(self) -> list[dict[str, Any]]:
        result = []
        for item in self._read():
            folder = Path(str(item.get("path", ""))).expanduser()
            count = sum(1 for _ in _iter_images(folder)) if folder.is_dir() else 0
            category = str(item.get("category", "other"))
            result.append({"id": str(item.get("id", "")), "path": str(folder),
                           "category": category, "category_label": NEGATIVE_CATEGORIES.get(category, "Other background"),
                           "image_count": count, "added_utc": item.get("added_utc", "")})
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
                self._write(sources)
                return {"id": item["id"], "path": str(folder), "category": category,
                        "category_label": NEGATIVE_CATEGORIES[category], "image_count": image_count,
                        "already_registered": True}
        source_id = hashlib.sha256((normalized + "|" + category).encode("utf-8")).hexdigest()[:16]
        sources.append({"id": source_id, "path": str(folder), "category": category,
                        "added_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")})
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
        if not source.is_file() or source.suffix.lower() not in IMAGE_EXTENSIONS:
            raise ValueError(f"Unsupported or missing image: {source}")
        x, y, width, height = (int(x), int(y), int(width), int(height))
        output_dir = self.path.parent / "clipped" / category
        output_dir.mkdir(parents=True, exist_ok=True)
        clip_id = uuid.uuid4().hex[:12]
        saved: list[dict[str, Any]] = []
        georeferenced = False

        if source.suffix.lower() in {".tif", ".tiff"}:
            try:
                import rasterio
                from rasterio.windows import Window
                with rasterio.open(source) as dataset:
                    x, y, width, height = _validate_crop_bounds(x, y, width, height, dataset.width, dataset.height)
                    georeferenced = bool(dataset.crs)
                    do_tile = bool(tile_orthomosaic or georeferenced)
                    offsets_x = _tile_offsets(width, tile_width, overlap) if do_tile else [0]
                    offsets_y = _tile_offsets(height, tile_height, overlap) if do_tile else [0]
                    import numpy as np
                    profile_base = dataset.profile.copy()
                    source_dtype = np.dtype(dataset.dtypes[0])
                    predictor = 3 if source_dtype.kind == "f" else (2 if source_dtype.kind in {"i", "u"} and source_dtype.itemsize > 1 else 1)
                    profile_base.update(driver="GTiff", compress="deflate", predictor=predictor)
                    for row_index, offset_y in enumerate(offsets_y):
                        for col_index, offset_x in enumerate(offsets_x):
                            tile_w = min(tile_width, width - offset_x) if do_tile else width
                            tile_h = min(tile_height, height - offset_y) if do_tile else height
                            window = Window(x + offset_x, y + offset_y, tile_w, tile_h)
                            array = dataset.read(window=window)
                            profile = profile_base.copy()
                            profile.update(width=tile_w, height=tile_h, transform=dataset.window_transform(window))
                            out_path = output_dir / f"{clip_id}_{row_index:04d}_{col_index:04d}.tif"
                            with rasterio.open(out_path, "w", **profile) as target:
                                target.write(array)
                                target.update_tags(negative_sample="true", source_image=source.name,
                                                   crop_x=str(x + offset_x), crop_y=str(y + offset_y),
                                                   crop_width=str(tile_w), crop_height=str(tile_h))
                            saved.append({"path": str(out_path), "x": x + offset_x, "y": y + offset_y,
                                          "width": tile_w, "height": tile_h})
            except ImportError:
                # Pillow can still handle a non-georeferenced TIFF; GeoTIFF tiling needs rasterio.
                try:
                    from PIL import Image
                except ImportError as exc:
                    raise ValueError("Rasterio or Pillow is required to crop TIFF images") from exc
                with Image.open(source) as image:
                    x, y, width, height = _validate_crop_bounds(x, y, width, height, image.width, image.height)
                    region = image.crop((x, y, x + width, y + height))
                    region.save(output_dir / f"{clip_id}_0000_0000.png", format="PNG")
                    saved.append({"path": str(output_dir / f"{clip_id}_0000_0000.png"), "x": x, "y": y,
                                  "width": width, "height": height})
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
