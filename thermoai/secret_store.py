"""Encrypted on-disk storage for the AI Co-Pilot API key.

``SettingsStore`` (thermoai/settings.py) writes ``user_settings.json`` as plain,
human-readable JSON -- that is fine for training parameters and UI colours, but
not for a provider credential. This module gives the API key its own, separate
encrypted file so it never lands in ``user_settings.json`` even transiently, and
so a backup or support bundle that includes the settings file does not leak it.

Encryption is symmetric (Fernet, from the ``cryptography`` package): a random
key is generated the first time a secret is stored and kept in its own file
next to the ciphertext. Whenever the secret is replaced, ``set()`` throws the
old key away and generates a brand-new one, so a previously-copied key file
cannot decrypt the latest secret. Both files get owner-only permissions
(0600) on POSIX; Windows has no equivalent bit, so the app-data folder's own
ACLs are relied on there, same as ``user_settings.json`` already does.
"""
from __future__ import annotations

import logging
import os
import threading
import tempfile
from pathlib import Path

from .filesystem import is_regular_nonsymlink_file, open_regular_file_verified

log = logging.getLogger(__name__)


class SecretStoreError(RuntimeError):
    """Raised when the encrypted secret cannot be written or decrypted."""


def _fernet_module():
    """Import cryptography.fernet lazily so the rest of the app works without it installed."""
    try:
        from cryptography.fernet import Fernet, InvalidToken
    except ImportError as exc:
        raise SecretStoreError(
            "Storing an encrypted AI API key requires the 'cryptography' package. "
            "Install it with: pip install cryptography"
        ) from exc
    return Fernet, InvalidToken


class SecretStore:
    """Encrypts and persists a single secret (the AI Co-Pilot API key) to disk."""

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
            # Best-effort only: some filesystems (e.g. certain Windows/FAT mounts) reject chmod.
            log.debug("Could not restrict permissions on %s", path, exc_info=True)

    def has_value(self) -> bool:
        """True if an encrypted secret is currently stored (without decrypting it)."""
        with self._lock:
            return is_regular_nonsymlink_file(self.enc_path) and is_regular_nonsymlink_file(self.key_path)

    def get(self) -> str | None:
        """Return the decrypted secret, or None if nothing is stored or it can't be read."""
        with self._lock:
            if not (is_regular_nonsymlink_file(self.enc_path) and is_regular_nonsymlink_file(self.key_path)):
                return None
            Fernet, InvalidToken = _fernet_module()
            try:
                with open_regular_file_verified(self.key_path) as key_file, open_regular_file_verified(self.enc_path) as token_file:
                    key = key_file.read()
                    token = token_file.read()
                return Fernet(key).decrypt(token).decode("utf-8")
            except (InvalidToken, ValueError, OSError) as exc:
                log.warning("Could not decrypt the stored AI API key; treating it as unset: %s", exc)
                return None

    def set(self, plaintext: str) -> None:
        """Encrypt and persist ``plaintext``, rotating to a freshly generated key."""
        if not plaintext:
            raise SecretStoreError("Refusing to store an empty API key; use clear() instead.")
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            Fernet, _ = _fernet_module()
            key = Fernet.generate_key()
            token = Fernet(key).encrypt(plaintext.encode("utf-8"))
            # Key before ciphertext: a crash between the two writes should never leave a
            # ciphertext file paired with the *old* key file silently decrypting to stale data.
            self._atomic_write(self.key_path, key)
            self._atomic_write(self.enc_path, token)

    def clear(self) -> None:
        """Remove the stored secret, if any."""
        with self._lock:
            for path in (self.enc_path, self.key_path):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    log.warning("Could not remove %s", path, exc_info=True)

    def _atomic_write(self, path: Path, data: bytes) -> None:
        tmp: Path | None = None
        try:
            # Exclusive creation prevents predictable temporary-file link attacks.
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
                tmp = Path(stream.name)
                self._restrict(tmp)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, path)
            self._restrict(path)
        except OSError as exc:
            raise SecretStoreError(f"Could not save encrypted secret to {path}: {exc}") from exc
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
