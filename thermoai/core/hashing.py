"""Canonical streaming SHA-256 helpers."""
from __future__ import annotations

import hashlib

from ..filesystem import sha256_file as sha256_file


def sha256_bytes(data: bytes) -> str:
    """Return lowercase hexadecimal SHA-256 digest of a byte sequence."""
    return hashlib.sha256(data).hexdigest()
