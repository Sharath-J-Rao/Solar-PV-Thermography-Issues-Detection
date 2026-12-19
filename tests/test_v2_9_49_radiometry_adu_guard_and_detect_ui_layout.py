"""Regression tests for SolarPV v2.9.59:
- Untagged 14-bit/16-bit raw Planck ADU counts (~6,199..6,569 or ~24,795..26,275) are NEVER misconverted
  into bogus sub-zero temperatures (-25.2°C .. -10.4°C) while explicit Sentera/winter centi-Kelvin & XMP Planck work
- Pure-Python XMP Planck tag + 16-bit TIFF temperature extraction without external exiftool
- Detect & Review UI layout fixes: <main> min-height:0 containment, single-row nowrap #detQuickReviewHud,
  collapsible <details> around #defectGuidance, and _hasSuspiciousUncalibratedNegativeTemp guard.
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image


def test_raw_planck_adu_counts_do_not_produce_bogus_subzero_celsius_while_valid_tlinear_works(tmp_path: Path) -> None:
    from thermoai import __version__
    from thermoai.flir_radiometry import _extract_exif_or_xmp_planck_celsius, extract_tiff_or_sentera_celsius
    from thermoai.radiometry import _convert_raster_window_to_celsius, measure_raw_frame_temperatures

    assert __version__ == "2.9.59"

    # 1. Raw 14-bit Planck ADU TIFF (~6,199 background, ~6,569 hotspot -> previously -25.2°C and -10.4°C!)
    adu_14 = np.full((64, 64), 6199, dtype=np.uint16)
    adu_14[20:40, 20:40] = 6569
    raw_14_tif = tmp_path / "uncalibrated_14bit_adu.tif"
    Image.fromarray(adu_14, mode="I;16").save(raw_14_tif)

    assert extract_tiff_or_sentera_celsius(raw_14_tif) is None
    assert _convert_raster_window_to_celsius(adu_14) is None
    tm_uncal = measure_raw_frame_temperatures(raw_14_tif, [{"class_index": 1, "polygon": [[20, 20], [40, 20], [40, 40], [20, 40]]}])
    assert tm_uncal == [{}]

    # 2. Raw 16-bit uncalibrated sensor counts (~24,795 background, ~26,275 hotspot -> previously -25.2°C and -10.4°C!)
    adu_16 = np.full((64, 64), 24795, dtype=np.uint16)
    adu_16[20:40, 20:40] = 26275
    raw_16_tif = tmp_path / "uncalibrated_16bit_adu.tif"
    Image.fromarray(adu_16, mode="I;16").save(raw_16_tif)
    assert extract_tiff_or_sentera_celsius(raw_16_tif) is None
    assert _convert_raster_window_to_celsius(adu_16) is None

    # 3. Genuine outdoor 0.01K Centi-Kelvin (31815 = 45.0°C background, 33315 = 60.0°C hotspot) still works!
    ck_sunny = np.full((64, 64), 31815, dtype=np.uint16)
    ck_sunny[20:40, 20:40] = 33315
    ck_tif = tmp_path / "sunny_centikelvin.tif"
    Image.fromarray(ck_sunny, mode="I;16").save(ck_tif)
    c_sunny = extract_tiff_or_sentera_celsius(ck_tif)
    assert c_sunny is not None
    assert 44.5 <= float(np.nanmedian(c_sunny)) <= 45.5
    assert 59.5 <= float(np.nanmax(c_sunny)) <= 60.5

    # 4. Explicit Sentera winter Centi-Kelvin (-15°C = 25815 cK) with unit/tag still works!
    ck_winter = np.full((32, 32), 25815, dtype=np.uint16)
    c_win = _convert_raster_window_to_celsius(ck_winter, unit="centikelvin", tags_low="camera=sentera 6x thermal")
    assert c_win is not None and abs(float(np.nanmedian(c_win)) - (-15.0)) < 0.2

    # 5. Pure-Python XMP Planck tag extraction converts raw 14-bit ADU accurately without exiftool!
    r1, b, f, o, r2 = 16528.178, 1427.5, 1.0, -1307.0, 0.012258549
    adu_42c = int(round(r1 / (r2 * (np.exp(b / (42.0 + 273.15)) - f)) - o))
    adu_58c = int(round(r1 / (r2 * (np.exp(b / (58.0 + 273.15)) - f)) - o))
    planck_counts = np.full((48, 48), adu_42c, dtype=np.uint16)
    planck_counts[16:32, 16:32] = adu_58c
    xmp_blob = (
        f'<rdf:Description flir:PlanckR1="{r1}" flir:PlanckB="{b}" flir:PlanckF="{f}" '
        f'flir:PlanckO="{o}" flir:PlanckR2="{r2}" flir:Emissivity="1.0" flir:ObjectDistance="0.0"/>'
    ).encode("utf-8")
    c_planck = _extract_exif_or_xmp_planck_celsius(xmp_blob, raw_counts_override=planck_counts)
    assert c_planck is not None
    assert 41.5 <= float(np.nanmedian(c_planck)) <= 42.5
    assert 57.5 <= float(np.nanmax(c_planck)) <= 58.5


def test_detect_review_ui_viewport_containment_hud_nowrap_and_option2_layer_debloat() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "main{min-height:0;min-width:0;overflow:hidden;display:flex;flex-direction:column}" in html
    assert "flex-wrap:nowrap" in html
    assert "function _hasSuspiciousUncalibratedNegativeTemp(d)" in html
    assert '<summary style="font-size:11.5px;padding:5px 8px">PDF field reference (advisory)</summary>' in html

    inf_src = (root / "thermoai/inference.py").read_text(encoding="utf-8")
    assert "detail_only=(mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK)" in inf_src
    assert "detail_only=(mode == InferenceMode.ORTHOMOSAIC_WITH_RAW_FALLBACK and not unmapped_here)" in inf_src
