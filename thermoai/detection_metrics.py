"""Score final issue polygons against reference OBBs before review modifies rows."""
from __future__ import annotations

from collections import Counter
from typing import Iterable

from shapely import Polygon, STRtree


def detection_counts(tp: int, fp: int, fn: int) -> dict:
    """Execute detection counts."""
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None,
    }


def score_issue_detections(
    references: Iterable[tuple[Polygon, int]],
    predictions: Iterable[tuple[Polygon, int, float]],
) -> dict:
    """Greedy confidence-ranked, same-class, one-to-one polygon IoU >= 0.50.

    Inputs share a coordinate system. Precision assumes complete reference labels.
    Counts refer to the submitted predictions at their actual operating threshold.
    """
    refs = list(references)
    tree = STRtree([poly for poly, _ in refs])
    available = set(range(len(refs)))
    positives = Counter(cls for _, cls in refs)
    predicted: Counter[int] = Counter()
    hits: Counter[int] = Counter()
    for poly, cls, _ in sorted(predictions, key=lambda row: -row[2]):
        predicted[cls] += 1
        best = None
        best_iou = 0.5
        for index in sorted(map(int, tree.query(poly))):
            ref, expected = refs[index]
            if expected != cls or index not in available:
                continue
            intersection = poly.intersection(ref).area
            union = poly.area + ref.area - intersection
            iou = intersection / union if union else 0.0
            if iou > best_iou or (best is None and iou == best_iou):
                best, best_iou = index, iou
        if best is not None:
            available.remove(best)
            hits[cls] += 1
    tp = sum(hits.values())
    return {
        **detection_counts(tp, sum(predicted.values()) - tp, len(available)),
        "iou_threshold": 0.5,
        "classes": {
            str(c): detection_counts(hits[c], predicted[c] - hits[c], positives[c] - hits[c])
            for c in sorted(positives.keys() | predicted.keys())
        },
    }
