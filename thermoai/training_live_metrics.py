"""Low-overhead, batch-level training telemetry written beside the run artifacts."""
from __future__ import annotations

import json
import math
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .filesystem import is_link_or_reparse_point


def _plain_numbers(value: Any) -> list[float]:
    """Convert tensor/list/scalar values while preserving invalid-value positions."""
    if hasattr(value, "detach"):
        value = value.detach()
    if hasattr(value, "cpu"):
        value = value.cpu()
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, (int, float)):
        values = [value]
    elif isinstance(value, (tuple, list)):
        values = list(value)
    else:
        return []
    output: list[float] = []
    for item in values:
        try:
            number = float(item)
        except (TypeError, ValueError, OverflowError):
            output.append(float('nan'))
            continue
        output.append(number)
    return output


def _named_values(names: Any, values: Any, prefix: str) -> dict[str, float]:
    numbers = _plain_numbers(values)
    labels = list(names) if isinstance(names, (list, tuple)) else []
    return {
        (str(labels[index]) if index < len(labels) and str(labels[index]).strip() else f"{prefix}_{index + 1}"): number
        for index, number in enumerate(numbers) if math.isfinite(number)
    }


def write_live_batch_metrics(trainer: Any, run_dir: str | Path | None = None) -> dict[str, Any] | None:
    """Atomically publish the latest batch's moving loss and optimizer learning rates."""
    raw_dir = run_dir or getattr(trainer, "save_dir", None)
    if not raw_dir:
        return None
    folder = Path(raw_dir).expanduser().absolute()
    if is_link_or_reparse_point(folder):
        raise OSError("Training run directory cannot be a link or reparse point.")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "live_metrics.json"
    if is_link_or_reparse_point(target):
        raise OSError("Live training metrics file cannot be a link or reparse point.")

    epoch = max(1, int(getattr(trainer, "epoch", 0) or 0) + 1)
    batch_index = getattr(trainer, "batch_i", None)
    batch = max(0, int(batch_index) + 1) if batch_index is not None else 0
    batches = max(0, int(getattr(trainer, "nb", 0) or 0))
    if batches:
        batch = min(batch, batches)
    epochs = max(0, int(getattr(trainer, "epochs", 0) or 0))
    losses = _named_values(getattr(trainer, "loss_names", None), getattr(trainer, "tloss", None), "loss")
    if not losses:
        losses = _named_values(getattr(trainer, "loss_names", None), getattr(trainer, "loss_items", None), "loss")
    learning_rates = _named_values(
        list((getattr(trainer, "lr", None) or {}).keys()),
        list((getattr(trainer, "lr", None) or {}).values()),
        "lr",
    )
    payload = {
        "epoch": epoch,
        "epochs": epochs,
        "batch": batch,
        "batches": batches,
        "progress_percent": round((batch / batches) * 100.0, 2) if batches and batch else None,
        "losses": losses,
        "learning_rates": learning_rates,
        "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    encoded = json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    descriptor, temporary_name = tempfile.mkstemp(prefix=".live_metrics-", suffix=".tmp", dir=folder)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = -1
            stream.write(encoded)
            # This is an ephemeral dashboard snapshot, not durable training state.
            # Closing the file flushes userspace buffers; an fsync on every batch
            # would synchronously stall the training process and GPU input pipeline.
        if is_link_or_reparse_point(temporary):
            raise OSError("Live training metrics temp file became a link or reparse point.")
        os.replace(temporary, target)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return payload
