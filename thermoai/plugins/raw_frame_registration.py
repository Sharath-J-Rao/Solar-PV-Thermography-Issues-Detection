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
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET

import numpy as np


@dataclass(frozen=True)
class CameraPose:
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


def _norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().casefold())


@lru_cache(maxsize=64)
def _cached_transformer(source_crs: str, target_crs: str):
    """Reuse PROJ transformers across camera records and embedded image poses."""
    from pyproj import CRS, Transformer
    return Transformer.from_crs(CRS.from_user_input(source_crs),
                                 CRS.from_user_input(target_crs), always_xy=True)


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
        root = ET.fromstring(_read_text(path))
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
    files = [p for p in files if p.suffix.casefold() in supported]
    if len(files) > 5000:
        raise ValueError("The calibration input contains more than 5,000 candidate files; select the relevant export folder.")
    index: dict[str, CameraPose | None] = {}
    formats: set[str] = set()
    warnings: list[str] = []
    record_count = 0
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
                  "target_crs": destination_crs.to_string(), "skipped_symlinks": skipped_symlinks})
    return index, empty


def embedded_photo_pose(path: str | Path, target_crs: str) -> CameraPose | None:
    """Best-effort GPS centre lookup from standard image EXIF metadata."""
    image = Path(path)
    try:
        from PIL import Image
        with Image.open(image) as source:
            exif = source.getexif()
            gps = exif.get_ifd(34853) if hasattr(exif, "get_ifd") else exif.get(34853)
            if not gps:
                return None
            lat = gps.get(2)
            lat_ref = gps.get(1)
            lon = gps.get(4)
            lon_ref = gps.get(3)
            alt = gps.get(6)
            def dms(value: Any) -> float:
                parts = [float(x) for x in value]
                return parts[0] + parts[1] / 60.0 + parts[2] / 3600.0
            latitude, longitude = dms(lat), dms(lon)
            if str(lat_ref).upper() == "S":
                latitude = -latitude
            if str(lon_ref).upper() == "W":
                longitude = -longitude
            if not math.isfinite(latitude) or not math.isfinite(longitude) or not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                return None
            altitude = float(alt) if alt is not None else None
            if altitude is not None and not math.isfinite(altitude):
                return None
            from pyproj import CRS
            destination = CRS.from_user_input(target_crs)
            transformer = _cached_transformer("EPSG:4326", destination.to_string())
            x, y = transformer.transform(longitude, latitude, errcheck=True)
            return CameraPose(image.name, float(x), float(y), altitude, destination.to_string())
    except Exception:
        return None
    return None


def _rgb_to_gray(rgb: np.ndarray) -> np.ndarray:
    import cv2
    image = np.asarray(rgb)
    if image.ndim == 2:
        gray = image.astype(np.uint8, copy=False)
    else:
        gray = cv2.cvtColor(image[:, :, :3], cv2.COLOR_RGB2GRAY)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    return gray


def _extract_sift_features(rgb: np.ndarray):
    """Extract reusable SIFT features from one preview image."""
    import cv2
    gray = _rgb_to_gray(rgb)
    detector = cv2.SIFT_create(nfeatures=5000, contrastThreshold=0.02, edgeThreshold=12)
    keypoints, descriptors = detector.detectAndCompute(gray, None)
    return gray, keypoints, descriptors


def _estimate_homography_from_pairs(raw_rgb: np.ndarray, raw_points: np.ndarray,
                                    ortho_points: np.ndarray) -> tuple[np.ndarray | None, dict[str, Any]]:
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
    if (inliers < 14 or ratio < 0.40 or median_error > 2.8 or coverage < 0.012
            or spread_x < 0.12 or spread_y < 0.12):
        return None, {**metrics, "reason": "Feature matches did not pass geometric quality checks."}

    support_hull = cv2.convexHull(inlier_points.astype(np.float32)).reshape(-1, 2)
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

    matcher = cv2.FlannBasedMatcher(dict(algorithm=1, trees=5), dict(checks=64))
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


def _lightglue_correspondences(raw_rgb: np.ndarray, ortho_rgb: np.ndarray
                               ) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Optional learned ALIKED + LightGlue matching; never required for app startup."""
    global _LIGHTGLUE_LOCK
    try:
        import threading
        import torch
        from lightglue import ALIKED, LightGlue
    except Exception as exc:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), {
            "reason": f"LightGlue/ALIKED is not installed or could not load: {type(exc).__name__}: {exc}",
            "matches": 0,
        }

    device = "cuda" if torch.cuda.is_available() else "cpu"
    with _LIGHTGLUE_LOCK:
        try:
            if device not in _LIGHTGLUE_CACHE:
                extractor = ALIKED(max_num_keypoints=4096).eval().to(device)
                matcher = LightGlue(features="aliked").eval().to(device)
                _LIGHTGLUE_CACHE[device] = (extractor, matcher)
            extractor, matcher = _LIGHTGLUE_CACHE[device]
            def tensor_image(rgb: np.ndarray):
                image = np.asarray(rgb)
                if image.ndim == 2:
                    image = np.repeat(image[:, :, None], 3, axis=2)
                image = np.ascontiguousarray(image[:, :, :3])
                return torch.from_numpy(image).permute(2, 0, 1).float().div_(255.0).unsqueeze(0).to(device)
            with torch.inference_mode():
                features0 = extractor.extract(tensor_image(raw_rgb))
                features1 = extractor.extract(tensor_image(ortho_rgb))
                matched = matcher({"image0": features0, "image1": features1})
            key0 = features0["keypoints"][0].detach().cpu().numpy()
            key1 = features1["keypoints"][0].detach().cpu().numpy()
            matches = matched.get("matches")
            if matches is None:
                raise RuntimeError("LightGlue returned no pairwise match array")
            matches = matches[0].detach().cpu().numpy() if getattr(matches, "ndim", 0) == 3 else matches.detach().cpu().numpy()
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

    from contextlib import closing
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
            # Add bounded neighboring flight frames to the sparse reconstruction.
            # They help triangulate tie points across the flight but never provide
            # geographic placement by themselves.
            support_count = 0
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
            camera_mode = getattr(getattr(pycolmap, "CameraMode", object), "SINGLE", None)
            if camera_mode is None:
                pycolmap.extract_features(str(database_path), str(image_dir))
            else:
                try:
                    pycolmap.extract_features(str(database_path), str(image_dir), camera_mode=camera_mode)
                except TypeError:
                    pycolmap.extract_features(str(database_path), str(image_dir))
            pycolmap.match_exhaustive(str(database_path))

            with closing(sqlite3.connect(str(database_path))) as connection:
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


def _match_homography(raw_rgb: np.ndarray, ortho_rgb: np.ndarray, *, ortho_features=None,
                      support_image_paths: Iterable[str | Path] | None = None,
                      current_raw_path: str | Path | None = None
                      ) -> tuple[np.ndarray | None, dict[str, Any]]:
    """SIFT first, then optional LightGlue/ALIKED and PyCOLMAP geometry verification."""
    attempts: list[str] = []

    raw_points, ortho_points, sift_meta = _sift_correspondences(
        raw_rgb, ortho_rgb, ortho_features=ortho_features
    )
    if len(raw_points) >= 16:
        homography, metrics = _estimate_homography_from_pairs(raw_rgb, raw_points, ortho_points)
        if homography is not None:
            return homography, {**metrics, "feature_engine": "SIFT", "fallback_chain": ["SIFT"]}
        attempts.append(f"SIFT: {metrics.get('reason')}")
    else:
        attempts.append(f"SIFT: {sift_meta.get('reason')}")

    learned_raw, learned_ortho, learned_meta = _lightglue_correspondences(raw_rgb, ortho_rgb)
    if len(learned_raw) >= 16:
        homography, metrics = _estimate_homography_from_pairs(raw_rgb, learned_raw, learned_ortho)
        if homography is not None:
            return homography, {**metrics, "feature_engine": "LightGlue/ALIKED",
                                "fallback_chain": ["SIFT", "LightGlue/ALIKED"],
                                "accelerator": learned_meta.get("device")}
        attempts.append(f"LightGlue/ALIKED: {metrics.get('reason')}")
    else:
        attempts.append(f"LightGlue/ALIKED: {learned_meta.get('reason')}")

    # PyCOLMAP gets the strongest available raw/ortho correspondences and verifies
    # their two-view geometry. It may triangulate relative tie points, but the final
    # homography must still pass the independent raw-pixel coverage/error gates.
    candidate_raw, candidate_ortho = (
        (learned_raw, learned_ortho) if len(learned_raw) >= len(raw_points)
        else (raw_points, ortho_points)
    )
    if len(candidate_raw) >= 16:
        support_previews: list[np.ndarray] = []
        current = Path(current_raw_path).resolve() if current_raw_path else None
        seen_support: set[str] = set()
        # PyCOLMAP is the expensive final fallback, so only now load a small,
        # bounded set of neighboring source frames to strengthen triangulation.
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
            homography, metrics = _estimate_homography_from_pairs(raw_rgb, verified_raw, verified_ortho)
            if homography is not None:
                return homography, {**metrics, "feature_engine": "PyCOLMAP two-view geometry",
                                    "fallback_chain": ["SIFT", "LightGlue/ALIKED", "PyCOLMAP"],
                                    "pycolmap_inliers": colmap_meta.get("inliers"),
                                    "triangulated_points": colmap_meta.get("triangulated_points"),
                                    "reconstruction_image_count": colmap_meta.get("reconstruction_image_count", 2),
                                    "relative_reconstruction": colmap_meta.get("relative_reconstruction", False)}
            attempts.append(f"PyCOLMAP: {metrics.get('reason')}")
        else:
            attempts.append(f"PyCOLMAP: {colmap_meta.get('reason')}")
    else:
        attempts.append("PyCOLMAP: no sufficiently large correspondence set to verify")

    return None, {"reason": "Localization fallback chain exhausted. " + " | ".join(attempts),
                  "matches": max(len(raw_points), len(learned_raw)), "inliers": 0,
                  "fallback_chain": ["SIFT", "LightGlue/ALIKED", "PyCOLMAP"]}


class OrthomosaicRegistrar:
    """Match full raw frames to a georeferenced orthomosaic without loading the full mosaic."""

    def __init__(self, ortho_path: str | Path, *, target_crs: str, calibration_path: str | Path | None = None,
                 calibration_crs: str | None = None, max_overview_dimension: int = 4096,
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
            self.pose_summary["matched_pose_records"] = 0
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

    def close(self) -> None:
        try:
            with self._raster_lock:
                self.ds.close()
        except Exception:
            logging.warning("Could not close the orthomosaic registration raster cleanly.", exc_info=True)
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
    def _read_raw(path: Path, max_dim: int = 1600) -> tuple[np.ndarray, int, int, float, float]:
        from PIL import Image
        from rasterio.enums import Resampling
        from rasterio.windows import Window
        if path.suffix.casefold() in {".tif", ".tiff", ".btf"}:
            import rasterio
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

    def _register_against_crop(self, raw_rgb: np.ndarray, raw_sx: float, raw_sy: float,
                               x0: int, y0: int, crop_rgb: np.ndarray, crop_sx: float, crop_sy: float,
                               method: str, pose_used: bool,
                               current_raw_path: str | Path | None = None) -> ImageRegistration:
        homography, metrics = _match_homography(
            raw_rgb, crop_rgb, support_image_paths=self.support_image_paths,
            current_raw_path=current_raw_path,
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
        if not np.isfinite(final_h).all() or abs(float(np.linalg.det(final_h))) < 1e-12:
            return ImageRegistration("unregistered", method, None, int(metrics["inliers"]), int(metrics["matches"]),
                                     float(metrics["inlier_ratio"]), metrics.get("median_reprojection_error"),
                                     pose_used, "Estimated image transform is singular or non-finite.")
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
        """Return an unambiguous source-frame pose without guessing angle conventions."""
        raw = Path(raw_path)
        pose = next((self.pose_index[key] for name in (str(raw), raw.name)
                     for key in _image_keys(name)
                     if key in self.pose_index and self.pose_index[key] is not None), None)
        if pose is None:
            return embedded_photo_pose(raw, self.target_crs)
        return pose

    def register(self, raw_path: str | Path) -> ImageRegistration:
        """Try POS-guided local matching first, then fast global-thumbnail matching."""
        raw = Path(raw_path)
        try:
            raw_rgb, raw_width, raw_height, raw_sx, raw_sy = self._read_raw(raw)
            pose = self.camera_pose_for(raw)
            if pose is not None and pose.source_file:
                with self._pose_summary_lock:
                    self.pose_summary["matched_pose_records"] = int(self.pose_summary.get("matched_pose_records", 0)) + 1
            pose_pixel = self._camera_pixel(pose) if pose else None
            last_error = "No reliable image feature transform was found."
            if pose_pixel is not None:
                px, py = pose_pixel
                radius = self.local_search_radius
                try:
                    crop_x0, crop_y0 = max(0, int(px - radius)), max(0, int(py - radius))
                    crop, crop_sx, crop_sy = self._read_raster(crop_x0, crop_y0,
                                                                2 * radius, 2 * radius, 1800)
                    local = self._register_against_crop(raw_rgb, raw_sx, raw_sy,
                                                        crop_x0, crop_y0, crop, crop_sx, crop_sy,
                                                        "pose-guided feature registration", True, current_raw_path=raw)
                    if local.status == "registered":
                        return local
                    last_error = local.error or last_error
                except Exception as exc:
                    last_error = f"Camera-POS local search was unavailable: {exc}"

            # Fast fallback: match against a bounded whole-orthomosaic overview. If
            # that identifies a candidate region, refine using a native-resolution
            # crop before accepting the georeference.
            overview, ov_sx, ov_sy = self._overview_image()
            coarse, coarse_metrics = _match_homography(
                raw_rgb, overview, ortho_features=self._overview_features)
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
            refined_crop, refined_sx, refined_sy = self._read_raster(x0, y0, x1 - x0, y1 - y0, 2400)
            refined = self._register_against_crop(raw_rgb, raw_sx, raw_sy, x0, y0,
                                                  refined_crop, refined_sx, refined_sy,
                                                  "coarse-to-fine feature registration", False, current_raw_path=raw)
            if refined.status == "registered":
                return refined
            return ImageRegistration("unregistered", refined.method, None, refined.inliers, refined.matches,
                                     refined.inlier_ratio, refined.median_reprojection_error,
                                     refined.pose_used, refined.error or last_error)
        except Exception as exc:
            return ImageRegistration("unregistered", None, None, 0, 0, 0.0, None, False,
                                     f"Registration attempt failed safely: {type(exc).__name__}: {exc}")
