"""Select the strongest registered, completed, compatible YOLO checkpoint from validation evidence."""
from __future__ import annotations

from pathlib import Path
import math
from functools import lru_cache
from typing import Any

from .filesystem import is_link_or_reparse_point, reject_linked_path_components
from .module_types import normalize_module_type, MODULE_TYPE_EXCLUDED_CLASS_NAMES
from .core.hashing import sha256_file


def _unit(value: Any) -> float | None:
    try:
        v = float(value)
        return v if math.isfinite(v) and 0 <= v <= 1 else None
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=32)
def _verified_hash(path: str, size: int, mtime: int, expected: str) -> bool:
    """Cache hash checks for unchanged artifacts, never for changed checkpoints."""
    return sha256_file(Path(path)) == expected


def choose_best_yolo_model(store: Any, project_id: str, *, module_type: str | None = None,
                           allowed_roots: tuple[Path, ...] = (), class_hash: str | None = None) -> dict | None:
    """Rank only completed registered YOLO runs with actual classwise validation evidence."""
    try:
        tech = normalize_module_type(module_type, allow_mixed=True)
    except ValueError:
        tech = "other"
    ranked = []
    for model in store.list_project_records(project_id, "models"):
        try:
            if "yolo" not in str(model.get("framework") or "").lower() or not model.get("sha256"):
                continue
            if class_hash and model.get("class_map_sha256") != class_hash:
                continue
            p = Path(str(model.get("weights_path") or "")).expanduser()
            if p.suffix.casefold() not in {".pt", ".onnx"} or is_link_or_reparse_point(p) or not p.is_file():
                continue
            if allowed_roots:
                allowed = next((root for root in allowed_roots if p.resolve().is_relative_to(root.resolve())), None)
                if allowed is None:
                    continue
                reject_linked_path_components(allowed, p, label="Automatic model checkpoint")
            meta = model.get("metadata") or {}
            jid = meta.get("training_job_id")
            if not jid:
                continue
            job = store.get_job(str(jid))
            if not job or job.get("status") != "completed" or job.get("project_id") != project_id:
                continue
            result = job.get("result") or {}
            if str(result.get("model_id") or "") != str(model.get("id") or ""):
                continue
            request = job.get("request") or {}
            try:
                trained_tech = normalize_module_type(request.get("technology_filter") or "other", allow_mixed=True)
            except ValueError:
                trained_tech = "other"
            if tech in {"crystalline_silicon", "thin_film"} and trained_tech in {"crystalline_silicon", "thin_film"} and tech != trained_tech:
                continue
            cw = (result.get("metrics") or {}).get("classwise") or {}
            blocked = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(tech, frozenset())
            valid = [r for r in cw.get("classes", []) if isinstance(r, dict) and int(r.get("instances") or 0) > 0
                     and r.get("class_name") not in blocked and not r.get("consolidated_into") and _unit(r.get("map50")) is not None]
            if not valid:
                continue
            ap = sum(float(r["map50"]) for r in valid) / len(valid)
            recall = sum(_unit(r.get("recall")) or 0.0 for r in valid) / len(valid)
            precision = sum(_unit(r.get("precision")) or 0.0 for r in valid) / len(valid)
            ranked.append((len(valid), ap, recall, precision, p, model, trained_tech))
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    max_coverage = max((r[0] for r in ranked), default=1)
    # Reward broad coverage rather than selecting a one-class specialist on its raw mAP alone.
    ranked.sort(key=lambda r: (r[0] / max_coverage * (0.6*r[1]+0.25*r[2]+0.15*r[3]), r[1], r[2]), reverse=True)
    for coverage, ap, recall, precision, p, model, trained_tech in ranked:
        try:
            stat = p.stat()
            if stat.st_size > 0 and _verified_hash(str(p.resolve()), stat.st_size, stat.st_mtime_ns, str(model["sha256"])):
                return {"weights_path": str(p.resolve()), "model_id": model["id"], "name": model.get("name"),
                        "map50": ap, "precision": precision, "recall": recall, "evaluated_classes": coverage,
                        "technology": trained_tech, "selection": "coverage_weighted_validation"}
        except (OSError, ValueError):
            continue
    return None


def choose_best_vlm_candidate(registry: dict) -> dict | None:
    """Recommend a gated candidate without replacing a live VLM or bypassing promotion checks."""
    eligible = [c for c in registry.get("candidates", []) if isinstance(c, dict)
                and c.get("evaluation_passed") is True and c.get("is_fine_tuned_weights") is True
                and c.get("workspace_dir") and _unit(c.get("overall_classification_accuracy")) is not None]
    return max(eligible, key=lambda c: float(c["overall_classification_accuracy"]), default=None)

