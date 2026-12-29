"""Regression guards for v2.9.68.18 (cp0136) — WEB-03 Route Parity, WEB-04 Copilot Banner, WEB-05 Timers, Core Atomic I/O & RAD-01."""
from __future__ import annotations

import json
import re
from pathlib import Path

from thermoai.core import (
    atomic_write_bytes,
    atomic_write_json,
    sha256_bytes,
    sha256_file,
    utc_now_iso,
    utc_today_iso,
)
from thermoai.radiometry import (
    IEC_62446_SEVERITY_3_DELTA_T_C,
    classify_iec_62446_severity,
    verify_radiometric_band_metadata,
)


def test_web03_zero_unmatched_ui_api_routes_across_all_routers() -> None:
    repo = Path(__file__).resolve().parents[1]
    backend_routes: set[str] = set()
    for py_file in sorted((repo / "thermoai").rglob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        prefs = re.findall(r'APIRouter\([^)]*prefix\s*=\s*["\']([^"\']+)["\']', src)
        pref = prefs[0] if prefs else ""
        for m in re.finditer(r'@(?:app|router)\.(?:get|post|put|patch|delete|options|head)\(\s*["\']([^"\']+)["\']', src):
            rt = m.group(1)
            backend_routes.add(rt)
            if pref and not rt.startswith(pref):
                backend_routes.add(pref.rstrip("/") + "/" + rt.lstrip("/"))

    route_res = [re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", r) + "$") for r in backend_routes]
    html = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    ui_paths = sorted(set(re.findall(r'["\'](/api/v1/[A-Za-z0-9_./-]+)["\']', html)))
    unmatched = []
    for up in ui_paths:
        clean = up.rstrip("/")
        if any(rx.match(clean) for rx in route_res):
            continue
        if up.endswith("/") and any(r.startswith(up) for r in backend_routes):
            continue
        unmatched.append(up)
    assert unmatched == [], f"WEB-03 unmatched UI route literals: {unmatched}"


def test_web04_web05_copilot_banner_visibility_gated_timers_and_zero_missing_css() -> None:
    repo = Path(__file__).resolve().parents[1]
    html = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")

    # WEB-04: Copilot banner displays 20 RPD default, rolling RPM, and model_used
    assert "gemini_helium_rpd_limit ?? 20" in html
    assert "gemini_helium_rpm_remaining" in html
    assert "gemini_flash_lite_rpm_remaining" in html
    assert "copilotState.latest_decision.model_used" in html

    # WEB-05: Every setInterval loop in index.html is gated by isTabVisible()
    assert "function isTabVisible()" in html
    assert 'document.visibilityState !== "hidden"' in html
    lines = html.splitlines()
    ungated = []
    for idx, ln in enumerate(lines, 1):
        if "setInterval(" in ln:
            window = "\n".join(lines[idx - 1 : min(len(lines), idx + 3)])
            if "isTabVisible()" not in window:
                ungated.append((idx, ln.strip()))
    assert ungated == [], f"WEB-05 ungated setInterval loops: {ungated}"

    # Zero missing CSS classes across entire 38k-line bundle
    style_start = html.index("<style")
    css_pat = re.compile(r"\.((?:\\[0-9a-fA-F]{1,6}\s?|\\.|[A-Za-z0-9_-])+)")
    unesc_pat = re.compile(r"\\(.)")
    defined = {unesc_pat.sub(r"\1", m.group(1)) for m in css_pat.finditer(html[style_start:])}
    js_text = html[html.index("// src/lib/api.ts") : style_start]
    cls_pat = re.compile(r"className\s*:\s*['\"]([^'\"]+)['\"]")
    missing = {tok for cm in cls_pat.finditer(js_text) for tok in cm.group(1).split() if tok not in defined}
    assert sorted(missing) == []


def test_core_atomic_io_hashing_time_and_rad01_radiometric_guards(tmp_path: Path) -> None:
    # Core atomic write, symlink rejection, hashing & UTC helpers
    target = tmp_path / "state.json"
    atomic_write_json(target, {"ok": True, "v": 1})
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True, "v": 1}
    assert sha256_file(target) == sha256_bytes(target.read_bytes())
    assert len(utc_today_iso()) == 10 and "T" in utc_now_iso()

    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"KEEP")
    link_dest = tmp_path / "linked.json"
    link_dest.symlink_to(outside)
    blocked = False
    try:
        atomic_write_bytes(link_dest, b"OVERWRITE")
    except PermissionError:
        blocked = True
    assert blocked is True and outside.read_bytes() == b"KEEP"

    # RAD-01: 8-bit RGB rejected, float32 single-band accepted, uint16 requires thermal tag
    v_rgb = verify_radiometric_band_metadata("uint8", {}, band_count=3)
    assert v_rgb["radiometric"] is False and v_rgb["measurement_state"] == "relative_only"

    v_f32 = verify_radiometric_band_metadata("float32", {}, band_count=1)
    assert v_f32["radiometric"] is True and v_f32["measurement_state"] == "radiometric_calibrated"

    v_u16_raw = verify_radiometric_band_metadata("uint16", {}, band_count=1)
    assert v_u16_raw["radiometric"] is False and v_u16_raw["measurement_state"] == "raw_dn"

    v_u16_cal = verify_radiometric_band_metadata("uint16", {"thermal_scale": "0.04"}, band_count=1)
    assert v_u16_cal["radiometric"] is True and v_u16_cal["measurement_state"] == "radiometric_calibrated"

    # IEC 62446 Severity 3 auto-escalation above 40 C
    assert IEC_62446_SEVERITY_3_DELTA_T_C == 40.0
    assert classify_iec_62446_severity(12.5, base_severity=2) == 2
    assert classify_iec_62446_severity(40.0, base_severity=2) == 2
    assert classify_iec_62446_severity(40.1, base_severity=1) == 3
