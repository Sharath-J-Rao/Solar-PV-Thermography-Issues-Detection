"""Conservative raw-frame to orthomosaic registration for Option 2.

Camera-position exports are used to restrict the search area; image features then
verify the mapping. A position-only match is never accepted as a georeference.
"""
from __future__ import annotations

from contextlib import closing

import csv
import logging
import math
import os
import re
import shlex
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable
from xml.etree import ElementTree as ET


import numpy as np


@dataclass(frozen=True)
class CameraPose:
    """Encapsulates camera pose state and operations."""
    image_name: str
    x: float
    y: float
    z: float | None
    crs: str
    yaw: float | None = None
    pitch: float | None = None
    roll: float | None = None
    source_file: str | None = None
    # Explicit off-nadir angle only; yaw/pitch conventions are not inferred.
    off_nadir_angle_deg: float | None = None


@dataclass(frozen=True)
class ImageRegistration:
    """Encapsulates image registration state and operations."""
    status: str
    method: str | None = None
    homography: tuple[tuple[float, float, float], ...] | None = None
    inliers: int = 0
    matches: int = 0
    inlier_ratio: float = 0.0
    median_reprojection_error: float | None = None
    pose_used: bool = False
    error: str | None = None
    # Convex hull of inlier feature locations, in original raw-image pixels.
    support_polygon: tuple[tuple[float, float], ...] | None = None
    feature_engine: str | None = None
    fallback_chain: tuple[str, ...] = ()
    absolute_anchor_verified: bool = False
    relative_reconstruction_only: bool = False
    triangulated_points: int = 0
    reconstruction_image_count: int = 0


def serialize_camera_pose_metadata(pose: CameraPose | None) -> dict[str, Any]:
    """Serialize validated camera GPS/POS coordinates and provenance onto a registration row."""
    if pose is None:
        return {}
    try:
        cx = float(pose.x)
        cy = float(pose.y)
    except (TypeError, ValueError, OverflowError):
        return {}
    crs_str = str(pose.crs or "").strip()
    if not (math.isfinite(cx) and math.isfinite(cy)) or not crs_str:
        return {}
    cz: float | None = None
    if pose.z is not None:
        try:
            zv = float(pose.z)
            if math.isfinite(zv):
                cz = zv
        except (TypeError, ValueError, OverflowError):
            cz = None
    src_raw = str(pose.source_file or "").strip()
    src_low = src_raw.casefold()
    if src_raw and not src_low.endswith((".jpg", ".jpeg", ".tif", ".tiff", ".png", ".bmp", ".webp", ".xmp")):
        gps_src = "calibration_pos_sidecar"
    elif src_low.endswith(".xmp"):
        gps_src = "xmp_sidecar_or_packet"
    else:
        gps_src = "embedded_exif_xmp"

    lon_val: float | None = None
    lat_val: float | None = None
    crs_up = crs_str.upper()
    if crs_up in {"EPSG:4326", "WGS84", "CRS84", "OGC:CRS84"}:
        if -180.0 <= cx <= 180.0 and -90.0 <= cy <= 90.0 and not (abs(cx) < 1e-9 and abs(cy) < 1e-9):
            lon_val, lat_val = cx, cy
    else:
        try:
            tr = _cached_transformer(crs_str, "EPSG:4326")
            tx, ty = tr.transform(cx, cy)
            tx_f, ty_f = float(tx), float(ty)
            if math.isfinite(tx_f) and math.isfinite(ty_f) and -180.0 <= tx_f <= 180.0 and -90.0 <= ty_f <= 90.0 and not (abs(tx_f) < 1e-9 and abs(ty_f) < 1e-9):
                lon_val, lat_val = tx_f, ty_f
        except Exception:
            lon_val, lat_val = None, None

    return {
        "camera_x": cx,
        "camera_y": cy,
        "camera_z": cz,
        "camera_crs": crs_str,
        "camera_lon": lon_val,
        "camera_lat": lat_val,
        "gps_position_source": gps_src,
    }


def _norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().casefold())


def _cached_transformer(source_crs: str, target_crs: str):
    """Reuse the shared grid-aware PROJ transformer cache from thermoai.geo."""
    from ..geo import _cached_transformer as _geo_cached_transformer
    return _geo_cached_transformer(source_crs, target_crs)


def _number(value: Any) -> float | None:
    try:
        cleaned = str(value).strip().replace(",", ".")
        if not cleaned:
            return None
        result = float(cleaned)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _first(row: dict[str, Any], names: Iterable[str]) -> Any:
    """Find a named POS column, tolerating unit suffixes such as '(deg)' or '(m)'."""
    by_key = {_norm(key): value for key, value in row.items()}
    for name in names:
        key = _norm(name)
        if key in by_key and str(by_key[key]).strip():
            return by_key[key]
        # Longer labels such as Latitude (deg) and Longitude (deg) normalize
        # to a known prefix. Keep single-letter axes exact to avoid XError/YError.
        if len(key) > 2:
            for column, value in by_key.items():
                if column.startswith(key) and str(value).strip():
                    return value
    return None


def _image_keys(image_name: str) -> set[str]:
    name = str(image_name or "").strip().strip('"\'')
    if not name:
        return set()
    path = Path(name.replace("\\", "/"))
    keys = {path.name.casefold(), path.stem.casefold()}
    try:
        keys.add(str(path.resolve()).casefold())
    except OSError:
        logging.debug("Could not resolve optional image path alias for %s", image_name, exc_info=True)
    return {key for key in keys if key}


def _put_pose(index: dict[str, CameraPose | None], pose: CameraPose) -> None:
    for key in _image_keys(pose.image_name):
        if key not in index:
            index[key] = pose
        elif index[key] is not None and index[key] != pose:
            # Duplicate basenames with different positions are ambiguous; do not
            # pick one silently. A global feature search can still be attempted.
            index[key] = None


def _split_line(line: str, delimiter: str | None = None) -> list[str]:
    text = line.strip().lstrip("\ufeff")
    if not text:
        return []
    if delimiter == ",":
        return [item.strip().strip('"') for item in next(csv.reader([text]))]
    if delimiter == ";":
        return [item.strip().strip('"') for item in next(csv.reader([text], delimiter=";"))]
    if delimiter == "\t":
        return [item.strip().strip('"') for item in text.split("\t")]
    try:
        return shlex.split(text)
    except ValueError:
        return re.split(r"\s+", text)


def _read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/plugins/raw_frame_registration.py:145", exc_info=True)
            continue
    return path.read_text(encoding="latin-1", errors="replace")


def _table_rows(path: Path, default_crs: str, override_crs: str | None) -> list[CameraPose]:
    """Read common DJI Terra, PIX4D, ODM and generic camera-pose tables."""
    content = _read_text(path)
    lines = [line.strip() for line in content.splitlines() if line.strip() and not line.lstrip().startswith(("//", "#"))]
    if not lines:
        return []

    file_crs = None
    if re.match(r"^(EPSG:\s*\d+|WGS84\s+UTM\s+\d+[NS]?)$", lines[0], re.I) or "+proj=" in lines[0]:
        file_crs = lines.pop(0).replace(" ", "") if lines[0].upper().startswith("WGS84") else lines.pop(0)
        if file_crs.upper().startswith("WGS84UTM"):
            match = re.search(r"(\d+)([NS]?)$", file_crs, re.I)
            if match:
                zone, hemisphere = int(match.group(1)), match.group(2).upper()
                file_crs = f"EPSG:{32600 + zone if hemisphere != 'S' else 32700 + zone}"
    if not lines:
        return []

    # Delimiters used by the software exports differ. Preserve quoted file paths.
    first = lines[0]
    delimiter_counts = {",": first.count(","), ";": first.count(";"), "\t": first.count("\t")}
    most_common_delimiter = max(delimiter_counts, key=delimiter_counts.get)
    delimiter = most_common_delimiter if delimiter_counts[most_common_delimiter] > 0 else None
    parsed = [_split_line(line, delimiter) for line in lines[:20000]]
    header_index = None
    header = []
    for idx, row in enumerate(parsed[:20]):
        normalized = {_norm(value) for value in row}
        has_image = any(value in {"image", "imagename", "photoname", "filename", "photo", "name"}
                        or value.startswith(("imagename", "photoname", "filename")) for value in normalized)
        has_xy = any(value in {"x", "y", "xm", "ym", "xcoord", "ycoord", "easting", "northing", "longitude", "lon", "latitude", "lat"}
                     or value.startswith(("easting", "northing", "longitude", "latitude", "xcoord", "ycoord")) for value in normalized)
        if has_image and has_xy:
            header_index, header = idx, row
            break

    rows: list[CameraPose] = []
    if header_index is not None:
        # PIX4D's whitespace export may split the multi-word heading "Image Name"
        # into two cells even though each corresponding filename is a single token.
        header_fields = list(header)
        data_rows = parsed[header_index + 1:]
        if (
            delimiter is None
            and len(header_fields) >= 4
            and _norm(header_fields[0]) in {"image", "photo", "file"}
            and _norm(header_fields[1]) == "name"
        ):
            header_fields = [f"{header_fields[0]} {header_fields[1]}", *header_fields[2:]]
        for values in data_rows:
            if len(values) < len(header_fields):
                continue
            record = dict(zip(header_fields, values))
            image_name = _first(record, ("image name", "photo name", "image", "filename", "photo", "name"))
            lat = _number(_first(record, ("latitude", "lat")))
            lon = _number(_first(record, ("longitude", "lon", "long")))
            xx = _number(_first(record, ("x", "xm", "xcoord", "x coordinate", "easting", "e")))
            yy = _number(_first(record, ("y", "ym", "ycoord", "y coordinate", "northing", "n")))
            zz = _number(_first(record, ("z", "altitude", "alt", "height")))
            if lat is not None and lon is not None:
                xx, yy, crs = lon, lat, "EPSG:4326"
            elif xx is not None and yy is not None:
                crs = override_crs or file_crs or default_crs
            else:
                continue
            if not image_name:
                continue
            yaw = _number(_first(record, ("yaw", "heading", "flight yaw", "yaw angle")))
            pitch = _number(_first(record, ("pitch", "gimbal pitch", "pitch angle")))
            roll = _number(_first(record, ("roll", "gimbal roll", "roll angle")))
            off_nadir = _number(_first(record, ("off nadir angle", "off-nadir angle", "off_nadir_angle_deg")))
            # PIX4D/photogrammetry omega-phi-kappa is retained as metadata only;
            # we do not silently reinterpret those angles as yaw/pitch/roll/off-nadir.
            pose = CameraPose(str(image_name), float(xx), float(yy), zz, str(crs), yaw, pitch, roll,
                              str(path), off_nadir)
            rows.append(pose)
        return rows

    # ODM geo.txt layout: projection on line 1, then image X Y [Z] [yaw pitch roll].
    if file_crs:
        for values in parsed:
            if len(values) < 3:
                continue
            image_name = values[0]
            xx, yy = _number(values[1]), _number(values[2])
            if xx is None or yy is None:
                continue
            zz = _number(values[3]) if len(values) > 3 else None
            yaw = _number(values[4]) if len(values) > 4 else None
            pitch = _number(values[5]) if len(values) > 5 else None
            roll = _number(values[6]) if len(values) > 6 else None
            rows.append(CameraPose(image_name, xx, yy, zz, override_crs or file_crs, yaw, pitch, roll, str(path)))
        return rows

    # PIX4D calibrated external camera parameters often have a whitespace header
    # and columns Image Name, X, Y, Z, Omega, Phi, Kappa. The generic table path above
    # handles named columns; this catches files with a leading multi-token header.
    lower_name = path.name.casefold()
    if "calibrated_external_camera_parameters" in lower_name:
        for values in parsed:
            if len(values) < 7:
                continue
            # PIX4D stores image names as one token in this export.
            xx, yy = _number(values[1]), _number(values[2])
            if xx is None or yy is None:
                continue
            zz = _number(values[3])
            rows.append(CameraPose(values[0], xx, yy, zz, override_crs or default_crs,
                                   source_file=str(path)))
    return rows


def _parse_xmp_gps_coord(raw_value: Any, ref_value: Any = None) -> float | None:
    """Parse decimal, DMS ('12,58.32N' / '12 58 19.2 S'), or Ref-qualified XMP GPS coordinates."""
    if raw_value is None:
        return None
    text = str(raw_value).strip()
    if not text:
        return None
    hemi = str(ref_value or "").strip().upper()[:1]
    if text[-1:].upper() in {"N", "S", "E", "W"}:
        hemi = text[-1:].upper()
        text = text[:-1].strip()
    sign = -1.0 if hemi in {"S", "W"} else 1.0
    direct = _number(text)
    if direct is not None:
        return -abs(direct) if sign < 0 and direct > 0 else direct
    parts = [p for p in re.split(r"[,:\s]+", text) if p]
    if len(parts) in (2, 3):
        nums = [_number(p) for p in parts]
        if all(n is not None for n in nums):
            deg = abs(float(nums[0]))
            minutes = float(nums[1])
            seconds = float(nums[2]) if len(nums) == 3 else 0.0
            val = deg + (minutes / 60.0) + (seconds / 3600.0)
            return (-val if (sign < 0 or str(parts[0]).strip().startswith("-")) else val)
    return None


def _xml_poses(path: Path, default_crs: str, override_crs: str | None) -> list[CameraPose]:
    """Read position references from Metashape-style camera XML or XMP sidecars."""
    try:
        from ..xml_metadata import parse_metadata_xml
        root = parse_metadata_xml(_read_text(path))
    except (ET.ParseError, OSError):
        return []
    root_attrs = {_norm(k): v for k, v in root.attrib.items()}
    embedded_crs = None
    for element in root.iter():
        tag = element.tag.split("}")[-1].casefold()
        if tag in {"wkt", "proj4", "projection"} and element.text and element.text.strip():
            embedded_crs = element.text.strip()
            break
    crs = override_crs or root_attrs.get("crs") or root_attrs.get("srs") or embedded_crs or default_crs
    # XMP/EXIF metadata commonly stores GPS coordinates as attributes/elements.
    if path.suffix.casefold() == ".xmp":
        flat: dict[str, str] = {}
        for element in root.iter():
            for key, value in element.attrib.items():
                flat[_norm(key.split("}")[-1].split(":")[-1])] = value
            if element.text and element.text.strip():
                flat[_norm(element.tag.split("}")[-1].split(":")[-1])] = element.text.strip()
        lat = _parse_xmp_gps_coord(flat.get("gpslatitude") or flat.get("latitude"), flat.get("gpslatituderef"))
        lon = _parse_xmp_gps_coord(flat.get("gpslongitude") or flat.get("longitude"), flat.get("gpslongituderef"))
        alt = _number(flat.get("relativealtitude") or flat.get("gpsaltitude") or flat.get("absolutealtitude"))
        if lat is not None and lon is not None:
            image_name = path.name[:-4] if path.name.casefold().endswith(".xmp") else path.stem
            return [CameraPose(image_name, lon, lat, alt, "EPSG:4326",
                               _number(flat.get("gimbalyawdegree") or flat.get("flightyawdegree")),
                               _number(flat.get("gimbalpitchdegree") or flat.get("flightpitchdegree")),
                               _number(flat.get("gimbalrolldegree") or flat.get("flightrolldegree")), str(path),
                               _number(flat.get("offnadirangle") or flat.get("offnadirangledegree")))]
        return []

    poses: list[CameraPose] = []
    for camera in root.iter():
        if camera.tag.split("}")[-1].casefold() != "camera":
            continue
        label = camera.attrib.get("label") or camera.attrib.get("name")
        if not label:
            continue
        x = y = z = None
        used_geographic_attrs = False
        # Metashape XML may store a georeferenced camera reference or transform.
        for element in camera.iter():
            tag = element.tag.split("}")[-1].casefold()
            attrs = {_norm(k): v for k, v in element.attrib.items()}
            if tag in {"location", "position", "reference"}:
                lon_val = _number(attrs.get("lon") or attrs.get("longitude"))
                lat_val = _number(attrs.get("lat") or attrs.get("latitude"))
                if lon_val is not None and lat_val is not None:
                    x, y = lon_val, lat_val
                    used_geographic_attrs = True
                else:
                    x = _number(attrs.get("x"))
                    y = _number(attrs.get("y"))
                z = _number(attrs.get("z") or attrs.get("alt") or attrs.get("altitude"))
                if x is not None and y is not None:
                    break
        if x is None or y is None:
            continue
        # Explicit longitude/latitude attributes on the camera or matched location tag are WGS84.
        coordinate_crs = (
            "EPSG:4326"
            if (used_geographic_attrs or "lon" in str(camera.attrib).casefold() or "latitude" in str(camera.attrib).casefold())
            else crs
        )
        poses.append(CameraPose(label, x, y, z, coordinate_crs, source_file=str(path)))
    return poses


def load_pix4d_camera_blocks(path: Path) -> tuple[dict[str, tuple[int, int]], int]:
    """Validate Pix4D/Metashape-compatible K, distortion, local t and rotation blocks.

    Local camera positions are intentionally not geographic coordinates. External
    camera XYZ still guides map registration; these records validate frame dimensions
    and camera calibration availability without changing the original pixel geometry.
    """
    lines = [line.strip() for line in _read_text(path).splitlines()
             if line.strip() and not line.lstrip().startswith(("#", "//"))]
    sizes: dict[str, tuple[int, int]] = {}
    bad = 0
    i = 0
    while i < len(lines):
        tokens = lines[i].rsplit(None, 2)
        try:
            width, height = int(tokens[-2]), int(tokens[-1])
            name = tokens[0].strip('"')
            if width <= 0 or height <= 0 or not Path(name).suffix:
                raise ValueError
        except (ValueError, IndexError):
            i += 1
            continue
        try:
            rows = [[float(v) for v in line.split()] for line in lines[i + 1:i + 10]]
            if len(rows) != 9 or [len(r) for r in rows] != [3, 3, 3, 3, 2, 3, 3, 3, 3]:
                raise ValueError("Invalid calibration block")
            if not all(math.isfinite(v) for row in rows for v in row):
                raise ValueError("Non-finite calibration")
            k = np.asarray(rows[:3])
            rotation = np.asarray(rows[6:9])
            if k[0, 0] <= 0 or k[1, 1] <= 0 or not np.allclose(k[2], (0, 0, 1), atol=1e-5):
                raise ValueError("Invalid camera matrix")
            if not np.allclose(rotation @ rotation.T, np.eye(3), atol=0.01) or abs(np.linalg.det(rotation) - 1) > 0.02:
                raise ValueError("Invalid camera rotation")
            for key in _image_keys(name):
                if key in sizes and sizes[key] != (width, height):
                    sizes[key] = (0, 0)  # Ambiguous duplicate names cannot be trusted.
                else:
                    sizes[key] = (width, height)
            i += 10
        except (TypeError, ValueError, IndexError, np.linalg.LinAlgError):
            bad += 1
            i += 1
    return sizes, bad


def load_camera_pose_index(
    source_path: str | Path | None,
    *,
    target_crs: str,
    override_crs: str | None = None,
) -> tuple[dict[str, CameraPose | None], dict[str, Any]]:
    """Load photo positions from common processing-software exports.

    Supported pose sources: DJI Terra POS CSV/TXT, PIX4D calibrated external
    camera-parameter TXT, OpenDroneMap geo.txt, Metashape XML where camera
    reference positions are present, and XMP sidecars with GPS tags. These data
    only guide the registration search; image features must still verify it.
    """
    empty = {"files_scanned": 0, "pose_records": 0, "matched_pose_records": 0,
             "warnings": [], "formats": [], "target_crs": None, "skipped_symlinks": 0}
    if not source_path:
        return {}, empty
    from pyproj import CRS
    try:
        destination_crs = CRS.from_user_input(target_crs)
        if override_crs:
            CRS.from_user_input(override_crs)
    except Exception as exc:
        raise ValueError(f"Invalid camera-position CRS: {exc}") from exc
    root = Path(source_path).expanduser()
    if root.is_symlink() or not root.exists():
        raise ValueError(f"Camera calibration/position input does not exist or is a symbolic link: {root}")
    root = root.resolve(strict=True)
    supported = {".csv", ".txt", ".pos", ".xml", ".xmp"}
    skipped_symlinks = 0
    if root.is_file():
        files = [root] if not root.is_symlink() else []
    else:
        files = []
        # Do not descend through linked directories or read linked files from a
        # calibration folder; camera-pose tables are trusted only inside its root.
        for current, directories, filenames in os.walk(root, topdown=True, followlinks=False):
            current_path = Path(current)
            kept_directories = []
            for directory in directories:
                candidate = current_path / directory
                if candidate.is_symlink():
                    skipped_symlinks += 1
                else:
                    kept_directories.append(directory)
            directories[:] = kept_directories
            for filename in filenames:
                candidate = current_path / filename
                if candidate.is_symlink():
                    skipped_symlinks += 1
                    continue
                if candidate.suffix.casefold() in supported and candidate.is_file():
                    files.append(candidate)
    # Full Pix4D blocks use a local camera coordinate system, not the map CRS.
    files = [p for p in files if p.suffix.casefold() in supported]
    complete_files = [p for p in files if p.name.casefold().endswith("calibrated_camera_parameters.txt")]
    files = [p for p in files if p not in complete_files]
    if len(files) > 5000:
        raise ValueError("The calibration input contains more than 5,000 candidate files; select the relevant export folder.")
    index: dict[str, CameraPose | None] = {}
    formats: set[str] = set()
    warnings: list[str] = []
    record_count = 0
    complete_sizes = {}
    invalid_complete = 0
    for path in complete_files:
        try:
            if path.stat().st_size > 100 * 1024 * 1024:
                raise ValueError("Calibration file exceeds size limit")
            sizes, invalid = load_pix4d_camera_blocks(path)
            invalid_complete += invalid
            for key, size in sizes.items():
                complete_sizes[key] = size if complete_sizes.get(key, size) == size else (0, 0)
            if sizes:
                formats.add("PIX4D complete camera parameters (validated)")
            else:
                warnings.append(f"No valid complete camera blocks in {path.name}.")
        except Exception as exc:
            warnings.append(f"Could not validate {path.name}: {exc}")
    if invalid_complete:
        warnings.append(f"Invalid complete camera blocks: {invalid_complete}.")
    if skipped_symlinks:
        warnings.append(f"Skipped {skipped_symlinks} symbolic-link calibration entries.")
    if not files:
        warnings.append("No supported camera-position files were found in the selected calibration input.")
    for path in files:
        try:
            if path.is_symlink() or not path.is_file():
                warnings.append(f"Skipped non-regular calibration entry: {path.name}")
                continue
            if path.stat().st_size > 100 * 1024 * 1024:
                warnings.append(f"Skipped unusually large calibration file: {path.name}")
                continue
            if path.suffix.casefold() in {".xml", ".xmp"}:
                poses = _xml_poses(path, target_crs, override_crs)
                if poses:
                    formats.add("Metashape XML" if path.suffix.casefold() == ".xml" else "XMP GPS metadata")
            else:
                poses = _table_rows(path, target_crs, override_crs)
                if poses:
                    low_name = path.name.casefold()
                    if "calibrated_external_camera_parameters" in low_name:
                        formats.add("PIX4D external camera parameters")
                    elif "geo" in low_name:
                        formats.add("OpenDroneMap / generic geolocation table")
                    else:
                        formats.add("DJI Terra POS / generic camera POS table")
            for pose in poses:
                try:
                    src = CRS.from_user_input(pose.crs)
                    if not math.isfinite(float(pose.x)) or not math.isfinite(float(pose.y)):
                        raise ValueError("camera position contains non-finite coordinates")
                    if pose.z is not None and not math.isfinite(float(pose.z)):
                        raise ValueError("camera altitude contains a non-finite value")
                    if src.is_geographic and not (-180.0 <= float(pose.x) <= 180.0 and -90.0 <= float(pose.y) <= 90.0):
                        raise ValueError("geographic camera coordinates are outside longitude/latitude bounds")
                    if src != destination_crs:
                        transformer = _cached_transformer(src.to_string(), destination_crs.to_string())
                        tx, ty = transformer.transform(pose.x, pose.y, errcheck=True)
                    else:
                        tx, ty = pose.x, pose.y
                    if math.isfinite(tx) and math.isfinite(ty):
                        projected = CameraPose(pose.image_name, float(tx), float(ty), pose.z,
                                               destination_crs.to_string(), pose.yaw, pose.pitch, pose.roll,
                                               pose.source_file, pose.off_nadir_angle_deg)
                        _put_pose(index, projected)
                        record_count += 1
                except Exception as exc:
                    warnings.append(f"Could not transform {pose.image_name} from {pose.crs}: {exc}")
        except Exception as exc:
            warnings.append(f"Could not parse {path.name}: {exc}")
    if any(pose is None for pose in index.values()):
        warnings.append("Some repeated image filenames had conflicting camera positions; ambiguous name matches were ignored.")
    empty.update({"files_scanned": len(files), "pose_records": record_count,
                  "indexed_pose_records": len({id(pose) for pose in index.values() if pose is not None}),
                  "ambiguous_image_keys": sum(1 for pose in index.values() if pose is None),
                  "warnings": warnings[:50], "formats": sorted(formats),
                  "target_crs": destination_crs.to_string(), "skipped_symlinks": skipped_symlinks,
                  "complete_camera_records": len({Path(k).name for k in complete_sizes if Path(k).suffix and complete_sizes[k] != (0, 0)}),
                  "invalid_complete_camera_blocks": invalid_complete,
                  "complete_camera_dimensions": complete_sizes})
    return index, empty


def _exif_rational_float(value: Any) -> float | None:
    """Convert EXIF float, IFDRational, string, or (numerator, denominator) tuple safely."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f_val = float(value)
        return f_val if math.isfinite(f_val) else None
    if isinstance(value, (tuple, list)) and len(value) == 2:
        num = _exif_rational_float(value[0])
        den = _exif_rational_float(value[1])
        if num is None or den is None or abs(den) <= 1e-15:
            return None
        f_val = num / den
        return f_val if math.isfinite(f_val) else None
    try:
        f_val = float(value)
        return f_val if math.isfinite(f_val) else None
    except (TypeError, ValueError, ZeroDivisionError):
        return _number(value)


def _decode_exif_ref(value: Any) -> str:
    if isinstance(value, (bytes, bytearray)):
        return value.decode("latin-1", errors="ignore").strip("\x00 ").upper()
    return str(value or "").strip("\x00 ").upper()


def _parse_xmp_packet_fields(xml_text: str) -> dict[str, str]:
    flat: dict[str, str] = {}
    if not xml_text:
        return flat
    start_idx = xml_text.find("<x:xmpmeta")
    if start_idx >= 0:
        end_idx = xml_text.find("</x:xmpmeta>", start_idx)
        if end_idx > start_idx:
            xml_text = xml_text[start_idx:end_idx + len("</x:xmpmeta>")]
    try:
        from ..xml_metadata import parse_metadata_xml
        root = parse_metadata_xml(xml_text.strip())
    except ET.ParseError:
        return flat
    for element in root.iter():
        for key, val in element.attrib.items():
            flat[_norm(key.split("}")[-1].split(":")[-1])] = str(val)
        if element.text and element.text.strip():
            flat[_norm(element.tag.split("}")[-1].split(":")[-1])] = element.text.strip()
    return flat


def embedded_photo_pose(path: str | Path, target_crs: str) -> CameraPose | None:
    """Best-effort GPS + DJI/FLIR XMP gimbal pose lookup from embedded metadata or sibling .xmp."""
    image = Path(path)
    try:
        from PIL import Image
        from pyproj import CRS

        latitude: float | None = None
        longitude: float | None = None
        altitude: float | None = None
        yaw: float | None = None
        pitch: float | None = None
        roll: float | None = None
        off_nadir: float | None = None
        xmp_flat: dict[str, str] = {}

        for sidecar in (image.with_name(image.name + ".xmp"), image.with_suffix(".xmp")):
            if sidecar != image and not sidecar.is_symlink() and sidecar.is_file():
                try:
                    if sidecar.stat().st_size <= 4 * 1024 * 1024:
                        xmp_flat.update(_parse_xmp_packet_fields(_read_text(sidecar)))
                        break
                except OSError:
                    logging.getLogger(__name__).debug("Could not read optional XMP sidecar %s", sidecar, exc_info=True)

        with Image.open(image) as source:
            raw_xmp = source.info.get("XML:com.adobe.xmp") or source.info.get("xmp")
            if isinstance(raw_xmp, (bytes, bytearray)):
                raw_xmp = raw_xmp.decode("utf-8", errors="ignore")
            if isinstance(raw_xmp, str) and raw_xmp.strip():
                xmp_flat.update(_parse_xmp_packet_fields(raw_xmp))
            elif hasattr(source, "tag_v2") and 700 in source.tag_v2:
                t700 = source.tag_v2.get(700)
                if isinstance(t700, (bytes, bytearray)):
                    t700 = t700.decode("utf-8", errors="ignore")
                if isinstance(t700, str):
                    xmp_flat.update(_parse_xmp_packet_fields(t700))

            exif = source.getexif()
            gps = exif.get_ifd(34853) if hasattr(exif, "get_ifd") else exif.get(34853)
            if gps:
                lat_raw, lon_raw = gps.get(2), gps.get(4)
                lat_ref = _decode_exif_ref(gps.get(1))
                lon_ref = _decode_exif_ref(gps.get(3))
                alt_raw = gps.get(6)
                alt_ref = gps.get(5)

                def _dms_coord(val: Any) -> float | None:
                    if isinstance(val, (tuple, list)) and len(val) == 3:
                        p0 = _exif_rational_float(val[0])
                        p1 = _exif_rational_float(val[1])
                        p2 = _exif_rational_float(val[2])
                        if p0 is not None and p1 is not None and p2 is not None:
                            return abs(p0) + (p1 / 60.0) + (p2 / 3600.0)
                    return _exif_rational_float(val)

                lat_v, lon_v = _dms_coord(lat_raw), _dms_coord(lon_raw)
                if lat_v is not None and lon_v is not None:
                    if lat_ref.startswith("S"):
                        lat_v = -abs(lat_v)
                    if lon_ref.startswith("W"):
                        lon_v = -abs(lon_v)
                    latitude, longitude = lat_v, lon_v
                alt_v = _exif_rational_float(alt_raw)
                if alt_v is not None:
                    if alt_ref in (1, b"\x01", "1"):
                        alt_v = -abs(alt_v)
                    altitude = alt_v

        if not xmp_flat and image.suffix.casefold() in {".jpg", ".jpeg", ".rjpeg"}:
            try:
                with image.open("rb") as fh:
                    head_b = fh.read(262144)
                m_xmp = re.search(rb"<x:xmpmeta\b.*?</x:xmpmeta>", head_b, flags=re.S)
                if m_xmp:
                    xmp_flat.update(_parse_xmp_packet_fields(m_xmp.group(0).decode("utf-8", errors="ignore")))
            except OSError:
                logging.getLogger(__name__).debug("Raw XMP header probe skipped for %s", image, exc_info=True)

        if xmp_flat:
            x_lat = _parse_xmp_gps_coord(xmp_flat.get("gpslatitude") or xmp_flat.get("latitude"), xmp_flat.get("gpslatituderef"))
            x_lon = _parse_xmp_gps_coord(xmp_flat.get("gpslongitude") or xmp_flat.get("longitude"), xmp_flat.get("gpslongituderef"))
            if x_lat is not None and x_lon is not None and (latitude is None or longitude is None):
                latitude, longitude = x_lat, x_lon
            x_alt = _number(xmp_flat.get("relativealtitude") or xmp_flat.get("gpsaltitude") or xmp_flat.get("absolutealtitude"))
            if x_alt is not None and altitude is None:
                altitude = x_alt
            yaw = _number(xmp_flat.get("gimbalyawdegree") or xmp_flat.get("flightyawdegree"))
            pitch = _number(xmp_flat.get("gimbalpitchdegree") or xmp_flat.get("flightpitchdegree"))
            roll = _number(xmp_flat.get("gimbalrolldegree") or xmp_flat.get("flightrolldegree"))
            off_nadir = _number(xmp_flat.get("offnadirangle") or xmp_flat.get("offnadirangledegree"))

        if latitude is None or longitude is None:
            return None
        if not math.isfinite(latitude) or not math.isfinite(longitude) or not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
            return None
        if altitude is not None and not math.isfinite(altitude):
            altitude = None
        destination = CRS.from_user_input(target_crs)
        transformer = _cached_transformer("EPSG:4326", destination.to_string())
        x, y = transformer.transform(longitude, latitude, errcheck=True)
        return CameraPose(image.name, float(x), float(y), altitude, destination.to_string(), yaw, pitch, roll, None, off_nadir)
    except ImportError as exc:
        # A broken runtime must be distinguishable from an image with no GPS metadata.
        logging.getLogger(__name__).error("Embedded photo pose dependency unavailable; repair HelioRise runtime: %s", exc)
        return None
    except Exception:
        logging.getLogger(__name__).debug("Embedded photo pose lookup skipped for %s", image, exc_info=True)
        return None


def _detect_exterior_nodata_mask(rgb: np.ndarray) -> np.ndarray | None:
    """Detect zero-filled exterior orthomosaic nodata borders so SIFT ignores artificial cutline cliffs."""
    import cv2
    arr = np.asarray(rgb)
    if arr.ndim == 2:
        zero_mask = (arr == 0)
    else:
        zero_mask = np.all(arr[:, :, :3] == 0, axis=2)
    h, w = zero_mask.shape
    if h < 32 or w < 32:
        return None
    zero_frac = float(zero_mask.mean())
    if zero_frac < 0.03 or zero_frac > 0.92:
        return None
    border_zeros = (
        bool(zero_mask[0, :].any())
        or bool(zero_mask[-1, :].any())
        or bool(zero_mask[:, 0].any())
        or bool(zero_mask[:, -1].any())
    )
    if not border_zeros:
        return None
    num_labels, labels = cv2.connectedComponents(zero_mask.astype(np.uint8), connectivity=4)
    if num_labels <= 1:
        return None
    edge_labels = (
        set(np.unique(labels[0, :]).tolist())
        | set(np.unique(labels[-1, :]).tolist())
        | set(np.unique(labels[:, 0]).tolist())
        | set(np.unique(labels[:, -1]).tolist())
    ) - {0}
    if not edge_labels:
        return None
    exterior_nodata = np.isin(labels, list(edge_labels))
    if float(exterior_nodata.mean()) < 0.02 or float((~exterior_nodata).mean()) < 0.08:
        return None
    valid_u8 = (~exterior_nodata).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    eroded = cv2.erode(valid_u8, kernel, iterations=1)
    return eroded if int(np.count_nonzero(eroded)) >= 64 else valid_u8


def _rgb_to_gray(rgb: np.ndarray, *, valid_mask: np.ndarray | None = None) -> np.ndarray:
    import cv2
    image = np.asarray(rgb)
    if image.ndim == 2:
        gray = image.astype(np.uint8, copy=True)
    else:
        gray = cv2.cvtColor(image[:, :, :3], cv2.COLOR_RGB2GRAY)
    # HR-61-P1-NODATA-SIFT: Neutralize exterior 0-nodata regions with the valid interior median before CLAHE.
    if valid_mask is not None:
        valid_bool = valid_mask > 0
        if bool(valid_bool.any()) and not bool(valid_bool.all()):
            med = int(round(float(np.median(gray[valid_bool]))))
            gray = gray.copy()
            gray[~valid_bool] = med
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    return gray


def _extract_sift_features(rgb: np.ndarray, *, valid_mask: np.ndarray | None = None, nfeatures: int = 2500):
    """Extract reusable SIFT features while masking out artificial orthomosaic nodata cutline edges."""
    import cv2
    eff_mask = valid_mask if valid_mask is not None else _detect_exterior_nodata_mask(rgb)
    gray = _rgb_to_gray(rgb, valid_mask=eff_mask)
    detector = cv2.SIFT_create(nfeatures=max(800, int(nfeatures)), contrastThreshold=0.02, edgeThreshold=12)
    keypoints, descriptors = detector.detectAndCompute(gray, eff_mask)
    return gray, keypoints, descriptors


def _compute_structural_gradient_ncc(
    raw_rgb: np.ndarray,
    ortho_rgb: np.ndarray,
    homography: np.ndarray,
    raw_support_hull: np.ndarray,
) -> float | None:
    """Independently cross-check Sobel gradient structure inside the projected support hull.

    Round-trip reversibility (||H^-1(H(p)) - p||) only measures matrix conditioning; an invertible
    homography aliased onto a wrong repetitive PV row still has ~0 px return error. Normalized
    Sobel-gradient correlation verifies actual structural panel/row alignment across thermal & RGB views.
    """
    import cv2
    raw_arr = np.asarray(raw_rgb)
    ortho_arr = np.asarray(ortho_rgb)
    if raw_arr.size == 0 or ortho_arr.size == 0:
        return None
    oh, ow = ortho_arr.shape[:2]
    rh, rw = raw_arr.shape[:2]
    if oh < 24 or ow < 24 or rh < 24 or rw < 24:
        return None
    raw_gray = raw_arr.astype(np.float32) if raw_arr.ndim == 2 else cv2.cvtColor(raw_arr[:, :, :3], cv2.COLOR_RGB2GRAY).astype(np.float32)
    ortho_gray = ortho_arr.astype(np.float32) if ortho_arr.ndim == 2 else cv2.cvtColor(ortho_arr[:, :, :3], cv2.COLOR_RGB2GRAY).astype(np.float32)
    if float(np.std(raw_gray)) < 2.0 or float(np.std(ortho_gray)) < 2.0:
        return None
    proj_hull = cv2.perspectiveTransform(raw_support_hull.reshape(-1, 1, 2).astype(np.float32), homography).reshape(-1, 2)
    if not np.isfinite(proj_hull).all():
        return None
    hull_mask = np.zeros((oh, ow), dtype=np.uint8)
    cv2.fillConvexPoly(hull_mask, np.round(proj_hull).astype(np.int32), 255)
    if ortho_arr.ndim == 3:
        valid_ortho = (~np.all(ortho_arr[:, :, :3] == 0, axis=2)).astype(np.uint8) * 255
    else:
        valid_ortho = (ortho_arr != 0).astype(np.uint8) * 255
    if float(np.mean(valid_ortho > 0)) > 0.08:
        hull_mask = cv2.bitwise_and(hull_mask, valid_ortho)
    if int(np.count_nonzero(hull_mask)) < 128:
        return None
    warped_raw = cv2.warpPerspective(raw_gray, homography, (ow, oh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    w_blur = cv2.GaussianBlur(warped_raw, (5, 5), 1.2)
    o_blur = cv2.GaussianBlur(ortho_gray, (5, 5), 1.2)
    gx_w = cv2.Sobel(w_blur, cv2.CV_32F, 1, 0, ksize=3)
    gy_w = cv2.Sobel(w_blur, cv2.CV_32F, 0, 1, ksize=3)
    gx_o = cv2.Sobel(o_blur, cv2.CV_32F, 1, 0, ksize=3)
    gy_o = cv2.Sobel(o_blur, cv2.CV_32F, 0, 1, ksize=3)
    mag_w = cv2.magnitude(gx_w, gy_w)[hull_mask > 0]
    mag_o = cv2.magnitude(gx_o, gy_o)[hull_mask > 0]
    std_w = float(np.std(mag_w))
    std_o = float(np.std(mag_o))
    if std_w < 1.0 or std_o < 1.0:
        return None
    zw = (mag_w - float(np.mean(mag_w))) / std_w
    zo = (mag_o - float(np.mean(mag_o))) / std_o
    ncc = float(np.mean(zw * zo))
    return ncc if math.isfinite(ncc) else None


def _estimate_homography_from_pairs(
    raw_rgb: np.ndarray,
    raw_points: np.ndarray,
    ortho_points: np.ndarray,
    *,
    ortho_rgb: np.ndarray | None = None,
) -> tuple[np.ndarray | None, dict[str, Any]]:
    """Estimate and strictly validate a raw-preview to orthomosaic-preview homography."""
    import cv2

    raw_points = np.asarray(raw_points, dtype=np.float32).reshape(-1, 2)
    ortho_points = np.asarray(ortho_points, dtype=np.float32).reshape(-1, 2)
    count = min(len(raw_points), len(ortho_points))
    raw_points, ortho_points = raw_points[:count], ortho_points[:count]
    if count < 16:
        return None, {"reason": "Too few unambiguous feature matches.", "matches": count, "inliers": 0}

    homography, mask = cv2.findHomography(
        raw_points, ortho_points, cv2.RANSAC, 3.5, maxIters=5000, confidence=0.999
    )
    if homography is None or mask is None or not np.isfinite(homography).all():
        return None, {"reason": "RANSAC could not estimate a stable transform.", "matches": count, "inliers": 0}

    inlier_mask = mask.ravel().astype(bool)
    inliers = int(inlier_mask.sum())
    ratio = inliers / max(1, count)
    projected = cv2.perspectiveTransform(raw_points.reshape(-1, 1, 2), homography).reshape(-1, 2)
    errors = np.linalg.norm(projected - ortho_points, axis=1)[inlier_mask]
    median_error = float(np.median(errors)) if errors.size else float("inf")
    height, width = np.asarray(raw_rgb).shape[:2]
    hull = cv2.convexHull(raw_points[inlier_mask].astype(np.float32)) if inliers else None
    coverage = float(cv2.contourArea(hull) / max(1.0, width * height)) if hull is not None else 0.0
    inlier_points = raw_points[inlier_mask]
    spread_x = float(np.ptp(inlier_points[:, 0]) / max(1, width)) if inliers else 0.0
    spread_y = float(np.ptp(inlier_points[:, 1]) / max(1, height)) if inliers else 0.0

    metrics = {
        "matches": count, "inliers": inliers, "inlier_ratio": ratio,
        "median_reprojection_error": median_error, "raw_feature_coverage": coverage,
        "raw_feature_spread_x": spread_x, "raw_feature_spread_y": spread_y,
    }
    failed_checks: list[str] = []
    if inliers < 14:
        failed_checks.append(f"inliers={inliers}<14")
    if ratio < 0.40:
        failed_checks.append(f"inlier_ratio={ratio:.3f}<0.40")
    if median_error > 2.8:
        failed_checks.append(f"median_reproj_px={median_error:.2f}>2.80")
    if coverage < 0.012:
        failed_checks.append(f"hull_coverage={coverage:.4f}<0.012")
    if spread_x < 0.12:
        failed_checks.append(f"spread_x={spread_x:.3f}<0.12")
    if spread_y < 0.12:
        failed_checks.append(f"spread_y={spread_y:.3f}<0.12")
    det_h = float(np.linalg.det(homography))
    if not math.isfinite(det_h) or det_h <= 1e-12:
        failed_checks.append(f"orientation_flip_or_singular_det={det_h:.3e}")
    else:
        frame_corners = np.float32([[[0, 0]], [[max(1, width - 1), 0]], [[max(1, width - 1), max(1, height - 1)]], [[0, max(1, height - 1)]]])
        proj_corners = cv2.perspectiveTransform(frame_corners, homography).reshape(4, 2)
        if not np.isfinite(proj_corners).all() or not cv2.isContourConvex(proj_corners.astype(np.float32)):
            failed_checks.append("non_convex_projected_quad")
        else:
            top_len = float(np.linalg.norm(proj_corners[1] - proj_corners[0]))
            right_len = float(np.linalg.norm(proj_corners[2] - proj_corners[1]))
            bot_len = float(np.linalg.norm(proj_corners[2] - proj_corners[3]))
            left_len = float(np.linalg.norm(proj_corners[3] - proj_corners[0]))
            min_edge = min(top_len, right_len, bot_len, left_len)
            opp_w_ratio = max(top_len, bot_len) / max(1e-6, min(top_len, bot_len))
            opp_h_ratio = max(left_len, right_len) / max(1e-6, min(left_len, right_len))
            raw_aspect = float(max(1, width)) / float(max(1, height))
            proj_aspect = (0.5 * (top_len + bot_len)) / max(1e-6, 0.5 * (left_len + right_len))
            anisotropy = max(proj_aspect / max(1e-6, raw_aspect), raw_aspect / max(1e-6, proj_aspect))
            if min_edge < 16.0 or opp_w_ratio > 3.2 or opp_h_ratio > 3.2 or anisotropy > 3.5:
                failed_checks.append(f"quad_scale_or_anisotropy(opp=({opp_w_ratio:.2f},{opp_h_ratio:.2f}),aniso={anisotropy:.2f})")
    if inliers >= 3:
        norm_pts = np.column_stack([
            inlier_points[:, 0] / max(1.0, float(width)),
            inlier_points[:, 1] / max(1.0, float(height)),
        ])
        centered = norm_pts - norm_pts.mean(axis=0, keepdims=True)
        eigvals = np.linalg.eigvalsh((centered.T @ centered) / max(1, len(centered)))
        minor_std = float(math.sqrt(max(0.0, float(eigvals[0]))))
        metrics["raw_inlier_minor_std"] = minor_std
        if minor_std < 0.015:
            failed_checks.append(f"collinear_inliers(minor_std={minor_std:.4f}<0.015)")
        ortho_inliers = ortho_points[inlier_mask]
        if ortho_rgb is not None and np.asarray(ortho_rgb).ndim >= 2:
            oh_ref, ow_ref = np.asarray(ortho_rgb).shape[:2]
        else:
            ow_ref = max(float(width), float(ortho_inliers[:, 0].max()) + 1.0)
            oh_ref = max(float(height), float(ortho_inliers[:, 1].max()) + 1.0)
        norm_ortho = np.column_stack([
            ortho_inliers[:, 0] / max(1.0, float(ow_ref)),
            ortho_inliers[:, 1] / max(1.0, float(oh_ref)),
        ])
        centered_ortho = norm_ortho - norm_ortho.mean(axis=0, keepdims=True)
        eigvals_ortho = np.linalg.eigvalsh((centered_ortho.T @ centered_ortho) / max(1, len(centered_ortho)))
        ortho_minor_std = float(math.sqrt(max(0.0, float(eigvals_ortho[0]))))
        metrics["ortho_inlier_minor_std"] = ortho_minor_std
        if ortho_minor_std < 0.012:
            failed_checks.append(f"collinear_ortho_inliers(minor_std={ortho_minor_std:.4f}<0.012)")
    # HR-61-P1-STRUCTURAL-ANCHOR: Record round-trip reversibility explicitly (matrix conditioning) and
    # reject invertible wrong-row aliased homographies whose Sobel gradient NCC falls below 0.18.
    reversibility_max_px: float | None = None
    if det_h > 1e-12 and inliers >= 3:
        try:
            h_inv = np.linalg.inv(homography)
            fwd_inliers = cv2.perspectiveTransform(inlier_points.reshape(-1, 1, 2), homography)
            rt_inliers = cv2.perspectiveTransform(fwd_inliers, h_inv).reshape(-1, 2)
            rt_errs = np.linalg.norm(rt_inliers - inlier_points, axis=1)
            reversibility_max_px = float(np.max(rt_errs)) if rt_errs.size else None
            if reversibility_max_px is not None and (not math.isfinite(reversibility_max_px) or reversibility_max_px > 1.5):
                failed_checks.append(f"ill_conditioned_reversibility_px={reversibility_max_px:.3f}>1.50")
        except np.linalg.LinAlgError:
            failed_checks.append("non_invertible_homography")
    metrics["reversibility_max_error_px"] = reversibility_max_px

    support_hull = cv2.convexHull(inlier_points.astype(np.float32)).reshape(-1, 2) if inliers >= 3 else np.empty((0, 2), dtype=np.float32)
    if not failed_checks and ortho_rgb is not None and len(support_hull) >= 3:
        grad_ncc = _compute_structural_gradient_ncc(raw_rgb, ortho_rgb, homography, support_hull)
        metrics["structural_gradient_ncc"] = round(grad_ncc, 4) if grad_ncc is not None else None
        if grad_ncc is not None and grad_ncc < 0.18:
            # HR-79-OPT2-NCC-WARN: Mirror v2.9.59 acceptance on cross-palette thermal flights by warning
            # on low Sobel NCC instead of hard-rejecting; enable strict rejection via SOLARPV_STRICT_GRADIENT_NCC=1.
            strict_ncc = str(os.environ.get("SOLARPV_STRICT_GRADIENT_NCC", "")).strip().lower() in {"1", "true", "yes", "on"}
            ncc_note = f"structural_gradient_ncc={grad_ncc:.3f}<0.180"
            metrics["structural_gradient_ncc_warning"] = ncc_note
            if strict_ncc:
                failed_checks.append(ncc_note)
            else:
                logging.getLogger(__name__).warning(
                    "Low structural gradient NCC (%s) accepted in v2.9.59-parity mode; set SOLARPV_STRICT_GRADIENT_NCC=1 to hard-reject.",
                    ncc_note,
                )

    if failed_checks:
        return None, {
            **metrics,
            "failed_checks": failed_checks,
            "reason": "Feature matches did not pass geometric quality checks (" + ", ".join(failed_checks) + ").",
        }

    return homography, {**metrics, "reason": None, "raw_inlier_hull": support_hull.astype(float).tolist()}


def _sift_correspondences(raw_rgb: np.ndarray, ortho_rgb: np.ndarray,
                          *, ortho_features=None) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Return reciprocal Lowe-ratio SIFT correspondences."""
    import cv2

    _raw_gray, key_raw, desc_raw = _extract_sift_features(raw_rgb)
    if ortho_features is None:
        _ortho_gray, key_ortho, desc_ortho = _extract_sift_features(ortho_rgb)
    else:
        _ortho_gray, key_ortho, desc_ortho = ortho_features
    if desc_raw is None or desc_ortho is None or len(key_raw) < 20 or len(key_ortho) < 20:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), {
            "reason": "Too few stable SIFT features for registration.", "matches": 0, "inliers": 0,
        }

    matcher = cv2.FlannBasedMatcher(dict(algorithm=1, trees=4), dict(checks=40))
    pairs = matcher.knnMatch(desc_raw, desc_ortho, k=2)
    reverse_pairs = matcher.knnMatch(desc_ortho, desc_raw, k=2)
    reverse_good: set[tuple[int, int]] = set()
    for pair in reverse_pairs:
        if len(pair) >= 2 and pair[0].distance < 0.72 * pair[1].distance:
            reverse_good.add((pair[0].queryIdx, pair[0].trainIdx))
    good, used_train = [], set()
    for pair in pairs:
        if len(pair) < 2:
            continue
        first, second = pair
        if (first.distance < 0.72 * second.distance and first.trainIdx not in used_train
                and (first.trainIdx, first.queryIdx) in reverse_good):
            good.append(first)
            used_train.add(first.trainIdx)
    if len(good) < 16:
        rev_78: set[tuple[int, int]] = {
            (pair[0].queryIdx, pair[0].trainIdx)
            for pair in reverse_pairs
            if len(pair) >= 2 and pair[0].distance < 0.78 * pair[1].distance
        }
        good_78, used_78 = [], set()
        for pair in pairs:
            if len(pair) >= 2:
                f_m, s_m = pair
                if f_m.distance < 0.78 * s_m.distance and f_m.trainIdx not in used_78 and (f_m.trainIdx, f_m.queryIdx) in rev_78:
                    good_78.append(f_m)
                    used_78.add(f_m.trainIdx)
        if len(good_78) > len(good):
            good = good_78
    raw_points = np.float32([key_raw[m.queryIdx].pt for m in good]).reshape(-1, 2)
    ortho_points = np.float32([key_ortho[m.trainIdx].pt for m in good]).reshape(-1, 2)
    return raw_points, ortho_points, {"matches": len(good), "reason": None if len(good) >= 16 else "Too few reciprocal SIFT matches."}


_LIGHTGLUE_CACHE: dict[str, tuple[Any, Any]] = {}
_LIGHTGLUE_LOCK = threading.Lock()


def clear_lightglue_cache() -> None:
    """Release optional matcher models between registration jobs to free GPU VRAM."""
    global _LIGHTGLUE_LOCK
    if not _LIGHTGLUE_CACHE:
        return
    try:
        import torch
        lock = _LIGHTGLUE_LOCK
        if lock is None:
            _LIGHTGLUE_CACHE.clear()
            return
        with lock:
            for extractor, matcher in _LIGHTGLUE_CACHE.values():
                for model in (extractor, matcher):
                    try:
                        model.to("cpu")
                    except Exception:
                        logging.warning("Could not move a cached LightGlue model to CPU before eviction.", exc_info=True)
            _LIGHTGLUE_CACHE.clear()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        # Cleanup must not mask the registration result or its original exception.
        logging.warning("LightGlue cache cleanup was incomplete; dropping application references.", exc_info=True)
        _LIGHTGLUE_CACHE.clear()


def _lightglue_is_available() -> bool:
    """Fast non-allocating check whether torch + lightglue ALIKED are importable."""
    try:
        import torch  # noqa: F401
        from lightglue import ALIKED, LightGlue  # noqa: F401
        return True
    except Exception:
        return False


def _resize_rgb_for_lg_cpu(rgb: np.ndarray, max_side: int = 1280) -> tuple[np.ndarray, float, float]:
    """CPU-side resize/contiguous prep run in parallel OUTSIDE _LIGHTGLUE_LOCK."""
    import cv2

    image = np.asarray(rgb)
    if image.ndim == 2:
        image = np.repeat(image[:, :, None], 3, axis=2)
    image = np.ascontiguousarray(image[:, :, :3])
    orig_h, orig_w = image.shape[:2]
    scale = min(1.0, float(max_side) / float(max(1, orig_w, orig_h)))
    if scale < 1.0:
        new_w = max(16, int(round(orig_w * scale)))
        new_h = max(16, int(round(orig_h * scale)))
        image = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)
        return image, float(orig_w) / float(new_w), float(orig_h) / float(new_h)
    return image, 1.0, 1.0


def _lightglue_correspondences(
    raw_rgb: np.ndarray,
    ortho_rgb: np.ndarray,
    *,
    ortho_lg_cache: dict[str, Any] | None = None,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Optional learned ALIKED + LightGlue matching with parallel CPU prep and reusable ortho features."""
    global _LIGHTGLUE_LOCK
    try:
        import torch
        from lightglue import ALIKED, LightGlue
    except Exception as exc:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), {
            "reason": f"LightGlue/ALIKED is not installed or could not load: {type(exc).__name__}: {exc}",
            "matches": 0,
        }

    device = "cuda" if torch.cuda.is_available() else "cpu"
    try:
        # HR-94: Perform CPU image resize & tensor conversion OUTSIDE the GPU mutex so worker threads overlap!
        img0_np, sx0, sy0 = _resize_rgb_for_lg_cpu(raw_rgb, max_side=1280)
        t0_cpu = torch.from_numpy(img0_np).permute(2, 0, 1).float().div_(255.0).unsqueeze(0)
        cached_entry = ortho_lg_cache.get("entry") if isinstance(ortho_lg_cache, dict) else None
        need_ortho_prep = not (
            isinstance(cached_entry, tuple)
            and len(cached_entry) == 4
            and cached_entry[0] == device
            and cached_entry[1] is not None
        )
        t1_cpu = None
        sx1 = sy1 = 1.0
        if need_ortho_prep:
            img1_np, sx1, sy1 = _resize_rgb_for_lg_cpu(ortho_rgb, max_side=1280)
            t1_cpu = torch.from_numpy(img1_np).permute(2, 0, 1).float().div_(255.0).unsqueeze(0)

        with _LIGHTGLUE_LOCK:
            if device not in _LIGHTGLUE_CACHE:
                extractor = ALIKED(max_num_keypoints=2048).eval().to(device)
                matcher = LightGlue(features="aliked").eval().to(device)
                _LIGHTGLUE_CACHE[device] = (extractor, matcher)
            extractor, matcher = _LIGHTGLUE_CACHE[device]
            with torch.inference_mode():
                features0 = extractor.extract(t0_cpu.to(device, non_blocking=True))
                locked_entry = ortho_lg_cache.get("entry") if isinstance(ortho_lg_cache, dict) else None
                if (
                    isinstance(locked_entry, tuple)
                    and len(locked_entry) == 4
                    and locked_entry[0] == device
                    and locked_entry[1] is not None
                ):
                    _, features1, sx1, sy1 = locked_entry
                else:
                    if t1_cpu is None:
                        img1_np, sx1, sy1 = _resize_rgb_for_lg_cpu(ortho_rgb, max_side=1280)
                        t1_cpu = torch.from_numpy(img1_np).permute(2, 0, 1).float().div_(255.0).unsqueeze(0)
                    features1 = extractor.extract(t1_cpu.to(device, non_blocking=True))
                    if isinstance(ortho_lg_cache, dict):
                        ortho_lg_cache["sx"] = sx1
                        ortho_lg_cache["sy"] = sy1
                        ortho_lg_cache["device"] = device
                        ortho_lg_cache["features"] = features1
                        ortho_lg_cache["entry"] = (device, features1, sx1, sy1)
                matched = matcher({"image0": features0, "image1": features1})
            key0_t = features0["keypoints"][0].detach().cpu()
            key1_t = features1["keypoints"][0].detach().cpu()
            raw_m = matched.get("matches")
            matches_t = raw_m.detach().cpu() if raw_m is not None else None

        # Post-processing runs OUTSIDE _LIGHTGLUE_LOCK in parallel across worker threads!
        if matches_t is None:
            raise RuntimeError("LightGlue returned no pairwise match array")
        key0 = key0_t.numpy().astype(np.float32, copy=True)
        key1 = key1_t.numpy().astype(np.float32, copy=True)
        if sx0 != 1.0 or sy0 != 1.0:
            key0[:, 0] *= sx0
            key0[:, 1] *= sy0
        if sx1 != 1.0 or sy1 != 1.0:
            key1[:, 0] *= sx1
            key1[:, 1] *= sy1
        matches = matches_t[0].numpy() if getattr(matches_t, "ndim", 0) == 3 else matches_t.numpy()
        matches = np.asarray(matches, dtype=np.int64).reshape(-1, 2)
        if not len(matches):
            raise RuntimeError("LightGlue found no corresponding keypoints")
        return key0[matches[:, 0]].astype(np.float32), key1[matches[:, 1]].astype(np.float32), {
            "matches": int(len(matches)), "reason": None,
            "device": device, "extractor": "ALIKED", "matcher": "LightGlue",
        }
    except Exception as exc:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), {
            "reason": f"LightGlue/ALIKED matching failed safely: {type(exc).__name__}: {exc}",
            "matches": 0, "device": device,
        }


def _pycolmap_filter_correspondences(raw_rgb: np.ndarray, ortho_rgb: np.ndarray,
                                     raw_points: np.ndarray | None = None,
                                     ortho_points: np.ndarray | None = None,
                                     support_images: list[np.ndarray] | None = None
                                     ) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Use COLMAP's own extractor, exhaustive matcher and mapper on the image pair.

    COLMAP's verified two-view matches are read back from its SQLite database and
    used to estimate the direct 2-D homography. Incremental mapping is also run so
    COLMAP can triangulate the pair's sparse tie points. The resulting 3-D model is
    relative-only and is deliberately never used as a geographic transform.
    """
    try:
        import pycolmap
    except Exception as exc:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), {
            "reason": f"PyCOLMAP is not installed or could not load: {type(exc).__name__}: {exc}",
            "matches": int(len(raw_points)) if raw_points is not None else 0,
        }

    import sqlite3
    import tempfile
    from pathlib import Path
    import cv2

    try:
        with tempfile.TemporaryDirectory(prefix="solarpv_pycolmap_") as temp_name:
            workspace = Path(temp_name)
            image_dir = workspace / "images"
            sparse_dir = workspace / "sparse"
            image_dir.mkdir()
            sparse_dir.mkdir()
            raw_path, ortho_path = image_dir / "raw_frame.png", image_dir / "orthomosaic_window.png"
            if not cv2.imwrite(str(raw_path), cv2.cvtColor(np.asarray(raw_rgb)[:, :, :3], cv2.COLOR_RGB2BGR)):
                raise RuntimeError("Could not write the raw preview for PyCOLMAP")
            if not cv2.imwrite(str(ortho_path), cv2.cvtColor(np.asarray(ortho_rgb)[:, :, :3], cv2.COLOR_RGB2BGR)):
                raise RuntimeError("Could not write the orthomosaic preview for PyCOLMAP")
            # HR-92-PYCOLMAP-PER-IMAGE-AND-SPEED:
            # Only decode/write support frames when diagnostic SfM triangulation is explicitly enabled;
            # two-view tie-point extraction only reads raw_frame.png <-> orthomosaic_window.png!
            sfm_diag_enabled = os.environ.get("THERMOAI_ENABLE_COLMAP_SFM_DIAGNOSTICS", "").strip().casefold() in {"1", "true", "yes"}
            support_count = 0
            if sfm_diag_enabled:
                for support_index, support_rgb in enumerate(support_images or []):
                    if support_index >= 6:
                        break
                    support_path = image_dir / f"support_{support_index + 1:02d}.png"
                    support_array = np.asarray(support_rgb)
                    if support_array.ndim != 3 or support_array.shape[2] < 3:
                        continue
                    if cv2.imwrite(str(support_path), cv2.cvtColor(support_array[:, :, :3], cv2.COLOR_RGB2BGR)):
                        support_count += 1

            database_path = workspace / "database.db"
            # CRITICAL FIX: raw_frame.png (e.g. 640x512) and orthomosaic_window.png (e.g. 1800x1800)
            # have different dimensions. CameraMode.SINGLE caused CAMERA_SINGLE_DIM_ERROR on every
            # raw frame! Always use CameraMode.PER_IMAGE (or AUTO fallback).
            cm_enum = getattr(pycolmap, "CameraMode", object)
            camera_mode = getattr(cm_enum, "PER_IMAGE", None)
            if camera_mode is None:
                camera_mode = getattr(cm_enum, "AUTO", None)

            colmap_threads = max(1, min(4, (os.cpu_count() or 4) // 2))
            extract_kwargs: dict[str, Any] = {}
            if camera_mode is not None:
                extract_kwargs["camera_mode"] = camera_mode
            for opt_cls_name in ("FeatureExtractionOptions", "SiftExtractionOptions"):
                opt_cls = getattr(pycolmap, opt_cls_name, None)
                if opt_cls is not None:
                    try:
                        ext_opts = opt_cls()
                        if hasattr(ext_opts, "num_threads"):
                            ext_opts.num_threads = colmap_threads
                        if hasattr(ext_opts, "max_image_size"):
                            ext_opts.max_image_size = 1280
                        if hasattr(ext_opts, "use_gpu"):
                            ext_opts.use_gpu = False
                        sift_sub = getattr(ext_opts, "sift", ext_opts)
                        if hasattr(sift_sub, "max_num_features"):
                            sift_sub.max_num_features = 4096
                        kw_key = "extraction_options" if opt_cls_name == "FeatureExtractionOptions" else "sift_options"
                        extract_kwargs[kw_key] = ext_opts
                        break
                    except Exception:
                        logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/plugins/raw_frame_registration.py:1196", exc_info=True)
                        continue
            try:
                pycolmap.extract_features(str(database_path), str(image_dir), **extract_kwargs)
            except TypeError:
                if camera_mode is not None:
                    try:
                        pycolmap.extract_features(str(database_path), str(image_dir), camera_mode=camera_mode)
                    except TypeError:
                        pycolmap.extract_features(str(database_path), str(image_dir))
                else:
                    pycolmap.extract_features(str(database_path), str(image_dir))

            match_kwargs: dict[str, Any] = {}
            for m_cls_name in ("FeatureMatchingOptions", "SiftMatchingOptions"):
                m_cls = getattr(pycolmap, m_cls_name, None)
                if m_cls is not None:
                    try:
                        m_opts = m_cls()
                        if hasattr(m_opts, "num_threads"):
                            m_opts.num_threads = colmap_threads
                        if hasattr(m_opts, "use_gpu"):
                            m_opts.use_gpu = False
                        kw_key = "matching_options" if m_cls_name == "FeatureMatchingOptions" else "sift_options"
                        match_kwargs[kw_key] = m_opts
                        break
                    except Exception:
                        logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/plugins/raw_frame_registration.py:1222", exc_info=True)
                        continue
            try:
                pycolmap.match_exhaustive(str(database_path), **match_kwargs)
            except TypeError:
                pycolmap.match_exhaustive(str(database_path))

            with closing(sqlite3.connect(str(database_path), timeout=30.0)) as connection:
                images = dict(connection.execute("SELECT name, image_id FROM images").fetchall())
                if "raw_frame.png" not in images or "orthomosaic_window.png" not in images:
                    raise RuntimeError("PyCOLMAP database is missing one of the two input images")
                raw_id = int(images["raw_frame.png"])
                ortho_id = int(images["orthomosaic_window.png"])
                low_id, high_id = sorted((raw_id, ortho_id))
                pair_id = low_id * 2147483647 + high_id
                keypoint_rows = connection.execute(
                    "SELECT image_id, rows, cols, data FROM keypoints WHERE image_id IN (?, ?)",
                    (raw_id, ortho_id),
                ).fetchall()
                keypoints: dict[int, np.ndarray] = {}
                for image_id, rows, cols, blob in keypoint_rows:
                    keypoints[int(image_id)] = np.frombuffer(blob, dtype=np.float32).reshape(int(rows), int(cols))[:, :2]
                match_row = connection.execute(
                    "SELECT rows, cols, data FROM two_view_geometries WHERE pair_id = ?", (pair_id,)
                ).fetchone()
                table_used = "two_view_geometries"
                if match_row is None:
                    # Some builds expose raw matches before the geometry-verification
                    # table is populated. They still pass the independent RANSAC gate.
                    match_row = connection.execute(
                        "SELECT rows, cols, data FROM matches WHERE pair_id = ?", (pair_id,)
                    ).fetchone()
                    table_used = "matches"
                if match_row is None:
                    raise RuntimeError("PyCOLMAP found no pair matches between the raw frame and orthomosaic window")
                rows, cols, blob = match_row
                pairs = np.frombuffer(blob, dtype=np.uint32).reshape(int(rows), int(cols))[:, :2]
                raw_indices = pairs[:, 0] if raw_id == low_id else pairs[:, 1]
                ortho_indices = pairs[:, 1] if raw_id == low_id else pairs[:, 0]
                if raw_id not in keypoints or ortho_id not in keypoints:
                    raise RuntimeError("PyCOLMAP keypoint records are incomplete")
                raw_kp, ortho_kp = keypoints[raw_id], keypoints[ortho_id]
                valid = ((raw_indices < len(raw_kp)) & (ortho_indices < len(ortho_kp)))
                raw_ties = raw_kp[raw_indices[valid]].astype(np.float32)
                ortho_ties = ortho_kp[ortho_indices[valid]].astype(np.float32)

            # Two-view reconstruction is attempted for COLMAP triangulation and
            # diagnostic strength only. Some image pairs are planar/weakly parallaxed;
            # failure here does not authorize or block the separately validated 2-D H.
            triangulated_points = 0
            reconstruction_error = "Skipped: diagnostic SfM is disabled (set THERMOAI_ENABLE_COLMAP_SFM_DIAGNOSTICS=1 to enable)."
            if os.environ.get("THERMOAI_ENABLE_COLMAP_SFM_DIAGNOSTICS", "").strip().casefold() in {"1", "true", "yes"}:
                reconstruction_error = None
                try:
                    models = pycolmap.incremental_mapping(str(database_path), str(image_dir), str(sparse_dir))
                    model_values = list(models.values()) if isinstance(models, dict) else list(models or [])
                    if model_values:
                        model = max(model_values, key=lambda item: (
                            item.num_reg_images() if callable(getattr(item, "num_reg_images", None)) else 0,
                            item.num_points3D() if callable(getattr(item, "num_points3D", None)) else 0,
                        ))
                        count = getattr(model, "num_points3D", None)
                        triangulated_points = int(count() if callable(count) else count or 0)
                except Exception as exc:
                    reconstruction_error = f"{type(exc).__name__}: {exc}"

            return raw_ties, ortho_ties, {
                "reason": None if len(raw_ties) >= 16 else "PyCOLMAP produced fewer than 16 verified tie points",
                "matches": int(len(pairs)), "inliers": int(len(raw_ties)),
                "matcher": "PyCOLMAP exhaustive", "geometry_table": table_used,
                "triangulated_points": triangulated_points,
                "reconstruction_image_count": int(len(images)),
                "support_image_count": support_count,
                "relative_reconstruction": True,
                "reconstruction_error": reconstruction_error,
            }
    except Exception as exc:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), {
            "reason": f"PyCOLMAP localization failed safely: {type(exc).__name__}: {exc}",
            "matches": int(len(raw_points)) if raw_points is not None else 0,
        }


def _rotate_rgb_cardinal(rgb: np.ndarray, deg_cw: int) -> np.ndarray:
    """Rotate HxWxC image clockwise by 0, 90, 180, or 270 degrees without interpolation blur."""
    d = int(deg_cw) % 360
    if d == 90:
        return np.ascontiguousarray(np.rot90(rgb, k=3))
    if d == 180:
        return np.ascontiguousarray(np.rot90(rgb, k=2))
    if d == 270:
        return np.ascontiguousarray(np.rot90(rgb, k=1))
    return rgb


def _unrotate_cardinal_points(points: np.ndarray, orig_w: int, orig_h: int, deg_cw: int) -> np.ndarray:
    """Map keypoints from a clockwise-rotated image back to exact unrotated pixel coordinates."""
    pts = np.asarray(points, dtype=np.float32).reshape(-1, 2)
    if not len(pts):
        return pts
    d = int(deg_cw) % 360
    if d == 0:
        return pts
    rx, ry = pts[:, 0], pts[:, 1]
    if d == 90:
        return np.column_stack([ry, (float(orig_h - 1) - rx)]).astype(np.float32)
    if d == 180:
        return np.column_stack([(float(orig_w - 1) - rx), (float(orig_h - 1) - ry)]).astype(np.float32)
    if d == 270:
        return np.column_stack([(float(orig_w - 1) - ry), rx]).astype(np.float32)
    return pts


def _ordered_cardinal_rotations(yaw_hint_deg: float | None) -> tuple[int, ...]:
    """Order non-zero cardinal fallback rotations (180, 90, 270) using camera yaw when available."""
    if yaw_hint_deg is not None and math.isfinite(float(yaw_hint_deg)):
        snapped = int(round((float(yaw_hint_deg) % 360.0) / 90.0) * 90) % 360
        align_cw = (-snapped) % 360
        ordered = [r for r in (align_cw, 180, 90, 270) if r in (90, 180, 270)]
        return tuple(dict.fromkeys(ordered))
    return (180, 90, 270)


def _estimate_with_optional_ortho(
    estimator_fn: Callable[..., tuple[np.ndarray | None, dict[str, Any]]],
    raw_rgb: np.ndarray,
    raw_pts: np.ndarray,
    ortho_pts: np.ndarray,
    ortho_rgb: np.ndarray,
) -> tuple[np.ndarray | None, dict[str, Any]]:
    """Invoke `_estimate_homography_from_pairs` while staying compatible with custom monkeypatched 3-arg estimators."""
    try:
        return estimator_fn(raw_rgb, raw_pts, ortho_pts, ortho_rgb=ortho_rgb)
    except TypeError:
        return estimator_fn(raw_rgb, raw_pts, ortho_pts)


def _call_lightglue(raw_rgb: np.ndarray, ortho_rgb: np.ndarray, ortho_lg_cache: dict[str, Any] | None):
    """Invoke _lightglue_correspondences with reusable cache, falling back cleanly for 2-arg test stubs."""
    try:
        return _lightglue_correspondences(raw_rgb, ortho_rgb, ortho_lg_cache=ortho_lg_cache)
    except TypeError:
        return _lightglue_correspondences(raw_rgb, ortho_rgb)


def _match_homography(
    raw_rgb: np.ndarray,
    ortho_rgb: np.ndarray,
    *,
    ortho_features=None,
    ortho_lg_cache: dict[str, Any] | None = None,
    support_image_paths: Iterable[str | Path] | None = None,
    current_raw_path: str | Path | None = None,
    yaw_hint_deg: float | None = None,
    allow_pycolmap: bool = True,
    allow_cardinal_rotations: bool = True,
) -> tuple[np.ndarray | None, dict[str, Any]]:
    """SIFT first, then optional LightGlue/ALIKED, CardinalRot, and PyCOLMAP geometry verification."""
    attempts: list[str] = []
    orig_h, orig_w = np.asarray(raw_rgb).shape[:2]
    # HR-93-OPT2-FAST-REGISTRATION: Extract SIFT on ortho_rgb ONCE per crop/match instead of 4-5x across rotations!
    if ortho_features is None:
        try:
            ortho_features = _extract_sift_features(ortho_rgb)
        except Exception:
            ortho_features = None
    shared_lg_cache: dict[str, Any] = ortho_lg_cache if ortho_lg_cache is not None else {}

    # HR-61-P1-YAW-FIRST: Try explicit yaw-signaled 90°/180°/270° flight orientation before 0° on return passes.
    primary_yaw_rot = 0
    if allow_cardinal_rotations and yaw_hint_deg is not None and math.isfinite(float(yaw_hint_deg)):
        snapped = int(round((float(yaw_hint_deg) % 360.0) / 90.0) * 90) % 360
        primary_yaw_rot = (-snapped) % 360

    if primary_yaw_rot in (90, 180, 270):
        rot_raw_pri = _rotate_rgb_cardinal(raw_rgb, primary_yaw_rot)
        r_pts_p, o_pts_p, _ = _sift_correspondences(rot_raw_pri, ortho_rgb, ortho_features=ortho_features)
        if len(r_pts_p) >= 16:
            unrot_p = _unrotate_cardinal_points(r_pts_p, orig_w, orig_h, primary_yaw_rot)
            homography, metrics = _estimate_with_optional_ortho(
                _estimate_homography_from_pairs, raw_rgb, unrot_p, o_pts_p, ortho_rgb
            )
            if homography is not None:
                return homography, {
                    **metrics,
                    "feature_engine": f"SIFT (rot{primary_yaw_rot})",
                    "cardinal_rotation_deg": primary_yaw_rot,
                    "fallback_chain": [f"SIFT-rot{primary_yaw_rot}"],
                }
        lg_r_p, lg_o_p, lg_meta_p = _call_lightglue(rot_raw_pri, ortho_rgb, shared_lg_cache)
        if len(lg_r_p) >= 16:
            unrot_lg_p = _unrotate_cardinal_points(lg_r_p, orig_w, orig_h, primary_yaw_rot)
            homography, metrics = _estimate_with_optional_ortho(
                _estimate_homography_from_pairs, raw_rgb, unrot_lg_p, lg_o_p, ortho_rgb
            )
            if homography is not None:
                return homography, {
                    **metrics,
                    "feature_engine": f"LightGlue/ALIKED (rot{primary_yaw_rot})",
                    "cardinal_rotation_deg": primary_yaw_rot,
                    "fallback_chain": [f"SIFT-rot{primary_yaw_rot}", f"LightGlue-rot{primary_yaw_rot}"],
                    "accelerator": lg_meta_p.get("device"),
                }
        attempts.append(f"YawPriorRot({primary_yaw_rot}): no verified transform")

    raw_points, ortho_points, sift_meta = _sift_correspondences(
        raw_rgb, ortho_rgb, ortho_features=ortho_features
    )
    if len(raw_points) >= 16:
        homography, metrics = _estimate_with_optional_ortho(
            _estimate_homography_from_pairs, raw_rgb, raw_points, ortho_points, ortho_rgb
        )
        if homography is not None:
            return homography, {**metrics, "feature_engine": "SIFT", "fallback_chain": ["SIFT"]}
        attempts.append(f"SIFT: {metrics.get('reason')}")
    else:
        attempts.append(f"SIFT: {sift_meta.get('reason')}")

    learned_raw, learned_ortho, learned_meta = _call_lightglue(raw_rgb, ortho_rgb, shared_lg_cache)
    if len(learned_raw) >= 16:
        homography, metrics = _estimate_with_optional_ortho(
            _estimate_homography_from_pairs, raw_rgb, learned_raw, learned_ortho, ortho_rgb
        )
        if homography is not None:
            return homography, {**metrics, "feature_engine": "LightGlue/ALIKED",
                                "fallback_chain": ["SIFT", "LightGlue/ALIKED"],
                                "accelerator": learned_meta.get("device")}
        attempts.append(f"LightGlue/ALIKED: {metrics.get('reason')}")
    else:
        attempts.append(f"LightGlue/ALIKED: {learned_meta.get('reason')}")

    # HR-92: Try fast in-memory CardinalRot (180/90/270 deg) BEFORE slow disk-based PyCOLMAP!
    if allow_cardinal_rotations:
        for rot_cw in _ordered_cardinal_rotations(yaw_hint_deg):
            if rot_cw == primary_yaw_rot:
                continue
            rot_raw = _rotate_rgb_cardinal(raw_rgb, rot_cw)
            r_pts, o_pts, _ = _sift_correspondences(rot_raw, ortho_rgb, ortho_features=ortho_features)
            if len(r_pts) >= 16:
                unrot_pts = _unrotate_cardinal_points(r_pts, orig_w, orig_h, rot_cw)
                homography, metrics = _estimate_with_optional_ortho(
                    _estimate_homography_from_pairs, raw_rgb, unrot_pts, o_pts, ortho_rgb
                )
                if homography is not None:
                    return homography, {
                        **metrics,
                        "feature_engine": f"SIFT (rot{rot_cw})",
                        "cardinal_rotation_deg": rot_cw,
                        "fallback_chain": ["SIFT", f"SIFT-rot{rot_cw}"],
                    }
            # HR-96: When EXIF/XMP/POS yaw_hint_deg is explicitly known, only run GPU-locked LightGlue
            # on the opposite 180° return pass (skip orthogonal 90°/270° LightGlue while keeping fast SIFT on all 4).
            run_lg_for_rot = (
                yaw_hint_deg is None
                or not math.isfinite(float(yaw_hint_deg))
                or rot_cw == ((primary_yaw_rot + 180) % 360)
            )
            if run_lg_for_rot:
                lg_r_pts, lg_o_pts, lg_meta = _call_lightglue(rot_raw, ortho_rgb, shared_lg_cache)
                if len(lg_r_pts) >= 16:
                    unrot_lg = _unrotate_cardinal_points(lg_r_pts, orig_w, orig_h, rot_cw)
                    homography, metrics = _estimate_with_optional_ortho(
                        _estimate_homography_from_pairs, raw_rgb, unrot_lg, lg_o_pts, ortho_rgb
                    )
                    if homography is not None:
                        return homography, {
                            **metrics,
                            "feature_engine": f"LightGlue/ALIKED (rot{rot_cw})",
                            "cardinal_rotation_deg": rot_cw,
                            "fallback_chain": ["SIFT", "LightGlue/ALIKED", f"LightGlue-rot{rot_cw}"],
                            "accelerator": lg_meta.get("device"),
                        }
        attempts.append("CardinalRot(180/90/270): no verified geometric transform")

    candidate_raw, candidate_ortho = (
        (learned_raw, learned_ortho) if len(learned_raw) >= len(raw_points)
        else (raw_points, ortho_points)
    )
    if allow_pycolmap and len(candidate_raw) >= 16:
        support_previews: list[np.ndarray] = []
        if os.environ.get("THERMOAI_ENABLE_COLMAP_SFM_DIAGNOSTICS", "").strip().casefold() in {"1", "true", "yes"}:
            current = Path(current_raw_path).resolve() if current_raw_path else None
            seen_support: set[str] = set()
            for support_path in support_image_paths or ():
                if len(support_previews) >= 6:
                    break
                try:
                    support_path = Path(support_path)
                    resolved = str(support_path.resolve())
                    if resolved == str(current) or resolved in seen_support or not support_path.is_file():
                        continue
                    seen_support.add(resolved)
                    support_preview, *_ = OrthomosaicRegistrar._read_raw(support_path, max_dim=1000)
                    support_previews.append(support_preview)
                except Exception:
                    logging.debug("Could not decode an optional registration-support frame %s", support_path, exc_info=True)
                    continue
        verified_raw, verified_ortho, colmap_meta = _pycolmap_filter_correspondences(
            raw_rgb, ortho_rgb, candidate_raw, candidate_ortho, support_previews
        )
        if len(verified_raw) >= 16:
            homography, metrics = _estimate_with_optional_ortho(
                _estimate_homography_from_pairs, raw_rgb, verified_raw, verified_ortho, ortho_rgb
            )
            if homography is not None:
                return homography, {**metrics, "feature_engine": "PyCOLMAP two-view geometry",
                                    "fallback_chain": ["SIFT", "LightGlue/ALIKED", "CardinalRot", "PyCOLMAP"],
                                    "pycolmap_inliers": colmap_meta.get("inliers"),
                                    "triangulated_points": colmap_meta.get("triangulated_points"),
                                    "reconstruction_image_count": colmap_meta.get("reconstruction_image_count", 2),
                                    "relative_reconstruction": colmap_meta.get("relative_reconstruction", False)}
            attempts.append(f"PyCOLMAP: {metrics.get('reason')}")
        else:
            attempts.append(f"PyCOLMAP: {colmap_meta.get('reason')}")
    elif not allow_pycolmap:
        attempts.append("PyCOLMAP: skipped on secondary wide/overview fallback")
    else:
        attempts.append("PyCOLMAP: no sufficiently large correspondence set to verify")

    return None, {"reason": "Localization fallback chain exhausted. " + " | ".join(attempts),
                  "matches": max(len(raw_points), len(learned_raw)), "inliers": 0,
                  "fallback_chain": ["SIFT", "LightGlue/ALIKED", "CardinalRot", "PyCOLMAP"]}


class OrthomosaicRegistrar:
    """Match full raw frames to a georeferenced orthomosaic without loading the full mosaic."""

    def __init__(self, ortho_path: str | Path, *, target_crs: str, calibration_path: str | Path | None = None,
                 calibration_crs: str | None = None, max_overview_dimension: int = 2560,
                 local_search_radius: int = 2048,
                 support_image_paths: Iterable[str | Path] | None = None):
        try:
            import rasterio
        except ImportError as exc:
            raise RuntimeError("Rasterio is required for image-to-orthomosaic registration.") from exc
        self.path = Path(ortho_path)
        self.ds = rasterio.open(self.path)
        try:
            self.target_crs = target_crs
            # Registration can only produce map coordinates against a genuinely
            # georeferenced orthomosaic whose CRS agrees with the inference result.
            if self.ds.crs is None:
                raise ValueError("The orthomosaic has no CRS; image registration cannot produce geographic coordinates.")
            from pyproj import CRS
            if target_crs and not CRS.from_user_input(self.ds.crs).equals(CRS.from_user_input(target_crs)):
                raise ValueError("The requested registration CRS does not match the orthomosaic CRS.")
            self.raster_crs = CRS.from_user_input(self.ds.crs).to_string()
            self.transform = self.ds.transform
            self.width = int(self.ds.width)
            self.height = int(self.ds.height)
            self.max_overview_dimension = max(1024, int(max_overview_dimension))
            self.local_search_radius = max(512, int(local_search_radius))
            self.support_image_paths = tuple(Path(item) for item in (support_image_paths or ()))
            self.pose_index, self.pose_summary = load_camera_pose_index(
                calibration_path, target_crs=target_crs, override_crs=calibration_crs)
            self.complete_camera_dimensions = self.pose_summary.pop("complete_camera_dimensions", {})
            self.pose_summary["matched_pose_records"] = 0
            self.pose_summary["matched_complete_camera_records"] = 0
            self.pose_summary["camera_dimension_mismatches"] = 0
        except Exception:
            self.ds.close()
            raise
        self._overview: tuple[np.ndarray, float, float] | None = None
        self._overview_features = None
        # Rasterio dataset handles are not assumed thread-safe. Serialize only the
        # dataset read while image decode/feature matching proceeds concurrently.
        self._raster_lock = threading.RLock()
        self._overview_lock = threading.Lock()
        self._pose_summary_lock = threading.Lock()
        self._embedded_pose_cache: dict[str, CameraPose | None] = {}
        self._embedded_pose_lock = threading.Lock()
        self._crop_cache: dict[tuple[int, int, int, int, int], tuple[np.ndarray, float, float, Any, dict[str, Any]]] = {}
        self._crop_cache_lock = threading.Lock()
        self._crop_inflight: dict[tuple[int, int, int, int, int], threading.Event] = {}
        self._overview_lg_cache: dict[str, Any] = {}
        self._batch_allow_pycolmap = (
            os.environ.get("SOLARPV_ENABLE_PYCOLMAP_REGISTRATION", "").strip().casefold() in {"1", "true", "yes", "on"}
            or not _lightglue_is_available()
        )

    def close(self) -> None:
        """Execute close on ``OrthomosaicRegistrar``."""
        try:
            with self._raster_lock:
                self.ds.close()
        except Exception:
            logging.warning("Could not close the orthomosaic registration raster cleanly.", exc_info=True)
        cc = getattr(self, "_crop_cache", None)
        if isinstance(cc, dict):
            cc.clear()
        olc = getattr(self, "_overview_lg_cache", None)
        if isinstance(olc, dict):
            olc.clear()
        clear_lightglue_cache()

    def __enter__(self) -> "OrthomosaicRegistrar":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _read_raster(self, x: int, y: int, width: int, height: int, max_dim: int) -> tuple[np.ndarray, float, float]:
        from rasterio.enums import Resampling
        from rasterio.windows import Window
        x0, y0 = max(0, int(x)), max(0, int(y))
        x1, y1 = min(self.width, int(x + width)), min(self.height, int(y + height))
        if x1 <= x0 or y1 <= y0:
            raise ValueError("Requested orthomosaic search window lies outside the raster.")
        read_w, read_h = x1 - x0, y1 - y0
        scale = min(1.0, max_dim / max(read_w, read_h))
        out_w, out_h = max(1, int(round(read_w * scale))), max(1, int(round(read_h * scale)))
        indexes = [1, 2, 3] if self.ds.count >= 3 else [1]
        with self._raster_lock:
            data = self.ds.read(indexes=indexes, window=Window(x0, y0, read_w, read_h),
                                out_shape=(len(indexes), out_h, out_w), resampling=Resampling.bilinear, masked=True)
        array = np.asarray(data.data)
        valid = ~np.ma.getmaskarray(data) & np.isfinite(array)
        if array.dtype == np.uint8:
            scaled = array.astype(np.uint8, copy=True)
        else:
            values = array[valid]
            if values.size:
                lo, hi = np.percentile(values, (1.0, 99.0))
                if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
                    lo, hi = float(values.min()), float(values.max())
            else:
                lo, hi = 0.0, 1.0
            scaled = np.clip((array.astype(np.float32) - lo) / max(hi - lo, 1e-6) * 255.0, 0, 255).astype(np.uint8)
        scaled[~valid] = 0
        if scaled.shape[0] == 1:
            rgb = np.repeat(scaled[0, :, :, None], 3, axis=2)
        else:
            rgb = np.transpose(scaled[:3], (1, 2, 0))
        return rgb, (x1 - x0) / out_w, (y1 - y0) / out_h

    def _overview_image(self) -> tuple[np.ndarray, float, float]:
        # Exactly one overview and feature set is built even when several frames
        # reach the global-thumbnail fallback at the same time.
        with self._overview_lock:
            if self._overview is None:
                self._overview = self._read_raster(0, 0, self.width, self.height, self.max_overview_dimension)
            if self._overview_features is None:
                self._overview_features = _extract_sift_features(self._overview[0])
            return self._overview

    @staticmethod
    def _read_raw(path: Path, max_dim: int = 1280) -> tuple[np.ndarray, int, int, float, float]:
        from PIL import Image
        if path.suffix.casefold() in {".tif", ".tiff", ".btf"}:
            try:
                import rasterio
                from rasterio.enums import Resampling
                from rasterio.windows import Window
            except ImportError:
                rasterio = None  # type: ignore[assignment]
            if rasterio is not None:
                with rasterio.open(path) as ds:
                    width, height = int(ds.width), int(ds.height)
                    scale = min(1.0, max_dim / max(width, height))
                    out_w, out_h = max(1, int(round(width * scale))), max(1, int(round(height * scale)))
                    indexes = [1, 2, 3] if ds.count >= 3 else [1]
                    data = ds.read(indexes=indexes, window=Window(0, 0, width, height),
                                   out_shape=(len(indexes), out_h, out_w), resampling=Resampling.bilinear, masked=True)
                    array = np.asarray(data.data)
                    valid = ~np.ma.getmaskarray(data) & np.isfinite(array)
                    if array.dtype == np.uint8:
                        scaled = array.astype(np.uint8, copy=True)
                    else:
                        values = array[valid]
                        lo, hi = np.percentile(values, (1.0, 99.0)) if values.size else (0.0, 1.0)
                        if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
                            lo, hi = (float(values.min()), float(values.max())) if values.size else (0.0, 1.0)
                        scaled = np.clip((array.astype(np.float32) - lo) / max(hi - lo, 1e-6) * 255.0, 0, 255).astype(np.uint8)
                    scaled[~valid] = 0
                    if scaled.shape[0] == 1:
                        rgb = np.repeat(scaled[0, :, :, None], 3, axis=2)
                    else:
                        rgb = np.transpose(scaled[:3], (1, 2, 0))
                    return rgb, width, height, width / out_w, height / out_h
        if path.suffix.casefold() in {".fff", ".seq"}:
            from ..flir_radiometry import render_flir_raw_visual_uint8
            gray_u8 = render_flir_raw_visual_uint8(path)
            if gray_u8 is None:
                raise ValueError(f"Could not decode FLIR raw frame: {path.name}")
            height, width = int(gray_u8.shape[0]), int(gray_u8.shape[1])
            image = Image.fromarray(gray_u8, mode="L").convert("RGB")
            if max(width, height) > max_dim:
                image.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            rgb = np.asarray(image).copy()
            return rgb, width, height, width / rgb.shape[1], height / rgb.shape[0]
        with Image.open(path) as source:
            width, height = source.size
            image = source.convert("RGB")
            if max(width, height) > max_dim:
                image.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            rgb = np.asarray(image).copy()
            return rgb, width, height, width / rgb.shape[1], height / rgb.shape[0]

    def _camera_pixel(self, pose: CameraPose) -> tuple[float, float] | None:
        try:
            inverse = ~self.transform
            px, py = inverse * (pose.x, pose.y)
            if math.isfinite(px) and math.isfinite(py) and -self.width <= px <= 2 * self.width and -self.height <= py <= 2 * self.height:
                return float(px), float(py)
        except Exception:
            return None
        return None

    def _get_cached_crop_and_features(
        self, x0: int, y0: int, win_w: int, win_h: int, max_dim: int
    ) -> tuple[np.ndarray, float, float, Any, dict[str, Any]]:
        """HR-93 + HR-94: Single-flight snapped spatial crop + SIFT + ALIKED cache (zero thundering herd across worker threads)."""
        key = (int(x0), int(y0), int(win_w), int(win_h), int(max_dim))
        cache = getattr(self, "_crop_cache", None)
        lock = getattr(self, "_crop_cache_lock", None)
        inflight = getattr(self, "_crop_inflight", None)
        if cache is not None and lock is not None:
            while True:
                wait_ev: threading.Event | None = None
                my_ev: threading.Event | None = None
                with lock:
                    hit = cache.get(key)
                    if hit is not None:
                        return hit
                    if inflight is not None:
                        wait_ev = inflight.get(key)
                        if wait_ev is None:
                            my_ev = threading.Event()
                            inflight[key] = my_ev
                if wait_ev is not None:
                    if not wait_ev.wait(timeout=30.0):
                        break
                    continue
                try:
                    crop_rgb, crop_sx, crop_sy = self._read_raster(x0, y0, win_w, win_h, max_dim)
                    try:
                        sift_feats = _extract_sift_features(crop_rgb)
                    except Exception:
                        sift_feats = None
                    entry = (crop_rgb, crop_sx, crop_sy, sift_feats, {})
                    with lock:
                        if len(cache) >= 24:
                            cache.pop(next(iter(cache)))
                        cache[key] = entry
                    return entry
                finally:
                    if my_ev is not None and inflight is not None:
                        with lock:
                            if inflight.get(key) is my_ev:
                                inflight.pop(key, None)
                        my_ev.set()
        crop_rgb, crop_sx, crop_sy = self._read_raster(x0, y0, win_w, win_h, max_dim)
        try:
            sift_feats = _extract_sift_features(crop_rgb)
        except Exception:
            sift_feats = None
        return (crop_rgb, crop_sx, crop_sy, sift_feats, {})

    def _register_against_crop(self, raw_rgb: np.ndarray, raw_sx: float, raw_sy: float,
                               x0: int, y0: int, crop_rgb: np.ndarray, crop_sx: float, crop_sy: float,
                               method: str, pose_used: bool,
                               current_raw_path: str | Path | None = None,
                               yaw_hint_deg: float | None = None,
                               pose_pixel: tuple[float, float] | None = None,
                               max_pose_drift_px: float | None = None,
                               allow_pycolmap: bool = True,
                               ortho_features: Any = None,
                               ortho_lg_cache: dict[str, Any] | None = None) -> ImageRegistration:
        mh_kwargs: dict[str, Any] = {
            "support_image_paths": getattr(self, "support_image_paths", ()),
            "current_raw_path": current_raw_path,
            "yaw_hint_deg": yaw_hint_deg,
            "allow_pycolmap": allow_pycolmap,
        }
        if ortho_features is not None:
            mh_kwargs["ortho_features"] = ortho_features
        if ortho_lg_cache is not None:
            mh_kwargs["ortho_lg_cache"] = ortho_lg_cache
        try:
            homography, metrics = _match_homography(raw_rgb, crop_rgb, **mh_kwargs)
        except TypeError:
            homography, metrics = _match_homography(
                raw_rgb, crop_rgb, support_image_paths=getattr(self, "support_image_paths", ()),
                current_raw_path=current_raw_path, yaw_hint_deg=yaw_hint_deg,
            )
        feature_engine = str(metrics.get("feature_engine") or "unavailable")
        fallback_chain = tuple(metrics.get("fallback_chain") or ())
        result_method = f"{method} ({feature_engine})" if homography is not None else method
        if homography is None:
            return ImageRegistration("unregistered", result_method, None, int(metrics.get("inliers", 0)),
                                      int(metrics.get("matches", 0)), float(metrics.get("inlier_ratio", 0.0)),
                                      metrics.get("median_reprojection_error"), pose_used,
                                      metrics.get("reason"))
        # H maps raw-preview pixels to ortho-crop preview pixels. Compose scale and
        # crop-offset matrices to obtain a transform from original raw pixels to
        # original orthomosaic pixels.
        raw_scale = np.array([[1.0 / raw_sx, 0.0, 0.0], [0.0, 1.0 / raw_sy, 0.0], [0.0, 0.0, 1.0]])
        ortho_scale = np.array([[crop_sx, 0.0, float(x0)], [0.0, crop_sy, float(y0)], [0.0, 0.0, 1.0]])
        final_h = ortho_scale @ homography @ raw_scale
        if abs(float(final_h[2, 2])) > 1e-12:
            final_h = final_h / final_h[2, 2]
        if not np.isfinite(final_h).all() or float(np.linalg.det(final_h)) <= 1e-12:
            return ImageRegistration("unregistered", method, None, int(metrics["inliers"]), int(metrics["matches"]),
                                     float(metrics["inlier_ratio"]), metrics.get("median_reprojection_error"),
                                     pose_used, "Estimated image transform is singular, orientation-flipped, or non-finite.")
        import cv2
        full_raw_w = max(2.0, float(raw_rgb.shape[1]) * float(raw_sx))
        full_raw_h = max(2.0, float(raw_rgb.shape[0]) * float(raw_sy))
        native_corners = np.float32([
            [[0.0, 0.0]],
            [[full_raw_w - 1.0, 0.0]],
            [[full_raw_w - 1.0, full_raw_h - 1.0]],
            [[0.0, full_raw_h - 1.0]],
        ])
        mapped_quad = cv2.perspectiveTransform(native_corners, final_h).reshape(4, 2)
        if not np.isfinite(mapped_quad).all() or not cv2.isContourConvex(mapped_quad.astype(np.float32)):
            return ImageRegistration(
                "unregistered", result_method, None, int(metrics["inliers"]), int(metrics["matches"]),
                float(metrics["inlier_ratio"]), metrics.get("median_reprojection_error"),
                pose_used, "Mapped native orthomosaic footprint is non-convex or non-finite.",
            )
        qx_min, qy_min = float(mapped_quad[:, 0].min()), float(mapped_quad[:, 1].min())
        qx_max, qy_max = float(mapped_quad[:, 0].max()), float(mapped_quad[:, 1].max())
        if qx_max <= 0.0 or qy_max <= 0.0 or qx_min >= float(self.width) or qy_min >= float(self.height):
            return ImageRegistration(
                "unregistered", result_method, None, int(metrics["inliers"]), int(metrics["matches"]),
                float(metrics["inlier_ratio"]), metrics.get("median_reprojection_error"),
                pose_used, "Mapped raw-frame footprint does not overlap the orthomosaic bounds.",
            )
        if (
            pose_pixel is not None
            and max_pose_drift_px is not None
            and str(os.environ.get("SOLARPV_ALLOW_POSE_DRIFT", "")).strip().lower() not in {"1", "true", "yes", "on"}
        ):
            center_pt = np.float32([[[0.5 * (full_raw_w - 1.0), 0.5 * (full_raw_h - 1.0)]]])
            mapped_center = cv2.perspectiveTransform(center_pt, final_h).reshape(2)
            drift_px = math.hypot(float(mapped_center[0]) - float(pose_pixel[0]), float(mapped_center[1]) - float(pose_pixel[1]))
            if not math.isfinite(drift_px) or drift_px > float(max_pose_drift_px):
                return ImageRegistration(
                    "unregistered", result_method, None, int(metrics["inliers"]), int(metrics["matches"]),
                    float(metrics["inlier_ratio"]), metrics.get("median_reprojection_error"),
                    True,
                    f"Mapped frame center deviated {drift_px:.0f} px from camera GPS/POS prior (max allowed {float(max_pose_drift_px):.0f} px); rejected to prevent repetitive-grid row aliasing.",
                )
        support = np.asarray(metrics.get("raw_inlier_hull") or [], dtype=float).reshape(-1, 2)
        if len(support) >= 3:
            support[:, 0] *= raw_sx
            support[:, 1] *= raw_sy
            support_polygon = tuple((float(x), float(y)) for x, y in support)
        else:
            support_polygon = None
        return ImageRegistration(
            "registered", result_method, tuple(tuple(float(v) for v in row) for row in final_h),
            int(metrics["inliers"]), int(metrics["matches"]), float(metrics["inlier_ratio"]),
            float(metrics["median_reprojection_error"]), pose_used, None, support_polygon,
            feature_engine=feature_engine, fallback_chain=fallback_chain,
            # This homography is estimated directly into pixels of the CRS-verified
            # orthomosaic. A relative-only COLMAP reconstruction is never accepted.
            absolute_anchor_verified=True,
            relative_reconstruction_only=bool(metrics.get("relative_reconstruction", False)),
            triangulated_points=int(metrics.get("triangulated_points") or 0),
            reconstruction_image_count=int(metrics.get("reconstruction_image_count") or 0),
        )

    def camera_pose_for(self, raw_path: str | Path) -> CameraPose | None:
        """Return an unambiguous source-frame pose without guessing angle conventions (with per-frame EXIF cache)."""
        raw = Path(raw_path)
        pose = next((self.pose_index[key] for name in (str(raw), raw.name)
                     for key in _image_keys(name)
                     if key in self.pose_index and self.pose_index[key] is not None), None)
        if pose is None:
            cache_k = str(raw)
            with self._embedded_pose_lock:
                if cache_k in self._embedded_pose_cache:
                    return self._embedded_pose_cache[cache_k]
            parsed = embedded_photo_pose(raw, self.target_crs)
            with self._embedded_pose_lock:
                if len(self._embedded_pose_cache) < 8192:
                    self._embedded_pose_cache[cache_k] = parsed
            return parsed
        return pose

    def register(self, raw_path: str | Path) -> ImageRegistration:
        """Try POS-guided local matching first, then fast global-thumbnail matching."""
        raw = Path(raw_path)
        try:
            raw_rgb, _raw_width, _raw_height, raw_sx, raw_sy = self._read_raw(raw)
            pose = self.camera_pose_for(raw)
            if pose is not None and pose.source_file:
                with self._pose_summary_lock:
                    self.pose_summary["matched_pose_records"] = int(self.pose_summary.get("matched_pose_records", 0)) + 1
            pose_pixel = self._camera_pixel(pose) if pose else None
            last_error = "No reliable image feature transform was found."
            allow_pose_drift = str(os.environ.get("SOLARPV_ALLOW_POSE_DRIFT", "")).strip().lower() in {"1", "true", "yes", "on"}
            pose_inside_ortho = bool(
                pose_pixel is not None
                and 0.0 <= float(pose_pixel[0]) <= float(self.width)
                and 0.0 <= float(pose_pixel[1]) <= float(self.height)
            )
            batch_pycolmap = bool(getattr(self, "_batch_allow_pycolmap", False))
            if pose_pixel is not None:
                px, py = pose_pixel
                radius = self.local_search_radius
                try:
                    snap = 512
                    win_w = min(self.width, 2 * radius)
                    win_h = min(self.height, 2 * radius)
                    max_x0 = max(0, self.width - win_w)
                    max_y0 = max(0, self.height - win_h)
                    raw_x0 = max(0, min(max_x0, int(round(px - 0.5 * win_w))))
                    raw_y0 = max(0, min(max_y0, int(round(py - 0.5 * win_h))))
                    crop_x0 = max(0, min(max_x0, int(round(raw_x0 / snap) * snap)))
                    crop_y0 = max(0, min(max_y0, int(round(raw_y0 / snap) * snap)))
                    crop, crop_sx, crop_sy, crop_sift, crop_lg = self._get_cached_crop_and_features(
                        crop_x0, crop_y0, win_w, win_h, 1280
                    )
                    pose_yaw = pose.yaw if pose is not None else None
                    local_drift_cap = max(1.6 * float(radius), 0.25 * float(max(self.width, self.height)))
                    wide_drift_cap = max(2.2 * float(radius), 0.30 * float(max(self.width, self.height)))
                    local = self._register_against_crop(
                        raw_rgb, raw_sx, raw_sy,
                        crop_x0, crop_y0, crop, crop_sx, crop_sy,
                        "pose-guided feature registration", True,
                        current_raw_path=raw, yaw_hint_deg=pose_yaw,
                        pose_pixel=pose_pixel, max_pose_drift_px=local_drift_cap,
                        allow_pycolmap=batch_pycolmap,
                        ortho_features=crop_sift, ortho_lg_cache=crop_lg,
                    )
                    if local.status == "registered":
                        return local
                    last_error = local.error or last_error
                    wide_w = min(self.width, 4 * radius)
                    wide_h = min(self.height, 4 * radius)
                    if wide_w > win_w or wide_h > win_h:
                        w_snap = 1024
                        w_raw_x0 = max(0, min(max(0, self.width - wide_w), int(round(px - 0.5 * wide_w))))
                        w_raw_y0 = max(0, min(max(0, self.height - wide_h), int(round(py - 0.5 * wide_h))))
                        w_x0 = max(0, min(max(0, self.width - wide_w), int(round(w_raw_x0 / w_snap) * w_snap)))
                        w_y0 = max(0, min(max(0, self.height - wide_h), int(round(w_raw_y0 / w_snap) * w_snap)))
                        wide_crop, wide_sx, wide_sy, wide_sift, wide_lg = self._get_cached_crop_and_features(
                            w_x0, w_y0, wide_w, wide_h, 1600
                        )
                        wide_reg = self._register_against_crop(
                            raw_rgb, raw_sx, raw_sy, w_x0, w_y0, wide_crop, wide_sx, wide_sy,
                            "wide-pose-guided feature registration", True,
                            current_raw_path=raw, yaw_hint_deg=pose_yaw,
                            pose_pixel=pose_pixel, max_pose_drift_px=wide_drift_cap,
                            allow_pycolmap=False,
                            ortho_features=wide_sift, ortho_lg_cache=wide_lg,
                        )
                        if wide_reg.status == "registered":
                            return wide_reg
                        last_error = wide_reg.error or last_error
                    if pose_inside_ortho and not allow_pose_drift:
                        return ImageRegistration(
                            "unregistered", "pose-guided feature registration", None,
                            0, 0, 0.0, None, True, last_error,
                        )
                except Exception as exc:
                    last_error = f"Camera-POS local search was unavailable: {exc}"

            overview, ov_sx, ov_sy = self._overview_image()
            coarse, coarse_metrics = _match_homography(
                raw_rgb, overview, ortho_features=self._overview_features,
                ortho_lg_cache=getattr(self, "_overview_lg_cache", None),
                yaw_hint_deg=(pose.yaw if pose is not None else None),
                allow_pycolmap=False)
            if coarse is None:
                return ImageRegistration("unregistered", "global-thumbnail feature registration", None,
                                         int(coarse_metrics.get("inliers", 0)), int(coarse_metrics.get("matches", 0)),
                                         float(coarse_metrics.get("inlier_ratio", 0.0)),
                                         coarse_metrics.get("median_reprojection_error"), False,
                                         str(coarse_metrics.get("reason") or last_error))
            import cv2
            corners = np.float32([[[0, 0]], [[raw_rgb.shape[1] - 1, 0]],
                                  [[raw_rgb.shape[1] - 1, raw_rgb.shape[0] - 1]],
                                  [[0, raw_rgb.shape[0] - 1]]])
            mapped = cv2.perspectiveTransform(corners, coarse).reshape(-1, 2)
            mapped[:, 0] *= ov_sx
            mapped[:, 1] *= ov_sy
            x_min, y_min = mapped.min(axis=0)
            x_max, y_max = mapped.max(axis=0)
            if pose_pixel is not None and str(os.environ.get("SOLARPV_ALLOW_POSE_DRIFT", "")).strip().lower() not in {"1", "true", "yes", "on"}:
                coarse_cx = float(mapped[:, 0].mean())
                coarse_cy = float(mapped[:, 1].mean())
                pose_dist_px = math.hypot(coarse_cx - float(pose_pixel[0]), coarse_cy - float(pose_pixel[1]))
                max_pose_drift_px = max(2.5 * float(self.local_search_radius), 0.35 * float(max(self.width, self.height)))
                if not math.isfinite(pose_dist_px) or pose_dist_px > max_pose_drift_px:
                    return ImageRegistration(
                        "unregistered", "global-thumbnail feature registration", None,
                        int(coarse_metrics.get("inliers", 0)), int(coarse_metrics.get("matches", 0)),
                        float(coarse_metrics.get("inlier_ratio", 0.0)),
                        coarse_metrics.get("median_reprojection_error"), True,
                        f"Global feature fallback deviated {pose_dist_px:.0f} px from camera GPS/POS prior (max allowed {max_pose_drift_px:.0f} px); rejected to prevent repetitive-grid row aliasing.",
                    )
            pad_x = max(256.0, (x_max - x_min) * 0.35)
            pad_y = max(256.0, (y_max - y_min) * 0.35)
            x0 = max(0, int(math.floor(x_min - pad_x)))
            y0 = max(0, int(math.floor(y_min - pad_y)))
            x1 = min(self.width, int(math.ceil(x_max + pad_x)))
            y1 = min(self.height, int(math.ceil(y_max + pad_y)))
            if x1 <= x0 or y1 <= y0:
                return ImageRegistration("unregistered", "global-thumbnail feature registration", None,
                                         int(coarse_metrics["inliers"]), int(coarse_metrics["matches"]),
                                         float(coarse_metrics["inlier_ratio"]), coarse_metrics.get("median_reprojection_error"),
                                         False, "Global feature search pointed outside the orthomosaic.")
            refined_crop, refined_sx, refined_sy = self._read_raster(x0, y0, x1 - x0, y1 - y0, 1600)
            refined_drift_cap = (
                max(2.5 * float(self.local_search_radius), 0.35 * float(max(self.width, self.height)))
                if pose_pixel is not None else None
            )
            refined = self._register_against_crop(raw_rgb, raw_sx, raw_sy, x0, y0,
                                                  refined_crop, refined_sx, refined_sy,
                                                  "coarse-to-fine feature registration", bool(pose_pixel is not None),
                                                  current_raw_path=raw, yaw_hint_deg=(pose.yaw if pose is not None else None),
                                                  pose_pixel=pose_pixel, max_pose_drift_px=refined_drift_cap)
            if refined.status == "registered":
                return refined
            return ImageRegistration("unregistered", refined.method, None, refined.inliers, refined.matches,
                                     refined.inlier_ratio, refined.median_reprojection_error,
                                     refined.pose_used, refined.error or last_error)
        except Exception as exc:
            return ImageRegistration("unregistered", None, None, 0, 0, 0.0, None, False,
                                     f"Registration attempt failed safely: {type(exc).__name__}: {exc}")
