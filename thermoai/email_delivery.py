"""Opt-in SMTP delivery with a durable, independent SQLite outbox."""
from __future__ import annotations
import logging

import base64
import json
import urllib.request
import urllib.error
import os
import re
import smtplib
import sqlite3
import ssl
import time
import uuid
from contextlib import contextmanager
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from .filesystem import is_regular_nonsymlink_file, open_regular_file_verified, reject_linked_path_components, resolve_within_root
from .secret_store import SecretStore


_EMAIL_SECRET_NAME = "email_credentials"
_EMAIL_KEYS = (
    "SOLARPV_EMAIL_ENABLED",
    "SOLARPV_EMAIL_AUTO",
    "SOLARPV_EMAIL_FAILURE",
    "SOLARPV_EMAIL_PROVIDER",
    "SOLARPV_EMAIL_FROM",
    "SOLARPV_EMAIL_TO",
    "SOLARPV_EMAIL_CC",
    "SOLARPV_EMAIL_BCC",
    "SOLARPV_EMAIL_API_KEY",
    "SOLARPV_SMTP_HOST",
    "SOLARPV_SMTP_PORT",
    "SOLARPV_SMTP_SECURITY",
    "SOLARPV_SMTP_USER",
    "SOLARPV_SMTP_PASSWORD",
    "SOLARPV_GMAIL_CLIENT_ID",
    "SOLARPV_GMAIL_CLIENT_SECRET",
    "SOLARPV_GMAIL_REFRESH_TOKEN",
)


def _resolve_home(home: Path | None) -> Path | None:
    if home is not None:
        return Path(home)
    env_home = os.getenv("SOLARPV_HOME", "").strip()
    return Path(env_home) if env_home else None


def load_email_config(home: Path | None = None) -> dict[str, str]:
    """Load encrypted email settings from SecretStore (never plaintext JSON)."""
    target = _resolve_home(home)
    if target is None:
        return {}
    raw = SecretStore(target, name=_EMAIL_SECRET_NAME).get()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k): str(v) for k, v in parsed.items() if k in _EMAIL_KEYS and v is not None}


def save_email_config(home: Path, updates: dict[str, Any]) -> dict[str, str]:
    """Encrypt and persist email configuration & credentials via SecretStore."""
    existing = load_email_config(home)
    for key in _EMAIL_KEYS:
        if key not in updates:
            continue
        val = updates.get(key)
        if val is None or str(val) == "":
            existing.pop(key, None)
        else:
            existing[key] = str(val).strip()
    SecretStore(home, name=_EMAIL_SECRET_NAME).set(json.dumps(existing, ensure_ascii=False))
    return existing


def _cfg(name: str, home: Path | None = None, default: str = "") -> str:
    env_val = os.getenv(name)
    if env_val is not None and env_val != "":
        return env_val
    stored = load_email_config(home).get(name)
    return stored if stored not in (None, "") else default


def _email_module_explicitly_disabled(home: Path | None) -> bool:
    if home is None:
        return False
    try:
        from .connectors.registry import get_connector_registry_for_app_home
        reg = get_connector_registry_for_app_home(Path(home))
        return not reg.is_enabled("email_delivery")
    except Exception:
        return False


def enabled(home: Path | None = None) -> bool:
    """Execute enabled."""
    if _email_module_explicitly_disabled(home):
        return False
    return _cfg("SOLARPV_EMAIL_ENABLED", home, "0") == "1"


def auto_enabled(home: Path | None = None) -> bool:
    """Execute auto enabled."""
    return _cfg("SOLARPV_EMAIL_AUTO", home, "0") == "1"


def failure_notifications_enabled(home: Path | None = None) -> bool:
    """Execute failure notifications enabled."""
    return _cfg("SOLARPV_EMAIL_FAILURE", home, "0") == "1"


def _clean_header_token(value: str, label: str) -> str:
    clean = str(value or "").strip()
    if any(ch in clean for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"Invalid control character in email {label}")
    return clean


@contextmanager
def connect(home: Path):
    """Execute connect."""
    from .filesystem import is_link_or_reparse_point
    path = home / "email_outbox.sqlite3"
    reject_linked_path_components(home, path, label="Email outbox")
    if is_link_or_reparse_point(path) or (path.exists() and not is_regular_nonsymlink_file(path)):
        raise ValueError("Email outbox database must be a regular, non-linked file.")
    from .core.sqlite import open_tuned_sqlite
    db = open_tuned_sqlite(path, busy_timeout_ms=30000, wal=True, row_factory=None)
    db.execute("CREATE TABLE IF NOT EXISTS deliveries (id TEXT PRIMARY KEY, job_id TEXT NOT NULL, payload BLOB, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, next_at REAL NOT NULL, error TEXT)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_deliveries_due ON deliveries(state, next_at)")
    if os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 127")
    try:
        with db:
            yield db
    finally:
        db.close()


def _resolve_result_image_zip(home: Path, result: dict[str, Any], project_id: str | None = None) -> Path | None:
    from .filesystem import is_link_or_reparse_point
    home_root = Path(home).expanduser()
    descriptor = result.get("image_detection_zip")
    if isinstance(descriptor, dict) and descriptor.get("storage_name"):
        storage_name = str(descriptor["storage_name"]).strip()
        if storage_name and Path(storage_name).name == storage_name:
            proj = str(project_id or (result.get("image_zip_metadata") or {}).get("project_id") or "").strip()
            candidate_dirs: list[Path] = []
            if proj and Path(proj).name == proj:
                candidate_dirs.append(home_root / "projects" / proj / "exports")
            projects_root = home_root / "projects"
            if projects_root.is_dir() and not is_link_or_reparse_point(projects_root):
                candidate_dirs.extend(
                    p / "exports" for p in projects_root.iterdir()
                    if p.is_dir() and not is_link_or_reparse_point(p)
                )
            for exports_dir in candidate_dirs:
                if not exports_dir.is_dir() or is_link_or_reparse_point(exports_dir):
                    continue
                try:
                    reject_linked_path_components(home_root, exports_dir, label="Image-detection exports folder")
                    resolved = resolve_within_root(exports_dir, storage_name, label="Image-detection ZIP", must_exist=True)
                    if is_regular_nonsymlink_file(resolved) and resolved.suffix.lower() == ".zip":
                        return resolved
                except Exception:
                    logging.getLogger(__name__).debug("Skipped candidate image-detection ZIP path", exc_info=True)
                    continue
    raw_zip_path = result.get("image_zip_path")
    if raw_zip_path:
        cand = Path(str(raw_zip_path)).expanduser()
        try:
            reject_linked_path_components(home_root, cand, label="Image-detection ZIP")
            jailed = resolve_within_root(home_root, cand, label="Image-detection ZIP", must_exist=True)
            if is_regular_nonsymlink_file(jailed) and jailed.suffix.lower() == ".zip":
                return jailed
        except Exception:
            logging.getLogger(__name__).debug("Rejected out-of-home image_zip_path in email_delivery", exc_info=True)
    return None


def _norm_asset_key(raw_path: Any) -> str:
    text = str(raw_path or "").strip()
    if not text:
        return ""
    try:
        return os.path.normcase(str(Path(text).expanduser().resolve(strict=False)))
    except (OSError, RuntimeError, ValueError):
        return os.path.normcase(os.path.abspath(text))


def _hydrate_compacted_email_assets(
    assets: list[dict[str, Any]],
    *,
    result: dict[str, Any],
    store: Any | None,
    run_id: str | None,
) -> list[dict[str, Any]]:
    def _is_emailable_detection(det: Any) -> bool:
        if not isinstance(det, dict):
            return False
        if det.get("excluded"):
            return False
        return str(det.get("review_status") or "").strip().casefold() != "rejected"

    resolved_run_id = str(run_id or result.get("run_id") or "").strip()
    if store is None or not resolved_run_id:
        return [
            {
                **a,
                "detections": [d for d in (a.get("detections") or []) if _is_emailable_detection(d)],
            }
            for a in assets
        ]
    db_rows = store.list_detections(resolved_run_id, include_retired=False, include_excluded=False)
    by_asset: dict[str, list[dict[str, Any]]] = {}
    for row in db_rows:
        if str(row.get("review_status") or "").strip().casefold() == "rejected":
            continue
        p_geom = row.get("geometry") if isinstance(row.get("geometry"), dict) else {}
        p_poly = p_geom.get("polygon") or row.get("polygon")
        if not isinstance(p_poly, list) or len(p_poly) < 3:
            continue
        ext_m = row.get("extra_measurement") if isinstance(row.get("extra_measurement"), dict) else {}
        merged_row = {
            **row,
            "class_index": int(row.get("model_index", row.get("class_index", 0))),
            "polygon": p_poly,
            "excluded": False,
        }
        for t_key in ("t_min_c", "t_max_c", "t_mean_c", "t_ref_c", "delta_t_c", "thermal_CalibrationState"):
            if merged_row.get(t_key) is None and ext_m.get(t_key) is not None:
                merged_row[t_key] = ext_m[t_key]
        akey = _norm_asset_key(row.get("asset_path"))
        by_asset.setdefault(akey, []).append(merged_row)
    hydrated: list[dict[str, Any]] = []
    for asset in assets:
        acopy = dict(asset)
        akey = _norm_asset_key(acopy.get("asset_path") or acopy.get("path"))
        if akey in by_asset:
            acopy["detections"] = by_asset[akey]
        elif len(assets) == 1 and len(by_asset) == 1:
            acopy["detections"] = next(iter(by_asset.values()))
        else:
            acopy["detections"] = []
        hydrated.append(acopy)
    return hydrated


def enqueue(
    home: Path,
    job_id: str,
    result: dict[str, Any],
    *,
    manual: bool = False,
    project_id: str | None = None,
    store: Any | None = None,
    run_id: str | None = None,
) -> str:
    """Execute enqueue."""
    from .export import build_inference_geojson
    primary = [a for a in result.get("assets", []) if not a.get("detail_only")]
    assets = [a for a in primary if a.get("coordinate_space") == "georeferenced"]
    raw_mib = str(os.getenv("SOLARPV_EMAIL_MAX_MIB", "10") or "").strip()
    try:
        parsed_mib = int(raw_mib) if raw_mib else 10
    except ValueError:
        parsed_mib = 10
    limit = min(20, max(1, parsed_mib)) * 1024 * 1024
    if assets and len(assets) == len(primary) and not result.get("error") and not any(a.get("error") or a.get("failed_tile_count") for a in primary):
        hydrated_assets = _hydrate_compacted_email_assets(assets, result=result, store=store, run_id=run_id)
        collection = build_inference_geojson(hydrated_assets)
        expected = sum(
            sum(
                1 for d in (a.get("detections") or [])
                if isinstance(d, dict) and not d.get("excluded") and str(d.get("review_status") or "").strip().casefold() != "rejected"
            )
            for a in hydrated_assets
        )
        if collection.get("type") != "FeatureCollection" or len(collection.get("features", [])) != expected:
            raise ValueError("GeoJSON feature count does not match inference detections.")
        payload = json.dumps(collection, allow_nan=False, ensure_ascii=False).encode("utf-8")
        if len(payload) > limit:
            raise ValueError("GeoJSON exceeds the configured email attachment limit.")
    elif (
        primary
        and not assets
        and not result.get("error")
        and not any(a.get("error") or a.get("failed_tile_count") for a in primary)
        and (result.get("image_detection_zip") or result.get("image_zip_path"))
    ):
        zip_path = _resolve_result_image_zip(home, result, project_id=project_id)
        if zip_path is None:
            # Build Option-3 annotated-images .zip strictly on demand when email delivery specifically requests it.
            img_assets = result.get("image_detection_assets")
            src_root_val = result.get("image_zip_source_root")
            proj_eff = str(project_id or (result.get("image_zip_metadata") or {}).get("project_id") or "").strip()
            if (not isinstance(img_assets, list) or not img_assets) and result.get("image_detection_evidence_ref") and proj_eff:
                try:
                    from .inference_evidence import read_image_detection_evidence
                    img_assets = read_image_detection_evidence(
                        Path(home).expanduser(), proj_eff, job_id, str(result["image_detection_evidence_ref"])
                    )
                except Exception:
                    logging.getLogger(__name__).debug("On-demand email ZIP evidence read skipped", exc_info=True)
            if isinstance(img_assets, list) and img_assets and src_root_val and proj_eff and Path(proj_eff).name == proj_eff:
                try:
                    from .config import load_class_map
                    from .export import create_image_detection_zip
                    meta_z = dict(result.get("image_zip_metadata") or {})
                    safe_root_nm = str(meta_z.get("archive_root_name") or f"{job_id[:12]}_images")
                    exp_dir = Path(home).expanduser() / "projects" / proj_eff / "exports"
                    exp_dir.mkdir(parents=True, exist_ok=True)
                    built_zip = exp_dir / f"{safe_root_nm}_{job_id[:8]}_email_ondemand.zip"
                    create_image_detection_zip(
                        img_assets,
                        source_root=Path(str(src_root_val)).expanduser(),
                        anomaly_output_folder=(result.get("raw_manifest") or {}).get("anomaly_output_folder"),
                        output_path=built_zip,
                        archive_root_name=safe_root_nm,
                        metadata=meta_z,
                        class_map=load_class_map(),
                        allowed_anomaly_output_root=Path(home).expanduser() / "projects" / proj_eff / "anomaly_images",
                    )
                    if is_regular_nonsymlink_file(built_zip):
                        zip_path = built_zip
                except Exception:
                    logging.getLogger(__name__).debug("On-demand email Option-3 ZIP generation failed", exc_info=True)
        if zip_path is None:
            raise ValueError("Option 3 annotated images ZIP is missing.")
        with open_regular_file_verified(zip_path) as z_stream:
            if os.fstat(z_stream.fileno()).st_size > limit:
                raise ValueError("Images ZIP exceeds the configured email attachment limit.")
            payload = z_stream.read(limit + 1)
        if len(payload) > limit:
            raise ValueError("Images ZIP exceeds the configured email attachment limit.")
    else:
        raise ValueError("Only complete georeferenced or annotated-ZIP inference results can be emailed.")
    key = uuid.uuid4().hex if manual else "auto-" + job_id
    with connect(home) as db:
        db.execute("INSERT OR IGNORE INTO deliveries(id,job_id,payload,state,next_at) VALUES(?,?,?,'queued',?)", (key, job_id, payload, time.time()))
    return key


def provider(home: Path | None = None) -> str:
    """Execute provider."""
    return _cfg("SOLARPV_EMAIL_PROVIDER", home, "gmail").strip().lower()


def recipients(name: str, home: Path | None = None) -> list[str]:
    """Execute recipients."""
    return list(dict.fromkeys(x.strip() for x in _cfg(name, home, "").replace(";", ",").split(",") if x.strip()))


def configured(home: Path | None = None) -> bool:
    """Execute configured."""
    mode = provider(home)
    return bool(recipients("SOLARPV_EMAIL_TO", home) and (
        (_cfg("SOLARPV_EMAIL_FROM", home) and _cfg("SOLARPV_EMAIL_API_KEY", home))
        if mode == "sendgrid" else
        (mode in {"gmail", "smtp", "outlook", "m365"} and _cfg("SOLARPV_SMTP_USER", home)
         and (_cfg("SOLARPV_SMTP_PASSWORD", home) or (mode == "gmail" and gmail_oauth_configured(home)))
         and (mode != "smtp" or _cfg("SOLARPV_SMTP_HOST", home)))))


def gmail_oauth_configured(home: Path | None = None) -> bool:
    """Execute gmail oauth configured."""
    return all(_cfg("SOLARPV_GMAIL_" + field, home) for field in
               ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"))


def build_gmail_oauth_authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    """Build a Google OAuth2 consent URL requesting offline refresh token for Gmail SMTP."""
    import urllib.parse

    cid = str(client_id or "").strip()
    redir = str(redirect_uri or "").strip()
    st = str(state or "").strip()
    if not cid or not redir or not st:
        raise ValueError("client_id, redirect_uri, and state are required for Gmail OAuth2 consent.")
    params = urllib.parse.urlencode({
        "client_id": cid,
        "redirect_uri": redir,
        "response_type": "code",
        "scope": "https://mail.google.com/",
        "access_type": "offline",
        "prompt": "consent",
        "state": st,
    })
    return f"https://accounts.google.com/o/oauth2/v2/auth?{params}"


def exchange_gmail_oauth_code(
    home: Path,
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
) -> dict[str, Any]:
    """Exchange a Google OAuth2 authorization code and store the refresh token encrypted."""
    import urllib.parse

    data = urllib.parse.urlencode({
        "client_id": client_id.strip(),
        "client_secret": client_secret.strip(),
        "code": code.strip(),
        "redirect_uri": redirect_uri.strip(),
        "grant_type": "authorization_code",
    }).encode("ascii")

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    request = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as response:
        payload = json.loads(response.read(65536))
    refresh_token = payload.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token.strip():
        raise ValueError("Google OAuth2 token response did not include a refresh_token.")
    save_email_config(home, {
        "SOLARPV_GMAIL_CLIENT_ID": client_id.strip(),
        "SOLARPV_GMAIL_CLIENT_SECRET": client_secret.strip(),
        "SOLARPV_GMAIL_REFRESH_TOKEN": refresh_token.strip(),
    })
    return {"connected": True, "has_refresh_token": True}


def gmail_access_token(home: Path | None = None) -> str:
    # Refresh only against Google's fixed HTTPS token endpoint.
    """Execute gmail access token."""
    import urllib.parse
    data = urllib.parse.urlencode({
        "client_id": _cfg("SOLARPV_GMAIL_CLIENT_ID", home),
        "client_secret": _cfg("SOLARPV_GMAIL_CLIENT_SECRET", home),
        "refresh_token": _cfg("SOLARPV_GMAIL_REFRESH_TOKEN", home),
        "grant_type": "refresh_token",
    }).encode("ascii")
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    request = urllib.request.Request("https://oauth2.googleapis.com/token", data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as response:
        token = json.loads(response.read(65536)).get("access_token")
    if not isinstance(token, str) or not token or any(c in token for c in "\r\n\x00\x01"):
        raise ValueError("Invalid Gmail access token")
    return token


def enqueue_failure(home: Path, job_id: str) -> str:
    # A non-null empty payload distinguishes failure notices from test messages.
    """Execute enqueue failure."""
    key = "failure-" + job_id
    with connect(home) as db:
        db.execute("INSERT OR IGNORE INTO deliveries(id,job_id,payload,state,next_at) VALUES(?,?,?,'queued',?)",
                   (key, job_id, b"", time.time()))
    return key


def enqueue_run_stopped(
    home: Path,
    job_id: str,
    *,
    kind: str = "training",
    status: str = "stopped",
    run_name: str = "",
    message: str = "",
) -> str:
    """Queue a deduplicated plain-text email alert whenever a run stops (completed/failed/cancelled/interrupted)."""
    safe_status = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(status or "stopped").strip().lower())[:32] or "stopped"
    key = f"runstop-{job_id}-{safe_status}"
    meta = {
        "_run_stopped": True,
        "kind": str(kind or "job").strip()[:48],
        "status": str(status or "stopped").strip()[:48],
        "run_name": str(run_name or "").strip()[:160],
        "message": str(message or "").strip()[:600],
    }
    raw = json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with connect(home) as db:
        db.execute(
            "INSERT OR IGNORE INTO deliveries(id,job_id,payload,state,next_at) VALUES(?,?,?,'queued',?)",
            (key, job_id, raw, time.time()),
        )
    return key


class UncertainDeliveryError(RuntimeError):
    """Provider may have accepted the message before connection loss."""


class PartialDeliveryError(UncertainDeliveryError):
    """Some recipients accepted the message; automatic retry risks duplicates."""


def send(payload: bytes | None, job_id: str, key: str, *, home: Path | None = None) -> None:
    """Execute send."""
    stored_cfg = load_email_config(home)

    def _local_cfg(name: str, default: str = "") -> str:
        env_val = os.getenv(name)
        if env_val is not None and env_val != "":
            return env_val
        val = stored_cfg.get(name)
        return val if val not in (None, "") else default

    mode = _local_cfg("SOLARPV_EMAIL_PROVIDER", "gmail").strip().lower()
    if mode not in {"smtp", "gmail", "outlook", "m365", "sendgrid"}:
        raise ValueError("Email provider is not configured")
    to_raw = _local_cfg("SOLARPV_EMAIL_TO")
    to = list(dict.fromkeys(item.strip() for item in to_raw.replace(";", ",").split(",") if item.strip()))
    if not to:
        raise ValueError("Email provider is not configured")
    has_gmail_oauth = mode == "gmail" and all(
        _local_cfg("SOLARPV_GMAIL_" + field) for field in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")
    )
    if mode == "sendgrid":
        if not _local_cfg("SOLARPV_EMAIL_API_KEY") or not _local_cfg("SOLARPV_EMAIL_FROM"):
            raise ValueError("Email provider is not configured")
    elif not _local_cfg("SOLARPV_SMTP_USER") or not (_local_cfg("SOLARPV_SMTP_PASSWORD") or has_gmail_oauth):
        raise ValueError("Email provider is not configured")
    elif mode == "smtp" and not _local_cfg("SOLARPV_SMTP_HOST"):
        raise ValueError("Email provider is not configured")

    sender = _clean_header_token(_local_cfg("SOLARPV_EMAIL_FROM") or _local_cfg("SOLARPV_SMTP_USER"), "sender")
    to = [_clean_header_token(addr, "recipient") for addr in to]
    cc = [_clean_header_token(item.strip(), "cc") for item in _local_cfg("SOLARPV_EMAIL_CC").replace(";", ",").split(",") if item.strip()]
    bcc = [_clean_header_token(item.strip(), "bcc") for item in _local_cfg("SOLARPV_EMAIL_BCC").replace(";", ",").split(",") if item.strip()]
    safe_job_id = _clean_header_token(job_id, "job_id")
    safe_key = _clean_header_token(key, "delivery_id")
    attachment_payload = payload
    run_stop_meta = None
    if isinstance(payload, (bytes, bytearray)) and bytes(payload).startswith(b'{"_run_stopped":'):
        try:
            parsed_meta = json.loads(bytes(payload).decode("utf-8"))
            if isinstance(parsed_meta, dict) and parsed_meta.get("_run_stopped") is True:
                run_stop_meta = parsed_meta
                attachment_payload = None
        except (ValueError, UnicodeDecodeError):
            run_stop_meta = None
    if run_stop_meta is not None:
        rs_kind = _clean_header_token(str(run_stop_meta.get("kind") or "job").capitalize(), "kind")
        rs_status = _clean_header_token(str(run_stop_meta.get("status") or "stopped"), "status")
        rs_name = _clean_header_token(str(run_stop_meta.get("run_name") or ""), "run_name")
        rs_msg = str(run_stop_meta.get("message") or "").strip()
        suffix = f" — {rs_name}" if rs_name else ""
        subject = f"HelioRise: {rs_kind} run stopped ({rs_status}){suffix}"
        lines = [
            f"Your HelioRise {rs_kind.lower()} run has stopped.",
            f"Status: {rs_status}",
            f"Job ID: {safe_job_id}",
        ]
        if rs_name:
            lines.append(f"Run Name: {rs_name}")
        if rs_msg:
            lines.append(f"Detail: {rs_msg}")
        body = "\n".join(lines)
    else:
        subject = "SolarPV inference failed" if payload == b"" else ("SolarPV detection result" if payload is not None else "SolarPV test email")
        body = f"SolarPV job: {safe_job_id}. " + ("Inference failed. Inspect job status in SolarPV." if payload == b"" else "Automated detections require review.")
    if mode == "sendgrid":
        personal = {"to": [{"email": x} for x in to]}
        for field, addresses in (("cc", cc), ("bcc", bcc)):
            if addresses:
                personal[field] = [{"email": x} for x in addresses]
        data = {"personalizations": [personal], "from": {"email": sender},
                "subject": subject, "content": [{"type": "text/plain", "value": body}]}
        if attachment_payload:
            is_zip = attachment_payload[:4] == b"PK\x03\x04"
            data["attachments"] = [{
                "content": base64.b64encode(attachment_payload).decode("ascii"),
                "type": "application/zip" if is_zip else "application/geo+json",
                "filename": "detections_images.zip" if is_zip else "detections.geojson",
            }]
        request = urllib.request.Request("https://api.sendgrid.com/v3/mail/send",
            data=json.dumps(data).encode("utf-8"), headers={"Authorization": "Bearer " + _local_cfg("SOLARPV_EMAIL_API_KEY"),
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
    host = _clean_header_token({"gmail": "smtp.gmail.com", "outlook": "smtp.office365.com", "m365": "smtp.office365.com"}.get(mode) or _local_cfg("SOLARPV_SMTP_HOST"), "smtp_host")
    try:
        port = int(_local_cfg("SOLARPV_SMTP_PORT", "465" if mode == "gmail" else "587"))
    except ValueError as exc:
        raise ValueError("SMTP requires TLS and a valid integer port") from exc
    security = _local_cfg("SOLARPV_SMTP_SECURITY", "ssl" if port == 465 else "starttls").lower()
    if security not in {"ssl", "starttls"} or not 1 <= port <= 65535:
        raise ValueError("SMTP requires TLS and a valid port")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, ", ".join(to), subject
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Message-ID"] = f"<{safe_key}@solarpv.local>"
    msg.set_content(body)
    if attachment_payload:
        is_zip = attachment_payload[:4] == b"PK\x03\x04"
        msg.add_attachment(
            attachment_payload,
            maintype="application",
            subtype="zip" if is_zip else "geo+json",
            filename="detections_images.zip" if is_zip else "detections.geojson",
        )
    context = ssl.create_default_context()
    smtp = smtplib.SMTP_SSL(host, port, timeout=20, context=context) if security == "ssl" else smtplib.SMTP(host, port, timeout=20)
    try:
        if security == "starttls":
            smtp.starttls(context=context)
        if mode == "gmail" and gmail_oauth_configured(home):
            token = gmail_access_token(home)
            user = _local_cfg("SOLARPV_SMTP_USER")
            smtp.auth("XOAUTH2", lambda challenge=None: f"user={user}\x01auth=Bearer {token}\x01\x01" if challenge is None else "")
        else:
            password = _local_cfg("SOLARPV_SMTP_PASSWORD")
            smtp.login(_local_cfg("SOLARPV_SMTP_USER"), password.replace(" ", "") if mode == "gmail" else password)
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
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 517")


def process_one(home: Path) -> None:
    """Execute process one."""
    if not enabled(home):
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
        send(payload, job, key, home=home)
    except Exception as exc:
        # Never expose credentials or SMTP server response text.
        with connect(home) as db:
            db.execute("UPDATE deliveries SET state=?,next_at=?,error=? WHERE id=? AND state='sending' AND next_at=?", ("uncertain" if isinstance(exc, UncertainDeliveryError) else "failed" if attempts >= 4 else "queued", time.time()+min(3600,60*2**attempts), type(exc).__name__, key, lease))
    else:
        with connect(home) as db:
            db.execute("UPDATE deliveries SET state='sent',payload=NULL,error=NULL WHERE id=? AND state='sending' AND next_at=?", (key, lease))


def history(home: Path) -> list[dict[str, Any]]:
    """Execute history."""
    with connect(home) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("SELECT id,job_id,state,attempts,error FROM deliveries ORDER BY rowid DESC LIMIT 100")]


def retry(home: Path, key: str) -> bool:
    """Execute retry."""
    with connect(home) as db:
        return db.execute("UPDATE deliveries SET state='queued',attempts=0,next_at=?,error=NULL WHERE id=? AND state IN ('failed','uncertain') AND payload IS NOT NULL", (time.time(), key)).rowcount == 1
