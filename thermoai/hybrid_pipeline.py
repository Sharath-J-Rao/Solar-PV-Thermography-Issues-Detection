"""Hybrid Missed-Defect Pipeline, 3-2-1 Triangulation, Linear Row Anomaly Scanner, IEC/Site RAG & VLM Fine-Tuning Exporter.

Architecture (SolarPV v2.9.59):
  1. Pass 1 (High-Confidence YOLO26-OBB + SAHI): Direct acceptance into the run's defect database.
  2. Pass 2 (Low-Confidence YOLO [conf_floor .. conf_thresh] + Calibrated Radiometric Delta-T + Linear Row-Profile Scanner):
     Recovers faint/small/unusual hotspots, diode faults, and full-row linear anomalies
     (String Hot, String Short Circuit, Tracker Malfunction, Combiner Box Offline).
  3. 3-2-1 Multi-Frame Triangulation & Active Re-Detection:
     - Present in >= 3 nearest overlapping raw frames -> Marked & Confirmed (review_status='confirmed').
     - Present in == 2 nearest overlapping raw frames -> Flagged for QA (review_status='needs_review').
     - Present in == 1 frame -> Re-sends ALL nearest overlapping raw frames covering that projected footprint
       through a focused high-sensitivity re-detection + radiometric Delta-T verification pass:
         * Re-evaluation upgrades to 3+ frames -> Marked ('confirmed')
         * Re-evaluation upgrades to 2 frames -> Flagged ('needs_review')
         * Still 1 frame -> Retained safely under review ('needs_review') so valid defects are never missed.
  4. Pass 3 Triage (IEC TS 62446-3 + Site Rules RAG + VLM / Human QA) & VLM SFT Dataset Export:
     - Built-in + customizable RAG knowledge base retrieved automatically into VLM Review prompts.
     - 1-click VLM Fine-Tuning Package exporter producing padded crops, ShareGPT/Qwen2.5-VL/LLaVA JSONL,
       OpenAI Vision SFT JSONL, RAG corpus snapshot, and a ready-to-run LoRA fine-tuning script (`train_vlm_lora.py`).
"""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty

import os
import logging

import hashlib
import json
import math
import re
import uuid
import zipfile
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
from shapely.geometry import Polygon

from .obb import OBBDetection, _polygon_iou_cached, _spatial_candidates, _spatial_index, _valid_polygon

LINEAR_ARRAY_CLASS_INDICES: frozenset[int] = frozenset({5, 6, 10, 20, 33})

DEFAULT_IEC_RAG_RULES: tuple[dict[str, Any], ...] = (
    {
        "rule_id": "iec-62446-3-cat1",
        "standard": "IEC TS 62446-3",
        "title": "CoA Category 1 — Minor Thermal Anomaly (Delta-T 2°C to 10°C)",
        "classes": ["hotspot", "single_cell_hotspot", "multicell_hotspot", "suspected_soiling", "dirt"],
        "guidance": (
            "Calibrated Delta-T between 2°C and 10°C at >=600 W/m² irradiance typically indicates minor cell mismatch, "
            "light soiling, or early degradation. Flag under review rather than discarding when observed across >=2 views."
        ),
    },
    {
        "rule_id": "iec-62446-3-cat2",
        "standard": "IEC TS 62446-3",
        "title": "CoA Category 2 — Moderate/Major Substring & Bypass Diode Fault (Delta-T 10°C to 20°C)",
        "classes": ["diode_failure", "substring_short_circuit", "module_failure"],
        "guidance": (
            "Linear 1/3 or 2/3 module heating or stepped longitudinal block heating with Delta-T >= 4°C–15°C indicates "
            "activated bypass diode or substring short-circuit; full uniform single-panel heating indicates Module Hot."
        ),
    },
    {
        "rule_id": "iec-62446-3-cat3",
        "standard": "IEC TS 62446-3",
        "title": "CoA Category 3 — Severe Point/Junction Heating (Delta-T > 20°C)",
        "classes": ["hotspot", "junction_box_hot", "module_reverse_polarity"],
        "guidance": (
            "Localized cell or junction-box Delta-T exceeding 20°C requires priority O&M confirmation. Verify across "
            "multiple viewing angles to rule out specular sun glare (specular glare moves across module glass between frames)."
        ),
    },
    {
        "rule_id": "iec-linear-string-tracker-cb",
        "standard": "IEC TS 62446-3 / Utility PV Array Rules",
        "title": "Linear Multi-Module Anomalies — String Hot, String Short Circuit, Tracker Malfunction & Combiner Box Offline",
        "classes": ["string_failure", "string_reverse_polarity", "tracker_malfunction", "combiner_box_offline", "table_disorientation"],
        "guidance": (
            "Open-circuit strings (String Hot) and offline combiner blocks (Combiner Box Offline) run 2°C–7°C uniformly "
            "warmer than load-carrying peer strings because unconverted solar power dissipates as heat across 14–84+ modules. "
            "Tracker Malfunction / Table Disorientation spans an entire tracker torque-tube row with uniform apparent "
            "irradiance/reflection contrast relative to neighbouring rows and near-zero internal hotspot Delta-T."
        ),
    },
    {
        "rule_id": "site-sun-glare-triangulation",
        "standard": "Multi-View Photogrammetric Triangulation Rule",
        "title": "3-2-1 Multi-Frame Triangulation & Glare Rejection",
        "classes": ["hotspot", "diode_failure", "module_failure", "string_failure", "tracker_malfunction", "combiner_box_offline"],
        "guidance": (
            "True thermal defects remain stationary on the exact physical module coordinates across >=3 overlapping drone "
            "frames. Specular solar reflection shifts position as the drone moves along the flight line. Single-frame "
            "detections trigger automatic neighbour-frame re-detection and remain flagged under review if unconfirmed."
        ),
    },
)


class HybridRAGStore:
    """Persistent IEC TS 62446-3 + Site-Rule RAG knowledge store for VLM triage and SFT export."""

    _CANONICAL_SIMPLE_PID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9_-]{0,62}[a-z0-9])?$")

    def __init__(self, app_home: str | Path) -> None:
        from .filesystem import is_link_or_reparse_point
        self.app_home = Path(app_home)
        if is_link_or_reparse_point(self.app_home):
            raise ValueError("Application home directory cannot be a symbolic link or reparse point.")
        self.rag_dir = self.app_home / "vlm_rag"
        if is_link_or_reparse_point(self.rag_dir):
            raise ValueError("VLM RAG storage directory cannot be a symbolic link or reparse point.")
        self.rag_dir.mkdir(parents=True, exist_ok=True)

    def _rules_file(self, project_id: str) -> Path:
        import hashlib
        from .filesystem import is_link_or_reparse_point
        if is_link_or_reparse_point(self.rag_dir):
            raise ValueError("VLM RAG storage directory cannot be a symbolic link or reparse point.")
        raw_pid = str("default" if project_id is None or project_id == "" else project_id)
        if "--" not in raw_pid and self._CANONICAL_SIMPLE_PID_RE.fullmatch(raw_pid):
            stem = raw_pid
        else:
            prefix = re.sub(r"[^a-z0-9_-]+", "_", raw_pid.casefold()).strip("_-")[:24] or "proj"
            digest = hashlib.sha256(raw_pid.encode("utf-8")).hexdigest()[:16]
            stem = f"{prefix}--{digest}"
        target = self.rag_dir / f"{stem}_rules.json"
        if is_link_or_reparse_point(target):
            raise ValueError("VLM RAG rules file cannot be a symbolic link or reparse point.")
        return target

    def _read_validated_custom_rules(self, p: Path, *, strict: bool) -> list[dict[str, Any]]:
        import logging
        from .filesystem import is_link_or_reparse_point
        if is_link_or_reparse_point(p):
            raise ValueError("VLM RAG rules file cannot be a symbolic link or reparse point.")
        if not p.exists():
            return []
        raw_bytes: bytes | None = None
        try:
            if not p.is_file():
                raise ValueError(f"VLM RAG rules path is not a regular file: {p.name}")
            raw_bytes = p.read_bytes()
            loaded = json.loads(raw_bytes.decode("utf-8"))
            if not isinstance(loaded, list) or any(not isinstance(item, dict) for item in loaded):
                raise ValueError(f"VLM RAG rules file {p.name} must contain a JSON array of rule objects.")
            return [r for r in loaded if isinstance(r, dict) and r.get("rule_id")]
        except Exception as exc:
            logging.getLogger(__name__).error("Failed to read/validate VLM RAG rules file %s: %s", p, exc)
            if not strict:
                return []
            if raw_bytes is not None:
                ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                quarantine = self.rag_dir / f".{p.name}.corrupt-{ts}-{uuid.uuid4().hex[:8]}.bak"
                try:
                    self._atomic_write_bytes(quarantine, raw_bytes)
                except OSError:
                    logging.getLogger(__name__).debug("Quarantine snapshot write skipped for %s", p, exc_info=True)
            raise ValueError(
                f"Existing VLM RAG rules file '{p.name}' is malformed or unreadable and was preserved without overwriting."
            ) from exc

    def _atomic_write_bytes(self, target: Path, payload_bytes: bytes) -> None:
        import logging
        import stat as _stat
        from .filesystem import is_link_or_reparse_point
        if is_link_or_reparse_point(self.rag_dir) or is_link_or_reparse_point(target):
            raise ValueError("Refusing to write VLM RAG data through a symbolic link or reparse point.")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        tmp_path = self.rag_dir / f".{target.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        fd = os.open(str(tmp_path), flags, 0o600)
        try:
            st = os.fstat(fd)
            if not _stat.S_ISREG(st.st_mode):
                raise ValueError("Temporary VLM RAG file is not a regular file.")
            view = memoryview(payload_bytes)
            written = 0
            while written < len(payload_bytes):
                written += os.write(fd, view[written:])
            os.fsync(fd)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                logging.getLogger(__name__).debug("RAG temp fd close skipped", exc_info=True)
            try:
                os.unlink(tmp_path)
            except OSError:
                logging.getLogger(__name__).debug("RAG temp unlink skipped", exc_info=True)
            raise
        os.close(fd)
        try:
            if is_link_or_reparse_point(target):
                raise ValueError("Target VLM RAG file became a symbolic link or reparse point before commit.")
            from .core.filesystem import atomic_replace_with_retry
            atomic_replace_with_retry(tmp_path, target)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                logging.getLogger(__name__).debug("RAG temp cleanup skipped", exc_info=True)
            raise

    def list_rules(self, project_id: str = "default", *, strict: bool = False) -> list[dict[str, Any]]:
        """Execute list rules on ``HybridRAGStore``."""
        p = self._rules_file(project_id)
        custom = self._read_validated_custom_rules(p, strict=strict)
        by_id = {r["rule_id"]: dict(r, builtin=True) for r in DEFAULT_IEC_RAG_RULES}
        for r in custom:
            by_id[str(r["rule_id"])] = {**r, "builtin": False}
        return list(by_id.values())

    def upsert_rule(
        self,
        project_id: str,
        *,
        title: str,
        guidance: str,
        classes: Sequence[str] = (),
        standard: str = "Site SOP",
        rule_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute upsert rule on ``HybridRAGStore``."""
        clean_title = str(title or "").strip()[:180]
        clean_guidance = str(guidance or "").strip()[:2000]
        if not clean_title or not clean_guidance:
            raise ValueError("RAG rule title and guidance text are required.")
        rid = str(rule_id or f"site-{uuid.uuid4().hex[:10]}").strip()
        p = self._rules_file(project_id)
        loaded = self._read_validated_custom_rules(p, strict=True)
        existing = [x for x in loaded if isinstance(x, dict) and str(x.get("rule_id")) != rid]
        new_rule = {
            "rule_id": rid,
            "standard": str(standard or "Site SOP").strip()[:100],
            "title": clean_title,
            "classes": [str(c).strip() for c in classes if str(c).strip()],
            "guidance": clean_guidance,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        existing.append(new_rule)
        encoded = (json.dumps(existing, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        self._atomic_write_bytes(p, encoded)
        return new_rule

    def delete_rule(self, project_id: str, rule_id: str) -> bool:
        """Execute delete rule on ``HybridRAGStore``."""
        p = self._rules_file(project_id)
        if not p.exists():
            return False
        raw = self._read_validated_custom_rules(p, strict=True)
        kept = [x for x in raw if isinstance(x, dict) and str(x.get("rule_id")) != str(rule_id)]
        if len(kept) == len(raw):
            return False
        encoded = (json.dumps(kept, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        self._atomic_write_bytes(p, encoded)
        return True

    def retrieve_context(
        self,
        *,
        project_id: str = "default",
        query: str = "",
        class_names: Sequence[str] = (),
        delta_t_values: Sequence[float] = (),
        module_type: str | None = None,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Execute retrieve context on ``HybridRAGStore``."""
        rules = self.list_rules(project_id)
        q_tokens = set(re.findall(r"[a-z0-9_]+", str(query or "").casefold()))
        cls_set = {str(c).strip().casefold() for c in class_names if str(c).strip()}
        max_dt = max((float(v) for v in delta_t_values if v is not None and math.isfinite(float(v))), default=0.0)

        scored: list[tuple[float, dict[str, Any]]] = []
        for r in rules:
            score = 0.25 if not r.get("builtin", True) else 0.10
            r_classes = {str(c).casefold() for c in (r.get("classes") or ())}
            overlap_cls = len(cls_set & r_classes)
            if overlap_cls:
                score += 2.5 * overlap_cls
            hay = f"{r.get('title', '')} {r.get('guidance', '')} {' '.join(r_classes)}".casefold()
            hay_tokens = set(re.findall(r"[a-z0-9_]+", hay))
            score += 0.35 * len(q_tokens & hay_tokens)
            if max_dt >= 20.0 and "cat3" in str(r.get("rule_id", "")):
                score += 1.8
            elif 10.0 <= max_dt < 20.0 and "cat2" in str(r.get("rule_id", "")):
                score += 1.8
            elif 1.5 <= max_dt < 10.0 and "cat1" in str(r.get("rule_id", "")):
                score += 1.5
            if module_type and str(module_type).casefold() in hay:
                score += 1.0
            scored.append((score, r))

        scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("rule_id", ""))))
        return [item for _, item in scored[: max(1, int(top_k))]]


def coalesce_collinear_linear_anomalies(
    detections: Sequence[OBBDetection],
    *,
    conf_floor: float = 0.12,
    conf_thresh: float = 0.25,
    source_width: int | None = None,
    source_height: int | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> list[OBBDetection]:
    """Promote and coalesce collinear Pass-2 sub-threshold fragments for String Hot, String Short, Tracker Malfunction & Combiner Box Offline."""
    items = list(detections)
    if len(items) < 2:
        return items

    linear_indices = [
        idx for idx, d in enumerate(items)
        if int(d.class_index) in LINEAR_ARRAY_CLASS_INDICES and float(d.confidence) >= conf_floor
    ]
    if len(linear_indices) < 2:
        return items

    polys: dict[int, Polygon] = {}
    axes: dict[int, tuple[float, float, float]] = {}
    for idx in linear_indices:
        p = _valid_polygon(items[idx].polygon)
        if p is None:
            continue
        mrr = p.minimum_rotated_rectangle
        if mrr.geom_type != "Polygon" or mrr.area <= 1.0:
            continue
        coords = list(mrr.exterior.coords)[:4]
        edges = []
        for k in range(4):
            dx = float(coords[(k + 1) % 4][0] - coords[k][0])
            dy = float(coords[(k + 1) % 4][1] - coords[k][1])
            el = math.hypot(dx, dy)
            if el > 1e-6:
                edges.append((math.atan2(dy, dx) % math.pi, el))
        if not edges:
            continue
        maj_ang, maj_len = max(edges, key=lambda x: x[1])
        min_len = min(el for _, el in edges)
        polys[idx] = p
        axes[idx] = (maj_ang, maj_len, max(1.0, min_len))

    parent = {idx: idx for idx in polys}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    # HR-65-POST-TILE-HANG-FIX: Replace O(N^2) pairwise pa.distance(pb) loop (which froze 30-50 min at conf=0.10)
    # with per-class Shapely STRtree spatial index + cached centroids + cooperative cancel_check!
    from shapely.geometry import box as _shp_box
    from .obb import _spatial_candidates, _spatial_index

    valid_lin = sorted(polys.keys())
    centroids = {idx: (float(polys[idx].centroid.x), float(polys[idx].centroid.y)) for idx in valid_lin}
    by_cls: dict[int, list[int]] = {}
    for idx in valid_lin:
        by_cls.setdefault(int(items[idx].class_index), []).append(idx)

    for cls_id, cls_indices in by_cls.items():
        if len(cls_indices) < 2:
            continue
        cls_polys = [polys[idx] for idx in cls_indices]
        tree, id_map, wkb_map, tree_indices = _spatial_index(cls_polys)
        gap_mult = 2.5 if cls_id == 33 else 2.2
        cross_mult = 1.15 if cls_id == 33 else 0.55
        for pos_a, idx_a in enumerate(cls_indices):
            if cancel_check is not None and (pos_a & 63) == 0:
                cancel_check()
            pa = polys[idx_a]
            ang_a, _maj_a, min_a = axes[idx_a]
            cax, cay = centroids[idx_a]
            ax0, ay0, ax1, ay1 = pa.bounds
            search_pad = max(4.0, min_a * gap_mult)
            if tree is not None:
                q_box = _shp_box(ax0 - search_pad, ay0 - search_pad, ax1 + search_pad, ay1 + search_pad)
                cand_positions = sorted(_spatial_candidates(tree, id_map, wkb_map, tree_indices, q_box, len(cls_indices)))
            else:
                cand_positions = range(pos_a + 1, len(cls_indices))
            for pos_b in cand_positions:
                if pos_b <= pos_a:
                    continue
                idx_b = cls_indices[pos_b]
                if find(idx_a) == find(idx_b):
                    continue
                pb = polys[idx_b]
                ang_b, _maj_b, min_b = axes[idx_b]
                d_ang = abs(ang_a - ang_b) % math.pi
                d_ang = min(d_ang, math.pi - d_ang)
                if math.degrees(d_ang) > 18.0:
                    continue
                max_gap = min(min_a, min_b) * gap_mult
                bx0, by0, bx1, by1 = pb.bounds
                if bx0 > ax1 + max_gap or bx1 < ax0 - max_gap or by0 > ay1 + max_gap or by1 < ay0 - max_gap:
                    continue
                if float(pa.distance(pb)) > max_gap:
                    continue
                cbx, cby = centroids[idx_b]
                dx_c = cbx - cax
                dy_c = cby - cay
                cross_track = abs(-math.sin(ang_a) * dx_c + math.cos(ang_a) * dy_c)
                if cross_track <= cross_mult * max(min_a, min_b):
                    ra, rb = find(idx_a), find(idx_b)
                    if ra != rb:
                        parent[rb] = ra

    groups: dict[int, list[int]] = {}
    for idx in valid_lin:
        groups.setdefault(find(idx), []).append(idx)

    consumed: set[int] = set()
    coalesced: list[OBBDetection] = []
    from shapely.ops import unary_union

    for members in groups.values():
        if len(members) < 2:
            continue
        distinct_sources = {items[m].source_id for m in members if items[m].source_id}
        has_sub = any(float(items[m].confidence) < conf_thresh for m in members)
        if not has_sub and len(distinct_sources) < 2:
            continue
        unioned = unary_union([polys[m] for m in members])
        mrr = unioned.minimum_rotated_rectangle
        if mrr.geom_type != "Polygon" or mrr.area <= 4.0:
            continue
        corners = tuple((float(x), float(y)) for x, y in list(mrr.exterior.coords)[:4])
        if len(corners) != 4:
            continue
        # HR-78-STITCH-BOUNDS-CLAMP: Clamp coalesced rotated corners strictly inside [0..W, 0..H].
        if source_width is not None and source_height is not None and source_width > 0 and source_height > 0:
            fw, fh = float(source_width), float(source_height)
            corners = tuple((min(fw, max(0.0, cx)), min(fh, max(0.0, cy))) for cx, cy in corners)
            if _valid_polygon(corners) is None:
                continue
        best_member = max((items[m] for m in members), key=lambda d: float(d.confidence))
        boosted_conf = min(0.98, max(float(best_member.confidence), conf_thresh + 0.04 * min(4, len(members))))
        consumed.update(members)
        coalesced.append(
            replace(
                best_member,
                polygon=corners,
                confidence=round(boosted_conf, 4),
                stitched_fragment_count=len(members),
                stitch_method="hybrid_pass2_collinear_linear_recovery",
                consensus_promoted=has_sub or best_member.consensus_promoted,
            )
        )

    output = [d for idx, d in enumerate(items) if idx not in consumed]
    output.extend(coalesced)
    return output


def run_pass2_and_triangulation(
    *,
    primary_detections: Sequence[OBBDetection],
    pass2_candidates: Sequence[OBBDetection],
    registered_frames: Sequence[dict[str, Any]],
    raw_results_by_path: dict[str, Any],
    conf_thresh: float,
    pass2_conf_floor: float = 0.12,
    pass2_min_delta_t_c: float = 2.5,
    suppress_single_frame_glare: bool = True,
    redetect_crop_fn: Callable[[str, list[list[float]], float], list[OBBDetection]] | None = None,
) -> tuple[list[OBBDetection], dict[str, str], dict[str, Any]]:
    """Execute Hybrid Pass 2 (Low-Conf + Delta-T + Linear Row Recovery) and 3-2-1 Multi-Frame Triangulation."""
    from .inference import project_ortho_box_to_nearest_raw_frames
    from .radiometry import is_mechanical_zero_class, measure_raw_frame_temperatures

    kept: list[OBBDetection] = list(primary_detections)
    pass1_count = len(kept)
    kept_polys = [_valid_polygon(d.polygon) for d in kept]
    tree, id_map, wkb_map, tree_indices = _spatial_index(kept_polys)
    promoted_pass2_polys: list[Polygon] = []

    pass2_recovered = 0
    coalesced_pass2 = sorted(
        coalesce_collinear_linear_anomalies(
            pass2_candidates, conf_floor=pass2_conf_floor, conf_thresh=conf_thresh
        ),
        key=lambda d: -float(d.confidence),
    )

    for cand in coalesced_pass2:
        c_conf = float(cand.confidence)
        if not math.isfinite(c_conf) or c_conf < pass2_conf_floor:
            continue
        c_poly = _valid_polygon(cand.polygon)
        if c_poly is None:
            continue
        already = False
        cand_is_spanning = int(cand.class_index) in LINEAR_ARRAY_CLASS_INDICES
        if tree is not None:
            hits = _spatial_candidates(tree, id_map, wkb_map, tree_indices, c_poly, pass1_count)
            for h_idx in hits:
                kp = kept_polys[h_idx]
                if kp is not None:
                    k_det = kept[h_idx]
                    k_is_spanning = int(k_det.class_index) in LINEAR_ARRAY_CLASS_INDICES
                    inter = float(c_poly.intersection(kp).area)
                    smaller = min(float(c_poly.area), float(kp.area))
                    if smaller <= 0:
                        continue
                    iou_val = _polygon_iou_cached(c_poly, kp)
                    if cand_is_spanning and not k_is_spanning:
                        if iou_val >= 0.35 or (inter / max(1e-6, float(c_poly.area))) >= 0.55:
                            already = True
                            break
                    elif iou_val >= 0.20 or (inter / smaller) >= 0.55:
                        already = True
                        break
        if not already and promoted_pass2_polys:
            for pp in promoted_pass2_polys:
                if c_poly.bounds[2] <= pp.bounds[0] or pp.bounds[2] <= c_poly.bounds[0] or c_poly.bounds[3] <= pp.bounds[1] or pp.bounds[3] <= c_poly.bounds[1]:
                    continue
                inter = float(c_poly.intersection(pp).area)
                smaller = min(float(c_poly.area), float(pp.area))
                if smaller > 0 and (_polygon_iou_cached(c_poly, pp) >= 0.20 or (inter / max(1e-6, float(c_poly.area) if cand_is_spanning else smaller)) >= 0.55):
                    already = True
                    break
        if already:
            continue

        dt_val = cand.delta_t_c
        if dt_val is None and registered_frames and not is_mechanical_zero_class(cand.class_index):
            _, p_markers = project_ortho_box_to_nearest_raw_frames(cand.polygon, list(registered_frames), top_k=2)
            for pm in p_markers:
                if pm.get("inside_frame") and pm.get("image_path") and pm.get("polygon_px"):
                    try:
                        tm = measure_raw_frame_temperatures(
                            str(pm["image_path"]), [{"class_index": cand.class_index, "polygon_px": pm["polygon_px"]}]
                        )
                        if tm and tm[0] and tm[0].get("delta_t_c") is not None:
                            dt_val = float(tm[0]["delta_t_c"])
                            cand = replace(cand, **{k: v for k, v in tm[0].items() if hasattr(cand, k)})
                            break
                    except Exception:
                        logging.getLogger(__name__).debug("Non-fatal fallback path at line 424", exc_info=True)

        is_linear_cls = int(cand.class_index) in LINEAR_ARRAY_CLASS_INDICES
        distinct_cnt = len({str(v) for v in cand.source_frame_aliases if v} | ({str(cand.source_frame_id)} if cand.source_frame_id else set()))
        passes_pass2 = (
            c_conf >= conf_thresh
            or (dt_val is not None and float(dt_val) >= pass2_min_delta_t_c)
            or (is_linear_cls and (cand.stitched_fragment_count >= 2 or c_conf >= max(0.14, pass2_conf_floor)))
            or distinct_cnt >= 2
        )
        if passes_pass2:
            kept.append(replace(cand, consensus_promoted=True))
            kept_polys.append(c_poly)
            promoted_pass2_polys.append(c_poly)
            pass2_recovered += 1

    triage_by_key: dict[str, str] = {}
    marked_3plus = 0
    flagged_2 = 0
    resent_single = 0
    upgraded_by_resend = 0
    flagged_1_under_review = 0
    glare_suppressed_1frame = 0

    triangulated_output: list[OBBDetection] = []
    for idx_d, det in enumerate(kept):
        frames = {str(v).strip() for v in det.source_frame_aliases if str(v).strip()}
        if det.source_frame_id:
            frames.add(str(det.source_frame_id).strip())

        inside_markers: list[dict[str, Any]] = []
        if registered_frames:
            _, cand_m = project_ortho_box_to_nearest_raw_frames(det.polygon, list(registered_frames), top_k=8)
            inside_markers = [m for m in cand_m if m.get("inside_frame") and m.get("image_path")]

        extra_frames = list(det.source_frame_aliases)
        extra_dets = list(det.source_detection_aliases)
        for m in inside_markers:
            if len(frames) >= 3:
                break
            r_path = str(Path(str(m["image_path"])))
            f_key = hashlib.sha256(str(Path(r_path).resolve()).casefold().encode("utf-8")).hexdigest()[:16]
            if f_key in frames:
                continue
            poly_px = m.get("polygon_px") or []
            if len(poly_px) != 4:
                continue
            hit = False
            r_res = raw_results_by_path.get(r_path)
            if r_res and getattr(r_res, "detections", None):
                p_arr = np.asarray(poly_px, dtype=float)
                c_arr = p_arr.mean(axis=0)
                diag = max(14.0, float(np.linalg.norm(p_arr.max(axis=0) - p_arr.min(axis=0))))
                for r_det in r_res.detections:
                    if r_det.class_index == det.class_index or int(det.class_index) in LINEAR_ARRAY_CLASS_INDICES:
                        rc = np.asarray(r_det.polygon, dtype=float).mean(axis=0)
                        if float(np.linalg.norm(c_arr - rc)) <= 0.75 * diag:
                            hit = True
                            break
            if hit:
                frames.add(f_key)
                extra_frames.append(f_key)

        if len(frames) <= 1 and len(inside_markers) > 1:
            resent_single += 1
            before_cnt = len(frames)
            for m in inside_markers:
                if len(frames) >= 3:
                    break
                r_path = str(Path(str(m["image_path"])))
                f_key = hashlib.sha256(str(Path(r_path).resolve()).casefold().encode("utf-8")).hexdigest()[:16]
                if f_key in frames:
                    continue
                poly_px = m.get("polygon_px") or []
                if len(poly_px) != 4:
                    continue
                resend_hit = False
                if callable(redetect_crop_fn):
                    try:
                        resend_dets = redetect_crop_fn(r_path, poly_px, pass2_conf_floor)
                        layout_cls_ids = {0, 12, 13, 34}
                        if any(
                            float(rd.confidence) >= pass2_conf_floor
                            and int(rd.class_index) not in layout_cls_ids
                            and (
                                int(rd.class_index) == int(det.class_index)
                                or (
                                    int(det.class_index) not in LINEAR_ARRAY_CLASS_INDICES
                                    and int(rd.class_index) not in LINEAR_ARRAY_CLASS_INDICES
                                )
                            )
                            for rd in (resend_dets or ())
                        ):
                            resend_hit = True
                    except Exception:
                        resend_hit = False
                if not resend_hit and not is_mechanical_zero_class(det.class_index):
                    try:
                        if Path(r_path).is_file():
                            tm_chk = measure_raw_frame_temperatures(
                                r_path, [{"class_index": det.class_index, "polygon_px": poly_px}]
                            )
                            if tm_chk and tm_chk[0] and tm_chk[0].get("delta_t_c") is not None:
                                dt_probe = float(tm_chk[0]["delta_t_c"])
                                if dt_probe >= pass2_min_delta_t_c:
                                    resend_hit = True
                                elif dt_probe < 1.0:
                                    m["_verified_cool_panel"] = True
                    except Exception:
                        logging.getLogger(__name__).debug("Non-fatal fallback path at line 533", exc_info=True)
                if resend_hit:
                    frames.add(f_key)
                    extra_frames.append(f_key)
                    extra_dets.append(f"{f_key}-resend{len(extra_dets)+1:03d}")
            if len(frames) > before_cnt:
                upgraded_by_resend += 1

        frame_count = max(1, len(frames))
        det_final = replace(
            det,
            source_frame_aliases=tuple(sorted(set(extra_frames))),
            source_detection_aliases=tuple(sorted(set(extra_dets))),
            consensus_frame_count=frame_count,
        )
        key_id = det_final.source_detection_id or f"idx-{idx_d}"
        if frame_count >= 3:
            marked_3plus += 1
            triage_by_key[key_id] = "confirmed"
            det_final = replace(det_final, confidence=min(0.99, round(max(float(det_final.confidence), conf_thresh) + 0.05, 4)))
        elif frame_count == 2:
            flagged_2 += 1
            triage_by_key[key_id] = "needs_review"
        else:
            cool_other_views = sum(1 for m in inside_markers if m.get("_verified_cool_panel"))
            if (
                suppress_single_frame_glare
                and len(inside_markers) >= 4
                and cool_other_views >= 3
                and not is_mechanical_zero_class(det_final.class_index)
            ):
                glare_suppressed_1frame += 1
                triage_by_key[key_id] = "glare_suppressed"
                continue
            flagged_1_under_review += 1
            triage_by_key[key_id] = "needs_review"
        triangulated_output.append(det_final)

    summary = {
        "hybrid_pipeline_enabled": True,
        "pass1_primary_count": len(primary_detections),
        "pass2_recovered_count": pass2_recovered,
        "triangulated_confirmed_3plus_frames": marked_3plus,
        "triangulated_flagged_2_frames": flagged_2,
        "single_frame_resent_to_nearest_images": resent_single,
        "single_frame_upgraded_on_resend": upgraded_by_resend,
        "single_frame_flagged_under_review": flagged_1_under_review,
        "single_frame_glare_suppressed_in_4plus_views": glare_suppressed_1frame,
        "total_output_detections": len(triangulated_output),
    }
    return triangulated_output, triage_by_key, summary


def export_vlm_sft_and_rag_package(
    *,
    store: Any,
    app_home: str | Path,
    project_id: str,
    job_id: str | None = None,
    include_needs_review: bool = False,
    vlm_train_params: dict[str, Any] | None = None,
    positive_only: bool = False,
) -> Path:
    """Export a complete VLM Fine-Tuning (SFT LoRA) & RAG Corpus ZIP from reviewed SolarPV detections."""
    from .config import canonical_class_entries, inference_display_name
    from .vlm_review import DEFAULT_VLM_MAX_PIXELS, asset_polygon_to_qwen_bbox_2d, encode_crop_jpeg_bytes

    app_home_p = Path(app_home)
    rag_store = HybridRAGStore(app_home_p)
    rag_rules = rag_store.list_rules(project_id)
    taxonomy = sorted(canonical_class_entries(), key=lambda c: int(c["model_index"]))
    by_idx = {int(c["model_index"]): c for c in taxonomy}

    from .vlm_corpus_collector import resolve_local_site_and_scan_identity, build_site_level_vlm_splits, resolve_vlm_label, balanced_quick_subset
    jobs_to_scan: list[dict[str, Any]] = []
    if job_id:
        j = store.get_job(job_id)
        if j and j.get("kind") == "inference" and j.get("run_id") and (not positive_only or j.get("project_id") == project_id):
            jobs_to_scan.append(j)
    else:
        raw_jobs = store.list_completed_inference_job_refs(project_id) if positive_only else (
            store.list_jobs(project_id, limit=50)
            if hasattr(store, "list_jobs")
            else store.list_project_records(project_id, "jobs")[:50]
        )
        for j_meta in raw_jobs:
            if j_meta.get("kind") == "inference" and j_meta.get("status") == "completed" and j_meta.get("run_id"):
                full_j = j_meta if positive_only else store.get_job(j_meta["id"])
                if full_j:
                    jobs_to_scan.append(full_j)

    allowed_statuses = {"confirmed", "rejected"} | ({"needs_review"} if include_needs_review else set())
    export_dir = app_home_p / "vlm_sft_packages" / project_id
    export_dir.mkdir(parents=True, exist_ok=True)
    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    zip_path = export_dir / f"vlm_sft_and_rag_{project_id[:8]}_{ts_slug}_{uuid.uuid4().hex[:6]}.zip"

    sharegpt_lines: list[str] = []
    openai_lines: list[str] = []
    rag_exemplars: list[dict[str, Any]] = []
    sample_idx = 0
    seen_samples: set[tuple[str, str, str]] = set()

    def reviewed_rows(run_id: str):
        # Legacy export remains compatible; active positive-only training has no 10k cap.
        if not positive_only:
            yield from store.list_detections(run_id, limit=10000, include_retired=False, include_excluded=True)
            return
        cursor = None
        while True:
            page = store.list_detections_page(run_id, limit=500, cursor=cursor, include_retired=False, include_excluded=False)
            items = page["items"]
            approved = store.human_approved_detection_ids(run_id, [str(row["id"]) for row in items])
            for row in items:
                if row.get("review_status") in {"approved", "confirmed"} and (row.get("manual") or row["id"] in approved):
                    yield row
            if not page.get("has_more") or not page.get("next_cursor") or page["next_cursor"] == cursor:
                break
            cursor = page["next_cursor"]


    quick_selected = None
    quick_val_sites = set()
    if positive_only and bool((vlm_train_params or {}).get("quick_train")):
        # Scan metadata only, deduplicate observations, and choose sites BEFORE raster crop extraction.
        candidates = []
        quick_seen = set()
        for job_rec in jobs_to_scan:
            run_id = str(job_rec["run_id"])
            req = job_rec.get("request") or {}
            mod_type = str(req.get("module_type") or "other")
            for row in reviewed_rows(run_id):
                ap = str(row.get("asset_path") or "").strip()
                poly = dict_or_empty(row.get("geometry")).get("polygon") or row.get("polygon") or []
                if not ap or len(poly) < 3 or not Path(ap).is_file() or row.get("excluded"):
                    continue
                ident = resolve_local_site_and_scan_identity(asset_path=ap, site_name=req.get("site_name"),
                    project_id=project_id, module_type=row.get("module_technology") or mod_type)
                cls = resolve_vlm_label(row, by_idx)
                signature = (ident["site_id"], ident["scan_id"], cls, json.dumps([[round(float(v),3) for v in pt[:2]] for pt in poly]))
                if signature in quick_seen:
                    continue
                quick_seen.add(signature)
                candidates.append({"sample_id": str(row["id"]), "run_id": run_id, "site_id": ident["site_id"], "class_index": cls})
        split_quick = build_site_level_vlm_splits(candidates, val_fraction=float((vlm_train_params or {}).get("val_size", 0.1) or 0.1))
        train_quick = balanced_quick_subset(split_quick["train_samples"], 400)
        eval_quick = balanced_quick_subset(split_quick["val_samples"], 100)
        quick_selected = {(r["run_id"], r["sample_id"]) for r in train_quick + eval_quick}
        quick_val_sites = {r["site_id"] for r in eval_quick}

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for job_rec in jobs_to_scan:
            run_id = str(job_rec["run_id"])
            mod_type = str((job_rec.get("request") or {}).get("module_type") or (job_rec.get("result") or {}).get("module_type") or "other")
            for row in reviewed_rows(run_id):
                if quick_selected is not None and (run_id, str(row["id"])) not in quick_selected:
                    continue
                st = str(row.get("review_status") or "")
                is_false_pos = bool(row.get("excluded")) or st == "rejected"
                if positive_only and is_false_pos:
                    continue
                if not positive_only and st not in allowed_statuses and not is_false_pos:
                    continue
                ap = str(row.get("asset_path") or "").strip()
                if not ap or not Path(ap).is_file():
                    continue
                geom = dict_or_empty(row.get("geometry"))
                poly = geom.get("polygon") or row.get("polygon") or []
                if len(poly) < 3:
                    continue
                ident = resolve_local_site_and_scan_identity(asset_path=ap, site_name=(job_rec.get("request") or {}).get("site_name"),
                    project_id=project_id, module_type=row.get("module_technology") or mod_type)
                # Same scan/geometry/class can originate from repeated inference jobs with different IDs.
                observation = json.dumps([resolve_vlm_label(row, by_idx), [[round(float(v), 3) for v in pt[:2]] for pt in poly]], separators=(",", ":"))
                key = (ident["site_id"], ident["scan_id"], observation)
                if positive_only and key in seen_samples:
                    continue
                seen_samples.add(key)
                try:
                    eff_sft_px = int((vlm_train_params or {}).get("image_max_pixels") or DEFAULT_VLM_MAX_PIXELS)
                    jpeg_bytes, bounds = encode_crop_jpeg_bytes(Path(ap), {**geom, "polygon": poly}, dynamic_resolution=True, max_pixels=eff_sft_px)
                    raw_markers_row = row.get("raw_image_markers") if isinstance(row.get("raw_image_markers"), list) else None
                    if raw_markers_row:
                        from .vlm_service import build_multiview_vlm_composite_jpeg
                        merged_sft_jpg = build_multiview_vlm_composite_jpeg(jpeg_bytes, raw_markers_row)
                        if merged_sft_jpg:
                            jpeg_bytes = merged_sft_jpg
                except Exception:
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/hybrid_pipeline.py:773", exc_info=True)
                    continue
                sample_idx += 1
                img_rel = f"images/sample_{sample_idx:05d}.jpg"
                zf.writestr(img_rel, jpeg_bytes)

                yolo_cons_idx = int(row.get("model_index", row.get("class_index", 0)))
                # Preserve the annotated detailed class only in the VLM dataset.
                c_idx = resolve_vlm_label(row, by_idx) if positive_only else yolo_cons_idx
                raw_c_info = by_idx.get(c_idx, {"name": f"class_{c_idx}", "display_name": f"Class {c_idx}", "class_id": c_idx})
                c_info = {**raw_c_info, "display_name": inference_display_name(raw_c_info)}
                dt_c = row.get("delta_t_c")
                tmax_c = row.get("t_max_c")
                mv_frames = int(row.get("consensus_frame_count") or 1)
                matched_rules = rag_store.retrieve_context(
                    project_id=project_id,
                    class_names=[c_info["name"]],
                    delta_t_values=[dt_c] if dt_c is not None else (),
                    module_type=mod_type,
                    top_k=2,
                )
                rule_ref = matched_rules[0]["title"] if matched_rules else "IEC TS 62446-3 Thermal Inspection Standard"

                user_prompt = (
                    f"<image>\nInspect this 20%-padded solar PV thermal crop (module_type={mod_type}, "
                    f"triangulated_frames={mv_frames}"
                    + (f", T_max={float(tmax_c):.1f}C, Delta_T={float(dt_c):.1f}C" if tmax_c is not None and dt_c is not None else "")
                    + "). Classify the anomaly against the 41-class SolarPV taxonomy and IEC TS 62446-3 rules, "
                    "or reject if false positive / sun glare."
                )
                bbox_2d_sft = None if is_false_pos else asset_polygon_to_qwen_bbox_2d(poly, bounds)
                target_json = json.dumps({
                    "verdict": "reject_false_positive" if is_false_pos else "confirm_defect",
                    "class_name": None if is_false_pos else c_info["name"],
                    "source_class": c_info["name"],
                    "display_name": "False Positive / Sun Glare" if is_false_pos else c_info["display_name"],
                    "bbox_2d": bbox_2d_sft,
                    "iec_rule_applied": rule_ref,
                    "notes": str(row.get("notes") or ("Rejected false positive during human QA." if is_false_pos else f"Confirmed {c_info['display_name']} defect.")),
                }, ensure_ascii=False)

                sharegpt_lines.append(json.dumps({
                    "id": f"solarpv-{sample_idx:05d}",
                    "images": [img_rel],
                    "conversations": [
                        {"from": "human", "value": user_prompt},
                        {"from": "gpt", "value": target_json},
                    ],
                }, ensure_ascii=False))

                openai_lines.append(json.dumps({
                    "messages": [
                        {"role": "system", "content": "You are a solar PV thermography VLM auditor trained on IEC TS 62446-3 and site QC rules."},
                        {"role": "user", "content": user_prompt.replace("<image>\n", ""), "image_path": img_rel},
                        {"role": "assistant", "content": target_json},
                    ]
                }, ensure_ascii=False))

                det_src = str(row.get("detection_source") or "yolo26_pass1")
                prov_tier = (
                    "rejected"
                    if is_false_pos
                    else ("manually_added_positive" if bool(row.get("manual")) else "confirmed_positive")
                )
                rag_exemplars.append({
                    "sample_id": f"solarpv-{sample_idx:05d}",
                    "sample_type": "positive" if not is_false_pos else "operational_rejected_legacy",
                    "provenance_tier": prov_tier,
                    "detection_source": det_src,
                    "site_id": ident["site_id"],
                    "site_slug": ident["site_slug"],
                    "scan_id": ident["scan_id"],
                    "scan_date": ident["scan_date"],
                    "technology": ident["technology"],
                    "module_technology": ident["technology"],
                    "source_annotation_id": row.get("id"),
                    "source_image": ap,
                    "class_index": c_idx,
                    "yolo_consolidated_class_index": yolo_cons_idx,
                    "raw_yolo_class_index": row.get("raw_yolo_class_index"),
                    "raw_yolo_class_name": row.get("raw_yolo_class_name"),
                    "image": img_rel,
                    "verdict": "false_positive" if is_false_pos else "confirmed_defect",
                    "class_name": c_info["name"],
                    "display_name": c_info["display_name"],
                    "module_type": mod_type,
                    "delta_t_c": dt_c,
                    "t_max_c": tmax_c,
                    "triangulated_frames": mv_frames,
                    "notes": str(row.get("notes") or ""),
                    "crop_bounds": [bounds.left, bounds.top, bounds.right, bounds.bottom],
                    "original_obb": [[round(float(pt[0]), 2), round(float(pt[1]), 2)] for pt in poly[:8] if isinstance(pt, (list, tuple)) and len(pt) >= 2],
                })

        dataset_info = {
            "solarpv_thermal_vlm_sft": {"file_name": "qwen2_5_vl_sharegpt_sft.jsonl", "formatting": "sharegpt",
                "columns": {"messages": "conversations", "images": "images"},
                "tags": {"role_tag": "from", "content_tag": "value", "user_tag": "human", "assistant_tag": "gpt"}}
        }
        if positive_only:
            val_fraction = float((vlm_train_params or {}).get("val_size", 0.10) or 0.0)
            if quick_selected is not None:
                train_quick_records = [r for r in rag_exemplars if r["site_id"] not in quick_val_sites]
                eval_quick_records = [r for r in rag_exemplars if r["site_id"] in quick_val_sites]
                split = {"train_samples": train_quick_records, "val_samples": eval_quick_records,
                         "train_site_ids": sorted({r["site_id"] for r in train_quick_records}),
                         "val_site_ids": sorted({r["site_id"] for r in eval_quick_records}),
                         "leakage_verified": True, "quick_train": True, "warning": None if eval_quick_records else "No independent held-out crops available."}
            else:
                split = build_site_level_vlm_splits(rag_exemplars, val_fraction=val_fraction) if val_fraction > 0 else {
                "train_samples": rag_exemplars, "val_samples": [], "train_site_ids": sorted({x["site_id"] for x in rag_exemplars}),
                "val_site_ids": [], "leakage_verified": True, "warning": "Evaluation disabled by operator."}
            held_out = {x["sample_id"] for x in split["val_samples"]}
            train_lines, eval_lines, openai_train, openai_eval = [], [], [], []
            for line, openai_line, exemplar in zip(sharegpt_lines, openai_lines, rag_exemplars):
                is_eval = exemplar["sample_id"] in held_out
                (eval_lines if is_eval else train_lines).append(line)
                (openai_eval if is_eval else openai_train).append(openai_line)
            sharegpt_lines, openai_lines = train_lines, openai_train
            if openai_eval:
                zf.writestr("heldout_site_openai_eval.jsonl", "\n".join(openai_eval) + "\n")
            zf.writestr("site_sample_lineage.json", json.dumps(rag_exemplars, ensure_ascii=False))
            rag_exemplars = [x for x in rag_exemplars if x["sample_id"] not in held_out]
            if eval_lines:
                zf.writestr("heldout_site_eval.jsonl", "\n".join(eval_lines) + "\n")
                dataset_info["solarpv_heldout_site_eval"] = {**dataset_info["solarpv_thermal_vlm_sft"], "file_name": "heldout_site_eval.jsonl"}
            zf.writestr("site_split.json", json.dumps({k:v for k,v in split.items() if k not in {"train_samples","val_samples"}} |
                {"train_count": len(train_lines), "eval_count": len(eval_lines), "positive_only": True}, indent=2))
        sft_joined = ("\n".join(sharegpt_lines) + "\n") if sharegpt_lines else ""
        zf.writestr("qwen3_vl_sharegpt_sft.jsonl", sft_joined)
        zf.writestr("qwen2_5_vl_sharegpt_sft.jsonl", sft_joined)
        zf.writestr("openai_vision_finetune.jsonl", ("\n".join(openai_lines) + "\n") if openai_lines else "")
        zf.writestr(
            "rag_knowledge_base.json",
            json.dumps({
                "schema_version": "1.0.0",
                "exported_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "project_id": project_id,
                "rules": rag_rules,
                "reviewed_exemplar_count": len(rag_exemplars),
                "exemplars": rag_exemplars,
            }, indent=2, ensure_ascii=False) + "\n",
        )
        zf.writestr("dataset_info.json", json.dumps(dataset_info, indent=2) + "\n")
        tp_cfg = dict(vlm_train_params or {})
        eff_model = str(tp_cfg.get("base_model") or "Qwen/Qwen3-VL-8B-Instruct").strip()
        raw_tpl = str(tp_cfg.get("template") or ("qwen3_vl" if "qwen3" in eff_model.casefold() else "qwen2_vl")).strip()
        eff_tpl = ("qwen3_vl" if "qwen3" in eff_model.casefold() else "qwen2_vl") if raw_tpl in {"", "auto"} else ("qwen3_vl" if raw_tpl in {"qwen3-vl", "qwen3_vl"} else ("qwen2_vl" if raw_tpl in {"qwen2_5_vl", "qwen2.5_vl", "qwen2_vl"} else raw_tpl))
        eff_ft = str(tp_cfg.get("finetuning_type") or "lora").strip()
        eff_rank = int(tp_cfg.get("lora_rank") or 16)
        eff_alpha = int(tp_cfg.get("lora_alpha") or 32)
        eff_drop = float(tp_cfg.get("lora_dropout") if tp_cfg.get("lora_dropout") is not None else 0.05)
        eff_target = str(tp_cfg.get("lora_target") or "all").strip()
        eff_bs = int(tp_cfg.get("per_device_train_batch_size") or 1)
        eff_ga = int(tp_cfg.get("gradient_accumulation_steps") or 8)
        eff_lr = float(tp_cfg.get("learning_rate") or 1e-4)
        eff_ep = float(tp_cfg.get("num_train_epochs") or 3.0)
        eff_cut = int(tp_cfg.get("cutoff_len") or 2048)
        eff_max_px = int(tp_cfg.get("image_max_pixels") or 1048576)
        eff_freeze_vt = bool(tp_cfg.get("freeze_vision_tower", True))
        eff_freeze_proj = bool(tp_cfg.get("freeze_multi_modal_projector", False))
        eff_prec = str(tp_cfg.get("precision") or "bf16").strip().lower()
        eff_qbit = str(tp_cfg.get("quantization_bit") or "none").strip().lower()
        extra_cli_lines = ""
        if eff_qbit in {"4", "8"}:
            extra_cli_lines += f'    "--quantization_bit", "{eff_qbit}",\n'
        if eff_prec == "fp16":
            extra_cli_lines += '    "--fp16", "True",\n'
        elif eff_prec == "bf16":
            extra_cli_lines += '    "--bf16", "True",\n'
        lora_cli_lines = (
            f'    "--lora_rank", "{eff_rank}",\n'
            f'    "--lora_alpha", "{eff_alpha}",\n'
            f'    "--lora_dropout", "{eff_drop}",\n'
            f'    "--lora_target", {json.dumps(eff_target)},\n'
        ) if eff_ft == "lora" else ""
        zf.writestr(
            "train_vlm_lora.py",
            '"""Starter LoRA / Full SFT script for Qwen3-VL / Qwen2.5-VL on SolarPV reviewed thermal crops (via LLaMA-Factory; requires llamafactory, qwen-vl-utils>=0.0.14, peft, accelerate)."""\n'
            "import os, shutil, subprocess, sys\n"
            "from pathlib import Path\n\n"
            "def _find_cli():\n"
            "    py_dir = Path(sys.executable).resolve().parent\n"
            "    names = ('llamafactory-cli.exe', 'llamafactory-cli') if os.name == 'nt' else ('llamafactory-cli',)\n"
            "    for d in (py_dir, py_dir / 'Scripts', py_dir.parent.parent / 'venv_vlm_lora' / 'Scripts', py_dir.parent.parent / 'venv_vlm_lora' / 'bin'):\n"
            "        for n in names:\n"
            "            if (d / n).is_file(): return [str(d / n)]\n"
            "    wb = shutil.which('llamafactory-cli')\n"
            "    return [wb] if wb else [sys.executable, '-m', 'llamafactory.cli']\n\n"
            "ARGS = [\n"
            '    "train",\n'
            '    "--stage", "sft",\n'
            '    "--do_train", "True",\n'
            '    "--trust_remote_code", "True",\n'
            '    "--overwrite_output_dir", "True",\n'
            f'    "--model_name_or_path", {json.dumps(eff_model)},\n'
            '    "--dataset_dir", ".",\n'
            '    "--dataset", "solarpv_thermal_vlm_sft",\n'
            f'    "--template", {json.dumps(eff_tpl)},\n'
            f'    "--finetuning_type", {json.dumps(eff_ft)},\n'
            + lora_cli_lines +
            f'    "--freeze_vision_tower", "{"True" if eff_freeze_vt else "False"}",\n'
            f'    "--freeze_multi_modal_projector", "{"True" if eff_freeze_proj else "False"}",\n'
            f'    "--image_max_pixels", "{eff_max_px}",\n'
            f'    "--cutoff_len", "{eff_cut}",\n'
            '    "--output_dir", "./adapter_output",\n'
            f'    "--per_device_train_batch_size", "{eff_bs}",\n'
            f'    "--gradient_accumulation_steps", "{eff_ga}",\n'
            f'    "--learning_rate", "{eff_lr}",\n'
            f'    "--num_train_epochs", "{eff_ep}",\n'
            + (extra_cli_lines if eff_ft == "lora" or "--quantization_bit" not in extra_cli_lines else "".join(ln for ln in extra_cli_lines.splitlines(True) if "--quantization_bit" not in ln)) +
            "]\n"
            'if __name__ == "__main__":\n'
            "    cmd = _find_cli() + ARGS\n"
            '    print("Running:", " ".join(cmd))\n'
            "    sys.exit(subprocess.call(cmd))\n",
        )
        unsloth_lines = [
            '"""High-speed 24GB-GPU Unsloth LoRA / 4-bit QLoRA trainer for Qwen3-VL-8B-Instruct with bbox_2d grounding."""',
            "import json",
            "from pathlib import Path",
            "from PIL import Image",
            f"MODEL_ID = {json.dumps(eff_model)}",
            f"LOAD_IN_4BIT = {'True' if eff_qbit == '4' else 'False'}",
            f"UNSUPPORTED_CONFIG = {bool(eff_qbit == '8' or eff_ft != 'lora' or eff_target != 'all' or eff_freeze_proj)!r}",
            f"LORA_RANK = {eff_rank}",
            f"LORA_ALPHA = {eff_alpha}",
            f"LORA_DROPOUT = {eff_drop}",
            f"LR = {eff_lr}",
            f"EPOCHS = {eff_ep}",
            f"BATCH = {eff_bs}",
            f"GRAD_ACCUM = {eff_ga}",
            f"FREEZE_VISION = {'True' if eff_freeze_vt else 'False'}",
            f"AUTO_MERGE_LORA = {'True' if bool(tp_cfg.get('auto_merge_lora', True)) and eff_ft == 'lora' else 'False'}",
            "def main():",
            "    if UNSUPPORTED_CONFIG: raise ValueError('Selected options require LLaMA-Factory; refusing to silently change training configuration.')",
            "    # HR-60-VLM: Support both Qwen3-VL and Qwen2.5-VL ShareGPT JSONL names plus standalone 16-bit merge.",
            "    from unsloth import FastVisionModel",
            "    from unsloth.trainer import UnslothVisionDataCollator",
            "    from trl import SFTTrainer, SFTConfig",
            "    model, tokenizer = FastVisionModel.from_pretrained(MODEL_ID, load_in_4bit=LOAD_IN_4BIT, use_gradient_checkpointing='unsloth')",
            "    model = FastVisionModel.get_peft_model(model, finetune_vision_layers=not FREEZE_VISION, finetune_language_layers=True, finetune_attention_modules=True, finetune_mlp_modules=True, r=LORA_RANK, lora_alpha=LORA_ALPHA, lora_dropout=LORA_DROPOUT, bias='none', random_state=42)",
            "    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)",
            "    total = sum(p.numel() for p in model.parameters())",
            "    print(f'Trainable parameters: {trainable:,} / {total:,}; freeze_vision={FREEZE_VISION}', flush=True)",
            "    if trainable == 0: raise RuntimeError('No trainable parameters were selected.')",
            "    sft_file = Path('qwen3_vl_sharegpt_sft.jsonl') if Path('qwen3_vl_sharegpt_sft.jsonl').is_file() else Path('qwen2_5_vl_sharegpt_sft.jsonl')",
            "    samples = []",
            "    for ln in sft_file.read_text(encoding='utf-8').splitlines():",
            "        if not ln.strip(): continue",
            "        rec = json.loads(ln); convs = rec['conversations']",
            "        with Image.open(rec['images'][0]) as _im: im = _im.convert('RGB')",
            "        u_txt = convs[0]['value'].replace('<image>', '').strip(); a_txt = convs[1]['value']",
            "        samples.append({'messages': [{'role': 'user', 'content': [{'type': 'image', 'image': im}, {'type': 'text', 'text': u_txt}]}, {'role': 'assistant', 'content': [{'type': 'text', 'text': a_txt}]}]})",
            "    FastVisionModel.for_training(model)",
            "    trainer = SFTTrainer(model=model, tokenizer=tokenizer, data_collator=UnslothVisionDataCollator(model, tokenizer), train_dataset=samples, args=SFTConfig(per_device_train_batch_size=BATCH, gradient_accumulation_steps=GRAD_ACCUM, warmup_ratio=0.05, num_train_epochs=EPOCHS, learning_rate=LR, logging_steps=5, optim='adamw_8bit', weight_decay=0.01, lr_scheduler_type='cosine', seed=42, output_dir='adapter_output', report_to='none', remove_unused_columns=False, dataset_text_field='', dataset_kwargs={'skip_prepare_dataset': True}))",
            "    trainer.train(); model.save_pretrained('adapter_output'); tokenizer.save_pretrained('adapter_output')",
            "    if AUTO_MERGE_LORA and hasattr(model, 'save_pretrained_merged'):",
            "        model.save_pretrained_merged('merged_model', tokenizer, save_method='merged_16bit')",
            "if __name__ == '__main__': main()",
        ]
        zf.writestr("train_unsloth_qwen3vl_lora.py", "\n".join(unsloth_lines) + "\n")
        tq = chr(34) * 3
        sq = chr(39) * 3
        ollama_rules_summary = "\n".join(
            f"- [{r.get('standard', 'IEC TS 62446-3')}] {r.get('title', '')}: {r.get('guidance', '')}"
            for r in rag_rules[:16]
        ).replace(tq, sq)
        zf.writestr(
            "Modelfile.ollama",
            "# Build a domain-grounded local Ollama SolarPV auditor in one command:\n"
            "#   ollama create solarpv-vlm -f Modelfile.ollama\n"
            "FROM qwen2.5vl:7b\n"
            "PARAMETER temperature 0.1\n"
            "PARAMETER num_ctx 8192\n"
            f"SYSTEM {tq}You are the dedicated SolarPV Vision-Language Model (VLM) Detection Auditor. "
            "Inspect 20%-padded solar PV thermal crops (including [ORTHO | RAW VIEW #1 | RAW VIEW #2] multi-view strips) "
            "alongside calibrated Celsius Delta-T telemetry and apply these IEC TS 62446-3 & Site SOP rules:\n"
            f"{ollama_rules_summary}\n"
            f"Distinguish real module/string/tracker/diode/hotspot heating from single-angle sun glare.{tq}\n",
        )
        zf.writestr(
            "README_VLM_TRAINING.md",
            "# SolarPV VLM LoRA Fine-Tuning & IEC RAG Package\n\n"
            f"- **Reviewed Crop Samples Exported:** `{sample_idx}`\n"
            f"- **IEC TS 62446-3 & Site RAG Rules Exported:** `{len(rag_rules)}`\n\n"
            "## 1. Fine-Tune Local VLM (Qwen2.5-VL-7B-Instruct)\n"
            "```bash\npip install llamafactory qwen-vl-utils\npython train_vlm_lora.py\n```\n\n"
            "## 2. Serve Locally & Connect to SolarPV Settings -> VLM\n"
            "Serve the merged LoRA checkpoint with Ollama or vLLM (`http://127.0.0.1:11434/v1`), "
            "open **Settings -> Vision-Language Model (VLM)**, select **Provider: `local`**, enter your model name and `BaseUrl`, "
            "and run VLM + IEC RAG Triage in Detect & Review.\n",
        )
    if hasattr(store, "register_export"):
        try:
            import hashlib
            digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
            store.register_export(
                project_id,
                "vlm_sft_and_rag_zip",
                zip_path,
                job_id=job_id,
                sha256=digest,
                metadata={"sample_count": sample_idx, "rag_rule_count": len(rag_rules), "saved_folder": str(export_dir)},
            )
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback path at line 903", exc_info=True)
    return zip_path



def detect_thermal_linear_string_anomalies(
    image_rgb: np.ndarray,
    existing_detections: Sequence[OBBDetection],
    *,
    x_off: int = 0,
    y_off: int = 0,
    valid_w: int | None = None,
    valid_h: int | None = None,
    source_id: str | None = None,
    synthetic_confidence: float = 0.34,
) -> list[OBBDetection]:
    """Detect missed single String Hot (string_failure, class_index=5) linear thermal strips from thermal imagery."""
    try:
        import cv2
    except Exception:
        return []
    if image_rgb is None or image_rgb.ndim < 2:
        return []
    H_full, W_full = int(image_rgb.shape[0]), int(image_rgb.shape[1])
    vw = min(W_full, int(valid_w)) if valid_w is not None else W_full
    vh = min(H_full, int(valid_h)) if valid_h is not None else H_full
    if vw < 96 or vh < 96:
        return []

    crop = image_rgb[:vh, :vw]
    if crop.ndim == 3 and crop.shape[2] >= 3:
        heat = (
            0.299 * crop[:, :, 0].astype(np.float32)
            + 0.587 * crop[:, :, 1].astype(np.float32)
            + 0.114 * crop[:, :, 2].astype(np.float32)
        )
    else:
        heat = (crop[:, :, 0] if crop.ndim == 3 else crop).astype(np.float32)

    active = heat[heat > 18.0]
    if active.size < 1024:
        return []

    p20, p40, p50, p75 = (float(v) for v in np.percentile(active, (20.0, 40.0, 50.0, 75.0)))
    iqr = max(6.0, p75 - p20)
    hot_thresh = max(p40 + 1.85 * iqr, p50 + 24.0)
    if hot_thresh >= 251.0 or hot_thresh <= p50 + 14.0:
        return []
    hot_frac = float(np.count_nonzero(active >= hot_thresh)) / float(active.size)
    if hot_frac > 0.36 or hot_frac < 0.0012:
        return []

    hot_mask = (heat >= hot_thresh).astype(np.uint8) * 255
    k_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    hot_mask = cv2.morphologyEx(hot_mask, cv2.MORPH_OPEN, k_open)
    k_vert = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 5))
    k_horz = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 1))
    closed_v = cv2.morphologyEx(hot_mask, cv2.MORPH_CLOSE, k_vert)
    closed_h = cv2.morphologyEx(hot_mask, cv2.MORPH_CLOSE, k_horz)
    combined_mask = cv2.bitwise_or(closed_v, closed_h)

    contours_res = cv2.findContours(combined_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    contours = contours_res[0] if len(contours_res) == 2 else contours_res[1]
    if not contours:
        return []

    existing_spanning_polys: list[Polygon] = []
    for ed in existing_detections:
        if int(ed.class_index) in {5, 6, 33}:
            ep = _valid_polygon(ed.polygon)
            if ep is not None:
                existing_spanning_polys.append(ep)

    recovered: list[OBBDetection] = []
    for cnt in contours:
        c_area = float(cv2.contourArea(cnt))
        if c_area < 240.0:
            continue
        rect = cv2.minAreaRect(cnt)
        (_cx, _cy), (rw, rh), _ang = rect
        long_side = float(max(rw, rh))
        short_side = float(min(rw, rh))
        if short_side < 4.5 or short_side > 56.0 or long_side < 52.0:
            continue
        aspect = long_side / max(1.0, short_side)
        if aspect < 4.2:
            continue
        if (c_area / max(1.0, long_side * short_side)) < 0.56:
            continue

        box_pts_local = cv2.boxPoints(rect)
        if (
            np.any(box_pts_local[:, 0] < 1.0) or np.any(box_pts_local[:, 0] > (vw - 2.0))
            or np.any(box_pts_local[:, 1] < 1.0) or np.any(box_pts_local[:, 1] > (vh - 2.0))
        ):
            continue
        strip_mask = np.zeros((vh, vw), dtype=np.uint8)
        cv2.fillConvexPoly(strip_mask, np.round(box_pts_local).astype(np.int32), 1)
        strip_vals = heat[strip_mask > 0]
        if strip_vals.size < 40:
            continue
        strip_med = float(np.median(strip_vals))
        strip_p20 = float(np.percentile(strip_vals, 20.0))
        strip_iqr = float(np.percentile(strip_vals, 80.0) - strip_p20)
        if strip_p20 < (p40 + 1.15 * iqr) or strip_iqr > max(26.0, 0.38 * (strip_med - p20)):
            continue

        bx0 = max(0, int(np.floor(np.min(box_pts_local[:, 0]) - 2.2 * short_side)))
        by0 = max(0, int(np.floor(np.min(box_pts_local[:, 1]) - 2.2 * short_side)))
        bx1 = min(vw, int(np.ceil(np.max(box_pts_local[:, 0]) + 2.2 * short_side)))
        by1 = min(vh, int(np.ceil(np.max(box_pts_local[:, 1]) + 2.2 * short_side)))
        flank_patch = heat[by0:by1, bx0:bx1]
        flank_strip = strip_mask[by0:by1, bx0:bx1]
        flank_neighbors = flank_patch[(flank_strip == 0) & (flank_patch > 22.0)]
        if flank_neighbors.size < 40:
            continue
        flank_med = float(np.median(flank_neighbors))
        if (strip_med - flank_med) < max(16.0, 1.15 * iqr):
            continue

        global_pts = tuple((float(pt[0]) + float(x_off), float(pt[1]) + float(y_off)) for pt in box_pts_local)
        cand_poly = _valid_polygon(global_pts)
        if cand_poly is None:
            continue
        if any(
            (float(cand_poly.intersection(ep).area) / max(1e-6, float(cand_poly.area))) >= 0.35
            for ep in existing_spanning_polys
        ):
            continue

        existing_spanning_polys.append(cand_poly)
        recovered.append(
            OBBDetection(
                polygon=global_pts,
                confidence=round(float(synthetic_confidence), 4),
                class_index=5,
                source_id=source_id,
                consensus_promoted=True,
            )
        )
    return recovered


def detect_thermal_hotspot_proposals(
    image_rgb: np.ndarray,
    existing_detections: Sequence[OBBDetection],
    *,
    celsius_map: np.ndarray | None = None,
    min_delta_t_c: float = 4.5,
    x_off: int = 0,
    y_off: int = 0,
    valid_w: int | None = None,
    valid_h: int | None = None,
    source_id: str | None = None,
    target_class_index: int = 1,
    synthetic_confidence: float = 0.22,
    max_proposals: int = 24,
) -> list[OBBDetection]:
    """Table-masked temperature-contrast hotspot proposal scanner for YOLO + multi-view validation."""
    try:
        import cv2
    except Exception:
        return []
    if image_rgb is None or image_rgb.ndim < 2:
        return []
    H_full, W_full = int(image_rgb.shape[0]), int(image_rgb.shape[1])
    vw = min(W_full, int(valid_w)) if valid_w is not None else W_full
    vh = min(H_full, int(valid_h)) if valid_h is not None else H_full
    if vw < 64 or vh < 64:
        return []

    use_celsius = (
        isinstance(celsius_map, np.ndarray)
        and celsius_map.ndim == 2
        and celsius_map.shape[0] >= vh
        and celsius_map.shape[1] >= vw
    )
    if use_celsius:
        heat = np.nan_to_num(celsius_map[:vh, :vw].astype(np.float32), nan=-999.0)
        finite_m = heat > -100.0
        if int(np.count_nonzero(finite_m)) < 512:
            return []
        # Site-adaptive local peer background (Gaussian 31x31 works on CV_32F across any ambient temperature or camera AGC)
        fill_med = float(np.median(heat[finite_m]))
        heat_clean = np.where(finite_m, heat, fill_med).astype(np.float32)
        local_bg = cv2.GaussianBlur(heat_clean, (31, 31), 0)
        local_dt = heat_clean - local_bg
        mad_dt = float(np.median(np.abs(local_dt[finite_m] - float(np.median(local_dt[finite_m])))))
        dt_gate = max(float(min_delta_t_c), 4.5 * 1.4826 * mad_dt)
        hot_bool = finite_m & (local_dt >= dt_gate)
        hot_frac = float(np.count_nonzero(hot_bool)) / float(np.count_nonzero(finite_m))
        if hot_frac > 0.08 or hot_frac < 0.00001:
            return []
        mask = hot_bool.astype(np.uint8) * 255
        iqr = max(1.5, dt_gate / 2.2)
    else:
        crop = image_rgb[:vh, :vw]
        if crop.ndim == 3 and crop.shape[2] >= 3:
            heat = (
                0.299 * crop[:, :, 0].astype(np.float32)
                + 0.587 * crop[:, :, 1].astype(np.float32)
                + 0.114 * crop[:, :, 2].astype(np.float32)
            )
        else:
            heat = (crop[:, :, 0] if crop.ndim == 3 else crop).astype(np.float32)

        active = heat[heat > 16.0]
        if active.size < 512:
            return []
        p25, p50, p80 = (float(v) for v in np.percentile(active, (25.0, 50.0, 80.0)))
        iqr = max(6.0, p80 - p25)
        spot_thresh = max(p50 + 2.2 * iqr, p50 + 28.0)
        if spot_thresh >= 253.0:
            return []
        hot_frac = float(np.count_nonzero(active >= spot_thresh)) / float(active.size)
        if hot_frac > 0.12 or hot_frac < 0.00015:
            return []

        mask = (heat >= spot_thresh).astype(np.uint8) * 255
    contours_res = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    contours = contours_res[0] if len(contours_res) == 2 else contours_res[1]
    if not contours:
        return []

    existing_polys = [p for p in (_valid_polygon(d.polygon) for d in existing_detections) if p is not None]
    proposals: list[OBBDetection] = []
    if len(contours) > 96:
        contours = sorted(contours, key=cv2.contourArea, reverse=True)[:96]
    cap_limit = max(1, int(max_proposals))
    for cnt in contours:
        if len(proposals) >= cap_limit:
            break
        area_px = float(cv2.contourArea(cnt))
        min_blob_area = 3.0 if use_celsius else 16.0
        if area_px < min_blob_area or area_px > 2600.0:
            continue
        rect = cv2.minAreaRect(cnt)
        (cx, cy), (rw, rh), ang = rect
        rw_p = max(10.0, float(rw) + 4.0)
        rh_p = max(10.0, float(rh) + 4.0)
        if max(rw_p, rh_p) / max(1.0, min(rw_p, rh_p)) > 4.2:
            continue
        box_local = cv2.boxPoints(((cx, cy), (rw_p, rh_p), ang))
        if (
            np.any(box_local[:, 0] < 1.0) or np.any(box_local[:, 0] > (vw - 2.0))
            or np.any(box_local[:, 1] < 1.0) or np.any(box_local[:, 1] > (vh - 2.0))
        ):
            continue
        rx0 = max(0, int(np.floor(cx - 1.8 * rw_p)))
        ry0 = max(0, int(np.floor(cy - 1.8 * rh_p)))
        rx1 = min(vw, int(np.ceil(cx + 1.8 * rw_p)))
        ry1 = min(vh, int(np.ceil(cy + 1.8 * rh_p)))
        patch = heat[ry0:ry1, rx0:rx1]
        spot_m = np.zeros((vh, vw), dtype=np.uint8)
        cv2.fillConvexPoly(spot_m, np.round(box_local).astype(np.int32), 1)
        ring_floor = -100.0 if use_celsius else 18.0
        ring_vals = patch[(spot_m[ry0:ry1, rx0:rx1] == 0) & (patch > ring_floor)]
        spot_vals = heat[spot_m > 0]
        if ring_vals.size < 20 or spot_vals.size < (3 if use_celsius else 6):
            continue
        ring_med = float(np.median(ring_vals))
        ring_iqr = float(np.percentile(ring_vals, 75.0) - np.percentile(ring_vals, 25.0))
        if use_celsius:
            spot_peak = float(np.percentile(spot_vals, 95.0))
            if ring_iqr > 5.5 or (spot_peak - ring_med) < float(min_delta_t_c):
                continue
        else:
            spot_p90 = float(np.percentile(spot_vals, 90.0))
            if ring_iqr > 28.0 or (spot_p90 - ring_med) < max(22.0, 1.6 * iqr):
                continue

        global_pts = tuple((float(pt[0]) + float(x_off), float(pt[1]) + float(y_off)) for pt in box_local)
        c_poly = _valid_polygon(global_pts)
        if c_poly is None:
            continue
        if any((float(c_poly.intersection(ep).area) / max(1e-6, min(float(c_poly.area), float(ep.area)))) >= 0.25 for ep in existing_polys):
            continue
        existing_polys.append(c_poly)
        proposals.append(
            OBBDetection(
                polygon=global_pts,
                confidence=round(float(synthetic_confidence), 4),
                class_index=int(target_class_index),
                source_id=source_id,
                consensus_promoted=True,
            )
        )
    return proposals
