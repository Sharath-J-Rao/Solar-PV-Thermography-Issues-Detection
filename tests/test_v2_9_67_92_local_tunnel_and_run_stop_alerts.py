"""Regression guards for v2.9.67.92 (cp0058):
1. HR-92-LOCAL-TUNNEL: Dedicated Local Desktop Cloudflare Tunnel endpoints, dynamic host/token/HTTPS-origin middleware gate, and compact card below Docker.
2. HR-92-DOCKER-TUNNEL-UPGRADE: Quick + Named Tunnel (TUNNEL_TOKEN) and optional --allowed-mail in Hosted Docker card.
3. HR-92-RUN-STOP-ALERTS: Single-query SQLiteStore.list_recent_job_alerts, deduplicated email_delivery.enqueue_run_stopped + send() formatting, and UI banner/audio/OS/title watcher.
"""
from __future__ import annotations

import json
from pathlib import Path

from thermoai import email_delivery as mail
from thermoai.store import SQLiteStore


def test_store_list_recent_job_alerts_orders_active_then_stopped(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    proj = store.ensure_default_project()
    pid = proj["id"]
    r1 = store.create_run(pid, "training", {})
    r2 = store.create_run(pid, "training", {})
    store.create_job("job-stopped-1", pid, r1, "training", {"run_name": "Run_A-4-1"})
    store.update_job("job-stopped-1", status="completed", phase="completed", message="Training completed.")
    store.create_job("job-active-2", pid, r2, "training", {"run_name": "Run_A-4-2"})
    store.update_job("job-active-2", status="running", phase="training", message="Epoch 2/25", progress={"epoch": 2, "epochs": 25, "run_name": "Run_A-4-2"})

    alerts = store.list_recent_job_alerts(limit=10)
    assert len(alerts) == 2
    assert alerts[0]["job_id"] == "job-active-2"
    assert alerts[0]["status"] == "running"
    assert alerts[0]["run_name"] == "Run_A-4-2"
    assert alerts[1]["job_id"] == "job-stopped-1"
    assert alerts[1]["status"] == "completed"
    assert alerts[1]["run_name"] == "Run_A-4-1"


def test_email_run_stopped_dedup_and_plain_text_payload(tmp_path: Path) -> None:
    k1 = mail.enqueue_run_stopped(tmp_path, "job-42", kind="training", status="failed", run_name="Run_A-4-1", message="CUDA OOM")
    k2 = mail.enqueue_run_stopped(tmp_path, "job-42", kind="training", status="failed", run_name="Run_A-4-1", message="CUDA OOM")
    assert k1 == k2 == "runstop-job-42-failed"
    hist = mail.history(tmp_path)
    assert len(hist) == 1
    assert hist[0]["id"] == k1
    with mail.connect(tmp_path) as db:
        raw = db.execute("SELECT payload FROM deliveries WHERE id=?", (k1,)).fetchone()[0]
    parsed = json.loads(bytes(raw).decode("utf-8"))
    assert parsed["_run_stopped"] is True
    assert parsed["run_name"] == "Run_A-4-1"
    assert parsed["status"] == "failed"


def test_source_contracts_for_local_tunnel_card_and_run_stop_watcher() -> None:
    root = Path(__file__).resolve().parents[1]
    api_src = (root / "thermoai/api.py").read_text(encoding="utf-8")
    si_src = (root / "thermoai/routes/system_integrations.py").read_text(encoding="utf-8")
    html_src = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    run_api_src = (root / "run_api.py").read_text(encoding="utf-8")

    assert "app.state.local_port = int(port)" in run_api_src
    assert "local_tunnel_gate" in api_src
    assert "hmac.compare_digest" in api_src
    assert '"/api/v1/system/local-tunnel"' in si_src
    assert '"/api/v1/system/local-tunnel/start"' in si_src
    assert '"/api/v1/system/local-tunnel/stop"' in si_src
    assert '"/api/v1/system/run-alerts"' in si_src
    assert '"TUNNEL_TOKEN"' in si_src
    assert '"--allowed-mail"' in si_src
    assert 'title: "Local Desktop Cloudflare Tunnel"' in html_src
    assert 'title: "Hosted Docker Server & Cloudflare Tunnel"' in html_src
    assert 'solarpv:auth-required' in html_src
    assert '/api/v1/system/run-alerts?limit=25' in html_src
