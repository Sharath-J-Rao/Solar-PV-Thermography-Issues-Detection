"""Low-overhead, batch-level training telemetry written beside the run artifacts."""
from __future__ import annotations
import logging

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


def _atomic_write_json(target: Path, payload: dict[str, Any], *, prefix: str) -> None:
    """Atomically write JSON payload to target without following links/reparse points."""
    folder = target.parent
    if is_link_or_reparse_point(folder):
        raise OSError("Training run directory cannot be a link or reparse point.")
    folder.mkdir(parents=True, exist_ok=True)
    if is_link_or_reparse_point(target):
        raise OSError(f"Metrics file cannot be a link or reparse point: {target.name}")
    encoded = json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    descriptor, temporary_name = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=folder)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = -1
            stream.write(encoded)
        if is_link_or_reparse_point(temporary):
            raise OSError("Metrics temp file became a link or reparse point.")
        # HR-87-OVERNIGHT-STABILITY: Retry transient Windows WinError 5/32 locks when UI polls live metrics.
        from .core.filesystem import atomic_replace_with_retry
        atomic_replace_with_retry(temporary, target, max_retries=6, retry_delay_seconds=0.05)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 73")


def write_live_batch_metrics(
    trainer: Any,
    run_dir: str | Path | None = None,
    *,
    stage_info: dict[str, Any] | None = None,
    batch_override: int | None = None,
    batches_override: int | None = None,
) -> dict[str, Any] | None:
    """Atomically publish the latest batch's moving loss and optimizer learning rates."""
    raw_dir = run_dir or getattr(trainer, "save_dir", None)
    if not raw_dir:
        return None
    folder = Path(raw_dir).expanduser().absolute()
    target = folder / "live_metrics.json"

    epoch = max(1, int(getattr(trainer, "epoch", 0) or 0) + 1)
    if batch_override is not None:
        batch = max(0, int(batch_override))
    else:
        batch_index = getattr(trainer, "batch_i", None)
        batch = max(0, int(batch_index) + 1) if batch_index is not None else 0
    raw_nb = batches_override if batches_override is not None else getattr(trainer, "nb", None)
    if not raw_nb:
        t_loader = getattr(trainer, "train_loader", None)
        if t_loader is not None:
            try:
                raw_nb = len(t_loader)
            except Exception:
                raw_nb = 0
    batches = max(0, int(raw_nb or 0))
    if batches:
        batch = min(batch, batches)
    epochs = max(0, int(getattr(trainer, "epochs", 0) or 0))
    losses: dict[str, float] = {}
    # At batch == 0 (on_train_epoch_start), trainer.tloss holds the previous epoch's CUDA tensor;
    # skip reading it so epoch start neither flashes stale Epoch N-1 losses nor triggers a D2H sync.
    tloss_val = None if batch == 0 else getattr(trainer, "tloss", None)
    label_loss_fn = getattr(trainer, "label_loss_items", None)
    if tloss_val is not None and callable(label_loss_fn):
        try:
            labeled = label_loss_fn(tloss_val, prefix="train")
            if isinstance(labeled, dict):
                for k, v in labeled.items():
                    nums = _plain_numbers(v)
                    if nums and math.isfinite(nums[0]):
                        losses[str(k)] = nums[0]
        except Exception:
            losses = {}
    fallback_names = getattr(trainer, "loss_names", None) or ("box_loss", "cls_loss", "dfl_loss", "angle_loss")
    if not losses:
        losses = _named_values(fallback_names, tloss_val, "loss")
    if not losses and batch > 0:
        losses = _named_values(fallback_names, getattr(trainer, "loss_items", None), "loss")
    learning_rates = _named_values(
        list((getattr(trainer, "lr", None) or {}).keys()),
        list((getattr(trainer, "lr", None) or {}).values()),
        "lr",
    )
    if epochs > 0:
        epoch = min(epoch, epochs)
    branch_telemetry: dict[str, Any] | None = None
    if batch > 0:
        model_obj = getattr(trainer, "model", None)
        base_m = getattr(model_obj, "module", model_obj) if model_obj is not None else None
        raw_bt = getattr(base_m, "_last_branch_loss_telemetry", None)
        if isinstance(raw_bt, dict):
            branch_telemetry = dict(raw_bt)
    payload: dict[str, Any] = {
        "epoch": epoch,
        "epochs": epochs,
        "batch": batch,
        "batches": batches,
        "progress_percent": round((batch / batches) * 100.0, 2) if batches and batch else None,
        "losses": losses,
        "learning_rates": learning_rates,
        "updated_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        **({"branch_losses": branch_telemetry} if branch_telemetry is not None else {}),
    }
    if isinstance(stage_info, dict) and stage_info:
        payload["stage"] = dict(stage_info)
    _atomic_write_json(target, payload, prefix=".live_metrics-")
    return payload


def _safe_finite_float(value: Any, decimals: int = 5) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, decimals)


def summarize_classwise_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute macro-averaged precision, recall, mAP50, and mAP50-95 over evaluated rows."""
    evaluated = [
        row for row in rows
        if row.get("map50") is not None and row.get("map50_95") is not None
    ]
    if not evaluated:
        return {
            "class_count": 0,
            "total_instances": 0,
            "precision": None,
            "recall": None,
            "map50": None,
            "map50_95": None,
            "classes": [],
        }

    def _mean(key: str) -> float | None:
        vals = [float(r[key]) for r in evaluated if r.get(key) is not None and math.isfinite(float(r[key]))]
        return round(sum(vals) / len(vals), 5) if vals else None

    return {
        "class_count": len(evaluated),
        "total_instances": sum(int(r.get("instances") or 0) for r in evaluated),
        "precision": _mean("precision"),
        "recall": _mean("recall"),
        "map50": _mean("map50"),
        "map50_95": _mean("map50_95"),
        "classes": [str(r.get("class_name") or r.get("class_index")) for r in evaluated],
    }


def extract_classwise_metrics(source: Any, *, epoch: int | None = None) -> dict[str, Any] | None:
    """Extract per-class P, R, mAP50, mAP50-95, and instance counts from Ultralytics metrics."""
    validator = getattr(source, "validator", None) or source
    metrics = getattr(validator, "metrics", None) or validator
    box_metric = getattr(metrics, "box", None)
    source_data = getattr(source, "data", None)
    raw_names = (
        getattr(metrics, "names", None)
        or getattr(validator, "names", None)
        or getattr(getattr(source, "model", None), "names", None)
        or (source_data.get("names") if isinstance(source_data, dict) else None)
        or {}
    )
    if isinstance(raw_names, (list, tuple)):
        names_map = {idx: str(name) for idx, name in enumerate(raw_names)}
    elif isinstance(raw_names, dict):
        names_map = {int(k): str(v) for k, v in raw_names.items()}
    else:
        names_map = {}
    if not names_map:
        try:
            from .config import canonical_class_entries
            names_map = {int(item["model_index"]): str(item["name"]) for item in canonical_class_entries()}
        except Exception:
            names_map = {}

    raw_nt_cls = getattr(metrics, "nt_per_class", None)
    if raw_nt_cls is None:
        raw_nt_cls = getattr(validator, "nt_per_class", None)
    if raw_nt_cls is None and box_metric is not None:
        raw_nt_cls = getattr(box_metric, "nt_per_class", None)
    raw_nt_img = getattr(metrics, "nt_per_image", None)
    if raw_nt_img is None:
        raw_nt_img = getattr(validator, "nt_per_image", None)
    if raw_nt_img is None and box_metric is not None:
        raw_nt_img = getattr(box_metric, "nt_per_image", None)
    nt_per_class = [int(x) if math.isfinite(x) else 0 for x in _plain_numbers(raw_nt_cls)]
    nt_per_image = [int(x) if math.isfinite(x) else 0 for x in _plain_numbers(raw_nt_img)]

    ap_indices_raw = getattr(metrics, "ap_class_index", None)
    if ap_indices_raw is None and box_metric is not None:
        ap_indices_raw = getattr(box_metric, "ap_class_index", None)
    if ap_indices_raw is None:
        ap_indices_raw = getattr(validator, "ap_class_index", None)
    ap_indices = [int(x) for x in _plain_numbers(ap_indices_raw) if math.isfinite(x)]

    class_result_fn = getattr(metrics, "class_result", None)
    if not callable(class_result_fn) and box_metric is not None:
        class_result_fn = getattr(box_metric, "class_result", None)

    evaluated_by_index: dict[int, dict[str, Any]] = {}
    if callable(class_result_fn) and ap_indices:
        for pos, cls_idx in enumerate(ap_indices):
            try:
                vals = class_result_fn(pos)
            except Exception:
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/training_live_metrics.py:268", exc_info=True)
                continue
            if not isinstance(vals, (tuple, list)) or len(vals) < 4:
                continue
            instances = nt_per_class[cls_idx] if cls_idx < len(nt_per_class) else 0
            images = nt_per_image[cls_idx] if cls_idx < len(nt_per_image) else 0
            evaluated_by_index[cls_idx] = {
                "class_index": cls_idx,
                "class_name": names_map.get(cls_idx, f"class_{cls_idx}"),
                "images": images,
                "instances": instances,
                "present": (instances > 0) if nt_per_class else True,
                "precision": _safe_finite_float(vals[0]),
                "recall": _safe_finite_float(vals[1]),
                "map50": _safe_finite_float(vals[2]),
                "map50_95": _safe_finite_float(vals[3]),
            }

    if not evaluated_by_index and box_metric is not None:
        p_arr = _plain_numbers(getattr(box_metric, "p", None))
        r_arr = _plain_numbers(getattr(box_metric, "r", None))
        ap50_arr = _plain_numbers(getattr(box_metric, "ap50", None))
        ap_arr = _plain_numbers(getattr(box_metric, "ap", None))
        metric_len = max(len(p_arr), len(r_arr), len(ap50_arr), len(ap_arr), 0)
        if ap_indices and metric_len == len(ap_indices):
            index_pairs = list(enumerate(ap_indices))
        else:
            max_len = max(metric_len, len(nt_per_class), 0)
            index_pairs = [(idx, idx) for idx in range(max_len)]
        for pos, cls_idx in index_pairs:
            inst = nt_per_class[cls_idx] if cls_idx < len(nt_per_class) else 0
            imgs = nt_per_image[cls_idx] if cls_idx < len(nt_per_image) else 0
            p_val = p_arr[pos] if pos < len(p_arr) else float("nan")
            r_val = r_arr[pos] if pos < len(r_arr) else float("nan")
            m50_val = ap50_arr[pos] if pos < len(ap50_arr) else float("nan")
            m95_val = ap_arr[pos] if pos < len(ap_arr) else float("nan")
            has_finite = any(math.isfinite(v) for v in (p_val, r_val, m50_val, m95_val))
            if inst > 0 or has_finite:
                # Ultralytics skips metrics.process() on validation epochs with 0 true positives
                # (leaving p/r/ap50/ap empty even though nt_per_class > 0 was evaluated).
                zero_tp_eval = inst > 0 and not has_finite
                evaluated_by_index[cls_idx] = {
                    "class_index": cls_idx,
                    "class_name": names_map.get(cls_idx, f"class_{cls_idx}"),
                    "images": imgs,
                    "instances": inst,
                    "present": (inst > 0) if nt_per_class else any(math.isfinite(v) for v in (m50_val, m95_val)),
                    "precision": 0.0 if zero_tp_eval else _safe_finite_float(p_val),
                    "recall": 0.0 if zero_tp_eval else _safe_finite_float(r_val),
                    "map50": 0.0 if zero_tp_eval else _safe_finite_float(m50_val),
                    "map50_95": 0.0 if zero_tp_eval else _safe_finite_float(m95_val),
                }

    # Backfill any ground-truth validation class (nt_per_class > 0) omitted from ap_class_index
    # (for example when box_metric is None or ap_per_class skipped 0-TP epochs).
    for cls_idx, inst in enumerate(nt_per_class):
        if inst > 0 and cls_idx not in evaluated_by_index:
            imgs = nt_per_image[cls_idx] if cls_idx < len(nt_per_image) else 0
            evaluated_by_index[cls_idx] = {
                "class_index": cls_idx,
                "class_name": names_map.get(cls_idx, f"class_{cls_idx}"),
                "images": imgs,
                "instances": inst,
                "present": True,
                "precision": 0.0,
                "recall": 0.0,
                "map50": 0.0,
                "map50_95": 0.0,
            }

    if not evaluated_by_index:
        return None

    all_indices = sorted(set(names_map.keys()) | set(evaluated_by_index.keys()))
    rows: list[dict[str, Any]] = []
    for cls_idx in all_indices:
        if cls_idx in evaluated_by_index:
            rows.append(evaluated_by_index[cls_idx])
        else:
            instances = nt_per_class[cls_idx] if cls_idx < len(nt_per_class) else 0
            images = nt_per_image[cls_idx] if cls_idx < len(nt_per_image) else 0
            rows.append({
                "class_index": cls_idx,
                "class_name": names_map.get(cls_idx, f"class_{cls_idx}"),
                "images": images,
                "instances": instances,
                "present": instances > 0,
                "precision": None,
                "recall": None,
                "map50": None,
                "map50_95": None,
            })

    evaluated_rows = [row for row in rows if row["map50"] is not None]
    active_rows = [row for row in evaluated_rows if int(row.get("instances") or 0) > 0]
    if not active_rows and not nt_per_class:
        active_rows = [row for row in evaluated_rows if row.get("present")]
    resolved_epoch = epoch
    if resolved_epoch is None and hasattr(source, "epoch"):
        resolved_epoch = max(1, int(getattr(source, "epoch", 0) or 0) + 1)
        total_epochs = int(getattr(source, "epochs", 0) or 0)
        if total_epochs > 0:
            resolved_epoch = min(resolved_epoch, total_epochs)

    return {
        "epoch": resolved_epoch,
        "updated_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "classes": rows,
        "summary_all": summarize_classwise_rows(evaluated_rows),
        "summary_active": summarize_classwise_rows(active_rows),
        "validation_mask": getattr(validator, "_last_val_mask_filter_summary", None),
    }


def format_classwise_log(payload: dict[str, Any]) -> str:
    """Format a compact per-class validation accuracy log table."""
    epoch = payload.get("epoch")
    header = f"Classwise validation accuracy (epoch {epoch})" if epoch is not None else "Classwise validation accuracy"
    active = [row for row in (payload.get("classes") or []) if row.get("map50") is not None]
    lines = [
        header,
        f"{'Class':<28} {'Img':>5} {'Inst':>6} {'P':>7} {'R':>7} {'mAP50':>7} {'mAP50-95':>8}",
    ]
    for row in active:
        p = f"{row['precision']:.4f}" if row.get("precision") is not None else "   n/a"
        r = f"{row['recall']:.4f}" if row.get("recall") is not None else "   n/a"
        m50 = f"{row['map50']:.4f}" if row.get("map50") is not None else "   n/a"
        m95 = f"{row['map50_95']:.4f}" if row.get("map50_95") is not None else "    n/a"
        lines.append(
            f"{str(row['class_name'])[:28]:<28} {int(row.get('images') or 0):>5} "
            f"{int(row.get('instances') or 0):>6} {p:>7} {r:>7} {m50:>7} {m95:>8}"
        )
    s_act = payload.get("summary_active") or {}
    if s_act.get("class_count"):
        def _fmt(val: Any) -> str:
            return f"{float(val):.4f}" if val is not None else "n/a"
        lines.append(
            f"Active-classes mean ({s_act['class_count']} classes, {s_act['total_instances']} inst): "
            f"P={_fmt(s_act.get('precision'))} R={_fmt(s_act.get('recall'))} "
            f"mAP50={_fmt(s_act.get('map50'))} mAP50-95={_fmt(s_act.get('map50_95'))}"
        )
    return "\n".join(lines)


def write_classwise_metrics(
    trainer: Any,
    run_dir: str | Path | None = None,
    *,
    stage_info: dict[str, Any] | None = None,
    epoch: int | None = None,
    technology_filter: str | None = None,
    extracted_payload: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Atomically write classwise_metrics.json beside the run artifacts with optional technology consolidation."""
    raw_dir = run_dir or getattr(trainer, "save_dir", None)
    if not raw_dir:
        return None
    payload = dict(extracted_payload) if isinstance(extracted_payload, dict) else extract_classwise_metrics(trainer, epoch=epoch)
    if payload is None:
        return None
    if technology_filter and isinstance(payload.get("classes"), list):
        from .module_types import consolidate_classwise_rows_for_technology
        c_rows = consolidate_classwise_rows_for_technology(payload["classes"], str(technology_filter))
        eval_r = [r for r in c_rows if r.get("map50") is not None and not r.get("consolidated_into")]
        act_r = [r for r in eval_r if int(r.get("instances") or 0) > 0]
        payload["technology_filter"] = str(technology_filter)
        payload["classes"] = c_rows
        payload["summary_all"] = summarize_classwise_rows(eval_r)
        payload["summary_active"] = summarize_classwise_rows(act_r)
    if isinstance(stage_info, dict) and stage_info:
        payload["stage"] = dict(stage_info)
    folder = Path(raw_dir).expanduser().absolute()
    _atomic_write_json(folder / "classwise_metrics.json", payload, prefix=".classwise_metrics-")
    if isinstance(payload.get("classes"), list) and payload["classes"]:
        try:
            from .recall_recovery import write_class_conf_thresholds
            write_class_conf_thresholds(folder, payload["classes"])
        except Exception:
            logging.getLogger(__name__).debug("Per-class threshold calibration export skipped", exc_info=True)
    return payload
