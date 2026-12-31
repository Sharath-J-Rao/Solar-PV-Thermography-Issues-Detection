"""Score final issue polygons against reference OBBs before review modifies rows."""
from __future__ import annotations

from collections import Counter, defaultdict
import math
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
    *,
    return_outcomes: bool = False,
    return_reference_matches: bool = False,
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
    reliability = defaultdict(lambda: [0, 0, 0.0])
    outcomes: list[list[float]] = []
    for poly, cls, confidence in sorted(predictions, key=lambda row: -row[2]):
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
        if return_outcomes:
            outcomes.append([cls, round(float(confidence), 4), 1 if best is not None else 0])
        # Empirical reliability only, never change a detection's raw confidence here.
        if math.isfinite(confidence) and 0 <= confidence <= 1:
            bucket = min(9, int(confidence * 10))
            evidence = reliability[(cls, bucket)]
            evidence[0] += 1
            evidence[1] += int(best is not None)
            evidence[2] += confidence
    tp = sum(hits.values())
    result = {
        **detection_counts(tp, sum(predicted.values()) - tp, len(available)),
        "iou_threshold": 0.5,
        "confidence_reliability": [
            {"class_index": cls, "bin": bucket, "count": n, "matched": matched, "confidence_sum": total}
            for (cls, bucket), (n, matched, total) in sorted(reliability.items())
        ],
        "classes": {
            str(c): detection_counts(hits[c], predicted[c] - hits[c], positives[c] - hits[c])
            for c in sorted(positives.keys() | predicted.keys())
        },
    }
    if return_outcomes:
        result["outcomes"] = outcomes
    if return_reference_matches:
        result["matched_reference_indices"] = sorted(set(range(len(refs))) - available)
    return result

def aggregate_site_detection_metrics(sites: Iterable[dict]) -> dict:
    """Aggregate original pre-review scores only, excluding unscored/duplicate runs."""
    from .config import inference_display_name, load_class_map

    counts = defaultdict(lambda: [0, 0, 0])
    bins = defaultdict(lambda: [0, 0, 0.0])
    seen = set()
    scored = 0
    for site in sites:
        metrics = site.get("strict_detection_metrics")
        run = str(site.get("run_id") or site.get("job_id") or "")
        if site.get("status") != "completed" or not run or run in seen or not isinstance(metrics, dict) or metrics.get("iou_threshold") != 0.5:
            continue
        seen.add(run)
        scored += 1
        for cls, values in (metrics.get("classes") or {}).items():
            if not isinstance(values, dict):
                continue
            row = counts[int(cls)]
            for i, key in enumerate(("tp", "fp", "fn")):
                row[i] += int(values.get(key) or 0)
        for record in metrics.get("confidence_reliability") or []:
            row = bins[(int(record["class_index"]), int(record["bin"]))]
            row[0] += int(record["count"])
            row[1] += int(record["matched"])
            row[2] += float(record["confidence_sum"])
    cmap = load_class_map()
    classes = [{"class_index": cls, "class_name": inference_display_name(cmap.model_class(cls)),
                **detection_counts(*values)} for cls, values in sorted(counts.items()) if cls in cmap.model_by_index]
    totals = [sum(row[i] for row in counts.values()) for i in range(3)]
    return {"scored_sites": scored, "iou_threshold": 0.5, "stage": "pre_review_spatial_polygon_comparison",
            "assumes_complete_reference": True, "overall": detection_counts(*totals), "classes": classes,
            "confidence_reliability": [
                {"class_index": cls, "bin": bucket, "count": n, "matched": hit,
                 "mean_confidence": total/n, "observed_precision": hit/n, "sufficient_support": n >= 30}
                for (cls, bucket), (n, hit, total) in sorted(bins.items()) if n > 0],
            "calibration_status": "diagnostic_only_independent_validation_required"}

def score_exported_geojson(reference_path: str, prediction_path: str, *,
                           reference_crs: str | None = None, prediction_crs: str | None = None) -> dict:
    """Score actual exported vector polygons using the same one-to-one matcher as Batch."""
    import json
    from pathlib import Path
    from pyproj import CRS, Transformer
    from shapely.geometry import shape
    from shapely.ops import transform
    from .dataset_builder import _geojson_crs
    from .filesystem import is_regular_nonsymlink_file
    from .geojson_import_helpers import _build_class_resolver, _resolve_feature_class

    by_index, by_id, by_slug = _build_class_resolver()
    target = CRS.from_epsg(6933)  # common equal-area metric coordinates for polygon IoU

    def read_vectors(path_text: str, override: str | None, *, predictions: bool) -> list:
        path = Path(path_text).expanduser()
        if not is_regular_nonsymlink_file(path) or path.stat().st_size > 256 * 1024 * 1024:
            raise ValueError("Choose a regular GeoJSON file no larger than 256 MiB.")
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection" or not isinstance(doc.get("features"), list):
            raise ValueError("Expected a GeoJSON FeatureCollection with a features array.")
        meta = doc.get("metadata")
        declared = meta.get("crs") if isinstance(meta, dict) else None
        try:
            crs = _geojson_crs(doc, override or declared)
            project = Transformer.from_crs(crs, target, always_xy=True).transform
        except Exception as exc:
            raise ValueError("Invalid GeoJSON CRS; provide its actual EPSG code.") from exc
        out = []
        for idx, feat in enumerate(doc["features"]):
            if not isinstance(feat, dict) or not isinstance(feat.get("properties"), dict):
                raise ValueError(f"Malformed feature {idx + 1}.")
            props = feat["properties"]
            if props.get("excluded") or props.get("review_status") in {"rejected", "excluded"}:
                continue
            entry, reason = _resolve_feature_class(props, by_index, by_id, by_slug)
            if entry is None:
                raise ValueError(f"Feature {idx + 1} has no canonical issue class: {reason}")
            cls = int(entry["model_index"])
            if cls in {0, 12, 13, 14, 15, 34}:
                continue  # layout containers are not issue-scoring targets
            try:
                poly = transform(project, shape(feat["geometry"]))
                if poly.geom_type not in {"Polygon", "MultiPolygon"} or poly.is_empty or not poly.is_valid or not math.isfinite(poly.area) or poly.area <= 0:
                    raise ValueError("Invalid polygon")
            except Exception as exc:
                raise ValueError(f"Feature {idx + 1} cannot be projected as a valid polygon.") from exc
            if predictions:
                if props.get("confidence") is None:
                    raise ValueError(f"Missing prediction confidence at feature {idx + 1}.")
                conf = float(props["confidence"])
                if not math.isfinite(conf) or not 0 <= conf <= 1:
                    raise ValueError(f"Invalid confidence at feature {idx + 1}.")
                out.append((poly, cls, conf))
            else:
                out.append((poly, cls))
        return out

    if Path(reference_path).resolve() == Path(prediction_path).resolve():
        raise ValueError("Use a separately hand-marked ground truth, not the prediction file itself.")
    refs = read_vectors(reference_path, reference_crs, predictions=False)
    preds = read_vectors(prediction_path, prediction_crs, predictions=True)
    result = score_issue_detections(refs, preds)
    report = aggregate_site_detection_metrics([{"status": "completed", "run_id": "exported", "strict_detection_metrics": result}])
    report.update(stage="exported_geojson_spatial_comparison", reference_features=len(refs), predicted_features=len(preds),
                  matching_crs="EPSG:6933", reference_file=Path(reference_path).name, prediction_file=Path(prediction_path).name)
    return report
