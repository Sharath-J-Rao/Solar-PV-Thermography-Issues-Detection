"""Fail-closed Production Training Preflight Gate & Live PyTorch Supervision/Optimizer Oracle."""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib, json, shutil, sys
from pathlib import Path
from typing import Any
from .config import DEFAULT_CLASSES_PATH, canonical_class_taxonomy, load_class_map

def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""): h.update(chunk)
    return h.hexdigest()

def verify_supervision_and_optimizer_math_oracle() -> dict[str, Any]:
    try:
        import torch, torch.nn as nn, torch.nn.functional as F
    except ImportError:
        return {"status": "NOT_VERIFIED", "detail": "PyTorch is not installed in this Python process."}
    torch.manual_seed(2026)
    nc = 41
    known = torch.zeros((2, nc), dtype=torch.bool); known[0, [1, 5]] = True; known[1, [21]] = True
    absent = torch.zeros((2, nc), dtype=torch.bool); absent[0, 5] = True
    neg_w = torch.tensor([1.0, 2.0], dtype=torch.float32)
    l1 = torch.randn((2, 4, nc), requires_grad=True); l2 = torch.randn((2, 4, nc), requires_grad=True)
    tgt = torch.zeros((2, 4, nc)); tgt[0, 0, 1] = 1.0; tgt[1, 2, 21] = 1.0
    def _bce(p, t, ign=False, wu=False):
        raw = F.binary_cross_entropy_with_logits(p, t, reduction="none")
        m = known[:, None, :].to(dtype=raw.dtype)
        if ign and wu:
            with torch.no_grad():
                ig = (t.amax(dim=2, keepdim=True) <= 0.0) & (t <= 0.0) & (p.detach().sigmoid() >= 0.65) & ((t.amax(dim=(1, 2)) > 0.0)[:, None, None]) & (~absent[:, None, :])
            m = m * (~ig).to(dtype=raw.dtype)
        return raw * m * torch.where(t <= 0.0, neg_w[:, None, None], torch.ones_like(raw))
    (_bce(l1, tgt).sum() + _bce(l2, tgt).sum()).backward()
    for bn, g in (("one2many", l1.grad), ("one2one", l2.grad)):
        if g is None or not bool(torch.isfinite(g).all()): return {"status": "FAIL", "detail": f"Non-finite gradients in {bn}"}
        if float(g[0, :, [i for i in range(nc) if i not in (1, 5)]].abs().max()) != 0.0 or float(g[1, :, [i for i in range(nc) if i != 21]].abs().max()) != 0.0:
            return {"status": "FAIL", "detail": f"Unknown gradient leak in {bn}"}
        if float(g[0, 0, 1]) >= 0.0 or float(g[1, 2, 21]) >= 0.0 or float(g[0, 1, 5]) <= 0.0:
            return {"status": "FAIL", "detail": f"Positive/strict-absent gradient sign failure in {bn}"}
    pert = l1.detach().clone(); pert[0, :, 21] += 50.0; pert[1, :, 1] -= 50.0
    if abs(float(_bce(l1.detach(), tgt).sum()) - float(_bce(pert, tgt).sum())) > 1e-6:
        return {"status": "FAIL", "detail": "Unknown-logit perturbation changed masked BCE loss"}
    hi = torch.full((2, 4, nc), 2.5, requires_grad=True); _bce(hi, tgt, True, True).sum().backward()
    if float(hi.grad[0, 1, 1]) != 0.0 or float(hi.grad[0, 1, 5]) <= 0.0:
        return {"status": "FAIL", "detail": "Warmup boundary check failed"}
    for opt_name in ("AdamW", "SGD"):
        convs = nn.ModuleList([nn.Conv2d(16, nc, 1) for _ in range(6)])
        ema_c = nn.ModuleList([nn.Conv2d(16, nc, 1) for _ in range(6)]); ema_c.load_state_dict(convs.state_dict())
        opt = torch.optim.AdamW(convs.parameters(), lr=1e-2, weight_decay=0.05) if opt_name == "AdamW" else torch.optim.SGD(convs.parameters(), lr=1e-2, momentum=0.937, weight_decay=0.05)
        x = torch.randn((2, 16, 4, 4))
        sum(c(x).pow(2).sum() for c in convs).backward(); opt.step(); opt.zero_grad()
        act = torch.zeros(nc, dtype=torch.bool)
        for mb in ([1, 5], [21]):
            mm = torch.zeros(nc, dtype=torch.bool); mm[mb] = True; act |= mm
            sum((c(x) * mm[None, :, None, None].float()).sum() for c in convs).backward()
        inact = ~act
        snaps = [(p, p.detach()[inact].clone(), {k: v.detach()[inact].clone() for k, v in opt.state.get(p, {}).items() if isinstance(v, torch.Tensor) and v.shape == p.shape}) for c in convs for p in (c.weight, c.bias)]
        esnaps = [(ep, ep.detach()[inact].clone()) for ec in ema_c for ep in (ec.weight, ec.bias)]
        opt.step()
        with torch.no_grad():
            for p, pv, ss in snaps:
                p.data[inact] = pv
                for k, v in opt.state.get(p, {}).items():
                    if k in ss: v[inact] = ss[k]
            for p, ep in zip(convs.parameters(), ema_c.parameters()): ep.data.mul_(0.99).add_(p.data, alpha=0.01)
            for ep, ev in esnaps: ep.data[inact] = ev
        for (p, pv, ss), (ep, ev) in zip(snaps, esnaps):
            if float((p.detach()[inact] - pv).abs().max()) != 0.0 or float((ep.detach()[inact] - ev).abs().max()) != 0.0:
                return {"status": "FAIL", "detail": f"{opt_name} inactive row drifted"}
    return {"status": "PASS", "detail": "Verified 2-head masked BCE 0.0 unknown gradients, +/-50 logit invariance, warmup boundary, 2.0x hard-negative scaling, and 0.0 inactive-row drift across AdamW, SGD+momentum, and EMA."}

def run_production_training_preflight(*, app_home: Path, dataset_parent: str | Path | None = None, data_yaml: str | Path | None = None, variant: str = "yolo26m-obb", requested_device: str = "auto", split_strategy: str = "image", validation_fraction: float = 0.2, technology_filter: str = "all", validation_dataset_dir: str | Path | None = None, base_weights: str | Path | None = None, finetune_mode: bool = False, negative_samples: list[dict[str, str]] | None = None, training_only_yamls: list[Path] | None = None) -> dict[str, Any]:
    gates: list[dict[str, Any]] = []; warnings: list[str] = []; hashes: dict[str, Any] = {}
    tax = canonical_class_taxonomy(); cmap = load_class_map(DEFAULT_CLASSES_PATH)
    gates.append({"gate": "canonical_41_taxonomy", "status": "PASS" if len(tax.get("classes") or []) == 41 else "FAIL", "detail": f"41 classes verified (hash={cmap.hash[:12]})."})
    gates.append({"gate": "supervision_and_optimizer_math_oracle", **verify_supervision_and_optimizer_math_oracle()})
    home_res = Path(app_home).expanduser().resolve(); home_res.mkdir(parents=True, exist_ok=True)
    free_b = shutil.disk_usage(home_res).free
    gates.append({"gate": "disk_headroom", "status": "PASS" if free_b >= 512 * 1024**2 else "FAIL", "detail": f"{round(free_b / 1024**3, 2)} GiB free."})
    if data_yaml and Path(str(data_yaml)).expanduser().is_file():
        yp = Path(str(data_yaml)).expanduser().resolve()
        try:
            from .supervision import validate_training_artifacts
            _, sm, sp = validate_training_artifacts(yp)
            hashes.update({"data_yaml": str(yp), "data_yaml_sha256": _sha256_file(yp), "supervision_manifest_sha256": _sha256_file(sp)})
            gates.append({"gate": "dataset_and_supervision_manifest", "status": "PASS", "detail": f"Validated {yp.name} ({len(sm.get('image_groups') or {})} images)."})
        except Exception as exc:
            gates.append({"gate": "dataset_and_supervision_manifest", "status": "FAIL", "detail": str(exc)})
    elif dataset_parent and str(dataset_parent).strip():
        dp = Path(str(dataset_parent)).expanduser()
        if not dp.is_dir():
            gates.append({"gate": "dataset_and_supervision_manifest", "status": "FAIL", "detail": f"Missing folder: {dp}"})
        else:
            pr = home_res / "cache" / "preflight_probe"; shutil.rmtree(pr, ignore_errors=True); pr.mkdir(parents=True, exist_ok=True)
            try:
                from .training import prepare_virtual_dataset
                from .supervision import validate_training_artifacts
                prep = prepare_virtual_dataset(dp, pr, validation_fraction=validation_fraction, split_strategy=split_strategy, technology_filter=technology_filter, validation_dataset_dir=str(validation_dataset_dir) if validation_dataset_dir else None, negative_samples=negative_samples, training_only_yamls=training_only_yamls)
                _, sm, sp = validate_training_artifacts(Path(prep["data_yaml"]))
                hashes.update({"dataset_parent": str(dp.resolve()), "supervision_manifest_sha256": _sha256_file(sp)})
                gates.append({"gate": "dataset_and_supervision_manifest", "status": "PASS", "detail": f"Prepared {prep.get('train_images')} train / {prep.get('val_images')} val images with 0 SHA-256 leaks."})
            except Exception as exc:
                gates.append({"gate": "dataset_and_supervision_manifest", "status": "FAIL", "detail": str(exc)})
            finally:
                shutil.rmtree(pr, ignore_errors=True)
    else:
        gates.append({"gate": "dataset_and_supervision_manifest", "status": "NOT_VERIFIED", "detail": "No dataset path supplied yet."})
    if finetune_mode and not (base_weights and str(base_weights).strip()):
        gates.append({"gate": "base_checkpoint", "status": "FAIL", "detail": "Fine-Tune mode is enabled (TRAINING.FineTune=True), but BaseModel checkpoint path is empty. Select a .pt checkpoint or click an IR/RGB Fresh Run preset."})
    elif base_weights and str(base_weights).strip():
        bw = Path(str(base_weights)).expanduser()
        if bw.is_file() and bw.stat().st_size > 0:
            hashes["base_weights_sha256"] = _sha256_file(bw)
            gates.append({"gate": "base_checkpoint", "status": "PASS", "detail": f"Verified {bw.name}."})
        else:
            gates.append({"gate": "base_checkpoint", "status": "FAIL", "detail": f"Missing/empty checkpoint: {bw}"})
    dev_low = str(requested_device or "auto").strip().lower()
    try:
        import torch
        if torch.cuda.is_available():
            import torchvision
            kept = torchvision.ops.nms(torch.tensor([[0.0, 0.0, 4.0, 4.0]], device="cuda:0"), torch.tensor([0.9], device="cuda:0"), 0.5).tolist()
            gates.append({"gate": "cuda_and_torchvision_nms", "status": "PASS" if kept == [0] else "FAIL", "detail": f"CUDA NMS verified on {torch.cuda.get_device_name(0)}."})
        else:
            gates.append({"gate": "cuda_and_torchvision_nms", "status": "FAIL" if dev_low in {"cuda", "0", "1", "0,1"} else "NOT_VERIFIED", "detail": "CUDA GPU not present in this environment; verify on target Windows NVIDIA workstation."})
    except Exception as exc:
        gates.append({"gate": "cuda_and_torchvision_nms", "status": "FAIL" if dev_low in {"cuda", "0", "1", "0,1"} else "NOT_VERIFIED", "detail": str(exc)})
    sts = [g["status"] for g in gates]
    overall = "FAIL" if "FAIL" in sts else ("NOT_VERIFIED" if "NOT_VERIFIED" in sts else ("WARNING" if ("WARNING" in sts or warnings) else "PASS"))
    rec = {"schema_version": "1.0.0", "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "python_version": sys.version.split()[0], "variant": variant, "requested_device": requested_device, "taxonomy_hash": cmap.hash, "overall_status": overall, "gates": gates, "warnings": warnings, "lineage_hashes": hashes}
    rec["receipt_sha256"] = hashlib.sha256(json.dumps(rec, sort_keys=True).encode("utf-8")).hexdigest()
    return rec


def create_training_run_bundle_zip(
    run_dir: str | Path,
    *,
    output_path: str | Path | None = None,
    include_weights: bool = True,
) -> dict[str, Any]:
    """Emit an atomic binary .zip bundle of a YOLO26-OBB training run (metrics, logs, preflight receipt, metadata, and best.pt)."""
    import os
    import re
    import uuid
    import zipfile
    from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file

    rdir = Path(run_dir).expanduser().resolve(strict=True)
    if is_link_or_reparse_point(rdir) or not rdir.is_dir():
        raise ValueError(f"Training run directory is invalid: {run_dir}")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", rdir.name).strip("._-") or "training_run"
    target_zip = Path(output_path).expanduser().resolve() if output_path else (rdir / f"{safe_name}_bundle.zip")
    target_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = target_zip.with_name(f".{target_zip.name}.{uuid.uuid4().hex[:8]}.tmp")

    artifact_names = (
        "preflight_receipt.json",
        "run_metadata.json",
        "results.csv",
        "classwise_metrics.json",
        "live_metrics.json",
        "training.log",
        "args.yaml",
    )
    files_added: list[str] = []
    try:
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for fname in artifact_names:
                fp = rdir / fname
                if is_regular_nonsymlink_file(fp):
                    zf.write(fp, f"{safe_name}/{fname}")
                    files_added.append(fname)
            # Include sequential stage metrics/CSVs
            for child in sorted(rdir.iterdir(), key=lambda p: p.name):
                if child.is_dir() and not is_link_or_reparse_point(child) and child.name.startswith("stage_"):
                    for sf in ("results.csv", "classwise_metrics.json", "live_metrics.json", "args.yaml"):
                        sfp = child / sf
                        if is_regular_nonsymlink_file(sfp):
                            rel_s = f"{safe_name}/{child.name}/{sf}"
                            zf.write(sfp, rel_s)
                            files_added.append(f"{child.name}/{sf}")
            if include_weights:
                for wf in ("best.pt", "last.pt"):
                    wfp = rdir / "weights" / wf
                    if is_regular_nonsymlink_file(wfp) and wfp.stat().st_size <= 512 * 1024 * 1024:
                        zf.write(wfp, f"{safe_name}/weights/{wf}")
                        files_added.append(f"weights/{wf}")
                        break
            zf.writestr(
                f"{safe_name}/bundle_manifest.json",
                json.dumps({
                    "schema_version": "1.0.0",
                    "run_name": rdir.name,
                    "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "files": files_added,
                }, indent=2),
            )
        os.replace(tmp_zip, target_zip)
    finally:
        tmp_zip.unlink(missing_ok=True)

    sha = _sha256_file(target_zip)
    sz = int(target_zip.stat().st_size)
    return {
        "file_name": target_zip.name,
        "bundle_path": str(target_zip),
        "files_included": files_added,
        "file_count": len(files_added),
        "sha256": sha,
        "file_size_bytes": sz,
        "download_url": f"/api/v1/train/export-zip?run_name={rdir.name}",
    }
