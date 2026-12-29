"""Encrypted on-disk storage for provider API keys with key-version headers and dual-key rotation (`SEC-04`).

``SettingsStore`` (thermoai/settings.py) writes ``user_settings.json`` as plain,
human-readable JSON -- that is fine for training parameters and UI colours, but
not for a provider credential. This module stores each API key in its own separate
Fernet-encrypted file prefixed with a key-version header (``v1:<token>``, ``v2:<token>``)
and supports zero-downtime dual-key rotation via ``MultiFernet`` while preserving
100% backward compatibility with legacy unversioned Fernet key/token files.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import threading
from typing import Any

from .core.filesystem import atomic_write_bytes
from .filesystem import is_regular_nonsymlink_file, open_regular_file_verified

log = logging.getLogger(__name__)

_VERSION_PREFIX_RE = re.compile(rb"^v(\d+):(.+)$", re.DOTALL)


class SecretStoreError(RuntimeError):
    """Raised when the encrypted secret cannot be written or decrypted."""


def _fernet_module():
    """Import cryptography.fernet lazily so the rest of the app works without it installed."""
    try:
        from cryptography.fernet import Fernet, InvalidToken, MultiFernet
    except ImportError as exc:
        raise SecretStoreError(
            "Storing an encrypted AI API key requires the 'cryptography' package. "
            "Install it with: pip install cryptography"
        ) from exc
    return Fernet, MultiFernet, InvalidToken


def _parse_keyring_bytes(raw_key: bytes) -> dict[str, Any]:
    """Parse either a versioned JSON keyring or a legacy raw 44-byte Fernet key."""
    stripped = raw_key.strip()
    if stripped.startswith(b"{"):
        doc = json.loads(stripped.decode("utf-8"))
        if not isinstance(doc, dict) or not doc.get("active_key"):
            raise ValueError("Invalid versioned keyring payload")
        return {
            "version": max(1, int(doc.get("version") or 1)),
            "active_key": str(doc["active_key"]).encode("ascii"),
            "previous_key": (str(doc["previous_key"]).encode("ascii") if doc.get("previous_key") else None),
        }
    return {"version": 0, "active_key": stripped, "previous_key": None}


def _encode_keyring_bytes(version: int, active_key: bytes, previous_key: bytes | None = None) -> bytes:
    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "version": max(1, int(version)),
        "active_key": active_key.decode("ascii"),
    }
    if previous_key:
        payload["previous_key"] = previous_key.decode("ascii")
    return (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")


class SecretStore:
    """Encrypts and persists a single secret with key-version headers and dual-key rotation."""

    def __init__(self, folder: str | Path, name: str = "ai_api_key"):
        self.folder = Path(folder)
        # Leading dot: keep these out of casual directory listings next to user_settings.json.
        self.key_path = self.folder / f".{name}.key"
        self.enc_path = self.folder / f".{name}.enc"
        self._lock = threading.Lock()

    def _restrict(self, path: Path) -> None:
        try:
            os.chmod(path, 0o600)
        except OSError:
            log.debug("Could not restrict permissions on %s", path, exc_info=True)

    def has_value(self) -> bool:
        """True if an encrypted secret is currently stored (without decrypting it)."""
        with self._lock:
            return is_regular_nonsymlink_file(self.enc_path) and is_regular_nonsymlink_file(self.key_path)

    def key_version(self) -> int | None:
        """Return the active key version integer (0 for legacy raw Fernet key, None when unset)."""
        with self._lock:
            if not is_regular_nonsymlink_file(self.key_path):
                return None
            try:
                with open_regular_file_verified(self.key_path) as kf:
                    ring = _parse_keyring_bytes(kf.read())
                return int(ring["version"])
            except (ValueError, OSError):
                return None

    def get(self) -> str | None:
        """Return the decrypted secret, supporting both versioned (`v1:...`) and legacy raw tokens."""
        with self._lock:
            if not (is_regular_nonsymlink_file(self.enc_path) and is_regular_nonsymlink_file(self.key_path)):
                return None
            Fernet, MultiFernet, InvalidToken = _fernet_module()
            try:
                with open_regular_file_verified(self.key_path) as key_file, open_regular_file_verified(self.enc_path) as token_file:
                    raw_key = key_file.read()
                    raw_token = token_file.read().strip()
                ring = _parse_keyring_bytes(raw_key)
                m = _VERSION_PREFIX_RE.match(raw_token)
                token_bytes = m.group(2) if m else raw_token
                fernets = [Fernet(ring["active_key"])]
                if ring.get("previous_key"):
                    fernets.append(Fernet(ring["previous_key"]))
                cipher = MultiFernet(fernets) if len(fernets) > 1 else fernets[0]
                return cipher.decrypt(token_bytes).decode("utf-8")
            except (InvalidToken, ValueError, OSError) as exc:
                log.warning("Could not decrypt the stored AI API key; treating it as unset: %s", exc)
                return None

    def set(self, plaintext: str) -> None:
        """Encrypt and persist ``plaintext`` under a freshly generated versioned key (`v<N>:`)."""
        if not plaintext:
            raise SecretStoreError("Refusing to store an empty API key; use clear() instead.")
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            Fernet, _, _ = _fernet_module()
            next_version = 1
            if is_regular_nonsymlink_file(self.key_path):
                try:
                    with open_regular_file_verified(self.key_path) as kf:
                        prev_ring = _parse_keyring_bytes(kf.read())
                    next_version = max(1, int(prev_ring["version"]) + 1)
                except (ValueError, OSError):
                    next_version = 1
            new_key = Fernet.generate_key()
            token = Fernet(new_key).encrypt(plaintext.encode("utf-8"))
            versioned_token = f"v{next_version}:".encode("ascii") + token
            # Write fresh single-key keyring (discarding old key on explicit secret replacement) before ciphertext.
            self._atomic_write(self.key_path, _encode_keyring_bytes(next_version, new_key, previous_key=None))
            self._atomic_write(self.enc_path, versioned_token)

    def rotate_key(self) -> int:
        """SEC-04: Perform zero-downtime dual-key rotation, retaining previous_key while re-encrypting under v<N+1>."""
        with self._lock:
            if not (is_regular_nonsymlink_file(self.enc_path) and is_regular_nonsymlink_file(self.key_path)):
                raise SecretStoreError("No encrypted secret is stored to rotate.")
            Fernet, MultiFernet, InvalidToken = _fernet_module()
            try:
                with open_regular_file_verified(self.key_path) as key_file, open_regular_file_verified(self.enc_path) as token_file:
                    old_ring = _parse_keyring_bytes(key_file.read())
                    raw_token = token_file.read().strip()
                m = _VERSION_PREFIX_RE.match(raw_token)
                token_bytes = m.group(2) if m else raw_token
                fernets = [Fernet(old_ring["active_key"])]
                if old_ring.get("previous_key"):
                    fernets.append(Fernet(old_ring["previous_key"]))
                plaintext = (MultiFernet(fernets) if len(fernets) > 1 else fernets[0]).decrypt(token_bytes)
            except (InvalidToken, ValueError, OSError) as exc:
                raise SecretStoreError(f"Could not decrypt existing secret during rotation: {exc}") from exc

            next_version = max(1, int(old_ring["version"]) + 1)
            new_key = Fernet.generate_key()
            # Phase 1: Write dual-key keyring (new active_key + old previous_key) so concurrent readers succeed on old token.
            self._atomic_write(self.key_path, _encode_keyring_bytes(next_version, new_key, previous_key=old_ring["active_key"]))
            # Phase 2: Re-encrypt ciphertext with new key and version header.
            new_token = f"v{next_version}:".encode("ascii") + Fernet(new_key).encrypt(plaintext)
            self._atomic_write(self.enc_path, new_token)
            return next_version

    def clear(self) -> None:
        """Remove the stored secret, if any."""
        with self._lock:
            for path in (self.enc_path, self.key_path):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    log.warning("Could not remove %s", path, exc_info=True)

    def _atomic_write(self, path: Path, data: bytes) -> None:
        try:
            atomic_write_bytes(path, data, mode=0o600, fsync=True)
            self._restrict(path)
        except (OSError, PermissionError) as exc:
            raise SecretStoreError(f"Could not save encrypted secret to {path}: {exc}") from exc
