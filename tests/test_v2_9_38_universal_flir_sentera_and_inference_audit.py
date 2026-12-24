"""Regression tests for v2.9.38: zero-flyr universal FLIR FFF/APP1/PNG/TIFF/TLinear radiometry, cross-checked Sentera 6X Thermal centi-Kelvin & multispectral rejection, and line-by-line inference runtime hardening."""
from __future__ import annotations

import io
import math
import struct
from pathlib import Path
import numpy as np
from PIL import Image


def _build_synthetic_flir_fff_bytes(
    raw_u16: np.ndarray,
    *,
    big_endian: bool = False,
    use_byteswapped_png: bool = False,
    wrap_in_chunked_jpeg_app1: bool = True,
    r1: float = 16528.178,
    b: float = 1427.5,
    f: float = 1.0,
    o: int = -1307,
    r2: float = 0.012258549,
    emissivity: float = 0.96,
) -> bytes:
    ep = ">" if big_endian else "<"
    h, w = raw_u16.shape

    # Build CameraInfo record (0x0340 bytes)
    cam = bytearray(0x0340)
    struct.pack_into(ep + "H", cam, 0x0000, 2)
    struct.pack_into(ep + "f", cam, 0x0020, emissivity)
    struct.pack_into(ep + "f", cam, 0x0024, 1.0)       # ObjectDistance (m)
    struct.pack_into(ep + "f", cam, 0x0028, 293.15)    # ReflectedApparentTemperature (K)
    struct.pack_into(ep + "f", cam, 0x002C, 293.15)    # AtmosphericTemperature (K)
    struct.pack_into(ep + "f", cam, 0x0030, 293.15)    # IRWindowTemperature (K)
    struct.pack_into(ep + "f", cam, 0x0034, 1.0)       # IRWindowTransmission
    struct.pack_into(ep + "f", cam, 0x003C, 0.50)      # RelativeHumidity
    struct.pack_into(ep + "f", cam, 0x0058, r1)
    struct.pack_into(ep + "f", cam, 0x005C, b)
    struct.pack_into(ep + "f", cam, 0x0060, f)
    struct.pack_into(ep + "f", cam, 0x0070, 0.006569)
    struct.pack_into(ep + "f", cam, 0x0074, 0.01262)
    struct.pack_into(ep + "f", cam, 0x0078, -0.002276)
    struct.pack_into(ep + "f", cam, 0x007C, -0.00667)
    struct.pack_into(ep + "f", cam, 0x0080, 1.9)
    cam[0x00D4:0x00E4] = b"FLIR Vue Pro R\x00\x00"
    struct.pack_into(ep + "i", cam, 0x0308, o)
    struct.pack_into(ep + "f", cam, 0x030C, r2)
    struct.pack_into(ep + "i", cam, 0x0338, int(np.median(raw_u16)))

    # Build RawData record (32-byte subheader + payload)
    raw_hdr = bytearray(32)
    struct.pack_into(ep + "HHH", raw_hdr, 0, 2, w, h)
    if use_byteswapped_png:
        # Simulate FLIR little-endian PNG bug: write byte-swapped uint16 into 16-bit PNG
        swapped = raw_u16.astype(np.uint16).byteswap()
        buf = io.BytesIO()
        Image.fromarray(swapped).save(buf, format="PNG")
        payload = buf.getvalue()
    else:
        payload = raw_u16.astype(ep + "u2").tobytes()
    raw_rec = bytes(raw_hdr) + payload

    # FFF header (64 bytes) + 2 index entries (2 * 32 = 64 bytes)
    fff_hdr = bytearray(64)
    fff_hdr[0:4] = b"FFF\x00"
    dir_off = 64
    struct.pack_into(ep + "II", fff_hdr, 24, dir_off, 2)

    cam_off = 128
    raw_off = cam_off + len(cam)
    idx_table = bytearray(64)
    struct.pack_into(ep + "HHIIII", idx_table, 0, 0x0020, 0, 100, 1, cam_off, len(cam))
    struct.pack_into(ep + "HHIIII", idx_table, 32, 0x0001, 0, 100, 2, raw_off, len(raw_rec))
    fff_bytes = bytes(fff_hdr) + bytes(idx_table) + bytes(cam) + raw_rec
    if not wrap_in_chunked_jpeg_app1:
        return fff_bytes

    # Split FFF across 3 JPEG APP1 ("FLIR\x00\x01") segments around a minimal visual JPEG
    vis_buf = io.BytesIO()
    Image.new("RGB", (w * 2, h * 2), (120, 90, 60)).save(vis_buf, format="JPEG")
    vis_jpeg = vis_buf.getvalue()
    c_size = max(64, (len(fff_bytes) + 2) // 3)
    slices = [fff_bytes[i : i + c_size] for i in range(0, len(fff_bytes), c_size)]
    app1_segs = bytearray()
    for idx_s, sl in enumerate(slices):
        body = b"FLIR\x00\x01" + bytes([idx_s, len(slices) - 1]) + sl
        app1_segs += b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body
    return vis_jpeg[:2] + bytes(app1_segs) + vis_jpeg[2:]


def test_universal_flir_rjpeg_byteswapped_png_bigendian_fff_and_tlinear(tmp_path: Path) -> None:
    from thermoai.radiometry import extract_celsius_map, measure_raw_frame_temperatures

    # Compute exact inverse-Planck raw ADU counts for a 35.0°C panel background and a 68.5°C hotspot (emissivity=1.0 for exact check)
    r1, b, f, o, r2 = 16528.178, 1427.5, 1.0, -1307, 0.012258549
    def c_to_adu(tc: float) -> int:
        tk = tc + 273.15
        return int(round(r1 / (r2 * (math.exp(b / tk) - f)) - o))

    raw = np.full((64, 80), c_to_adu(35.0), dtype=np.uint16)
    raw[20:36, 30:46] = c_to_adu(68.5)

    # 1. Chunked R-JPEG with byte-swapped 16-bit PNG thermal payload + 2x visual JPEG resolution (160x128 visual vs 80x64 thermal)
    rjpeg_png = tmp_path / "flir_vue_pro_byteswapped.jpg"
    rjpeg_png.write_bytes(_build_synthetic_flir_fff_bytes(raw, use_byteswapped_png=True, emissivity=1.0))
    res_png = extract_celsius_map(rjpeg_png)
    assert res_png is not None
    c_map, state = res_png
    assert state == "radiometric_calibrated"
    assert c_map.shape == (64, 80)
    assert abs(float(np.nanmedian(c_map)) - 35.0) < 0.35
    assert abs(float(np.nanmax(c_map)) - 68.5) < 0.35

    # Verify dual-resolution R-JPEG coordinate scaling in measure_raw_frame_temperatures (visual 160x128 -> thermal 80x64)
    tm = measure_raw_frame_temperatures(
        rjpeg_png,
        [{"class_index": "1", "polygon_px": [[60.0, 40.0], [92.0, 40.0], [92.0, 72.0], [60.0, 72.0]]}],
    )
    assert len(tm) == 1 and tm[0].get("t_max_c") is not None
    assert abs(float(tm[0]["t_max_c"]) - 68.5) < 0.6
    assert abs(float(tm[0]["t_min_c"]) - 35.0) < 0.6

    # 2. Big-endian legacy FLIR standalone .fff file
    fff_be = tmp_path / "legacy_thermacam.fff"
    fff_be.write_bytes(_build_synthetic_flir_fff_bytes(raw, big_endian=True, wrap_in_chunked_jpeg_app1=False, emissivity=1.0))
    res_be = extract_celsius_map(fff_be)
    assert res_be is not None
    assert abs(float(np.nanmax(res_be[0])) - 68.5) < 0.35

    # 3. FLIR Boson / Hadron TLinear 0.04 K 16-bit TIFF (`DN * 0.04 - 273.15`)
    boson_dn = np.full((48, 64), int(round((42.0 + 273.15) / 0.04)), dtype=np.uint16)
    boson_tif = tmp_path / "flir_boson_004k.tiff"
    Image.fromarray(boson_dn).save(boson_tif, description="FLIR Boson TLinear")
    res_boson = extract_celsius_map(boson_tif)
    assert res_boson is not None
    assert abs(float(np.nanmedian(res_boson[0])) - 42.0) < 0.15


def test_sentera_6x_thermal_centikelvin_arcing_coldsky_kelvin_float_and_multispectral_rejection(tmp_path: Path) -> None:
    from thermoai.radiometry import extract_celsius_map

    # 1. Standard Sentera 6X Thermal 16-bit Centi-Kelvin (`DN / 100.0 - 273.15`) with cold winter sky (-48°C) & >260°C arcing hotspot
    ck = np.full((64, 64), int(round((-48.0 + 273.15) * 100.0)), dtype=np.uint16)  # >50% cold sky!
    ck[24:48, 24:48] = int(round((38.4 + 273.15) * 100.0))
    ck[30:35, 30:35] = int(round((275.0 + 273.15) * 100.0))  # 275°C severe arc hotspot
    sentera_tif = tmp_path / "sentera_6x_lwir.tif"
    Image.fromarray(ck).save(sentera_tif, description="Sentera 6X Thermal Pro BandName=LWIR")
    res_ck = extract_celsius_map(sentera_tif)
    assert res_ck is not None
    arr_ck, _ = res_ck
    assert abs(float(arr_ck[10, 10]) - (-48.0)) < 0.1
    assert abs(float(arr_ck[40, 40]) - 38.4) < 0.1
    assert abs(float(arr_ck[32, 32]) - 275.0) < 0.1

    # 2. Sentera 6X Multispectral reflectance band (`BandName="RedEdge"`, uint16 values ~8200) MUST NOT fabricate fake 0.04K temperatures!
    refl_dn = np.full((64, 64), 8200, dtype=np.uint16)
    sentera_rededge = tmp_path / "sentera_6x_rededge.tif"
    Image.fromarray(refl_dn).save(sentera_rededge, description='Sentera 6X BandName="RedEdge"')
    assert extract_celsius_map(sentera_rededge) is None

    # 3. Float32 Kelvin TIFF (315.15 K = 42.0°C) vs Float32 Celsius TIFF (42.0°C)
    kelvin_f32 = np.full((48, 48), 315.15, dtype=np.float32)
    kelvin_f32[10:20, 10:20] = 335.15
    k_tif = tmp_path / "float_kelvin.tif"
    Image.fromarray(kelvin_f32, mode="F").save(k_tif)
    res_k = extract_celsius_map(k_tif)
    assert res_k is not None
    assert abs(float(np.nanmin(res_k[0])) - 42.0) < 0.1
    assert abs(float(np.nanmax(res_k[0])) - 62.0) < 0.1


def test_inference_audit_bugfixes_stitching_pass2_dedup_and_standalone_multiview(tmp_path: Path) -> None:
    from thermoai.defect_stitching import stitch_tile_spanning_detections
    from thermoai.hybrid_pipeline import run_pass2_and_triangulation
    from thermoai.inference import AssetInferenceResult, _verify_standalone_raw_multiview
    from thermoai.obb import OBBDetection

    # Bugfix #1: 3-fragment combiner_box_offline where index 0 is a stubby 90°-flipped corner cap (68x38) and 1, 2 are vertical trunks
    cap_0 = OBBDetection(((800.0, 986.0), (868.0, 986.0), (868.0, 1024.0), (800.0, 1024.0)), 0.88, 33, source_id="t_top")
    trunk_1 = OBBDetection(((800.0, 1023.0), (868.0, 1023.0), (868.0, 1600.0), (800.0, 1600.0)), 0.92, 33, source_id="t_mid")
    trunk_2 = OBBDetection(((800.0, 1599.0), (868.0, 1599.0), (868.0, 2120.0), (800.0, 2120.0)), 0.90, 33, source_id="t_bot")
    stitched = stitch_tile_spanning_detections([cap_0, trunk_1, trunk_2])
    assert len(stitched) == 1
    assert stitched[0].stitched_fragment_count == 3

    # Bugfix #2 & #3: Overlapping Pass-2 candidates deduplicate against each other even when Pass 1 is empty,
    # and layout container boxes (class 0 = table) returned during crop re-send do NOT falsely confirm a hotspot!
    p2_a = OBBDetection(((50.0, 50.0), (75.0, 50.0), (75.0, 80.0), (50.0, 80.0)), 0.21, 1, source_detection_id="p2a", source_frame_id="f1", delta_t_c=5.5)
    p2_b_dup = OBBDetection(((51.0, 51.0), (76.0, 51.0), (76.0, 81.0), (51.0, 81.0)), 0.18, 1, source_detection_id="p2b", source_frame_id="f1", delta_t_c=5.1)
    reg_frames = [
        {"image": str(tmp_path / "f1.jpg"), "width": 640, "height": 512, "homography": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]},
        {"image": str(tmp_path / "f2.jpg"), "width": 640, "height": 512, "homography": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]},
        {"image": str(tmp_path / "f3.jpg"), "width": 640, "height": 512, "homography": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]},
    ]

    def resend_only_table_container(_img: str, _poly: list[list[float]], _floor: float):
        # Unrelated table layout box (class_index=0) above pass2_conf_floor
        return [OBBDetection(((10.0, 10.0), (200.0, 10.0), (200.0, 200.0), (10.0, 200.0)), 0.45, 0)]

    out_dets, triage_map, summary = run_pass2_and_triangulation(
        primary_detections=[],
        pass2_candidates=[p2_a, p2_b_dup],
        registered_frames=reg_frames,
        raw_results_by_path={},
        conf_thresh=0.25,
        pass2_conf_floor=0.12,
        pass2_min_delta_t_c=2.5,
        redetect_crop_fn=resend_only_table_container,
    )
    assert len(out_dets) == 1, f"Expected duplicate Pass-2 candidate to be suppressed, got {len(out_dets)}"
    assert out_dets[0].consensus_frame_count == 1
    assert triage_map["p2a"] == "needs_review"

    # Bugfix #5: Standalone single-image batch with multi_view_verification=True must filter out < conf_thresh noise!
    low_noise = OBBDetection(((10.0, 10.0), (30.0, 10.0), (30.0, 30.0), (10.0, 30.0)), 0.14, 1)
    high_real = OBBDetection(((80.0, 80.0), (110.0, 80.0), (110.0, 110.0), (80.0, 110.0)), 0.78, 1)
    single_res = AssetInferenceResult(
        asset_path=str(tmp_path / "single.jpg"),
        coordinate_space="image_pixels",
        status="needs_review",
        detections=(low_noise, high_real),
    )
    cleaned_single, _ = _verify_standalone_raw_multiview([single_res], conf_thresh=0.25, minimum_frames=3)
    assert len(cleaned_single[0].detections) == 1
    assert cleaned_single[0].detections[0] == high_real
