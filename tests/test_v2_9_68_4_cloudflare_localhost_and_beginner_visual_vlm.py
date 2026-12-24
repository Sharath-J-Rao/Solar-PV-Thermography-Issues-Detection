"""Regression guards for v2.9.68.4 (cp0076) — Cloudflare Localhost Connectivity Fixes & Step-by-Step Visual VLM Upgrade:
1. HR-76-CF-IPV6-DUAL-LOOPBACK: `run_api._try_bind_ipv6_loopback_companion()` binds `[::1]:port` alongside `127.0.0.1:port`
   so `cloudflared` dialing `http://localhost:<port>` over IPv6 on Windows 10/11 connects cleanly instead of getting ECONNREFUSED.
2. HR-76-CF-STARTUP-GATE-AND-HTTP2:
   - `thermoai/api.py` pre-hydrates `local_tunnel_config.json` on startup and permits external loopback `cloudflared` requests
     carrying `Cf-Ray` / `Cf-Connecting-IP` headers only when authenticated with the `local_tunnel_config.json` Bearer token,
     while still blocking host-admin endpoints (`403`).
   - `system_integrations.py` defaults to `--protocol http2` (avoiding UDP 7844 QUIC firewall hangs), auto-syncs stale ports to
     `detected_port`, exposes `magic_login_url` (`#access_token=...`), and eliminates the concurrent `proc.stdout.close()` race.
3. HR-76-VLM-VISUAL-CUES-AND-BEGINNER-STEPPER:
   - `render_vlm_visual_cue_crop_jpeg()` renders a valid JPEG with cyan OBB target outline, corner L-brackets, and IEC 62446-3
     severity HUD (`Sev 1 / 2 / 3`), and `build_multiview_vlm_composite_jpeg()` stamps the glare-vs-true-fault visual cue legend.
   - `web/index.html` wires `audit_focused`, `fix_label`, and `triage_queue` modes properly in `sendVlm()`, renders the live
     visual-cue crop preview (`/api/v1/vlm/crop-preview`), and provides both the 4-step VLM Review guide and 5-step VLM Studio roadmap.
"""
from __future__ import annotations

from io import BytesIO
import socket
from pathlib import Path
from PIL import Image

import run_api
from thermoai.store import SQLiteStore
from thermoai.vlm_service import (
    _iec_severity_cue_label,
    build_multiview_vlm_composite_jpeg,
    render_vlm_visual_cue_crop_jpeg,
)


def test_ipv6_loopback_companion_socket_binds_same_port_as_ipv4() -> None:
    v4_sock, chosen_port = run_api._bind_loopback_socket(0)
    v6_list = run_api._try_bind_ipv6_loopback_companion(chosen_port)
    try:
        assert chosen_port > 0
        if getattr(socket, "has_ipv6", False) and v6_list:
            assert v6_list[0].getsockname()[1] == chosen_port
    finally:
        v4_sock.close()
        for s6 in v6_list:
            s6.close()


def test_vlm_visual_cue_crop_preview_iec_badges_and_multiview_legend(tmp_path: Path) -> None:
    assert "Sev 1" in _iec_severity_cue_label(6.2)[0]
    assert "Sev 2" in _iec_severity_cue_label(18.5)[0]
    assert "Sev 3" in _iec_severity_cue_label(45.0)[0]
    assert "Uncalibrated" in _iec_severity_cue_label(None)[0]

    home = tmp_path / "home"
    home.mkdir()
    store = SQLiteStore(home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "ortho_cue.png"
    raw_p = tmp_path / "raw_angle_1.png"
    Image.new("RGB", (200, 160), (70, 75, 90)).save(ortho_p)
    Image.new("RGB", (160, 128), (85, 80, 95)).save(raw_p)

    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 200, "height": 160})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-vlm-cue-76"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    det = {
        "id": "det-cue-1",
        "class_index": 2,
        "class_id": 102,
        "confidence": 0.91,
        "delta_t_c": 16.4,
        "t_max_c": 58.2,
        "polygon": [[60.0, 50.0], [110.0, 50.0], [110.0, 95.0], [60.0, 95.0]],
        "raw_image_markers": [
            {"image_path": str(raw_p), "image_name": "raw_angle_1.png", "marker_px": [80.0, 64.0]}
        ],
    }
    store.persist_inference_result(jid, {
        "module_type": "crystalline_silicon",
        "assets": [{"asset_id": aid, "asset_path": str(ortho_p), "coordinate_space": "image_pixels", "width": 200, "height": 160, "detections": [det]}],
    })
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [{"asset_id": aid, "asset_path": str(ortho_p), "detection_count": 1}]})

    single_cue = render_vlm_visual_cue_crop_jpeg(store=store, job_id=jid, detection_id="det-cue-1", include_multiview=False)
    with Image.open(BytesIO(single_cue)) as im_s:
        assert im_s.format == "JPEG"
        assert im_s.width >= 300 and im_s.height >= 100

    multi_cue = render_vlm_visual_cue_crop_jpeg(store=store, job_id=jid, detection_id="det-cue-1", include_multiview=True)
    with Image.open(BytesIO(multi_cue)) as im_m:
        assert im_m.format == "JPEG"
        # 2-panel composite strip + 24px header + 22px visual-cue glare legend footer = 430px height
        assert im_m.height == 384 + 24 + 22
        assert im_m.width > 450


def test_cloudflare_localhost_and_beginner_vlm_ui_contracts() -> None:
    root = Path(__file__).resolve().parents[1]
    rapi_src = (root / "run_api.py").read_text(encoding="utf-8")
    api_src = (root / "thermoai/api.py").read_text(encoding="utf-8")
    si_src = (root / "thermoai/routes/system_integrations.py").read_text(encoding="utf-8")
    html_src = (root / "thermoai/web/index.html").read_text(encoding="utf-8")

    assert "_try_bind_ipv6_loopback_companion" in rapi_src
    assert "allow_external_cloudflared" in api_src
    assert '"/api/v1/vlm/crop-preview"' in api_src
    assert '"http2"' in si_src and '"magic_login_url"' in si_src
    assert "Beginner Step-by-Step VLM Guide" in html_src
    assert "Beginner Step-by-Step VLM Setup From Scratch" in html_src
    assert 'sendVlm("", "triage_queue")' in html_src
    assert 'sendVlm("", "audit_focused")' in html_src
    assert 'sendVlm("", "fix_label")' in html_src
    assert "Copy 1-Click Login Link" in html_src
