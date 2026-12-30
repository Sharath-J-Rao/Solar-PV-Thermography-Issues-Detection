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


def download_https_binary_atomic(
    url: str,
    destination: Path,
    *,
    allowed_hosts: Iterable[str],
    timeout_seconds: float = 120.0,
    max_bytes: int = 256 * 1024 * 1024,
    resolve_dns: bool = True,
) -> Path:
    """Download an HTTPS binary safely with redirect validation, byte ceiling, and atomic replace."""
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
    req = urllib.request.Request(safe_url, headers={"User-Agent": "HelioRise/2.13.0.21"})
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    written = 0
    try:
        # F-07: Open the remote response first so network errors never create or leak a local file descriptor.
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
