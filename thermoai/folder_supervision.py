"""Folder-level partial-label supervision for the selectable pinned YOLO26-OBB variants."""
from __future__ import annotations

import math
import logging

import copy
import os
import random
import threading
import weakref
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_TRAIN_MODEL_OPTIONS_LOCAL = threading.local()


@contextmanager
def active_training_model_options(
    *,
    se_attention: bool = False,
    nwd_loss: bool = False,
    hotspot_mining: bool = False,
    incomplete_label_ignore: bool = False,
    incomplete_label_warmup_epochs: int | None = None,
    freeze_bn_stats: bool = False,
    one_cycle_lr: bool = False,
    one_cycle_pct_start: float = 0.25,
):
    """Bind optional training-time model flags for FolderMaskOBBTrainer.get_model() (thread + DDP env safe)."""
    import json as _json
    prev = getattr(_TRAIN_MODEL_OPTIONS_LOCAL, "options", None)
    prev_env = os.environ.get("SOLARPV_ACTIVE_TRAIN_OPTIONS_JSON")
    pct_clean = max(0.05, min(0.50, float(one_cycle_pct_start if one_cycle_pct_start is not None else 0.25)))
    bound = {
        "se_attention": bool(se_attention),
        "nwd_loss": bool(nwd_loss),
        "hotspot_mining": bool(hotspot_mining),
        "incomplete_label_ignore": bool(incomplete_label_ignore),
        "incomplete_label_warmup_epochs": (None if incomplete_label_warmup_epochs is None else max(0, int(incomplete_label_warmup_epochs))),
        "freeze_bn_stats": bool(freeze_bn_stats),
        "one_cycle_lr": bool(one_cycle_lr),
        "one_cycle_pct_start": pct_clean,
    }
    _TRAIN_MODEL_OPTIONS_LOCAL.options = bound
    os.environ["SOLARPV_ACTIVE_TRAIN_OPTIONS_JSON"] = _json.dumps(bound)
    try:
        yield
    finally:
        _TRAIN_MODEL_OPTIONS_LOCAL.options = prev
        if prev_env is None:
            os.environ.pop("SOLARPV_ACTIVE_TRAIN_OPTIONS_JSON", None)
        else:
            os.environ["SOLARPV_ACTIVE_TRAIN_OPTIONS_JSON"] = prev_env

def folder_supervision_manifest_path(data_yaml: str | Path) -> Path | None:
    """Resolve a manifest path relative to the dataset YAML, never the process CWD."""
    yaml_path = Path(data_yaml).expanduser().resolve()
    raw_text = yaml_path.read_text(encoding="utf-8-sig")
    raw: Any = None
    try:
        import yaml
        config = yaml.safe_load(raw_text) or {}
        if isinstance(config, dict):
            raw = config.get("supervision_manifest")
    except ImportError:
        for line in raw_text.splitlines():
            s = line.strip()
            if s.startswith("supervision_manifest:"):
                val = s.split(":", 1)[1].strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
                    val = val[1:-1]
                raw = val or None
                break
    if not raw:
        return None
    manifest_path = Path(str(raw)).expanduser()
    if not manifest_path.is_absolute():
        manifest_path = yaml_path.parent / manifest_path
    return manifest_path.resolve()


_DORMANT_CLASS_BIAS = -12.0
_WAKEUP_PRIOR_BIAS = -4.59511985013459  # log(0.01 / 0.99) -> 1.0% initial foreground prior


def _is_negative_only_group_id(gid: Any) -> bool:
    """Return True for pure-negative supervision groups that never supply positive class labels."""
    text = str(gid or "")
    return text in {"all_classes_negative", "hard_negative_2x"} or text.startswith("class_only_neg_2x_")


def _extract_manifest_positive_classes(manifest_doc: dict[str, Any] | None, nc_total: int) -> set[int]:
    """Return positive class indices present in referenced non-negative supervision groups."""
    dataset_positive: set[int] = set()
    if not isinstance(manifest_doc, dict) or nc_total <= 0:
        return dataset_positive
    cls_names = manifest_doc.get("classes")
    name_to_idx: dict[str, int] = {}
    if isinstance(cls_names, list):
        for idx, cname in enumerate(cls_names):
            if isinstance(cname, str) and cname.strip() and 0 <= idx < nc_total:
                name_to_idx[cname.strip()] = idx

    img_groups = manifest_doc.get("image_groups")
    referenced_gids: set[str] | None = None
    if isinstance(img_groups, dict) and img_groups:
        referenced_gids = {str(g) for g in img_groups.values() if isinstance(g, str) and g.strip()}

    g_masks = manifest_doc.get("group_masks")
    g_abs = manifest_doc.get("group_absent_masks")
    if isinstance(g_masks, dict):
        for gid, m_list in g_masks.items():
            gid_str = str(gid)
            if not isinstance(m_list, list) or _is_negative_only_group_id(gid_str):
                continue
            if referenced_gids is not None and gid_str not in referenced_gids:
                continue
            g_set = {
                int(c) for c in m_list
                if not isinstance(c, bool) and isinstance(c, (int, float)) and 0 <= int(c) < nc_total
            }
            abs_list = g_abs.get(gid) if isinstance(g_abs, dict) else None
            abs_set = {
                int(c) for c in (abs_list or [])
                if not isinstance(c, bool) and isinstance(c, (int, float)) and 0 <= int(c) < nc_total
            }
            dataset_positive.update(g_set - abs_set)

    for sf in (manifest_doc.get("source_folders") or []):
        if isinstance(sf, dict):
            for k_cp in ("classes_present_indices", "classes_present"):
                raw_vals = sf.get(k_cp)
                if isinstance(raw_vals, list):
                    for val in raw_vals:
                        if not isinstance(val, bool) and isinstance(val, (int, float)) and 0 <= int(val) < nc_total:
                            dataset_positive.add(int(val))
                        elif isinstance(val, str) and val.strip() in name_to_idx:
                            dataset_positive.add(name_to_idx[val.strip()])
    return dataset_positive


def _resolve_untrained_class_head_rows(
    manifest_doc: dict[str, Any] | None,
    nc_total: int,
    *,
    is_same_taxonomy_finetune: bool = False,
    base_trained: set[int] | None = None,
) -> tuple[list[int], list[int]]:
    """Compute (unsupervised_rows_to_zero_init, trained_union) from a supervision manifest.

    HR-97-UNTRAINED-CLASS-ZERO-INIT & cp0064 audit fixes:
    - Pure negative groups (`all_classes_negative`, `hard_negative_2x`, `class_only_neg_2x_*`),
      unreferenced orphan groups, and confirmed-absent masks (`group_absent_masks`) never protect
      untrained rows from zero-init (`w=0, b=-12.0`).
    - Legacy/untagged same-taxonomy fine-tunes lacking `base_trained` metadata return `([], [])`
      so neither existing learned weights are wiped NOR `heliorise_trained_classes` is narrowed
      (which would silently suppress previously learned classes under `filter_untrained_classes=True`).
    """
    if nc_total <= 0:
        return [], []
    base_set = {
        int(c) for c in (base_trained or ())
        if not isinstance(c, bool) and isinstance(c, (int, float)) and 0 <= int(c) < nc_total
    }
    if is_same_taxonomy_finetune and not base_set:
        return [], []
    dataset_positive = _extract_manifest_positive_classes(manifest_doc, nc_total)
    trained_union = sorted(base_set | dataset_positive)
    if not trained_union:
        return [], []
    protected_active = set(trained_union)
    unsupervised_rows = [c for c in range(nc_total) if c not in protected_active]
    return unsupervised_rows, trained_union


def _find_class_projection_convs_torch(model: Any) -> list[Any]:
    """Locate the 6 final per-class Conv2d layers (3 cv3 + 3 one2one_cv3) without requiring Ultralytics."""
    import torch.nn as _nn
    native = getattr(model, "module", model)
    if hasattr(native, "student_model"):
        native = native.student_model
    layers = getattr(native, "model", None)
    if layers is None or len(layers) == 0:
        raise RuntimeError("Model has no sequential layers for class-projection inspection.")
    head = layers[-1]
    class_count = int(getattr(head, "nc", 0))
    modules: list[Any] = []
    for branch_name in ("cv3", "one2one_cv3"):
        branch = getattr(head, branch_name, None)
        if branch is None:
            continue
        for scale_head in branch:
            candidate = scale_head[-1]
            if isinstance(candidate, _nn.Conv2d) and candidate.out_channels == class_count:
                modules.append(candidate)
    if len(modules) != 6:
        raise RuntimeError(
            "Unexpected YOLO26-OBB classification head layout. Expected six final class projections "
            f"(cv3 and one2one_cv3 across three scales), found {len(modules)}."
        )
    return modules


def _apply_class_head_zero_init_and_wakeup(
    model: Any,
    *,
    manifest_doc: dict[str, Any] | None,
    nc_total: int,
    is_same_taxonomy_finetune: bool = False,
    resume: bool = False,
    eff_weights_obj: Any = None,
    weights_path: str | Path | None = None,
) -> dict[str, Any]:
    """Zero-init untrained head rows, protect legacy/resumed runs, and wake up dormant rows when newly positive."""
    import torch as _torch

    if nc_total <= 0:
        return {"zeroed_rows": [], "woken_rows": [], "trained_union": [], "legacy_unrestricted": False}

    base_trained: set[int] = set()
    if is_same_taxonomy_finetune:
        if eff_weights_obj is not None:
            eff_y = getattr(eff_weights_obj, "yaml", None)
            if isinstance(eff_y, dict) and isinstance(eff_y.get("heliorise_trained_classes"), (list, tuple)):
                base_trained.update(
                    int(c) for c in eff_y["heliorise_trained_classes"]
                    if not isinstance(c, bool) and isinstance(c, (int, float)) and 0 <= int(c) < nc_total
                )
        if not base_trained:
            try:
                from .yolo26_obb import resolve_trained_classes_for_checkpoint
                resolved_bt = resolve_trained_classes_for_checkpoint(weights_path, eff_weights_obj)
                if resolved_bt:
                    base_trained.update(int(c) for c in resolved_bt if 0 <= int(c) < nc_total)
            except Exception:
                logging.getLogger(__name__).debug("Checkpoint trained-class metadata fallback skipped", exc_info=True)

    dataset_positive = _extract_manifest_positive_classes(manifest_doc, nc_total)
    unsupervised_rows, trained_union = _resolve_untrained_class_head_rows(
        manifest_doc,
        nc_total,
        is_same_taxonomy_finetune=is_same_taxonomy_finetune,
        base_trained=base_trained,
    )
    legacy_unrestricted = bool(is_same_taxonomy_finetune and not base_trained)

    if resume:
        # Never mutate loaded weights during --resume (must remain synchronized with optimizer momentum/variance state).
        if legacy_unrestricted:
            if isinstance(getattr(model, "yaml", None), dict):
                model.yaml.pop("heliorise_trained_classes", None)
        elif trained_union and isinstance(getattr(model, "yaml", None), dict):
            model.yaml["heliorise_trained_classes"] = trained_union
        return {
            "zeroed_rows": [],
            "woken_rows": [],
            "trained_union": [] if legacy_unrestricted else trained_union,
            "legacy_unrestricted": legacy_unrestricted,
        }

    convs = _find_class_projection_convs_torch(model)
    woken_set: set[int] = set()

    with _torch.no_grad():
        # Wake up any previously dormant (w==0, b<=-11.5) class row that now has positive annotations in this fine-tune!
        if is_same_taxonomy_finetune and dataset_positive:
            for c_idx in sorted(dataset_positive):
                is_dormant = False
                for conv_out in convs:
                    w_ok = conv_out.weight is not None and c_idx < conv_out.weight.shape[0]
                    b_ok = conv_out.bias is not None and c_idx < conv_out.bias.shape[0]
                    if w_ok and float(conv_out.weight[c_idx].detach().abs().max().item()) <= 1e-7:
                        if (not b_ok) or float(conv_out.bias[c_idx].detach().item()) <= -11.5:
                            is_dormant = True
                            break
                if is_dormant:
                    for conv_out in convs:
                        if conv_out.weight is not None and c_idx < conv_out.weight.shape[0]:
                            _torch.nn.init.kaiming_uniform_(conv_out.weight[c_idx:c_idx + 1], a=math.sqrt(5.0))
                        if conv_out.bias is not None and c_idx < conv_out.bias.shape[0]:
                            conv_out.bias[c_idx].fill_(_WAKEUP_PRIOR_BIAS)
                    woken_set.add(c_idx)

        if unsupervised_rows:
            for conv_out in convs:
                for c_idx in unsupervised_rows:
                    if conv_out.weight is not None and c_idx < conv_out.weight.shape[0]:
                        conv_out.weight[c_idx].zero_()
                    if conv_out.bias is not None and c_idx < conv_out.bias.shape[0]:
                        conv_out.bias[c_idx].fill_(_DORMANT_CLASS_BIAS)

    woken_rows = sorted(woken_set)
    if woken_rows:
        logging.getLogger(__name__).info(
            "HR-97-UNTRAINED-CLASS-ZERO-INIT: Woke up %d previously dormant class head row(s) %s "
            "with Kaiming weights & 1%% foreground prior bias (%.2f).",
            len(woken_rows),
            woken_rows,
            _WAKEUP_PRIOR_BIAS,
        )
    if unsupervised_rows:
        logging.getLogger(__name__).info(
            "HR-97-UNTRAINED-CLASS-ZERO-INIT: Initialized %d untrained/negative-only class head row(s) "
            "to w=0, b=-12.0 (active=%d, future fine-tune ready).",
            len(unsupervised_rows),
            len(trained_union),
        )
    elif legacy_unrestricted and dataset_positive:
        logging.getLogger(__name__).info(
            "HR-97-UNTRAINED-CLASS-ZERO-INIT: Skipping head zero-init and preserving unrestricted class metadata "
            "on legacy same-taxonomy checkpoint without prior trained-class subset."
        )

    if legacy_unrestricted:
        if isinstance(getattr(model, "yaml", None), dict):
            model.yaml.pop("heliorise_trained_classes", None)
    elif trained_union and isinstance(getattr(model, "yaml", None), dict):
        model.yaml["heliorise_trained_classes"] = trained_union

    return {
        "zeroed_rows": unsupervised_rows,
        "woken_rows": woken_rows,
        "trained_union": trained_union,
        "legacy_unrestricted": legacy_unrestricted,
    }


def _resolve_model_training_options(model: Any = None) -> dict[str, Any]:
    """Merge durable YAML-persisted model options with DDP env and thread-local options (BUG-07)."""
    import json as _json
    merged: dict[str, Any] = {}
    yaml_dict = getattr(model, "yaml", None) if model is not None else None
    if isinstance(yaml_dict, dict) and isinstance(yaml_dict.get("heliorise_train_options"), dict):
        merged.update(yaml_dict["heliorise_train_options"])
    raw_env = os.environ.get("SOLARPV_ACTIVE_TRAIN_OPTIONS_JSON", "").strip()
    if raw_env:
        try:
            env_opts = _json.loads(raw_env)
            if isinstance(env_opts, dict):
                merged.update(env_opts)
        except ValueError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 76")
    tl_opts = getattr(_TRAIN_MODEL_OPTIONS_LOCAL, "options", None)
    if isinstance(tl_opts, dict):
        merged.update(tl_opts)
    return merged


def compute_obb_nwd_similarity_numpy(
    pred_xywha: np.ndarray,
    target_xywha: np.ndarray,
    *,
    nwd_constant: float = 12.8,
) -> tuple[np.ndarray, np.ndarray]:
    """Reference float64/float32 Bures-Wasserstein 2D Gaussian OBB W2^2 and NWD in [0, 1].

    For Sigma = R(theta) diag(w^2 / 4, h^2 / 4) R(theta)^T:
    det(Sigma) = (w^2 / 4) * (h^2 / 4) = w^2 * h^2 / 16 -> sqrt(det(Sigma_p) * det(Sigma_t)) = |w_p*h_p*w_t*h_t| / 16 (0.0625).
    """
    p = np.asarray(pred_xywha, dtype=np.float64)
    t = np.asarray(target_xywha, dtype=np.float64)
    p_cos, p_sin = np.cos(p[..., 4]), np.sin(p[..., 4])
    t_cos, t_sin = np.cos(t[..., 4]), np.sin(t[..., 4])
    pw2 = 0.25 * np.square(p[..., 2])
    ph2 = 0.25 * np.square(p[..., 3])
    tw2 = 0.25 * np.square(t[..., 2])
    th2 = 0.25 * np.square(t[..., 3])
    ap = pw2 * np.square(p_cos) + ph2 * np.square(p_sin)
    bp = pw2 * np.square(p_sin) + ph2 * np.square(p_cos)
    cp = (pw2 - ph2) * p_sin * p_cos
    at = tw2 * np.square(t_cos) + th2 * np.square(t_sin)
    bt = tw2 * np.square(t_sin) + th2 * np.square(t_cos)
    ct = (tw2 - th2) * t_sin * t_cos
    tr_prod = ap * at + bp * bt + 2.0 * cp * ct
    sqrt_det_prod = 0.0625 * (np.abs(p[..., 2]) * np.abs(p[..., 3]) * np.abs(t[..., 2]) * np.abs(t[..., 3]))
    tr_sqrt = np.sqrt(np.maximum(tr_prod + 2.0 * sqrt_det_prod, 0.0))
    cov_w2_sq = np.maximum(ap + bp + at + bt - 2.0 * tr_sqrt, 0.0)
    w2_sq = np.square(p[..., 0] - t[..., 0]) + np.square(p[..., 1] - t[..., 1]) + cov_w2_sq
    nwd = np.exp(-np.sqrt(np.maximum(w2_sq, 0.0)) / max(1.0, float(nwd_constant)))
    return w2_sq, nwd


def _align_nwd_stride_tensor(stride: Any, fg_mask: Any) -> Any:
    """Safely align 1D/2D/3D stride tensor to (B, A, 1) before indexing with fg_mask (B, A) (BUG-06)."""
    bsz, anchors = int(fg_mask.shape[0]), int(fg_mask.shape[1])
    if stride.ndim == 1:
        return stride.view(1, anchors, 1).expand(bsz, anchors, 1)
    if stride.ndim == 2:
        if tuple(stride.shape) == (bsz, anchors):
            return stride.unsqueeze(-1)
        if tuple(stride.shape) == (anchors, 1):
            return stride.unsqueeze(0).expand(bsz, anchors, 1)
        if int(stride.shape[0]) == 1 and int(stride.shape[1]) == anchors:
            return stride.unsqueeze(-1).expand(bsz, anchors, 1)
        return stride.view(1, anchors, 1).expand(bsz, anchors, 1)
    return stride.expand(bsz, anchors, 1)


from .config import canonical_class_entries
from .filesystem import normalized_path_key as _path_key
from .training_performance import available_host_memory_bytes, configure_dataloader_prefetch

import numpy as np
_HAS_TORCH_ULTRALYTICS = True
try:
    import torch
    import torch.distributed as dist
    import torch.nn.functional as F
    from torch import nn

    # This module's trainer/loss classes activate when PyTorch & Ultralytics are installed.
    from ultralytics.data.augment import (
        Albumentations,
        Compose,
        CopyPaste,
        CutMix,
        Format,
        LetterBox,
        MixUp,
        Mosaic,
        RandomFlip,
        RandomHSV,
        RandomPerspective,
    )
    from ultralytics.data.dataset import YOLODataset
    from ultralytics.data.utils import get_split_fraction
    from ultralytics.models.yolo.obb import OBBTrainer, OBBValidator
    from ultralytics.nn.tasks import E2ELoss, OBBModel
    from ultralytics.utils import LOGGER, RANK, colorstr
    from ultralytics.utils.loss import RotatedBboxLoss, v8OBBLoss
    from ultralytics.utils.metrics import probiou
    from ultralytics.utils.tal import rbox2dist
    from ultralytics.utils.torch_utils import unwrap_model
except ImportError:  # pragma: no cover - allows lightweight callers without torch/ultralytics (BUG-13)
    _HAS_TORCH_ULTRALYTICS = False
    try:
        import torch
        import torch.distributed as dist
        import torch.nn as nn
        import torch.nn.functional as F
    except ImportError:
        torch = dist = F = nn = None  # type: ignore[assignment]
    Albumentations = Compose = CopyPaste = CutMix = Format = LetterBox = MixUp = Mosaic = RandomFlip = RandomHSV = RandomPerspective = object  # type: ignore[assignment,misc]
    YOLODataset = OBBTrainer = OBBValidator = E2ELoss = OBBModel = RotatedBboxLoss = v8OBBLoss = object  # type: ignore[assignment,misc]
    get_split_fraction = LOGGER = colorstr = probiou = rbox2dist = None  # type: ignore[assignment]
    def unwrap_model(m: Any) -> Any:  # type: ignore[misc]
        return getattr(m, 'module', m)
    RANK = -1



def enforce_stage_focus_class_mask(
    known_classes: torch.Tensor,
    *,
    stage_focus_class: int | None = None,
    is_focus_tile: torch.Tensor | None = None,
) -> torch.Tensor:
    """HR-87-STAGE-FOCUS-ISOLATION-AND-LOSS-MASK: Restrict focus-tile known_classes strictly to [stage_focus_class].

    - On focus tiles (is_focus_tile[b] == True), every unselected class channel is forced to False so
      unselected classes receive exact 0.0 BCE loss, 0.0 gradient, and 0.0 weight/bias drift.
    - On replay tiles (is_focus_tile[b] == False), the existing folder-level known_classes mask is
      preserved intact for recall retention.
    """
    if known_classes.ndim != 2:
        raise RuntimeError(f"Expected 2D known_classes tensor, got shape {tuple(known_classes.shape)}")
    known_bool = known_classes.to(dtype=torch.bool)
    if stage_focus_class is None or is_focus_tile is None:
        return known_bool
    cls_idx = int(stage_focus_class)
    if not (0 <= cls_idx < known_bool.shape[1]):
        raise RuntimeError(f"stage_focus_class={cls_idx} is out of range for nc={known_bool.shape[1]}")
    focus_vec = is_focus_tile.to(device=known_bool.device, dtype=torch.bool).reshape(-1)
    if focus_vec.shape[0] != known_bool.shape[0]:
        raise RuntimeError(
            f"is_focus_tile batch length {focus_vec.shape[0]} does not match known_classes batch {known_bool.shape[0]}"
        )
    if not bool(focus_vec.any()):
        return known_bool
    strict_focus_row = torch.zeros((1, known_bool.shape[1]), device=known_bool.device, dtype=torch.bool)
    strict_focus_row[0, cls_idx] = True
    return torch.where(focus_vec[:, None], strict_focus_row.expand_as(known_bool), known_bool)


def compute_masked_cls_bce(
    prediction: torch.Tensor,
    target: torch.Tensor,
    known_classes: torch.Tensor,
    *,
    stage_focus_class: int | None = None,
    is_focus_tile: torch.Tensor | None = None,
    absent_classes: torch.Tensor | None = None,
    negative_weights: torch.Tensor | None = None,
    incomplete_label_ignore: bool = False,
) -> torch.Tensor:
    """Compute pre-BCE masked classification loss enforcing strict stage-focus class isolation."""
    enforced_known = enforce_stage_focus_class_mask(
        known_classes,
        stage_focus_class=stage_focus_class,
        is_focus_tile=is_focus_tile,
    )
    if enforced_known.shape[0] != prediction.shape[0] or enforced_known.shape[1] != prediction.shape[2]:
        raise RuntimeError(
            f"Invalid known_classes shape {tuple(enforced_known.shape)} for OBB class scores {tuple(prediction.shape)}"
        )
    target_aligned = target.to(dtype=prediction.dtype) if target.dtype != prediction.dtype else target
    zeros = torch.zeros_like(prediction)
    active_bool = enforced_known[:, None, :].to(device=prediction.device, dtype=torch.bool).expand_as(prediction)
    if incomplete_label_ignore:
        with torch.no_grad():
            prob = torch.where(active_bool, prediction.detach(), zeros).sigmoid()
            t_known = torch.where(active_bool, target_aligned.detach(), zeros)
            has_pos = (t_known.amax(dim=(1, 2)) > 0.0)[:, None, None]
            anchor_unassigned = t_known.amax(dim=2, keepdim=True) <= 0.0
            if absent_classes is not None and absent_classes.shape == enforced_known.shape:
                strict_neg = absent_classes[:, None, :].to(device=prediction.device, dtype=torch.bool)
            else:
                strict_neg = torch.zeros((enforced_known.shape[0], 1, enforced_known.shape[1]), device=prediction.device, dtype=torch.bool)
            ignore_unmarked = anchor_unassigned & (t_known <= 0.0) & (prob >= 0.65) & has_pos & (~strict_neg)
        active_bool = active_bool & (~ignore_unmarked)
    weight_scale: torch.Tensor | None = None
    if isinstance(negative_weights, torch.Tensor) and negative_weights.ndim == 1 and negative_weights.shape[0] == prediction.shape[0]:
        w_t = negative_weights[:, None, None].to(device=prediction.device, dtype=prediction.dtype).clamp(0.0, 4.0)
        t_active_ref = torch.where(active_bool, target_aligned, zeros)
        weight_scale = torch.where(t_active_ref <= 0.0, w_t, torch.ones_like(prediction))
        active_bool = active_bool & (weight_scale > 0.0)
    safe_pred = torch.where(active_bool, prediction, zeros)
    safe_target = torch.where(active_bool, target_aligned, zeros)
    raw = F.binary_cross_entropy_with_logits(safe_pred, safe_target, reduction="none")
    if weight_scale is not None:
        raw = raw * weight_scale
    return torch.where(active_bool, raw, zeros)


class _MaskAwareBCE:
    """Return per-anchor BCE only for classes that are known in each image (with stage-focus isolation)."""

    def __init__(self, criterion: Any):
        self.criterion = criterion

    def __call__(self, prediction: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
        known = self.criterion._active_known_classes
        if known is None:
            raise RuntimeError("Folder-level class mask was not set before the OBB BCE loss")
        if known.ndim != 2 or known.shape[0] != prediction.shape[0] or known.shape[1] != prediction.shape[2]:
            raise RuntimeError(
                f"Invalid known_classes shape {tuple(known.shape)} for OBB class scores {tuple(prediction.shape)}"
            )
        stage_focus_cls = getattr(self.criterion, "_active_stage_focus_class", None)
        focus_tile_mask = getattr(self.criterion, "_active_stage_focus_tiles", None)
        if stage_focus_cls is not None and isinstance(focus_tile_mask, torch.Tensor):
            known = enforce_stage_focus_class_mask(
                known,
                stage_focus_class=int(stage_focus_cls),
                is_focus_tile=focus_tile_mask,
            )
        target_aligned = target.to(dtype=prediction.dtype) if target.dtype != prediction.dtype else target
        zeros = torch.zeros_like(prediction)
        active_bool = known[:, None, :].to(device=prediction.device, dtype=torch.bool).expand_as(prediction)
        if getattr(self.criterion, "_incomplete_label_ignore", False):
            model_ref = getattr(self.criterion, "_model_ref", None)
            live_model = model_ref() if callable(model_ref) else None
            cur_epoch = int(getattr(live_model, "_current_epoch", 0) or 0) if live_model is not None else 0
            _raw_wu = getattr(self.criterion, "_incomplete_label_warmup_epochs", None)
            warmup_epochs = 15 if _raw_wu is None else max(0, int(_raw_wu))
            if cur_epoch >= warmup_epochs:
                absent = getattr(self.criterion, "_active_absent_classes", None)
                with torch.no_grad():
                    # Sanitize inactive logits before sigmoid so NaN on unknown classes never leaks into ignore_unmarked
                    prob = torch.where(active_bool, prediction.detach(), zeros).sigmoid()
                    t_known = torch.where(active_bool, target_aligned.detach(), zeros)
                    has_pos = (t_known.amax(dim=(1, 2)) > 0.0)[:, None, None]
                    anchor_unassigned = t_known.amax(dim=2, keepdim=True) <= 0.0
                    if absent is not None and absent.shape == known.shape:
                        strict_neg = absent[:, None, :].to(device=prediction.device, dtype=torch.bool)
                    else:
                        strict_neg = torch.zeros((known.shape[0], 1, known.shape[1]), device=prediction.device, dtype=torch.bool)
                    ignore_unmarked = (
                        anchor_unassigned & (t_known <= 0.0) & (prob >= 0.65) & has_pos & (~strict_neg)
                    )
                active_bool = active_bool & (~ignore_unmarked)
        weight_scale: torch.Tensor | None = None
        neg_w = getattr(self.criterion, "_active_negative_weights", None)
        if (
            getattr(self.criterion, "_has_nonunit_negative_weights", False)
            and isinstance(neg_w, torch.Tensor)
            and neg_w.ndim == 1
            and neg_w.shape[0] == prediction.shape[0]
        ):
            w_t = neg_w[:, None, None].to(device=prediction.device, dtype=prediction.dtype, non_blocking=True).clamp(0.0, 4.0)
            t_active_ref = torch.where(active_bool, target_aligned, zeros)
            weight_scale = torch.where(t_active_ref <= 0.0, w_t, torch.ones_like(prediction))
            active_bool = active_bool & (weight_scale > 0.0)
        # Mask inputs BEFORE binary_cross_entropy_with_logits so NaN/+Inf/-Inf on ignored classes or
        # incomplete-label anchors never trigger IEEE-754 `NaN * 0 = NaN` or ATen `-inf - (-inf) = NaN`.
        safe_pred = torch.where(active_bool, prediction, zeros)
        safe_target = torch.where(active_bool, target_aligned, zeros)
        raw = F.binary_cross_entropy_with_logits(safe_pred, safe_target, reduction="none")
        if weight_scale is not None:
            raw = raw * weight_scale
        # Rank on detached scores separately per image and head. Inference,
        # validation and unknown classes never contribute mining gradients.
        ref = getattr(self.criterion, "_model_ref", None)
        model = ref() if callable(ref) else None
        idx = getattr(model, "_hotspot_index", None)
        absent = getattr(self.criterion, "_active_absent_classes", None)
        if (idx is not None and 0 <= idx < prediction.shape[2] and model.training
                and torch.is_grad_enabled() and prediction.requires_grad
                and absent is not None and absent.shape == known.shape):
            with torch.no_grad():
                logits = prediction.detach()[..., idx]
                eligible = absent[:, idx:idx+1].to(logits.device).bool() & active_bool[..., idx]
                allowed = getattr(self.criterion, "_mining_allowed", None)
                if allowed is not None:
                    eligible = eligible & allowed.to(logits.device).bool().view(-1, 1)
                eligible = eligible & (target_aligned[..., idx] == 0).all(dim=1, keepdim=True)
                eligible = eligible & (target_aligned == 0).all(dim=2) & torch.isfinite(logits)
                scores = logits.masked_fill(~eligible, -torch.inf)
                top, positions = scores.topk(min(16, scores.shape[1]), dim=1, sorted=False)
                chosen = torch.zeros_like(eligible).scatter_(1, positions, top.sigmoid() >= 0.25)
                base = weight_scale[..., idx] if weight_scale is not None else torch.ones_like(logits)
                extra = torch.minimum(base, (4.0 - base).clamp_min(0))
                factor = torch.where(chosen, 1.0 + extra / base.clamp_min(1e-6), 1.0)
                model._hotspot_mined = getattr(model, "_hotspot_mined", 0) + (chosen & (extra > 0)).sum()
            raw[..., idx] = raw[..., idx] * factor
        return torch.where(active_bool, raw, zeros)


def _safe_probiou_fp32(obb1: torch.Tensor, obb2: torch.Tensor, eps: float = 1e-7) -> torch.Tensor:
    """Compute rotation-aware ProbIoU in float32 with positive-definite covariance guards (no FP16/0-det NaN)."""
    if obb1.numel() == 0 or obb2.numel() == 0:
        return probiou(obb1.float(), obb2.float(), eps=eps)
    o1 = obb1.float()
    o2 = obb2.float()
    o1_safe = torch.cat((o1[..., :2], o1[..., 2:4].clamp(1e-3, 1e4), o1[..., 4:5]), dim=-1)
    o2_safe = torch.cat((o2[..., :2], o2[..., 2:4].clamp(1e-3, 1e4), o2[..., 4:5]), dim=-1)
    x1, y1, w1, h1, r1 = o1_safe.unbind(-1)
    x2, y2, w2, h2, r2 = o2_safe.unbind(-1)
    c1, s1 = torch.cos(r1), torch.sin(r1)
    c2, s2 = torch.cos(r2), torch.sin(r2)
    vw1, vh1 = w1.pow(2) / 12.0, h1.pow(2) / 12.0
    vw2, vh2 = w2.pow(2) / 12.0, h2.pow(2) / 12.0
    a1 = vw1 * c1.pow(2) + vh1 * s1.pow(2)
    b1 = vw1 * s1.pow(2) + vh1 * c1.pow(2)
    c1_cov = (vw1 - vh1) * s1 * c1
    a2 = vw2 * c2.pow(2) + vh2 * s2.pow(2)
    b2 = vw2 * s2.pow(2) + vh2 * c2.pow(2)
    c2_cov = (vw2 - vh2) * s2 * c2
    denom = (a1 + a2) * (b1 + b2) - (c1_cov + c2_cov).pow(2)
    denom_safe = denom.abs().clamp_min(eps) * torch.where(denom >= 0.0, 1.0, -1.0)
    denom_pos = denom.clamp_min(eps)
    t1 = (((a1 + a2) * (y1 - y2).pow(2) + (b1 + b2) * (x1 - x2).pow(2)) / denom_pos) * 0.25
    t2 = (((c1_cov + c2_cov) * (x2 - x1) * (y1 - y2)) / denom_pos) * 0.5
    det_sqrt = ((w1 * h1 * w2 * h2) / 144.0).clamp_min(eps)
    ratio = (denom_safe / (4.0 * det_sqrt)).clamp_min(eps)
    t3 = 0.5 * torch.log(ratio + eps)
    bd = (t1 + t2 + t3).clamp(eps, 100.0)
    hd = (-torch.expm1(-bd)).clamp_min(eps).sqrt()
    return (1.0 - hd).clamp(0.0, 1.0)


class _NWDProbIoUBboxLoss(RotatedBboxLoss):
    """Blend FP32-guarded ProbIoU with Normalized Wasserstein Distance (NWD) for tiny rotated hotspots."""

    def __init__(self, reg_max: int, *, nwd_weight: float = 0.25, nwd_constant: float = 12.8) -> None:
        super().__init__(reg_max)
        self.nwd_weight = max(0.0, min(0.30, float(nwd_weight)))
        self.nwd_constant = max(1.0, float(nwd_constant))

    def forward(
        self,
        pred_dist: torch.Tensor,
        pred_bboxes: torch.Tensor,
        anchor_points: torch.Tensor,
        target_bboxes: torch.Tensor,
        target_scores: torch.Tensor,
        target_scores_sum: torch.Tensor,
        fg_mask: torch.Tensor,
        imgsz: torch.Tensor,
        stride: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        weight = target_scores[fg_mask].sum(-1, keepdim=True).float()
        if weight.numel() > 0:
            p_fg_raw = pred_bboxes[fg_mask].float()
            t_fg_raw = target_bboxes[fg_mask].float()
            p_rbox = torch.cat((p_fg_raw[..., :2], p_fg_raw[..., 2:4].clamp(1e-3, 1e4), p_fg_raw[..., 4:5]), dim=-1)
            t_rbox = torch.cat((t_fg_raw[..., :2], t_fg_raw[..., 2:4].clamp(1e-3, 1e4), t_fg_raw[..., 4:5]), dim=-1)
            iou = _safe_probiou_fp32(p_rbox, t_rbox, eps=self.floor).view_as(weight)
        else:
            p_rbox = pred_bboxes[fg_mask].float()
            t_rbox = target_bboxes[fg_mask].float()
            iou = _safe_probiou_fp32(p_rbox, t_rbox, eps=self.floor).view_as(weight)
        stride_batched = _align_nwd_stride_tensor(stride, fg_mask)
        if self.nwd_weight > 0.0 and weight.numel() > 0:
            fg_stride = stride_batched[fg_mask].float()
            p_xywh = p_rbox[..., :4] * fg_stride
            t_xywh = t_rbox[..., :4] * fg_stride
            p_cos, p_sin = torch.cos(p_rbox[..., 4]), torch.sin(p_rbox[..., 4])
            t_cos, t_sin = torch.cos(t_rbox[..., 4]), torch.sin(t_rbox[..., 4])
            pw2 = 0.25 * p_xywh[..., 2].pow(2)
            ph2 = 0.25 * p_xywh[..., 3].pow(2)
            tw2 = 0.25 * t_xywh[..., 2].pow(2)
            th2 = 0.25 * t_xywh[..., 3].pow(2)
            ap = pw2 * p_cos.pow(2) + ph2 * p_sin.pow(2)
            bp = pw2 * p_sin.pow(2) + ph2 * p_cos.pow(2)
            cp = (pw2 - ph2) * p_sin * p_cos
            at = tw2 * t_cos.pow(2) + th2 * t_sin.pow(2)
            bt = tw2 * t_sin.pow(2) + th2 * t_cos.pow(2)
            ct = (tw2 - th2) * t_sin * t_cos
            tr_prod = ap * at + bp * bt + 2.0 * cp * ct
            sqrt_det_prod = 0.0625 * (
                p_xywh[..., 2].abs() * p_xywh[..., 3].abs() * t_xywh[..., 2].abs() * t_xywh[..., 3].abs()
            )
            tr_sqrt = torch.sqrt((tr_prod + 2.0 * sqrt_det_prod).clamp_min(1e-7))
            w2_sq = (
                (p_xywh[..., 0] - t_xywh[..., 0]).pow(2)
                + (p_xywh[..., 1] - t_xywh[..., 1]).pow(2)
                + (ap + bp + at + bt - 2.0 * tr_sqrt).clamp_min(0.0)
            )
            nwd = torch.exp(-torch.sqrt(w2_sq + 1e-7) / self.nwd_constant).to(dtype=iou.dtype).view_as(weight)
            blended = (1.0 - self.nwd_weight) * iou + self.nwd_weight * nwd
            loss_iou = ((1.0 - blended) * weight).sum() / target_scores_sum
        else:
            loss_iou = ((1.0 - iou) * weight).sum() / target_scores_sum

        if self.dfl_loss:
            target_ltrb = rbox2dist(
                target_bboxes[..., :4], anchor_points, target_bboxes[..., 4:5], reg_max=self.dfl_loss.reg_max - 1
            )
            loss_dfl = self.dfl_loss(pred_dist[fg_mask].view(-1, self.dfl_loss.reg_max), target_ltrb[fg_mask]) * weight
            loss_dfl = loss_dfl.sum() / target_scores_sum
        else:
            target_ltrb = rbox2dist(target_bboxes[..., :4], anchor_points, target_bboxes[..., 4:5])
            target_ltrb = target_ltrb * stride_batched
            target_ltrb[..., 0::2].div_(imgsz[1])
            target_ltrb[..., 1::2].div_(imgsz[0])
            pred_dist = pred_dist * stride_batched
            pred_dist[..., 0::2].div_(imgsz[1])
            pred_dist[..., 1::2].div_(imgsz[0])
            loss_dfl = (
                F.l1_loss(pred_dist[fg_mask].float(), target_ltrb[fg_mask].float(), reduction="none")
                .mean(-1, keepdim=True)
                .to(dtype=weight.dtype)
                * weight
            )
            loss_dfl = loss_dfl.sum() / target_scores_sum

        return loss_iou, loss_dfl


def _cast_floating_tensors_fp32(obj: Any) -> Any:
    """Recursively promote floating-point head prediction tensors to IEEE-754 float32 for OBB loss & TAL."""
    if isinstance(obj, torch.Tensor):
        return obj.float() if (obj.is_floating_point() and obj.dtype != torch.float32) else obj
    if isinstance(obj, dict):
        return {k: _cast_floating_tensors_fp32(v) for k, v in obj.items()}
    if isinstance(obj, tuple):
        return tuple(_cast_floating_tensors_fp32(v) for v in obj)
    if isinstance(obj, list):
        return [_cast_floating_tensors_fp32(v) for v in obj]
    return obj


@contextmanager
def _disable_amp_autocast(device_type: str = "cuda"):
    """Disable AMP autocast inside OBB assigner/probiou and C2PSA dot-product attention to prevent FP16 >65504 NaN."""
    dev_t = "cuda" if str(device_type).startswith("cuda") else ("cpu" if str(device_type).startswith("cpu") else "")
    if hasattr(torch, "amp") and hasattr(torch.amp, "autocast") and dev_t in {"cuda", "cpu"}:
        with torch.amp.autocast(device_type=dev_t, enabled=False):
            yield
    elif dev_t == "cuda" and hasattr(torch, "cuda") and hasattr(torch.cuda, "amp"):
        with torch.cuda.amp.autocast(enabled=False):
            yield
    else:
        yield


def _heliorise_attention_fp32_forward(self: Any, x: torch.Tensor, *a: Any, **kw: Any) -> torch.Tensor:
    """Top-level, pickle-transparent dtype-safe forward method bound on Attention classes (never on mod.__dict__)."""
    orig_cls_fwd = getattr(self.__class__, "_heliorise_orig_forward", None)
    if orig_cls_fwd is None:
        return x
    in_dtype = x.dtype
    # HR-72-ATTN-HALF-DTYPE-FIX: During Ultralytics validation / final_eval / .half() inference,
    # Attention weights & biases are torch.float16 (c10::Half). Promoting x to float32 while autocast
    # is disabled crashes Conv2d with `Input type (float) and bias type (struct c10::Half) should be the same`.
    param_dtype = None
    for _p in self.parameters():
        if _p.is_floating_point():
            param_dtype = _p.dtype
            break
    if param_dtype is not None and param_dtype != torch.float32:
        x_aligned = x.to(dtype=param_dtype) if (x.is_floating_point() and x.dtype != param_dtype) else x
        out = orig_cls_fwd(self, x_aligned, *a, **kw)
        if isinstance(out, torch.Tensor) and out.is_floating_point() and out.dtype != in_dtype:
            return out.to(dtype=in_dtype)
        return out
    with _disable_amp_autocast(x.device.type):
        x_in = x.float() if (x.is_floating_point() and x.dtype != torch.float32) else x
        out = orig_cls_fwd(self, x_in, *a, **kw)
    if isinstance(out, torch.Tensor) and out.is_floating_point() and out.dtype != in_dtype:
        return torch.nan_to_num(out, nan=0.0, posinf=3e4, neginf=-3e4).to(dtype=in_dtype)
    return out


def _wrap_attention_modules_fp32(model: Any) -> int:
    """Patch Attention class forward in FP32 without attaching local closures or attributes to module instances.

    Ultralytics `save_model()` runs `torch.save({'model': deepcopy(self.model).half(), ...}, last.pt)` at the
    end of every epoch. Patching at the class level with a module top-level function keeps `mod.__dict__` 100%
    clean and picklable across `deepcopy`, `torch.save`, Windows `spawn`, and standalone `YOLO('best.pt')` loads.
    """
    if model is None or not hasattr(model, "modules"):
        return 0
    matched = 0
    for mod in model.modules():
        cls = mod.__class__
        if cls.__name__ == "Attention":
            # Strip any legacy instance-level attributes so pickle serializes a pure Attention instance.
            if "forward" in getattr(mod, "__dict__", {}):
                del mod.__dict__["forward"]
            if "_heliorise_fp32_attn" in getattr(mod, "__dict__", {}):
                del mod.__dict__["_heliorise_fp32_attn"]
            if not getattr(cls, "_heliorise_fp32_attn_cls", False):
                cls._heliorise_orig_forward = cls.forward
                cls.forward = _heliorise_attention_fp32_forward
                cls._heliorise_fp32_attn_cls = True
            matched += 1
    return matched


def _validate_batch_supervision_on_cpu(batch: dict[str, Any]) -> tuple[torch.Tensor, bool]:
    """Validate batch supervision masks on CPU before super().preprocess_batch() moves tensors to CUDA (0 D2H syncs)."""
    known = batch.get("known_classes")
    if known is None or not isinstance(known, torch.Tensor):
        raise RuntimeError(
            "Training batch has no known_classes tensor. Refusing to fall back to ordinary YOLO BCE, "
            "which would train unknown classes as negatives."
        )
    known_cpu = known.detach().cpu().to(dtype=torch.bool) if known.device.type != "cpu" else known.to(dtype=torch.bool)
    if known_cpu.ndim != 2 or not bool(known_cpu.any(dim=1).all()):
        raise RuntimeError("Invalid or all-zero known_classes tensor in training batch")
    focus_tile_t = batch.get("stage_focus_tile")
    focus_cls_raw = batch.get("stage_focus_class")
    stage_focus_idx: int | None = None
    if isinstance(focus_cls_raw, torch.Tensor) and focus_cls_raw.numel() > 0:
        cand_fc = int(focus_cls_raw.detach().cpu().reshape(-1)[0].item())
        if cand_fc >= 0:
            stage_focus_idx = cand_fc
    elif isinstance(focus_cls_raw, (int, float)) and not isinstance(focus_cls_raw, bool) and int(focus_cls_raw) >= 0:
        stage_focus_idx = int(focus_cls_raw)
    if stage_focus_idx is not None and isinstance(focus_tile_t, torch.Tensor):
        ft_cpu = (focus_tile_t.detach().cpu() if focus_tile_t.device.type != "cpu" else focus_tile_t).to(dtype=torch.bool).reshape(-1)
        known_cpu = enforce_stage_focus_class_mask(known_cpu, stage_focus_class=stage_focus_idx, is_focus_tile=ft_cpu)
        batch["known_classes"] = known_cpu.to(device=known.device, dtype=known.dtype)
    absent = batch.get("confirmed_absent_classes")
    absent_cpu = (
        (absent.detach().cpu().to(dtype=torch.bool) if absent.device.type != "cpu" else absent.to(dtype=torch.bool))
        if isinstance(absent, torch.Tensor) else None
    )
    neg_weights = batch.get("negative_bce_weight")
    has_nonunit_neg = False
    if isinstance(neg_weights, torch.Tensor):
        nw_cpu = neg_weights.detach().cpu() if neg_weights.device.type != "cpu" else neg_weights
        has_nonunit_neg = bool(torch.any(nw_cpu != 1.0))
    b_cls, b_idx = batch.get("cls"), batch.get("batch_idx")
    if isinstance(b_cls, torch.Tensor) and isinstance(b_idx, torch.Tensor) and b_cls.numel() > 0:
        bi_cpu = (b_idx.detach().cpu() if b_idx.device.type != "cpu" else b_idx).reshape(-1).long()
        ci_cpu = (b_cls.detach().cpu() if b_cls.device.type != "cpu" else b_cls).reshape(-1).long()
        if bool((ci_cpu < 0).any() or (ci_cpu >= known_cpu.shape[1]).any()) or not bool(known_cpu[bi_cpu, ci_cpu].all()):
            raise RuntimeError("Positive target class is out of range or marked unknown in batch known_classes mask")
        if absent_cpu is not None and absent_cpu.shape == known_cpu.shape and bool(absent_cpu[bi_cpu, ci_cpu].any()):
            raise RuntimeError("Positive target class contradicts confirmed_absent_classes mask")
    return known_cpu, has_nonunit_neg


def _extract_stage_focus_class_on_cpu(batch: dict[str, Any]) -> int | None:
    raw = batch.get("stage_focus_class")
    if isinstance(raw, torch.Tensor) and raw.numel() > 0:
        val = int(raw.detach().cpu().reshape(-1)[0].item())
        return val if val >= 0 else None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and int(raw) >= 0:
        return int(raw)
    return None


class FolderMaskedOBBLoss(v8OBBLoss):
    """Pinned v8OBBLoss with FP32 probiou/TAL execution and class-selective BCE for both YOLO26 E2E branches."""

    def __init__(self, model: torch.nn.Module, tal_topk: int = 10, tal_topk2: int | None = None):
        super().__init__(model, tal_topk=tal_topk, tal_topk2=tal_topk2)
        base_model = unwrap_model(model)
        self._active_known_classes: torch.Tensor | None = None
        self._active_absent_classes: torch.Tensor | None = None
        self._active_negative_weights: torch.Tensor | None = None
        self._active_stage_focus_class: int | None = None
        self._active_stage_focus_tiles: torch.Tensor | None = None
        self._has_nonunit_negative_weights: bool = False
        self._last_finite_loss_items: torch.Tensor | None = None
        self._nonfinite_loss_batches: int = 0
        self._model_ref = weakref.ref(base_model)
        self._incomplete_label_ignore = bool(getattr(base_model, "_incomplete_label_ignore", False))
        _bm_wu = getattr(base_model, "_incomplete_label_warmup_epochs", None)
        self._incomplete_label_warmup_epochs = 15 if _bm_wu is None else max(0, int(_bm_wu))
        self.bce = _MaskAwareBCE(self)
        nwd_weight = float(getattr(base_model, "_nwd_loss_weight", 0.0) or 0.0)
        head_layers = getattr(base_model, "model", None)
        head_reg_max = int(getattr(head_layers[-1], "reg_max", 1) or 1) if head_layers else 1
        self.bbox_loss = _NWDProbIoUBboxLoss(head_reg_max, nwd_weight=nwd_weight).to(self.device)

    def loss(self, preds: Any, batch: dict[str, torch.Tensor]):
        known = batch.get("known_classes")
        if known is None:
            raise RuntimeError(
                "Training batch has no known_classes tensor. Refusing to fall back to ordinary YOLO BCE, "
                "which would train unknown classes as negatives."
            )
        absent = batch.get("confirmed_absent_classes")
        neg_weights = batch.get("negative_bce_weight")
        live_model = self._model_ref() if callable(self._model_ref) else None
        if live_model is not None and bool(getattr(live_model, "_batch_validated_on_cpu", False)):
            has_nonunit_neg = bool(getattr(live_model, "_batch_has_nonunit_neg", False))
            _fc_val: int | None = getattr(live_model, "_batch_stage_focus_class", None)
        else:
            _, has_nonunit_neg = _validate_batch_supervision_on_cpu(batch)
            _fc_val = _extract_stage_focus_class_on_cpu(batch)
        self._mining_allowed = batch.get("mining_allowed")
        _ft_raw = batch.get("stage_focus_tile")
        self._active_stage_focus_class = _fc_val
        self._active_stage_focus_tiles = (
            _ft_raw if (isinstance(_ft_raw, torch.Tensor) and _ft_raw.device == self.device and _ft_raw.dtype == torch.bool)
            else (_ft_raw.to(device=self.device, dtype=torch.bool, non_blocking=True) if isinstance(_ft_raw, torch.Tensor) else None)
        )
        self._active_known_classes = (
            known if (known.device == self.device and known.dtype == torch.bool)
            else known.to(device=self.device, dtype=torch.bool, non_blocking=True)
        )
        self._active_absent_classes = (
            (
                absent if (absent.device == self.device and absent.dtype == torch.bool)
                else absent.to(device=self.device, dtype=torch.bool, non_blocking=True)
            )
            if isinstance(absent, torch.Tensor) else None
        )
        self._has_nonunit_negative_weights = has_nonunit_neg
        self._active_negative_weights = (
            (
                neg_weights if (neg_weights.device == self.device and neg_weights.dtype == torch.float32)
                else neg_weights.to(device=self.device, dtype=torch.float32, non_blocking=True)
            )
            if (has_nonunit_neg and isinstance(neg_weights, torch.Tensor)) else None
        )
        try:
            dev_type = self.device.type if hasattr(self.device, "type") else str(self.device)
            with _disable_amp_autocast(dev_type):
                preds_fp32 = _cast_floating_tensors_fp32(preds)
                loss_total, loss_items = super().loss(preds_fp32, batch)
                if isinstance(loss_items, torch.Tensor):
                    # Asynchronous GPU-native NaN/Inf sanitization (0 CUDA stream syncs) so Ultralytics tloss never latches NaN.
                    loss_items = torch.nan_to_num(loss_items.detach(), nan=0.0, posinf=0.0, neginf=0.0)
                return loss_total, loss_items
        finally:
            self._mining_allowed = None
            self._active_known_classes = None
            self._active_absent_classes = None
            self._active_negative_weights = None
            self._has_nonunit_negative_weights = False
            self._active_stage_focus_class = None
            self._active_stage_focus_tiles = None


class FolderMaskedE2ELoss(E2ELoss):
    """E2ELoss wrapper that records separate one2many and one2one loss telemetry on the base model."""

    def __init__(self, model: torch.nn.Module, loss_cls: Any = FolderMaskedOBBLoss):
        super().__init__(model, loss_cls)
        self._base_model_ref = weakref.ref(unwrap_model(model))
        self._o2m_nonfinite_count: int = 0
        self._o2o_nonfinite_count: int = 0
        self._telemetry_call_count: int = 0
        self._telemetry_sample_interval: int = 25

    def __call__(self, preds: Any, batch: dict[str, Any]):
        # HR-60-E2E-VAL-TUPLE: In model.eval() (epoch & final validation), Ultralytics OBB26 E2E head returns
        # a 2-tuple (decoded_preds, {"one2many": ..., "one2one": ...}); unwrap raw branch dict like E2ELoss.__call__.
        raw_preds = (
            preds[1]
            if (isinstance(preds, (tuple, list)) and len(preds) >= 2 and isinstance(preds[1], dict))
            else (
                preds[0]
                if (isinstance(preds, (tuple, list)) and len(preds) == 1 and isinstance(preds[0], dict))
                else preds
            )
        )
        if not isinstance(raw_preds, dict):
            return super().__call__(preds, batch)
        loss_o2m, items_o2m = self.one2many.loss(raw_preds["one2many"], batch)
        loss_o2o, items_o2o = self.one2one.loss(raw_preds["one2one"], batch)
        self._telemetry_call_count = getattr(self, "_telemetry_call_count", 0) + 1
        self._telemetry_sample_interval = getattr(self, "_telemetry_sample_interval", 25)
        base = self._base_model_ref() if callable(self._base_model_ref) else None
        should_sample = (
            self._telemetry_call_count == 1
            or (self._telemetry_call_count % self._telemetry_sample_interval) == 0
        )
        if base is not None and should_sample:
            try:
                # Copy the sampled loss vectors once and check finiteness on the host.
                # Avoid two extra device synchronizations for scalar status flags.
                if isinstance(items_o2m, torch.Tensor) and isinstance(items_o2o, torch.Tensor):
                    many, one = torch.stack((items_o2m.detach(), items_o2o.detach())).reshape(2, -1).tolist()
                else:
                    many = items_o2m.detach().flatten().tolist() if isinstance(items_o2m, torch.Tensor) else []
                    one = items_o2o.detach().flatten().tolist() if isinstance(items_o2o, torch.Tensor) else []
                o2m_ok = all(map(math.isfinite, many))
                o2o_ok = all(map(math.isfinite, one))
                if not o2m_ok:
                    self._o2m_nonfinite_count += 1
                if not o2o_ok:
                    self._o2o_nonfinite_count += 1
                base._last_branch_loss_telemetry = {
                    "sampled_call": int(self._telemetry_call_count),
                    "sample_interval": int(self._telemetry_sample_interval),
                    "o2m_weight": float(self.o2m),
                    "o2o_weight": float(self.o2o),
                    "one2many": [v if math.isfinite(v) else 0.0 for v in many],
                    "one2one": [v if math.isfinite(v) else 0.0 for v in one],
                    "one2many_nonfinite_batches": int(self._o2m_nonfinite_count),
                    "one2one_nonfinite_batches": int(self._o2o_nonfinite_count),
                }
            except Exception:
                logging.getLogger(__name__).debug("Branch loss telemetry capture skipped", exc_info=True)
        return (loss_o2m * self.o2m + loss_o2o * self.o2o), items_o2o


def _build_masked_obb_criterion(model: torch.nn.Module):
    """Build the exact YOLO26 OBB E2E criterion with masked BCE and branch telemetry in both branches."""
    return FolderMaskedE2ELoss(model, FolderMaskedOBBLoss)


class FolderMaskedOBBModel(OBBModel):
    """Pickle-safe YOLO26 OBB model that creates the custom loss after device placement."""

    def init_criterion(self):
        # Ultralytics calls this lazily during the first loss pass, after moving the model to CUDA/CPU.
        return _build_masked_obb_criterion(self)


def _class_output_convolutions(model: torch.nn.Module) -> list[nn.Conv2d]:
    """Return every per-class final projection in cv3 and one2one_cv3."""
    native = unwrap_model(model)
    if hasattr(native, "student_model"):
        native = native.student_model
    head = native.model[-1]
    class_count = int(getattr(head, "nc", 0))
    modules: list[nn.Conv2d] = []
    for branch_name in ("cv3", "one2one_cv3"):
        branch = getattr(head, branch_name, None)
        if branch is None:
            continue
        for scale_head in branch:
            candidate = scale_head[-1]
            if isinstance(candidate, nn.Conv2d) and candidate.out_channels == class_count:
                modules.append(candidate)
    # YOLO26-OBB uses a three-scale E2E head: 3 cv3 + 3 one2one_cv3 projections.
    if len(modules) != 6:
        raise RuntimeError(
            "Unexpected YOLO26-OBB classification head layout. Expected six final class projections "
            f"(cv3 and one2one_cv3 across three scales), found {len(modules)}."
        )
    return modules


class _FolderMaskFormat(Format):
    """Keep the image's folder-level active-class vector in each returned sample."""

    def apply_instances(self, labels: dict[str, Any], params: dict[str, Any] | None = None):
        known = labels.get("known_classes")
        if known is None:
            raise RuntimeError("A source image has no folder-level known_classes metadata")
        absent = labels.get("confirmed_absent_classes")
        neg_w_val = float(labels.get("negative_bce_weight", 1.0) or 1.0)
        labels = super().apply_instances(labels, params)
        known_t = torch.as_tensor(np.asarray(known, dtype=np.bool_), dtype=torch.bool)
        labels["known_classes"] = known_t
        if absent is not None:
            labels["confirmed_absent_classes"] = torch.as_tensor(
                np.asarray(absent, dtype=np.bool_), dtype=torch.bool
            )
        else:
            labels["confirmed_absent_classes"] = torch.zeros_like(known_t)
        labels["negative_bce_weight"] = torch.tensor(neg_w_val, dtype=torch.float32)
        return labels


class _CompatibleMosaic(Mosaic):
    """Only combine source images whose source-folder class masks are identical."""

    def _compatible(self) -> list[int]:
        return self.dataset.compatible_indices_for_current_sample()

    def __call__(self, labels: dict[str, Any]) -> dict[str, Any]:
        if len(self._compatible()) < self.n:
            return labels
        return super().__call__(labels)

    def get_indexes(self):
        candidates = self._compatible()
        if not candidates:
            return []
        if self.buffer_enabled:
            # Check only buffered samples instead of rebuilding a potentially large group set.
            group_id = self.dataset._current_group_id
            buffered = [
                index for index in self.dataset.buffer
                if self.dataset.labels[index].get("supervision_group") == group_id
            ]
            candidates = buffered or candidates
        return random.choices(candidates, k=self.n - 1)


class _CompatiblePairSource:
    """Share same-supervision-group source selection across mix augmentations."""

    def get_indexes(self):
        candidates = self.dataset.compatible_indices_for_current_sample()
        return random.choice(candidates) if candidates else []


class _CompatiblePairAugmentation(_CompatiblePairSource):
    """Skip pairwise transforms when fewer than two compatible samples exist."""

    def __call__(self, labels: dict[str, Any]) -> dict[str, Any]:
        if len(self.dataset.compatible_indices_for_current_sample()) < 2:
            return labels
        return super().__call__(labels)


class _CompatibleMixUp(_CompatiblePairAugmentation, MixUp):
    """Keep both MixUp sources in the same active-class mask group."""


class _CompatibleCutMix(_CompatiblePairAugmentation, CutMix):
    """Keep both CutMix sources in the same active-class mask group."""


class _CompatibleCopyPaste(_CompatiblePairSource, CopyPaste):
    """Constrain MixUp-mode Copy-Paste while retaining independent flip mode."""

    def __call__(self, labels: dict[str, Any]) -> dict[str, Any]:
        if self.mode == "mixup" and len(self.dataset.compatible_indices_for_current_sample()) < 2:
            return labels
        return super().__call__(labels)


class FolderMaskYOLODataset(YOLODataset):
    """YOLO OBB dataset with manifest-attached folder masks and compatible mix augmentation."""

    def __init__(self, *args, **kwargs):
        manifest_path = kwargs.pop("supervision_manifest", None)
        if not manifest_path:
            manifest_path = (kwargs.get("data") or {}).get("supervision_manifest")
        if not manifest_path or not Path(str(manifest_path)).is_file():
            raise RuntimeError(
                "Folder-level supervision manifest is missing. Prepare the dataset through Train → "
                "Scan & prepare before starting training."
            )
        try:
            from .supervision import load_manifest_file
            canonical_names = [str(item["name"]) for item in canonical_class_entries()]
            self.supervision_manifest = load_manifest_file(manifest_path, expected_names=canonical_names)
        except Exception as exc:
            raise RuntimeError(f"Cannot read valid supervision manifest {manifest_path}: {exc}") from exc
        self.image_groups = self.supervision_manifest["image_groups"]
        self.group_masks = self.supervision_manifest["group_masks"]
        self.group_absent_masks = self.supervision_manifest.get("group_absent_masks") or {}
        self.group_negative_weights = self.supervision_manifest.get("group_negative_weights") or {}
        raw_sfc = self.supervision_manifest.get("stage_focus_class")
        self.stage_focus_class: int | None = int(raw_sfc) if (raw_sfc is not None and not isinstance(raw_sfc, bool)) else None
        self.stage_focus_groups: set[str] = {str(g) for g in (self.supervision_manifest.get("stage_focus_groups") or [])}
        self._current_group_id: str | None = None
        self._indices_by_group: dict[str, list[int]] = {}
        super().__init__(*args, **kwargs)
        for index, label in enumerate(self.labels):
            group_id = label.get("supervision_group")
            if not group_id:
                raise RuntimeError(f"Image has no supervision group: {label.get('im_file')}")
            self._indices_by_group.setdefault(group_id, []).append(index)
        self.supervision_manifest = {"class_count": self.supervision_manifest.get("class_count")}
        self.image_groups = {}

    def get_labels(self):
        labels = super().get_labels()
        class_count = int(self.data.get("nc", len(self.data.get("names", []))))
        if int(self.supervision_manifest.get("class_count", -1)) != class_count:
            raise RuntimeError(
                "Supervision manifest class count does not match the dataset YAML; re-scan and prepare the dataset."
            )
        masks_by_group: dict[str, np.ndarray] = {}
        absent_by_group: dict[str, np.ndarray] = {}
        for label in labels:
            image_path = label.get("im_file")
            group_id = self.image_groups.get(_path_key(image_path))
            if not group_id:
                raise RuntimeError(
                    f"No folder-level class mask is registered for image {image_path}. "
                    "Re-scan and prepare the dataset before training."
                )
            active = self.group_masks.get(group_id)
            if not isinstance(active, list) or not active:
                raise RuntimeError(f"Supervision group {group_id!r} has no active classes")
            mask = masks_by_group.get(group_id)
            if mask is None:
                # Build each group's mask once; keep per-image arrays independent for transforms.
                mask = np.zeros(class_count, dtype=np.bool_)
                for class_index in active:
                    index = int(class_index)
                    if not 0 <= index < class_count:
                        raise RuntimeError(f"Invalid class index {index} in supervision group {group_id}")
                    mask[index] = True
                masks_by_group[group_id] = mask
            absent_mask = absent_by_group.get(group_id)
            if absent_mask is None:
                absent_mask = np.zeros(class_count, dtype=np.bool_)
                for absent_idx in self.group_absent_masks.get(group_id) or []:
                    idx_int = int(absent_idx)
                    if 0 <= idx_int < class_count:
                        absent_mask[idx_int] = True
                absent_by_group[group_id] = absent_mask
            targets = np.asarray(label.get("cls", []), dtype=np.float64).reshape(-1)
            if not np.isfinite(targets).all() or np.any(targets != np.floor(targets)) or np.any((targets < 0) | (targets >= class_count)):
                raise RuntimeError(f"Invalid class index in {image_path}")
            indices = targets.astype(np.int64)
            if indices.size > 0 and (not mask[indices].all() or absent_mask[indices].any()):
                raise RuntimeError(f"Positive label contradicts supervision for {image_path}. Re-scan this dataset.")
            is_focus_grp = bool(self.stage_focus_class is not None and group_id in self.stage_focus_groups)
            if is_focus_grp:
                # HR-87-STAGE-FOCUS-ISOLATION-AND-LOSS-MASK: Enforce strict focus-only mask on focus tiles.
                strict_mask = np.zeros(class_count, dtype=np.bool_)
                strict_mask[int(self.stage_focus_class)] = True
                if indices.size > 0 and not strict_mask[indices].all():
                    raise RuntimeError(
                        f"Cross-class label leakage detected on focus tile {image_path}: "
                        f"expected only class {self.stage_focus_class}, found {sorted(set(indices.tolist()))}."
                    )
                mask_to_attach = strict_mask
                absent_to_attach = np.zeros(class_count, dtype=np.bool_)
            else:
                mask_to_attach = mask.copy()
                absent_to_attach = absent_mask.copy()
            label["known_classes"] = mask_to_attach
            label["confirmed_absent_classes"] = absent_to_attach
            label["negative_bce_weight"] = float(self.group_negative_weights.get(group_id, 1.0) or 1.0)
            label["stage_focus_tile"] = is_focus_grp
            label["stage_focus_class"] = (-1 if self.stage_focus_class is None else int(self.stage_focus_class))
            label["supervision_group"] = group_id
        return labels

    def __getitem__(self, index: int) -> dict[str, Any]:
        """Set the primary sample's group while its transforms request compatible partners."""
        self._current_group_id = self.labels[index].get("supervision_group")
        try:
            sample = self.transforms(self.get_image_and_label(index))
            # Unscoped legacy penalties may come from an incomplete issue file.
            # Keep their original loss but never amplify them by online mining.
            sample["mining_allowed"] = torch.tensor(self._current_group_id != "hard_negative_2x")
            sample["stage_focus_tile"] = torch.tensor(
                bool(self.stage_focus_class is not None and self._current_group_id in self.stage_focus_groups),
                dtype=torch.bool,
            )
            sample["stage_focus_class"] = torch.tensor(
                (-1 if self.stage_focus_class is None else int(self.stage_focus_class)),
                dtype=torch.long,
            )
            return sample
        finally:
            self._current_group_id = None

    def get_image_and_label(self, index: int, full: bool = False):
        # Secondary images loaded by Mosaic/MixUp/CutMix must not overwrite the primary
        # sample's active group; __getitem__ owns that context for the transform call.
        label = super().get_image_and_label(index, full)
        label.pop("supervision_group", None)
        return label

    def compatible_indices_for_current_sample(self) -> list[int]:
        """Return indices sharing the mask of the primary sample currently being transformed."""
        if self._current_group_id is None:
            return []
        return self._indices_by_group.get(self._current_group_id, [])

    def build_transforms(self, hyp):
        if not self.augment:
            transforms = Compose([LetterBox(new_shape=self.imgsz, scaleup=False)])
        else:
            hyp.mosaic = hyp.mosaic if self.augment and not self.rect else 0.0
            hyp.mixup = hyp.mixup if self.augment and not self.rect else 0.0
            hyp.cutmix = hyp.cutmix if self.augment and not self.rect else 0.0
            mosaic = _CompatibleMosaic(self, imgsz=self.imgsz, p=hyp.mosaic)
            affine = RandomPerspective(
                degrees=hyp.degrees, translate=hyp.translate, scale=hyp.scale,
                shear=hyp.shear, perspective=hyp.perspective,
                size=(self.imgsz, self.imgsz), preserve_obb=self.use_obb,
            )
            pre_transform = Compose([mosaic, affine])
            if hyp.copy_paste_mode == "flip":
                pre_transform.insert(1, CopyPaste(self, p=hyp.copy_paste, mode=hyp.copy_paste_mode))
            else:
                copy_paste_pre = Compose([_CompatibleMosaic(self, imgsz=self.imgsz, p=hyp.mosaic), affine])
                pre_transform.append(
                    _CompatibleCopyPaste(
                        self, pre_transform=copy_paste_pre,
                        p=hyp.copy_paste, mode=hyp.copy_paste_mode,
                    )
                )
            flip_idx = self.data.get("flip_idx", [])
            if self.use_keypoints:
                kpt_shape = self.data.get("kpt_shape", None)
                if not flip_idx and (hyp.fliplr > 0.0 or hyp.flipud > 0.0):
                    hyp.fliplr = hyp.flipud = 0.0
                elif flip_idx and len(flip_idx) != kpt_shape[0]:
                    raise ValueError(
                        f"data.yaml flip_idx={flip_idx} length must equal kpt_shape[0]={kpt_shape[0]}"
                    )
            transforms = Compose([
                pre_transform,
                _CompatibleMixUp(self, pre_transform=pre_transform, p=hyp.mixup),
                _CompatibleCutMix(self, pre_transform=pre_transform, p=hyp.cutmix),
                Albumentations(p=1.0, transforms=getattr(hyp, "augmentations", None), flip_idx=flip_idx),
                RandomHSV(hgain=hyp.hsv_h, sgain=hyp.hsv_s, vgain=hyp.hsv_v),
                RandomFlip(direction="vertical", p=hyp.flipud, flip_idx=flip_idx),
                RandomFlip(direction="horizontal", p=hyp.fliplr, flip_idx=flip_idx),
            ])
        transforms.append(_FolderMaskFormat(
            bbox_format="xywh", normalize=True,
            return_mask=self.use_segments, return_keypoint=self.use_keypoints,
            return_obb=self.use_obb, batch_idx=True,
            mask_ratio=hyp.mask_ratio, mask_overlap=hyp.overlap_mask and self.augment,
            bgr=hyp.bgr if self.augment else 0.0,
        ))
        return transforms

    @staticmethod
    def collate_fn(batch: list[dict]) -> dict:
        packed = YOLODataset.collate_fn(batch)
        for mask_key in ("known_classes", "confirmed_absent_classes", "negative_bce_weight", "mining_allowed"):
            masks = packed.get(mask_key)
            if masks is not None and not isinstance(masks, torch.Tensor):
                packed[mask_key] = torch.stack(list(masks), dim=0)
        return packed


class FolderMaskOBBValidator(OBBValidator):
    """Ignore predicted classes that are unknown in the validation image's source folder while auditing filtered counts."""

    def init_metrics(self, model):
        self._val_mask_raw_preds: int = 0
        self._val_mask_filtered_preds: int = 0
        self._val_mask_filtered_by_cls: dict[int, int] = {}
        self._last_val_mask_filter_summary: dict[str, Any] = {}
        return super().init_metrics(model)

    def update_metrics(self, preds, batch):
        known_batch = batch.get("known_classes")
        if known_batch is None:
            raise RuntimeError("Validation batch has no known_classes tensor")
        if not preds:
            return super().update_metrics(preds, batch)
        if not hasattr(self, "_val_mask_raw_preds"):
            self._val_mask_raw_preds = 0
            self._val_mask_filtered_preds = 0
            self._val_mask_filtered_by_cls = {}
        target_device = preds[0]["cls"].device if isinstance(preds[0], dict) and "cls" in preds[0] else None
        known_dev = (
            known_batch.to(device=target_device, dtype=torch.bool, non_blocking=True)
            if target_device is not None
            else known_batch.to(dtype=torch.bool)
        )
        num_cls = int(known_dev.shape[-1])
        all_known_flags = known_dev.all(dim=-1).tolist()
        filtered = []
        for sample_index, prediction in enumerate(preds):
            cls_t = prediction["cls"]
            n_det = int(cls_t.shape[0])
            self._val_mask_raw_preds += n_det
            if n_det == 0 or all_known_flags[sample_index]:
                filtered.append(prediction)
                continue
            active = known_dev[sample_index]
            if active.device != cls_t.device:
                active = active.to(device=cls_t.device)
            classes = cls_t.long()
            valid = (classes >= 0) & (classes < num_cls)
            keep = torch.zeros_like(valid)
            if valid.any():
                keep[valid] = active[classes[valid]]
            if keep.all():
                filtered.append(prediction)
                continue
            dropped_cls_list = classes[~keep].detach().cpu().tolist()
            if dropped_cls_list:
                self._val_mask_filtered_preds += len(dropped_cls_list)
                for cid in dropped_cls_list:
                    cid_i = int(cid)
                    self._val_mask_filtered_by_cls[cid_i] = self._val_mask_filtered_by_cls.get(cid_i, 0) + 1
            record = dict(prediction)
            for key, value in record.items():
                if isinstance(value, torch.Tensor) and value.ndim > 0 and value.shape[0] == n_det:
                    record[key] = value[keep]
            filtered.append(record)
        return super().update_metrics(filtered, batch)

    def finalize_metrics(self, *args, **kwargs):
        res = super().finalize_metrics(*args, **kwargs)
        raw_total = int(getattr(self, "_val_mask_raw_preds", 0) or 0)
        filt_total = int(getattr(self, "_val_mask_filtered_preds", 0) or 0)
        by_cls = dict(getattr(self, "_val_mask_filtered_by_cls", {}) or {})
        ratio = (float(filt_total) / float(raw_total)) if raw_total > 0 else 0.0
        top_cls = sorted(by_cls.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
        self._last_val_mask_filter_summary = {
            "raw_predictions": raw_total,
            "filtered_unknown_class_predictions": filt_total,
            "filtered_ratio": round(ratio, 4),
            "top_filtered_classes": [{"class_index": k, "count": v} for k, v in top_cls],
        }
        if filt_total > 0:
            top_str = ", ".join(f"cls {k}:{v}" for k, v in top_cls[:5])
            LOGGER.info(
                "HR-88-VAL-MASK-AUDIT: FolderMaskOBBValidator excluded %d/%d (%.1f%%) unknown-folder-class predictions "
                "(top: %s). Validate on a fully-labeled holdout site to measure unmasked cross-class precision.",
                filt_total,
                raw_total,
                ratio * 100.0,
                top_str,
            )
        return res


class PerBatchOneCycleController:
    """Exact Leslie Smith / PyTorch OneCycleLR cosine per-batch controller safe for Ultralytics trainers.

    Updates optimizer param_groups directly on every applied optimizer_step() while clamping safely
    at total_steps - 1 (never raising ValueError on extra batches or accumulation rounding).
    """

    def __init__(
        self,
        optimizer: Any,
        *,
        total_steps: int,
        pct_start: float = 0.25,
        div_factor: float = 10.0,
        final_div_factor: float = 100.0,
        cycle_momentum: bool = True,
        base_momentum: float = 0.85,
        max_momentum: float = 0.95,
    ) -> None:
        self.optimizer = optimizer
        self.total_steps = max(2, int(total_steps))
        self.pct_start = max(0.05, min(0.50, float(pct_start)))
        self.div_factor = max(1.0, float(div_factor))
        self.final_div_factor = max(1.0, float(final_div_factor))
        self.cycle_momentum = bool(cycle_momentum)
        self.base_momentum = float(base_momentum)
        self.max_momentum = float(max_momentum)
        self._step_up = max(1.0, float(self.pct_start * self.total_steps) - 1.0)
        self._max_step = float(self.total_steps - 1)
        self.max_lrs: list[float] = [float(pg.get("initial_lr", pg.get("lr", 1e-3))) for pg in optimizer.param_groups]
        self.initial_lrs: list[float] = [lr / self.div_factor for lr in self.max_lrs]
        self.min_lrs: list[float] = [ilr / self.final_div_factor for ilr in self.initial_lrs]
        self.step_count: int = 0
        self._apply_step(0)

    @staticmethod
    def _anneal_cos(start: float, end: float, pct: float) -> float:
        p = max(0.0, min(1.0, float(pct)))
        return end + (start - end) / 2.0 * (math.cos(math.pi * p) + 1.0)

    def lr_at(self, step_num: int, group_index: int) -> float:
        s = float(max(0, min(int(step_num), self.total_steps - 1)))
        if s <= self._step_up:
            pct = s / self._step_up if self._step_up > 0.0 else 1.0
            return self._anneal_cos(self.initial_lrs[group_index], self.max_lrs[group_index], pct)
        denom = max(1.0, self._max_step - self._step_up)
        pct = (s - self._step_up) / denom
        return self._anneal_cos(self.max_lrs[group_index], self.min_lrs[group_index], pct)

    def momentum_at(self, step_num: int) -> float:
        s = float(max(0, min(int(step_num), self.total_steps - 1)))
        if s <= self._step_up:
            pct = s / self._step_up if self._step_up > 0.0 else 1.0
            return self._anneal_cos(self.max_momentum, self.base_momentum, pct)
        denom = max(1.0, self._max_step - self._step_up)
        pct = (s - self._step_up) / denom
        return self._anneal_cos(self.base_momentum, self.max_momentum, pct)

    def _apply_step(self, step_num: int) -> list[float]:
        clamped = max(0, min(int(step_num), self.total_steps - 1))
        mom = self.momentum_at(clamped) if self.cycle_momentum else None
        applied: list[float] = []
        for idx, pg in enumerate(self.optimizer.param_groups):
            lr_val = self.lr_at(clamped, idx)
            pg["lr"] = lr_val
            applied.append(lr_val)
            if mom is not None:
                if "betas" in pg and isinstance(pg["betas"], tuple) and len(pg["betas"]) == 2:
                    pg["betas"] = (mom, pg["betas"][1])
                elif "momentum" in pg:
                    pg["momentum"] = mom
        return applied

    def fast_forward(self, step_num: int) -> list[float]:
        self.step_count = max(0, min(int(step_num), self.total_steps - 1))
        return self._apply_step(self.step_count)

    def step(self) -> list[float]:
        self.step_count = min(self.step_count + 1, self.total_steps - 1)
        return self._apply_step(self.step_count)

    def get_last_lr(self) -> list[float]:
        return [float(pg.get("lr", 0.0)) for pg in self.optimizer.param_groups]

    def state_dict(self) -> dict[str, Any]:
        return {
            "step_count": int(self.step_count),
            "total_steps": int(self.total_steps),
            "pct_start": float(self.pct_start),
            "div_factor": float(self.div_factor),
            "final_div_factor": float(self.final_div_factor),
            "max_lrs": list(self.max_lrs),
        }

    def load_state_dict(self, state: dict[str, Any]) -> None:
        if isinstance(state, dict) and "step_count" in state:
            self.fast_forward(int(state["step_count"]))


class _UltralyticsEpochNoOpScheduler:
    """Epoch-level scheduler shim so Ultralytics' epoch-end step()/last_epoch never overwrite per-batch OneCycleLR."""

    def __init__(self, optimizer: Any, controller: PerBatchOneCycleController) -> None:
        self.optimizer = optimizer
        self.controller = controller
        self.last_epoch: int = -1

    def step(self, epoch: int | None = None) -> None:
        if epoch is not None:
            self.last_epoch = int(epoch)
        else:
            self.last_epoch += 1

    def get_last_lr(self) -> list[float]:
        return self.controller.get_last_lr()

    def state_dict(self) -> dict[str, Any]:
        return {"last_epoch": int(self.last_epoch), "one_cycle": self.controller.state_dict()}

    def load_state_dict(self, state_dict: dict[str, Any]) -> None:
        if isinstance(state_dict, dict):
            if "last_epoch" in state_dict:
                self.last_epoch = int(state_dict["last_epoch"])
            if isinstance(state_dict.get("one_cycle"), dict):
                self.controller.load_state_dict(state_dict["one_cycle"])


class FolderMaskOBBTrainer(OBBTrainer):
    """YOLO26 OBB trainer with folder masks, compatible augmentation and per-step row protection."""

    def __init__(self, *args, **kwargs):
        self._step_active_classes: torch.Tensor | None = None
        self._step_epoch: int | None = None
        self._skipped_nonfinite_steps: int = 0
        self._one_cycle_ctrl: PerBatchOneCycleController | None = None
        self._one_cycle_steps_per_epoch: int = 1
        self._one_cycle_resume_synced: bool = False
        super().__init__(*args, **kwargs)

    def get_dataloader(self, dataset_path: str, batch_size: int = 16, rank: int = 0, mode: str = "train"):
        """Use RAM-aware prefetching and Windows file_system sharing strategy without mutating seed/TF32 precision."""
        import os as _os
        if _os.name == "nt" and torch is not None:
            try:
                strategies = torch.multiprocessing.get_all_sharing_strategies()
                if "file_system" in strategies:
                    torch.multiprocessing.set_sharing_strategy("file_system")
            except Exception as _mp_exc:
                logging.getLogger(__name__).debug("Windows file_system sharing strategy hint skipped: %s", _mp_exc)
        orig_workers = getattr(self.args, "workers", None)
        # Cap Windows validation workers safely at 2 (prevents Ultralytics' workers*2=8 spawn storm while doubling val throughput vs 1).
        if _os.name == "nt" and mode != "train" and isinstance(orig_workers, int) and orig_workers > 2:
            self.args.workers = 2
        try:
            loader = super().get_dataloader(dataset_path, batch_size=batch_size, rank=rank, mode=mode)
        finally:
            if orig_workers is not None and getattr(self.args, "workers", None) != orig_workers:
                self.args.workers = orig_workers
        prefetch_factor = configure_dataloader_prefetch(
            loader,
            image_size=getattr(self.args, "imgsz", 640),
            available_memory_bytes=available_host_memory_bytes(),
            # Both persistent loaders can retain queued batches during validation.
            shared_loader_count=2,
        )
        if _os.name == "nt" and prefetch_factor is not None and prefetch_factor > 2:
            prefetch_factor = 2
            setattr(loader, "prefetch_factor", 2)
        if prefetch_factor is not None:
            LOGGER.info(
                "%s DataLoader: workers=%d, RAM-aware prefetch_factor=%d per worker",
                mode,
                int(loader.num_workers), prefetch_factor,
            )
        return loader

    def _build_train_pipeline(self):
        """Discard partial active-class state whenever Ultralytics rebuilds a loader (including OOM retry)."""
        self._step_active_classes = None
        self._step_epoch = None
        return super()._build_train_pipeline()

    def build_dataset(self, img_path: str, mode: str = "train", batch: int | None = None):
        if self.args.single_cls:
            raise RuntimeError("Single-class mode is incompatible with the 41-class folder-supervision workflow.")
        if self.args.classes not in (None, []):
            raise RuntimeError("Class-subset training is disabled; all 41 configured classes must retain their stable indices.")
        stride = max(int(unwrap_model(self.model).stride.max()), 32)
        fraction = 1.0 if self.data.get("complete") else get_split_fraction(
            self.args.fraction, "train" if mode == "train" else getattr(self.args, "split", "val")
        )
        eff_cache = self.args.cache or None
        if os.name == "nt" and str(eff_cache).strip().lower() in {"disk", "true"}:
            import logging
            logging.getLogger(__name__).info(
                "Windows NTFS training safety: overriding cache=%r to False to prevent concurrent .npy WinError 5 lock failures on oversampled tiles.",
                eff_cache,
            )
            eff_cache = False
        return FolderMaskYOLODataset(
            img_path=img_path,
            imgsz=self.args.imgsz,
            batch_size=batch or self.args.batch,
            augment=mode == "train",
            hyp=self.args,
            rect=self.args.rect or mode == "val",
            cache=eff_cache,
            single_cls=self.args.single_cls or False,
            stride=stride,
            pad=0.0 if mode == "train" else 0.5,
            prefix=colorstr(f"{mode}: "),
            task="obb",
            classes=self.args.classes,
            data=self.data,
            fraction=fraction,
            tile=getattr(self.args, "tile", False),
            supervision_manifest=folder_supervision_manifest_path(self.args.data),
        )

    def build_optimizer(self, model, name="auto", lr=0.001, momentum=0.9, decay=1e-5, iterations=1e5):
        """Delegate the selected optimizer to pinned Ultralytics and upgrade CUDA AdamW to fused=True safely."""
        opt = super().build_optimizer(
            model=model, name=name, lr=lr, momentum=momentum, decay=decay, iterations=iterations
        )
        # HR-83-ZERO-RISK-GPU-OPTIM: Single-kernel fused CUDA AdamW (zero accuracy change, faster step).
        if isinstance(opt, torch.optim.AdamW):
            try:
                all_cuda_fp = True
                has_params = False
                for pg in opt.param_groups:
                    for p in pg.get("params", ()):
                        has_params = True
                        if not (isinstance(p, torch.Tensor) and p.is_cuda and p.is_floating_point()):
                            all_cuda_fp = False
                            break
                    if not all_cuda_fp:
                        break
                if has_params and all_cuda_fp:
                    rebuilt_groups = []
                    for pg in opt.param_groups:
                        g_copy = {k: v for k, v in pg.items() if k not in ("fused", "foreach", "capturable")}
                        rebuilt_groups.append(g_copy)
                    fused_opt = torch.optim.AdamW(rebuilt_groups, fused=True)
                    for dst_g, src_g in zip(fused_opt.param_groups, opt.param_groups):
                        if "initial_lr" in src_g:
                            dst_g["initial_lr"] = src_g["initial_lr"]
                    LOGGER.info("Using fused=True CUDA AdamW optimizer for faster step throughput.")
                    return fused_opt
            except (RuntimeError, TypeError, ValueError):
                logging.getLogger(__name__).debug("Fused CUDA AdamW unavailable; keeping standard AdamW", exc_info=True)
        return opt

    def _setup_scheduler(self):
        """Initialize Ultralytics scheduler or opt-in per-batch OneCycleLR without breaking Ultralytics logging."""
        super()._setup_scheduler()
        base_m = unwrap_model(self.model) if getattr(self, "model", None) is not None else None
        opts = _resolve_model_training_options(base_m)
        use_one_cycle = bool(opts.get("one_cycle_lr", False)) or bool(getattr(base_m, "_one_cycle_lr", False))
        if not use_one_cycle or getattr(self, "optimizer", None) is None:
            self._one_cycle_ctrl = None
            return
        pct_start = float(
            opts.get("one_cycle_pct_start", getattr(base_m, "_one_cycle_pct_start", 0.25)) or 0.25
        )
        nb = 1
        tl = getattr(self, "train_loader", None)
        if tl is not None:
            try:
                nb = max(1, int(len(tl)))
            except Exception:
                nb = 1
        accum = max(1, int(getattr(self, "accumulate", 1) or 1))
        steps_per_ep = max(1, int(math.ceil(nb / accum)))
        tot_epochs = max(1, int(getattr(self, "epochs", getattr(getattr(self, "args", None), "epochs", 1)) or 1))
        total_steps = max(2, steps_per_ep * tot_epochs)
        # Ensure each param group preserves its initial_lr before OneCycleLR overwrites group['lr'].
        for pg in self.optimizer.param_groups:
            if "initial_lr" not in pg:
                pg["initial_lr"] = float(pg.get("lr", 1e-3))
        self._one_cycle_steps_per_epoch = steps_per_ep
        self._one_cycle_resume_synced = False
        self._one_cycle_ctrl = PerBatchOneCycleController(
            self.optimizer,
            total_steps=total_steps,
            pct_start=pct_start,
            div_factor=10.0,
            final_div_factor=100.0,
            cycle_momentum=True,
        )
        # Disable Ultralytics' linear warmup override (OneCycleLR provides its own smooth cosine ramp-up)
        # and install an epoch no-op shim so Ultralytics' epoch-end scheduler.step() never overwrites per-batch LRs.
        if getattr(self, "args", None) is not None and hasattr(self.args, "warmup_epochs"):
            self.args.warmup_epochs = 0.0
        self.lf = lambda _epoch: 1.0
        self.scheduler = _UltralyticsEpochNoOpScheduler(self.optimizer, self._one_cycle_ctrl)
        LOGGER.info(
            "OneCycleLR per-batch scheduler active: total_steps=%d (%d steps/ep x %d ep), pct_start=%.2f, peak_lr=%s",
            total_steps,
            steps_per_ep,
            tot_epochs,
            self._one_cycle_ctrl.pct_start,
            [round(v, 6) for v in self._one_cycle_ctrl.max_lrs],
        )

    def get_model(self, cfg=None, weights=None, verbose=True):
        # Use a module-level model subclass so the custom criterion factory is stable across
        # Windows spawn workers and PyTorch checkpoint serialization.
        model = self.set_model_names_for_load(
            FolderMaskedOBBModel(
                cfg, nc=self.data["nc"], ch=self.data["channels"], verbose=verbose and RANK == -1
            )
        )
        opts = _resolve_model_training_options(model)
        ckpt_obj = weights.get("model") if isinstance(weights, dict) else weights
        ckpt_layers = getattr(ckpt_obj, "model", None) if ckpt_obj is not None else None
        ckpt_has_se = bool(
            (isinstance(getattr(ckpt_obj, "yaml", None), dict) and ckpt_obj.yaml.get("se_attention"))
            or (ckpt_layers is not None and len(ckpt_layers) > 0 and hasattr(ckpt_layers[-1], "se_blocks"))
        )
        se_enabled = bool(opts.get("se_attention", False)) or ckpt_has_se
        if not se_enabled and isinstance(getattr(model, "yaml", None), dict):
            se_enabled = bool(model.yaml.get("se_attention", False))
        if se_enabled:
            from .yolo26_obb import attach_se_attention_to_nn_model
            attach_se_attention_to_nn_model(model)
        model._nwd_loss_weight = 0.25 if opts.get("nwd_loss", False) else 0.0
        names = self.data.get("names", {})
        entries = names.items() if isinstance(names, dict) else enumerate(names)
        model._hotspot_index = next(
            (int(i) for i, name in entries if str(name).strip().casefold() == "hotspot"), None
        ) if opts.get("hotspot_mining", False) else None
        model._incomplete_label_ignore = bool(opts.get("incomplete_label_ignore", False))
        model._freeze_bn_stats = bool(opts.get("freeze_bn_stats", False))
        model._one_cycle_lr = bool(opts.get("one_cycle_lr", False))
        model._one_cycle_pct_start = max(0.05, min(0.50, float(opts.get("one_cycle_pct_start", 0.25) or 0.25)))
        if isinstance(getattr(model, "yaml", None), dict):
            model.yaml["heliorise_train_options"] = {
                "se_attention": bool(se_enabled),
                "nwd_loss": bool(opts.get("nwd_loss", False)),
                "hotspot_mining": bool(opts.get("hotspot_mining", False)),
                "incomplete_label_ignore": bool(opts.get("incomplete_label_ignore", False)),
                "incomplete_label_warmup_epochs": opts.get("incomplete_label_warmup_epochs", None),
                "freeze_bn_stats": bool(opts.get("freeze_bn_stats", False)),
                "one_cycle_lr": bool(model._one_cycle_lr),
                "one_cycle_pct_start": float(model._one_cycle_pct_start),
            }
        fallback_pt = opts.get("pretrained_weights_path")
        loaded_fallback_ckpt = None
        if not weights and fallback_pt and Path(str(fallback_pt)).is_file():
            try:
                from ultralytics.nn.tasks import load_checkpoint
                loaded_fallback_ckpt, _ = load_checkpoint(str(fallback_pt))
            except Exception:
                try:
                    loaded_fallback_ckpt = torch.load(str(fallback_pt), map_location="cpu", weights_only=True)
                except Exception as _ckpt_exc:
                    logging.getLogger(__name__).debug("Safe weights_only=True fallback load skipped for %s: %s", fallback_pt, _ckpt_exc)
                    loaded_fallback_ckpt = None
        effective_weights = weights if weights else loaded_fallback_ckpt
        eff_obj = effective_weights.get("model") if isinstance(effective_weights, dict) else effective_weights
        ckpt_nc = None
        if eff_obj is not None:
            eff_yaml = getattr(eff_obj, "yaml", None)
            if isinstance(eff_yaml, dict) and eff_yaml.get("nc") is not None:
                try:
                    ckpt_nc = int(eff_yaml["nc"])
                except (TypeError, ValueError):
                    ckpt_nc = None
            if ckpt_nc is None:
                eff_layers = getattr(eff_obj, "model", None)
                if eff_layers is not None and len(eff_layers) > 0:
                    ckpt_nc = getattr(eff_layers[-1], "nc", None)
        total_epochs = int(getattr(self.args, "epochs", 0) or 0)
        explicit_wu = opts.get("incomplete_label_warmup_epochs", None)
        is_same_taxonomy_finetune = bool(effective_weights) and ckpt_nc == int(self.data["nc"])
        if explicit_wu is not None:
            wu_val = max(0, int(explicit_wu))
            if is_same_taxonomy_finetune and total_epochs > 0 and wu_val > 0 and wu_val >= total_epochs:
                LOGGER.warning(
                    "HR-88-CONSOLIDATION-WARMUP: incomplete_label_warmup_epochs=%d >= stage epochs=%d on same-taxonomy "
                    "fine-tune; clamping warmup to 0 so incomplete-label ignore activates immediately.",
                    wu_val,
                    total_epochs,
                )
                wu_val = 0
            model._incomplete_label_warmup_epochs = wu_val
        elif is_same_taxonomy_finetune:
            model._incomplete_label_warmup_epochs = 0
        else:
            model._incomplete_label_warmup_epochs = min(15, max(1, total_epochs // 5)) if total_epochs > 0 else 15
        if isinstance(getattr(model, "yaml", None), dict) and isinstance(model.yaml.get("heliorise_train_options"), dict):
            model.yaml["heliorise_train_options"]["incomplete_label_warmup_epochs"] = int(model._incomplete_label_warmup_epochs)
        model._current_epoch = 0
        if effective_weights:
            model.load(effective_weights)
            if se_enabled or (isinstance(getattr(model, "yaml", None), dict) and model.yaml.get("se_attention")):
                from .yolo26_obb import attach_se_attention_to_nn_model
                attach_se_attention_to_nn_model(model)
        # Ensure all training master weights, biases, and floating buffers (including half-stripped
        # checkpoints) are unified to FP32 before Ultralytics AMP / GradScaler setup or final validation.
        if hasattr(model, "float"):
            model = model.float()
        if hasattr(model, "modules"):
            import torch as _torch_dtype_fix
            with _torch_dtype_fix.no_grad():
                for _m in model.modules():
                    for _p_name, _p in list(getattr(_m, "_parameters", {}).items()):
                        if isinstance(_p, _torch_dtype_fix.Tensor) and _p.is_floating_point() and _p.dtype != _torch_dtype_fix.float32:
                            _m._parameters[_p_name] = _torch_dtype_fix.nn.Parameter(
                                _p.detach().float(), requires_grad=_p.requires_grad
                            )
                    for _b_name, _b in list(getattr(_m, "_buffers", {}).items()):
                        if isinstance(_b, _torch_dtype_fix.Tensor) and _b.is_floating_point() and _b.dtype != _torch_dtype_fix.float32:
                            _m._buffers[_b_name] = _b.detach().float()
        # HR-81-UNTRAINED-CLASS-GUARD / HR-97-UNTRAINED-CLASS-ZERO-INIT (hardened in cp0064):
        # Zero-init untrained, confirmed-absent, and negative-only classifier head rows (w=0.0, b=-12.0),
        # preserve unrestricted class metadata on untagged legacy 41-class checkpoints and --resume runs,
        # and wake up dormant (w=0.0, b=-12.0) rows with Kaiming weights & 1% prior bias (-4.60) on future fine-tunes.
        try:
            import json as _json_mod
            nc_total = int(self.data.get("nc") or 0)
            manifest_p = folder_supervision_manifest_path(self.args.data) if getattr(self.args, "data", None) else None
            m_doc: dict[str, Any] | None = None
            if manifest_p is not None and manifest_p.is_file():
                loaded_m = _json_mod.loads(manifest_p.read_text(encoding="utf-8-sig"))
                if isinstance(loaded_m, dict):
                    m_doc = loaded_m
            raw_model_arg = getattr(self.args, "model", None)
            weights_path_hint = (
                str(raw_model_arg)
                if isinstance(raw_model_arg, (str, Path)) and str(raw_model_arg).lower().endswith(".pt")
                else (str(fallback_pt) if fallback_pt else None)
            )
            _apply_class_head_zero_init_and_wakeup(
                model,
                manifest_doc=m_doc,
                nc_total=nc_total,
                is_same_taxonomy_finetune=bool(is_same_taxonomy_finetune),
                resume=bool(getattr(self.args, "resume", False)),
                eff_weights_obj=eff_obj,
                weights_path=weights_path_hint,
            )
        except Exception:
            logging.getLogger(__name__).warning("Untrained-class head zero-init/wake-up skipped on error", exc_info=True)
        _wrap_attention_modules_fp32(model)
        return model

    def get_validator(self):
        return FolderMaskOBBValidator(
            self.test_loader, save_dir=self.save_dir,
            args=copy.copy(self.args), _callbacks=self.callbacks,
        )

    def final_eval(self):
        """Tear down train_loader before final_eval, disable hanging Windows spawn/GUI plots, and close all DataLoaders before Ultralytics gc.collect()."""
        os.environ.setdefault("MPLBACKEND", "Agg")
        try:
            from .training_job_runner import _teardown_dataloader_nonblocking, _teardown_trainer_dataloaders_nonblocking
        except Exception:
            _teardown_dataloader_nonblocking = None
            _teardown_trainer_dataloaders_nonblocking = None

        # 1. Tear down train_loader BEFORE final_eval so spawned Windows workers + pin_memory_thread cannot deadlock!
        if callable(_teardown_dataloader_nonblocking) and getattr(self, "train_loader", None) is not None:
            try:
                _teardown_dataloader_nonblocking(self.train_loader, timeout_seconds=3.0)
            except Exception:
                LOGGER.debug("Pre-final_eval train_loader teardown skipped", exc_info=True)
            self.train_loader = None

        # 2. Prevent final_eval from hanging on headless Windows matplotlib plots or freshly spawned val workers.
        allow_plots = os.environ.get("SOLARPV_TRAIN_PLOTS", "0").strip() == "1"
        saved_plots = getattr(getattr(self, "args", None), "plots", None)
        saved_val_plots = getattr(getattr(getattr(self, "validator", None), "args", None), "plots", None)
        saved_workers = getattr(getattr(self, "args", None), "workers", None)
        saved_val_workers = getattr(getattr(getattr(self, "validator", None), "args", None), "workers", None)
        try:
            if not allow_plots:
                if getattr(self, "args", None) is not None and hasattr(self.args, "plots"):
                    self.args.plots = False
                if getattr(getattr(self, "validator", None), "args", None) is not None and hasattr(self.validator.args, "plots"):
                    self.validator.args.plots = False
            if os.name == "nt":
                if getattr(self, "args", None) is not None and hasattr(self.args, "workers"):
                    self.args.workers = 0
                if getattr(getattr(self, "validator", None), "args", None) is not None and hasattr(self.validator.args, "workers"):
                    self.validator.args.workers = 0
                # Reuse the exact validation dataset and collate function, not its old worker pool.
                val_loader = getattr(getattr(self, "validator", None), "dataloader", None)
                if val_loader is None:
                    val_loader = getattr(self, "test_loader", None)
                if val_loader is not None and getattr(val_loader, "num_workers", 0) > 0:
                    if not callable(_teardown_trainer_dataloaders_nonblocking):
                        raise RuntimeError("Final validation cannot safely detach the old worker pool.")
                    dataset = val_loader.dataset
                    batch_size = val_loader.batch_size
                    collate_fn = val_loader.collate_fn
                    _teardown_trainer_dataloaders_nonblocking(self, timeout_seconds=3.0)
                    self.test_loader = torch.utils.data.DataLoader(
                        dataset, batch_size=batch_size, collate_fn=collate_fn,
                        shuffle=False, num_workers=0, pin_memory=False, drop_last=False,
                    )
                    self.validator.dataloader = self.test_loader
            LOGGER.info("Training finalization: validating the saved best checkpoint.")
            result = super().final_eval()
            LOGGER.info("Training finalization: best-checkpoint validation finished.")
            return result
        finally:
            if getattr(self, "args", None) is not None:
                if saved_plots is not None and hasattr(self.args, "plots"):
                    self.args.plots = saved_plots
                if saved_workers is not None and hasattr(self.args, "workers"):
                    self.args.workers = saved_workers
            if getattr(getattr(self, "validator", None), "args", None) is not None:
                if saved_val_plots is not None and hasattr(self.validator.args, "plots"):
                    self.validator.args.plots = saved_val_plots
                if saved_val_workers is not None and hasattr(self.validator.args, "workers"):
                    self.validator.args.workers = saved_val_workers
            # 3. Non-blockingly shut down ALL remaining DataLoaders BEFORE Ultralytics runs gc.collect() at end of _do_train().
            if callable(_teardown_trainer_dataloaders_nonblocking):
                try:
                    _teardown_trainer_dataloaders_nonblocking(self, timeout_seconds=3.0)
                except Exception:
                    LOGGER.debug("Post-final_eval dataloader teardown skipped", exc_info=True)

    def preprocess_batch(self, batch):
        if getattr(self, "_one_cycle_ctrl", None) is not None and not self._one_cycle_resume_synced:
            self._one_cycle_resume_synced = True
            start_ep = max(0, int(getattr(self, "start_epoch", 0) or 0))
            if start_ep > 0 and self._one_cycle_ctrl.step_count == 0:
                self._one_cycle_ctrl.fast_forward(start_ep * max(1, int(self._one_cycle_steps_per_epoch)))
        # Validate supervision masks and accumulate active classes BEFORE super().preprocess_batch()
        # moves batch tensors to CUDA, eliminating all per-batch GPU->CPU synchronization barriers.
        known_cpu_step, has_nonunit_neg = _validate_batch_supervision_on_cpu(batch)
        stage_focus_idx = _extract_stage_focus_class_on_cpu(batch)
        cur_step_ep = int(getattr(self, "epoch", 0) or 0)
        self._step_epoch = cur_step_ep
        active_this_batch = known_cpu_step.any(dim=0)
        if self._step_active_classes is None:
            self._step_active_classes = active_this_batch.clone()
        else:
            self._step_active_classes = self._step_active_classes.cpu() | active_this_batch
        if getattr(self, "model", None) is not None:
            self.model._current_epoch = cur_step_ep
            base_pre = unwrap_model(self.model)
            base_pre._current_epoch = cur_step_ep
            base_pre._batch_validated_on_cpu = True
            base_pre._batch_has_nonunit_neg = has_nonunit_neg
            base_pre._batch_stage_focus_class = stage_focus_idx
        batch = super().preprocess_batch(batch)
        base_m = unwrap_model(self.model)
        if getattr(base_m, "_freeze_bn_stats", False):
            bn_mods = getattr(base_m, "_cached_bn_modules", None)
            if bn_mods is None:
                bn_mods = tuple(
                    m for m in base_m.modules()
                    if isinstance(m, (nn.modules.batchnorm._BatchNorm, nn.SyncBatchNorm))
                )
                base_m._cached_bn_modules = bn_mods
            if bn_mods and (bn_mods[0].training or bn_mods[-1].training):
                for m in bn_mods:
                    if m.training:
                        m.eval()
        return batch

    @staticmethod
    def _resolve_inactive_index_tensor(active: torch.Tensor) -> list[int]:
        """Compute 1D integer indices of inactive classes on CPU with zero CUDA stream syncs."""
        act_cpu = (active.detach().cpu() if active.device.type != "cpu" else active).to(dtype=torch.bool).reshape(-1)
        return [idx for idx, is_act in enumerate(act_cpu.tolist()) if not is_act]

    @staticmethod
    def _snapshot_inactive_rows(model, optimizer, active: torch.Tensor):
        """Snapshot inactive class projection rows using fixed-shape 1D int64 index_select (0 CUDA syncs)."""
        inactive_list = FolderMaskOBBTrainer._resolve_inactive_index_tensor(active)
        if not inactive_list:
            return []
        idx_by_dev: dict[torch.device, torch.Tensor] = {}

        def _idx_for(dev: torch.device) -> torch.Tensor:
            cached = idx_by_dev.get(dev)
            if cached is None:
                cached = torch.tensor(inactive_list, dtype=torch.long, device=dev)
                idx_by_dev[dev] = cached
            return cached

        snapshots = []
        for convolution in _class_output_convolutions(model):
            for parameter in (convolution.weight, convolution.bias):
                if parameter is None:
                    continue
                idx_p = _idx_for(parameter.device)
                parameter_state = optimizer.state.get(parameter, {}) if optimizer is not None else {}
                state_snapshot = {}
                for state_name, state_value in parameter_state.items():
                    if isinstance(state_value, torch.Tensor) and state_value.shape == parameter.shape:
                        idx_s = _idx_for(state_value.device)
                        state_snapshot[state_name] = state_value.detach().index_select(0, idx_s).clone()
                snapshots.append((parameter, idx_p, parameter.detach().index_select(0, idx_p).clone(), state_snapshot))
        return snapshots

    @staticmethod
    def _restore_inactive_rows(snapshots, optimizer):
        """Restore inactive weights, biases and Adam/SGD per-row state via index_copy_ (0 CUDA syncs)."""
        if not snapshots:
            return
        with torch.no_grad():
            for parameter, idx_p, parameter_values, state_snapshot in snapshots:
                eff_idx_p = idx_p if idx_p.device == parameter.device else idx_p.to(device=parameter.device)
                parameter.data.index_copy_(
                    0, eff_idx_p, parameter_values.to(device=parameter.device, dtype=parameter.dtype)
                )
                parameter_state = optimizer.state.get(parameter, {}) if optimizer is not None else {}
                for state_name, state_value in parameter_state.items():
                    if isinstance(state_value, torch.Tensor) and state_value.shape == parameter.shape:
                        eff_idx_s = eff_idx_p if eff_idx_p.device == state_value.device else eff_idx_p.to(device=state_value.device)
                        if state_name in state_snapshot:
                            state_value.index_copy_(
                                0, eff_idx_s, state_snapshot[state_name].to(device=state_value.device, dtype=state_value.dtype)
                            )
                        else:
                            state_value.index_fill_(0, eff_idx_s, 0)

    def optimizer_step(self):
        """Protect any class inactive across the entire (possibly accumulated) optimizer step."""
        if self._step_active_classes is None:
            raise RuntimeError("No active-class union was accumulated before optimizer_step")
        if self.optimizer is None:
            raise RuntimeError("Optimizer is not initialized before optimizer_step")
        try:
            if dist is not None and dist.is_available() and dist.is_initialized():
                active_dev = self._step_active_classes.to(device=self.device, dtype=torch.int32)
                dist.all_reduce(active_dev, op=dist.ReduceOp.MAX)
                active = active_dev.cpu().bool()
            else:
                active = self._step_active_classes.cpu().bool()
            scaler_enabled = bool(
                self.scaler is not None and getattr(self.scaler, "is_enabled", lambda: True)()
            )
            if self.scaler is not None:
                self.scaler.unscale_(self.optimizer)
            if self.device.type == "npu":
                grad_norm = torch.nn.utils.clip_grad_norm_(self.model.parameters(), max_norm=10.0, foreach=False)
            else:
                grad_norm = torch.nn.utils.clip_grad_norm_(self.model.parameters(), max_norm=10.0)
            has_ema = bool(self.ema and getattr(self.ema, "ema", None) is not None)
            # Under AMP=False / CPU, GradScaler(enabled=False).step() does not check found_inf and would
            # unconditionally apply NaN gradients produced by clip_grad_norm_ (`inf * 0 = nan`).
            if not scaler_enabled and not bool(torch.isfinite(grad_norm)):
                self._skipped_nonfinite_steps = int(getattr(self, "_skipped_nonfinite_steps", 0)) + 1
                if self._skipped_nonfinite_steps <= 5 or self._skipped_nonfinite_steps % 50 == 0:
                    logging.getLogger(__name__).warning(
                        "Skipped non-AMP optimizer step #%d due to non-finite gradient norm (%s) to preserve clean weights.",
                        self._skipped_nonfinite_steps,
                        grad_norm,
                    )
                FolderMaskOBBTrainer._repair_nonfinite_model_buffers(self.model, self.ema.ema if has_ema else None)
                self.optimizer.zero_grad(set_to_none=True)
                return
            snapshots = self._snapshot_inactive_rows(self.model, self.optimizer, active)
            ema_snapshots = self._snapshot_inactive_rows(self.ema.ema, None, active) if has_ema else []
            step_applied = True
            if self.scaler is not None:
                prev_scale = float(self.scaler.get_scale()) if scaler_enabled else 1.0
                self.scaler.step(self.optimizer)
                self.scaler.update()
                # HR-71-TRAIN-AMP-NO-SYNC: Avoid per-step GPU->CPU `.item()` sync on `found_inf_per_device`.
                # GradScaler.update() decreases scale whenever found_inf > 0; comparing pure-Python floats is zero-sync.
                new_scale = float(self.scaler.get_scale()) if scaler_enabled else prev_scale
                if scaler_enabled and new_scale < prev_scale:
                    step_applied = False
                    self._skipped_nonfinite_steps = int(getattr(self, "_skipped_nonfinite_steps", 0)) + 1
                    logging.getLogger(__name__).debug(
                        "AMP GradScaler skipped step #%d (scale %.1f -> %.1f); optimizer & EMA updates skipped cleanly.",
                        self._skipped_nonfinite_steps,
                        prev_scale,
                        new_scale,
                    )
                    FolderMaskOBBTrainer._repair_nonfinite_model_buffers(self.model, self.ema.ema if has_ema else None)
            else:
                self.optimizer.step()
            if step_applied:
                self._restore_inactive_rows(snapshots, self.optimizer)
                if getattr(self, "_one_cycle_ctrl", None) is not None:
                    self._one_cycle_ctrl.step()
            self.optimizer.zero_grad(set_to_none=True)
            if has_ema and step_applied:
                ema_layers = getattr(self.ema.ema, "model", None)
                if ema_layers is not None and len(ema_layers) > 0 and hasattr(ema_layers[-1], "se_blocks"):
                    from .yolo26_obb import _ensure_single_se_pre_hook
                    _ensure_single_se_pre_hook(ema_layers[-1])
                self.ema.update(self.model)
                self._restore_ema_rows(ema_snapshots)
        finally:
            self._step_active_classes = None
            if getattr(self, "model", None) is not None:
                unwrap_model(self.model)._batch_validated_on_cpu = False

    @staticmethod
    def _repair_nonfinite_model_buffers(model: Any, ema_model: Any = None) -> None:
        """Restore any non-finite floating-point BatchNorm buffer from clean EMA state."""
        if model is None or not hasattr(model, "named_buffers"):
            return
        ema_bufs = dict(ema_model.named_buffers()) if (ema_model is not None and hasattr(ema_model, "named_buffers")) else {}
        with torch.no_grad():
            for b_name, buf in model.named_buffers():
                if isinstance(buf, torch.Tensor) and buf.is_floating_point() and not bool(torch.isfinite(buf).all()):
                    ref = ema_bufs.get(b_name)
                    if isinstance(ref, torch.Tensor) and ref.shape == buf.shape and bool(torch.isfinite(ref).all()):
                        buf.copy_(ref.to(device=buf.device, dtype=buf.dtype))
                    else:
                        fill_v = 1.0 if b_name.endswith("running_var") else 0.0
                        buf.copy_(torch.nan_to_num(buf, nan=fill_v, posinf=fill_v, neginf=fill_v))

    @staticmethod
    def _restore_ema_rows(snapshots):
        """Restore inactive EMA classifier rows via index_copy_ (0 CUDA syncs)."""
        if not snapshots:
            return
        with torch.no_grad():
            for parameter, idx_p, parameter_values, _ in snapshots:
                eff_idx = idx_p if idx_p.device == parameter.device else idx_p.to(device=parameter.device)
                parameter.data.index_copy_(
                    0, eff_idx, parameter_values.to(device=parameter.device, dtype=parameter.dtype)
                )


def get_folder_supervision_trainer():
    """Return the custom trainer class for the installed pinned Ultralytics version."""
    if not _HAS_TORCH_ULTRALYTICS:
        raise ImportError("PyTorch and Ultralytics are required to launch FolderMaskOBBTrainer.")
    return FolderMaskOBBTrainer
