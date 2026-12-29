"""Batch-process accuracy feedback loop.

Turns the per-site ``strict_detection_metrics`` produced by the Batch Process (model detections
scored against the manual GeoJSON *before* the manual annotations are imported) into:

* ``batch_score_report.json``   - per-class precision / recall / F1 across all scored sites.
* ``training_feedback.json``    - per-class extra repeats for reviewed missed-issue images of weak
                                  classes (consumed by ``prepare_virtual_dataset``).
* ``confidence_calibration.json`` - per-class isotonic calibration of detector confidence.

A site that was already scored in an earlier batch is reported but never counted twice: after the
model has trained on a site's annotations, re-scoring it would be optimistic.

Pure Python, no FastAPI/torch imports.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

FEEDBACK_DIRNAME = "batch_feedback"
MAX_OUTCOMES_PER_SITE = 5000
_LOG = logging.getLogger(__name__)


def feedback_dir(app_home: str | Path, project_id: str) -> Path:
    safe = "".join(ch for ch in str(project_id) if ch.isalnum() or ch in "-_") or "default"
    return Path(app_home) / FEEDBACK_DIRNAME / safe


def site_key(tif_path: str, geojson_path: str | None) -> str:
    raw = json.dumps([str(tif_path), str(geojson_path or "")], separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _counts(tp: int, fp: int, fn: int) -> dict[str, Any]:
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None,
    }


def aggregate_class_scores(site_states: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Sum per-class TP/FP/FN over sites. ``site_states`` hold ``classes: {cls: {tp, fp, fn}}``."""
    totals: dict[str, dict[str, int]] = {}
    for site in site_states:
        for cls, c in (site.get("classes") or {}).items():
            row = totals.setdefault(str(cls), {"tp": 0, "fp": 0, "fn": 0})
            for k in ("tp", "fp", "fn"):
                row[k] += int(c.get(k) or 0)
    classes = {c: _counts(r["tp"], r["fp"], r["fn"]) for c, r in sorted(totals.items(), key=lambda kv: int(kv[0]))}
    tp = sum(r["tp"] for r in totals.values())
    fp = sum(r["fp"] for r in totals.values())
    fn = sum(r["fn"] for r in totals.values())
    f1s = [v["f1"] for v in classes.values() if v["f1"] is not None]
    return {
        "overall": _counts(tp, fp, fn),
        "macro_f1": (sum(f1s) / len(f1s)) if f1s else None,
        "classes": classes,
    }


def build_training_feedback(aggregate: dict[str, Any], *, min_support: int = 5, max_extra: int = 2) -> dict[str, Any]:
    """Map weak classes to extra repeats of their reviewed missed-issue images.

    Recall below 0.50 -> +2, below 0.75 -> +1 (capped at ``max_extra``). Classes with fewer than
    ``min_support`` reference issues (tp + fn) are left alone: their recall is too noisy to act on.
    Precision problems are flagged only; false positives already become hard negatives upstream.
    """
    classes: dict[str, Any] = {}
    for cls, m in (aggregate.get("classes") or {}).items():
        support = int(m["tp"]) + int(m["fn"])
        recall, precision = m.get("recall"), m.get("precision")
        extra, status = 0, "ok"
        if support < min_support:
            status = "insufficient_support"
        elif recall is not None and recall < 0.50:
            extra, status = 2, "weak_recall"
        elif recall is not None and recall < 0.75:
            extra, status = 1, "low_recall"
        classes[cls] = {
            "support": support, "recall": recall, "precision": precision,
            "missed_repeat_extra": min(int(max_extra), extra), "status": status,
            "high_false_positives": bool(precision is not None and m["tp"] + m["fp"] >= min_support and precision < 0.70),
        }
    return {"min_support": min_support, "max_extra": max_extra, "classes": classes}


def class_repeat_extra(feedback: dict[str, Any] | None) -> dict[int, int]:
    out: dict[int, int] = {}
    for cls, row in ((feedback or {}).get("classes") or {}).items():
        try:
            extra = int(row.get("missed_repeat_extra") or 0)
            if extra > 0:
                out[int(cls)] = extra
        except (TypeError, ValueError):
            continue
    return out


def extra_repeats_for_image(extra_by_class: dict[int, int] | None, class_pairs: Iterable[Sequence[int]]) -> int:
    """Extra repeats for one image: the largest boost among the classes it contains."""
    if not extra_by_class:
        return 0
    best = 0
    for pair in class_pairs or ():
        try:
            best = max(best, int(extra_by_class.get(int(pair[0]), 0)))
        except (TypeError, ValueError, IndexError):
            continue
    return best


# ---------------------------------------------------------------- calibration
def fit_isotonic(points: Sequence[tuple[float, int]]) -> list[list[float]]:
    """Pool-adjacent-violators fit of P(hit | confidence). Returns ``[[conf_upper, p], ...]``."""
    pts = sorted((float(c), int(h)) for c, h in points)
    blocks: list[list[float]] = []  # [sum_hits, count, max_conf]
    for conf, hit in pts:
        blocks.append([hit, 1, conf])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            hits, n, cmax = blocks.pop()
            blocks[-1][0] += hits
            blocks[-1][1] += n
            blocks[-1][2] = cmax
    return [[round(b[2], 6), round(b[0] / b[1], 6)] for b in blocks]


def apply_calibration(calibration: dict[str, Any] | None, class_id: int, confidence: float) -> float | None:
    """Calibrated probability for ``confidence`` or ``None`` when the class has no fit."""
    curve = ((calibration or {}).get("classes") or {}).get(str(int(class_id)))
    if not curve:
        return None
    for upper, p in curve:
        if confidence <= upper:
            return float(p)
    return float(curve[-1][1])


def expected_calibration_error(points: Sequence[tuple[float, int]], bins: int = 10) -> float | None:
    if not points:
        return None
    total = len(points)
    err = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        sel = [(c, h) for c, h in points if lo <= c < hi or (b == bins - 1 and c == 1.0)]
        if sel:
            err += len(sel) / total * abs(sum(h for _, h in sel) / len(sel) - sum(c for c, _ in sel) / len(sel))
    return err


def build_calibration(outcomes: Iterable[Sequence[float]], *, min_samples: int = 30) -> dict[str, Any]:
    """``outcomes`` rows are ``[class_id, confidence, hit]``."""
    by_class: dict[str, list[tuple[float, int]]] = {}
    for row in outcomes:
        by_class.setdefault(str(int(row[0])), []).append((float(row[1]), int(row[2])))
    classes: dict[str, Any] = {}
    quality: dict[str, Any] = {}
    for cls, pts in sorted(by_class.items(), key=lambda kv: int(kv[0])):
        if len(pts) < min_samples or len({h for _, h in pts}) < 2:
            quality[cls] = {"samples": len(pts), "status": "insufficient_samples"}
            continue
        curve = fit_isotonic(pts)
        classes[cls] = curve
        quality[cls] = {
            "samples": len(pts), "status": "fitted", "ece_raw": expected_calibration_error(pts),
            "ece_calibrated": expected_calibration_error(
                [(apply_calibration({"classes": {cls: curve}}, int(cls), c) or c, h) for c, h in pts]),
        }
    return {"min_samples": min_samples, "classes": classes, "quality": quality}


# ------------------------------------------------------------- persistence
def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _write_json(path: Path, doc: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_training_feedback(app_home: str | Path, project_id: str) -> dict[str, Any] | None:
    return _read_json(feedback_dir(app_home, project_id) / "training_feedback.json")


def load_calibration(app_home: str | Path, project_id: str) -> dict[str, Any] | None:
    return _read_json(feedback_dir(app_home, project_id) / "confidence_calibration.json")


def write_batch_feedback(
    app_home: str | Path, project_id: str, sites: Iterable[dict[str, Any]],
    *, min_support: int = 5, min_calibration_samples: int = 30,
) -> dict[str, Any]:
    """Merge this batch's per-site scores into the project's persistent state and rewrite reports.

    Each ``sites`` item: ``{site_label, tif_path, geojson_path, metrics}`` where ``metrics`` is the
    ``strict_detection_metrics`` dict (optionally with ``outcomes`` rows ``[class, conf, hit]``).
    """
    root = feedback_dir(app_home, project_id)
    state = _read_json(root / "scores_state.json") or {"sites": {}}
    known: dict[str, Any] = state.setdefault("sites", {})
    added, repeated = [], []
    for site in sites:
        metrics = site.get("metrics") or {}
        if not metrics.get("classes"):
            continue
        key = site_key(site.get("tif_path", ""), site.get("geojson_path"))
        if key in known:
            repeated.append(site.get("site_label"))
            continue
        known[key] = {
            "site_label": site.get("site_label"),
            "scored_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "classes": {c: {k: int(v.get(k) or 0) for k in ("tp", "fp", "fn")} for c, v in metrics["classes"].items()},
            "outcomes": [list(map(float, r)) for r in (metrics.get("outcomes") or [])[:MAX_OUTCOMES_PER_SITE]],
        }
        added.append(site.get("site_label"))
    states = list(known.values())
    aggregate = aggregate_class_scores(states)
    feedback = build_training_feedback(aggregate, min_support=min_support)
    calibration = build_calibration((o for s in states for o in s.get("outcomes", [])), min_samples=min_calibration_samples)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    report = {
        "generated_utc": stamp, "project_id": project_id, "sites_scored": len(states),
        "sites_added_this_batch": added, "sites_already_scored_skipped": repeated,
        "note": "Scores use detections made BEFORE the batch's manual annotations were imported. "
                "A site already used for training is not re-counted.",
        **aggregate,
    }
    _write_json(root / "scores_state.json", state)
    _write_json(root / "batch_score_report.json", report)
    _write_json(root / "training_feedback.json", {"generated_utc": stamp, **feedback})
    _write_json(root / "confidence_calibration.json", {"generated_utc": stamp, **calibration})
    boosted = {c: r["missed_repeat_extra"] for c, r in feedback["classes"].items() if r["missed_repeat_extra"]}
    return {
        "report_dir": str(root), "sites_scored": len(states), "added": added, "skipped_repeat": repeated,
        "macro_f1": aggregate["macro_f1"], "overall": aggregate["overall"], "boosted_classes": boosted,
        "calibrated_classes": sorted(calibration["classes"], key=int),
    }
