"""Audited outbound HTTP/HTTPS client helpers (closes Bandit B310 & redirect-SSRF risks).

All outbound downloads and loopback probes enforce explicit URL scheme validation,
DNS/IP private-network rejection for external hosts, optional host allowlisting
across HTTP redirects, explicit timeouts, and bounded response/file sizes.
"""
from __future__ import annotations

import ipaddress
import logging
import os
from pathlib import Path
import socket
import urllib.parse
import urllib.request
import uuid
from typing import Iterable


def _host_matches_allowlist(hostname: str, allowed_hosts: Iterable[str]) -> bool:
    host = (hostname or "").strip().lower().rstrip(".")
    if not host:
        return False
    for raw in allowed_hosts:
        rule = str(raw or "").strip().lower().rstrip(".")
        if not rule:
            continue
        if rule.startswith("."):
            if host == rule[1:] or host.endswith(rule):
                return True
        elif host == rule:
            return True
    return False


def validate_external_https_url(
    url: str,
    *,
    allowed_hosts: Iterable[str] | None = None,
    resolve_dns: bool = True,
) -> str:
    """Validate an external HTTPS URL against scheme, host allowlist, and private/loopback IP SSRF."""
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError(f"Only HTTPS URLs with a valid hostname are permitted: {url!r}")
    if parsed.username or parsed.password:
        raise ValueError("Embedded URL credentials are not permitted.")
    host = parsed.hostname.strip().lower().rstrip(".")
    if allowed_hosts is not None and not _host_matches_allowlist(host, allowed_hosts):
        raise ValueError(f"Host {host!r} is not in the permitted download allowlist.")
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_reserved or ip_obj.is_unspecified:
            raise ValueError(f"Blocked non-public IP destination: {host!r}")
    except ValueError as exc:
        if "Blocked non-public IP" in str(exc):
            raise
        if resolve_dns:
            try:
                infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
            except OSError as dns_exc:
                raise ValueError(f"Could not resolve hostname {host!r}: {dns_exc}") from dns_exc
            for _fam, _typ, _proto, _canon, sockaddr in infos:
                addr_str = str(sockaddr[0]).split("%", 1)[0]
                addr = ipaddress.ip_address(addr_str)
                if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_reserved or addr.is_unspecified:
                    raise ValueError(f"Hostname {host!r} resolved to blocked non-public IP {addr_str!r}")
    return str(url).strip()


class _AuditedHTTPSRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Re-validates every HTTP redirect destination against scheme, allowlist, and SSRF policy."""

    def __init__(self, *, allowed_hosts: Iterable[str] | None = None, resolve_dns: bool = True) -> None:
        super().__init__()
        self._allowed_hosts = tuple(allowed_hosts) if allowed_hosts is not None else None
        self._resolve_dns = bool(resolve_dns)

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        target = urllib.parse.urljoin(req.full_url, str(newurl))
        validate_external_https_url(target, allowed_hosts=self._allowed_hosts, resolve_dns=self._resolve_dns)
        redirected = super().redirect_request(req, fp, code, msg, headers, target)
        if redirected is not None:
            for h in ("Authorization", "Cookie"):
                redirected.remove_header(h)
        return redirected


def _probe_https_range(opener: urllib.request.OpenerDirector, url: str, timeout_seconds: float) -> tuple[str, int, bool]:
    """Probe Range support with a 1-byte GET (works on S3/GCS presigned GET URLs where HEAD may return 403)."""
    import re

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "HelioRise/2.13.0.40", "Range": "bytes=0-0"},
    )
    try:
        with opener.open(req, timeout=min(30.0, float(timeout_seconds))) as resp:
            final_url = resp.geturl() or url
            code = getattr(resp, "status", None) or resp.getcode()
            if code == 206:
                cr = str(resp.headers.get("Content-Range") or "")
                m = re.search(r"bytes\s+\d+-\d+/(\d+)", cr, re.IGNORECASE)
                if m:
                    return final_url, int(m.group(1)), True
            if code == 200:
                cl = resp.headers.get("Content-Length")
                total = int(cl) if cl and str(cl).isdigit() else 0
                accepts = "bytes" in str(resp.headers.get("Accept-Ranges") or "").lower()
                return final_url, total, accepts
    except Exception:
        logging.getLogger(__name__).debug("HTTPS Range probe failed; falling back to single stream.", exc_info=True)
    return url, 0, False


def download_https_binary_atomic(
    url: str,
    destination: Path,
    *,
    allowed_hosts: Iterable[str] | None = None,
    timeout_seconds: float = 120.0,
    max_bytes: int = 256 * 1024 * 1024,
    resolve_dns: bool = True,
    max_workers: int | None = None,
) -> Path:
    """Download an HTTPS binary safely using parallel Range streams when supported, with redirect validation and atomic replace."""
    from concurrent.futures import ThreadPoolExecutor
    import time
    from ..filesystem import is_link_or_reparse_point
    from .filesystem import atomic_replace_with_retry

    safe_url = validate_external_https_url(url, allowed_hosts=allowed_hosts, resolve_dns=resolve_dns)
    dest = Path(destination)
    if is_link_or_reparse_point(dest.parent) or is_link_or_reparse_point(dest):
        raise PermissionError(f"Refusing download through symlink or reparse point: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    opener = urllib.request.build_opener(
        _AuditedHTTPSRedirectHandler(allowed_hosts=allowed_hosts, resolve_dns=resolve_dns)
    )
    if max_workers is None:
        try:
            max_workers = int(os.getenv("HELIORISE_REMOTE_DOWNLOAD_WORKERS", "16"))
        except ValueError:
            max_workers = 16
    workers = max(1, min(48, int(max_workers)))
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        # Probe Range support so large S3/GCS presigned files download in parallel streams.
        if workers > 1:
            final_url, total_size, accepts_ranges = _probe_https_range(opener, safe_url, timeout_seconds)
            if accepts_ranges and total_size >= 4 * 1024 * 1024:
                if total_size > int(max_bytes):
                    raise ValueError(f"Download exceeded safety ceiling ({max_bytes} bytes).")
                validate_external_https_url(final_url, allowed_hosts=allowed_hosts, resolve_dns=resolve_dns)
                # Larger ranges reduce request/TLS overhead on multi-GB mission files.
                seg_size = min(32 * 1024 * 1024, max(2 * 1024 * 1024, total_size // (workers * 2)))
                ranges = [(start, min(start + seg_size - 1, total_size - 1)) for start in range(0, total_size, seg_size)]
                active_workers = min(workers, len(ranges))
                fd = os.open(str(tmp), flags, 0o600)
                try:
                    with os.fdopen(fd, "wb") as prealloc:
                        prealloc.truncate(total_size)
                except Exception:
                    tmp.unlink(missing_ok=True)
                    raise

                def _fetch_segment(seg: tuple[int, int]) -> None:
                    start, end = seg
                    expected = end - start + 1
                    seg_opener = urllib.request.build_opener(
                        _AuditedHTTPSRedirectHandler(allowed_hosts=allowed_hosts, resolve_dns=resolve_dns)
                    )
                    last_err: Exception | None = None
                    for attempt in range(3):
                        seg_req = urllib.request.Request(
                            final_url,
                            headers={"User-Agent": "HelioRise/2.13.0.40", "Range": f"bytes={start}-{end}"},
                        )
                        written = 0
                        try:
                            with seg_opener.open(seg_req, timeout=float(timeout_seconds)) as resp:
                                code = getattr(resp, "status", None) or resp.getcode()
                                if code != 206:
                                    raise RuntimeError(f"Range download returned HTTP {code}")
                                # A 206 alone is insufficient: verify the exact range and size.
                                if str(resp.headers.get("Content-Range") or "").strip().lower() != f"bytes {start}-{end}/{total_size}":
                                    raise RuntimeError("Range response did not match requested offsets.")
                                with tmp.open("r+b") as out:
                                    out.seek(start)
                                    while True:
                                        chunk = resp.read(1024 * 1024)
                                        if not chunk:
                                            break
                                        written += len(chunk)
                                        if written > expected:
                                            raise ValueError("Server returned more bytes than requested range.")
                                        out.write(chunk)
                                if written != expected:
                                    raise RuntimeError(f"Short range read ({written}/{expected} bytes)")
                                last_err = None
                                return
                        except Exception as exc:
                            last_err = exc
                            if attempt < 2:
                                time.sleep(0.5 * (attempt + 1))
                    if last_err is not None:
                        raise last_err

                try:
                    if active_workers > 1:
                        with ThreadPoolExecutor(max_workers=active_workers) as pool:
                            list(pool.map(_fetch_segment, ranges))
                    else:
                        _fetch_segment(ranges[0])
                except (OSError, RuntimeError):
                    # Some signed origins accept the probe but reject full range
                    # requests. Retry once via the validated single-stream path.
                    tmp.unlink(missing_ok=True)
                    logging.getLogger(__name__).warning("Parallel HTTPS transfer failed; retrying single stream.")
                else:
                    return atomic_replace_with_retry(tmp, dest)

        # Fallback: single-stream validated download (for small files or non-Range origins).
        req = urllib.request.Request(safe_url, headers={"User-Agent": "HelioRise/2.13.0.40"})
        written = 0
        with opener.open(req, timeout=float(timeout_seconds)) as resp:
            fd = os.open(str(tmp), flags, 0o600)
            try:
                out = os.fdopen(fd, "wb")
            except Exception:
                try:
                    os.close(fd)
                except OSError:
                    logging.getLogger(__name__).debug("Failed closing raw download fd %s", fd, exc_info=True)
                raise
            with out:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > int(max_bytes):
                        raise ValueError(f"Download exceeded safety ceiling ({max_bytes} bytes).")
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
        return atomic_replace_with_retry(tmp, dest)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            logging.getLogger(__name__).debug("Failed to remove partial download %s", tmp, exc_info=True)
        raise
