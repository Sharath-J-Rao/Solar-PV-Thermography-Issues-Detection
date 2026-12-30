"""Central lazy-loaded ConnectorRegistry with persistence, circuit-breaker sandbox & webhooks."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import hashlib
import hmac
import importlib.metadata
import json
import logging
import math
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable

from ..core.filesystem import atomic_write_json
from ..filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
from .contracts import ConnectorExecutionResult, ModuleDescriptor

logger = logging.getLogger(__name__)

VALID_CONNECTOR_SLOTS: frozenset[str] = frozenset({
    "IngestConnector",
    "DetectorConnector",
    "VerifierConnector",
    "SpatialEnricherConnector",
    "TrainingAdvisorConnector",
    "ExportSinkConnector",
})


class ConnectorRegistry:
    """Thread-safe lazy module switchboard with zero-footprint OFF state and per-connector circuit breakers."""

    def __init__(
        self,
        *,
        app_home: Path | None = None,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.app_home = Path(app_home).expanduser().resolve() if app_home is not None else None
        self.failure_threshold = max(1, int(failure_threshold))
        self.cooldown_seconds = max(1.0, float(cooldown_seconds))
        self._clock = clock_fn
        self._lock = threading.RLock()
        self._state_mtime_ns: int | None = None
        self._descriptors: dict[str, ModuleDescriptor] = {}
        self._instances: dict[str, Any] = {}
        self._enabled_overrides: dict[str, bool] = {}
        self._webhooks: dict[str, dict[str, Any]] = {}
        self._failures: dict[str, int] = {}
        self._circuit_open_until: dict[str, float] = {}
        self._last_error: dict[str, str | None] = {}
        # F-05: Bounded shared executor + timed-out in-flight accounting to prevent unbounded thread leaks.
        self._max_timed_out_inflight = 4
        self._inflight_timed_out: dict[str, int] = {}
        self._total_timed_out_inflight = 0
        self._executor: ThreadPoolExecutor | None = None
        self._state_path = (
            self.app_home / "cache" / "connectors" / "modules_state.json"
            if self.app_home is not None
            else None
        )
        self._load_state_locked()

    def _load_state_locked(self) -> None:
        if self._state_path is None or not is_regular_nonsymlink_file(self._state_path):
            self._state_mtime_ns = None
            return
        try:
            st_ns = int(self._state_path.stat().st_mtime_ns)
            doc = json.loads(self._state_path.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                raw_en = doc.get("enabled")
                if isinstance(raw_en, dict):
                    self._enabled_overrides = {str(k): bool(v) for k, v in raw_en.items()}
                else:
                    self._enabled_overrides = {}
                raw_wh = doc.get("webhooks")
                new_webhooks: dict[str, dict[str, Any]] = {}
                if isinstance(raw_wh, dict):
                    for mid, rec in raw_wh.items():
                        if not isinstance(rec, dict) or not str(rec.get("url") or "").strip():
                            continue
                        mid_s = str(mid)
                        new_webhooks[mid_s] = dict(rec)
                        if mid_s not in self._descriptors or self._descriptors[mid_s].source == "webhook":
                            self._descriptors[mid_s] = ModuleDescriptor(
                                module_id=mid_s,
                                display_name=str(rec.get("display_name") or mid_s),
                                category="webhook",
                                connector_slot=str(rec.get("connector_slot") or "ExportSinkConnector"),
                                enabled_by_default=True,
                                description=f"External webhook connector -> {rec.get('url')}",
                                source="webhook",
                            )
                for stale_mid in [k for k, d in list(self._descriptors.items()) if d.source == "webhook" and k not in new_webhooks]:
                    self._descriptors.pop(stale_mid, None)
                    self._instances.pop(stale_mid, None)
                self._webhooks = new_webhooks
            self._state_mtime_ns = st_ns
        except (OSError, ValueError):
            logger.debug("Ignoring unreadable connector modules_state.json", exc_info=True)

    def _reload_if_stale_locked(self) -> None:
        """CBF-01: O(1) stat mtime_ns check so detached worker processes reload UI toggles & webhooks."""
        if self._state_path is None:
            return
        try:
            if not is_regular_nonsymlink_file(self._state_path):
                if self._state_mtime_ns is not None:
                    self._enabled_overrides.clear()
                    for stale_mid in [k for k, d in list(self._descriptors.items()) if d.source == "webhook"]:
                        self._descriptors.pop(stale_mid, None)
                    self._webhooks.clear()
                    self._state_mtime_ns = None
                return
            cur_mtime = int(self._state_path.stat().st_mtime_ns)
            if cur_mtime != self._state_mtime_ns:
                self._load_state_locked()
        except OSError:
            logger.debug("Skipped connector modules_state.json staleness stat", exc_info=True)

    def _save_state_locked(self) -> None:
        if self._state_path is None:
            return
        try:
            if self.app_home is not None and is_link_or_reparse_point(self.app_home):
                return
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            if is_link_or_reparse_point(self._state_path.parent) or is_link_or_reparse_point(self._state_path):
                return
            atomic_write_json(
                self._state_path,
                {"enabled": self._enabled_overrides, "webhooks": self._webhooks},
                indent=2,
                ensure_ascii=False,
            )
            try:
                self._state_mtime_ns = int(self._state_path.stat().st_mtime_ns)
            except OSError:
                self._state_mtime_ns = None
        except OSError:
            logger.debug("Failed to persist connector modules_state.json", exc_info=True)

    def register_module(self, descriptor: ModuleDescriptor) -> None:
        """Execute register module on ``ConnectorRegistry``."""
        mid = str(descriptor.module_id or "").strip()
        if not mid:
            raise ValueError("module_id must be non-empty")
        if descriptor.connector_slot not in VALID_CONNECTOR_SLOTS:
            raise ValueError(f"Unsupported connector_slot: {descriptor.connector_slot!r}")
        with self._lock:
            self._descriptors[mid] = descriptor

    def is_enabled(self, module_id: str) -> bool:
        """Execute is enabled on ``ConnectorRegistry``."""
        with self._lock:
            self._reload_if_stale_locked()
            if module_id in self._enabled_overrides:
                return bool(self._enabled_overrides[module_id])
            desc = self._descriptors.get(module_id)
            return bool(desc.enabled_by_default) if desc is not None else False

    def set_enabled(self, module_id: str, enabled: bool) -> dict[str, Any]:
        """Execute set enabled on ``ConnectorRegistry``."""
        with self._lock:
            if module_id not in self._descriptors:
                raise KeyError(f"Unknown module: {module_id}")
            self._enabled_overrides[module_id] = bool(enabled)
            if not enabled:
                # Immediately release any loaded connector reference so OFF state stays zero-footprint.
                self._instances.pop(module_id, None)
            self._save_state_locked()
            return self.get_module(module_id)

    def load_instance(self, module_id: str) -> Any:
        """Lazily load and cache the module instance only if enabled."""
        with self._lock:
            desc = self._descriptors.get(module_id)
            if desc is None:
                raise KeyError(f"Unknown module: {module_id}")
            if not self.is_enabled(module_id):
                return None
            if module_id in self._instances:
                return self._instances[module_id]
            loader = desc.lazy_load
        if not callable(loader):
            return None
        instance = loader()
        with self._lock:
            if self.is_enabled(module_id):
                self._instances[module_id] = instance
            return instance

    def get_module(self, module_id: str) -> dict[str, Any]:
        """Execute get module on ``ConnectorRegistry``."""
        with self._lock:
            desc = self._descriptors.get(module_id)
            if desc is None:
                raise KeyError(f"Unknown module: {module_id}")
            now = self._clock()
            open_until = float(self._circuit_open_until.get(module_id, 0.0))
            out: dict[str, Any] = {
                "module_id": desc.module_id,
                "display_name": desc.display_name,
                "category": desc.category,
                "connector_slot": desc.connector_slot,
                "description": desc.description,
                "source": desc.source,
                "enabled_by_default": desc.enabled_by_default,
                "enabled": self.is_enabled(module_id),
                "loaded": module_id in self._instances,
                "circuit_open": open_until > now,
                "failure_count": int(self._failures.get(module_id, 0)),
                "last_error": self._last_error.get(module_id),
                "config_schema": dict(desc.config_schema),
            }
            if module_id in self._webhooks:
                out["webhook"] = dict(self._webhooks[module_id])
            return out

    def list_modules(self) -> list[dict[str, Any]]:
        """Execute list modules on ``ConnectorRegistry``."""
        with self._lock:
            self._reload_if_stale_locked()
            ids = sorted(self._descriptors.keys())
        return [self.get_module(mid) for mid in ids]

    def healthcheck_module(self, module_id: str) -> dict[str, Any]:
        """Execute healthcheck module on ``ConnectorRegistry``."""
        with self._lock:
            desc = self._descriptors.get(module_id)
            if desc is None:
                raise KeyError(f"Unknown module: {module_id}")
            enabled = self.is_enabled(module_id)
            hc = desc.healthcheck
        if not enabled:
            return {"module_id": module_id, "status": "disabled", "ok": True}
        if not callable(hc):
            return {"module_id": module_id, "status": "ready", "ok": True}
        t0 = self._clock()
        try:
            res = hc()
            return {
                "module_id": module_id,
                "ok": bool(res.get("ok", True)) if isinstance(res, dict) else True,
                "status": str(res.get("status", "ready")) if isinstance(res, dict) else "ready",
                "detail": res if isinstance(res, dict) else {},
                "latency_ms": round((self._clock() - t0) * 1000.0, 2),
            }
        except Exception as exc:
            return {
                "module_id": module_id,
                "ok": False,
                "status": "error",
                "error": f"{type(exc).__name__}: {exc}",
                "latency_ms": round((self._clock() - t0) * 1000.0, 2),
            }

    def _get_executor_locked(self) -> ThreadPoolExecutor:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="heliorise-conn")
        return self._executor

    def close(self) -> None:
        """Shut down the shared bounded connector executor cleanly."""
        with self._lock:
            pool = self._executor
            self._executor = None
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)

    def inflight_timed_out_count(self, module_id: str | None = None) -> int:
        """Execute inflight timed out count on ``ConnectorRegistry``."""
        with self._lock:
            if module_id is None:
                return int(self._total_timed_out_inflight)
            return int(self._inflight_timed_out.get(module_id, 0))

    def invoke_sandboxed(
        self,
        module_id: str,
        fn: Callable[..., Any],
        *args: Any,
        timeout_seconds: float = 30.0,
        **kwargs: Any,
    ) -> ConnectorExecutionResult:
        """F-05: Execute a connector hook inside a bounded shared executor with cooperative cancel & timed-out saturation cap."""
        import inspect as _inspect

        with self._lock:
            if module_id in self._descriptors and not self.is_enabled(module_id):
                return ConnectorExecutionResult(module_id=module_id, ok=True, skipped=True)
            now = self._clock()
            if float(self._circuit_open_until.get(module_id, 0.0)) > now:
                return ConnectorExecutionResult(
                    module_id=module_id,
                    ok=False,
                    skipped=True,
                    circuit_open=True,
                    error="Circuit breaker open after repeated connector failures",
                )
            if self._total_timed_out_inflight >= self._max_timed_out_inflight:
                return ConnectorExecutionResult(
                    module_id=module_id,
                    ok=False,
                    skipped=True,
                    circuit_open=True,
                    error=f"Connector executor saturated ({self._total_timed_out_inflight} timed-out callbacks still running)",
                )
            pool = self._get_executor_locked()

        cancel_event = threading.Event()
        call_kwargs = dict(kwargs)
        if "cancel_event" not in call_kwargs:
            try:
                sig = _inspect.signature(fn)
                if "cancel_event" in sig.parameters:
                    call_kwargs["cancel_event"] = cancel_event
            except (TypeError, ValueError):
                logger.debug("Signature inspection skipped for connector %s", module_id)

        started = self._clock()
        fut = pool.submit(fn, *args, **call_kwargs)
        try:
            value = fut.result(timeout=max(0.05, float(timeout_seconds)))
            elapsed_ms = (self._clock() - started) * 1000.0
            with self._lock:
                self._failures[module_id] = 0
                self._last_error[module_id] = None
            return ConnectorExecutionResult(module_id=module_id, ok=True, value=value, latency_ms=round(elapsed_ms, 2))
        except FuturesTimeoutError:
            cancel_event.set()
            was_cancelled = fut.cancel()
            if not was_cancelled and not fut.done():
                with self._lock:
                    self._total_timed_out_inflight += 1
                    self._inflight_timed_out[module_id] = int(self._inflight_timed_out.get(module_id, 0)) + 1

                def _on_late_done(_f: Any, mid: str = module_id) -> None:
                    with self._lock:
                        self._total_timed_out_inflight = max(0, self._total_timed_out_inflight - 1)
                        cur_m = max(0, int(self._inflight_timed_out.get(mid, 0)) - 1)
                        if cur_m:
                            self._inflight_timed_out[mid] = cur_m
                        else:
                            self._inflight_timed_out.pop(mid, None)

                fut.add_done_callback(_on_late_done)
            err = f"Connector timed out after {timeout_seconds:g}s"
            return self._record_failure(module_id, err, started)
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            return self._record_failure(module_id, err, started)

    def _record_failure(self, module_id: str, err: str, started: float) -> ConnectorExecutionResult:
        elapsed_ms = (self._clock() - started) * 1000.0
        with self._lock:
            fails = int(self._failures.get(module_id, 0)) + 1
            self._failures[module_id] = fails
            self._last_error[module_id] = err[:300]
            tripped = fails >= self.failure_threshold
            if tripped:
                self._circuit_open_until[module_id] = self._clock() + self.cooldown_seconds
        logger.warning("Connector %s fault isolated (%s; failures=%d, circuit_open=%s)", module_id, err, fails, tripped)
        return ConnectorExecutionResult(
            module_id=module_id,
            ok=False,
            error=err[:300],
            circuit_open=tripped,
            latency_ms=round(elapsed_ms, 2),
        )

    @staticmethod
    def _validate_webhook_url(url: str, *, resolve_dns: bool = True) -> str:
        """Validate outbound webhook URLs allowing query strings (Teams/Slack/Logic Apps) while blocking hosted loopback/private SSRF."""
        import urllib.parse
        from ..core.http_client import validate_external_https_url

        raw = str(url or "").strip()
        if not raw or chr(92) in raw or any(ord(ch) < 33 for ch in raw):
            raise ValueError("Webhook connector URL is empty or contains invalid characters.")
        parsed = urllib.parse.urlsplit(raw)
        host = (parsed.hostname or "").strip().casefold().rstrip(".")
        if parsed.username or parsed.password or not host:
            raise ValueError("Webhook connector URL must specify a valid host without embedded credentials.")
        # Permit loopback HTTP/HTTPS only in non-hosted desktop mode; in hosted mode block loopback & all private IPs unconditionally.
        is_hosted = os.environ.get("SOLARPV_DEPLOY_MODE", "").strip().casefold() == "hosted"
        if host in {"127.0.0.1", "localhost", "::1"}:
            if is_hosted:
                raise ValueError("Loopback webhook targets are blocked in hosted mode.")
            if parsed.scheme.lower() not in {"http", "https"}:
                raise ValueError("Loopback webhook URL must use http or https.")
            return raw
        return validate_external_https_url(raw, resolve_dns=resolve_dns)

    def _webhook_secret_store(self, module_id: str) -> Any | None:
        if self.app_home is None:
            return None
        from ..secret_store import SecretStore
        raw_mid = str(module_id)
        safe = "".join(ch if (ch.isalnum() or ch in {"_", "-"}) else "_" for ch in raw_mid)[:48]
        digest8 = hashlib.sha256(raw_mid.encode("utf-8")).hexdigest()[:8]
        return SecretStore(self.app_home / "secrets", name=f"connector_webhook_{safe}_{digest8}")

    def register_webhook_connector(
        self,
        *,
        module_id: str,
        display_name: str,
        connector_slot: str,
        url: str,
        events: list[str] | None = None,
        timeout_seconds: float = 10.0,
        secret: str | None = None,
    ) -> dict[str, Any]:
        """Register an SSRF-validated outbound HTTP webhook connector (HMAC secret stored encrypted via SecretStore)."""
        mid = str(module_id or "").strip()
        if not mid or len(mid) > 80 or not all(ch.isalnum() or ch in {"_", "-", "."} for ch in mid):
            raise ValueError("Webhook module_id must be 1-80 alphanumeric, '.', '-', or '_' characters.")
        with self._lock:
            existing_desc = self._descriptors.get(mid)
            existing_wh = dict(self._webhooks.get(mid) or {})
            if existing_desc is not None and existing_desc.source != "webhook":
                raise ValueError(f"Cannot overwrite built-in or plugin module {mid!r} with a webhook connector.")
        try:
            timeout_val = float(timeout_seconds)
        except (TypeError, ValueError) as exc:
            raise ValueError("Webhook timeout_seconds must be a finite number.") from exc
        if not math.isfinite(timeout_val):
            raise ValueError("Webhook timeout_seconds must be a finite number.")
        clean_url = self._validate_webhook_url(url)
        if connector_slot not in VALID_CONNECTOR_SLOTS:
            raise ValueError(f"Unsupported connector_slot: {connector_slot!r}")
        ss = self._webhook_secret_store(mid)
        if secret is not None:
            sec_clean = str(secret).strip()
            if sec_clean:
                if ss is not None:
                    ss.set(sec_clean)
                has_secret = True
            else:
                if ss is not None:
                    ss.clear()
                has_secret = False
        else:
            if ss is not None and hasattr(ss, "has_value"):
                has_secret = bool(ss.has_value())
            else:
                has_secret = bool(existing_wh.get("has_secret", False))
        rec = {
            "display_name": str(display_name or mid).strip()[:120],
            "connector_slot": connector_slot,
            "url": clean_url,
            "events": [str(e).strip() for e in (events or []) if str(e).strip()][:32],
            "timeout_seconds": max(1.0, min(60.0, timeout_val)),
            "has_secret": has_secret,
        }
        desc = ModuleDescriptor(
            module_id=mid,
            display_name=rec["display_name"],
            category="webhook",
            connector_slot=connector_slot,
            enabled_by_default=True,
            description=f"External webhook connector -> {clean_url}",
            source="webhook",
        )
        with self._lock:
            self._descriptors[mid] = desc
            self._webhooks[mid] = rec
            self._save_state_locked()
            out = self.get_module(mid)
            out["webhook"] = dict(rec)
            return out

    def unregister_webhook_connector(self, module_id: str) -> dict[str, Any]:
        """Remove a registered external webhook connector and wipe any stored HMAC secret."""
        mid = str(module_id or "").strip()
        with self._lock:
            if mid not in self._webhooks:
                raise KeyError(f"Unknown webhook connector: {mid!r}")
            self._webhooks.pop(mid, None)
            self._descriptors.pop(mid, None)
            self._enabled_overrides.pop(mid, None)
            self._failures.pop(mid, None)
            self._circuit_open_until.pop(mid, None)
            self._last_error.pop(mid, None)
            ss = self._webhook_secret_store(mid)
            if ss is not None:
                try:
                    ss.clear()
                except Exception:
                    logger.debug("Could not clear webhook secret for %s", mid, exc_info=True)
            self._save_state_locked()
            return {"ok": True, "removed": mid}

    def ping_webhook_connector(
        self,
        module_id: str,
        *,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Issue an SSRF-validated, HMAC-signed test ping against a registered webhook connector."""
        import urllib.request
        from ..ai_provider import _RejectProviderRedirectHandler

        mid = str(module_id or "").strip()
        with self._lock:
            rec = dict(self._webhooks.get(mid) or {})
        if not rec or not rec.get("url"):
            raise KeyError(f"Unknown webhook connector: {mid!r}")
        clean_url = self._validate_webhook_url(str(rec["url"]))
        try:
            raw_timeout = float(timeout_seconds if timeout_seconds is not None else (rec.get("timeout_seconds") or 8.0))
        except (TypeError, ValueError) as exc:
            raise ValueError("Webhook ping timeout_seconds must be a finite number.") from exc
        if not math.isfinite(raw_timeout):
            raise ValueError("Webhook ping timeout_seconds must be a finite number.")
        timeout = max(1.0, min(30.0, raw_timeout))
        payload_bytes = json.dumps(
            {
                "event": "heliorise.connector.ping",
                "module_id": mid,
                "connector_slot": rec.get("connector_slot"),
                "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "HelioRise-Connector/2.9",
            "X-HelioRise-Event": "heliorise.connector.ping",
        }
        ss = self._webhook_secret_store(mid)
        if ss is not None:
            try:
                sec = ss.get()
                if sec:
                    headers["X-HelioRise-Signature"] = self.sign_webhook_payload(payload_bytes, sec)
            except Exception:
                logger.debug("Could not load HMAC secret for webhook %s", mid, exc_info=True)

        def _send_ping() -> dict[str, Any]:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _RejectProviderRedirectHandler())
            req = urllib.request.Request(clean_url, data=payload_bytes, headers=headers, method="POST")
            with opener.open(req, timeout=timeout) as resp:
                status_code = int(getattr(resp, "status", 200))
                body_preview = resp.read(512).decode("utf-8", errors="replace")
            return {"status_code": status_code, "signed": "X-HelioRise-Signature" in headers, "preview": body_preview}

        exec_res = self.invoke_sandboxed(mid, _send_ping, timeout_seconds=timeout + 2.0)
        return {
            "module_id": mid,
            "ok": bool(exec_res.ok and not exec_res.skipped),
            "skipped": bool(exec_res.skipped),
            "status": (
                "disabled"
                if exec_res.skipped
                else ("ok" if exec_res.ok else ("circuit_open" if exec_res.circuit_open else "error"))
            ),
            "latency_ms": round(float(getattr(exec_res, "latency_ms", getattr(exec_res, "duration_ms", 0.0))), 2),
            "circuit_open": bool(exec_res.circuit_open),
            "error": exec_res.error,
            "response": exec_res.value if isinstance(exec_res.value, dict) else None,
        }

    def dispatch_event(
        self,
        event_name: str,
        payload: dict[str, Any],
        *,
        opener_fn: Callable[[Any, float], Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Dispatch a lifecycle event (detection.completed, training.completed, export.completed) to matching enabled webhooks."""
        import urllib.request
        from ..ai_provider import _RejectProviderRedirectHandler

        ev = str(event_name or "").strip()
        if not ev:
            return []
        with self._lock:
            self._reload_if_stale_locked()
            targets = [
                (mid, dict(rec))
                for mid, rec in self._webhooks.items()
                if self.is_enabled(mid)
            ]
            plugin_targets = [
                mid
                for mid, desc in self._descriptors.items()
                if desc.source == "entry_point" and self.is_enabled(mid)
            ]
        outcomes: list[dict[str, Any]] = []
        for mid, rec in targets:
            sub_events = [str(e).strip() for e in (rec.get("events") or []) if str(e).strip()]
            if sub_events and ev not in sub_events and "*" not in sub_events:
                continue
            try:
                clean_url = self._validate_webhook_url(str(rec.get("url") or ""))
            except ValueError as exc:
                outcomes.append({"module_id": mid, "event": ev, "ok": False, "error": str(exc)})
                continue
            timeout = max(1.0, min(30.0, float(rec.get("timeout_seconds") or 8.0)))
            body = json.dumps(
                {
                    "event": ev,
                    "module_id": mid,
                    "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "payload": payload,
                },
                separators=(",", ":"),
                default=str,
            ).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "HelioRise-Connector/2.9",
                "X-HelioRise-Event": ev,
            }
            ss = self._webhook_secret_store(mid)
            if ss is not None:
                try:
                    sec = ss.get()
                    if sec:
                        headers["X-HelioRise-Signature"] = self.sign_webhook_payload(body, sec)
                except Exception:
                    logger.debug("Could not load HMAC secret for webhook %s", mid, exc_info=True)

            def _deliver(url_c: str = clean_url, b_c: bytes = body, h_c: dict[str, str] = headers, t_c: float = timeout) -> dict[str, Any]:
                req = urllib.request.Request(url_c, data=b_c, headers=h_c, method="POST")
                if opener_fn is not None:
                    resp_obj = opener_fn(req, t_c)
                    status_code = int(getattr(resp_obj, "status", 200))
                else:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _RejectProviderRedirectHandler())
                    with opener.open(req, timeout=t_c) as resp_obj:
                        status_code = int(getattr(resp_obj, "status", 200))
                return {"status_code": status_code, "signed": "X-HelioRise-Signature" in h_c}

            res = self.invoke_sandboxed(mid, _deliver, timeout_seconds=timeout + 2.0)
            outcomes.append({
                "module_id": mid,
                "event": ev,
                "ok": bool(res.ok and not res.skipped),
                "skipped": bool(res.skipped),
                "circuit_open": bool(res.circuit_open),
                "error": res.error,
                "response": res.value if isinstance(res.value, dict) else None,
            })
        for pmid in plugin_targets:
            def _invoke_plugin(mod_id: str = pmid) -> Any:
                inst = self.load_instance(mod_id)
                if inst is None:
                    return {"skipped": True}
                for method_name in ("handle_event", "on_event", "dispatch_event"):
                    fn = getattr(inst, method_name, None)
                    if callable(fn):
                        return fn(ev, dict(payload))
                if callable(inst):
                    return inst(ev, dict(payload))
                return {"loaded": True, "event": ev}

            pres = self.invoke_sandboxed(pmid, _invoke_plugin, timeout_seconds=10.0)
            outcomes.append({
                "module_id": pmid,
                "event": ev,
                "source": "entry_point",
                "ok": bool(pres.ok and not pres.skipped),
                "skipped": bool(pres.skipped),
                "circuit_open": bool(pres.circuit_open),
                "error": pres.error,
                "response": pres.value if isinstance(pres.value, dict) else None,
            })
        return outcomes

    @staticmethod
    def sign_webhook_payload(payload_bytes: bytes, secret: str) -> str:
        """Compute canonical HMAC-SHA256 signature header for outbound connector webhooks."""
        return "sha256=" + hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()

    def discover_entry_points(self, group: str = "heliorise.plugins") -> list[str]:
        """Discover installed third-party plugins via Python entry_points without importing disabled ones."""
        discovered: list[str] = []
        try:
            eps = importlib.metadata.entry_points()
            selected = eps.select(group=group) if hasattr(eps, "select") else eps.get(group, [])
        except Exception:
            return discovered
        for ep in selected:
            mid = f"plugin.{ep.name}"
            if mid not in self._descriptors:
                self.register_module(ModuleDescriptor(
                    module_id=mid,
                    display_name=f"Plugin: {ep.name}",
                    category="plugin",
                    connector_slot="ExportSinkConnector",
                    enabled_by_default=False,
                    description=f"Entry-point plugin {ep.value}",
                    lazy_load=ep.load,
                    source="entry_point",
                ))
                discovered.append(mid)
        return discovered


def build_default_connector_registry(*, app_home: Path | None = None) -> ConnectorRegistry:
    """Create the default HelioRise module switchboard with zero eager heavy imports."""
    reg = ConnectorRegistry(app_home=app_home)
    builtins = (
        ModuleDescriptor(
            module_id="yoloe_pass2",
            display_name="YOLOE-26 Visual-Prompt Pass 2",
            category="detection",
            connector_slot="DetectorConnector",
            enabled_by_default=False,
            description="Full-orthomosaic untrained YOLOE-26 visual-prompt missed-defect recovery + FP Gates A–C.",
            lazy_load=lambda: __import__("thermoai.yoloe_pass2", fromlist=["YOLOEPass2Connector"]).YOLOEPass2Connector,
        ),
        ModuleDescriptor(
            module_id="vlm_macro_scanner",
            display_name="VLM Macro Scanner (String / Tracker / Combiner Offline)",
            category="verifier",
            connector_slot="VerifierConnector",
            enabled_by_default=True,
            description="HR-98/HR-130 5-class two-level fast/deep VLM macro scanner with annotated preview approval cards.",
            lazy_load=lambda: __import__("thermoai.vlm_macro_scan", fromlist=["VLMMacroScannerConnector"]).VLMMacroScannerConnector(),
            healthcheck=lambda: __import__("thermoai.vlm_macro_scan", fromlist=["VLMMacroScannerConnector"]).VLMMacroScannerConnector.healthcheck(),
        ),
        ModuleDescriptor(
            module_id="vlm_micro_scanner",
            display_name="VLM Micro Scanner (Recover Missed Issues)",
            category="verifier",
            connector_slot="VerifierConnector",
            enabled_by_default=True,
            description="Native-resolution single-module candidate recovery with bounded scan budgets and operator approval.",
            lazy_load=lambda: __import__("thermoai.vlm_micro_scan", fromlist=["VLMMicroScannerConnector"]).VLMMicroScannerConnector(),
            healthcheck=lambda: __import__("thermoai.vlm_micro_scan", fromlist=["VLMMicroScannerConnector"]).VLMMicroScannerConnector.healthcheck(),
        ),
        ModuleDescriptor(
            module_id="vlm_auto_review",
            display_name="Automated VLM Review (Gate D)",
            category="verification",
            connector_slot="VerifierConnector",
            enabled_by_default=True,
            description="Post-detection VLM verification & reclassification preserving immutable YOLO baseline classes.",
            lazy_load=lambda: __import__("thermoai.inference_job_runner", fromlist=["run_automated_vlm_review_on_assets"]).run_automated_vlm_review_on_assets,
            healthcheck=lambda: (
                {"ok": True, "status": "ready"}
                if __import__("thermoai.ai_provider", fromlist=["configured_providers"]).configured_providers(target="vlm_strict")
                else {"ok": True, "status": "not_configured"}
            ),
        ),
        ModuleDescriptor(
            module_id="copilot_supervisor",
            display_name="Autonomous AI Co-Pilot Training Supervisor",
            category="training",
            connector_slot="TrainingAdvisorConnector",
            enabled_by_default=True,
            description="Rolling-quota Gemini Helium / Flash-Lite training orchestrator with champion anti-degradation.",
            lazy_load=lambda: __import__("thermoai.copilot_sequence_supervisor", fromlist=["CopilotSequenceSupervisor"]).CopilotSequenceSupervisor,
        ),
        ModuleDescriptor(
            module_id="raw_frame_localization",
            display_name="Raw-Frame SIFT / PyCOLMAP Localization",
            category="geospatial",
            connector_slot="SpatialEnricherConnector",
            enabled_by_default=True,
            description="Multi-view raw thermal frame alignment and ray/homography projection onto orthomosaics.",
        ),
        ModuleDescriptor(
            module_id="qgis_deepness_onnx",
            display_name="QGIS Deepness Static ONNX Export",
            category="export",
            connector_slot="ExportSinkConnector",
            enabled_by_default=True,
            description="Static YOLO_Ultralytics_obb ONNX export with embedded Deepness metadata_props.",
        ),
        ModuleDescriptor(
            module_id="vlm_lora_studio",
            display_name="VLM LoRA Fine-Tuning Studio",
            category="training",
            connector_slot="TrainingAdvisorConnector",
            enabled_by_default=False,
            description="Optional sidecar venv Qwen3-VL LoRA training studio.",
            healthcheck=lambda: (
                {"ok": True, "status": "ready"}
                if __import__("thermoai.vlm_trainer", fromlist=["resolve_lora_trainer_command"]).resolve_lora_trainer_command(app_home=app_home).get("available")
                else {"ok": True, "status": "not_installed"}
            ),
        ),
        ModuleDescriptor(
            module_id="site_vlm_collector",
            display_name="Incremental Multi-Site VLM Corpus Collector",
            category="training",
            connector_slot="TrainingAdvisorConnector",
            enabled_by_default=True,
            description="Idempotent positive-only Batch-to-VLM corpus collector with stable site/scan UUIDs and site-level splits.",
            lazy_load=lambda: __import__("thermoai.vlm_corpus_collector", fromlist=["SiteVLMCorpusCollector"]).SiteVLMCorpusCollector,
        ),
        ModuleDescriptor(
            module_id="mcp_server",
            display_name="MCP Agent Bridge",
            category="automation",
            connector_slot="IngestConnector",
            enabled_by_default=True,
            description="Parent-folder-jailed Model Context Protocol server for external AI agents.",
        ),
        ModuleDescriptor(
            module_id="email_delivery",
            display_name="Email / OAuth2 Delivery Sink",
            category="export",
            connector_slot="ExportSinkConnector",
            enabled_by_default=True,
            description="Automated Gmail/Microsoft 365/SMTP report & GeoJSON delivery.",
        ),
        ModuleDescriptor(
            module_id="company_website_sink",
            display_name="Company Website / Portal Export Sink",
            category="export",
            connector_slot="ExportSinkConnector",
            enabled_by_default=False,
            description="Optional SSRF-validated HTTPS portal sink for publishing secret-redacted GeoJSON inspection reports.",
            lazy_load=lambda: __import__("thermoai.connectors.company_website_sink", fromlist=["CompanyWebsiteExportSink"]).CompanyWebsiteExportSink(
                os.environ.get("SOLARPV_COMPANY_PORTAL_URL", "").strip()
            ),
            healthcheck=lambda: (
                __import__("thermoai.connectors.company_website_sink", fromlist=["CompanyWebsiteExportSink"]).CompanyWebsiteExportSink(
                    os.environ.get("SOLARPV_COMPANY_PORTAL_URL", "").strip()
                ).healthcheck()
                if os.environ.get("SOLARPV_COMPANY_PORTAL_URL", "").strip()
                else {"ok": True, "status": "not_configured"}
            ),
        ),
    )
    for desc in builtins:
        reg.register_module(desc)
    reg.discover_entry_points()
    return reg


def get_connector_registry_for_app_home(app_home: Path | None) -> ConnectorRegistry:
    """Load persisted module switches & webhooks safely inside worker/API contexts without importing ASGI."""
    return build_default_connector_registry(app_home=app_home)
