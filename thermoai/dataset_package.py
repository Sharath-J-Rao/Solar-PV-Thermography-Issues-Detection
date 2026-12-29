"""Atomic binary .zip packaging for generated YOLO26-OBB datasets."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import uuid
import zipfile
from typing import Any

from .filesystem import is_link_or_reparse_point, is_real_directory, is_regular_nonsymlink_file


def create_dataset_package_zip(
    dataset_dir: str | Path,
    *,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    """Package a generated YOLO26-OBB dataset folder (or parent batch output) into an atomic binary .zip."""
    src = Path(dataset_dir).expanduser().resolve(strict=True)
    if is_link_or_reparse_point(src) or not is_real_directory(src):
        raise ValueError(f"Dataset directory is invalid: {dataset_dir}")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", src.name).strip("._-") or "solarpv_dataset"
    target_zip = Path(output_path).expanduser().resolve() if output_path else (src.parent / f"{safe_name}.zip")
    target_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = target_zip.with_name(f".{target_zip.name}.{uuid.uuid4().hex[:8]}.tmp")

    file_count = 0
    try:
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for item in sorted(src.rglob("*"), key=lambda p: p.as_posix()):
                if is_link_or_reparse_point(item) or not is_regular_nonsymlink_file(item):
                    continue
                if item == target_zip or item.suffix.lower() in {".tmp", ".zip"}:
                    continue
                rel = item.relative_to(src).as_posix()
                zf.write(item, f"{safe_name}/{rel}")
                file_count += 1
            zf.writestr(
                f"{safe_name}/package_receipt.json",
                json.dumps({
                    "schema_version": "1.0.0",
                    "dataset_name": src.name,
                    "files_packaged": file_count,
                    "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }, indent=2),
            )
        from .core.filesystem import atomic_replace_with_retry
        atomic_replace_with_retry(tmp_zip, target_zip)
    finally:
        tmp_zip.unlink(missing_ok=True)

    h = hashlib.sha256()
    with target_zip.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return {
        "file_name": target_zip.name,
        "zip_path": str(target_zip),
        "files_packaged": file_count,
        "sha256": h.hexdigest(),
        "file_size_bytes": int(target_zip.stat().st_size),
    }
