"""Pinned YOLO26 OBB baseline adapter, trainer, and ONNX output decoder (WP-06)."""
from __future__ import annotations
import logging

import hashlib
import os
from dataclasses import dataclass, replace
from pathlib import Path

from .bundle_paths import resolve_bundled_path
from typing import Any

import numpy as np

from .config import ClassMap, load_class_map, load_legacy_v1_class_map, validate_class_names
from .filesystem import sha256_file
from .obb import OBBDetection, deduplicate_detections, xywha_to_polygon


class YOLO26OBBError(RuntimeError):
    """Domain exception raised for yolo26 obberror failures."""
    pass


MIN_ULTRALYTICS_VERSION = "8.4.231"
MAX_ULTRALYTICS_VERSION = "8.5.0"
# Backward-compatible name used by existing callers/tests; this is the minimum,
# not an exact pin. Runtime metadata records the actual installed version.
PINNED_ULTRALYTICS_VERSION = MIN_ULTRALYTICS_VERSION
SUPPORTED_VARIANTS = tuple(f"yolo26{scale}-obb" for scale in ("n", "s", "m", "l", "x"))


def _validate_ultralytics_capabilities(
    version: str, *, yolo_cls: Any, obb_model_cls: Any, e2e_loss_cls: Any, check_yaml: Any
) -> str:
    """Validate a supported patch window and the OBB/E2E API surface we use."""
    try:
        from packaging.version import Version
        parsed = Version(str(version))
        minimum, maximum = Version(MIN_ULTRALYTICS_VERSION), Version(MAX_ULTRALYTICS_VERSION)
    except Exception as exc:
        raise YOLO26OBBError(f"Invalid Ultralytics version: {version!r}") from exc
    if not minimum <= parsed < maximum:
        raise YOLO26OBBError(
            f"Supported Ultralytics versions are >={MIN_ULTRALYTICS_VERSION},<{MAX_ULTRALYTICS_VERSION}; "
            f"found {version}."
        )
    missing = [name for name, capability in (("YOLO", yolo_cls), ("OBBModel", obb_model_cls),
                                                ("E2ELoss", e2e_loss_cls), ("check_yaml", check_yaml))
               if capability is None]
    if missing:
        raise YOLO26OBBError("Installed Ultralytics is missing required capabilities: " + ", ".join(missing))
    return str(version)


def _load_ultralytics_runtime():
    """Import and validate only the Ultralytics API required by this adapter."""
    try:
        import ultralytics
        from ultralytics import YOLO
        from ultralytics.nn.tasks import OBBModel
        from ultralytics.utils.loss import E2ELoss
        from ultralytics.utils.checks import check_yaml
    except ImportError as exc:
        raise YOLO26OBBError(
            "Ultralytics training components are unavailable or incompatible. Install the app's "
            "optional training extra and restart SolarPV."
        ) from exc
    version = _validate_ultralytics_capabilities(
        ultralytics.__version__, yolo_cls=YOLO, obb_model_cls=OBBModel,
        e2e_loss_cls=E2ELoss, check_yaml=check_yaml,
    )
    return ultralytics, check_yaml, version



DEFAULT_CLASSES_PATH = resolve_bundled_path("config", "classes.json")


def _base_yaml_name(variant: str) -> str:
    # Ultralytics stores scale-agnostic YAMLs (e.g. yolo26-obb.yaml for yolo26m-obb)
    if variant.endswith("-obb") and len(variant) > 5 and variant[-5] in ("n", "s", "m", "l", "x"):
        return f"{variant[:-5]}-obb.yaml"
    return f"{variant}.yaml"


def resolve_yolo26_obb_yaml(variant: str = "yolo26m-obb") -> tuple[Path, str]:
    """Resolve the official upstream YOLO26 OBB YAML from the pinned Ultralytics package."""
    if variant not in SUPPORTED_VARIANTS:
        raise YOLO26OBBError(f"Unsupported YOLO26 OBB variant: {variant!r}")
    _ultralytics, check_yaml, _version = _load_ultralytics_runtime()
    yaml_path = Path(check_yaml(_base_yaml_name(variant)))
    if not yaml_path.is_file():
        raise YOLO26OBBError(f"Resolved YAML does not exist: {yaml_path}")
    return yaml_path, sha256_file(yaml_path)


def _detect_active_classes_from_dormant_head(model_obj: Any) -> tuple[int, ...] | None:
    """Detect active (non-dormant) class indices when untrained head rows carry HR-97 zero-init (w=0, b<=-11.5).

    Returns None when no dormant rows exist (preserving unrestricted behavior on legacy checkpoints)
    or when the model head cannot be inspected.
    """
    if model_obj is None:
        return None
    try:
        from .folder_supervision import _find_class_projection_convs_torch
        convs = _find_class_projection_convs_torch(model_obj)
    except Exception:
        return None
    if not convs:
        return None
    nc = int(getattr(convs[0], "out_channels", 0) or 0)
    if nc <= 0:
        return None
    active: list[int] = []
    dormant: list[int] = []
    for c_idx in range(nc):
        is_dormant = True
        for conv_out in convs:
            w = getattr(conv_out, "weight", None)
            b = getattr(conv_out, "bias", None)
            if w is None or c_idx >= w.shape[0]:
                is_dormant = False
                break
            w_max = float(w[c_idx].detach().abs().max().item())
            b_val = float(b[c_idx].detach().item()) if (b is not None and c_idx < b.shape[0]) else -12.0
            if not (w_max <= 1e-7 and b_val <= -11.5):
                is_dormant = False
                break
        if is_dormant:
            dormant.append(c_idx)
        else:
            active.append(c_idx)
    if dormant and active:
        return tuple(active)
    return None


def resolve_trained_classes_for_checkpoint(
    weights_path: str | Path | None,
    model_obj: Any = None,
) -> tuple[int, ...] | None:
    """Resolve the sorted model class indices actually trained for a checkpoint (or None if unknown/unrestricted)."""
    inner = getattr(model_obj, "model", model_obj) if model_obj is not None else None
    yaml_cfg = getattr(inner, "yaml", None) if inner is not None else None
    if isinstance(yaml_cfg, dict):
        raw_tc = yaml_cfg.get("heliorise_trained_classes")
        if isinstance(raw_tc, (list, tuple)) and raw_tc:
            clean = sorted({int(c) for c in raw_tc if not isinstance(c, bool) and isinstance(c, (int, float)) and int(c) >= 0})
            if clean:
                return tuple(clean)

    import json as _json_tc

    if weights_path:
        try:
            wp = Path(weights_path).expanduser().resolve()
        except OSError:
            wp = None
        if wp is not None:
            # 1. Check sibling ONNX/checkpoint sidecar metadata (<model>.onnx.metadata.json or <stem>.metadata.json)
            sidecar_candidates = [
                wp.with_name(f"{wp.name}.metadata.json"),
                wp.with_suffix(".metadata.json"),
            ]
            for sc_path in sidecar_candidates:
                if not sc_path.is_file():
                    continue
                try:
                    sc_doc = _json_tc.loads(sc_path.read_text(encoding="utf-8"))
                    if isinstance(sc_doc, dict):
                        raw_sc = sc_doc.get("trained_classes")
                        if isinstance(raw_sc, list) and raw_sc:
                            clean = sorted({
                                int(c) for c in raw_sc
                                if not isinstance(c, bool) and isinstance(c, (int, float)) and int(c) >= 0
                            })
                            if clean:
                                return tuple(clean)
                except (OSError, _json_tc.JSONDecodeError, TypeError, ValueError):
                    logging.getLogger(__name__).debug("Could not parse sidecar metadata for trained classes at %s", sc_path, exc_info=True)

            # 2. Check sibling run_metadata.json (explicit trained_classes or dataset source classes_present)
            run_dir = wp.parent.parent if wp.parent.name.casefold() == "weights" else wp.parent
            meta_file = run_dir / "run_metadata.json"
            if meta_file.is_file():
                try:
                    meta = _json_tc.loads(meta_file.read_text(encoding="utf-8"))
                    if isinstance(meta, dict):
                        raw_mtc = meta.get("trained_classes")
                        if isinstance(raw_mtc, list) and raw_mtc:
                            clean = sorted({
                                int(c) for c in raw_mtc
                                if not isinstance(c, bool) and isinstance(c, (int, float)) and int(c) >= 0
                            })
                            if clean:
                                return tuple(clean)
                        ds = meta.get("dataset") if isinstance(meta.get("dataset"), dict) else {}
                        found_cls: set[int] = set()
                        for src in (ds.get("sources") or []):
                            if not isinstance(src, dict):
                                continue
                            for key in ("classes_present_indices", "classes_present"):
                                vals = src.get(key)
                                if isinstance(vals, list):
                                    for v in vals:
                                        if not isinstance(v, bool) and isinstance(v, (int, float)) and int(v) >= 0:
                                            found_cls.add(int(v))
                        if found_cls:
                            return tuple(sorted(found_cls))
                except (OSError, _json_tc.JSONDecodeError, TypeError, ValueError):
                    logging.getLogger(__name__).debug("Could not parse run_metadata.json for trained classes at %s", meta_file, exc_info=True)

    # 3. Fallback: inspect live PyTorch model head for HR-97 zero-initialized dormant rows (w=0, b<=-11.5)
    # so standalone copied checkpoints never leak untrained classes even if run_metadata.json is absent.
    dormant_active = _detect_active_classes_from_dormant_head(
        inner if (inner is not None and hasattr(inner, "model")) else model_obj
    )
    if dormant_active:
        return dormant_active

    # Validation support is not evidence of training coverage. In particular,
    # absent validation classes must not silently disappear at deployment.
    return None


def should_validate_epoch(
    epoch_1based: int,
    total_epochs: int,
    val_period: int,
    *,
    stop_requested: bool = False,
    possible_stop: bool = False,
) -> bool:
    """Return True when validation should execute for this 1-based epoch under optional val_period."""
    period = max(1, int(val_period or 1))
    if period <= 1:
        return True
    ep = max(1, int(epoch_1based or 1))
    tot = max(0, int(total_epochs or 0))
    if ep == 1 or stop_requested or possible_stop:
        return True
    if tot > 0 and ep >= max(1, tot - 1):
        return True
    return (ep % period) == 0


def resolve_is_cuda_device(device: Any, cuda_available: bool) -> bool:
    """Shared deterministic CUDA device resolver used across both training and inference."""
    if not cuda_available or isinstance(device, bool):
        return False
    if isinstance(device, int):
        return device >= 0
    if not isinstance(device, str):
        return False
    value = device.strip().casefold()
    if value in {"", "auto", "cuda"}:
        return True
    if value in {"cpu", "mps", "npu"}:
        return False
    if value.isdigit():
        return True
    if value.startswith("cuda:"):
        return value[5:].isdigit()
    parts = [p.strip() for p in value.split(",")]
    return len(parts) > 1 and all(part.isdigit() for part in parts)


def _resolve_local_pretrained_obb_weights(variant: str, search_dirs: list[Path]) -> Path | None:
    """Locate an already-present local pretrained yolo26{scale}-obb.pt checkpoint (no network downloads)."""
    filename = f"{variant}.pt"
    seen: set[Path] = set()
    for folder in search_dirs:
        if not folder:
            continue
        try:
            cand = (Path(folder).expanduser() / filename).resolve()
        except OSError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/yolo26_obb.py:280", exc_info=True)
            continue
        if cand in seen:
            continue
        seen.add(cand)
        if cand.is_file() and cand.stat().st_size > 1024:
            return cand
    return None


def _resolve_or_download_pretrained_obb_weights(
    variant: str,
    search_dirs: list[Path],
    download_dir: Path | None = None,
) -> Path | None:
    """Locate local pretrained yolo26{scale}-obb.pt weights, or download via Ultralytics assets when online."""
    extra_dirs = list(search_dirs)
    try:
        from ultralytics import SETTINGS
        w_dir = SETTINGS.get("weights_dir") if isinstance(SETTINGS, dict) else None
        if w_dir:
            extra_dirs.append(Path(str(w_dir)))
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal fallback at line 150", exc_info=True)
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        extra_dirs.append(Path(local_app) / "Ultralytics")
    extra_dirs.append(Path.home() / ".config" / "Ultralytics")
    found = _resolve_local_pretrained_obb_weights(variant, extra_dirs)
    if found is not None:
        return found
    if (
        os.environ.get("SOLARPV_OFFLINE_ONLY", "").strip() == "1"
        or os.environ.get("PYTEST_CURRENT_TEST") is not None
    ):
        return None
    try:
        from ultralytics.utils.downloads import attempt_download_asset
        dest_dir = Path(download_dir).expanduser().resolve() if download_dir else Path(extra_dirs[0]).expanduser().resolve()
        dest_dir.mkdir(parents=True, exist_ok=True)
        target_pt = dest_dir / f"{variant}.pt"
        resolved_str = attempt_download_asset(str(target_pt))
        resolved_pt = Path(str(resolved_str)).expanduser().resolve()
        if resolved_pt.is_file() and resolved_pt.stat().st_size > 1024:
            return resolved_pt
    except Exception:
        logging.getLogger(__name__).debug("Pretrained OBB asset download skipped/unavailable for %s", variant, exc_info=True)
    return None


@dataclass(frozen=True)
class YOLO26OBBConfig:
    """Encapsulates yolo26 obbconfig state and operations."""
    variant: str = "yolo26m-obb"
    imgsz: tuple[int, int] = (1024, 1024)  # (height, width); official YOLO26-OBB scale
    rect: bool = False
    nms_free: bool = True
    max_det: int = 1000
    seed: int = 42
    device: str | int = "cpu"
    se_attention: bool = False
    nwd_loss: bool = False
    hotspot_mining: bool = False
    incomplete_label_ignore: bool = False
    incomplete_label_warmup_epochs: int | None = None
    incomplete_ignore_thresh: float = 0.35
    cls_pos_weight: float = 1.45
    freeze_bn_stats: bool = False
    one_cycle_lr: bool = False
    one_cycle_pct_start: float = 0.25
    technology_filter: str = "all"
    pretrained_backbone: bool = True
    pretrained_weights: str | None = None


try:
    import torch as _torch
    import torch.nn as _nn
    _SEModuleBase: type[Any] = _nn.Module
except ImportError:  # pragma: no cover - lightweight import fallback without torch
    _torch = None  # type: ignore[assignment]
    _nn = None  # type: ignore[assignment]
    _SEModuleBase = object


class SEChannelAttention(_SEModuleBase):  # type: ignore[misc]
    """Residual Squeeze-and-Excitation channel attention for thermal feature maps."""

    def __init__(self, channels: int, reduction: int = 16) -> None:
        if _torch is None or _nn is None:
            raise YOLO26OBBError("PyTorch is required to instantiate SEChannelAttention.")
        super().__init__()
        reduced = max(4, int(channels) // max(1, int(reduction)))
        out_proj = _nn.Conv2d(reduced, int(channels), 1, bias=True)
        # Zero-init final projection so Sigmoid(0) == 0.5 -> (2*0.5 - 1) == 0 -> exact identity y == x at step 0,
        # while non-zero alpha=0.20 ensures immediate non-zero gradients into out_proj on batch 1 (no saddle point).
        _nn.init.zeros_(out_proj.weight)
        if out_proj.bias is not None:
            _nn.init.zeros_(out_proj.bias)
        self.fc = _nn.Sequential(
            _nn.AdaptiveAvgPool2d(1),
            _nn.Conv2d(int(channels), reduced, 1, bias=True),
            _nn.SiLU(inplace=True),
            out_proj,
            _nn.Sigmoid(),
        )
        self.alpha = _nn.Parameter(_torch.full((1,), 0.20))

    def forward(self, x: Any) -> Any:
        # Pool HxW -> 1x1 in native x.dtype first, then align the tiny (B, C, 1, 1) vector to each 1x1 Conv2d's
        # bias/weight dtype & device so FP16 (`c10::Half`), BF16, and FP32 inputs work with or without autocast.
        """Execute forward on ``SEChannelAttention``."""
        pooled = self.fc[0](x)
        conv1 = self.fc[1]
        w1 = conv1.weight
        b1 = conv1.bias
        t_dtype1 = b1.dtype if b1 is not None else w1.dtype
        if pooled.device != w1.device or pooled.dtype != t_dtype1:
            pooled = pooled.to(device=w1.device, dtype=t_dtype1)
        hidden = self.fc[2](conv1(pooled))
        conv2 = self.fc[3]
        w2 = conv2.weight
        b2 = conv2.bias
        t_dtype2 = b2.dtype if b2 is not None else w2.dtype
        if hidden.device != w2.device or hidden.dtype != t_dtype2:
            hidden = hidden.to(device=w2.device, dtype=t_dtype2)
        gate = self.fc[4](conv2(hidden))
        scale_delta = 2.0 * gate.to(device=x.device, dtype=x.dtype) - 1.0
        alpha_x = self.alpha.to(dtype=x.dtype)
        if alpha_x.device != x.device:
            alpha_x = alpha_x.to(device=x.device)
        return x * (1.0 + alpha_x * scale_delta)


def _apply_head_se_pre_hook(module: Any, args: tuple[Any, ...]) -> tuple[Any, ...] | None:
    se_blocks = getattr(module, "se_blocks", None)
    if se_blocks is None or not args:
        return None
    feats = args[0]
    if not isinstance(feats, (list, tuple)) or len(feats) != len(se_blocks):
        return None
    enhanced = [se(xi) for se, xi in zip(se_blocks, feats)]
    return (enhanced, *args[1:])


def _ensure_single_se_pre_hook(head: Any) -> None:
    """Register `_apply_head_se_pre_hook` idempotently, refreshing stale unpickled copies without duplicating."""
    hooks = getattr(head, "_forward_pre_hooks", None)
    if isinstance(hooks, dict):
        matched_keys = [
            k for k, fn in list(hooks.items())
            if fn is _apply_head_se_pre_hook or getattr(fn, "__name__", "") == "_apply_head_se_pre_hook"
        ]
        if matched_keys:
            first_k = matched_keys[0]
            hooks[first_k] = _apply_head_se_pre_hook
            for extra_k in matched_keys[1:]:
                hooks.pop(extra_k, None)
            return
    head.register_forward_pre_hook(_apply_head_se_pre_hook)


def attach_se_attention_to_nn_model(inner: Any, *, reduction: int = 16) -> bool:
    """Attach (or re-register) optional residual SE channel attention on an inner YOLO OBB module."""
    import torch.nn as nn

    layers = getattr(inner, "model", None)
    if not layers:
        return False
    head = layers[-1]
    if hasattr(head, "se_blocks"):
        _ensure_single_se_pre_hook(head)
        if isinstance(getattr(inner, "yaml", None), dict):
            inner.yaml["se_attention"] = True
        return True
    cv3 = getattr(head, "cv3", None)
    if not cv3:
        return False
    channels_list: list[int] = []
    for branch in cv3:
        in_ch = next((m.in_channels for m in branch.modules() if isinstance(m, nn.Conv2d)), None)
        if not isinstance(in_ch, int) or in_ch <= 0:
            return False
        channels_list.append(in_ch)
    try:
        _p0 = next(head.parameters())
        device, param_dtype = _p0.device, _p0.dtype
    except StopIteration:
        device, param_dtype = "cpu", (_torch.float32 if _torch is not None else None)
    se_list = nn.ModuleList([SEChannelAttention(ch, reduction=reduction) for ch in channels_list])
    head.se_blocks = se_list.to(device=device, dtype=param_dtype) if param_dtype is not None else se_list.to(device)
    _ensure_single_se_pre_hook(head)
    if isinstance(getattr(inner, "yaml", None), dict):
        inner.yaml["se_attention"] = True
    return True


def attach_se_attention(yolo_model: Any, *, reduction: int = 16) -> bool:
    """Attach optional residual SE channel attention to the YOLO26-OBB head inputs."""
    inner = getattr(yolo_model, "model", None)
    return attach_se_attention_to_nn_model(inner, reduction=reduction) if inner is not None else False


@dataclass(frozen=True)
class ModelReleaseMetadata:
    """Encapsulates model release metadata state and operations."""
    variant: str
    ultralytics_version: str
    yaml_path: str
    yaml_sha256: str
    class_map_hash: str
    num_classes: int
    imgsz: tuple[int, int]
    rect: bool
    nms_free: bool = True
    max_det: int = 1000
    onnx_path: str | None = None
    onnx_sha256: str | None = None


class YOLO26OBBAdapter:
    """Adapter for the unchanged pinned YOLO26 OBB baseline."""

    def __init__(
        self,
        config: YOLO26OBBConfig | None = None,
        class_map: ClassMap | None = None,
        model_yaml_dir: str | Path | None = None,
    ):
        self.config = config or YOLO26OBBConfig()
        self.class_map = class_map or load_class_map(DEFAULT_CLASSES_PATH)
        self.class_names_expected = [self.class_map.model_by_index[i]["name"] for i in sorted(self.class_map.model_by_index)]
        validate_class_names(self.class_names_expected, source="model class map")
        self.yaml_path, self.yaml_sha256 = resolve_yolo26_obb_yaml(self.config.variant)
        try:
            import ultralytics
            self.ultralytics_version = str(ultralytics.__version__)
        except ImportError:
            self.ultralytics_version = MIN_ULTRALYTICS_VERSION
        # Keep generated model YAMLs in persistent application storage, not the OS temp folder.
        # Ultralytics may reopen this path later when train() starts, after build_model() returns.
        self.model_yaml_dir = Path(model_yaml_dir).expanduser() if model_yaml_dir else self._default_model_yaml_dir()
        self.generated_yaml_path: Path | None = None
        self.model: Any = None
        self.predict_imgsz: tuple[int, int] = tuple(int(v) for v in self.config.imgsz)
        self._checkpoint_validated_with_nms: bool | None = None
        self._logged_head_parity_fallback: bool = False

    @staticmethod
    def _default_model_yaml_dir() -> Path:
        """Return a persistent cache directory when the caller does not provide app storage."""
        app_home = os.environ.get("SOLARPV_HOME")
        if app_home:
            return Path(app_home).expanduser() / "cache" / "model_yamls"
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "SolarPV_Thermography_AI" / "cache" / "model_yamls"
        cache_home = os.environ.get("XDG_CACHE_HOME")
        if cache_home:
            return Path(cache_home) / "SolarPV_Thermography_AI" / "model_yamls"
        return Path.home() / ".cache" / "SolarPV_Thermography_AI" / "model_yamls"

    def _write_persistent_model_yaml(self, cfg: dict[str, Any]) -> Path:
        """Write the configured YOLO model YAML atomically and keep it for later Ultralytics reads."""
        import yaml

        self.model_yaml_dir.mkdir(parents=True, exist_ok=True)
        yaml_text = yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True)
        digest = hashlib.sha256(yaml_text.encode("utf-8")).hexdigest()[:16]
        target = self.model_yaml_dir / f"{self.config.variant}_{digest}.yaml"
        if not target.is_file() or target.read_text(encoding="utf-8") != yaml_text:
            from .core.filesystem import atomic_write_text
            atomic_write_text(target, yaml_text, mode=0o644)
        self.generated_yaml_path = target.resolve()
        return self.generated_yaml_path

    @property
    def class_names(self) -> list[str]:
        """Return the ordered class names from the loaded/trained checkpoint."""
        names = getattr(self.model, "names", None) if self.model is not None else None
        if isinstance(names, dict):
            try:
                return [str(names[index]) for index in sorted(names, key=lambda value: int(value))]
            except (KeyError, TypeError, ValueError):
                return [str(value) for _, value in sorted(names.items(), key=lambda item: str(item[0]))]
        if isinstance(names, (list, tuple)):
            return [str(value) for value in names]
        return [self.class_map.model_by_index[index]["name"] for index in sorted(self.class_map.model_by_index)]

    @staticmethod
    def _normalise_imgsz(value: Any) -> tuple[int, int] | None:
        """Normalize Ultralytics checkpoint imgsz metadata to (height, width)."""
        if isinstance(value, (int, float)) and int(value) >= 64:
            size = int(value)
            return size, size
        if isinstance(value, (list, tuple)) and len(value) == 2:
            try:
                height, width = int(value[0]), int(value[1])
            except (TypeError, ValueError, OverflowError):
                return None
            if height >= 64 and width >= 64:
                return height, width
        return None

    def _checkpoint_image_size(self) -> tuple[int, int]:
        """Read the training image size from checkpoint metadata when available."""
        candidates: list[Any] = []
        checkpoint = getattr(self.model, "ckpt", None)
        if isinstance(checkpoint, dict):
            # Prefer explicit saved training arguments over runtime defaults.
            for key in ("train_args", "args"):
                saved_args = checkpoint.get(key)
                if isinstance(saved_args, dict):
                    candidates.append(saved_args.get("imgsz"))
        for attribute in ("args", "overrides"):
            saved_args = getattr(self.model, attribute, None)
            if isinstance(saved_args, dict):
                candidates.append(saved_args.get("imgsz"))
            elif saved_args is not None:
                candidates.append(getattr(saved_args, "imgsz", None))
        for value in candidates:
            normalized = self._normalise_imgsz(value)
            if normalized is not None:
                return normalized
        # Older checkpoints may not contain train_args; use the configured
        # project fallback (1024x1024 for this release) rather than tile size.
        return tuple(int(v) for v in self.config.imgsz)

    def _resolve_checkpoint_validated_nms(self) -> bool | None:
        """Detect whether a loaded YOLO26-OBB checkpoint was validated on one2many+NMS (True) or one2one (False)."""
        checkpoint = getattr(self.model, "ckpt", None)
        train_args = None
        if isinstance(checkpoint, dict):
            for key in ("train_args", "args"):
                cand = checkpoint.get(key)
                if isinstance(cand, dict):
                    train_args = cand
                    break
        if isinstance(train_args, dict) and "nms" in train_args:
            saved_nms = train_args.get("nms")
            if saved_nms is False:
                return False
            if saved_nms in (None, True):
                inner = getattr(self.model, "model", None)
                layers = getattr(inner, "model", None)
                head = layers[-1] if (hasattr(layers, "__getitem__") and len(layers) > 0) else None
                if head is not None:
                    head_end2end = getattr(head, "end2end", None)
                    if head_end2end is None:
                        head_end2end = getattr(head, "_end2end", None)
                    if head_end2end is False:
                        return True
                if saved_nms is True:
                    return True
        return None

    def _effective_predict_nms(self) -> bool:
        """Match inference head selection to the checkpoint's validated head unless overridden via env."""
        default_nms = not bool(self.config.nms_free)
        force_nms_free = str(os.environ.get("SOLARPV_FORCE_NMS_FREE", "")).strip().lower() in {"1", "true", "yes", "on"}
        if not default_nms and not force_nms_free and getattr(self, "_checkpoint_validated_with_nms", None) is True:
            if not getattr(self, "_logged_head_parity_fallback", False):
                import logging
                logging.getLogger(__name__).warning(
                    "HR-88-HEAD-PARITY: Loaded checkpoint was validated on the one-to-many + NMS head "
                    "(train_args.nms=None/True, head.end2end=False); using one-to-many + NMS parity "
                    "(set SOLARPV_FORCE_NMS_FREE=1 to force the one-to-one head)."
                )
                self._logged_head_parity_fallback = True
            return True
        return default_nms

    def build_model(
        self,
        weights: str | Path | None = None,
        *,
        allow_legacy_finetune: bool = False,
        strict_variant: bool = True,
    ) -> Any:
        """Construct the official YOLO26 OBB model with the configured or checkpoint taxonomy."""
        try:
            from ultralytics import YOLO
        except ImportError as exc:
            raise YOLO26OBBError(
                "Ultralytics is not installed in this application environment. Close the app, run "
                "Install_Training_Components.bat from the extracted application folder, wait for "
                "the installer to finish successfully, then restart the app."
            ) from exc

        self._legacy_unused_index = False
        self._checkpoint_validated_with_nms = None
        self._logged_head_parity_fallback = False
        if weights is not None:
            w_path = Path(weights)
            if not w_path.is_file():
                raise YOLO26OBBError(f"Weights file not found: {w_path}")
            self.model = YOLO(str(w_path), task="obb")
            self.predict_imgsz = self._checkpoint_image_size()
            self._checkpoint_validated_with_nms = self._resolve_checkpoint_validated_nms()
            # Enforce the selected model scale when the checkpoint retains its model YAML metadata.
            checkpoint_yaml = getattr(getattr(self.model, "model", None), "yaml", {}) or {}
            checkpoint_scale = checkpoint_yaml.get("scale") if isinstance(checkpoint_yaml, dict) else None
            expected_scale = self.config.variant.replace("yolo26", "").replace("-obb", "")
            if checkpoint_scale and str(checkpoint_scale).lower() != expected_scale:
                norm_scale = str(checkpoint_scale).lower()
                aligned_variant = f"yolo26{norm_scale}-obb"
                if not strict_variant and aligned_variant in SUPPORTED_VARIANTS:
                    self.config = replace(self.config, variant=aligned_variant)
                    self.yaml_path, self.yaml_sha256 = resolve_yolo26_obb_yaml(self.config.variant)
                else:
                    self.model = None
                    raise YOLO26OBBError(
                        f"The selected checkpoint is YOLO26-{str(checkpoint_scale).upper()}-OBB, but the chosen run variant "
                        f"is YOLO26-{expected_scale.upper()}-OBB. Select a matching checkpoint or start from the selected architecture."
                    )
            # This release intentionally does not load the retired four-class model profile.
            checkpoint_names = self.class_names
            compatible_legacy = False
            if checkpoint_names != self.class_names_expected:
                legacy = load_legacy_v1_class_map()
                legacy_names = [legacy.model_by_index[i]["name"] for i in range(len(legacy.model_by_index))]
                compatible_legacy = (
                    checkpoint_names == legacy_names
                    and self.class_map.hash == load_class_map(DEFAULT_CLASSES_PATH).hash
                    and self.class_map.profile == "solar_pv_qc_full_taxonomy_v2"
                )
            self._legacy_unused_index = compatible_legacy
            if checkpoint_names != self.class_names_expected and not compatible_legacy:
                self.model = None
                raise YOLO26OBBError(
                    "Checkpoint class mapping does not match the complete configured QC taxonomy. "
                    f"Expected {len(self.class_names_expected)} classes in stable order; "
                    f"checkpoint contains {len(checkpoint_names)} classes. Train a new v2.1.6 model."
                )
        else:
            import yaml

            nc = len(self.class_map.model_by_index)
            with self.yaml_path.open("r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f)
            cfg["nc"] = nc
            scale = self.config.variant.replace("yolo26", "").replace("-obb", "")
            if scale in ("n", "s", "m", "l", "x"):
                cfg["scale"] = scale
            # Persist custom training options inside the generated YAML so multi-GPU DDP
            # spawn workers and subprocesses never lose thread-local flags (BUG-07).
            self._pretrained_backbone_path = None
            pretrained_candidate: Path | None = None
            if bool(self.config.pretrained_backbone):
                if self.config.pretrained_weights and str(self.config.pretrained_weights).strip():
                    explicit_pt = Path(str(self.config.pretrained_weights).strip()).expanduser()
                    if explicit_pt.is_file():
                        pretrained_candidate = explicit_pt.resolve()
                if pretrained_candidate is None:
                    cache_pretrained_dir = self.model_yaml_dir.parent / "pretrained"
                    search_roots = [
                        cache_pretrained_dir,
                        self.model_yaml_dir.parent.parent / "models",
                        self.model_yaml_dir.parent.parent / "weights",
                        Path.cwd(),
                    ]
                    pretrained_candidate = _resolve_or_download_pretrained_obb_weights(
                        self.config.variant, search_roots, download_dir=cache_pretrained_dir
                    )
            cfg["heliorise_train_options"] = {
                "se_attention": bool(self.config.se_attention),
                "nwd_loss": bool(self.config.nwd_loss),
                "hotspot_mining": self.config.hotspot_mining,
                "incomplete_label_ignore": bool(self.config.incomplete_label_ignore),
                "incomplete_ignore_thresh": max(0.20, min(0.90, float(getattr(self.config, "incomplete_ignore_thresh", 0.35) or 0.35))),
                "cls_pos_weight": max(0.5, min(4.0, float(getattr(self.config, "cls_pos_weight", 1.45) or 1.45))),
                "incomplete_label_warmup_epochs": (
                    None
                    if self.config.incomplete_label_warmup_epochs is None
                    else max(0, int(self.config.incomplete_label_warmup_epochs))
                ),
                "freeze_bn_stats": bool(self.config.freeze_bn_stats),
                "one_cycle_lr": bool(self.config.one_cycle_lr),
                "one_cycle_pct_start": max(0.05, min(0.50, float(self.config.one_cycle_pct_start or 0.25))),
                "pretrained_weights_path": str(pretrained_candidate) if pretrained_candidate is not None else None,
            }

            # Do not use NamedTemporaryFile here. Ultralytics can reopen the model YAML
            # during train(), after this method has returned. Keep the file in app cache.
            persistent_yaml = self._write_persistent_model_yaml(cfg)
            self.model = YOLO(str(persistent_yaml), task="obb")
            if pretrained_candidate is not None:
                try:
                    # Ultralytics Model.load transfers shape-compatible backbone/neck tensors
                    # while keeping the 41-class cv3/one2one_cv3 classification heads fresh.
                    self.model.load(str(pretrained_candidate))
                    self._pretrained_backbone_path = str(pretrained_candidate)
                except Exception:
                    import logging
                    logging.getLogger(__name__).warning(
                        "Could not transfer pretrained OBB backbone from %s; continuing with fresh YAML weights.",
                        pretrained_candidate,
                        exc_info=True,
                    )
            self.predict_imgsz = tuple(int(v) for v in self.config.imgsz)
            self.model.model.names = {
                idx: info["name"] for idx, info in self.class_map.model_by_index.items()
            }
        layers = getattr(getattr(self.model, "model", None), "model", None)
        inner_head = getattr(layers[-1], "se_blocks", None) if hasattr(layers, "__getitem__") and len(layers) > 0 else None
        loaded_yaml = getattr(getattr(self.model, "model", None), "yaml", {}) or {}
        yaml_se = bool(loaded_yaml.get("se_attention")) if isinstance(loaded_yaml, dict) else False
        if self.config.se_attention or inner_head is not None or yaml_se:
            attach_se_attention(self.model)
        if getattr(self.model, "model", None) is not None:
            # HR-78-FP32-INFER-PARITY: Keep inference weights/buffers in FP32 (matching v2.9.59 and trainer)
            # unless SOLARPV_INFERENCE_FP16=1 is explicitly enabled; wrap Attention in FP32 when FP16 is opted in.
            opt_in_fp16 = str(os.environ.get("SOLARPV_INFERENCE_FP16", "")).strip().lower() in {"1", "true", "yes", "on"}
            if weights is not None and _torch is not None and hasattr(self.model.model, "modules"):
                if not opt_in_fp16:
                    try:
                        with _torch.no_grad():
                            for _m in self.model.model.modules():
                                for _pn, _pv in list(getattr(_m, "_parameters", {}).items()):
                                    if isinstance(_pv, _torch.Tensor) and _pv.is_floating_point() and _pv.dtype != _torch.float32:
                                        _m._parameters[_pn] = _torch.nn.Parameter(
                                            _pv.detach().float(), requires_grad=_pv.requires_grad
                                        )
                                for _bn, _bv in list(getattr(_m, "_buffers", {}).items()):
                                    if isinstance(_bv, _torch.Tensor) and _bv.is_floating_point() and _bv.dtype != _torch.float32:
                                        _m._buffers[_bn] = _bv.detach().float()
                    except Exception:
                        logging.getLogger(__name__).debug("FP32 inference weight unification skipped", exc_info=True)
                else:
                    try:
                        from .folder_supervision import _wrap_attention_modules_fp32
                        _wrap_attention_modules_fp32(self.model.model)
                    except Exception:
                        logging.getLogger(__name__).debug("FP32 Attention wrapper skipped for opt-in FP16 inference", exc_info=True)
            self.model.model._nwd_loss_weight = 0.25 if self.config.nwd_loss else 0.0
            self.model.model._incomplete_label_ignore = bool(self.config.incomplete_label_ignore)
            self.model.model._incomplete_ignore_thresh = max(0.20, min(0.90, float(getattr(self.config, "incomplete_ignore_thresh", 0.35) or 0.35)))
            self.model.model._cls_pos_weight = max(0.5, min(4.0, float(getattr(self.config, "cls_pos_weight", 1.45) or 1.45)))
            if self.config.incomplete_label_warmup_epochs is not None:
                self.model.model._incomplete_label_warmup_epochs = max(0, int(self.config.incomplete_label_warmup_epochs))
            self.model.model._freeze_bn_stats = bool(self.config.freeze_bn_stats)
            self.model.model._one_cycle_lr = bool(self.config.one_cycle_lr)
            self.model.model._one_cycle_pct_start = max(0.05, min(0.50, float(self.config.one_cycle_pct_start or 0.25)))
        return self.model

    def predict_batch(
        self,
        images: list[np.ndarray],
        *,
        conf: float = 0.25,
        iou: float = 0.45,
    ) -> list[list[OBBDetection]]:
        """Run one bounded in-memory batch and return detections per source image.

        Callers must pass small chunks (not an entire directory). The pinned
        Ultralytics in-memory loader treats the supplied list as one batch.
        """
        if self.model is None:
            raise YOLO26OBBError("Call build_model() before predict_batch()")
        if not images:
            return []
        # The inference pipeline normalizes source data to RGB. Ultralytics expects
        # NumPy colour inputs in BGR order and converts them internally to RGB, so
        # reverse exactly once here. Repeated-channel thermal grayscale is unchanged.
        model_inputs = [
            np.ascontiguousarray(image[:, :, 2::-1]) if image.ndim == 3 and image.shape[2] >= 3 else image
            for image in images
        ]
        from contextlib import nullcontext
        # HR-78-FP32-INFER-PARITY: Default to FP32 inference (matching SolarPV v2.9.59 & Ultralytics predict)
        # because unguarded CUDA FP16 overflows YOLO26 PSA Attention and triggers false-class explosions.
        # Opt into FP16 explicitly with SOLARPV_INFERENCE_FP16=1.
        opt_in_fp16 = str(os.environ.get("SOLARPV_INFERENCE_FP16", "")).strip().lower() in {"1", "true", "yes", "on"}
        use_half = False
        if opt_in_fp16:
            try:
                cuda_avail = bool(_torch is not None and _torch.cuda.is_available())
                if resolve_is_cuda_device(self.config.device, cuda_avail):
                    use_half = True
            except Exception:
                use_half = False
        fp16_kw = getattr(self, "_resolved_fp16_kw", None)
        if fp16_kw is None or getattr(self, "_resolved_fp16_flag", None) != use_half:
            if not use_half:
                fp16_kw = {}
            else:
                fp16_kw = {"half": True}
                try:
                    from ultralytics.cfg import DEFAULT_CFG_DICT as _ucfg_dict
                    if "quantize" in _ucfg_dict:
                        dq = _ucfg_dict.get("quantize")
                        if isinstance(dq, bool):
                            fp16_kw = {"quantize": True}
                        elif isinstance(dq, int):
                            fp16_kw = {"quantize": 16}
                        else:
                            import inspect as _u_insp
                            import ultralytics.cfg as _u_cfg_mod
                            _u_src = _u_insp.getsource(_u_cfg_mod)
                            if '"fp16"' in _u_src or "'fp16'" in _u_src:
                                fp16_kw = {"quantize": "fp16"}
                            elif "16" in _u_src:
                                fp16_kw = {"quantize": 16}
                            else:
                                fp16_kw = {"quantize": True}
                except Exception:
                    fp16_kw = {"half": True}
            self._resolved_fp16_kw = fp16_kw
            self._resolved_fp16_flag = use_half

        effective_nms = self._effective_predict_nms()
        infer_ctx = _torch.inference_mode() if (_torch is not None and hasattr(_torch, "inference_mode")) else nullcontext()
        with infer_ctx:
            try:
                results = self.model.predict(
                    model_inputs,
                    imgsz=list(self.predict_imgsz),
                    conf=conf,
                    iou=iou,
                    nms=effective_nms,
                    max_det=self.config.max_det,
                    device=self.config.device,
                    rect=self.config.rect,
                    stream=False,
                    verbose=False,
                    **fp16_kw,
                )
            except (TypeError, ValueError, KeyError):
                if "quantize" not in fp16_kw:
                    raise
                fp16_kw = {"half": True} if use_half else {}
                self._resolved_fp16_kw = fp16_kw
                results = self.model.predict(
                    model_inputs,
                    imgsz=list(self.predict_imgsz),
                    conf=conf,
                    iou=iou,
                    nms=effective_nms,
                    max_det=self.config.max_det,
                    device=self.config.device,
                    rect=self.config.rect,
                    stream=False,
                    verbose=False,
                    **fp16_kw,
                )
        if results is None:
            return [[] for _ in images]
        if not isinstance(results, (list, tuple)):
            results = list(results)
        if len(results) != len(images):
            raise YOLO26OBBError(
                f"YOLO returned {len(results)} result objects for a batch of {len(images)} images."
            )

        batch_detections: list[list[OBBDetection]] = []
        for result in results:
            obb = getattr(result, "obb", None)
            if obb is None or len(obb) == 0:
                batch_detections.append([])
                continue
            xywhr = obb.xywhr.detach().cpu().numpy()
            confs = obb.conf.detach().cpu().numpy()
            clss = obb.cls.detach().cpu().numpy().astype(int)
            detections: list[OBBDetection] = []
            for (cx, cy, w, h, angle_rad), score, cls_id in zip(xywhr, confs, clss):
                # The archived taxonomy's unused slot must never become a CB prediction.
                if getattr(self, "_legacy_unused_index", False) and int(cls_id) == 33:
                    continue
                polygon = xywha_to_polygon(float(cx), float(cy), float(w), float(h), float(angle_rad))
                detections.append(OBBDetection(
                    polygon=tuple((float(x), float(y)) for x, y in polygon),
                    confidence=float(score),
                    class_index=int(cls_id),
                ))
            batch_detections.append(detections)
        return batch_detections

    def predict(
        self,
        image: np.ndarray,
        *,
        conf: float = 0.25,
        iou: float = 0.45,
    ) -> list[OBBDetection]:
        """Run inference on one (H, W, 3) image using the shared batch adapter."""
        return self.predict_batch([image], conf=conf, iou=iou)[0]

    def train(
        self,
        data_yaml: str | Path,
        *,
        epochs: int = 1,
        batch: int = 2,
        project: str | Path = "runs/obb",
        name: str = "pv_yolo26m_obb",
        exist_ok: bool = True,
        amp: bool = False,
        workers: int = 0,
        cancel_file: str | Path | None = None,
        pause_file: str | Path | None = None,
        on_pause_state: Any | None = None,
        mirror_metrics_dir: str | Path | None = None,
        stage_info: dict[str, Any] | None = None,
        val_period: int = 1,
        **overrides: Any,
    ) -> Any:
        """Run OBB training with the configured rectangular-batching policy.

        ``overrides`` are extra Ultralytics train arguments (from the Training Parameters panel).
        They replace the pinned defaults of the same name, except ``imgsz`` which always follows
        the configured native tile size.
        """
        # Reject invalid or unsafe dataset metadata before constructing a model or touching the GPU.
        try:
            from .supervision import validate_training_artifacts
            validate_training_artifacts(data_yaml)
        except Exception as exc:
            raise YOLO26OBBError(f"Prepared training data failed supervision validation: {exc}") from exc
        if self.model is None:
            self.build_model()
        if getattr(self, '_legacy_unused_index', False) and overrides.get('resume'):
            raise YOLO26OBBError('Legacy taxonomy requires fine-tuning, not optimizer resume.')
        kwargs: dict[str, Any] = dict(
            data=str(data_yaml),
            epochs=epochs,
            batch=batch,
            imgsz=list(self.config.imgsz),
            rect=self.config.rect,
            # Fine-tuning a legacy checkpoint should also validate its working head.
            nms=self._effective_predict_nms(),
            seed=self.config.seed,
            device=self.config.device,
            project=str(project),
            name=name,
            exist_ok=exist_ok,
            amp=amp,
            workers=workers,
            verbose=False,
        )
        for protected_key in ("data", "imgsz", "trainer", "task", "model"):
            overrides.pop(protected_key, None)
        kwargs.update(overrides)
        kwargs["data"] = str(Path(data_yaml).expanduser().resolve())
        kwargs["imgsz"] = (
            int(self.config.imgsz[0])
            if len(self.config.imgsz) == 2 and int(self.config.imgsz[0]) == int(self.config.imgsz[1])
            else list(self.config.imgsz)
        )
        # Always use the app's folder-mask-aware trainer. A stock trainer would silently
        # interpret every unlabelled class as absent and invalidate partial supervision.
        from contextlib import nullcontext
        from . import folder_supervision as _fs
        get_folder_supervision_trainer = _fs.get_folder_supervision_trainer
        active_training_model_options = getattr(_fs, "active_training_model_options", None)
        cancel_path = Path(cancel_file).expanduser().resolve() if cancel_file else None
        pause_path = Path(pause_file).expanduser().resolve() if pause_file else None
        mirror_path = Path(mirror_metrics_dir).expanduser().resolve() if mirror_metrics_dir else None
        callbacks = []
        from .training_control import TrainingCancelled, is_training_cancel_requested, wait_if_training_paused

        if is_training_cancel_requested(cancel_path):
            raise TrainingCancelled("Training cancelled before Ultralytics trainer start.")

        def request_safe_stop(trainer: Any) -> None:
            # HR-90-TRAINING-CANCEL-UNSTUCK: Setting trainer.stop=True alone does NOT break
            # Ultralytics out of the inner batch loop and actually triggers validate() + final_eval().
            # Raise TrainingCancelled(BaseException) immediately at the safe callback boundary.
            if is_training_cancel_requested(cancel_path):
                if trainer is not None:
                    try:
                        trainer.stop = True
                    except Exception:
                        logging.getLogger(__name__).debug("Could not set trainer.stop on cancel", exc_info=True)
                if callable(on_pause_state):
                    try:
                        on_pause_state("cancelling")
                    except Exception:
                        logging.getLogger(__name__).debug("Cancel state callback failed", exc_info=True)
                raise TrainingCancelled("Training cancelled at safe batch/epoch boundary.")

        def wait_at_safe_boundary(trainer: Any) -> None:
            # Pause only after a batch has finished (before the next batch starts).
            # A cancel signal interrupts a pause immediately and raises TrainingCancelled.
            wait_if_training_paused(
                trainer, pause_file=pause_path, cancel_file=cancel_path,
                on_state_change=on_pause_state,
                raise_on_cancel=True,
            )

        telemetry_state: dict[str, Any] = {
            "last_publish_monotonic": 0.0,
            "last_classwise_sig": None,
            "epoch_idx": -1,
            "batch_in_epoch": 0,
        }

        def _write_telemetry_snapshot(trainer: Any, *, force: bool = False) -> None:
            import time
            now = time.monotonic()
            if not force and now - telemetry_state["last_publish_monotonic"] < 1.5:
                return
            telemetry_state["last_publish_monotonic"] = now
            cur_b = int(telemetry_state.get("batch_in_epoch", 0) or 0)
            tot_b = int(getattr(trainer, "nb", 0) or 0)
            if not tot_b:
                tl = getattr(trainer, "train_loader", None)
                if tl is not None:
                    try:
                        tot_b = len(tl)
                    except Exception:
                        tot_b = 0
            try:
                from .training_live_metrics import write_live_batch_metrics
                write_live_batch_metrics(
                    trainer, stage_info=stage_info, batch_override=cur_b, batches_override=tot_b
                )
                if mirror_path is not None:
                    save_dir = getattr(trainer, "save_dir", None)
                    if not save_dir or Path(save_dir).expanduser().resolve() != mirror_path:
                        write_live_batch_metrics(
                            trainer, run_dir=mirror_path, stage_info=stage_info,
                            batch_override=cur_b, batches_override=tot_b,
                        )
            except Exception:
                import logging
                logging.getLogger(__name__).debug("Could not publish live batch metrics", exc_info=True)

        def on_epoch_start_telemetry(trainer: Any) -> None:
            telemetry_state["epoch_idx"] = int(getattr(trainer, "epoch", 0) or 0)
            telemetry_state["batch_in_epoch"] = 0
            _write_telemetry_snapshot(trainer, force=True)

        def publish_live_batch_metrics(trainer: Any, *, force: bool = False) -> None:
            cur_ep = int(getattr(trainer, "epoch", 0) or 0)
            if cur_ep != telemetry_state.get("epoch_idx"):
                telemetry_state["epoch_idx"] = cur_ep
                telemetry_state["batch_in_epoch"] = 0
            telemetry_state["batch_in_epoch"] = int(telemetry_state.get("batch_in_epoch", 0) or 0) + 1
            _write_telemetry_snapshot(trainer, force=force or telemetry_state["batch_in_epoch"] == 1)

        eff_val_period = max(1, min(50, int(val_period or 1)))
        val_schedule_state: dict[str, Any] = {"orig_val": None}

        def apply_val_period_schedule(trainer: Any) -> None:
            """Optionally skip intermediate validation passes while preserving Epoch 1, final 2 epochs, CSV columns & best.pt."""
            if eff_val_period <= 1:
                return
            args_obj = getattr(trainer, "args", None)
            if args_obj is None or not hasattr(args_obj, "val"):
                return
            if val_schedule_state["orig_val"] is None:
                val_schedule_state["orig_val"] = bool(getattr(args_obj, "val", True))
            if not val_schedule_state["orig_val"]:
                return
            ep_1based = int(getattr(trainer, "epoch", 0) or 0) + 1
            tot_ep = int(getattr(trainer, "epochs", 0) or 0)
            stop_req = bool(getattr(trainer, "stop", False))
            poss_stop = bool(getattr(getattr(trainer, "stopper", None), "possible_stop", False))
            run_val = should_validate_epoch(
                ep_1based,
                tot_ep,
                eff_val_period,
                stop_requested=stop_req,
                possible_stop=poss_stop,
            )
            args_obj.val = bool(run_val)
            if not run_val:
                # Keep trainer.metrics intact so results.csv preserves full column width,
                # while setting fitness=None so EarlyStopping & save_model() ignore skipped epochs.
                trainer.fitness = None

        def restore_val_period_flag(trainer: Any) -> None:
            if val_schedule_state["orig_val"] is not None:
                args_obj = getattr(trainer, "args", None)
                if args_obj is not None and hasattr(args_obj, "val"):
                    args_obj.val = bool(val_schedule_state["orig_val"])

        def publish_epoch_metrics(trainer: Any) -> None:
            live = getattr(trainer, "model", None)
            live = getattr(live, "module", live)
            if getattr(live, "_hotspot_index", None) is not None:
                import logging
                count = int(getattr(live, "_hotspot_mined", 0))
                live._hotspot_mined = 0
                logging.getLogger(__name__).info(
                    "Hotspot mining boosted %d background anchors across training heads this epoch", count
                )
            _write_telemetry_snapshot(trainer, force=True)

        def publish_classwise_validation_metrics(cb_source: Any) -> None:
            try:
                import logging
                from .training_live_metrics import extract_classwise_metrics, format_classwise_log, write_classwise_metrics
                is_trainer_cb = hasattr(cb_source, "validator")
                trainer_obj = cb_source if is_trainer_cb else getattr(self.model, "trainer", None)
                resolved_epoch: int | None = None
                tot_ep = 0
                for ep_holder in (cb_source, trainer_obj):
                    if ep_holder is not None and hasattr(ep_holder, "epoch"):
                        resolved_epoch = max(1, int(getattr(ep_holder, "epoch", 0) or 0) + 1)
                        tot_ep = int(getattr(ep_holder, "epochs", 0) or 0)
                        if tot_ep > 0:
                            resolved_epoch = min(resolved_epoch, tot_ep)
                        break
                save_dir = getattr(trainer_obj, "save_dir", None) or mirror_path or getattr(cb_source, "save_dir", None)
                val_enabled = bool(getattr(getattr(trainer_obj, "args", None), "val", True))
                is_final_ep = bool(tot_ep > 0 and resolved_epoch is not None and resolved_epoch >= tot_ep)
                tech_filter_cfg = str(getattr(self.config, "technology_filter", "") or "all")
                if is_trainer_cb and not (val_enabled or is_final_ep):
                    return
                extracted = extract_classwise_metrics(cb_source, epoch=resolved_epoch)
                if extracted is None:
                    return
                cw_sig = (
                    extracted.get("epoch"),
                    (stage_info or {}).get("index"),
                    tuple(
                        (r.get("class_index"), r.get("instances"), r.get("map50"), r.get("map50_95"))
                        for r in (extracted.get("classes") or [])
                        if r.get("map50") is not None
                    ),
                )
                # Deduplicate on_val_end + on_fit_epoch_end BEFORE disk writes & logging (BUG-05).
                if cw_sig == telemetry_state.get("last_classwise_sig"):
                    return
                telemetry_state["last_classwise_sig"] = cw_sig
                payload = write_classwise_metrics(
                    cb_source,
                    run_dir=save_dir,
                    stage_info=stage_info,
                    epoch=resolved_epoch,
                    technology_filter=tech_filter_cfg,
                    extracted_payload=extracted,
                )
                if mirror_path is not None and save_dir:
                    resolved_save = Path(save_dir).expanduser().resolve()
                    if resolved_save != mirror_path:
                        if payload is not None:
                            write_classwise_metrics(
                                cb_source,
                                run_dir=mirror_path,
                                stage_info=stage_info,
                                epoch=resolved_epoch,
                                technology_filter=tech_filter_cfg,
                                extracted_payload=extracted,
                            )
                        src_csv = resolved_save / "results.csv"
                        if src_csv.is_file():
                            import shutil as _shutil
                            import time as _t_copy
                            for _cp_try in range(4):
                                try:
                                    _shutil.copy2(src_csv, mirror_path / "results.csv")
                                    break
                                except OSError:
                                    if _cp_try >= 3:
                                        logging.getLogger(__name__).debug("Transient lock copying results.csv to mirror dir", exc_info=True)
                                    else:
                                        _t_copy.sleep(0.05 * (_cp_try + 1))
                if payload is not None:
                    log_payload = dict(payload)
                    if isinstance(log_payload.get("classes"), list):
                        log_payload["classes"] = [r for r in log_payload["classes"] if not r.get("consolidated_into")]
                    table_text = format_classwise_log(log_payload)
                    tr_logger = logging.getLogger("thermoai.training")
                    if tr_logger.hasHandlers():
                        tr_logger.info("%s", table_text)
                    else:
                        print(table_text, flush=True)
            except Exception:
                import logging
                logging.getLogger(__name__).warning("Could not publish classwise validation metrics", exc_info=True)

        callbacks.append(("on_pretrain_routine_start", request_safe_stop))
        callbacks.append(("on_pretrain_routine_end", request_safe_stop))
        callbacks.append(("on_train_epoch_start", request_safe_stop))
        callbacks.append(("on_train_epoch_start", on_epoch_start_telemetry))
        callbacks.append(("on_train_batch_start", wait_at_safe_boundary))
        callbacks.append(("on_train_batch_end", publish_live_batch_metrics))
        callbacks.append(("on_train_batch_end", request_safe_stop))
        callbacks.append(("on_train_epoch_end", request_safe_stop))
        callbacks.append(("on_train_epoch_end", publish_epoch_metrics))
        callbacks.append(("on_val_start", request_safe_stop))
        callbacks.append(("on_val_batch_start", request_safe_stop))
        callbacks.append(("on_val_batch_end", request_safe_stop))
        if eff_val_period > 1:
            callbacks.append(("on_train_epoch_end", apply_val_period_schedule))
            callbacks.append(("on_train_end", restore_val_period_flag))
        def teardown_dataloaders_on_train_end(trainer: Any) -> None:
            try:
                from .training_job_runner import _teardown_trainer_dataloaders_nonblocking
                _teardown_trainer_dataloaders_nonblocking(trainer, timeout_seconds=3.0)
            except Exception:
                logging.getLogger(__name__).debug("on_train_end non-blocking dataloader teardown skipped", exc_info=True)

        callbacks.append(("on_val_end", publish_classwise_validation_metrics))
        callbacks.append(("on_fit_epoch_end", publish_classwise_validation_metrics))
        callbacks.append(("on_train_end", teardown_dataloaders_on_train_end))
        # Remove only callbacks installed by this invocation, even on failure.
        try:
            register_callback = getattr(self.model, "add_callback", None)
            if callable(register_callback):
                for event, callback in callbacks:
                    register_callback(event, callback)
            elif cancel_path is not None or pause_path is not None or on_pause_state is not None:
                raise YOLO26OBBError("Training model does not support control callbacks")
            ctx_mgr = (
                active_training_model_options(
                    se_attention=self.config.se_attention,
                    nwd_loss=self.config.nwd_loss,
                    hotspot_mining=self.config.hotspot_mining,
                    incomplete_label_ignore=self.config.incomplete_label_ignore,
                incomplete_ignore_thresh=max(0.20, min(0.90, float(getattr(self.config, "incomplete_ignore_thresh", 0.35) or 0.35))),
                cls_pos_weight=max(0.5, min(4.0, float(getattr(self.config, "cls_pos_weight", 1.45) or 1.45))),
                    incomplete_label_warmup_epochs=self.config.incomplete_label_warmup_epochs,
                    freeze_bn_stats=bool(getattr(self.config, "freeze_bn_stats", False)),
                    one_cycle_lr=bool(getattr(self.config, "one_cycle_lr", False)),
                    one_cycle_pct_start=float(getattr(self.config, "one_cycle_pct_start", 0.25) or 0.25),
                )
                if callable(active_training_model_options)
                else nullcontext()
            )
            with ctx_mgr:
                return self.model.train(trainer=get_folder_supervision_trainer(), **kwargs)
        finally:
            callback_registry = getattr(self.model, "callbacks", None)
            if isinstance(callback_registry, dict):
                for event, callback in callbacks:
                    registered = callback_registry.get(event)
                    if isinstance(registered, list):
                        while callback in registered:
                            registered.remove(callback)

    def export_onnx(
        self,
        output_path: str | Path | None = None,
        *,
        opset: int = 17,
        dynamic: bool = False,
    ) -> ModelReleaseMetadata:
        """Export FP32 ONNX model and return release metadata with SHA-256."""
        if self.model is None:
            raise YOLO26OBBError("Call build_model() before export_onnx()")
        # Reject existing destinations before invoking the exporter, which may write there.
        if output_path is not None:
            target = Path(output_path)
            if target.exists() or target.is_symlink():
                raise FileExistsError(f"Refusing to overwrite existing ONNX export: {target}")
        effective_nms_free = not self._effective_predict_nms()
        exported = Path(
            self.model.export(
                format="onnx",
                # Export at the checkpoint's recorded training size where available;
                # older checkpoints fall back to the configured model size.
                imgsz=list(self.predict_imgsz),
                opset=opset,
                dynamic=dynamic,
                # Omit default half=False so Ultralytics >=8.4 does not emit deprecation warning on FP32 ONNX export
                simplify=False,
                nms=False if effective_nms_free else None,
                max_det=self.config.max_det,
                device=self.config.device,
            )
        )
        if output_path is not None:
            import shutil

            target = Path(output_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink():
                raise FileExistsError(f"Refusing linked ONNX export: {target}")
            if exported.resolve() != target.resolve():
                created_target = False
                try:
                    # Exclusive creation prevents a race from overwriting a user file.
                    with target.open("xb") as target_stream:
                        created_target = True
                        with exported.open("rb") as exported_stream:
                            shutil.copyfileobj(exported_stream, target_stream, length=1024 * 1024)
                except Exception:
                    if created_target:
                        target.unlink(missing_ok=True)
                    raise
                exported = target
        # Export lineage follows the actual checkpoint names, not the active UI taxonomy.
        export_map = self.class_map
        if self.class_names != self.class_names_expected:
            legacy_map = load_legacy_v1_class_map()
            legacy_names = [legacy_map.model_by_index[i]["name"] for i in range(len(legacy_map.model_by_index))]
            if self.class_names != legacy_names:
                raise YOLO26OBBError("Cannot identify the exported checkpoint taxonomy.")
            export_map = legacy_map
        return ModelReleaseMetadata(
            variant=self.config.variant,
            ultralytics_version=self.ultralytics_version,
            yaml_path=str(self.yaml_path),
            yaml_sha256=self.yaml_sha256,
            class_map_hash=export_map.hash,
            num_classes=len(export_map.model_by_index),
            imgsz=self.predict_imgsz,
            rect=self.config.rect,
            nms_free=effective_nms_free,
            max_det=self.config.max_det,
            onnx_path=str(exported),
            onnx_sha256=sha256_file(exported),
        )


    def close(self) -> None:
        """Non-blockingly tear down any lingering trainer DataLoaders and drop the Ultralytics model."""
        if self.model is not None:
            tr = getattr(self.model, "trainer", None)
            if tr is not None:
                try:
                    from .training_job_runner import _teardown_trainer_dataloaders_nonblocking
                    _teardown_trainer_dataloaders_nonblocking(tr)
                except Exception:
                    import logging
                    logging.getLogger(__name__).debug("Adapter DataLoader teardown skipped on close", exc_info=True)
        self.model = None


def decode_yolo26_obb_onnx_output(
    raw_output: np.ndarray,
    *,
    class_map: ClassMap | None = None,
    conf_thresh: float = 0.25,
    iou_thresh: float = 0.45,
    class_map_validated: bool = False,
    nms_free: bool | None = None,
) -> list[OBBDetection]:
    """Decode either raw one-to-many (NMS) or end-to-end one-to-one YOLO26 OBB output.

    Raw output is (1, 4 + nc + 1, N) or (1, N, 4 + nc + 1):
    cx, cy, w, h, class scores..., angle.  NMS-free output is (1, N, 7)
    or (1, 7, N): cx, cy, w, h, confidence, class index, angle.
    """
    cmap = class_map or load_class_map(DEFAULT_CLASSES_PATH)
    if not class_map_validated:
        validate_class_names([cmap.model_by_index[i]["name"] for i in sorted(cmap.model_by_index)],
                             source="ONNX decoder class map")
    nc = len(cmap.model_by_index)
    arr = np.asarray(raw_output, dtype=np.float32)
    if arr.ndim != 3 or arr.shape[0] != 1:
        raise YOLO26OBBError(f"Expected (1, C, N) or (1, N, C) tensor, got {arr.shape}")

    expected_c = 4 + nc + 1
    end2end = False
    if nms_free is True and arr.shape[2] == 7:
        preds = arr[0]
        end2end = True
    elif nms_free is True and arr.shape[1] == 7:
        preds = arr[0].T
        end2end = True
    elif nms_free is True:
        raise YOLO26OBBError(f"Expected NMS-free OBB output, got {arr.shape}")
    elif arr.shape[1] == expected_c:
        preds = arr[0].T
    elif arr.shape[2] == expected_c:
        preds = arr[0]
    elif nms_free is not False and arr.shape[2] == 7:
        preds = arr[0]
        end2end = True
    elif nms_free is not False and arr.shape[1] == 7:
        preds = arr[0].T
        end2end = True
    else:
        raise YOLO26OBBError(
            f"Output shape {arr.shape} is neither raw OBB (4 + {nc} classes + angle) "
            "nor NMS-free OBB (7 values per detection)."
        )

    candidates: list[OBBDetection] = []
    if end2end:
        # YOLO26 one-to-one head emits one row per retained detection, without NMS.
        # Filter padded/zero-confidence rows in NumPy before converting survivors.
        finite_rows = np.isfinite(preds).all(axis=1)
        candidate_mask = finite_rows & (preds[:, 4] >= float(conf_thresh)) & (preds[:, 2] > 0) & (preds[:, 3] > 0)
        rounded_cls = np.rint(preds[:, 5])
        candidate_mask &= np.abs(preds[:, 5] - rounded_cls) <= 1e-3
        candidate_mask &= (rounded_cls >= 0) & (rounded_cls < nc)
        for row in preds[candidate_mask]:
            cx, cy, w, h, score, raw_cls, angle_rad = (float(value) for value in row)
            cls_id = int(round(raw_cls))
            polygon = xywha_to_polygon(cx, cy, w, h, angle_rad)
            candidates.append(OBBDetection(
                polygon=tuple((float(x), float(y)) for x, y in polygon),
                confidence=score,
                class_index=cls_id,
            ))
        # Do not apply NMS a second time: overlapping/adjacent predictions are preserved.
        return candidates

    boxes = preds[:, :4]
    cls_scores = preds[:, 4:4 + nc]
    angles_rad = preds[:, 4 + nc]
    finite = np.isfinite(preds).all(axis=1)
    best_cls = np.argmax(cls_scores, axis=1)
    best_conf = cls_scores[np.arange(len(preds)), best_cls]
    keep = finite & (best_conf >= conf_thresh)
    for (cx, cy, w, h), score, cls_id, angle_rad in zip(
        boxes[keep], best_conf[keep], best_cls[keep], angles_rad[keep]
    ):
        if w <= 0 or h <= 0:
            continue
        polygon = xywha_to_polygon(float(cx), float(cy), float(w), float(h), float(angle_rad))
        candidates.append(OBBDetection(
            polygon=tuple((float(x), float(y)) for x, y in polygon),
            confidence=float(score),
            class_index=int(cls_id),
        ))
    return deduplicate_detections(candidates, iou_threshold=iou_thresh, class_aware=True)
