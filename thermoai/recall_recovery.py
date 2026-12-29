"""Conservative-loop recall recovery policy & per-class threshold calibration (Rev 2.5 Section 15.2).

Addresses high-precision / declining-recall drift on imbalanced thermal solar PV datasets via:
1. Asymmetric positive class weighting (`cls_pw = 1.45`, clamped to `[1.0, 2.0]`).
2. Hard-negative / empty background tile cap (`<= 10%` of epoch samples).
3. Warm fine-tune hyperparameter preset (`AdamW`, `lr0=2.0e-4`, `warmup_epochs=0.5`, `val_period=1`).
4. Per-class validation-calibrated confidence thresholds (`class_conf_thresholds.json`).
"""
from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any

from .core.filesystem import atomic_write_json
from .core.time_utils import utc_now_iso

logger = logging.getLogger(__name__)

RECALL_RECOVERY_DEFAULT_CLS_PW: float = 1.45
MAX_BACKGROUND_NEGATIVE_TILE_FRACTION: float = 0.10
UNDER_RECALLED_PRIORITY_CLASSES: frozenset[str] = frozenset({
    "string_failure",
    "combiner_box_offline",
    "missing_module",
    "substring_short_circuit",
    "module_failure",
})


def cap_hard_negative_tile_count(
    positive_tile_count: int,
    candidate_negative_count: int,
    *,
    max_fraction: float = MAX_BACKGROUND_NEGATIVE_TILE_FRACTION,
) -> int:
    """Cap pure-background/hard-negative tiles so they never exceed `max_fraction` (default 10%) of total epoch samples."""
    pos = max(0, int(positive_tile_count))
    cand_neg = max(0, int(candidate_negative_count))
    frac = max(0.0, min(0.50, float(max_fraction)))
    if pos == 0 or cand_neg == 0 or frac <= 0.0:
        return 0
    # neg / (pos + neg) <= frac  =>  neg <= pos * frac / (1 - frac)
    max_neg = int(math.floor((pos * frac) / max(1e-6, 1.0 - frac)))
    return min(cand_neg, max(0, max_neg))


def recommend_warm_finetune_hparams(
    base_checkpoint: str | Path | None,
    *,
    lr0: float | None = None,
    cls_pw: float | None = None,
    is_recall_recovery: bool = True,
) -> dict[str, Any]:
    """Return conservative-loop-safe warm fine-tune hyperparameters avoiding Epoch-2 LR shock."""
    is_warm = bool(base_checkpoint and str(base_checkpoint).strip())
    eff_lr0 = float(lr0) if (lr0 is not None and math.isfinite(float(lr0)) and 1e-6 <= float(lr0) <= 2e-3) else (2.0e-4 if is_warm else 5.0e-4)
    eff_cls_pw = float(cls_pw) if (cls_pw is not None and math.isfinite(float(cls_pw))) else (RECALL_RECOVERY_DEFAULT_CLS_PW if is_recall_recovery else 1.0)
    eff_cls_pw = round(max(1.0, min(2.0, eff_cls_pw)), 3)
    return {
        "optimizer": "AdamW",
        "lr0": eff_lr0,
        "lrf": 0.05 if is_warm else 0.01,
        "warmup_epochs": 0.5 if is_warm else 3.0,
        "val_period": 1,
        "cls_pw": eff_cls_pw,
        "copy_paste": 0.30 if is_recall_recovery else 0.0,
        "mosaic": 1.0 if is_recall_recovery else 0.5,
        "close_mosaic": 3 if is_recall_recovery else 5,
        "max_background_negative_fraction": MAX_BACKGROUND_NEGATIVE_TILE_FRACTION,
    }


def calibrate_per_class_conf_thresholds(
    classwise_rows: list[dict[str, Any]],
    *,
    default_conf: float = 0.25,
    min_conf: float = 0.15,
    max_conf: float = 0.55,
) -> dict[str, Any]:
    """Derive per-class inference confidence thresholds from validation Precision/Recall balance.

    High-precision / low-recall classes (`P >= 0.75` and `R < 0.50`) receive lower Pass-1 thresholds
    (down to `0.18..0.20`) so recall improves while downstream YOLOE/VLM gates remove false positives.
    Low-precision / high-recall noisy classes (`P < 0.45` and `R >= 0.65`) receive tighter thresholds.
    """
    base = max(float(min_conf), min(float(max_conf), float(default_conf)))
    thresholds_by_name: dict[str, float] = {}
    thresholds_by_index: dict[str, float] = {}
    details: list[dict[str, Any]] = []

    for row in classwise_rows or []:
        if not isinstance(row, dict):
            continue
        cname = str(row.get("class_name") or row.get("name") or "").strip()
        if not cname:
            continue
        cidx = row.get("class_index") if row.get("class_index") is not None else row.get("index")
        try:
            inst = int(row.get("instances") or 0)
        except (TypeError, ValueError):
            inst = 0
        p_raw, r_raw = row.get("precision"), row.get("recall")
        try:
            p_val = float(p_raw) if p_raw is not None else None
            r_val = float(r_raw) if r_raw is not None else None
        except (TypeError, ValueError):
            p_val, r_val = None, None

        conf = base
        rationale = "default"
        if inst >= 3 and p_val is not None and r_val is not None and math.isfinite(p_val) and math.isfinite(r_val):
            gap = p_val - r_val
            if p_val >= 0.75 and r_val < 0.50:
                # Conservative high-precision/low-recall regime -> lower threshold to lift recall
                conf = max(min_conf, min(0.20, base - 0.15 * min(0.6, max(0.0, gap))))
                rationale = "high_precision_low_recall_recovery"
            elif gap >= 0.20 and p_val >= 0.65:
                conf = max(min_conf, base - 0.05)
                rationale = "precision_heavy_relaxation"
            elif p_val < 0.45 and r_val >= 0.65:
                conf = min(max_conf, base + 0.10)
                rationale = "low_precision_tightening"
            elif cname in UNDER_RECALLED_PRIORITY_CLASSES and r_val < 0.60 and p_val >= 0.60:
                conf = max(min_conf, min(0.20, base - 0.05))
                rationale = "priority_class_recall_floor"

        conf = round(max(float(min_conf), min(float(max_conf), conf)), 4)
        thresholds_by_name[cname] = conf
        if cidx is not None and not isinstance(cidx, bool):
            thresholds_by_index[str(int(cidx))] = conf
        details.append({
            "class_name": cname,
            "class_index": (int(cidx) if (cidx is not None and not isinstance(cidx, bool)) else None),
            "instances": inst,
            "precision": p_val,
            "recall": r_val,
            "conf_threshold": conf,
            "rationale": rationale,
        })

    return {
        "schema_version": "1.0.0",
        "generated_utc": utc_now_iso(),
        "default_conf": round(base, 4),
        "thresholds_by_name": thresholds_by_name,
        "thresholds_by_index": thresholds_by_index,
        "classes": details,
    }


def write_class_conf_thresholds(
    run_dir: str | Path,
    classwise_rows: list[dict[str, Any]],
    *,
    default_conf: float = 0.25,
) -> dict[str, Any] | None:
    """Calibrate and atomically write `class_conf_thresholds.json` beside training run outputs."""
    if not run_dir or not classwise_rows:
        return None
    doc = calibrate_per_class_conf_thresholds(classwise_rows, default_conf=default_conf)
    out_path = Path(run_dir).expanduser().absolute() / "class_conf_thresholds.json"
    atomic_write_json(out_path, doc, indent=2, ensure_ascii=False)
    return doc


def load_class_conf_thresholds_for_weights(weights_path: str | Path | None) -> dict[int, float] | None:
    """Load sibling `class_conf_thresholds.json` beside a trained model checkpoint (`weights/best.pt` or run dir)."""
    if not weights_path:
        return None
    import json as _json
    wp = Path(weights_path).expanduser()
    candidates = [wp.parent / "class_conf_thresholds.json", wp.parent.parent / "class_conf_thresholds.json"]
    for cand in candidates:
        try:
            if not cand.is_file():
                continue
            doc = _json.loads(cand.read_text(encoding="utf-8"))
            raw_map = doc.get("thresholds_by_index") if isinstance(doc, dict) else None
            if not isinstance(raw_map, dict) or not raw_map:
                continue
            parsed: dict[int, float] = {}
            for k, v in raw_map.items():
                try:
                    idx = int(k)
                    fv = float(v)
                    if math.isfinite(fv) and 0.05 <= fv <= 0.95:
                        parsed[idx] = round(fv, 4)
                except (TypeError, ValueError):
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/recall_recovery.py:191", exc_info=True)
                    continue
            if parsed:
                return parsed
        except Exception:
            logger.debug("Could not load per-class thresholds from %s", cand, exc_info=True)
    return None
