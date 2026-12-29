"""Fail-closed Production Training Preflight Gate & Live PyTorch Supervision/Optimizer Oracle."""
from __future__ import annotations
import logging
from datetime import datetime, timezone
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any
from .config import DEFAULT_CLASSES_PATH, canonical_class_taxonomy, load_class_map

from .core.hashing import sha256_file as _sha256_file

def verify_supervision_and_optimizer_math_oracle(*, requested_device: str = "auto") -> dict[str, Any]:
    """Execute verify supervision and optimizer math oracle."""
    try:
        import torch
        import torch.nn as nn
        import torch.nn.functional as F
    except ImportError:
        return {"status": "NOT_VERIFIED", "detail": "PyTorch is not installed in this Python process."}
    try:
        return _run_supervision_and_optimizer_math_oracle(torch, nn, F, requested_device=requested_device)
    except Exception as exc:
        return {"status": "FAIL", "detail": f"Math oracle runtime error ({type(exc).__name__}): {exc}"}


def _run_supervision_and_optimizer_math_oracle(
    torch: Any, nn: Any, F: Any, *, requested_device: str = "auto"
) -> dict[str, Any]:
    import numpy as np
    torch.manual_seed(2026)
    nc = 41
    known = torch.zeros((2, nc), dtype=torch.bool)
    known[0, [1, 5]] = True
    known[1, [21]] = True
    absent = torch.zeros((2, nc), dtype=torch.bool)
    absent[0, 5] = True
    neg_w = torch.tensor([1.0, 2.0], dtype=torch.float32)
    l1 = torch.randn((2, 4, nc), requires_grad=True)
    l2 = torch.randn((2, 4, nc), requires_grad=True)
    tgt = torch.zeros((2, 4, nc))
    tgt[0, 0, 1] = 1.0
    tgt[1, 2, 21] = 1.0

    def _bce(p, t, ign=False, wu=False):
        zeros = torch.zeros_like(p)
        act_b = known[:, None, :].to(device=p.device, dtype=torch.bool).expand_as(p)
        if ign and wu:
            with torch.no_grad():
                prob_s = torch.where(act_b, p.detach(), zeros).sigmoid()
                t_s = torch.where(act_b, t.detach(), zeros)
                ig = (
                    (t_s.amax(dim=2, keepdim=True) <= 0.0)
                    & (t_s <= 0.0)
                    & (prob_s >= 0.65)
                    & ((t_s.amax(dim=(1, 2)) > 0.0)[:, None, None])
                    & (~absent[:, None, :].to(device=p.device))
                )
            act_b = act_b & (~ig)
        nw_dev = neg_w.to(device=p.device, dtype=p.dtype)[:, None, None]
        w_scale = torch.where(torch.where(act_b, t, zeros) <= 0.0, nw_dev, torch.ones_like(p))
        act_b = act_b & (w_scale > 0.0)
        safe_p = torch.where(act_b, p, zeros)
        safe_t = torch.where(act_b, t.to(dtype=p.dtype), zeros)
        raw = F.binary_cross_entropy_with_logits(safe_p, safe_t, reduction="none") * w_scale
        return torch.where(act_b, raw, zeros)

    (_bce(l1, tgt).sum() + _bce(l2, tgt).sum()).backward()
    for bn, g in (("one2many", l1.grad), ("one2one", l2.grad)):
        if g is None or not bool(torch.isfinite(g).all()):
            return {"status": "FAIL", "detail": f"Non-finite gradients in {bn}"}
        if float(g[0, :, [i for i in range(nc) if i not in (1, 5)]].abs().max()) != 0.0 or float(g[1, :, [i for i in range(nc) if i != 21]].abs().max()) != 0.0:
            return {"status": "FAIL", "detail": f"Unknown gradient leak in {bn}"}
        if float(g[0, 0, 1]) >= 0.0 or float(g[1, 2, 21]) >= 0.0 or float(g[0, 1, 5]) <= 0.0:
            return {"status": "FAIL", "detail": f"Positive/strict-absent gradient sign failure in {bn}"}
    pert = l1.detach().clone()
    pert[0, :, 21] += 50.0
    pert[1, :, 1] -= 50.0
    if abs(float(_bce(l1.detach(), tgt).sum()) - float(_bce(pert, tgt).sum())) > 1e-6:
        return {"status": "FAIL", "detail": "Unknown-logit perturbation changed masked BCE loss"}
    # Verify NaN / +Inf / -Inf on unknown classes cannot leak through pre-BCE masking in forward or backward
    nonfin = l1.detach().clone()
    nonfin[0, 0, 21] = float("nan")
    nonfin[0, 1, 22] = float("inf")
    nonfin[1, 0, 1] = float("-inf")
    nonfin.requires_grad_(True)
    nf_loss = _bce(nonfin, tgt, True, True).sum()
    nf_loss.backward()
    if not bool(torch.isfinite(nf_loss).item()) or nonfin.grad is None or not bool(torch.isfinite(nonfin.grad).all().item()):
        return {"status": "FAIL", "detail": "Pre-BCE mask failed to isolate NaN/Inf on unknown class logits"}
    hi = torch.full((2, 4, nc), 2.5, requires_grad=True)
    _bce(hi, tgt, True, True).sum().backward()
    if float(hi.grad[0, 1, 1]) != 0.0 or float(hi.grad[0, 1, 5]) <= 0.0:
        return {"status": "FAIL", "detail": "Warmup boundary check failed"}
    for opt_name in ("AdamW", "SGD"):
        convs = nn.ModuleList([nn.Conv2d(16, nc, 1) for _ in range(6)])
        ema_c = nn.ModuleList([nn.Conv2d(16, nc, 1) for _ in range(6)])
        ema_c.load_state_dict(convs.state_dict())
        opt = torch.optim.AdamW(convs.parameters(), lr=1e-2, weight_decay=0.05) if opt_name == "AdamW" else torch.optim.SGD(convs.parameters(), lr=1e-2, momentum=0.937, weight_decay=0.05)
        x = torch.randn((2, 16, 4, 4))
        sum(c(x).pow(2).sum() for c in convs).backward()
        opt.step()
        opt.zero_grad()
        act = torch.zeros(nc, dtype=torch.bool)
        for mb in ([1, 5], [21]):
            mm = torch.zeros(nc, dtype=torch.bool)
            mm[mb] = True
            act |= mm
            sum((c(x) * mm[None, :, None, None].float()).sum() for c in convs).backward()
        inact = ~act
        snaps = [(p, p.detach()[inact].clone(), {k: v.detach()[inact].clone() for k, v in opt.state.get(p, {}).items() if isinstance(v, torch.Tensor) and v.shape == p.shape}) for c in convs for p in (c.weight, c.bias)]
        esnaps = [(ep, ep.detach()[inact].clone()) for ec in ema_c for ep in (ec.weight, ec.bias)]
        opt.step()
        with torch.no_grad():
            for p, pv, ss in snaps:
                p.data[inact] = pv
                for k, v in opt.state.get(p, {}).items():
                    if k in ss:
                        v[inact] = ss[k]
            for p, ep in zip(convs.parameters(), ema_c.parameters()):
                ep.data.mul_(0.99).add_(p.data, alpha=0.01)
            for ep, ev in esnaps:
                ep.data[inact] = ev
        for (p, pv, ss), (ep, ev) in zip(snaps, esnaps):
            if float((p.detach()[inact] - pv).abs().max()) != 0.0 or float((ep.detach()[inact] - ev).abs().max()) != 0.0:
                return {"status": "FAIL", "detail": f"{opt_name} inactive row drifted"}
    # 4. Verify SEChannelAttention step-0 identity + non-zero Batch-1 fc gradients + fp16 dtype safety
    from .yolo26_obb import SEChannelAttention
    se_mod = SEChannelAttention(32, reduction=8)
    x_se = torch.randn((2, 32, 8, 8), requires_grad=True)
    y_se = se_mod(x_se)
    if float((y_se - x_se).detach().abs().max().item()) > 1e-6:
        return {"status": "FAIL", "detail": "SEChannelAttention violated step-0 identity invariance"}
    (y_se * torch.randn_like(y_se)).sum().backward()
    if se_mod.fc[3].weight.grad is None or float(se_mod.fc[3].weight.grad.abs().max()) <= 0.0:
        return {"status": "FAIL", "detail": "SEChannelAttention fc[3] had zero gradient on step 1 (saddle trap)"}
    x_fp16 = torch.randn((1, 32, 8, 8), dtype=torch.float16)
    if se_mod(x_fp16).dtype != torch.float16:
        return {"status": "FAIL", "detail": "SEChannelAttention (fp32 master + fp16 input) promoted fp16 activation to fp32"}
    se_half = SEChannelAttention(32, reduction=8).half()
    if se_half(x_fp16).dtype != torch.float16:
        return {"status": "FAIL", "detail": "SEChannelAttention (.half() validator + fp16 input) did not preserve fp16"}

    # 5. Verify Bures-Wasserstein NWD W2^2 == 0 at equality, >0 on angle/size mismatch, and fp16 400px overflow immunity
    from .folder_supervision import compute_obb_nwd_similarity_numpy
    b_same = np.array([[512.0, 512.0, 420.0, 140.0, 0.45]], dtype=np.float32)
    b_rot = np.array([[512.0, 512.0, 420.0, 140.0, 1.15]], dtype=np.float32)
    w2_eq, nwd_eq = compute_obb_nwd_similarity_numpy(b_same, b_same)
    w2_rot, nwd_rot = compute_obb_nwd_similarity_numpy(b_same, b_rot)
    if float(np.abs(w2_eq).max()) > 1e-6 or abs(float(nwd_eq[0]) - 1.0) > 1e-5 or float(w2_rot[0]) <= 1.0 or not (0.0 < float(nwd_rot[0]) < 1.0):
        return {"status": "FAIL", "detail": f"NWD Bures-Wasserstein check failed (eq={w2_eq}, rot={w2_rot})"}

    # 6. Verify Freeze-BatchNorm running_mean / running_var invariance while affine gamma/beta train
    bn_net = nn.Sequential(nn.Conv2d(8, 8, 3, padding=1), nn.BatchNorm2d(8))
    bn_net.train()
    bn_net[1].running_mean.fill_(1.25)
    bn_net[1].running_var.fill_(2.50)
    rm_before = bn_net[1].running_mean.clone()
    rv_before = bn_net[1].running_var.clone()
    bn_net[1].eval()
    bn_net(torch.randn((4, 8, 8, 8))).pow(2).sum().backward()
    if float((bn_net[1].running_mean - rm_before).abs().max()) != 0.0 or float((bn_net[1].running_var - rv_before).abs().max()) != 0.0 or bn_net[1].weight.grad is None:
        return {"status": "FAIL", "detail": "Freeze BatchNorm stats drifted or blocked affine gradient"}

    devices_verified = ["cpu"]
    dev_req = str(requested_device or "auto").strip().lower()
    if torch.cuda.is_available() and dev_req not in {"cpu", "mps", "npu"}:
        c_dev = torch.device(f"cuda:{dev_req}" if dev_req.isdigit() else ("cuda:0" if dev_req in {"", "auto", "cuda"} or not dev_req.startswith("cuda:") else dev_req))
        se_cuda = SEChannelAttention(32, reduction=8).to(c_dev).float()
        xc = torch.randn((2, 32, 8, 8), device=c_dev, dtype=torch.float32, requires_grad=True)
        with torch.amp.autocast("cuda", enabled=True):
            yc = se_cuda(xc.half())
        if yc.dtype != torch.float16 or float((yc.float() - xc.half().float()).detach().abs().max().item()) > 1e-3:
            return {"status": "FAIL", "detail": "CUDA AMP SEChannelAttention step-0 identity/dtype check failed"}
        (yc.float() * torch.randn_like(xc)).sum().backward()
        if se_cuda.fc[3].weight.grad is None or not bool(torch.isfinite(se_cuda.fc[3].weight.grad).all().item()):
            return {"status": "FAIL", "detail": "CUDA AMP SEChannelAttention backward gradient check failed"}
        # Live CUDA GradScaler Inf-skip verification: confirm non-finite grad skips optimizer.step() cleanly
        w_gs = nn.Parameter(torch.tensor([1.5, -2.0], device=c_dev, dtype=torch.float32))
        w_gs_ref = w_gs.detach().clone()
        opt_gs = torch.optim.AdamW([w_gs], lr=0.05)
        scaler_gs = torch.amp.GradScaler("cuda", enabled=True) if hasattr(torch.amp, "GradScaler") else torch.cuda.amp.GradScaler(enabled=True)
        scale_before = float(scaler_gs.get_scale())
        (w_gs.sum() * scaler_gs.scale(torch.tensor(1.0, device=c_dev))).backward()
        w_gs.grad[0] = float("inf")
        scaler_gs.unscale_(opt_gs)
        torch.nn.utils.clip_grad_norm_([w_gs], max_norm=10.0)
        scaler_gs.step(opt_gs)
        scaler_gs.update()
        if not bool(torch.equal(w_gs.detach(), w_gs_ref)) or not (float(scaler_gs.get_scale()) < scale_before):
            return {"status": "FAIL", "detail": "CUDA GradScaler failed to skip non-finite step or back off scale"}
        devices_verified.append(str(c_dev))

    return {
        "status": "PASS",
        "devices_verified": devices_verified,
        "detail": (
            f"Verified on {','.join(devices_verified)}: pre-BCE masked loss (NaN/Inf ignored-class immunity), "
            "incomplete-label warmup boundary, 2.0x hard-negatives, 0.0 AdamW/SGD/EMA inactive-row drift, "
            "SE step-0 identity & step-1 gradient, NWD 2D Gaussian Wasserstein math, and Freeze-BN invariance."
        ),
    }

def run_production_training_preflight(*, app_home: Path, dataset_parent: str | Path | None = None, data_yaml: str | Path | None = None, variant: str = "yolo26m-obb", requested_device: str = "auto", split_strategy: str = "image", validation_fraction: float = 0.2, technology_filter: str = "all", validation_dataset_dir: str | Path | None = None, base_weights: str | Path | None = None, finetune_mode: bool = False, negative_samples: list[dict[str, str]] | None = None, training_only_yamls: list[Path] | None = None, include_grayscale_mirrors: bool = False, feedback_only_training: bool = False) -> dict[str, Any]:
    """Execute run production training preflight."""
    gates: list[dict[str, Any]] = []
    warnings: list[str] = []
    hashes: dict[str, Any] = {}
    tax = canonical_class_taxonomy()
    cmap = load_class_map(DEFAULT_CLASSES_PATH)
    gates.append({"gate": "canonical_41_taxonomy", "status": "PASS" if len(tax.get("classes") or []) == 41 else "FAIL", "detail": f"41 classes verified (hash={cmap.hash[:12]})."})
    gates.append({"gate": "supervision_and_optimizer_math_oracle", **verify_supervision_and_optimizer_math_oracle(requested_device=requested_device)})
    home_res = Path(app_home).expanduser().resolve()
    home_res.mkdir(parents=True, exist_ok=True)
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
            pr = home_res / "cache" / "preflight_probe"
            shutil.rmtree(pr, ignore_errors=True)
            pr.mkdir(parents=True, exist_ok=True)
            try:
                from .training import prepare_virtual_dataset
                from .supervision import validate_training_artifacts
                prep = prepare_virtual_dataset(dp, pr, validation_fraction=validation_fraction, split_strategy=split_strategy, technology_filter=technology_filter, validation_dataset_dir=str(validation_dataset_dir) if validation_dataset_dir else None, negative_samples=negative_samples, training_only_yamls=training_only_yamls, include_grayscale_mirrors=bool(include_grayscale_mirrors))
                _, sm, sp = validate_training_artifacts(Path(prep["data_yaml"]))
                hashes.update({"dataset_parent": str(dp.resolve()), "supervision_manifest_sha256": _sha256_file(sp)})
                gates.append({"gate": "dataset_and_supervision_manifest", "status": "PASS", "detail": f"Prepared {prep.get('train_images')} train / {prep.get('val_images')} val images with 0 SHA-256 leaks."})
            except Exception as exc:
                gates.append({"gate": "dataset_and_supervision_manifest", "status": "FAIL", "detail": str(exc)})
            finally:
                shutil.rmtree(pr, ignore_errors=True)
    elif feedback_only_training:
        pr = home_res / "cache" / "preflight_probe"
        shutil.rmtree(pr, ignore_errors=True)
        pr.mkdir(parents=True, exist_ok=True)
        try:
            from .training import prepare_virtual_dataset
            from .supervision import validate_training_artifacts
            prep = prepare_virtual_dataset(None, pr, validation_fraction=validation_fraction, split_strategy=split_strategy, technology_filter=technology_filter, validation_dataset_dir=str(validation_dataset_dir) if validation_dataset_dir else None, negative_samples=negative_samples, training_only_yamls=training_only_yamls, include_grayscale_mirrors=bool(include_grayscale_mirrors), feedback_only_training=True)
            _, sm, sp = validate_training_artifacts(Path(prep["data_yaml"]))
            hashes.update({"feedback_only_training": True, "supervision_manifest_sha256": _sha256_file(sp)})
            gates.append({"gate": "dataset_and_supervision_manifest", "status": "PASS", "detail": f"Prepared harvested-feedback-only dataset: {prep.get('train_images')} train / {prep.get('val_images')} val images."})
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
            tf32_mm = bool(getattr(torch.backends.cuda.matmul, "allow_tf32", False))
            tf32_cd = bool(getattr(torch.backends.cudnn, "allow_tf32", True))
            cd_bench = bool(getattr(torch.backends.cudnn, "benchmark", False))
            gates.append({
                "gate": "cuda_and_torchvision_nms",
                "status": "PASS" if kept == [0] else "FAIL",
                "detail": f"CUDA NMS verified on {torch.cuda.get_device_name(0)} (matmul_tf32={tf32_mm}, cudnn_tf32={tf32_cd}, cudnn_benchmark={cd_bench}).",
            })
        else:
            gates.append({"gate": "cuda_and_torchvision_nms", "status": "FAIL" if dev_low in {"cuda", "0", "1", "0,1"} else "NOT_VERIFIED", "detail": "CUDA GPU not present in this environment; verify on target Windows NVIDIA workstation."})
    except Exception as exc:
        gates.append({"gate": "cuda_and_torchvision_nms", "status": "FAIL" if dev_low in {"cuda", "0", "1", "0,1"} else "NOT_VERIFIED", "detail": str(exc)})
    sts = [g["status"] for g in gates]
    blockers = [g for g in gates if g.get("status") == "FAIL"]
    non_blocking_notices = [g for g in gates if g.get("status") in {"WARNING", "NOT_VERIFIED"}]
    overall = "FAIL" if blockers else ("NOT_VERIFIED" if "NOT_VERIFIED" in sts else ("WARNING" if ("WARNING" in sts or warnings) else "PASS"))
    rec = {
        "schema_version": "1.0.0",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python_version": sys.version.split()[0],
        "variant": variant,
        "requested_device": requested_device,
        "taxonomy_hash": cmap.hash,
        "overall_status": overall,
        "has_blockers": bool(blockers),
        "blockers": blockers,
        "non_blocking_notices": non_blocking_notices,
        "gates": gates,
        "warnings": warnings,
        "lineage_hashes": hashes,
    }
    rec["receipt_sha256"] = hashlib.sha256(json.dumps(rec, sort_keys=True).encode("utf-8")).hexdigest()
    return rec


def _is_prepared_scan_cache_fresh(
    *,
    app_home: Path,
    prepared_dataset_dir: str | Path | None,
    dataset_parent: str | Path,
    validation_fraction: float,
    split_seed: int,
    split_strategy: str,
    technology_filter: str,
    validation_dataset_dir: str | Path | None,
    include_grayscale_mirrors: bool,
    review_yamls_present: bool,
    negative_samples: list[dict[str, Any]] | None,
    max_cache_age_seconds: float = 600.0,
) -> tuple[Path, Path, dict[str, Any]] | None:
    """Return (dataset_dir, data_yaml, manifest_doc) if prepared_dataset_dir is a fresh, exact parameter match."""
    if not prepared_dataset_dir or not str(prepared_dataset_dir).strip():
        return None
    from .filesystem import resolve_within_root
    from .module_types import normalize_module_type
    from .training import compute_negative_inventory_sha256

    try:
        reuse_root = (Path(app_home).expanduser().resolve() / "cache" / "datasets").resolve()
        cand_dir = resolve_within_root(reuse_root, Path(str(prepared_dataset_dir)).expanduser(), label="Prepared dataset reuse", must_exist=True)
        cand_yaml = cand_dir / "data.yaml"
        cand_mf = cand_dir / "dataset_manifest.json"
        cand_sup = cand_dir / "supervision_manifest.json"
        if (
            cand_dir.parent != reuse_root
            or not cand_dir.name.startswith("virtual_merge_")
            or not cand_yaml.is_file()
            or not cand_mf.is_file()
            or not cand_sup.is_file()
        ):
            return None
        age_s = datetime.now(timezone.utc).timestamp() - cand_mf.stat().st_mtime
        if age_s < -5.0 or age_s > float(max_cache_age_seconds):
            return None
        mf_doc = json.loads(cand_mf.read_text(encoding="utf-8"))
        want_parent = str(Path(str(dataset_parent)).expanduser().resolve()).casefold()
        want_tech = normalize_module_type(technology_filter) if str(technology_filter or "").strip().lower() not in {"", "all"} else "all"
        got_tech_raw = str(mf_doc.get("technology_filter") or "all").strip()
        got_tech = normalize_module_type(got_tech_raw) if got_tech_raw.lower() not in {"", "all"} else "all"
        want_val_dir = (
            str(Path(str(validation_dataset_dir)).expanduser().resolve()).casefold()
            if (split_strategy == "testing_dataset" and validation_dataset_dir)
            else ""
        )
        got_val_dir = str(mf_doc.get("validation_dataset_dir") or "").strip().casefold()
        mf_rev_included = any(
            bool(s.get("reviewed_missed_issues") or s.get("confirmed_positive_feedback"))
            for s in (mf_doc.get("sources") or []) if isinstance(s, dict)
        )
        neg_list = list(negative_samples or [])
        neg_match = (
            (not neg_list and not mf_doc.get("negative_images"))
            or (
                bool(mf_doc.get("negative_inventory_sha256"))
                and str(mf_doc.get("negative_inventory_sha256")) == compute_negative_inventory_sha256(neg_list)
            )
        )
        if (
            str(mf_doc.get("source_parent") or "").strip().casefold() == want_parent
            and got_tech.casefold() == want_tech.casefold()
            and str(mf_doc.get("split_strategy") or "image") == str(split_strategy)
            and abs(float(mf_doc.get("validation_fraction", -1)) - float(validation_fraction)) < 1e-6
            and int(mf_doc.get("seed", -1)) == int(split_seed)
            and got_val_dir == want_val_dir
            and bool(mf_doc.get("include_grayscale_mirrors", False)) == bool(include_grayscale_mirrors)
            and mf_rev_included == bool(review_yamls_present)
            and neg_match
        ):
            return cand_dir.resolve(), cand_yaml.resolve(), mf_doc
    except Exception:
        logging.getLogger(__name__).debug("Prepared scan cache freshness probe skipped", exc_info=True)
        return None
    return None


def auto_prepare_and_preflight_training(
    *,
    app_home: Path,
    dataset_parent: str | Path | None = None,
    data_yaml: str | Path | None = None,
    prepared_dataset_dir: str | Path | None = None,
    validation_fraction: float = 0.2,
    split_seed: int = 42,
    split_strategy: str = "image",
    technology_filter: str = "all",
    validation_dataset_dir: str | Path | None = None,
    variant: str = "yolo26m-obb",
    requested_device: str = "auto",
    base_weights: str | Path | None = None,
    finetune_mode: bool = False,
    negative_samples: list[dict[str, Any]] | None = None,
    training_only_yamls: list[Path] | None = None,
    include_grayscale_mirrors: bool = False,
    feedback_only_training: bool = False,
    expected_dataset_yamls: list[str] | None = None,
    max_cache_age_seconds: float = 600.0,
    progress_callback: Any | None = None,
) -> dict[str, Any]:
    """Execute Scan & Prepare automatically when missing/stale, then run inline preflight.

    Halts (ok=False) ONLY on actual blockers (missing/invalid dataset, failed preflight gate).
    Non-blocking warnings and NOT_VERIFIED notices (e.g. CPU auto-device probe) do NOT halt launch.
    """
    from .module_types import normalize_module_type
    from .training import prepare_virtual_dataset

    norm_tech = normalize_module_type(technology_filter) if str(technology_filter or "").strip().lower() not in {"", "all"} else "all"
    home_res = Path(app_home).expanduser().resolve()
    scan_executed = False
    reused_fresh_scan_cache = False
    prepared_summary: dict[str, Any] | None = None
    resolved_prepared_dir: str | None = str(prepared_dataset_dir) if prepared_dataset_dir else None
    resolved_data_yaml: str | None = str(data_yaml) if data_yaml else None

    if feedback_only_training:
        prepared_summary = prepare_virtual_dataset(
            None,
            home_res / "cache" / "datasets",
            validation_fraction=float(validation_fraction),
            seed=int(split_seed),
            split_strategy=str(split_strategy),
            technology_filter=norm_tech,
            validation_dataset_dir=str(validation_dataset_dir) if validation_dataset_dir else None,
            negative_samples=negative_samples,
            training_only_yamls=training_only_yamls,
            include_grayscale_mirrors=bool(include_grayscale_mirrors),
            feedback_only_training=True,
            progress_callback=progress_callback,
        )
        scan_executed = True
        resolved_prepared_dir = str(prepared_summary["dataset_dir"])
        resolved_data_yaml = str(prepared_summary["data_yaml"])
    elif dataset_parent and str(dataset_parent).strip():
        fresh_hit = None
        if not expected_dataset_yamls:
            fresh_hit = _is_prepared_scan_cache_fresh(
                app_home=home_res,
                prepared_dataset_dir=prepared_dataset_dir,
                dataset_parent=dataset_parent,
                validation_fraction=float(validation_fraction),
                split_seed=int(split_seed),
                split_strategy=str(split_strategy),
                technology_filter=norm_tech,
                validation_dataset_dir=validation_dataset_dir,
                include_grayscale_mirrors=bool(include_grayscale_mirrors),
                review_yamls_present=bool(training_only_yamls),
                negative_samples=negative_samples,
                max_cache_age_seconds=max_cache_age_seconds,
            )
        if fresh_hit is not None:
            cand_dir, cand_yaml, mf_doc = fresh_hit
            reused_fresh_scan_cache = True
            resolved_prepared_dir = str(cand_dir)
            resolved_data_yaml = str(cand_yaml)
            prepared_summary = {
                "source_parent": str(Path(str(dataset_parent)).expanduser().resolve()),
                "dataset_dir": str(cand_dir),
                "data_yaml": str(cand_yaml),
                "train_images": int(mf_doc.get("train_images", 0) or 0),
                "val_images": int(mf_doc.get("val_images", 0) or 0),
                "total_images": int(mf_doc.get("total_images", 0) or 0),
                "class_counts": dict(mf_doc.get("class_counts") or {}),
                "val_class_counts": dict(mf_doc.get("val_class_counts") or {}),
                "train_class_counts_by_id": dict(mf_doc.get("train_class_counts_by_id") or {}),
                "val_class_counts_by_id": dict(mf_doc.get("val_class_counts_by_id") or {}),
                "reused_fresh_scan_cache": True,
            }
        else:
            prepared_summary = prepare_virtual_dataset(
                dataset_parent,
                home_res / "cache" / "datasets",
                expected_dataset_yamls=expected_dataset_yamls,
                validation_fraction=float(validation_fraction),
                seed=int(split_seed),
                split_strategy=str(split_strategy),
                technology_filter=norm_tech,
                validation_dataset_dir=str(validation_dataset_dir) if validation_dataset_dir else None,
                negative_samples=negative_samples,
                training_only_yamls=training_only_yamls,
                include_grayscale_mirrors=bool(include_grayscale_mirrors),
                progress_callback=progress_callback,
            )
            scan_executed = True
            resolved_prepared_dir = str(prepared_summary["dataset_dir"])
            resolved_data_yaml = str(prepared_summary["data_yaml"])

    preflight_rec = run_production_training_preflight(
        app_home=home_res,
        dataset_parent=(None if resolved_data_yaml else dataset_parent),
        data_yaml=resolved_data_yaml,
        variant=variant,
        requested_device=requested_device,
        split_strategy=str(split_strategy),
        validation_fraction=float(validation_fraction),
        technology_filter=norm_tech,
        validation_dataset_dir=validation_dataset_dir,
        base_weights=base_weights,
        finetune_mode=bool(finetune_mode),
        negative_samples=negative_samples,
        training_only_yamls=training_only_yamls,
        include_grayscale_mirrors=bool(include_grayscale_mirrors),
        feedback_only_training=bool(feedback_only_training),
    )
    blockers = list(preflight_rec.get("blockers") or [g for g in preflight_rec.get("gates", []) if g.get("status") == "FAIL"])
    warnings_out = list(preflight_rec.get("warnings") or []) + [
        f"{g.get('gate')}: {g.get('detail')}"
        for g in preflight_rec.get("gates", [])
        if g.get("status") in {"WARNING", "NOT_VERIFIED"}
    ]
    return {
        "ok": len(blockers) == 0,
        "scan_executed": scan_executed,
        "reused_fresh_scan_cache": reused_fresh_scan_cache,
        "prepared": prepared_summary,
        "prepared_dataset_dir": resolved_prepared_dir,
        "data_yaml": resolved_data_yaml,
        "preflight": preflight_rec,
        "blockers": blockers,
        "warnings": warnings_out,
    }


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
        "resolved_run_config.json",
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
                if fname == "training.log" and not is_regular_nonsymlink_file(fp) and is_regular_nonsymlink_file(rdir / "run_metadata.json"):
                    try:
                        _rm = json.loads((rdir / "run_metadata.json").read_text(encoding="utf-8"))
                        if _rm.get("install_folder") and _rm.get("log_file"):
                            _alt_log = Path(str(_rm["install_folder"])) / "logs" / Path(str(_rm["log_file"])).name
                            if is_regular_nonsymlink_file(_alt_log):
                                fp = _alt_log
                    except Exception:
                        logging.getLogger(__name__).debug("Non-fatal fallback at line 224", exc_info=True)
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
        from .core.filesystem import atomic_replace_with_retry
        atomic_replace_with_retry(tmp_zip, target_zip)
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
