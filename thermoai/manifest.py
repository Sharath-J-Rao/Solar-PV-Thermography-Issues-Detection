"""Build and validate image-only batch review manifests."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VALID_STATUSES = {"manual_review", "clean", "needs_review", "partial_error", "decode_error", "inference_error"}


def file_sha256(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    """Execute file sha256."""
    from .core.hashing import sha256_file
    return sha256_file(path, chunk_size=chunk_size)


def new_manifest(batch_id: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """Execute new manifest."""
    normalized = []
    for item in items:
        status = str(item.get("status", "needs_review"))
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid manifest status: {status}")
        if status == "clean" and (item.get("decode_error") or item.get("inference_error")
                                   or item.get("decode_status") == "error"
                                   or item.get("inference_status") == "error"):
            raise ValueError("An item with decode or inference failure cannot be marked clean")
        normalized.append({**item, "status": status, "warnings": list(item.get("warnings", []))})
    from .config import load_class_map
    class_map = load_class_map()
    return {
        "schema_version": "2.0.0",
        "batch_id": str(batch_id),
        "profile": class_map.profile,
        "class_count": len(class_map.model_by_index),
        "class_map_hash": class_map.hash,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "items": normalized,
    }


def write_manifest(path: str | Path, manifest: dict[str, Any]) -> None:
    """Execute write manifest."""
    import os
    import uuid
    from .filesystem import is_link_or_reparse_point

    target = Path(path)
    if is_link_or_reparse_point(target) or is_link_or_reparse_point(target.parent):
        raise ValueError(f"Refusing to write manifest through symbolic link or reparse point: {target}")
    from .core.filesystem import atomic_write_json
    try:
        atomic_write_json(target, manifest, indent=2, ensure_ascii=False, allow_nan=False, mode=0o644)
    except PermissionError as exc:
        if is_link_or_reparse_point(target) or is_link_or_reparse_point(target.parent):
            raise ValueError(f"Manifest target became a symbolic link before publication: {target}") from exc
        raise
