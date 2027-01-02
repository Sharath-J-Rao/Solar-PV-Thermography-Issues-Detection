"""SOLARVQA-inspired visual-grounding benchmark adapted for HelioRise thermal VLM evals.

Measures normal accuracy, shuffled-image control accuracy (detects text-prior shortcuts),
format validity, latency, error modes, top confusions, and per-class/technology breakdowns
on heldout_site_eval.jsonl.
"""
from __future__ import annotations

import json
import random
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable


def load_heldout_records(eval_jsonl: Path, limit: int | None = None) -> list[dict[str, Any]]:
    """Load non-empty JSONL evaluation records."""
    rows: list[dict[str, Any]] = []
    for raw in eval_jsonl.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        obj = json.loads(line)
        if isinstance(obj, dict):
            rows.append(obj)
            if limit and len(rows) >= limit:
                break
    return rows


def extract_predicted_class(text: str) -> tuple[str | None, bool]:
    """Return (normalized_class, valid_json_format) from a model reply."""
    raw = str(text or "").strip()
    if not raw:
        return None, False
    match = re.search(r"\{.*\}", raw, flags=re.S)
    if match:
        try:
            obj = json.loads(match.group(0))
            if isinstance(obj, dict):
                for key in ("class_name", "defect_class", "label", "class", "predicted_class"):
                    val = obj.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip().lower(), True
                return None, True
        except ValueError:
            pass
    return None, False


def _ground_truth_class(row: dict[str, Any]) -> str:
    for key in ("ground_truth_class", "class_name", "label", "expected_class"):
        val = row.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().lower()
    for msg in row.get("conversations") or row.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("from") or msg.get("role") or "").strip().lower()
        if role in {"gpt", "assistant"}:
            cls, _ = extract_predicted_class(str(msg.get("value") or msg.get("content") or ""))
            if cls:
                return cls
    return ""


def make_shuffled_image_records(records: list[dict[str, Any]], seed: int = 42) -> list[dict[str, Any]]:
    """Pair each record's text/ground-truth with an image from a different class when possible."""
    if len(records) < 2:
        return [dict(r) for r in records]
    rng = random.Random(seed)
    indices = list(range(len(records)))
    shuffled: list[dict[str, Any]] = []
    for i, row in enumerate(records):
        gt = _ground_truth_class(row)
        diff = [j for j in indices if j != i and _ground_truth_class(records[j]) != gt]
        donor = rng.choice(diff) if diff else rng.choice([j for j in indices if j != i])
        copy = dict(row)
        for img_key in ("images", "image", "image_path"):
            if img_key in records[donor]:
                copy[img_key] = records[donor][img_key]
        shuffled.append(copy)
    return shuffled


def _classify_error_mode(gt: str, pred: str | None, is_json: bool, known_classes: set[str]) -> str:
    if not gt:
        return "missing_ground_truth"
    if not is_json:
        return "invalid_json"
    if pred is None:
        return "missing_class_key"
    if known_classes and pred not in known_classes:
        return "unknown_class"
    return "class_confusion"


def run_solarvqa_benchmark(
    records: list[dict[str, Any]],
    predict_fn: Callable[[dict[str, Any]], str],
    *,
    run_shuffled_control: bool = True,
    seed: int = 42,
    max_failures: int = 20,
) -> dict[str, Any]:
    """Evaluate a VLM callback on normal and shuffled-image SOLARVQA-style controls."""
    known_classes = {gt for gt in (_ground_truth_class(r) for r in records) if gt}

    def _eval_split(
        items: list[dict[str, Any]],
        collect_failures: bool,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[bool]]:
        correct = 0
        valid_json = 0
        latencies: list[float] = []
        per_class: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "correct": 0})
        per_tech: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "correct": 0})
        error_modes: Counter[str] = Counter()
        confusions: Counter[tuple[str, str]] = Counter()
        failures: list[dict[str, Any]] = []
        hits: list[bool] = []
        for row in items:
            gt = _ground_truth_class(row)
            tech = str(row.get("module_technology") or row.get("technology") or "unknown").strip().lower()
            t0 = time.monotonic()
            reply = predict_fn(row)
            latencies.append((time.monotonic() - t0) * 1000.0)
            pred, is_json = extract_predicted_class(reply)
            if is_json:
                valid_json += 1
            hit = bool(gt and pred == gt)
            hits.append(hit)
            if hit:
                correct += 1
            else:
                mode = _classify_error_mode(gt, pred, is_json, known_classes)
                error_modes[mode] += 1
                if gt and pred and pred != gt:
                    confusions[(gt, pred)] += 1
                if collect_failures and len(failures) < max_failures:
                    failures.append({
                        "ground_truth": gt,
                        "predicted": pred,
                        "valid_json": is_json,
                        "error_mode": mode,
                        "reply_preview": str(reply)[:160],
                    })
            per_class[gt or "unknown"]["total"] += 1
            per_class[gt or "unknown"]["correct"] += int(hit)
            per_tech[tech]["total"] += 1
            per_tech[tech]["correct"] += int(hit)
        n = len(items)
        summary = {
            "count": n,
            "accuracy": round(correct / n, 4) if n else 0.0,
            "json_format_rate": round(valid_json / n, 4) if n else 0.0,
            "avg_latency_ms": round(sum(latencies) / n, 1) if n else 0.0,
            "error_modes": dict(sorted(error_modes.items())),
            "top_confusions": [
                {"ground_truth": g, "predicted": p, "count": c}
                for (g, p), c in confusions.most_common(10)
            ],
            "per_class": {k: {**v, "accuracy": round(v["correct"] / v["total"], 4)} for k, v in sorted(per_class.items())},
            "per_technology": {k: {**v, "accuracy": round(v["correct"] / v["total"], 4)} for k, v in sorted(per_tech.items())},
        }
        return summary, failures, hits

    normal, failures, normal_hits = _eval_split(records, collect_failures=True)
    shuffled_summary: dict[str, Any] | None = None
    grounding_gap: float | None = None
    grounding_breakdown: dict[str, Any] | None = None
    if run_shuffled_control and len(records) >= 2:
        shuffled_items = make_shuffled_image_records(records, seed=seed)
        shuffled_summary, _, shuffled_hits = _eval_split(shuffled_items, collect_failures=False)
        grounding_gap = round(normal["accuracy"] - shuffled_summary["accuracy"], 4)
        n = len(records)
        shortcut_hits = sum(1 for s in shuffled_hits if s)
        grounding_breakdown = {
            "image_grounded_correct": sum(1 for nh, sh in zip(normal_hits, shuffled_hits) if nh and not sh),
            "text_shortcut_hits": shortcut_hits,
            "text_shortcut_rate": round(shortcut_hits / n, 4) if n else 0.0,
            "both_wrong": sum(1 for nh, sh in zip(normal_hits, shuffled_hits) if not nh and not sh),
            "shuffled_only_hit": sum(1 for nh, sh in zip(normal_hits, shuffled_hits) if not nh and sh),
        }

    return {
        "benchmark": "heliorise_solarvqa_v1",
        "normal": normal,
        "shuffled_image_control": shuffled_summary,
        "grounding_gap": grounding_gap,
        "grounding_breakdown": grounding_breakdown,
        "sample_failures": failures,
    }
