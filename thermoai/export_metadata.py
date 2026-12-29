"""Image, EXIF, GPS, and TIFF metadata extraction and JPEG EXIF-segment preservation helpers.

Extracted from ``thermoai/export.py`` (REM-01c) to separate binary EXIF/TIFF/Pillow metadata
inspection and serialization from GeoJSON/KML/annotated-ZIP export orchestration while keeping
100% re-export parity in ``thermoai.export``.
"""
from __future__ import annotations

import base64
import logging
import math
from pathlib import Path
from typing import Any


class ExportError(ValueError):
    """Domain exception raised for export error failures."""


def _metadata_json_value(value: Any) -> Any:
    """Convert Pillow EXIF values into stable JSON-safe values without losing tag identity."""
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, bytes):
        return {"type": "bytes", "base64": base64.b64encode(value).decode("ascii")}
    if hasattr(value, "numerator") and hasattr(value, "denominator"):
        numerator = int(value.numerator)
        denominator = int(value.denominator)
        return {"numerator": numerator, "denominator": denominator,
                "value": (numerator / denominator) if denominator else None}
    if isinstance(value, (tuple, list)):
        return [_metadata_json_value(item) for item in value]
    try:
        return str(value)
    except Exception:
        return repr(value)

def _rational_float(value: Any) -> float | None:
    """Convert an EXIF rational value to a finite float."""
    try:
        if hasattr(value, "numerator") and hasattr(value, "denominator"):
            denominator = float(value.denominator)
            result = float(value.numerator) / denominator if denominator else float("nan")
        elif isinstance(value, (tuple, list)) and len(value) == 2:
            denominator = float(value[1])
            result = float(value[0]) / denominator if denominator else float("nan")
        else:
            result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None

def _gps_decimal(gps_ifd: dict[str, Any]) -> dict[str, float] | None:
    """Convert standard EXIF GPS degree/minute/second IFD values to decimal coordinates."""
    try:
        latitude_values = gps_ifd.get(2)
        latitude_ref = str(gps_ifd.get(1, "N")).upper()
        longitude_values = gps_ifd.get(4)
        longitude_ref = str(gps_ifd.get(3, "E")).upper()
        if not latitude_values or not longitude_values or len(latitude_values) != 3 or len(longitude_values) != 3:
            return None
        latitude_parts = [_rational_float(value) for value in latitude_values]
        longitude_parts = [_rational_float(value) for value in longitude_values]
        if any(value is None for value in (*latitude_parts, *longitude_parts)):
            return None
        latitude = latitude_parts[0] + latitude_parts[1] / 60.0 + latitude_parts[2] / 3600.0
        longitude = longitude_parts[0] + longitude_parts[1] / 60.0 + longitude_parts[2] / 3600.0
        if latitude_ref == "S":
            latitude = -latitude
        if longitude_ref == "W":
            longitude = -longitude
        if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
            return None
        return {"latitude": latitude, "longitude": longitude}
    except (TypeError, ValueError, IndexError):
        return None

def _read_tiff_metadata_with_tifffile(path: Path) -> dict[str, Any]:
    """Read classic TIFF/BigTIFF camera IFDs when Pillow cannot decode the container."""
    try:
        import numpy as np
        import tifffile
        from PIL import ExifTags, Image, TiffImagePlugin
    except ImportError as exc:
        raise ExportError("tifffile and Pillow are required to inspect BigTIFF camera metadata.") from exc

    with tifffile.TiffFile(path) as tif:
        if not tif.pages:
            raise ExportError("TIFF container has no image pages.")
        page = tif.pages[0]
        tags = page.tags

        ifd_tag_maps: dict[int, dict[int, Any]] = {}

        def pointer_offset(tag: Any) -> int:
            # ExifIFDPointer, GPSInfoIFDPointer and InteropIFDPointer are stored
            # inline as scalar offsets. TiffTag.valueoffset is the location of the
            # value field itself, not the IFD target, so always use the decoded value.
            if tag is None:
                return 0
            value = tag.value
            if isinstance(value, np.ndarray):
                value = value.item() if value.size == 1 else 0
            if isinstance(value, (tuple, list)):
                value = value[0] if len(value) == 1 else 0
            if isinstance(value, np.generic):
                value = value.item()
            return int(value) if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


        def read_ifd(offset: Any) -> dict[int, Any]:
            if isinstance(offset, np.generic):
                offset = offset.item()
            if isinstance(offset, bool) or not isinstance(offset, int) or offset <= 0:
                return {}
            tiff = tif.tiff
            stream = tif.filehandle
            original_position = stream.tell()
            try:
                stream.seek(offset)
                # Classic TIFF stores the IFD entry count in 16 bits; BigTIFF
                # stores it in 64 bits. Offset width alone is not the count width.
                count_size = 8 if tiff.offsetsize == 8 else 2
                count_bytes = stream.read(count_size)
                if len(count_bytes) != count_size:
                    raise ExportError("Embedded TIFF metadata IFD is truncated.")
                count = int.from_bytes(count_bytes, "little" if tiff.byteorder == "<" else "big")
                if count > 4096:
                    raise ExportError("Embedded TIFF metadata IFD exceeds the safe tag-count limit.")
                output: dict[int, Any] = {}
                tag_map: dict[int, Any] = {}
                first_tag = offset + count_size
                for index in range(count):
                    tag = tifffile.TiffTag.fromfile(tif, offset=first_tag + index * tiff.tagsize)
                    output[int(tag.code)] = tag.value
                    tag_map[int(tag.code)] = tag
                if tag_map:
                    ifd_tag_maps[offset] = tag_map
                return output
            finally:
                stream.seek(original_position)

        def pillow_value(value: Any, tag: Any = None) -> Any:
            if isinstance(value, np.generic):
                value = value.item()
            if tag is not None and tag.dtype_name in {"RATIONAL", "SRATIONAL"}:
                if isinstance(value, (tuple, list)) and len(value) == 2 and all(
                    isinstance(item, (int, float, np.integer, np.floating)) for item in value
                ) and int(tag.count) == 1:
                    return TiffImagePlugin.IFDRational(value[0], value[1])
                if isinstance(value, (tuple, list)) and int(tag.count) > 1:
                    if len(value) == int(tag.count) * 2 and all(
                        isinstance(item, (int, float, np.integer, np.floating)) for item in value
                    ):
                        return tuple(
                            TiffImagePlugin.IFDRational(value[index], value[index + 1])
                            for index in range(0, len(value), 2)
                        )
                    return tuple(
                        TiffImagePlugin.IFDRational(item[0], item[1])
                        if isinstance(item, (tuple, list)) and len(item) == 2
                        else TiffImagePlugin.IFDRational(item)
                        for item in value
                    )
            if (not isinstance(value, (int, float, bool))
                    and hasattr(value, "numerator") and hasattr(value, "denominator")):
                return TiffImagePlugin.IFDRational(int(value.numerator), int(value.denominator))
            if isinstance(value, np.ndarray):
                return tuple(pillow_value(item) for item in value.tolist())
            if isinstance(value, (tuple, list)):
                return tuple(pillow_value(item) for item in value)
            if isinstance(value, (str, bytes, int, float, bool)):
                return value
            return str(value)

        main_tag_map = {int(tag.code): tag for tag in tags.values()}
        main_ifd = {tag_id: tag.value for tag_id, tag in main_tag_map.items()}
        # Strip physical TIFF storage pointers from the EXIF payload. They describe
        # the source container's byte layout and must not be copied into a JPEG IFD.
        storage_offset_tags = {
            273, 279, 288, 289, 324, 325, 330, 513, 514,
            700, 34675,  # XMP and ICC are embedded in their own JPEG APP segments below.
        }
        exif_source_ifd = {key: value for key, value in main_ifd.items() if key not in storage_offset_tags}
        exif_pointer = pointer_offset(main_tag_map.get(34665))
        gps_pointer = pointer_offset(main_tag_map.get(34853))
        exif_ifd = read_ifd(exif_pointer)
        exif_tag_map = ifd_tag_maps.get(exif_pointer, {})
        interop_pointer = pointer_offset(exif_tag_map.get(40965))
        interop_ifd = read_ifd(interop_pointer)
        gps_ifd = read_ifd(gps_pointer)

        # Pillow's Exif writer emits standard nested Exif/GPS IFDs. Round-trip
        # through it once so source and rendered inventories use the same value
        # normalization (especially rational values and nested GPS fields).
        exif = Image.Exif()
        for tag_id, value in exif_source_ifd.items():
            if tag_id not in {34665, 34853}:
                exif[tag_id] = pillow_value(value, main_tag_map.get(tag_id))
        gps_tag_map = ifd_tag_maps.get(gps_pointer, {})
        interop_tag_map = ifd_tag_maps.get(interop_pointer, {})
        nested_exif = {
            tag_id: pillow_value(value, exif_tag_map.get(tag_id))
            for tag_id, value in exif_ifd.items() if tag_id != 40965
        }
        if interop_ifd:
            # Pillow's Exif writer resolves nested Interop IFDs through its _ifds
            # cache; supplying a dict directly creates a malformed TIFF pointer.
            exif._ifds[40965] = {
                tag_id: pillow_value(value, interop_tag_map.get(tag_id))
                for tag_id, value in interop_ifd.items()
            }
            nested_exif[40965] = 0
        if nested_exif:
            exif._ifds[34665] = nested_exif
            exif[34665] = 0
        if gps_ifd:
            exif._ifds[34853] = {
                tag_id: pillow_value(value, gps_tag_map.get(tag_id))
                for tag_id, value in gps_ifd.items()
            }
            exif[34853] = 0
        try:
            exif_bytes = exif.tobytes() if exif else b""
            normalized = Image.Exif()
            if exif_bytes:
                normalized.load(exif_bytes)
        except Exception as exc:
            raise ExportError(f"BigTIFF camera metadata cannot be serialized safely: {exc}") from exc

        def inventory(values: dict[int, Any], names: dict[int, str]) -> list[dict[str, Any]]:
            return [
                {"tag_id": int(tag_id), "tag_name": names.get(int(tag_id), f"Unknown_{tag_id}"),
                 "value": _metadata_json_value(value)}
                for tag_id, value in sorted(values.items(), key=lambda item: int(item[0]))
            ]

        normalized_main = dict(normalized.items())
        normalized_exif = dict(normalized.get_ifd(34665) or {}) if exif_ifd else {}
        normalized_interop = {}
        if interop_ifd:
            interop_value = normalized_exif.get(40965)
            normalized_interop = (
                dict(interop_value) if isinstance(interop_value, dict)
                else dict(normalized.get_ifd(40965) or {})
            )
        normalized_gps = dict(normalized.get_ifd(34853) or {}) if gps_ifd else {}

        icc_value = tags.get(34675).value if tags.get(34675) is not None else b""
        if isinstance(icc_value, np.ndarray):
            icc_value = icc_value.tobytes()
        elif isinstance(icc_value, str):
            icc_value = icc_value.encode("utf-8")
        if not isinstance(icc_value, bytes):
            icc_value = b""
        xmp_value = tags.get(700).value if tags.get(700) is not None else b""
        if isinstance(xmp_value, str):
            xmp_bytes = xmp_value.encode("utf-8")
        elif isinstance(xmp_value, np.ndarray):
            xmp_bytes = xmp_value.tobytes()
        elif isinstance(xmp_value, bytes):
            xmp_bytes = xmp_value
        else:
            xmp_bytes = b""
        xres = tags.get(282).value if tags.get(282) is not None else None
        yres = tags.get(283).value if tags.get(283) is not None else None
        unit = int(tags.get(296).value) if tags.get(296) is not None else 2
        dpi = None
        if xres is not None and yres is not None and unit in {2, 3}:
            factor = 1.0 if unit == 2 else 2.54
            x_value, y_value = _rational_float(xres), _rational_float(yres)
            if x_value and y_value:
                dpi = (x_value * factor, y_value * factor)
        orientation_value = normalized.get(274)
        tag_inventory = inventory(normalized_main, ExifTags.TAGS)
        return {
            "format": "TIFF", "mode": str(page.dtype), "width": int(page.imagewidth),
            "height": int(page.imagelength), "exif_bytes": exif_bytes,
            "exif_tags": tag_inventory,
            "exif_ifd_tags": inventory(normalized_exif, ExifTags.TAGS),
            "interop_tags": inventory(normalized_interop, ExifTags.TAGS),
            "gps_tags": inventory(normalized_gps, ExifTags.GPSTAGS),
            "gps_decimal": _gps_decimal(normalized_gps) if normalized_gps else None,
            "orientation": int(orientation_value) if orientation_value is not None else None,
            "icc_profile": icc_value, "xmp_bytes": xmp_bytes, "dpi": dpi,
            "tiff_tags": inventory(main_ifd, ExifTags.TAGS),
            "container_info": {"bigtiff": bool(tif.is_bigtiff), "metadata_reader": "tifffile"},
        }

def _read_embedded_image_metadata(path: Path) -> dict[str, Any]:
    """Read camera metadata, with a GDAL fallback for unsupported TIFF containers."""
    if path.suffix.lower() == ".mbtiles":
        try:
            import rasterio
            with rasterio.open(path) as dataset:
                domains = {"default": dataset.tags()}
                for namespace in dataset.tag_namespaces():
                    domains[namespace] = dataset.tags(ns=namespace)
            return {"exif": {}, "xmp": {}, "gdal": domains, "container_info": {"driver": "MBTiles", "metadata_reader": "rasterio"}}
        except Exception:
            logging.getLogger(__name__).debug("MBTiles rasterio metadata read skipped", exc_info=True)
            return {"exif": {}, "xmp": {}, "gdal": {}, "container_info": {"driver": "MBTiles"}}
    if path.suffix.lower() in {".tif", ".tiff", ".btf", ".bigtiff"}:
        is_bigtiff_container = path.suffix.lower() in {".btf", ".bigtiff"}
        try:
            import tifffile
            with tifffile.TiffFile(path) as tif:
                is_bigtiff_container = bool(tif.is_bigtiff)
                if is_bigtiff_container:
                    # Do not silently accept a Pillow read that omits nested BigTIFF
                    # camera IFDs; fail closed if the independent parser cannot verify them.
                    return _read_tiff_metadata_with_tifffile(path)
        except ImportError as exc:
            if is_bigtiff_container:
                raise ExportError("tifffile is required to verify embedded BigTIFF camera metadata.") from exc
        except ExportError:
            raise
        except Exception as exc:
            if is_bigtiff_container:
                raise ExportError(f"BigTIFF embedded camera metadata could not be verified: {exc}") from exc
    try:
        return _read_pillow_metadata(path)
    except Exception as exc:
        if path.suffix.lower() not in {".tif", ".tiff", ".btf", ".bigtiff"}:
            raise
        try:
            return _read_tiff_metadata_with_tifffile(path)
        except Exception as tifffile_exc:
            import rasterio
            with rasterio.open(path) as dataset:
                domains = {"default": dataset.tags()}
                for namespace in dataset.tag_namespaces():
                    domains[namespace] = dataset.tags(ns=namespace)
                return {
                    "format": "TIFF", "mode": str(dataset.dtypes[0]),
                    "width": dataset.width, "height": dataset.height,
                    "exif_bytes": b"", "exif_tags": [], "exif_ifd_tags": [],
                    "interop_tags": [], "gps_tags": [], "gps_decimal": None,
                    "orientation": None, "icc_profile": b"", "xmp_bytes": b"",
                    "dpi": None, "tiff_tags": [],
                    "container_info": {"gdal_metadata_domains": domains,
                                       "metadata_fallback": str(exc),
                                       "tifffile_fallback": str(tifffile_exc),
                                       "embedded_camera_metadata_verified": False},
                }

def _read_pillow_metadata(path: Path) -> dict[str, Any]:
    """Read embedded EXIF/GPS, ICC and XMP metadata without modifying the source image."""
    try:
        from PIL import ExifTags, Image
    except ImportError as exc:
        raise ExportError("Pillow is required to create metadata-preserving annotated images.") from exc

    with Image.open(path) as image:
        exif = image.getexif()
        exif_bytes = exif.tobytes() if exif else b""
        tags: list[dict[str, Any]] = []
        for tag_id, value in sorted(exif.items(), key=lambda item: int(item[0])):
            tags.append({"tag_id": int(tag_id), "tag_name": ExifTags.TAGS.get(int(tag_id), f"Unknown_{tag_id}"),
                         "value": _metadata_json_value(value)})
        # Pillow exposes the main TIFF/EXIF IFD separately from ExifIFD,
        # InteropIFD and GPSIFD. Preserve all of them in both the rendered copy
        # where the format supports it and the metadata inventory sidecar.
        def read_ifd(tag_id: int) -> dict[str, Any]:
            if not exif:
                return {}
            try:
                return dict(exif.get_ifd(tag_id) or {})
            except Exception:
                return {}

        exif_ifd = read_ifd(34665)
        interop_ifd = {}
        try:
            interop_pointer = exif_ifd.get(40965)
            if interop_pointer is not None:
                interop_ifd = read_ifd(40965)
        except Exception:
            interop_ifd = {}
        gps_ifd = read_ifd(34853)

        def tag_inventory(values: dict[str, Any], names: dict[int, str]) -> list[dict[str, Any]]:
            return [
                {"tag_id": int(tag_id), "tag_name": names.get(int(tag_id), f"Unknown_{tag_id}"),
                 "value": _metadata_json_value(value)}
                for tag_id, value in sorted(values.items(), key=lambda item: int(item[0]))
            ]

        exif_ifd_tags = tag_inventory(exif_ifd, getattr(ExifTags, "TAGS", {}))
        interop_tags = tag_inventory(interop_ifd, getattr(ExifTags, "TAGS", {}))
        gps_tags = tag_inventory(gps_ifd, getattr(ExifTags, "GPSTAGS", {}))
        xmp_value = image.info.get("xmp", image.info.get("XML:com.adobe.xmp"))
        if isinstance(xmp_value, str):
            xmp_bytes = xmp_value.encode("utf-8")
        elif isinstance(xmp_value, bytes):
            xmp_bytes = xmp_value
        else:
            xmp_bytes = b""
        icc_profile = image.info.get("icc_profile")
        if not isinstance(icc_profile, bytes):
            icc_profile = b""
        dpi = image.info.get("dpi")
        orientation = exif.get(274) if exif else None

        # Non-EXIF TIFF tags and harmless container metadata are retained in
        # the inventory even when a rendered PNG/JPEG cannot represent them.
        tiff_tags: list[dict[str, Any]] = []
        tag_v2 = getattr(image, "tag_v2", None)
        if tag_v2 is not None:
            try:
                tiff_tags = tag_inventory(dict(tag_v2.items()), getattr(ExifTags, "TAGS", {}))
            except Exception:
                tiff_tags = []
        container_info = {
            str(key): _metadata_json_value(value)
            for key, value in sorted(image.info.items(), key=lambda item: str(item[0]))
            if str(key).casefold() not in {"exif", "icc_profile", "xmp", "xml:com.adobe.xmp"}
        }
        return {
            "exif_bytes": exif_bytes,
            "exif_tag_count": len(tags),
            "exif_tags": tags,
            "exif_ifd_tags": exif_ifd_tags,
            "interop_tags": interop_tags,
            "gps_tag_count": len(gps_tags),
            "gps_tags": gps_tags,
            "gps_decimal": _gps_decimal(gps_ifd) if gps_ifd else None,
            "orientation": int(orientation) if orientation is not None else None,
            "icc_profile": icc_profile,
            "xmp_bytes": xmp_bytes,
            "dpi": dpi,
            "tiff_tags": tiff_tags,
            "container_info": container_info,
            "format": image.format,
            "mode": image.mode,
            "width": int(image.width),
            "height": int(image.height),
        }

def _fit_exif_for_jpeg_segment(
    exif_bytes: bytes,
    *,
    max_payload: int = 65_533,
) -> tuple[bytes, bool, set[int]]:
    """Ensure an EXIF APP1 payload fits inside the 65,533-byte JPEG metadata segment limit.

    Normal EXIF payloads are returned byte-for-byte unchanged. Oversized camera EXIF blocks
    (common on DJI/FLIR R-JPEGs with huge MakerNote/thumbnail blobs) are compacted while
    strictly preserving GPS IFD (34853) and standard camera tags.
    Returns (app1_payload_with_exif_header, was_trimmed, dropped_tag_ids).
    """
    if not exif_bytes:
        return b"", False, set()
    raw_payload = exif_bytes if exif_bytes.startswith(b"Exif\x00\x00") else b"Exif\x00\x00" + exif_bytes
    if len(raw_payload) <= max_payload:
        return raw_payload, False, set()

    from PIL import Image

    src_exif = Image.Exif()
    try:
        src_exif.load(raw_payload)
    except Exception:
        # Unparseable oversized EXIF blob: omit cleanly rather than crashing export.
        logging.getLogger(__name__).warning("Oversized unparseable EXIF (%d bytes) omitted for JPEG segment compliance.", len(raw_payload))
        return b"", True, set()

    def _build_subset(*, drop_tags: set[int], max_blob_bytes: int | None, essential_only: bool) -> tuple[bytes, set[int]]:
        essential_main = {270, 271, 272, 274, 282, 283, 296, 305, 306, 315}
        essential_exif = {33434, 33437, 34855, 36864, 36867, 36868, 37377, 37378, 37386, 40961, 40962, 40963, 41989, 42035, 42036}
        out = Image.Exif()
        dropped: set[int] = set()

        def _val_size(val: Any) -> int:
            if isinstance(val, (bytes, bytearray)):
                return len(val)
            if isinstance(val, str):
                return len(val.encode("utf-8", errors="replace"))
            return 0

        for tag_id, val in src_exif.items():
            tid = int(tag_id)
            if tid in {34665, 34853, 40965}:
                continue
            if tid in drop_tags or (essential_only and tid not in essential_main) or (max_blob_bytes is not None and _val_size(val) > max_blob_bytes):
                dropped.add(tid)
                continue
            out[tid] = val

        # Preserve InteropIFD (40965) properly nested inside ExifIFD (34665), NOT at root IFD0!
        cleaned_interop: dict[int, Any] = {}
        try:
            raw_interop = dict(src_exif.get_ifd(40965) or {})
        except Exception:
            raw_interop = {}
        for i_tid, i_val in raw_interop.items():
            itid = int(i_tid)
            if itid in drop_tags or (max_blob_bytes is not None and _val_size(i_val) > max_blob_bytes):
                dropped.add(itid)
                continue
            cleaned_interop[itid] = i_val

        for sub_ifd_id in (34665, 34853):
            try:
                sub = dict(src_exif.get_ifd(sub_ifd_id) or {})
            except Exception:
                sub = {}
            if not sub and not (sub_ifd_id == 34665 and cleaned_interop):
                continue
            cleaned_sub: dict[int, Any] = {}
            for s_tid, s_val in sub.items():
                stid = int(s_tid)
                if sub_ifd_id == 34853:
                    # NEVER drop GPS IFD tags!
                    cleaned_sub[stid] = s_val
                    continue
                if stid == 40965 and sub_ifd_id == 34665:
                    continue
                if stid in drop_tags or (essential_only and sub_ifd_id == 34665 and stid not in essential_exif) or (max_blob_bytes is not None and _val_size(s_val) > max_blob_bytes):
                    dropped.add(stid)
                    continue
                cleaned_sub[stid] = s_val
            if sub_ifd_id == 34665 and cleaned_interop:
                cleaned_sub[40965] = cleaned_interop
            if cleaned_sub:
                out[sub_ifd_id] = cleaned_sub

        raw_out = out.tobytes()
        payload_out = raw_out if raw_out.startswith(b"Exif\x00\x00") else b"Exif\x00\x00" + raw_out
        return payload_out, dropped

    # Stage 1: Re-serialize without IFD1 thumbnail (frequently >30 KiB on DJI/FLIR cameras)
    cand1, drop1 = _build_subset(drop_tags=set(), max_blob_bytes=None, essential_only=False)
    if len(cand1) <= max_payload:
        return cand1, True, drop1

    # Stage 2: Drop bulky vendor MakerNote (37500), UserComment (37510), PrintIM (50341), and >4 KiB non-GPS blobs
    cand2, drop2 = _build_subset(drop_tags={37500, 37510, 50341, 700, 34377, 37724}, max_blob_bytes=4096, essential_only=False)
    if len(cand2) <= max_payload:
        return cand2, True, drop2

    # Stage 3: Preserve 100% of GPS IFD + core camera identity/exposure tags
    cand3, drop3 = _build_subset(drop_tags={37500, 37510, 50341, 700, 34377, 37724}, max_blob_bytes=1024, essential_only=True)
    if len(cand3) <= max_payload:
        return cand3, True, drop3

    return b"", True, drop3
