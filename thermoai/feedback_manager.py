"""In-app inspection, thumbnail preview, per-item deletion, and 1-click clearing for all harvested training feedback."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
from typing import Any

from .annotation import _review_export_rows, delete_reviewed_missed_issue
from .filesystem import (
    is_link_or_reparse_point,
    is_real_directory,
    is_regular_nonsymlink_file,
    reject_linked_path_components,
    resolve_within_root,
)
from .negative_samples import NegativeSampleStore

_SAFE_PROJECT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _validate_project_id(project_id: str) -> str:
    clean = str(project_id or "").strip()
    if not _SAFE_PROJECT_ID.fullmatch(clean) or clean in {".", ".."}:
        raise ValueError(f"Invalid project identifier: {project_id!r}")
    return clean


def _safe_project_feedback_dir(app_home: Path, parent_name: str, project_id: str) -> Path:
    pid = _validate_project_id(project_id)
    home = Path(app_home).expanduser().resolve(strict=True)
    parent = home / parent_name
    if parent.exists():
        reject_linked_path_components(home, parent, label=parent_name)
    target = parent / pid
    if target.exists():
        reject_linked_path_components(home, target, label=f"{parent_name}/{pid}")
        resolved = resolve_within_root(parent.resolve(strict=True), target, label=f"{parent_name}/{pid}", must_exist=True)
        if not is_real_directory(resolved):
            raise ValueError(f"Feedback directory {parent_name}/{pid} is not a real directory.")
        return resolved
    return target


def _read_review_index_items(root: Path, bucket: str, weight_label: str) -> list[dict[str, Any]]:
    if not root.exists() or is_link_or_reparse_point(root) or not is_real_directory(root):
        return []
    root_resolved = root.resolve(strict=True)
    items: list[dict[str, Any]] = []
    try:
        rows = list(_review_export_rows(root_resolved))
    except Exception:
        rows = []

    for r in rows:
        mp = Path(str(r["manifest_path"]))
        if is_link_or_reparse_point(mp) or not is_regular_nonsymlink_file(mp):
            continue
        try:
            mp_res = mp.resolve(strict=True)
            if root_resolved not in mp_res.parents:
                continue
            doc = json.loads(mp_res.read_text(encoding="utf-8"))
        except Exception:
            continue
        cls_used = (doc.get("classes_used") or [{}])[0]
        img_path = ""
        for t in (doc.get("tiles") or []):
            cand_img = Path(str(t.get("image_path") or ""))
            if not is_link_or_reparse_point(cand_img) and is_regular_nonsymlink_file(cand_img):
                try:
                    c_res = cand_img.resolve(strict=True)
                    if root_resolved in c_res.parents:
                        img_path = str(c_res)
                        break
                except OSError:
                    continue
        if not img_path:
            continue
        items.append({
            "bucket": bucket,
            "weight_label": weight_label,
            "item_id": str(r["annotation_id"]),
            "class_index": int(r["class_index"]),
            "class_name": str(cls_used.get("class_name") or f"class_{r['class_index']}"),
            "class_display_name": str(cls_used.get("class_display_name") or cls_used.get("class_name") or f"Class {r['class_index']}"),
            "source_asset": Path(str(doc.get("asset_path") or "")).name or "orthomosaic",
            "image_path": img_path,
            "created_utc": str(r["created_utc"] or doc.get("created_utc") or ""),
        })
    return items


def list_harvested_feedback(
    *,
    app_home: Path,
    project_id: str,
    bucket: str | None = None,
    limit: int = 300,
) -> dict[str, Any]:
    """Return summary counts and inspectable items across Missed (2x), Confirmed TP (1x), and Hard Negatives (2x BCE)."""
    pid = _validate_project_id(project_id)
    home = Path(app_home).expanduser().resolve(strict=True)
    missed_root = _safe_project_feedback_dir(home, "reviewed_missed_issues", pid)
    tp_root = _safe_project_feedback_dir(home, "reviewed_confirmed_positives", pid)
    hn_root = home / "negative_samples" / "hard_negatives"

    missed_items = _read_review_index_items(missed_root, "missed_2x", "2.0× Oversampled")
    tp_items = _read_review_index_items(tp_root, "confirmed_tp_1x", "1.0× Confirmed TP")

    hn_items: list[dict[str, Any]] = []
    if hn_root.exists() and not is_link_or_reparse_point(hn_root) and is_real_directory(hn_root):
        reject_linked_path_components(home, hn_root, label="hard_negatives")
        hn_resolved = hn_root.resolve(strict=True)
        pngs = [
            p for p in hn_resolved.rglob("*.png")
            if not is_link_or_reparse_point(p) and is_regular_nonsymlink_file(p)
        ]
        for png in sorted(pngs, key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True):
            try:
                rel = png.resolve(strict=True).relative_to(hn_resolved).as_posix()
            except (OSError, ValueError):
                continue
            tech = rel.split("/", 1)[0] if "/" in rel else "other"
            hn_items.append({
                "bucket": "hard_negative_2x",
                "weight_label": "2.0× Hard-Neg BCE",
                "item_id": rel,
                "class_index": -1,
                "class_name": "hard_negative",
                "class_display_name": f"Reviewer False Positive ({tech})",
                "source_asset": png.parent.parent.name,
                "image_path": str(png.resolve(strict=True)),
                "created_utc": "",
            })

    cap = max(1, min(1000, int(limit)))
    norm_bucket = str(bucket or "").strip()
    if norm_bucket == "missed_2x":
        selected = missed_items[:cap]
    elif norm_bucket == "confirmed_tp_1x":
        selected = tp_items[:cap]
    elif norm_bucket == "hard_negative_2x":
        selected = hn_items[:cap]
    elif norm_bucket:
        raise ValueError(f"Unknown feedback bucket: {norm_bucket!r}")
    else:
        selected = []
        max_len = max(len(missed_items), len(tp_items), len(hn_items), 0)
        for idx in range(max_len):
            for pool in (missed_items, tp_items, hn_items):
                if idx < len(pool):
                    selected.append(pool[idx])
                    if len(selected) >= cap:
                        break
            if len(selected) >= cap:
                break

    return {
        "project_id": pid,
        "counts": {
            "missed_2x": len(missed_items),
            "confirmed_tp_1x": len(tp_items),
            "hard_negative_2x": len(hn_items),
            "total": len(missed_items) + len(tp_items) + len(hn_items),
        },
        "folders": {
            "missed_2x": str(missed_root),
            "confirmed_tp_1x": str(tp_root),
            "hard_negative_2x": str(hn_root),
        },
        "items": selected,
    }


def resolve_feedback_item_image(
    *,
    app_home: Path,
    project_id: str,
    bucket: str,
    item_id: str,
) -> Path:
    """Resolve and jail-verify a feedback image path for browser thumbnail preview."""
    pid = _validate_project_id(project_id)
    home = Path(app_home).expanduser().resolve(strict=True)
    if bucket == "hard_negative_2x":
        hn_root = home / "negative_samples" / "hard_negatives"
        reject_linked_path_components(home, hn_root, label="hard_negatives")
        hn_res = hn_root.resolve(strict=True)
        cand = resolve_within_root(hn_res, hn_res / item_id, label="Hard-negative preview", must_exist=True)
        reject_linked_path_components(hn_res, cand, label="Hard-negative preview")
        if not is_regular_nonsymlink_file(cand) or cand.suffix.lower() != ".png":
            raise ValueError("Hard-negative preview path is invalid.")
        return cand
    if bucket not in {"missed_2x", "confirmed_tp_1x"}:
        raise ValueError(f"Unknown feedback bucket: {bucket!r}")
    parent_name = "reviewed_missed_issues" if bucket == "missed_2x" else "reviewed_confirmed_positives"
    root = _safe_project_feedback_dir(home, parent_name, pid)
    if not root.exists():
        raise ValueError("Feedback preview image was not found.")
    for it in _read_review_index_items(root, bucket, ""):
        if it["item_id"] == item_id:
            p = resolve_within_root(root, it["image_path"], label="Feedback tile preview", must_exist=True)
            reject_linked_path_components(root, p, label="Feedback tile preview")
            if is_regular_nonsymlink_file(p):
                return p
    raise ValueError("Feedback preview image was not found.")


def delete_single_feedback_item(
    *,
    app_home: Path,
    project_id: str,
    bucket: str,
    item_id: str,
) -> bool:
    """Delete one harvested feedback sample without opening any filesystem folder."""
    pid = _validate_project_id(project_id)
    home = Path(app_home).expanduser().resolve(strict=True)
    if bucket == "missed_2x":
        root = _safe_project_feedback_dir(home, "reviewed_missed_issues", pid)
        return delete_reviewed_missed_issue(output_root=root, annotation_id=item_id) if root.exists() else False
    if bucket == "confirmed_tp_1x":
        root = _safe_project_feedback_dir(home, "reviewed_confirmed_positives", pid)
        return delete_reviewed_missed_issue(output_root=root, annotation_id=item_id) if root.exists() else False
    if bucket == "hard_negative_2x":
        hn_root = home / "negative_samples" / "hard_negatives"
        if not hn_root.exists() or is_link_or_reparse_point(hn_root) or not is_real_directory(hn_root):
            return False
        reject_linked_path_components(home, hn_root, label="hard_negatives")
        hn_resolved = hn_root.resolve(strict=True)
        try:
            target = resolve_within_root(hn_resolved, hn_resolved / item_id, label="Hard-negative crop", must_exist=True)
            reject_linked_path_components(hn_resolved, target, label="Hard-negative crop")
        except Exception:
            return False
        if not is_regular_nonsymlink_file(target) or target.suffix.lower() != ".png":
            return False
        parent_imgs = target.parent
        target.unlink(missing_ok=True)
        neg_store = NegativeSampleStore(home / "negative_samples" / "negative_samples.json")
        if parent_imgs.is_dir() and not any(parent_imgs.glob("*.png")):
            for src_item in list(neg_store._read()):
                if Path(str(src_item.get("path", ""))).expanduser().resolve(strict=False) == parent_imgs.resolve(strict=False):
                    neg_store.remove(str(src_item.get("id", "")))
        return True
    raise ValueError(f"Unknown feedback bucket: {bucket!r}")


def clear_harvested_feedback(
    *,
    app_home: Path,
    project_id: str,
    target: str = "all",
) -> dict[str, Any]:
    """Clear missed_2x, confirmed_tp_1x, hard_negative_2x, or all harvested feedback cleanly."""
    pid = _validate_project_id(project_id)
    home = Path(app_home).expanduser().resolve(strict=True)
    norm = str(target or "all").strip().casefold()
    if norm not in {"all", "missed_2x", "confirmed_tp_1x", "hard_negative_2x"}:
        raise ValueError(f"Unsupported clear target: {target!r}")
    cleared_buckets: list[str] = []

    if norm in {"all", "missed_2x"}:
        m_root = _safe_project_feedback_dir(home, "reviewed_missed_issues", pid)
        if m_root.exists() and not is_link_or_reparse_point(m_root) and is_real_directory(m_root):
            shutil.rmtree(m_root, ignore_errors=True)
        cleared_buckets.append("missed_2x")

    if norm in {"all", "confirmed_tp_1x"}:
        t_root = _safe_project_feedback_dir(home, "reviewed_confirmed_positives", pid)
        if t_root.exists() and not is_link_or_reparse_point(t_root) and is_real_directory(t_root):
            shutil.rmtree(t_root, ignore_errors=True)
        cleared_buckets.append("confirmed_tp_1x")

    if norm in {"all", "hard_negative_2x"}:
        hn_root = home / "negative_samples" / "hard_negatives"
        neg_store = NegativeSampleStore(home / "negative_samples" / "negative_samples.json")
        if hn_root.exists():
            reject_linked_path_components(home, hn_root, label="hard_negatives")
            hn_res = hn_root.resolve(strict=False)
            for src_item in list(neg_store._read()):
                p_cand = Path(str(src_item.get("path", ""))).expanduser().resolve(strict=False)
                if p_cand == hn_res or hn_res in p_cand.parents:
                    neg_store.remove(str(src_item.get("id", "")))
            if not is_link_or_reparse_point(hn_root) and is_real_directory(hn_root):
                shutil.rmtree(hn_root, ignore_errors=True)
        cleared_buckets.append("hard_negative_2x")

    after = list_harvested_feedback(app_home=home, project_id=pid, limit=50)
    return {"cleared": cleared_buckets, "counts": after["counts"]}
