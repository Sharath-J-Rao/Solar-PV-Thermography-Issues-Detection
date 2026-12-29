"""Pure, dependency-free training mathematics, supervision option resolvers, and OneCycleLR controllers.

Extracted from ``thermoai/folder_supervision.py`` (REM-01c / M-03 / BUG-13a) so lightweight callers,
preflight oracles, and mypy type-checking can import OBB NWD/ProbIoU reference math, stride alignment,
supervision manifest parsers, and OneCycleLR scheduling without importing PyTorch or Ultralytics.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np

_TRAIN_MODEL_OPTIONS_LOCAL = threading.local()


@contextmanager
def active_training_model_options(
    *,
    se_attention: bool = False,
    nwd_loss: bool = False,
    hotspot_mining: bool = False,
    incomplete_label_ignore: bool = False,
    incomplete_label_warmup_epochs: int | None = None,
    incomplete_ignore_thresh: float = 0.35,
    cls_pos_weight: float = 1.45,
    freeze_bn_stats: bool = False,
    one_cycle_lr: bool = False,
    one_cycle_pct_start: float = 0.25,
):
    """Bind optional training-time model flags for FolderMaskOBBTrainer.get_model() (thread + DDP env safe)."""
    import json as _json
    prev = getattr(_TRAIN_MODEL_OPTIONS_LOCAL, "options", None)
    prev_env = os.environ.get("SOLARPV_ACTIVE_TRAIN_OPTIONS_JSON")
    pct_clean = max(0.05, min(0.50, float(one_cycle_pct_start if one_cycle_pct_start is not None else 0.25)))
    cls_pw_clean = max(0.5, min(4.0, float(cls_pos_weight if cls_pos_weight is not None else 1.45)))
    ign_thr_clean = max(0.20, min(0.90, float(incomplete_ignore_thresh if incomplete_ignore_thresh is not None else 0.35)))
    bound = {
        "se_attention": bool(se_attention),
        "nwd_loss": bool(nwd_loss),
        "hotspot_mining": bool(hotspot_mining),
        "incomplete_label_ignore": bool(incomplete_label_ignore),
        "incomplete_label_warmup_epochs": (None if incomplete_label_warmup_epochs is None else max(0, int(incomplete_label_warmup_epochs))),
        "incomplete_ignore_thresh": ign_thr_clean,
        "cls_pos_weight": cls_pw_clean,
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
        """Execute lr at on ``PerBatchOneCycleController``."""
        s = float(max(0, min(int(step_num), self.total_steps - 1)))
        if s <= self._step_up:
            pct = s / self._step_up if self._step_up > 0.0 else 1.0
            return self._anneal_cos(self.initial_lrs[group_index], self.max_lrs[group_index], pct)
        denom = max(1.0, self._max_step - self._step_up)
        pct = (s - self._step_up) / denom
        return self._anneal_cos(self.max_lrs[group_index], self.min_lrs[group_index], pct)

    def momentum_at(self, step_num: int) -> float:
        """Execute momentum at on ``PerBatchOneCycleController``."""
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
        """Execute fast forward on ``PerBatchOneCycleController``."""
        self.step_count = max(0, min(int(step_num), self.total_steps - 1))
        return self._apply_step(self.step_count)

    def step(self) -> list[float]:
        """Execute step on ``PerBatchOneCycleController``."""
        self.step_count = min(self.step_count + 1, self.total_steps - 1)
        return self._apply_step(self.step_count)

    def get_last_lr(self) -> list[float]:
        """Execute get last lr on ``PerBatchOneCycleController``."""
        return [float(pg.get("lr", 0.0)) for pg in self.optimizer.param_groups]

    def state_dict(self) -> dict[str, Any]:
        """Execute state dict on ``PerBatchOneCycleController``."""
        return {
            "step_count": int(self.step_count),
            "total_steps": int(self.total_steps),
            "pct_start": float(self.pct_start),
            "div_factor": float(self.div_factor),
            "final_div_factor": float(self.final_div_factor),
            "max_lrs": list(self.max_lrs),
        }

    def load_state_dict(self, state: dict[str, Any]) -> None:
        """Execute load state dict on ``PerBatchOneCycleController``."""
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


def compute_obb_probiou_numpy(
    obb1_xywha: np.ndarray,
    obb2_xywha: np.ndarray,
    *,
    eps: float = 1e-7,
) -> np.ndarray:
    """Reference float64 rotation-aware ProbIoU matching ``_safe_probiou_fp32`` for golden-tensor validation.

    Uses Gaussian covariance ``Sigma = R(theta) diag(w^2 / 12, h^2 / 12) R(theta)^T`` with positive-definite
    clamping ``w, h in [1e-3, 1e4]`` and bounded Bhattacharyya distance ``bd in [eps, 100.0]``.
    """
    o1 = np.asarray(obb1_xywha, dtype=np.float64)
    o2 = np.asarray(obb2_xywha, dtype=np.float64)
    if o1.size == 0 or o2.size == 0:
        return np.zeros((0,), dtype=np.float64)
    x1, y1 = o1[..., 0], o1[..., 1]
    w1 = np.clip(o1[..., 2], 1e-3, 1e4)
    h1 = np.clip(o1[..., 3], 1e-3, 1e4)
    r1 = o1[..., 4]
    x2, y2 = o2[..., 0], o2[..., 1]
    w2 = np.clip(o2[..., 2], 1e-3, 1e4)
    h2 = np.clip(o2[..., 3], 1e-3, 1e4)
    r2 = o2[..., 4]
    c1, s1 = np.cos(r1), np.sin(r1)
    c2, s2 = np.cos(r2), np.sin(r2)
    vw1, vh1 = np.square(w1) / 12.0, np.square(h1) / 12.0
    vw2, vh2 = np.square(w2) / 12.0, np.square(h2) / 12.0
    a1 = vw1 * np.square(c1) + vh1 * np.square(s1)
    b1 = vw1 * np.square(s1) + vh1 * np.square(c1)
    c1_cov = (vw1 - vh1) * s1 * c1
    a2 = vw2 * np.square(c2) + vh2 * np.square(s2)
    b2 = vw2 * np.square(s2) + vh2 * np.square(c2)
    c2_cov = (vw2 - vh2) * s2 * c2
    denom = (a1 + a2) * (b1 + b2) - np.square(c1_cov + c2_cov)
    denom_safe = np.maximum(np.abs(denom), eps) * np.where(denom >= 0.0, 1.0, -1.0)
    denom_pos = np.maximum(denom, eps)
    t1 = (((a1 + a2) * np.square(y1 - y2) + (b1 + b2) * np.square(x1 - x2)) / denom_pos) * 0.25
    t2 = (((c1_cov + c2_cov) * (x2 - x1) * (y1 - y2)) / denom_pos) * 0.5
    det_sqrt = np.maximum((w1 * h1 * w2 * h2) / 144.0, eps)
    ratio = np.maximum(denom_safe / (4.0 * det_sqrt), eps)
    t3 = 0.5 * np.log(ratio + eps)
    bd = np.clip(t1 + t2 + t3, eps, 100.0)
    hd = np.sqrt(np.maximum(-np.expm1(-bd), eps))
    return np.clip(1.0 - hd, 0.0, 1.0)
