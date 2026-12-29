"""Dedicated GPU telemetry, dataset inspection, YOLO-OBB->VLM conversion, and VLM/YOLO evaluation module (`HR-119`)."""
from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
import random
import subprocess
from typing import Any

from PIL import Image

from .config import DEFAULT_CLASSES_PATH, load_class_map
from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
from .core.time_utils import utc_now_iso as _utc_now_iso

logger = logging.getLogger(__name__)
_IMG_EXTS = frozenset({".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"})




def collect_gpu_status(*, store: Any | None = None) -> dict[str, Any]:
    """Return live CUDA, VRAM, GPU utilization %, temperature, and active SolarPV accelerator queue state."""
    info: dict[str, Any] = {
        "checked_utc": _utc_now_iso(),
        "torch_installed": False,
        "torch_version": None,
        "cuda_available": False,
        "cuda_version": None,
        "device_count": 0,
        "devices": [],
        "nvidia_smi": [],
        "active_queue_jobs": 0,
    }
    try:
        import torch
        info["torch_installed"] = True
        info["torch_version"] = str(getattr(torch, "__version__", ""))
        info["cuda_version"] = getattr(getattr(torch, "version", None), "cuda", None)
        cuda_ok = bool(torch.cuda.is_available())
        info["cuda_available"] = cuda_ok
        if cuda_ok:
            cnt = int(torch.cuda.device_count())
            info["device_count"] = cnt
            for idx in range(cnt):
                props = torch.cuda.get_device_properties(idx)
                total_mb = round(float(getattr(props, "total_memory", 0)) / (1024.0 * 1024.0), 1)
                alloc_mb = round(float(torch.cuda.memory_allocated(idx)) / (1024.0 * 1024.0), 1)
                res_mb = round(float(torch.cuda.memory_reserved(idx)) / (1024.0 * 1024.0), 1)
                free_mb = max(0.0, round(total_mb - res_mb, 1))
                info["devices"].append({
                    "index": idx,
                    "name": str(getattr(props, "name", f"cuda:{idx}")),
                    "total_vram_mb": total_mb,
                    "allocated_vram_mb": alloc_mb,
                    "reserved_vram_mb": res_mb,
                    "free_vram_mb": free_mb,
                })
    except Exception:
        logger.debug("torch CUDA telemetry query fell back safely", exc_info=True)

    # Query nvidia-smi for real-time GPU utilization %, VRAM used/total, and temperature when available
    try:
        smi = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        if smi.returncode == 0 and smi.stdout.strip():
            for raw_ln in smi.stdout.strip().splitlines():
                parts = [p.strip() for p in raw_ln.split(",")]
                if len(parts) >= 6:
                    info["nvidia_smi"].append({
                        "index": int(parts[0]) if parts[0].isdigit() else 0,
                        "name": parts[1],
                        "utilization_gpu_pct": float(parts[2]) if parts[2].replace(".", "", 1).isdigit() else None,
                        "memory_used_mb": float(parts[3]) if parts[3].replace(".", "", 1).isdigit() else None,
                        "memory_total_mb": float(parts[4]) if parts[4].replace(".", "", 1).isdigit() else None,
                        "temperature_c": float(parts[5]) if parts[5].replace(".", "", 1).isdigit() else None,
                    })
    except (OSError, subprocess.SubprocessError):
        logger.debug("nvidia-smi unavailable in current environment")

    if store is not None:
        try:
            if hasattr(store, "list_active_jobs"):
                active = store.list_active_jobs() or []
                info["active_queue_jobs"] = len(active)
            elif hasattr(store, "get_accelerator_queue"):
                q_snap = store.get_accelerator_queue(limit=250) or {}
                if isinstance(q_snap, dict):
                    if isinstance(q_snap.get("items"), list):
                        info["active_queue_jobs"] = len(q_snap["items"])
                    elif isinstance(q_snap.get("jobs"), list):
                        info["active_queue_jobs"] = len(q_snap["jobs"])
                    elif isinstance(q_snap.get("total"), int):
                        info["active_queue_jobs"] = int(q_snap["total"])
                    else:
                        info["active_queue_jobs"] = (
                            len(q_snap.get("running") or q_snap.get("active") or [])
                            + len(q_snap.get("queued") or [])
                        )
            elif hasattr(store, "list_active_worker_jobs"):
                active = store.list_active_worker_jobs() or []
                info["active_queue_jobs"] = len(active)
        except Exception:
            logger.debug("Active job count skipped during GPU status probe", exc_info=True)
    return info


def _resolve_label_path(image_path: Path) -> Path:
    parts = list(image_path.parts)
    for idx in range(len(parts) - 2, -1, -1):
        if parts[idx].casefold() == "images":
            cand = Path(*parts[:idx], "labels", *parts[idx + 1:]).with_suffix(".txt")
            if cand.is_file():
                return cand
    return image_path.with_suffix(".txt")


def _discover_images_under(root: Path, *, max_images: int = 20000) -> list[Path]:
    images: list[Path] = []
    if is_link_or_reparse_point(root) or not root.is_dir():
        return images
    for cur, dirnames, filenames in os.walk(root, followlinks=False):
        cur_p = Path(cur)
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and not is_link_or_reparse_point(cur_p / d))
        for fn in sorted(filenames):
            p = cur_p / fn
            if p.suffix.casefold() in _IMG_EXTS and is_regular_nonsymlink_file(p):
                images.append(p)
                if len(images) >= max_images:
                    return images
    return images


def inspect_yolo_dataset(
    dataset_path: str | Path,
    *,
    verify_images: bool = True,
    max_images: int = 10000,
) -> dict[str, Any]:
    """Validate images, YOLO-OBB annotations, malformed rows, and 41-class distribution."""
    raw = Path(dataset_path).expanduser()
    if is_link_or_reparse_point(raw):
        raise ValueError("Dataset path cannot be a symbolic link or reparse point.")
    root = raw.parent.resolve() if (raw.is_file() and raw.suffix.casefold() in {".yaml", ".yml"}) else raw.resolve()
    if not root.is_dir():
        raise ValueError(f"Dataset directory does not exist: {dataset_path}")

    cmap = load_class_map(DEFAULT_CLASSES_PATH)
    id_to_name = {int(k): str(v.get("name") or f"class_{k}") for k, v in cmap.model_by_index.items()}

    images = _discover_images_under(root, max_images=max_images)
    class_counts: dict[str, int] = {}
    class_counts_by_id: dict[str, int] = {}
    corrupt_images: list[str] = []
    missing_label_files = 0
    empty_label_files = 0
    malformed_rows = 0
    out_of_bounds_rows = 0
    total_boxes = 0

    for img_p in images:
        if verify_images:
            try:
                with Image.open(img_p) as im:
                    im.verify()
            except Exception:
                corrupt_images.append(str(img_p.relative_to(root).as_posix()))
                continue
        lbl_p = _resolve_label_path(img_p)
        if not lbl_p.is_file() or is_link_or_reparse_point(lbl_p):
            missing_label_files += 1
            continue
        lines = [ln.strip() for ln in lbl_p.read_text(encoding="utf-8-sig", errors="replace").splitlines() if ln.strip() and not ln.strip().startswith("#")]
        if not lines:
            empty_label_files += 1
            continue
        for ln in lines:
            toks = ln.split()
            if len(toks) not in {5, 9}:
                malformed_rows += 1
                continue
            try:
                cid = int(toks[0])
                coords = [float(v) for v in toks[1:]]
            except ValueError:
                malformed_rows += 1
                continue
            if not all(math.isfinite(v) for v in coords) or cid < 0 or cid >= len(id_to_name):
                malformed_rows += 1
                continue
            if any(v < -1e-4 or v > 1.0 + 1e-4 for v in coords):
                out_of_bounds_rows += 1
                continue
            total_boxes += 1
            cname = id_to_name.get(cid, f"class_{cid}")
            class_counts[cname] = class_counts.get(cname, 0) + 1
            class_counts_by_id[str(cid)] = class_counts_by_id.get(str(cid), 0) + 1

    sorted_dist = dict(sorted(class_counts.items(), key=lambda kv: (-kv[1], kv[0])))
    imbalance_ratio = (
        round(max(sorted_dist.values()) / max(1, min(sorted_dist.values())), 2)
        if len(sorted_dist) >= 2
        else 1.0
    )
    return {
        "dataset_root": str(root),
        "total_images": len(images),
        "valid_images": len(images) - len(corrupt_images),
        "corrupt_images_count": len(corrupt_images),
        "corrupt_images_sample": corrupt_images[:20],
        "missing_label_files": missing_label_files,
        "empty_label_files": empty_label_files,
        "total_annotations": total_boxes,
        "malformed_rows": malformed_rows,
        "out_of_bounds_rows": out_of_bounds_rows,
        "unique_classes_present": len(sorted_dist),
        "class_imbalance_ratio": imbalance_ratio,
        "class_distribution": sorted_dist,
        "class_distribution_by_id": class_counts_by_id,
        "valid": (len(images) > 0 and len(corrupt_images) == 0 and malformed_rows == 0),
    }


def prepare_vlm_dataset_from_yolo_obb(
    yolo_dataset_path: str | Path,
    output_dir: str | Path,
    *,
    max_samples_per_class: int = 200,
    crop_padding: float = 0.25,
    image_max_side: int = 512,
    seed: int = 42,
) -> dict[str, Any]:
    """Convert YOLO-OBB annotations into class-balanced ShareGPT/Qwen3-VL crop samples + dataset_info.json."""
    src_raw = Path(yolo_dataset_path).expanduser()
    if is_link_or_reparse_point(src_raw):
        raise ValueError("YOLO dataset path cannot be a symbolic link or reparse point.")
    src_root = src_raw.parent.resolve() if (src_raw.is_file() and src_raw.suffix.casefold() in {".yaml", ".yml"}) else src_raw.resolve()
    if not src_root.is_dir():
        raise ValueError(f"YOLO dataset directory not found: {yolo_dataset_path}")

    out_root = Path(output_dir).expanduser().resolve()
    if is_link_or_reparse_point(out_root):
        raise ValueError("Output directory cannot be a symbolic link or reparse point.")
    crops_dir = out_root / "crops"
    crops_dir.mkdir(parents=True, exist_ok=True)

    cmap = load_class_map(DEFAULT_CLASSES_PATH)
    by_id = {int(k): v for k, v in cmap.model_by_index.items()}
    cap_per_cls = max(1, min(5000, int(max_samples_per_class)))
    pad_frac = max(0.0, min(1.0, float(crop_padding)))
    max_side = max(128, min(2048, int(image_max_side)))

    # Collect all candidate (img_path, cid, normalized_box_bounds) grouped by class for balanced sampling
    candidates_by_class: dict[int, list[tuple[Path, tuple[float, float, float, float]]]] = {}
    for img_p in _discover_images_under(src_root, max_images=10000):
        lbl_p = _resolve_label_path(img_p)
        if not lbl_p.is_file() or is_link_or_reparse_point(lbl_p):
            continue
        for ln in lbl_p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            toks = ln.strip().split()
            if len(toks) not in {5, 9}:
                continue
            try:
                cid = int(toks[0])
                vals = [float(v) for v in toks[1:]]
            except ValueError:
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/mcp_vlm_eval.py:263", exc_info=True)
                continue
            if cid not in by_id or not all(math.isfinite(v) for v in vals):
                continue
            if len(vals) == 8:
                xs = vals[0::2]
                ys = vals[1::2]
                bx0, bx1 = max(0.0, min(xs)), min(1.0, max(xs))
                by0, by1 = max(0.0, min(ys)), min(1.0, max(ys))
            else:
                cx, cy, bw, bh = vals
                bx0, bx1 = max(0.0, cx - bw / 2.0), min(1.0, cx + bw / 2.0)
                by0, by1 = max(0.0, cy - bh / 2.0), min(1.0, cy + bh / 2.0)
            if bx1 > bx0 and by1 > by0:
                candidates_by_class.setdefault(cid, []).append((img_p, (bx0, by0, bx1, by1)))

    rng = random.Random(int(seed))
    records: list[dict[str, Any]] = []
    class_counts: dict[str, int] = {}
    sample_seq = 0

    for cid in sorted(candidates_by_class):
        pool = list(candidates_by_class[cid])
        rng.shuffle(pool)
        selected = pool[:cap_per_cls]
        c_info = by_id[cid]
        c_name = str(c_info.get("name") or f"class_{cid}")
        c_disp = str(c_info.get("display_name") or c_name)
        for img_p, (bx0, by0, bx1, by1) in selected:
            try:
                with Image.open(img_p) as im:
                    rgb = im.convert("RGB")
                    iw, ih = rgb.size
                    pw = (bx1 - bx0) * iw
                    ph = (by1 - by0) * ih
                    x0 = max(0, int(math.floor(bx0 * iw - pw * pad_frac)))
                    y0 = max(0, int(math.floor(by0 * ih - ph * pad_frac)))
                    x1 = min(iw, int(math.ceil(bx1 * iw + pw * pad_frac)))
                    y1 = min(ih, int(math.ceil(by1 * ih + ph * pad_frac)))
                    if x1 <= x0 + 2 or y1 <= y0 + 2:
                        continue
                    crop = rgb.crop((x0, y0, x1, y1))
                    if max(crop.size) > max_side:
                        crop.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
                    sample_seq += 1
                    crop_name = f"s{sample_seq:06d}_c{cid:02d}_{c_name}.jpg"
                    crop_path = crops_dir / crop_name
                    crop.save(crop_path, format="JPEG", quality=90)
            except Exception:
                logger.debug("Skipped unreadable crop source %s", img_p, exc_info=True)
                continue

            assistant_json = json.dumps({
                "decision": "confirm",
                "class_index": cid,
                "class_name": c_name,
                "display_name": c_disp,
            }, ensure_ascii=False)
            records.append({
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a Solar PV thermography anomaly classifier following the canonical 41-class IEC TS 62446-3 taxonomy.",
                    },
                    {
                        "role": "user",
                        "content": "<image>\nClassify the thermal solar PV anomaly centered in this crop and respond in JSON.",
                    },
                    {
                        "role": "assistant",
                        "content": assistant_json,
                    },
                ],
                "images": [str(crop_path.resolve())],
                "metadata": {"class_index": cid, "class_name": c_name, "source_image": img_p.name},
            })
            class_counts[c_name] = class_counts.get(c_name, 0) + 1

    jsonl_path = out_root / "vlm_yolo_sft.jsonl"
    jsonl_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + ("\n" if records else ""),
        encoding="utf-8",
    )
    ds_info = {
        "solarpv_yolo_vlm": {
            "file_name": jsonl_path.name,
            "formatting": "sharegpt",
            "columns": {"messages": "messages", "images": "images"},
            "tags": {"role_tag": "role", "content_tag": "content", "user_tag": "user", "assistant_tag": "assistant", "system_tag": "system"},
        }
    }
    (out_root / "dataset_info.json").write_text(json.dumps(ds_info, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "output_dir": str(out_root),
        "jsonl_path": str(jsonl_path),
        "dataset_info_path": str(out_root / "dataset_info.json"),
        "sample_count": len(records),
        "classes_covered": len(class_counts),
        "class_distribution": dict(sorted(class_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
    }


def evaluate_model_predictions(
    predictions: list[dict[str, Any]],
    ground_truth: list[dict[str, Any]],
    *,
    latency_ms_samples: list[float] | None = None,
    peak_vram_mb: float | None = None,
) -> dict[str, Any]:
    """Compute per-class precision/recall/F1, macro/micro F1, confusion matrix, and hallucination rate."""
    gt_by_id: dict[str, str] = {}
    for row in ground_truth:
        if not isinstance(row, dict):
            continue
        sid = str(row.get("sample_id") or row.get("id") or "").strip()
        if not sid:
            continue
        lbl = str(row.get("class_name") or row.get("label") or "background").strip().lower()
        gt_by_id[sid] = lbl

    pred_by_id: dict[str, str] = {}
    for row in predictions:
        if not isinstance(row, dict):
            continue
        sid = str(row.get("sample_id") or row.get("id") or "").strip()
        if not sid:
            continue
        lbl = str(row.get("class_name") or row.get("label") or "background").strip().lower()
        pred_by_id[sid] = lbl

    all_ids = sorted(set(gt_by_id) | set(pred_by_id))
    classes = sorted({v for v in (*gt_by_id.values(), *pred_by_id.values()) if v not in {"", "background", "none", "clean"}})
    confusion: dict[str, dict[str, int]] = {}
    tp_c: dict[str, int] = {c: 0 for c in classes}
    fp_c: dict[str, int] = {c: 0 for c in classes}
    fn_c: dict[str, int] = {c: 0 for c in classes}

    clean_total = 0
    hallucinations = 0
    for sid in all_ids:
        g = gt_by_id.get(sid, "background")
        p = pred_by_id.get(sid, "background")
        confusion.setdefault(g, {})
        confusion[g][p] = confusion[g].get(p, 0) + 1
        is_clean = g in {"", "background", "none", "clean"}
        is_pred_pos = p not in {"", "background", "none", "clean"}
        if is_clean:
            clean_total += 1
            if is_pred_pos:
                hallucinations += 1
                fp_c[p] = fp_c.get(p, 0) + 1
        else:
            if p == g:
                tp_c[g] = tp_c.get(g, 0) + 1
            else:
                fn_c[g] = fn_c.get(g, 0) + 1
                if is_pred_pos:
                    fp_c[p] = fp_c.get(p, 0) + 1

    per_class: dict[str, dict[str, Any]] = {}
    f1_vals: list[float] = []
    tot_tp = tot_fp = tot_fn = 0
    for c in classes:
        tp, fp, fn = tp_c.get(c, 0), fp_c.get(c, 0), fn_c.get(c, 0)
        tot_tp += tp
        tot_fp += fp
        tot_fn += fn
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        f1_vals.append(f1)
        per_class[c] = {
            "tp": tp, "fp": fp, "fn": fn,
            "precision": round(prec, 5),
            "recall": round(rec, 5),
            "f1": round(f1, 5),
        }

    micro_p = tot_tp / (tot_tp + tot_fp) if (tot_tp + tot_fp) > 0 else 0.0
    micro_r = tot_tp / (tot_tp + tot_fn) if (tot_tp + tot_fn) > 0 else 0.0
    micro_f1 = (2.0 * micro_p * micro_r / (micro_p + micro_r)) if (micro_p + micro_r) > 0 else 0.0
    macro_f1 = (sum(f1_vals) / len(f1_vals)) if f1_vals else 0.0
    hallucination_rate = (hallucinations / clean_total) if clean_total > 0 else 0.0

    lat_clean = [float(x) for x in (latency_ms_samples or []) if isinstance(x, (int, float)) and math.isfinite(float(x)) and float(x) >= 0]
    mean_lat = round(sum(lat_clean) / len(lat_clean), 3) if lat_clean else None
    p95_lat = round(sorted(lat_clean)[min(len(lat_clean) - 1, int(0.95 * len(lat_clean)))], 3) if lat_clean else None

    return {
        "evaluated_samples": len(all_ids),
        "clean_samples": clean_total,
        "hallucinations": hallucinations,
        "hallucination_rate": round(hallucination_rate, 5),
        "micro_precision": round(micro_p, 5),
        "micro_recall": round(micro_r, 5),
        "micro_f1": round(micro_f1, 5),
        "macro_f1": round(macro_f1, 5),
        "per_class": per_class,
        "confusion_matrix": confusion,
        "mean_latency_ms": mean_lat,
        "p95_latency_ms": p95_lat,
        "peak_vram_mb": round(float(peak_vram_mb), 1) if peak_vram_mb is not None else None,
    }


def compare_model_evaluations(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    """Rank and compare YOLO26-OBB / VLM / hybrid model runs across accuracy, F1, hallucination rate, and latency."""
    rows: list[dict[str, Any]] = []
    for idx, c in enumerate(candidates):
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or c.get("run_name") or f"model_{idx + 1}")
        m50 = float(c.get("map50") or 0.0)
        macro_f1 = float(c.get("macro_f1") or c.get("f1") or 0.0)
        hall = float(c.get("hallucination_rate") or 0.0)
        lat = float(c.get("mean_latency_ms") or 0.0)
        vram = float(c.get("peak_vram_mb") or 0.0)
        primary_score = round((macro_f1 if macro_f1 > 0 else m50) - 0.25 * hall, 5)
        rows.append({
            "name": name,
            "kind": str(c.get("kind") or "yolo_or_vlm"),
            "map50": round(m50, 5),
            "macro_f1": round(macro_f1, 5),
            "hallucination_rate": round(hall, 5),
            "mean_latency_ms": round(lat, 3),
            "peak_vram_mb": round(vram, 1),
            "composite_score": primary_score,
        })
    rows.sort(key=lambda r: (-r["composite_score"], r["hallucination_rate"], r["mean_latency_ms"]))
    return {
        "compared_count": len(rows),
        "winner": rows[0] if rows else None,
        "ranking": rows,
    }
