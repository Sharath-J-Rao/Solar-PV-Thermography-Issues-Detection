"""Build a full-taxonomy YOLO-OBB dataset from a georeferenced orthomosaic and issue GeoJSON."""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from pyproj import CRS, Transformer
from shapely import make_valid
from shapely.geometry import Polygon, box, shape
from shapely.strtree import STRtree

from .geo import GeoError
from .georeference import write_png_georeference
from .ingest import IngestError, inspect_asset, read_raster_window
from .inference import _pad_tile, _to_rgb_uint8
from .tiling import make_tile_windows


class DatasetBuildError(ValueError):
    """Raised for invalid input data or an unrecoverable dataset-build step."""


def _load_geojson(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetBuildError(f"Cannot read GeoJSON {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("features"), list):
        raise DatasetBuildError("GeoJSON must be a FeatureCollection with a 'features' list")
    return data


def _geojson_crs(data: dict[str, Any], override: str | None) -> CRS:
    """Use an explicit user CRS, legacy GeoJSON CRS metadata, or RFC 7946 WGS84."""
    candidate: Any = override.strip() if isinstance(override, str) and override.strip() else None
    if candidate is None:
        legacy = data.get("crs")
        if isinstance(legacy, str):
            candidate = legacy
        elif isinstance(legacy, dict):
            props = legacy.get("properties") or {}
            candidate = props.get("name") or props.get("href")
        if candidate is None:
            metadata = data.get("metadata") or {}
            if isinstance(metadata, dict):
                candidate = metadata.get("crs")
    if candidate is None:
        candidate = "EPSG:4326"  # GeoJSON RFC 7946 default coordinate reference system.
    try:
        return CRS.from_user_input(candidate)
    except Exception as exc:
        raise DatasetBuildError(f"Invalid issue GeoJSON CRS '{candidate}': {exc}") from exc


def _polygon_parts(geometry: Any) -> list[Any]:
    """Return polygon parts recursively, including repaired GeometryCollections."""
    if geometry.is_empty:
        return []
    if geometry.geom_type == "Polygon":
        return [geometry]
    if geometry.geom_type in ("MultiPolygon", "GeometryCollection"):
        parts: list[Any] = []
        for child in geometry.geoms:
            parts.extend(_polygon_parts(child))
        return parts
    return []


def build_dataset_from_geojson(
    tif_path: str | Path,
    geojson_path: str | Path,
    out_dir: str | Path,
    *,
    tile_width: int = 640,
    tile_height: int = 512,
    overlap: float = 0.2,
    min_area_px: float = 4.0,
    geojson_crs: str | None = None,
    include_background_tiles: bool = False,
    map_selected_classes_to_hotspot: bool = False,
) -> dict[str, Any]:
    """Convert classified issue polygons to per-tile YOLO-OBB labels.

    All configured QC classes (currently 41) are written to YAML in stable class-ID order,
    even if some do not occur in this orthomosaic. The issue geometries are transformed into
    the orthomosaic's native CRS, then into its pixel grid. PNG training tiles receive .pgw
    and .prj sidecars so their georeferencing remains identical to the source orthomosaic.
    """
    from PIL import Image
    from .config import canonical_class_taxonomy

    tif_path, geojson_path, out_dir = Path(tif_path), Path(geojson_path), Path(out_dir)
    if not tif_path.is_file():
        raise DatasetBuildError(f"Orthomosaic GeoTIFF not found: {tif_path}")
    if not geojson_path.is_file():
        raise DatasetBuildError(f"Issue GeoJSON not found: {geojson_path}")
    if tile_width < 64 or tile_height < 64:
        raise DatasetBuildError("tile_width and tile_height must be at least 64 px")
    if not math.isfinite(overlap) or not 0.0 <= overlap < 1.0:
        raise DatasetBuildError("overlap must be finite and between 0 (inclusive) and 1 (exclusive)")
    if not math.isfinite(min_area_px) or min_area_px <= 0:
        raise DatasetBuildError("min_area_px must be finite and greater than zero")
    if include_background_tiles:
        raise DatasetBuildError("Automatic background tiles are disabled. Add background images explicitly under Train → Negative Samples.")

    source_data = _load_geojson(geojson_path)
    features = source_data["features"]
    try:
        info = inspect_asset(tif_path)
    except IngestError as exc:
        raise DatasetBuildError(str(exc)) from exc
    if info.kind != "raster" or not info.crs or not info.transform:
        raise DatasetBuildError("Orthomosaic must be a georeferenced GeoTIFF with a valid CRS and affine transform")

    try:
        from affine import Affine
        source_transform = Affine(*info.transform)
        inverse_transform = ~source_transform
        input_crs = _geojson_crs(source_data, geojson_crs)
        raster_crs = CRS.from_user_input(info.crs)
        transformer = Transformer.from_crs(input_crs, raster_crs, always_xy=True)
    except Exception as exc:
        raise DatasetBuildError(f"Could not initialise the orthomosaic/GeoJSON CRS transform: {exc}") from exc

    width, height = int(info.width), int(info.height)
    taxonomy = canonical_class_taxonomy()
    taxonomy_classes = sorted(taxonomy["classes"], key=lambda item: int(item["class_id"]))
    names = [item["name"] for item in taxonomy_classes]
    name_to_index = {name: index for index, name in enumerate(names)}
    class_by_id = {int(item["class_id"]): item for item in taxonomy_classes}

    # Preserve original feature boundaries. Two adjacent defects are never unioned.
    # These source labels can optionally be consolidated into the existing Hotspot class.
    # Coldspot is deliberately excluded; this mapping never changes the 41-class taxonomy.
    hotspot_source_classes = {
        "suspected_soiling", "dirt", "vegetation", "single_cell_hotspot",
        "multicell_hotspot", "shadow", "suspected_hotspot", "cracked_modules",
        "shade_induced_module_short_circuit", "junction_box_hot",
    }
    hotspot_index = name_to_index.get("hotspot")
    if map_selected_classes_to_hotspot and hotspot_index is None:
        raise DatasetBuildError("The configured taxonomy does not contain the Hotspot class")
    feature_polygons: list[tuple[int, int, str, str, Any]] = []
    classes_used: set[str] = set()
    source_classes_used: set[str] = set()
    feature_class_mappings: dict[str, dict[str, Any]] = {}
    skipped_invalid = 0
    skipped_non_polygon = 0
    for feature_number, feature in enumerate(features, 1):
        if not isinstance(feature, dict):
            skipped_invalid += 1
            continue
        props = feature.get("properties") or {}
        class_name = str(props.get("class_name") or "").strip()
        raw_id = props.get("class_id")
        class_item = None
        if raw_id not in (None, ""):
            try:
                class_item = class_by_id.get(int(raw_id))
            except (TypeError, ValueError) as exc:
                raise DatasetBuildError(f"Feature {feature_number} has non-numeric class_id '{raw_id}'") from exc
            if class_item is None:
                raise DatasetBuildError(f"Feature {feature_number} uses unknown class_id '{raw_id}'")
        if class_name and class_item and class_name != class_item["name"]:
            raise DatasetBuildError(
                f"Feature {feature_number} has conflicting class_name/class_id: '{class_name}' vs {raw_id}"
            )
        if not class_name and class_item:
            class_name = class_item["name"]
        if not class_name:
            skipped_invalid += 1
            continue
        if class_name not in name_to_index:
            raise DatasetBuildError(
                f"Feature {feature_number} uses unknown class_name '{class_name}'. "
                "Use one of the configured classes in config/classes.json."
            )

        geom_json = feature.get("geometry") or {}
        if geom_json.get("type") not in ("Polygon", "MultiPolygon"):
            skipped_non_polygon += 1
            continue
        try:
            geometry = shape(geom_json)
            if not geometry.is_valid:
                geometry = make_valid(geometry)
            parts = _polygon_parts(geometry)
            if not parts:
                skipped_invalid += 1
                continue
            feature_id = str(feature.get("id") or props.get("feature_id") or props.get("id") or f"feature-{feature_number:06d}")
            source_class_index = name_to_index[class_name]
            mapped_class_name = (
                "hotspot"
                if map_selected_classes_to_hotspot and class_name in hotspot_source_classes
                else class_name
            )
            mapped_class_index = name_to_index[mapped_class_name]
            feature_class_mappings[feature_id] = {
                "source_class_name": class_name,
                "source_model_index": source_class_index,
                "training_class_name": mapped_class_name,
                "training_model_index": mapped_class_index,
                "remapped_to_hotspot": mapped_class_name != class_name,
            }
            for part_no, part in enumerate(parts, 1):
                def project_coords(coords):
                    xy = [(float(point[0]), float(point[1])) for point in coords]
                    xs, ys = transformer.transform([point[0] for point in xy], [point[1] for point in xy], errcheck=True)
                    projected = [inverse_transform * (float(x), float(y)) for x, y in zip(xs, ys)]
                    if not all(math.isfinite(x) and math.isfinite(y) for x, y in projected):
                        raise DatasetBuildError(f"Feature {feature_number} produced non-finite pixel coordinates")
                    return projected

                exterior = project_coords(part.exterior.coords)
                interiors = [project_coords(ring.coords) for ring in part.interiors]
                pixel_geometry = Polygon(exterior, interiors)
                if not pixel_geometry.is_valid:
                    pixel_geometry = make_valid(pixel_geometry)
                for pixel_part in _polygon_parts(pixel_geometry):
                    if pixel_part.area > 0:
                        feature_polygons.append((mapped_class_index, source_class_index, class_name, feature_id, pixel_part))
                        classes_used.add(mapped_class_name)
                        source_classes_used.add(class_name)
                    else:
                        skipped_invalid += 1
        except DatasetBuildError:
            raise
        except Exception as exc:
            raise DatasetBuildError(f"Could not reproject issue feature {feature_number}: {exc}") from exc

    if not feature_polygons:
        raise DatasetBuildError("No valid classified Polygon/MultiPolygon issue geometries remained after CRS conversion")

    # STRtree avoids checking every defect against every tile on large orthomosaics.
    indexed_geometries = [item[4] for item in feature_polygons]
    spatial_index = STRtree(indexed_geometries)
    windows = make_tile_windows(width, height, overlap_fraction=overlap,
                                tile_width=tile_width, tile_height=tile_height)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", tif_path.stem) or "orthomosaic"
    dataset_dir = out_dir / f"{stem}_dataset"
    if dataset_dir.exists():
        raise FileExistsError(f"Output folder already exists: {dataset_dir}. Choose another folder or remove it first.")
    images_dir, labels_dir = dataset_dir / "images", dataset_dir / "labels"
    images_dir.mkdir(parents=True)
    labels_dir.mkdir(parents=True)

    mapping = [
        {"model_index": index, "class_id": int(item["class_id"]), "name": item["name"],
         "display_name": item["display_name"], "color": item["color"], "group": item["group"]}
        for index, item in enumerate(taxonomy_classes)
    ]
    tile_records: list[dict[str, Any]] = []
    saved_tiles = saved_labels = negative_tiles = 0
    skipped_partial_tile_labels = 0
    for window in windows:
        tile_extent = box(window.x_off, window.y_off,
                          window.x_off + window.width, window.y_off + window.height)
        lines: list[str] = []
        feature_ids: list[str] = []
        tile_source_classes: set[str] = set()
        tile_training_classes: set[str] = set()
        partial_issue_in_tile = False
        # Shapely 2 STRtree returns indices; sort to retain source-feature order deterministically.
        candidate_indices = sorted(int(index) for index in spatial_index.query(tile_extent, predicate="intersects"))
        for index in candidate_indices:
            class_index, source_class_index, source_class_name, feature_id, polygon = feature_polygons[index]
            # Never convert a defect clipped by a tile/image edge into a smaller,
            # misleading bounding box. Keep the object only in tiles that contain
            # the complete source polygon; overlapping neighbouring tiles can still
            # provide a complete view of the same issue.
            if not tile_extent.covers(polygon):
                skipped_partial_tile_labels += 1
                partial_issue_in_tile = True
                continue
            for component in _polygon_parts(polygon):
                if component.area < min_area_px:
                    continue
                minimum_rectangle = component.minimum_rotated_rectangle
                if minimum_rectangle.geom_type != "Polygon":
                    continue
                corners = list(minimum_rectangle.exterior.coords)[:4]
                if len(corners) != 4:
                    continue
                # The minimum rotated rectangle can protrude beyond a tile even when
                # the original polygon is contained. Reject it rather than clamp and
                # create a truncated, misleading label at the image boundary.
                eps = 1e-7
                if any(
                    px < window.x_off - eps or px > window.x_off + window.width + eps
                    or py < window.y_off - eps or py > window.y_off + window.height + eps
                    for px, py in corners
                ):
                    skipped_partial_tile_labels += 1
                    partial_issue_in_tile = True
                    continue
                normalized = []
                for px, py in corners:
                    nx = (px - window.x_off) / window.tile_width
                    ny = (py - window.y_off) / window.tile_height
                    if not (-eps <= nx <= 1.0 + eps and -eps <= ny <= 1.0 + eps):
                        normalized = []
                        break
                    normalized.extend((f"{min(1.0, max(0.0, nx)):.6f}", f"{min(1.0, max(0.0, ny)):.6f}"))
                if len(normalized) != 8:
                    skipped_partial_tile_labels += 1
                    partial_issue_in_tile = True
                    continue
                # Exactly 9 fields: class index + four (x,y) pairs.
                lines.append(f"{class_index} " + " ".join(normalized))
                feature_ids.append(feature_id)
                tile_source_classes.add(source_class_name)
                tile_training_classes.add(names[class_index])

        # A tile containing any cropped part of an issue is omitted entirely;
        # partial defects must never be treated as unlabelled background.
        if partial_issue_in_tile:
            continue
        if not lines:
            continue
        raw, valid = read_raster_window(tif_path, window.x_off, window.y_off, window.width, window.height)
        rgb = _pad_tile(_to_rgb_uint8(raw, valid), window)
        image_name = f"{stem}_{window.tile_id}.png"
        image_path = images_dir / image_name
        Image.fromarray(rgb).save(image_path, format="PNG", optimize=True)
        georef = write_png_georeference(image_path, source_transform, info.crs, window.x_off, window.y_off)
        label_path = labels_dir / f"{stem}_{window.tile_id}.txt"
        label_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        saved_tiles += 1
        saved_labels += len(lines)
        if not lines:
            negative_tiles += 1
        tile_records.append({
            "tile_id": window.tile_id, "image": f"images/{image_name}", "label": f"labels/{label_path.name}",
            "x_off": window.x_off, "y_off": window.y_off,
            "valid_width": window.width, "valid_height": window.height,
            "output_width": window.tile_width, "output_height": window.tile_height,
            "labels": len(lines), "feature_ids": feature_ids,
            "source_classes": sorted(tile_source_classes),
            "training_classes": sorted(tile_training_classes),
            "georeference": georef,
        })

    if saved_tiles == 0:
        raise DatasetBuildError("No tile intersected any issue with enough area; nothing was written")

    yaml_names = "\n".join(f"  {item['model_index']}: {item['name']}" for item in mapping)
    data_yaml_path = dataset_dir / "data.yaml"
    data_yaml_path.write_text(
        "# Generated by Solar PV Thermography Detection App v2.1.10.16 All 41 configured QC classes are retained.\n"
        "# Training/validation are prepared by the Train workspace; do not use this single-folder YAML directly for final metrics.\n"
        f"path: {dataset_dir.resolve().as_posix()}\ntrain: images\nval: images\nnc: {len(mapping)}\nnames:\n{yaml_names}\n",
        encoding="utf-8",
    )
    try:
        import rasterio
        with rasterio.open(tif_path) as raster:
            raster_wkt = raster.crs.to_wkt() if raster.crs else None
    except Exception:
        raster_wkt = None
    # Record the source orthomosaic GSD without resampling or normalizing any pixels.
    gsd = {"x_m_per_px": None, "y_m_per_px": None, "mean_m_per_px": None, "method": None}
    try:
        from pyproj import Geod
        col_vector = (float(source_transform.a), float(source_transform.d))
        row_vector = (float(source_transform.b), float(source_transform.e))
        if raster_crs.is_projected:
            unit_factor = float(raster_crs.axis_info[0].unit_conversion_factor or 1.0)
            gsd_x = math.hypot(*col_vector) * unit_factor
            gsd_y = math.hypot(*row_vector) * unit_factor
            gsd_method = "projected_affine_vectors_converted_to_metres"
        elif raster_crs.is_geographic:
            geod = raster_crs.get_geod() or Geod(ellps="WGS84")
            centre = source_transform * (width / 2.0, height / 2.0)
            next_col = (centre[0] + col_vector[0], centre[1] + col_vector[1])
            next_row = (centre[0] + row_vector[0], centre[1] + row_vector[1])
            gsd_x = abs(geod.inv(centre[0], centre[1], next_col[0], next_col[1])[2])
            gsd_y = abs(geod.inv(centre[0], centre[1], next_row[0], next_row[1])[2])
            gsd_method = "geodesic_affine_vectors_at_raster_centre"
        else:
            gsd_x = gsd_y = None
            gsd_method = "unsupported_crs_units"
        if gsd_x is not None and gsd_y is not None and all(math.isfinite(v) and v > 0 for v in (gsd_x, gsd_y)):
            gsd = {"x_m_per_px": gsd_x, "y_m_per_px": gsd_y,
                   "mean_m_per_px": (gsd_x + gsd_y) / 2.0, "method": gsd_method}
        else:
            gsd["method"] = gsd_method
    except Exception as exc:
        gsd["method"] = f"unavailable: {type(exc).__name__}: {exc}"

    manifest = {
        "schema_version": "2.1.0",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "make_dataset_tab",
        "orthomosaic_path": str(tif_path.resolve()), "orthomosaic_sha256": info.sha256,
        "orthomosaic_size_px": [width, height],
        "orthomosaic_crs": info.crs, "orthomosaic_crs_wkt": raster_wkt,
        "orthomosaic_transform": list(info.transform),
        "orthomosaic_gsd": gsd,
        "source_pixels_resampled": False,
        "issue_geojson_path": str(geojson_path.resolve()),
        "issue_geojson_crs": input_crs.to_string(),
        "geometry_processing_crs": raster_crs.to_string(),
        "tile_width": tile_width, "tile_height": tile_height, "overlap": overlap,
        "min_area_px": min_area_px, "include_background_tiles": False,
        "taxonomy_name": taxonomy["name"], "taxonomy_schema_version": taxonomy["schema_version"],
        "taxonomy_hash": taxonomy["hash"], "num_classes": len(mapping),
        "classes_used": [{"class_name": item["name"], "class_display_name": item["display_name"],
                          "class_id": int(item["class_id"])}
                         for item in taxonomy_classes if item["name"] in classes_used],
        "source_classes_used": [{"class_name": item["name"], "class_display_name": item["display_name"],
                                  "class_id": int(item["class_id"])}
                                 for item in taxonomy_classes if item["name"] in source_classes_used],
        "hotspot_remap": {
            "enabled": bool(map_selected_classes_to_hotspot),
            "target_class": "hotspot" if map_selected_classes_to_hotspot else None,
            "source_classes": sorted(hotspot_source_classes) if map_selected_classes_to_hotspot else [],
            "coldspot_excluded": True,
            "feature_mapping": feature_class_mappings,
        },
        "tiles_written": saved_tiles, "positive_label_instances": saved_labels,
        "negative_tiles_written": negative_tiles, "tiles": tile_records,
        "skipped_invalid_features": skipped_invalid,
        "skipped_non_polygon_features": skipped_non_polygon,
        "skipped_partial_tile_labels": skipped_partial_tile_labels,
        "adjacent_feature_policy": "Independent GeoJSON features are not unioned; neighbouring defects preserve their own class index and OBB row.",
        "crs_policy": "Issue coordinates are transformed to orthomosaic native CRS before pixel mapping. PNG tiles preserve the source CRS and per-tile affine transform through .pgw, .prj and GDAL PAM .aux.xml sidecars.",
        "gsd_policy": "Source GSD is recorded in metres per pixel where CRS units permit; imagery is never resampled or normalized to a common GSD.",
    }
    (dataset_dir / "export_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "dataset_dir": str(dataset_dir.resolve()), "data_yaml": str(data_yaml_path.resolve()),
        "tiles_written": saved_tiles, "label_instances_written": saved_labels,
        "negative_tiles_written": negative_tiles, "classes": [item["display_name"] for item in taxonomy_classes],
        "classes_used": [item["name"] for item in taxonomy_classes if item["name"] in classes_used],
        "source_classes_used": [item["name"] for item in taxonomy_classes if item["name"] in source_classes_used],
        "hotspot_remap_enabled": bool(map_selected_classes_to_hotspot),
        "orthomosaic_gsd": gsd,
        "taxonomy_hash": taxonomy["hash"], "num_classes": len(mapping),
        "orthomosaic_crs": raster_crs.to_string(), "issue_geojson_crs": input_crs.to_string(),
        "skipped_invalid_features": skipped_invalid,
        "skipped_non_polygon_features": skipped_non_polygon,
        "skipped_partial_tile_labels": skipped_partial_tile_labels,
    }
