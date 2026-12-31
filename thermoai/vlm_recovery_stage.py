"""Budgeted independent micro/macro recovery for the live inference pipeline."""
from __future__ import annotations

import hashlib
import logging
import math
import time
from pathlib import Path
from typing import Any

RECOVERY_SOURCES = frozenset({"yoloe_pass2", "vlm_micro_scan", "vlm_macro_scan"})


def scan_independent_candidates(assets, *, store, job_id, module_type, conn_reg=None,
                                cancel_check=None, budget_seconds=24.0, vlm_caller=None):
    """Propose defects from image pixels, never from reference GeoJSON or training labels."""
    from . import ai_provider
    from .filesystem import is_regular_nonsymlink_file
    from .vlm_macro_scan import scan_job_for_macro_anomalies
    from .vlm_micro_scan import scan_job_for_micro_anomalies

    started = time.monotonic()
    summaries = []

    class Cancellation:
        def is_set(self):
            return bool(cancel_check and cancel_check())

    cancel = Cancellation()
    if not ai_provider.configured_vlm_only_providers() and vlm_caller is None:
        return [{"status": "skipped", "skip_reason": "vlm_provider_not_configured"}]

    def call(messages, **kwargs):
        # Short compact responses; scan and verification use the configured vision model.
        kwargs["max_tokens"] = min(600, int(kwargs.get("max_tokens", 600)))
        if vlm_caller is not None:
            return vlm_caller(messages, **kwargs)
        return ai_provider.chat(messages, target="vlm_strict", json_mode=True, **kwargs)

    for asset in assets:
        if not isinstance(asset, dict) or asset.get("coordinate_space") != "georeferenced":
            continue
        path = Path(str(asset.get("asset_path") or asset.get("path") or ""))
        if not is_regular_nonsymlink_file(path):
            continue
        target = dict(asset_id=str(asset.get("asset_id") or path.name),
                      asset_path=str(path), width=int(asset.get("width") or 0),
                      height=int(asset.get("height") or 0), module_type=module_type or "other",
                      coordinate_space="georeferenced")
        for name, scanner in (("micro", scan_job_for_micro_anomalies), ("macro", scan_job_for_macro_anomalies)):
            remaining = budget_seconds - (time.monotonic() - started)
            if cancel.is_set() or remaining <= 0:
                summaries.append({"scanner": name, "status": "skipped", "skip_reason": "budget_or_cancel"})
                continue
            if conn_reg is not None and not conn_reg.is_enabled("vlm_" + name + "_scanner"):
                summaries.append({"scanner": name, "status": "skipped", "skip_reason": "connector_disabled"})
                continue
            try:
                rows = asset.setdefault("detections", [])
                # Existing layout/defect geometry is used solely for overlap suppression.
                scan = scanner(store=store, vlm_review_ledger=None, conversation_id="auto-" + job_id[:16],
                               job_id=job_id, mode="fast", budget_seconds=min(12.0, remaining),
                               top_k_windows=2, grid_rows=2, grid_cols=2,
                               min_confidence=0.70, max_proposals=6,
                               instruction="Return at most six clear defects. Do not guess.",
                               _target=target, _existing_detections=rows,
                               vlm_caller=call, cancel_event=cancel)
                proposed = scan.get("proposals") or []
                for ordinal, candidate in enumerate(proposed):
                    # Include the asset and scanner in every job-scoped persistence ID.
                    identity = f"{job_id}:{target['asset_id']}:{name}:{ordinal}"
                    candidate["id"] = "det-vlm-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()
                    candidate["detection_source"] = "vlm_" + name + "_scan"
                    candidate["review_status"] = "needs_review"
                    candidate["vlm_reviewed"] = False
                    rows.append(candidate)
                summaries.append({"scanner": name, "asset_id": target["asset_id"],
                                  **{key: scan.get(key) for key in ("status", "coverage_pct", "windows_scanned", "windows_eligible", "elapsed_ms", "model", "proposal_count")}})
            except Exception as exc:
                logging.getLogger(__name__).warning("Independent VLM %s scan failed for %s: %s", name, job_id, exc)
                summaries.append({"scanner": name, "status": "failed", "skip_reason": type(exc).__name__})
    return summaries


def retain_verified_recoveries(assets: list[dict[str, Any]], *, min_confidence=0.80):
    """Do not promote unverified secondary predictions into the final detection set."""
    counts = {"candidates": 0, "accepted": 0, "withheld": 0, "by_source": {}}
    for asset in assets:
        if not isinstance(asset, dict) or not isinstance(asset.get("detections"), list):
            continue
        kept = []
        for det in asset["detections"]:
            source = str(det.get("detection_source") or "")
            if source not in RECOVERY_SOURCES:
                kept.append(det)
                continue
            counts["candidates"] += 1
            per_source = counts["by_source"].setdefault(source, {"candidates": 0, "accepted": 0, "withheld": 0})
            per_source["candidates"] += 1
            try:
                conf = float(det.get("vlm_confidence") or 0)
            except (ValueError, TypeError):
                conf = 0.0
            confirmed = (det.get("vlm_reviewed") is True and bool(det.get("vlm_model"))
                         and not det.get("excluded") and det.get("vlm_action") in {"confirmed", "reclassified"}
                         and math.isfinite(conf) and conf >= min_confidence)
            outcome = "accepted" if confirmed else "withheld"
            counts[outcome] += 1
            per_source[outcome] += 1
            if confirmed:
                kept.append(det)
        asset["detections"] = kept
        asset["detection_count"] = len(kept)
    return counts
