"""Build and validate image-only batch review manifests."""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any
import json

VALID_STATUSES = {"manual_review", "clean", "needs_review", "partial_error", "decode_error", "inference_error"}


def file_sha256(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    digest = sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def new_manifest(batch_id: str, items: list[dict[str, Any]]) -> dict[str, Any]:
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
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    temp = Path(path).with_suffix(Path(path).suffix + ".tmp")
    temp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(path)
