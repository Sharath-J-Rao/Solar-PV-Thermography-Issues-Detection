"""Incremental positive-only multi-site VLM corpus collector & site/scan identity resolver.

Implements CP255 Phase 1 Unit 2 (AUD-01, AUD-02, AUD-03, AUD-04, AUD-25, AUD-29):
- Zero ASGI/FastAPI imports (safe in headless workers, Batch Process, and CLI).
- Deterministic local site/scan UUID resolution (no manual folder renaming or splitting).
- Strictly positive-only active VLM SFT corpus by default (rejections stay operationally tracked
  and excluded from active positive JSONL; reserved inactive negative-staging schema ready for future use).
- Cursor/page-based unlimited SQLite ingestion (eliminates legacy 50-job / 10,000-detection caps).
- Site-level leakage-free train/validation split generation.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import threading
from typing import Any
import uuid

from .auto_vlm_review import normalize_vlm_technology_context
from .core.filesystem import atomic_write_json, atomic_write_text
from .core.time_utils import utc_now_iso
from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file

logger = logging.getLogger(__name__)

_SITE_UUID_NAMESPACE = uuid.UUID("c7f23a9e-8b4d-5e1c-9f21-4a7b8c9d0e1f")
_DATE_TOKEN_RE = re.compile(r"(?:^|[_\-\s/\\])(20\d{2}[-_]?(?:0[1-9]|1[0-2])[-_]?(?:0[1-9]|[12]\d|3[01]))(?:$|[_\-\s/\\.])")
_SCAN_SUFFIX_RE = re.compile(r"(?:[_\-\s]+(?:scan|flight|pass|run|ortho|thermal|ir|rgb|v\d+|\d{6,8}))+$", re.IGNORECASE)


def _normalize_site_slug(raw_name: str) -> str:
    stem = Path(str(raw_name or "")).stem if "." in str(raw_name or "") else str(raw_name or "")
    cleaned = _DATE_TOKEN_RE.sub(" ", stem)
    cleaned = _SCAN_SUFFIX_RE.sub("", cleaned.strip())
    slug = re.sub(r"[^a-z0-9]+", "_", cleaned.casefold()).strip("_")
    return slug or "site_unnamed"


def _extract_scan_date(raw_path: str | Path | None) -> str | None:
    if not raw_path:
        return None
    m = _DATE_TOKEN_RE.search(str(raw_path))
    if not m:
        return None
    digits = re.sub(r"[^0-9]", "", m.group(1))
    if len(digits) == 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return None


def _infer_technology_from_path(raw_path: str | Path | None) -> str:
    if not raw_path:
        return "unknown"
    parts = [p.casefold() for p in Path(str(raw_path)).parts]
    has_tf = False
    has_cs = False
    for part in parts:
        tokens = set(re.split(r"[^a-z0-9]+", part))
        if tokens & {"thin", "thinfilm", "cdte", "cigs", "series6", "firstsolar"} or "thin_film" in part or "thin-film" in part:
            has_tf = True
        if tokens & {"poly", "mono", "csi", "crystalline", "silicon", "polycrystalline", "monocrystalline"}:
            has_cs = True
    if has_tf and has_cs:
        return "mixed"
    if has_tf:
        return "thin_film"
    if has_cs:
        return "crystalline_silicon"
    return "unknown"


def resolve_local_site_and_scan_identity(
    *,
    asset_path: str | Path | None = None,
    site_name: str | None = None,
    project_id: str | None = None,
    module_type: str | None = None,
    centroid_lon_lat: tuple[float, float] | None = None,
    job_id: str | None = None,
    scan_date: str | None = None,
    asset_sha256: str | None = None,
) -> dict[str, Any]:
    """Resolve deterministic local `site_id` (UUID5), `scan_id`, and strict `technology` without manual renaming."""
    p_str = str(asset_path or "").strip()
    p_obj = Path(p_str) if p_str else None
    raw_site = str(site_name or "").strip()
    if not raw_site and p_obj is not None:
        parent_nm = p_obj.parent.name if p_obj.parent and p_obj.parent.name else ""
        if parent_nm and parent_nm.casefold() not in {"images", "ortho", "orthomosaic", "thermal", "raw", "data", "scans"}:
            raw_site = parent_nm
        else:
            raw_site = p_obj.stem or parent_nm or "site_unnamed"
    site_slug = _normalize_site_slug(raw_site or "site_unnamed")

    geo_bucket: str | None = None
    if centroid_lon_lat is not None and len(centroid_lon_lat) == 2:
        lon_v, lat_v = float(centroid_lon_lat[0]), float(centroid_lon_lat[1])
        if math.isfinite(lon_v) and math.isfinite(lat_v) and -180.0 <= lon_v <= 180.0 and -90.0 <= lat_v <= 90.0:
            geo_bucket = f"{round(lat_v, 2):.2f},{round(lon_v, 2):.2f}"

    site_seed = f"geo:{geo_bucket}" if geo_bucket else f"slug:{site_slug}|proj:{str(project_id or 'default').strip()}"
    site_uuid = str(uuid.uuid5(_SITE_UUID_NAMESPACE, site_seed))

    eff_date = str(scan_date or "").strip() or _extract_scan_date(p_str) or "undated"
    norm_asset = os.path.normcase(p_str).replace("\\", "/") if p_str else ""
    scan_seed = f"{site_uuid}|{eff_date}|{str(asset_sha256 or '').strip() or norm_asset or str(job_id or '')}"
    scan_id = f"scan-{hashlib.sha256(scan_seed.encode('utf-8')).hexdigest()[:16]}"

    tech = normalize_vlm_technology_context(module_type)
    if tech == "unknown":
        tech = _infer_technology_from_path(p_str)

    return {
        "site_id": site_uuid,
        "site_slug": site_slug,
        "scan_id": scan_id,
        "scan_date": eff_date,
        "technology": tech,
        "identity_basis": "georeferenced_centroid_1km" if geo_bucket else "folder_slug",
    }


def discover_local_multisite_datasets(
    root_dirs: list[str | Path],
    *,
    max_depth: int = 6,
) -> dict[str, Any]:
    """Discover local multi-site GeoTIFF/GeoJSON pairs and YOLO `data.yaml` folders with zero silent truncation."""
    sites: dict[str, dict[str, Any]] = {}
    records: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for raw_root in root_dirs or []:
        base = Path(str(raw_root)).expanduser()
        if not base.is_dir() or is_link_or_reparse_point(base):
            skipped.append({"path": str(base), "reason": "missing_or_linked_root"})
            continue
        base_resolved = base.resolve()
        base_depth = len(base_resolved.parts)
        for cur_dir, dirnames, filenames in os.walk(base_resolved, topdown=True, followlinks=False):
            cur_p = Path(cur_dir)
            if len(cur_p.parts) - base_depth >= int(max_depth):
                dirnames[:] = []
            dirnames[:] = sorted(
                d for d in dirnames
                if not d.startswith(".") and d not in {"__pycache__", "node_modules", ".git", "cache"}
                and not is_link_or_reparse_point(cur_p / d)
            )
            f_sorted = sorted(filenames)
            has_yaml = "data.yaml" in f_sorted
            tifs = [cur_p / f for f in f_sorted if Path(f).suffix.casefold() in {".tif", ".tiff", ".btf"} and is_regular_nonsymlink_file(cur_p / f)]
            geojsons = [cur_p / f for f in f_sorted if Path(f).suffix.casefold() in {".geojson", ".json"} and "manifest" not in f.casefold() and is_regular_nonsymlink_file(cur_p / f)]

            if has_yaml and is_regular_nonsymlink_file(cur_p / "data.yaml"):
                ident = resolve_local_site_and_scan_identity(asset_path=cur_p / "data.yaml", site_name=cur_p.name)
                rec = {
                    "kind": "yolo_dataset",
                    "path": str(cur_p / "data.yaml"),
                    "directory": str(cur_p),
                    **ident,
                }
                records.append(rec)
                s_bkt = sites.setdefault(ident["site_id"], {"site_id": ident["site_id"], "site_slug": ident["site_slug"], "technology": ident["technology"], "scans": []})
                s_bkt["scans"].append(rec)
            elif tifs:
                for tif_p in tifs:
                    ident = resolve_local_site_and_scan_identity(asset_path=tif_p)
                    rec = {
                        "kind": "orthomosaic_scan",
                        "path": str(tif_p),
                        "directory": str(cur_p),
                        "paired_geojsons": [str(g) for g in geojsons],
                        **ident,
                    }
                    records.append(rec)
                    s_bkt = sites.setdefault(ident["site_id"], {"site_id": ident["site_id"], "site_slug": ident["site_slug"], "technology": ident["technology"], "scans": []})
                    s_bkt["scans"].append(rec)

    return {
        "site_count": len(sites),
        "record_count": len(records),
        "skipped_count": len(skipped),
        "sites": list(sites.values()),
        "records": records,
        "skipped": skipped,
    }


_TECHNOLOGY_DISPLAY_LABELS: dict[str, str] = {
    "thin_film": "Thin-film",
    "crystalline_silicon": "Polycrystalline / crystalline-silicon",
    "mixed": "Mixed (poly + thin-film)",
    "unknown": "Unknown",
}


def _provenance_tier_for_trust(trust_tier: str) -> str:
    if trust_tier == "trusted_human":
        return "verified_positive"
    if trust_tier == "vlm_pseudo":
        return "pseudo_positive"
    if trust_tier == "rejected_operational":
        return "rejected"
    return "pending_review"


def resolve_vlm_label(det: dict[str, Any], by_index: dict[int, dict[str, Any]]) -> int:
    """Use human-annotated original class for VLM; leave detector class untouched."""
    current = int(det.get("model_index", det.get("class_index", 0)))
    measurement = det.get("measurement") or {}
    if not isinstance(measurement, dict):
        measurement = {}
    provenance = measurement.get("provenance") or {}
    extra = provenance.get("extra_measurement") or {} if isinstance(provenance, dict) else {}
    original = det.get("original_geojson_class") or measurement.get("original_geojson_class")
    if not original and isinstance(extra, dict):
        original = extra.get("original_geojson_class")
    # A subsequent explicit human correction takes priority over the imported label.
    if not det.get("edited") and not det.get("vlm_changed"):
        if original:
            for idx, info in by_index.items():
                if str(info.get("name", "")).casefold() == str(original).casefold():
                    return idx
        raw = det.get("raw_yolo_class_index")
        if type(raw) is int and raw in by_index:
            return raw
    return current


def _classify_trust_tier(det: dict[str, Any]) -> str:
    st = str(det.get("review_status") or "needs_review").strip().casefold()
    v_act = str(det.get("vlm_action") or "").strip().casefold()
    if bool(det.get("excluded")) or st == "rejected" or v_act == "rejected_fp":
        return "rejected_operational"
    # An explicit reviewer decision outranks model/VLM consensus.
    if st == "approved" or bool(det.get("manual")) or str(det.get("source") or "").strip().casefold() in {"manual", "geojson"}:
        return "trusted_human"
    if st == "vlm_auto_reclassified" or v_act in {"confirmed", "reclassified"}:
        return "vlm_pseudo"
    if st == "confirmed" and not det.get("consensus_promoted") and not (det.get("consensus_frame_count") or 0) >= 3:
        return "trusted_human"
    return "model_unverified"


def _canonical_sample_uid(
    site_id: str,
    scan_id: str,
    det_id: str,
    raw_cls_idx: int,
    polygon: list[list[float]],
) -> str:
    poly_sig = ";".join(f"{round(float(pt[0]), 1)},{round(float(pt[1]), 1)}" for pt in polygon[:8])
    raw = f"{site_id}|{scan_id}|{det_id}|{int(raw_cls_idx)}|{poly_sig}"
    return "vlm-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def balanced_quick_subset(records: list[dict[str, Any]], limit: int, *, seed: int = 42) -> list[dict[str, Any]]:
    """Deterministically round-robin classes and sites before expensive image cropping."""
    from collections import defaultdict, deque
    groups = defaultdict(lambda: defaultdict(deque))
    for row in sorted(records, key=lambda r: hashlib.sha256(f"{seed}:{r.get('sample_id')}".encode()).hexdigest()):
        groups[int(row["class_index"])][str(row["site_id"])].append(row)
    classes = sorted(groups)
    site_queues = {cls: deque(sorted(groups[cls])) for cls in classes}
    selected = []
    while classes and len(selected) < limit:
        remaining = []
        for cls in classes:
            if len(selected) >= limit:
                break
            queue = site_queues[cls]
            if not queue:
                continue
            site = queue.popleft()
            selected.append(groups[cls][site].popleft())
            if groups[cls][site]:
                queue.append(site)
            if queue:
                remaining.append(cls)
        classes = remaining
    return selected


def build_site_level_vlm_splits(
    samples: list[dict[str, Any]],
    *,
    val_fraction: float = 0.20,
    seed: int = 42,
) -> dict[str, Any]:
    """Split VLM corpus samples strictly by `site_id` so zero tiles or repeated scans leak across train/val."""
    by_site: dict[str, list[dict[str, Any]]] = {}
    for rec in samples or []:
        if not isinstance(rec, dict):
            continue
        sid = str(rec.get("site_id") or "unknown_site")
        by_site.setdefault(sid, []).append(rec)

    site_ids = sorted(by_site.keys())
    if len(site_ids) <= 1:
        return {
            "train_site_ids": list(site_ids),
            "val_site_ids": [],
            "train_samples": [s for sid in site_ids for s in by_site[sid]],
            "val_samples": [],
            "leakage_verified": True,
            "warning": "Single site present; all samples assigned to train (no cross-site val split possible).",
        }

    ordered_sites = sorted(
        site_ids,
        key=lambda sid: hashlib.sha256(f"{int(seed)}:{sid}".encode("utf-8")).hexdigest(),
    )
    frac = max(0.05, min(0.50, float(val_fraction)))
    val_count = max(1, min(len(ordered_sites) - 1, int(round(len(ordered_sites) * frac))))
    val_sites = sorted(ordered_sites[:val_count])
    train_sites = sorted(ordered_sites[val_count:])
    val_set = set(val_sites)
    train_samples = [s for sid in train_sites for s in by_site[sid]]
    val_samples = [s for sid in val_sites for s in by_site[sid]]
    overlap = set(train_sites) & val_set
    return {
        "train_site_ids": train_sites,
        "val_site_ids": val_sites,
        "train_samples": train_samples,
        "val_samples": val_samples,
        "leakage_verified": len(overlap) == 0,
        "warning": None,
    }


def retrieve_trusted_site_references(
    store: Any, asset: dict[str, Any], detection: dict[str, Any], *,
    project_id: str, job_id: str, module_type: str | None = None,
    max_references: int = 2,
) -> list[dict[str, Any]]:
    """Retrieve earlier same-site/class human references from authoritative SQLite review state."""
    current_path = str(asset.get("asset_path") or asset.get("path") or "")
    current = resolve_local_site_and_scan_identity(
        asset_path=current_path, site_name=asset.get("site_name"),
        project_id=project_id, module_type=asset.get("module_type") or module_type,
    )
    if not project_id or not current_path or current["site_slug"] == "site_unnamed" or current["technology"] not in {"thin_film", "crystalline_silicon"}:
        return []
    # Do not read an untrusted snapshot or send cross-project imagery to a provider.
    from .auto_vlm_review import allowed_vlm_reclassification_targets
    from .config import load_class_map
    children = allowed_vlm_reclassification_targets(detection.get("class_name"), technology=current["technology"])
    indices = {int(detection.get("class_index", detection.get("model_index", -1)))}
    if children:
        indices.update(int(i) for i, info in load_class_map().model_by_index.items() if info["name"] in children)
    refs = []
    for row in store.list_trusted_site_reference_candidates(project_id, sorted(indices)):
        path = str(row.get("asset_path") or "")
        source_job = str(row.get("source_job_id") or "")
        if not path or not source_job or source_job == job_id or os.path.normcase(path) == os.path.normcase(current_path):
            continue
        request = row.get("source_request") or {}
        prior = resolve_local_site_and_scan_identity(
            asset_path=path, site_name=request.get("site_name"), project_id=project_id,
            module_type=row.get("module_technology") or request.get("module_type"),
        )
        if prior["site_id"] != current["site_id"] or prior["technology"] != current["technology"] or prior["scan_id"] == current["scan_id"]:
            continue
        # Reject ambiguous generic folder names and unrelated mounts with identical slugs.
        if not asset.get("site_name") or not request.get("site_name"):
            if Path(path).parent.resolve() != Path(current_path).parent.resolve():
                continue
        # Persisted detection polygons are source pixels, even for georeferenced assets.
        geometry = row.get("geometry") or {}
        poly = geometry.get("polygon")
        if not isinstance(poly, list) or len(poly) < 3 or not is_regular_nonsymlink_file(Path(path)):
            continue
        refs.append({"asset_path": path, "polygon": poly, "class_name": row["class_name"],
                     "detection_id": row["id"], "site_id": prior["site_id"], "scan_id": prior["scan_id"]})
        if len(refs) >= max(1, min(2, int(max_references))):
            break
    return refs


class SiteVLMCorpusCollector:
    """Thread-safe, idempotent, positive-only incremental multi-site VLM SFT corpus collector."""

    def __init__(self, app_home: str | Path) -> None:
        self.app_home = Path(app_home).expanduser().resolve()
        self.corpus_dir = self.app_home / "vlm_corpus"
        self.index_path = self.corpus_dir / "corpus_index.json"
        self.positives_jsonl = self.corpus_dir / "positives.jsonl"
        self.negatives_staging_jsonl = self.corpus_dir / "negatives_staging.jsonl"
        # Site memory is a distinct, versioned index, never a negative-learning corpus.
        self.site_memory_path = self.app_home / "vlm_site_memory" / "trusted_references.json"
        self._lock = threading.RLock()

    def _load_index_locked(self) -> dict[str, Any]:
        if is_regular_nonsymlink_file(self.index_path):
            try:
                doc = json.loads(self.index_path.read_text(encoding="utf-8"))
                if isinstance(doc, dict) and isinstance(doc.get("samples"), dict):
                    return doc
            except (OSError, ValueError):
                logger.debug("Corrupt VLM corpus index ignored at %s", self.index_path, exc_info=True)
        return {
            "schema_version": "1.0.0",
            "policy": "positive_only_initial",
            "negative_learning_active": False,
            "negative_learning_enabled": False,
            "supported_sample_types": ["positive", "negative"],
            "updated_utc": utc_now_iso(),
            "rejected_operational_excluded_count": 0,
            "skipped_unverified_count": 0,
            "samples": {},
            "negative_staging_count": 0,
        }

    def _persist_locked(self, idx_doc: dict[str, Any]) -> None:
        self.corpus_dir.mkdir(parents=True, exist_ok=True)
        idx_doc["updated_utc"] = utc_now_iso()
        idx_doc["positive_sample_count"] = len(idx_doc["samples"])
        idx_doc["site_count"] = len({str(v.get("site_id") or "") for v in idx_doc["samples"].values() if isinstance(v, dict)})
        atomic_write_json(self.index_path, idx_doc, indent=2, ensure_ascii=False, mode=0o600)
        lines = [
            json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
            for _, rec in sorted(idx_doc["samples"].items())
        ]
        atomic_write_text(self.positives_jsonl, ("\n".join(lines) + "\n") if lines else "", mode=0o600)
        self._persist_site_memory_locked(idx_doc["samples"])
        if not self.negatives_staging_jsonl.exists():
            atomic_write_text(self.negatives_staging_jsonl, "", mode=0o600)

    def _persist_site_memory_locked(self, samples: dict[str, dict[str, Any]]) -> None:
        """Publish only freshly verified human positives, separated by project and site."""
        refs = [{key: value for key, value in sample.items() if key != "collected_utc"}
                for _, sample in sorted(samples.items())
                if isinstance(sample, dict) and sample.get("human_verified") is True and sample.get("trust_tier") == "trusted_human"
                and sample.get("project_id") and sample.get("site_id") and sample.get("site_slug") != "site_unnamed"]
        # A digest versions the exact snapshot; corrections/rejections regenerate it without stale references.
        revision = hashlib.sha256(json.dumps(refs, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        atomic_write_json(self.site_memory_path, {"schema_version": "1.0.0", "revision": revision, "references": refs}, mode=0o600)

    def collect_from_assets(
        self,
        assets: list[dict[str, Any]],
        *,
        project_id: str | None = None,
        job_id: str | None = None,
        module_type: str | None = None,
        positive_only: bool = True,
        include_pseudo_positives: bool = False,
        source_dataset: str | None = None,
    ) -> dict[str, Any]:
        """Incrementally collect positive-only VLM samples from detection assets with full site/scan/class lineage."""
        from .config import canonical_class_entries
        by_index = {int(info["model_index"]): info for info in canonical_class_entries()}
        added = 0
        updated = 0
        excluded_rejected = 0
        skipped_unverified = 0
        skipped_invalid = 0

        with self._lock:
            idx_doc = self._load_index_locked()
            samples_map: dict[str, dict[str, Any]] = idx_doc["samples"]
            # Index prior records by stable observation, not editable class/geometry.
            prior_by_observation: dict[tuple[str, str, str], list[str]] = {}
            for uid, sample in samples_map.items():
                key = (str(sample.get("project_id") or ""), str(sample.get("job_id") or ""), str(sample.get("source_annotation_id") or ""))
                if key[1] and key[2]:
                    prior_by_observation.setdefault(key, []).append(uid)

            for asset in assets or []:
                if not isinstance(asset, dict):
                    continue
                a_path = str(asset.get("asset_path") or asset.get("path") or "").strip()
                ident = resolve_local_site_and_scan_identity(
                    asset_path=a_path or None,
                    site_name=asset.get("site_name"),
                    project_id=project_id,
                    module_type=asset.get("module_type") or module_type,
                    job_id=job_id,
                    asset_sha256=asset.get("sha256"),
                )
                for det in asset.get("detections") or []:
                    if not isinstance(det, dict):
                        continue
                    det_id = str(det.get("id") or det.get("annotation_id") or "")
                    observation_key = (str(project_id or ""), str(job_id or ""), det_id)
                    previous_uids = prior_by_observation.get(observation_key, [])
                    trust_tier = _classify_trust_tier(det)
                    if trust_tier == "rejected_operational":
                        # Withdraw previously accepted examples instead of learning them as negatives.
                        for prior_uid in previous_uids:
                            samples_map.pop(prior_uid, None)
                        prior_by_observation.pop(observation_key, None)
                        excluded_rejected += 1
                        continue
                    if positive_only:
                        if trust_tier == "model_unverified":
                            skipped_unverified += 1
                            continue
                        if trust_tier == "vlm_pseudo" and not include_pseudo_positives:
                            skipped_unverified += 1
                            continue
                    poly = det.get("polygon") or (det.get("geometry") or {}).get("polygon") or []
                    if not isinstance(poly, (list, tuple)) or len(poly) < 3:
                        skipped_invalid += 1
                        continue
                    clean_poly = [[round(float(pt[0]), 2), round(float(pt[1]), 2)] for pt in poly if isinstance(pt, (list, tuple)) and len(pt) >= 2]
                    if len(clean_poly) < 3:
                        skipped_invalid += 1
                        continue

                    cls_idx = int(det.get("class_index", det.get("model_index", 0)))
                    raw_cls_idx = resolve_vlm_label(det, by_index)
                    raw_cls_name = str(by_index.get(raw_cls_idx, {}).get("name") or det.get("class_name") or f"class_{raw_cls_idx}")
                    cur_cls_name = str(det.get("class_name") or raw_cls_name)
                    uid = _canonical_sample_uid(ident["site_id"], ident["scan_id"], det_id, raw_cls_idx, clean_poly)
                    norm_tech = normalize_vlm_technology_context(det.get("module_technology") or ident["technology"])
                    rec = {
                        "sample_uid": uid,
                        "sample_type": "positive",
                        "policy": "positive_only",
                        "trust_tier": trust_tier,
                        "provenance_tier": _provenance_tier_for_trust(trust_tier),
                        "human_verified": trust_tier == "trusted_human",
                        "site_id": ident["site_id"],
                        "site_slug": ident["site_slug"],
                        "scan_id": ident["scan_id"],
                        "scan_date": ident["scan_date"],
                        "technology": norm_tech,
                        "module_technology": norm_tech,
                        "module_technology_display": _TECHNOLOGY_DISPLAY_LABELS.get(norm_tech, "Unknown"),
                        "project_id": str(project_id or ""),
                        "job_id": str(job_id or ""),
                        "asset_path": a_path,
                        "source_dataset": str(source_dataset or ""),
                        "source_annotation_id": det_id,
                        "class_index": cls_idx,
                        "class_name": cur_cls_name,
                        "raw_yolo_class_index": raw_cls_idx,
                        "raw_yolo_class_name": raw_cls_name,
                        "yolo_original_class_index": int(det.get("yolo_original_class_index", raw_cls_idx)),
                        "yolo_original_class_name": str(det.get("yolo_original_class_name") or raw_cls_name),
                        "original_obb": clean_poly,
                        "confidence": det.get("confidence"),
                        "delta_t_c": det.get("delta_t_c") if det.get("delta_t_c") is not None else det.get("delta_t"),
                        "t_max_c": det.get("t_max_c") if det.get("t_max_c") is not None else det.get("max_temp"),
                        "detection_source": str(det.get("detection_source") or det.get("source") or "yolo26_pass1"),
                        "collected_utc": utc_now_iso(),
                    }
                    existed = uid in samples_map or bool(previous_uids)
                    for prior_uid in previous_uids:
                        if prior_uid != uid:
                            samples_map.pop(prior_uid, None)
                    samples_map[uid] = rec
                    if observation_key[1] and observation_key[2]:
                        prior_by_observation[observation_key] = [uid]
                    if existed:
                        updated += 1
                    else:
                        added += 1

            idx_doc["rejected_operational_excluded_count"] = int(idx_doc.get("rejected_operational_excluded_count") or 0) + excluded_rejected
            idx_doc["skipped_unverified_count"] = int(idx_doc.get("skipped_unverified_count") or 0) + skipped_unverified
            self._persist_locked(idx_doc)
            total_pos = len(samples_map)
            site_n = int(idx_doc["site_count"])

        return {
            "added": added,
            "updated": updated,
            "excluded_rejected_operational": excluded_rejected,
            "skipped_unverified": skipped_unverified,
            "skipped_invalid": skipped_invalid,
            "total_positive_samples": total_pos,
            "site_count": site_n,
            "corpus_path": str(self.positives_jsonl),
        }

    def collect_from_store_paginated(
        self,
        store: Any,
        *,
        project_id: str | None = None,
        positive_only: bool = True,
        include_pseudo_positives: bool = False,
        page_size: int = 500,
    ) -> dict[str, Any]:
        """AUD-02: Cursor-paged cumulative positive-only ingestion across ALL project jobs & detections (no 50/10k caps)."""
        proj_ids: list[str] = []
        if project_id:
            proj_ids = [str(project_id)]
        elif hasattr(store, "list_projects"):
            proj_ids = [str(p["id"]) for p in (store.list_projects() or []) if isinstance(p, dict) and p.get("id")]

        jobs_scanned = 0
        rows_scanned = 0
        totals = {"added": 0, "updated": 0, "excluded_rejected_operational": 0, "skipped_unverified": 0, "skipped_invalid": 0}
        step = max(50, min(2000, int(page_size)))

        for pid in proj_ids:
            all_jobs = store.list_project_records(pid, "jobs") if hasattr(store, "list_project_records") else (store.list_jobs(pid, limit=100000) or [])
            for job in all_jobs or []:
                if not isinstance(job, dict) or str(job.get("kind") or "") != "inference":
                    continue
                run_id = str(job.get("run_id") or "")
                jid = str(job.get("id") or "")
                if not run_id:
                    continue
                jobs_scanned += 1
                req = job.get("request") if isinstance(job.get("request"), dict) else {}
                mod_type = req.get("module_type")
                asset_path = str(req.get("asset_path") or "")

                cursor: str | None = None
                seen_cursors: set[str] = set()
                while True:
                    page = store.list_detections_page(
                        run_id,
                        limit=step,
                        cursor=cursor,
                        include_retired=False,
                        include_excluded=True,
                    )
                    items = list(page.get("items") or [])
                    if not items:
                        break
                    rows_scanned += len(items)
                    # Multi-asset jobs must use the actual asset path for every observation.
                    by_asset: dict[str, list[dict[str, Any]]] = {}
                    for item in items:
                        by_asset.setdefault(str(item.get("asset_path") or asset_path), []).append(item)
                    res_p = self.collect_from_assets(
                        [{"asset_path": path, "module_type": mod_type, "detections": rows} for path, rows in by_asset.items()],
                        project_id=pid,
                        job_id=jid,
                        module_type=mod_type,
                        positive_only=positive_only,
                        include_pseudo_positives=include_pseudo_positives,
                    )
                    for k in totals:
                        totals[k] += int(res_p.get(k) or 0)
                    nxt = page.get("next_cursor")
                    if not page.get("has_more") or not nxt or str(nxt) in seen_cursors:
                        break
                    seen_cursors.add(str(nxt))
                    cursor = str(nxt)

        summary = self.summary()
        return {
            **totals,
            "jobs_scanned": jobs_scanned,
            "detections_scanned": rows_scanned,
            "total_positive_samples": summary["positive_sample_count"],
            "site_count": summary["site_count"],
            "corpus_path": str(self.positives_jsonl),
        }

    def summary(self) -> dict[str, Any]:
        """Return current cumulative corpus metrics and site breakdown."""
        with self._lock:
            doc = self._load_index_locked()
            samples = list(doc.get("samples", {}).values())
            by_tech: dict[str, int] = {}
            by_site: dict[str, int] = {}
            for s in samples:
                if not isinstance(s, dict):
                    continue
                tk = str(s.get("technology") or "unknown")
                sk = str(s.get("site_id") or "unknown")
                by_tech[tk] = by_tech.get(tk, 0) + 1
                by_site[sk] = by_site.get(sk, 0) + 1
            class_by_tech: dict[str, dict[str, int]] = {}
            prov_counts: dict[str, int] = {}
            for s_item in samples:
                if not isinstance(s_item, dict):
                    continue
                c_nm = str(s_item.get("raw_yolo_class_name") or s_item.get("class_name") or "unknown")
                t_nm = str(s_item.get("module_technology") or s_item.get("technology") or "unknown")
                t_b = class_by_tech.setdefault(c_nm, {})
                t_b[t_nm] = int(t_b.get(t_nm, 0)) + 1
                p_tr = str(s_item.get("provenance_tier") or _provenance_tier_for_trust(str(s_item.get("trust_tier") or "")))
                prov_counts[p_tr] = int(prov_counts.get(p_tr, 0)) + 1
            return {
                "schema_version": doc.get("schema_version", "1.0.0"),
                "policy": doc.get("policy", "positive_only_initial"),
                "negative_learning_active": bool(doc.get("negative_learning_active", False)),
                "negative_learning_enabled": bool(doc.get("negative_learning_enabled", False)),
                "positive_sample_count": len(samples),
                "provenance_tier_counts": prov_counts,
                "class_by_technology": class_by_tech,
                "site_count": len(by_site),
                "by_technology": by_tech,
                "rejected_operational_excluded_count": int(doc.get("rejected_operational_excluded_count") or 0),
                "skipped_unverified_count": int(doc.get("skipped_unverified_count") or 0),
                "corpus_path": str(self.positives_jsonl),
            }

    def build_splits(self, *, val_fraction: float = 0.20, seed: int = 42) -> dict[str, Any]:
        """Generate leakage-free site-level train/val splits from the persisted positive-only corpus."""
        with self._lock:
            doc = self._load_index_locked()
            samples = [v for v in doc.get("samples", {}).values() if isinstance(v, dict)]
        return build_site_level_vlm_splits(samples, val_fraction=val_fraction, seed=seed)
