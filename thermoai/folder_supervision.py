"""Folder-level partial-label supervision for the selectable pinned YOLO26-OBB variants."""
from __future__ import annotations

import copy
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
    incomplete_label_ignore: bool = False,
    incomplete_label_warmup_epochs: int | None = None,
    freeze_bn_stats: bool = False,
):
    """Bind optional training-time model flags for FolderMaskOBBTrainer.get_model()."""
    prev = getattr(_TRAIN_MODEL_OPTIONS_LOCAL, "options", None)
    _TRAIN_MODEL_OPTIONS_LOCAL.options = {
        "se_attention": bool(se_attention),
        "nwd_loss": bool(nwd_loss),
        "incomplete_label_ignore": bool(incomplete_label_ignore),
        "incomplete_label_warmup_epochs": (None if incomplete_label_warmup_epochs is None else max(0, int(incomplete_label_warmup_epochs))),
        "freeze_bn_stats": bool(freeze_bn_stats),
    }
    try:
        yield
    finally:
        _TRAIN_MODEL_OPTIONS_LOCAL.options = prev

from .config import canonical_class_entries
from .filesystem import normalized_path_key as _path_key
from .training_performance import available_host_memory_bytes, configure_dataloader_prefetch

import numpy as np
import torch
import torch.distributed as dist
import torch.nn.functional as F
from torch import nn

# This module is imported only when a training run starts, after the private app
# environment has installed the pinned Ultralytics package.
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



class _MaskAwareBCE:
    """Return per-anchor BCE only for classes that are known in each image."""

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
        raw = F.binary_cross_entropy_with_logits(prediction, target, reduction="none")
        mask = known[:, None, :].to(device=raw.device, dtype=raw.dtype)
        if getattr(self.criterion, "_incomplete_label_ignore", False):
            model_ref = getattr(self.criterion, "_model_ref", None)
            live_model = model_ref() if callable(model_ref) else None
            cur_epoch = int(getattr(live_model, "_current_epoch", 0) or 0) if live_model is not None else 0
            _raw_wu = getattr(self.criterion, "_incomplete_label_warmup_epochs", None)
            warmup_epochs = 15 if _raw_wu is None else max(0, int(_raw_wu))
            if cur_epoch >= warmup_epochs:
                absent = getattr(self.criterion, "_active_absent_classes", None)
                with torch.no_grad():
                    prob = prediction.detach().sigmoid()
                    has_pos = (target.amax(dim=(1, 2)) > 0.0)[:, None, None]
                    anchor_unassigned = target.amax(dim=2, keepdim=True) <= 0.0
                    if absent is not None and absent.shape == known.shape:
                        strict_neg = absent[:, None, :].to(device=raw.device, dtype=torch.bool)
                    else:
                        strict_neg = torch.zeros_like(mask, dtype=torch.bool)
                    ignore_unmarked = (
                        anchor_unassigned & (target <= 0.0) & (prob >= 0.65) & has_pos & (~strict_neg)
                    )
                mask = mask * (~ignore_unmarked).to(dtype=raw.dtype)
        neg_w = getattr(self.criterion, "_active_negative_weights", None)
        if isinstance(neg_w, torch.Tensor) and neg_w.ndim == 1 and neg_w.shape[0] == prediction.shape[0]:
            w_t = neg_w[:, None, None].to(device=raw.device, dtype=raw.dtype)
            if bool(torch.any(w_t != 1.0)):
                neg_scale = torch.where(target <= 0.0, w_t, torch.ones_like(raw))
                mask = mask * neg_scale
        return raw * mask


class _NWDProbIoUBboxLoss(RotatedBboxLoss):
    """Blend ProbIoU with Normalized Wasserstein Distance (NWD) for tiny rotated hotspots."""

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
        weight = target_scores[fg_mask].sum(-1, keepdim=True)
        iou = probiou(pred_bboxes[fg_mask], target_bboxes[fg_mask], floor=self.floor).view_as(weight)
        if self.nwd_weight > 0.0 and bool(torch.any(fg_mask)):
            if stride.ndim == 1:
                stride_batched = stride.view(1, -1, 1).expand(fg_mask.shape[0], -1, 1)
            elif stride.ndim == fg_mask.ndim:
                stride_batched = stride.unsqueeze(0).expand(fg_mask.shape[0], -1, -1)
            else:
                stride_batched = stride.expand(fg_mask.shape[0], -1, -1)
            fg_stride = stride_batched[fg_mask]
            p_rbox = pred_bboxes[fg_mask]
            t_rbox = target_bboxes[fg_mask]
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
            sqrt_det_prod = 0.25 * (
                p_xywh[..., 2].abs() * p_xywh[..., 3].abs() * t_xywh[..., 2].abs() * t_xywh[..., 3].abs()
            )
            tr_sqrt = torch.sqrt((tr_prod + 2.0 * sqrt_det_prod).clamp_min(1e-7))
            w2_sq = (
                (p_xywh[..., 0] - t_xywh[..., 0]).pow(2)
                + (p_xywh[..., 1] - t_xywh[..., 1]).pow(2)
                + (ap + bp + at + bt - 2.0 * tr_sqrt).clamp_min(0.0)
            )
            nwd = torch.exp(-torch.sqrt(w2_sq + 1e-7) / self.nwd_constant).view_as(weight)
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
            target_ltrb = target_ltrb * stride
            target_ltrb[..., 0::2].div_(imgsz[1])
            target_ltrb[..., 1::2].div_(imgsz[0])
            pred_dist = pred_dist * stride
            pred_dist[..., 0::2].div_(imgsz[1])
            pred_dist[..., 1::2].div_(imgsz[0])
            loss_dfl = (
                F.l1_loss(pred_dist[fg_mask], target_ltrb[fg_mask], reduction="none").mean(-1, keepdim=True) * weight
            )
            loss_dfl = loss_dfl.sum() / target_scores_sum

        return loss_iou, loss_dfl


class FolderMaskedOBBLoss(v8OBBLoss):
    """Pinned v8OBBLoss with class-selective BCE for both YOLO26 E2E branches."""

    def __init__(self, model: torch.nn.Module, tal_topk: int = 10, tal_topk2: int | None = None):
        super().__init__(model, tal_topk=tal_topk, tal_topk2=tal_topk2)
        base_model = unwrap_model(model)
        self._active_known_classes: torch.Tensor | None = None
        self._active_absent_classes: torch.Tensor | None = None
        self._active_negative_weights: torch.Tensor | None = None
        self._model_ref = weakref.ref(base_model)
        self._incomplete_label_ignore = bool(getattr(base_model, "_incomplete_label_ignore", False))
        _bm_wu = getattr(base_model, "_incomplete_label_warmup_epochs", None)
        self._incomplete_label_warmup_epochs = 15 if _bm_wu is None else max(0, int(_bm_wu))
        self.bce = _MaskAwareBCE(self)
        nwd_weight = float(getattr(base_model, "_nwd_loss_weight", 0.0) or 0.0)
        if nwd_weight > 0.0:
            head_layers = getattr(base_model, "model", None)
            head_reg_max = int(getattr(head_layers[-1], "reg_max", 1) or 1) if head_layers else 1
            self.bbox_loss = _NWDProbIoUBboxLoss(head_reg_max, nwd_weight=nwd_weight).to(self.device)

    def loss(self, preds: dict[str, torch.Tensor], batch: dict[str, torch.Tensor]):
        known = batch.get("known_classes")
        if known is None:
            raise RuntimeError(
                "Training batch has no known_classes tensor. Refusing to fall back to ordinary YOLO BCE, "
                "which would train unknown classes as negatives."
            )
        if known.ndim != 2 or not bool(known.to(dtype=torch.bool).any(dim=1).all()):
            raise RuntimeError("Invalid or all-zero known_classes tensor in training batch")
        absent = batch.get("confirmed_absent_classes")
        neg_weights = batch.get("negative_bce_weight")
        known_bool = known.to(device=self.device, dtype=torch.bool)
        absent_bool = absent.to(device=self.device, dtype=torch.bool) if isinstance(absent, torch.Tensor) else None
        b_cls, b_idx = batch.get("cls"), batch.get("batch_idx")
        if isinstance(b_cls, torch.Tensor) and isinstance(b_idx, torch.Tensor) and b_cls.numel() > 0:
            bi, ci = b_idx.reshape(-1).long().to(device=self.device), b_cls.reshape(-1).long().to(device=self.device)
            if bool((ci < 0).any() or (ci >= known_bool.shape[1]).any()) or not bool(known_bool[bi, ci].all()):
                raise RuntimeError("Positive target class is out of range or marked unknown in batch known_classes mask")
            if absent_bool is not None and absent_bool.shape == known_bool.shape and bool(absent_bool[bi, ci].any()):
                raise RuntimeError("Positive target class contradicts confirmed_absent_classes mask")
        self._active_known_classes = known_bool
        self._active_absent_classes = absent_bool
        self._active_negative_weights = (
            neg_weights.to(device=self.device, dtype=torch.float32) if isinstance(neg_weights, torch.Tensor) else None
        )
        try:
            return super().loss(preds, batch)
        finally:
            self._active_known_classes = None
            self._active_absent_classes = None
            self._active_negative_weights = None


def _build_masked_obb_criterion(model: torch.nn.Module):
    """Build the exact YOLO26 OBB E2E criterion with masked BCE in both branches."""
    return E2ELoss(model, FolderMaskedOBBLoss)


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
        self._current_group_id: str | None = None
        self._indices_by_group: dict[str, list[int]] = {}
        super().__init__(*args, **kwargs)
        for index, label in enumerate(self.labels):
            group_id = label.get("supervision_group")
            if not group_id:
                raise RuntimeError(f"Image has no supervision group: {label.get('im_file')}")
            self._indices_by_group.setdefault(group_id, []).append(index)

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
            label["known_classes"] = mask.copy()
            label["confirmed_absent_classes"] = absent_mask.copy()
            label["negative_bce_weight"] = float(self.group_negative_weights.get(group_id, 1.0) or 1.0)
            label["supervision_group"] = group_id
        return labels

    def __getitem__(self, index: int) -> dict[str, Any]:
        """Set the primary sample's group while its transforms request compatible partners."""
        self._current_group_id = self.labels[index].get("supervision_group")
        try:
            return self.transforms(self.get_image_and_label(index))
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
        for mask_key in ("known_classes", "confirmed_absent_classes", "negative_bce_weight"):
            masks = packed.get(mask_key)
            if masks is not None and not isinstance(masks, torch.Tensor):
                packed[mask_key] = torch.stack(list(masks), dim=0)
        return packed


class FolderMaskOBBValidator(OBBValidator):
    """Ignore predicted classes that are unknown in the validation image's source folder."""

    def update_metrics(self, preds, batch):
        known_batch = batch.get("known_classes")
        if known_batch is None:
            raise RuntimeError("Validation batch has no known_classes tensor")
        filtered = []
        for sample_index, prediction in enumerate(preds):
            active = known_batch[sample_index].to(device=prediction["cls"].device, dtype=torch.bool)
            classes = prediction["cls"].long()
            valid = (classes >= 0) & (classes < active.numel())
            keep = torch.zeros_like(valid)
            if valid.any():
                keep[valid] = active[classes[valid]]
            record = dict(prediction)
            for key, value in record.items():
                if isinstance(value, torch.Tensor) and value.ndim > 0 and value.shape[0] == keep.shape[0]:
                    record[key] = value[keep]
            filtered.append(record)
        return super().update_metrics(filtered, batch)


class FolderMaskOBBTrainer(OBBTrainer):
    """YOLO26 OBB trainer with folder masks, compatible augmentation and per-step row protection."""

    def __init__(self, *args, **kwargs):
        self._step_active_classes: torch.Tensor | None = None
        self._step_epoch: int | None = None
        super().__init__(*args, **kwargs)

    def get_dataloader(self, dataset_path: str, batch_size: int = 16, rank: int = 0, mode: str = "train"):
        """Use RAM-aware prefetching for training and validation without changing sample order or transforms."""
        import os as _os
        if _os.name == "nt":
            try:
                strategies = torch.multiprocessing.get_all_sharing_strategies()
                if "file_system" in strategies:
                    torch.multiprocessing.set_sharing_strategy("file_system")
            except Exception:
                pass
        loader = super().get_dataloader(dataset_path, batch_size=batch_size, rank=rank, mode=mode)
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
        return FolderMaskYOLODataset(
            img_path=img_path,
            imgsz=self.args.imgsz,
            batch_size=batch or self.args.batch,
            augment=mode == "train",
            hyp=self.args,
            rect=self.args.rect or mode == "val",
            cache=self.args.cache or None,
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
        """Delegate the selected optimizer to pinned Ultralytics without changing it.

        Inactive class rows are protected after every optimizer step by snapshotting and restoring
        their parameter rows and any optimizer-state tensors whose shape matches those parameters.
        This supports the configured Adam/SGD-family optimizers without forcing AdamW.
        """
        return super().build_optimizer(
            model=model, name=name, lr=lr, momentum=momentum, decay=decay, iterations=iterations
        )

    def get_model(self, cfg=None, weights=None, verbose=True):
        # Use a module-level model subclass so the custom criterion factory is stable across
        # Windows spawn workers and PyTorch checkpoint serialization.
        model = self.set_model_names_for_load(
            FolderMaskedOBBModel(
                cfg, nc=self.data["nc"], ch=self.data["channels"], verbose=verbose and RANK == -1
            )
        )
        opts = getattr(_TRAIN_MODEL_OPTIONS_LOCAL, "options", None) or {}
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
        model._incomplete_label_ignore = bool(opts.get("incomplete_label_ignore", False))
        model._freeze_bn_stats = bool(opts.get("freeze_bn_stats", False))
        total_epochs = int(getattr(self.args, "epochs", 0) or 0)
        explicit_wu = opts.get("incomplete_label_warmup_epochs", None)
        is_pretrained_finetune = bool(weights) or bool(getattr(self.args, "pretrained", False))
        if explicit_wu is not None:
            model._incomplete_label_warmup_epochs = max(0, int(explicit_wu))
        elif is_pretrained_finetune:
            model._incomplete_label_warmup_epochs = 0
        else:
            model._incomplete_label_warmup_epochs = min(15, max(1, total_epochs // 5)) if total_epochs > 0 else 15
        model._current_epoch = 0
        if weights:
            model.load(weights)
            if se_enabled or (isinstance(getattr(model, "yaml", None), dict) and model.yaml.get("se_attention")):
                from .yolo26_obb import attach_se_attention_to_nn_model
                attach_se_attention_to_nn_model(model)
        return model

    def get_validator(self):
        return FolderMaskOBBValidator(
            self.test_loader, save_dir=self.save_dir,
            args=copy.copy(self.args), _callbacks=self.callbacks,
        )

    def preprocess_batch(self, batch):
        if getattr(self, "model", None) is not None:
            cur_ep = int(getattr(self, "epoch", 0) or 0)
            self.model._current_epoch = cur_ep
            unwrap_model(self.model)._current_epoch = cur_ep
        batch = super().preprocess_batch(batch)
        if getattr(unwrap_model(self.model), "_freeze_bn_stats", False):
            for module in self.model.modules():
                if isinstance(module, (nn.modules.batchnorm._BatchNorm, nn.SyncBatchNorm)) and module.training:
                    module.eval()
        known = batch.get("known_classes")
        if known is None:
            raise RuntimeError("Training batch has no known_classes tensor")
        cur_step_ep = int(getattr(self, "epoch", 0) or 0)
        if self._step_epoch != cur_step_ep:
            self._step_active_classes = None
            self._step_epoch = cur_step_ep
        active_this_batch = known.to(dtype=torch.bool).any(dim=0)
        if self._step_active_classes is None:
            self._step_active_classes = active_this_batch.clone()
        else:
            self._step_active_classes = self._step_active_classes.to(device=active_this_batch.device) | active_this_batch
        return batch

    @staticmethod
    def _snapshot_inactive_rows(model, optimizer, active: torch.Tensor):
        """Snapshot inactive class projection rows and same-shaped optimizer state tensors."""
        snapshots = []
        inactive_base = ~active.bool()
        for convolution in _class_output_convolutions(model):
            for parameter in (convolution.weight, convolution.bias):
                if parameter is None:
                    continue
                inactive_p = inactive_base.to(device=parameter.device)
                parameter_state = optimizer.state.get(parameter, {}) if optimizer is not None else {}
                state_snapshot = {}
                for state_name, state_value in parameter_state.items():
                    if isinstance(state_value, torch.Tensor) and state_value.shape == parameter.shape:
                        inactive_s = inactive_base.to(device=state_value.device)
                        state_snapshot[state_name] = state_value.detach()[inactive_s].clone()
                snapshots.append((parameter, inactive_p, parameter.detach()[inactive_p].clone(), state_snapshot))
        return snapshots

    @staticmethod
    def _restore_inactive_rows(snapshots, optimizer):
        """Restore inactive weights, biases and Adam/SGD per-row state after an optimizer step."""
        with torch.no_grad():
            for parameter, inactive, parameter_values, state_snapshot in snapshots:
                inactive_p = inactive.to(device=parameter.device)
                parameter.data[inactive_p] = parameter_values.to(device=parameter.device, dtype=parameter.dtype)
                parameter_state = optimizer.state.get(parameter, {}) if optimizer is not None else {}
                for state_name, state_value in parameter_state.items():
                    if isinstance(state_value, torch.Tensor) and state_value.shape == parameter.shape:
                        inactive_s = inactive.to(device=state_value.device)
                        if state_name in state_snapshot:
                            state_value[inactive_s] = state_snapshot[state_name].to(device=state_value.device, dtype=state_value.dtype)
                        else:
                            state_value[inactive_s] = 0

    def optimizer_step(self):
        """Protect any class inactive across the entire (possibly accumulated) optimizer step."""
        if self._step_active_classes is None:
            raise RuntimeError("No active-class union was accumulated before optimizer_step")
        if self.optimizer is None:
            raise RuntimeError("Optimizer is not initialized before optimizer_step")
        try:
            active = self._step_active_classes.to(device=self.device, dtype=torch.int32)
            if dist.is_available() and dist.is_initialized():
                dist.all_reduce(active, op=dist.ReduceOp.MAX)
            active = active.bool()
            if self.scaler is not None:
                self.scaler.unscale_(self.optimizer)
            if self.device.type == "npu":
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), max_norm=10.0, foreach=False)
            else:
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), max_norm=10.0)
            snapshots = self._snapshot_inactive_rows(self.model, self.optimizer, active)
            has_ema = bool(self.ema and getattr(self.ema, "ema", None) is not None)
            ema_snapshots = self._snapshot_inactive_rows(self.ema.ema, None, active) if has_ema else []
            if self.scaler is not None:
                self.scaler.step(self.optimizer)
                self.scaler.update()
            else:
                self.optimizer.step()
            self._restore_inactive_rows(snapshots, self.optimizer)
            self.optimizer.zero_grad()
            if has_ema:
                self.ema.update(self.model)
                self._restore_ema_rows(ema_snapshots)
        finally:
            self._step_active_classes = None

    @staticmethod
    def _restore_ema_rows(snapshots):
        """Restore inactive EMA classifier rows so unknown classes do not drift through averaging."""
        with torch.no_grad():
            for parameter, inactive, parameter_values, _ in snapshots:
                inactive_p = inactive.to(device=parameter.device)
                parameter.data[inactive_p] = parameter_values.to(device=parameter.device, dtype=parameter.dtype)


def get_folder_supervision_trainer():
    """Return the custom trainer class for the installed pinned Ultralytics version."""
    return FolderMaskOBBTrainer


def folder_supervision_manifest_path(data_yaml: str | Path) -> Path | None:
    """Resolve a manifest path relative to the dataset YAML, never the process CWD."""
    import yaml
    yaml_path = Path(data_yaml).expanduser().resolve()
    config = yaml.safe_load(yaml_path.read_text(encoding="utf-8-sig")) or {}
    raw = config.get("supervision_manifest")
    if not raw:
        return None
    manifest_path = Path(str(raw)).expanduser()
    if not manifest_path.is_absolute():
        manifest_path = yaml_path.parent / manifest_path
    return manifest_path.resolve()
