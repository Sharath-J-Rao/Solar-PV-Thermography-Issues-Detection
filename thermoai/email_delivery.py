"""Opt-in SMTP delivery with a durable, independent SQLite outbox."""
from __future__ import annotations

import base64
import json
import urllib.request
import urllib.error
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
    primary = [a for a in result.get("assets", []) if not a.get("detail_only")]
    assets = [a for a in primary if a.get("coordinate_space") == "georeferenced"]
    if not assets or len(assets) != len(primary) or result.get("error") or any(a.get("error") or a.get("failed_tile_count") for a in primary):
        raise ValueError("Only complete georeferenced inference results can be emailed.")
    collection = build_inference_geojson(assets)
    expected = sum(len(a.get("detections") or []) for a in assets)
    if collection.get("type") != "FeatureCollection" or len(collection.get("features", [])) != expected:
        raise ValueError("GeoJSON feature count does not match inference detections.")
    payload = json.dumps(collection, allow_nan=False, ensure_ascii=False).encode("utf-8")
    limit = min(20, max(1, int(os.getenv("SOLARPV_EMAIL_MAX_MIB", "10")))) * 1024 * 1024
    if len(payload) > limit:
        raise ValueError("GeoJSON exceeds the configured email attachment limit.")
    key = uuid.uuid4().hex if manual else "auto-" + job_id
    with connect(home) as db:
        db.execute("INSERT OR IGNORE INTO deliveries(id,job_id,payload,state,next_at) VALUES(?,?,?,'queued',?)", (key, job_id, payload, time.time()))
    return key


def provider() -> str:
    return os.getenv("SOLARPV_EMAIL_PROVIDER", "gmail").strip().lower()


def recipients(name: str) -> list[str]:
    return list(dict.fromkeys(x.strip() for x in os.getenv(name, "").split(",") if x.strip()))


def configured() -> bool:
    mode = provider()
    return bool(recipients("SOLARPV_EMAIL_TO") and (
        (os.getenv("SOLARPV_EMAIL_FROM") and os.getenv("SOLARPV_EMAIL_API_KEY"))
        if mode == "sendgrid" else
        (mode in {"gmail", "smtp", "outlook"} and os.getenv("SOLARPV_SMTP_USER")
         and (os.getenv("SOLARPV_SMTP_PASSWORD") or (mode == "gmail" and gmail_oauth_configured())) and (mode != "smtp" or os.getenv("SOLARPV_SMTP_HOST")))))


def gmail_oauth_configured() -> bool:
    return all(os.getenv("SOLARPV_GMAIL_" + field) for field in
               ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"))


def gmail_access_token() -> str:
    # Refresh only against Google's fixed HTTPS token endpoint.
    import urllib.parse
    data = urllib.parse.urlencode({
        "client_id": os.environ["SOLARPV_GMAIL_CLIENT_ID"],
        "client_secret": os.environ["SOLARPV_GMAIL_CLIENT_SECRET"],
        "refresh_token": os.environ["SOLARPV_GMAIL_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }).encode("ascii")
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    request = urllib.request.Request("https://oauth2.googleapis.com/token", data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as response:
        token = json.loads(response.read(65536)).get("access_token")
    if not isinstance(token, str) or not token or any(c in token for c in "\r\n\x01"):
        raise ValueError("Invalid Gmail access token")
    return token


def enqueue_failure(home: Path, job_id: str) -> str:
    # A non-null empty payload distinguishes failure notices from test messages.
    key = "failure-" + job_id
    with connect(home) as db:
        db.execute("INSERT OR IGNORE INTO deliveries(id,job_id,payload,state,next_at) VALUES(?,?,?,'queued',?)",
                   (key, job_id, b"", time.time()))
    return key


class UncertainDeliveryError(RuntimeError):
    """Provider may have accepted the message before connection loss."""


class PartialDeliveryError(UncertainDeliveryError):
    """Some recipients accepted the message; automatic retry risks duplicates."""


def send(payload: bytes | None, job_id: str, key: str) -> None:
    mode = provider()
    if not configured():
        raise ValueError("Email provider is not configured")
    sender = os.getenv("SOLARPV_EMAIL_FROM") or os.environ["SOLARPV_SMTP_USER"]
    to, cc, bcc = (recipients("SOLARPV_EMAIL_" + field) for field in ("TO", "CC", "BCC"))
    subject = "SolarPV inference failed" if payload == b"" else ("SolarPV detection result" if payload is not None else "SolarPV test email")
    body = f"SolarPV job: {job_id}. " + ("Inference failed. Inspect job status in SolarPV." if payload == b"" else "Automated detections require review.")
    if mode == "sendgrid":
        personal = {"to": [{"email": x} for x in to]}
        for field, addresses in (("cc", cc), ("bcc", bcc)):
            if addresses:
                personal[field] = [{"email": x} for x in addresses]
        data = {"personalizations": [personal], "from": {"email": sender},
                "subject": subject, "content": [{"type": "text/plain", "value": body}]}
        if payload:
            data["attachments"] = [{"content": base64.b64encode(payload).decode("ascii"),
                                    "type": "application/geo+json", "filename": "detections.geojson"}]
        request = urllib.request.Request("https://api.sendgrid.com/v3/mail/send",
            data=json.dumps(data).encode("utf-8"), headers={"Authorization": "Bearer " + os.environ["SOLARPV_EMAIL_API_KEY"],
            "Content-Type": "application/json"}, method="POST")
        # Reject redirects so the provider credential cannot be forwarded.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        try:
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as response:
                if response.status != 202:
                    raise UncertainDeliveryError("Unexpected provider response")
        except urllib.error.HTTPError as exc:
            if exc.code >= 500:
                raise UncertainDeliveryError("Provider outcome unknown") from exc
            raise
        except OSError as exc:
            raise UncertainDeliveryError("Provider outcome unknown") from exc
        return
    host = {"gmail": "smtp.gmail.com", "outlook": "smtp.office365.com"}.get(mode) or os.environ["SOLARPV_SMTP_HOST"]
    port = int(os.getenv("SOLARPV_SMTP_PORT", "465" if mode == "gmail" else "587"))
    security = os.getenv("SOLARPV_SMTP_SECURITY", "ssl" if port == 465 else "starttls").lower()
    if security not in {"ssl", "starttls"} or not 1 <= port <= 65535:
        raise ValueError("SMTP requires TLS and a valid port")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, ", ".join(to), subject
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Message-ID"] = f"<{key}@solarpv.local>"
    msg.set_content(body)
    if payload:
        msg.add_attachment(payload, maintype="application", subtype="geo+json", filename="detections.geojson")
    context = ssl.create_default_context()
    smtp = smtplib.SMTP_SSL(host, port, timeout=20, context=context) if security == "ssl" else smtplib.SMTP(host, port, timeout=20)
    try:
        if security == "starttls":
            smtp.starttls(context=context)
        if mode == "gmail" and gmail_oauth_configured():
            token = gmail_access_token()
            user = os.environ["SOLARPV_SMTP_USER"]
            smtp.auth("XOAUTH2", lambda challenge=None: f"user={user}\x01auth=Bearer {token}\x01\x01" if challenge is None else "")
        else:
            password = os.environ["SOLARPV_SMTP_PASSWORD"]
            smtp.login(os.environ["SOLARPV_SMTP_USER"], password.replace(" ", "") if mode == "gmail" else password)
        try:
            refused = smtp.send_message(msg, to_addrs=list(dict.fromkeys(to + cc + bcc)))
        except (OSError, smtplib.SMTPServerDisconnected) as exc:
            raise UncertainDeliveryError("SMTP outcome unknown") from exc
        if refused:
            raise PartialDeliveryError("Some recipients were refused")
    finally:
        # A failed QUIT after accepted DATA must not trigger another delivery.
        try:
            smtp.close()
        except (OSError, smtplib.SMTPException):
            pass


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
        lease = time.time() + 600
        db.execute("UPDATE deliveries SET state='sending',attempts=attempts+1,next_at=? WHERE id=?", (lease, key))
    try:
        send(payload, job, key)
    except Exception as exc:
        # Never expose credentials or SMTP server response text.
        with connect(home) as db:
            db.execute("UPDATE deliveries SET state=?,next_at=?,error=? WHERE id=? AND state='sending' AND next_at=?", ("uncertain" if isinstance(exc, UncertainDeliveryError) else "failed" if attempts >= 4 else "queued", time.time()+min(3600,60*2**attempts), type(exc).__name__, key, lease))
    else:
        with connect(home) as db:
            db.execute("UPDATE deliveries SET state='sent',payload=NULL,error=NULL WHERE id=? AND state='sending' AND next_at=?", (key, lease))


def history(home: Path) -> list[dict[str, Any]]:
    with connect(home) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("SELECT id,job_id,state,attempts,error FROM deliveries ORDER BY rowid DESC LIMIT 100")]


def retry(home: Path, key: str) -> bool:
    with connect(home) as db:
        return db.execute("UPDATE deliveries SET state='queued',attempts=0,next_at=?,error=NULL WHERE id=? AND state IN ('failed','uncertain') AND payload IS NOT NULL", (time.time(), key)).rowcount == 1
