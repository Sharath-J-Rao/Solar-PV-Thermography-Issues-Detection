"""Dedicated GPU telemetry, dataset inspection, YOLO-OBB->VLM conversion, and VLM/YOLO evaluation module (`HR-119`)."""
from __future__ import annotations

import json
import logging
import math
import os
import re
from pathlib import Path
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

    from .gpu_process_status import collect_gpu_processes
    info["gpu_process_status"] = collect_gpu_processes()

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
    max_samples_per_class: int = 0,
    crop_padding: float = 0.25,
    image_max_side: int = 512,
    seed: int = 42,
    val_fraction: float = 0.2,
) -> dict[str, Any]:
    """Stream all eligible YOLO annotations, or apply an explicit per-class cap, with source/site lineage."""
    import hashlib
    from .vlm_corpus_collector import resolve_local_site_and_scan_identity, _extract_scan_date
    from .filesystem import reject_linked_path_components
    src_raw = Path(yolo_dataset_path).expanduser()
    if is_link_or_reparse_point(src_raw):
        raise ValueError("YOLO dataset path cannot be a symbolic link or reparse point.")
    src_root = src_raw.parent.resolve() if src_raw.is_file() and src_raw.suffix.casefold() in {".yaml", ".yml"} else src_raw.resolve()
    if not src_root.is_dir():
        raise ValueError(f"YOLO dataset directory not found: {yolo_dataset_path}")
    out_raw = Path(output_dir).expanduser()
    if is_link_or_reparse_point(out_raw):
        raise ValueError("Output directory cannot be a symbolic link or reparse point.")
    out_root = out_raw.resolve()
    if out_root == src_root:
        raise ValueError("Output must be separate from source dataset.")
    crops_dir = out_root / "crops"
    if is_link_or_reparse_point(crops_dir):
        raise ValueError("Crop output cannot be a link.")
    crops_dir.mkdir(parents=True, exist_ok=True)

    cmap = load_class_map(DEFAULT_CLASSES_PATH)
    by_id = {int(k): v for k, v in cmap.model_by_index.items()}
    # Resolve dataset-local class indices by declared names, never by their position alone.
    def norm_name(name: Any) -> str:
        return re.sub(r"[^a-z0-9]+", "", str(name).casefold())

    canonical_names = {norm_name(v["name"]): idx for idx, v in by_id.items()}
    for idx, info in by_id.items():
        canonical_names.setdefault(norm_name(info.get("display_name", "")), idx)
    manifest_cache: dict[Path, dict[int, str] | None] = {}

    manifest_tech_cache: dict[Path, str] = {}

    def source_names(folder: Path) -> tuple[dict[int, str] | None, Path, str]:
        from .auto_vlm_review import normalize_vlm_technology_context
        for parent in (folder, *folder.parents):
            if not parent.is_relative_to(src_root):
                break
            for name in ("data.yaml", "data.yml"):
                manifest = parent / name
                if not manifest.is_file():
                    continue
                if manifest not in manifest_cache:
                    if not is_regular_nonsymlink_file(manifest):
                        raise ValueError(f"Unsafe dataset manifest: {manifest}")
                    from .config import parse_dataset_yaml_text
                    doc = parse_dataset_yaml_text(manifest.read_text(encoding="utf-8-sig"))
                    names = doc.get("names")
                    if isinstance(names, list):
                        manifest_cache[manifest] = {i: str(n) for i, n in enumerate(names)}
                    elif isinstance(names, dict):
                        manifest_cache[manifest] = {int(i): str(n) for i, n in names.items()}
                    else:
                        raise ValueError(f"Missing class names in dataset manifest: {manifest}")
                    m_tech = normalize_vlm_technology_context(doc.get("module_type") or doc.get("module_technology"))
                    exp_manifest = parent / "export_manifest.json"
                    if m_tech == "unknown" and is_regular_nonsymlink_file(exp_manifest):
                        try:
                            exp_doc = json.loads(exp_manifest.read_text(encoding="utf-8"))
                            if isinstance(exp_doc, dict):
                                m_tech = normalize_vlm_technology_context(exp_doc.get("module_type") or exp_doc.get("module_technology"))
                        except (OSError, ValueError):
                            import logging as _fallback_log
                            _fallback_log.getLogger(__name__).debug('Could not read optional dataset technology metadata.')
                    manifest_tech_cache[manifest] = m_tech
                return manifest_cache[manifest], parent, manifest_tech_cache.get(manifest, "unknown")
        return None, src_root, "unknown"

    # A date or scan-only folder is scan evidence, not a distinct site name.
    def source_identity(img: Path, dataset_root: Path, manifest_tech: str = "unknown") -> dict[str, Any]:
        rel = img.relative_to(src_root)
        elements = list(rel.parts[:-1])
        indexes = [i for i, part in enumerate(elements) if part.casefold() == "images"]
        hierarchy = elements[:indexes[0]] if indexes else list(dataset_root.relative_to(src_root).parts)
        structural = {"images", "labels", "train", "val", "valid", "test", "training", "scans", "flights", "raw", "thermal"}
        date = _extract_scan_date(img)
        site_parts = [part for part in hierarchy if part.casefold() not in structural
                      and not re.fullmatch(r"(?:20\d{2}[-_]?\d{2}[-_]?\d{2}|(?:scan|flight|pass|run)[-_ ]*\d+)", part, re.I)]
        site_name = "/".join(site_parts) or src_root.name
        scan_parts = [part for part in hierarchy if part.casefold() not in structural]
        # Use the scan folder, rather than the individual frame, to group each inspection.
        scan_root = src_root.joinpath(*scan_parts) if scan_parts else dataset_root
        ident = resolve_local_site_and_scan_identity(
            asset_path=scan_root,
            site_name=site_name,
            project_id=str(src_root),
            module_type=manifest_tech if manifest_tech != "unknown" else None,
            scan_date=date,
        )
        # Prefer authoritative dataset manifest technology; otherwise infer from real image path tokens.
        if ident["technology"] == "unknown":
            ident["technology"] = resolve_local_site_and_scan_identity(asset_path=img)["technology"]
        return ident

    cap = max(0, int(max_samples_per_class))
    pad = max(0.0, min(1.0, float(crop_padding)))
    max_side = max(128, min(2048, int(image_max_side)))
    class_counts, site_counts, skip_counts = {}, {}, {"missing_label": 0, "invalid_label": 0, "cap": 0, "unreadable_crop": 0, "duplicate": 0}
    sample_seq = 0
    jsonl_path = out_root / "vlm_yolo_sft.jsonl"
    # Write via fresh temporary file; a failed run never publishes half a manifest.
    temp_path = out_root / ".vlm_yolo_sft.jsonl.tmp"
    if any(is_link_or_reparse_point(x) for x in (temp_path, jsonl_path)):
        raise ValueError("Manifest cannot be a link.")
    with temp_path.open("w", encoding="utf-8") as output:
        for cur, dirs, files in os.walk(src_root, followlinks=False):
            folder = Path(cur)
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not is_link_or_reparse_point(folder / d)
                             and (folder / d).resolve() != out_root)
            for filename in sorted(files):
                img_p = folder / filename
                if img_p.suffix.casefold() not in _IMG_EXTS or not is_regular_nonsymlink_file(img_p):
                    continue
                lbl_p = _resolve_label_path(img_p)
                if not is_regular_nonsymlink_file(lbl_p):
                    skip_counts["missing_label"] += 1
                    continue
                reject_linked_path_components(src_root, lbl_p, label="YOLO label")
                rel = img_p.relative_to(src_root)
                names, dataset_root, manifest_tech = source_names(folder)
                ident = source_identity(img_p, dataset_root, manifest_tech)
                seen_labels = set()
                # Each image is decoded once, and only one image is retained in RAM.
                try:
                    with Image.open(img_p) as im, lbl_p.open(encoding="utf-8-sig", errors="replace") as labels:
                        rgb = im.convert("RGB")
                        iw, ih = rgb.size
                        for line_no, ln in enumerate(labels, 1):
                            toks = ln.split()
                            if not toks or toks[0].startswith("#"):
                                continue
                            try:
                                raw_cid = int(toks[0])
                                raw_name = names.get(raw_cid) if names is not None else by_id.get(raw_cid, {}).get("name")
                                if raw_name is None:
                                    raise ValueError("unknown source class")
                                cid = canonical_names.get(norm_name(raw_name), -1)
                                vals = tuple(float(v) for v in toks[1:])
                                if cid not in by_id or len(vals) not in {4, 8} or not all(math.isfinite(v) and 0 <= v <= 1 for v in vals):
                                    raise ValueError("invalid annotation")
                                if len(vals) == 8:
                                    xs, ys = vals[0::2], vals[1::2]
                                    bx0, bx1, by0, by1 = min(xs), max(xs), min(ys), max(ys)
                                else:
                                    cx, cy, bw, bh = vals
                                    bx0, bx1, by0, by1 = cx-bw/2, cx+bw/2, cy-bh/2, cy+bh/2
                                if bx1 <= bx0 or by1 <= by0 or min(bx0, by0) < 0 or max(bx1, by1) > 1:
                                    raise ValueError("invalid bounds")
                            except (ValueError, IndexError):
                                skip_counts["invalid_label"] += 1
                                continue
                            key = (cid, vals)
                            if key in seen_labels:
                                skip_counts["duplicate"] += 1
                                continue
                            seen_labels.add(key)
                            info = by_id[cid]
                            c_name = str(info.get("name") or f"class_{cid}")
                            if cap and class_counts.get(c_name, 0) >= cap:
                                skip_counts["cap"] += 1
                                continue
                            pw, ph = (bx1-bx0)*iw, (by1-by0)*ih
                            bounds = (max(0, math.floor(bx0*iw-pw*pad)), max(0, math.floor(by0*ih-ph*pad)),
                                      min(iw, math.ceil(bx1*iw+pw*pad)), min(ih, math.ceil(by1*ih+ph*pad)))
                            if bounds[2]-bounds[0] <= 2 or bounds[3]-bounds[1] <= 2:
                                skip_counts["invalid_label"] += 1
                                continue
                            crop = rgb.crop(bounds)
                            crop.thumbnail((max_side,max_side), Image.Resampling.LANCZOS)
                            sample_id = hashlib.sha256(json.dumps([str(rel),cid,vals]).encode()).hexdigest()[:24]
                            crop_path = crops_dir / f"{sample_id}_c{cid:02d}.jpg"
                            if is_link_or_reparse_point(crop_path):
                                raise ValueError("Linked crop target forbidden.")
                            crop.save(crop_path, format="JPEG", quality=90)
                            cw_px = max(1, bounds[2] - bounds[0])
                            ch_px = max(1, bounds[3] - bounds[1])
                            q_x0 = max(0, min(1000, int(round(((bx0 * iw - bounds[0]) / cw_px) * 1000.0))))
                            q_y0 = max(0, min(1000, int(round(((by0 * ih - bounds[1]) / ch_px) * 1000.0))))
                            q_x1 = max(q_x0, min(1000, int(round(((bx1 * iw - bounds[0]) / cw_px) * 1000.0))))
                            q_y1 = max(q_y0, min(1000, int(round(((by1 * ih - bounds[1]) / ch_px) * 1000.0))))
                            bbox_2d = [q_x0, q_y0, q_x1, q_y1]
                            tech_id = str(ident["technology"] or "unknown")
                            tech_disp = {
                                "thin_film": "Thin-film",
                                "crystalline_silicon": "Polycrystalline / crystalline-silicon",
                                "mixed": "Mixed",
                            }.get(tech_id, "Unknown / unresolved")
                            disp_name = info.get("display_name", c_name)
                            assistant = json.dumps({
                                "verdict": "confirm_defect",
                                "decision": "confirm",
                                "class_index": cid,
                                "class_name": c_name,
                                "source_class": c_name,
                                "display_name": disp_name,
                                "module_technology": tech_id,
                                "bbox_2d": bbox_2d,
                            }, ensure_ascii=False)
                            user_prompt = (
                                f"<image>\nInspect this padded solar PV thermal crop (module_technology={tech_id}). "
                                "Classify the centered anomaly against the canonical 41-class SolarPV taxonomy and respond in JSON."
                            )
                            rec = {"messages":[{"role":"system","content":"Classify solar PV thermography anomalies by canonical taxonomy and module technology context."},
                                {"role":"user","content":user_prompt},
                                {"role":"assistant","content":assistant}], "images":[str(crop_path.resolve())],
                                "metadata":{"sample_id":sample_id,"sample_type":"positive","provenance_tier":"ground_truth_positive",
                                    "class_index":cid,"class_name":c_name,"display_name":disp_name,
                                    "raw_yolo_class_index":raw_cid,"raw_yolo_class_name":raw_name,"source_annotation_id":f"{lbl_p.relative_to(src_root)}:{line_no}",
                                    "source_image":img_p.name,"source_image_path":str(img_p),"image_dimensions":[iw,ih],
                                    "crop_bounds":list(bounds),"bbox_2d":bbox_2d,"original_obb":list(vals),
                                    "site_id":ident["site_id"],"site_slug":ident["site_slug"],
                                    "scan_id":ident["scan_id"],"scan_date":ident["scan_date"],
                                    "technology":tech_id,"module_technology":tech_id,"module_technology_display":tech_disp}}
                            output.write(json.dumps(rec,ensure_ascii=False)+"\n")
                            sample_seq += 1
                            class_counts[c_name] = class_counts.get(c_name,0)+1
                            site_counts[ident["site_id"]] = site_counts.get(ident["site_id"],0)+1
                except (OSError, Image.DecompressionBombError):
                    skip_counts["unreadable_crop"] += 1
    temp_path.replace(jsonl_path)
    from .vlm_corpus_collector import build_site_level_vlm_splits
    if len(site_counts) > 1 and val_fraction > 0:
        _split_meta = build_site_level_vlm_splits(
            [{"site_id": sid} for sid in site_counts],
            val_fraction=max(0.05, min(0.40, float(val_fraction))),
            seed=int(seed),
        )
        heldout = set(_split_meta["val_site_ids"])
        sites = sorted(site_counts)
    else:
        sites = sorted(site_counts)
        heldout = set()
    train_path, eval_path = out_root/"vlm_yolo_train.jsonl", out_root/"vlm_yolo_eval.jsonl"
    if any(is_link_or_reparse_point(x) for x in (train_path,eval_path,out_root/"dataset_info.json",out_root/"site_split.json")):
        raise ValueError("Linked dataset manifest forbidden.")
    with jsonl_path.open(encoding="utf-8") as src, train_path.open("w",encoding="utf-8") as train, eval_path.open("w",encoding="utf-8") as val:
        for line in src:
            target = val if json.loads(line)["metadata"]["site_id"] in heldout else train
            target.write(line)
    item = {"file_name":train_path.name,"formatting":"sharegpt","columns":{"messages":"messages","images":"images"},
            "tags":{"role_tag":"role","content_tag":"content","user_tag":"user","assistant_tag":"assistant","system_tag":"system"}}
    ds_info = {"solarpv_yolo_vlm":item}
    if heldout:
        ds_info["solarpv_yolo_vlm_eval"] = {**item,"file_name":eval_path.name}
    (out_root/"dataset_info.json").write_text(json.dumps(ds_info,indent=2)+"\n",encoding="utf-8")
    split = {"train_site_ids":[sid for sid in sites if sid not in heldout],"val_site_ids":sorted(heldout),
             "train_count":sum(n for sid,n in site_counts.items() if sid not in heldout),
             "eval_count":sum(n for sid,n in site_counts.items() if sid in heldout),"leakage_verified":True}
    (out_root/"site_split.json").write_text(json.dumps(split,indent=2)+"\n",encoding="utf-8")
    return {"ok":True,"output_dir":str(out_root),"jsonl_path":str(jsonl_path),"dataset_info_path":str(out_root/"dataset_info.json"),
            "sample_count":sample_seq,"classes_covered":len(class_counts),"class_distribution":class_counts,
            "skip_counts":skip_counts,"site_split":split,"max_samples_per_class":cap}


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
        "clean_false_positive_rate": round(hallucination_rate, 5) if clean_total else None,
        "clean_specificity": round(1 - hallucination_rate, 5) if clean_total else None,
        "clean_sample_metrics_supported": bool(clean_total),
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
