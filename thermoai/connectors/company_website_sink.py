"""Plug-and-play Company Website / Portal ExportSinkConnector (Phase 3 ready, off by default).

Publishes redacted, GeoJSON-Quality-Engine-validated inspection summaries and GeoJSON
FeatureCollections to an explicitly configured HTTPS endpoint using SSRF-validated
transport (`thermoai.core.http_client`). Never exposes local paths, Bearer tokens, or
signed object-storage URLs.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import urllib.request
from typing import Any

from ..core.http_client import validate_external_https_url as _validate_portal_url
from ..geojson_quality import redact_geojson_secrets


class CompanyWebsiteExportSink:
    """Optional ExportSinkConnector for publishing approved inspection payloads to an external portal."""

    connector_id = "company_website_sink"
    protocol_version = "1.0.0"

    def __init__(
        self,
        endpoint_url: str | None = None,
        *,
        signing_secret: str | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        raw_url = str(endpoint_url if endpoint_url is not None else os.environ.get("SOLARPV_COMPANY_PORTAL_URL", "")).strip()
        self.endpoint_url = raw_url
        self._signing_secret = str(signing_secret if signing_secret is not None else os.environ.get("SOLARPV_COMPANY_PORTAL_SECRET", "")).strip()
        self.timeout_seconds = max(2.0, min(60.0, float(timeout_seconds)))

    def healthcheck(self) -> dict[str, Any]:
        """Validate HTTPS endpoint configuration without performing unintended network writes."""
        if not self.endpoint_url:
            return {
                "ok": True,
                "configured": False,
                "detail": "Disabled/unconfigured; set SOLARPV_COMPANY_PORTAL_URL or register a webhook connector in Modules & Connectors.",
            }
        try:
            safe_url = _validate_portal_url(self.endpoint_url)
        except ValueError as exc:
            return {"ok": False, "configured": True, "detail": f"Invalid portal HTTPS endpoint: {exc}"}
        return {"ok": True, "configured": True, "endpoint": safe_url, "signing_enabled": bool(self._signing_secret)}

    def export_run(self, run_id: str, detections: list[dict[str, Any]], options: dict[str, Any]) -> dict[str, Any]:
        """Protocol-conforming ``ExportSinkConnector.export_run`` adapter delegating to ``export()``."""
        geojson_doc = options.get("geojson") if isinstance(options, dict) and isinstance(options.get("geojson"), dict) else {
            "type": "FeatureCollection",
            "metadata": {"run_id": str(run_id or "")},
            "features": list(detections or []),
        }
        return self.export(geojson_doc, options if isinstance(options, dict) else {})

    def export(self, result: dict[str, Any], options: dict[str, Any] | None = None) -> dict[str, Any]:
        """Redact secrets and publish an approved inspection payload to the configured HTTPS portal."""
        opts = dict(options or {})
        target_url = str(opts.get("endpoint_url") or self.endpoint_url or "").strip()
        if not target_url:
            raise ValueError("Company website sink endpoint URL is not configured.")
        safe_url = _validate_portal_url(target_url)
        cleaned, redacted_count = redact_geojson_secrets(result if isinstance(result, dict) else {"payload": result})
        body_bytes = json.dumps(cleaned, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

        headers: dict[str, str] = {
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "HelioRise/2.13.0.29",
            "X-HelioRise-Event": str(opts.get("event") or "inspection.published"),
        }
        secret = str(opts.get("signing_secret") or self._signing_secret or "").strip()
        if secret:
            sig = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
            headers["X-HelioRise-Signature-256"] = f"sha256={sig}"

        if bool(opts.get("dry_run", False)):
            return {
                "ok": True,
                "dry_run": True,
                "endpoint": safe_url,
                "payload_bytes": len(body_bytes),
                "redacted_fields": redacted_count,
                "signed": bool(secret),
            }

        req = urllib.request.Request(safe_url, data=body_bytes, headers=headers, method="POST")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=self.timeout_seconds) as resp:
            status_code = int(getattr(resp, "status", 200) or 200)
            resp_excerpt = resp.read(2048).decode("utf-8", errors="replace")
        return {
            "ok": 200 <= status_code < 300,
            "status_code": status_code,
            "endpoint": safe_url,
            "payload_bytes": len(body_bytes),
            "redacted_fields": redacted_count,
            "response_excerpt": resp_excerpt,
        }
