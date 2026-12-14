"""Opt-in SMTP delivery with a durable, independent SQLite outbox."""
from __future__ import annotations

import json
import os
import smtplib
import sqlite3
import ssl
import time
import uuid
from contextlib import contextmanager
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from .filesystem import reject_linked_path_components


def enabled() -> bool:
    return os.getenv("SOLARPV_EMAIL_ENABLED", "0") == "1"


@contextmanager
def connect(home: Path):
    path = home / "email_outbox.sqlite3"
    reject_linked_path_components(home, path, label="Email outbox")
    db = sqlite3.connect(path, timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS deliveries (id TEXT PRIMARY KEY, job_id TEXT NOT NULL, payload BLOB, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, next_at REAL NOT NULL, error TEXT)")
    try:
        with db:
            yield db
    finally:
        db.close()


def enqueue(home: Path, job_id: str, result: dict[str, Any], *, manual: bool = False) -> str:
    from .export import build_inference_geojson
    assets = [a for a in result.get("assets", []) if a.get("coordinate_space") == "georeferenced" and not a.get("detail_only")]
    if not assets or result.get("error") or any(a.get("error") or a.get("failed_tile_count") for a in assets):
        raise ValueError("Only complete georeferenced inference results can be emailed.")
    payload = json.dumps(build_inference_geojson(assets), allow_nan=False, ensure_ascii=False).encode("utf-8")
    limit = min(20, max(1, int(os.getenv("SOLARPV_EMAIL_MAX_MIB", "10")))) * 1024 * 1024
    if len(payload) > limit:
        raise ValueError("GeoJSON exceeds the configured email attachment limit.")
    key = uuid.uuid4().hex if manual else "auto-" + job_id
    with connect(home) as db:
        db.execute("INSERT OR IGNORE INTO deliveries(id,job_id,payload,state,next_at) VALUES(?,?,?,'queued',?)", (key, job_id, payload, time.time()))
    return key


def send(payload: bytes | None, job_id: str, key: str) -> None:
    host = "smtp.gmail.com"
    sender = os.environ["SOLARPV_SMTP_USER"]
    recipients = [x.strip() for x in os.environ["SOLARPV_EMAIL_TO"].split(",") if x.strip()]
    if not recipients:
        raise ValueError("No configured recipients")
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = "SolarPV detection result" if payload is not None else "SolarPV test email"
    msg["Message-ID"] = f"<{key}@solarpv.local>"
    msg.set_content(f"SolarPV job: {job_id}. Automated detections require review.")
    if payload is not None:
        msg.add_attachment(payload, maintype="application", subtype="geo+json", filename="detections.geojson")
    context = ssl.create_default_context()
    port = 465
    with (smtplib.SMTP_SSL(host, port, timeout=20, context=context) if port == 465 else smtplib.SMTP(host, port, timeout=20)) as smtp:
        if port != 465:
            smtp.starttls(context=context)
        smtp.login(sender, os.environ["SOLARPV_SMTP_PASSWORD"].replace(" ", ""))
        refused = smtp.send_message(msg)
        if refused:
            raise RuntimeError("One or more recipients were refused")


def process_one(home: Path) -> None:
    if not enabled():
        return
    with connect(home) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE deliveries SET state='uncertain',error='InterruptedDelivery' WHERE state='sending' AND next_at<=?", (time.time(),))
        row = db.execute("SELECT id,job_id,payload,attempts FROM deliveries WHERE state='queued' AND next_at<=? ORDER BY next_at LIMIT 1", (time.time(),)).fetchone()
        if row is None:
            return
        key, job, payload, attempts = row
        db.execute("UPDATE deliveries SET state='sending',attempts=attempts+1,next_at=? WHERE id=?", (time.time()+600, key))
    try:
        send(payload, job, key)
    except Exception as exc:
        # Never expose credentials or SMTP server response text.
        with connect(home) as db:
            db.execute("UPDATE deliveries SET state=?,next_at=?,error=? WHERE id=?", ("failed" if attempts >= 4 else "queued", time.time()+min(3600,60*2**attempts), type(exc).__name__, key))
    else:
        with connect(home) as db:
            db.execute("UPDATE deliveries SET state='sent',payload=NULL,error=NULL WHERE id=?", (key,))


def history(home: Path) -> list[dict[str, Any]]:
    with connect(home) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("SELECT id,job_id,state,attempts,error FROM deliveries ORDER BY rowid DESC LIMIT 100")]


def retry(home: Path, key: str) -> bool:
    with connect(home) as db:
        return db.execute("UPDATE deliveries SET state='queued',attempts=0,next_at=?,error=NULL WHERE id=? AND state IN ('failed','uncertain') AND payload IS NOT NULL", (time.time(), key)).rowcount == 1
