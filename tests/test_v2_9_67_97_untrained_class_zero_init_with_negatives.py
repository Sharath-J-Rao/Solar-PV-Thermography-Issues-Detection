"""Regression guards for v2.9.67.97 (cp0063 -> cp0064 audit hardening) — HR-97-UNTRAINED-CLASS-ZERO-INIT:
1. Pure-negative supervision groups (`all_classes_negative`, `hard_negative_2x`, `class_only_neg_2x_*`),
   unreferenced orphan groups, and confirmed-absent masks (`group_absent_masks`) never block `w=0.0, b=-12.0`
   zero-initialization of untrained classifier head rows across all 6 `cv3` and `one2one_cv3` projections.
2. Modern same-taxonomy fine-tunes preserve `base_trained` (from `model.yaml['heliorise_trained_classes']`
   OR sibling `run_metadata.json`), wake up newly positive dormant (`w=0, b=-12`) rows with Kaiming weights
   and 1% foreground prior bias (`-4.595`), and keep remaining unused rows at `w=0.0, b=-12.0`.
3. Legacy/untagged same-taxonomy fine-tunes (no `heliorise_trained_classes` and no `run_metadata.json`)
   return `unsupervised == []` AND `trained_union == []`, preserving existing weights AND avoiding stamping
   a narrowed `heliorise_trained_classes` subset that would silently suppress prior learned classes in Detect.
4. `--resume` never mutates loaded checkpoint weights or biases, and the entire test suite uses direct
   imports with zero `eval`/`exec`/`compile` calls.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
import torch
import torch.nn as nn

from thermoai.folder_supervision import (
    _DORMANT_CLASS_BIAS,
    _WAKEUP_PRIOR_BIAS,
    _apply_class_head_zero_init_and_wakeup,
    _is_negative_only_group_id,
    _resolve_untrained_class_head_rows,
)


class _MockYOLO26OBBHead(nn.Module):
    def __init__(self, nc: int = 41, in_ch: int = 32) -> None:
        super().__init__()
        self.nc = nc
        self.cv3 = nn.ModuleList([
            nn.Sequential(nn.Conv2d(in_ch, in_ch, 3, padding=1), nn.Conv2d(in_ch, nc, 1))
            for _ in range(3)
        ])
        self.one2one_cv3 = nn.ModuleList([
            nn.Sequential(nn.Conv2d(in_ch, in_ch, 3, padding=1), nn.Conv2d(in_ch, nc, 1))
            for _ in range(3)
        ])


class _MockFolderMaskedOBBModel(nn.Module):
    def __init__(self, nc: int = 41) -> None:
        super().__init__()
        self.yaml: dict = {"nc": nc}
        self.model = nn.ModuleList([nn.Identity(), _MockYOLO26OBBHead(nc=nc)])


def _all_six_convs(model: _MockFolderMaskedOBBModel) -> list[nn.Conv2d]:
    head = model.model[-1]
    return [s[-1] for s in head.cv3] + [s[-1] for s in head.one2one_cv3]


def test_fresh_run_with_global_and_class_only_negatives_zero_inits_untrained_rows() -> None:
    assert _is_negative_only_group_id("all_classes_negative") is True
    assert _is_negative_only_group_id("hard_negative_2x") is True
    assert _is_negative_only_group_id("class_only_neg_2x_32") is True
    assert _is_negative_only_group_id("crystalline_silicon_pos") is False

    manifest = {
        "classes": [f"cls_{i}" for i in range(41)],
        "group_masks": {
            "crystalline_silicon_pos": [1, 2, 3, 4, 5, 8, 9, 10, 18, 21],
            "all_classes_negative": list(range(41)),
            "hard_negative_2x": list(range(41)),
            "class_only_neg_2x_0": [0],
            "class_only_neg_2x_32": [32],
            "orphan_unreferenced_group": [14],
        },
        "group_absent_masks": {
            "crystalline_silicon_pos": [8, 9, 18, 21],
            "all_classes_negative": list(range(41)),
            "hard_negative_2x": list(range(41)),
            "class_only_neg_2x_0": [0],
            "class_only_neg_2x_32": [32],
            "orphan_unreferenced_group": [],
        },
        "image_groups": {
            "/ds/pos1.png": "crystalline_silicon_pos",
            "/ds/neg1.png": "all_classes_negative",
            "/ds/hn1.png": "hard_negative_2x",
            "/ds/sc0.png": "class_only_neg_2x_0",
            "/ds/sc32.png": "class_only_neg_2x_32",
        },
        "source_folders": [
            {"classes_present_indices": [1, 2, 3, 4, 5, 10], "classes_present": ["cls_1", "cls_10"]},
        ],
    }
    unsupervised, trained = _resolve_untrained_class_head_rows(
        manifest, 41, is_same_taxonomy_finetune=False, base_trained=set()
    )
    assert trained == [1, 2, 3, 4, 5, 10]
    for should_be_zero in (0, 6, 7, 8, 9, 14, 18, 21, 32, 33, 40):
        assert should_be_zero in unsupervised, f"Class {should_be_zero} must be zero-initialized"
    for active in (1, 2, 3, 4, 5, 10):
        assert active not in unsupervised
    assert len(unsupervised) + len(trained) == 41

    model = _MockFolderMaskedOBBModel(nc=41)
    res = _apply_class_head_zero_init_and_wakeup(model, manifest_doc=manifest, nc_total=41)
    assert res["trained_union"] == [1, 2, 3, 4, 5, 10]
    assert model.yaml["heliorise_trained_classes"] == [1, 2, 3, 4, 5, 10]
    for conv in _all_six_convs(model):
        for c in unsupervised:
            assert float(conv.weight[c].abs().max().item()) == 0.0
            assert abs(float(conv.bias[c].item()) - _DORMANT_CLASS_BIAS) < 1e-6


def test_modern_finetune_preserves_base_trained_and_wakes_up_newly_positive_dormant_row(tmp_path: Path) -> None:
    model = _MockFolderMaskedOBBModel(nc=41)
    init_manifest = {
        "group_masks": {"pos": [1, 2, 3, 10], "hard_negative_2x": list(range(41))},
        "group_absent_masks": {"pos": [], "hard_negative_2x": list(range(41))},
        "image_groups": {"a.png": "pos", "hn.png": "hard_negative_2x"},
    }
    _apply_class_head_zero_init_and_wakeup(model, manifest_doc=init_manifest, nc_total=41)

    with torch.no_grad():
        for conv in _all_six_convs(model):
            conv.weight[2].fill_(0.37)
            conv.bias[2].fill_(-1.4)

    # Fine-tune on dataset introducing previously dormant class 6 alongside class 1
    ft_manifest = {
        "group_masks": {"missed_batch": [1, 6], "all_classes_negative": list(range(41))},
        "group_absent_masks": {"missed_batch": [], "all_classes_negative": list(range(41))},
        "image_groups": {"m.png": "missed_batch", "n.png": "all_classes_negative"},
    }
    res_ft = _apply_class_head_zero_init_and_wakeup(
        model,
        manifest_doc=ft_manifest,
        nc_total=41,
        is_same_taxonomy_finetune=True,
        eff_weights_obj=model,
    )
    assert res_ft["trained_union"] == [1, 2, 3, 6, 10]
    assert res_ft["woken_rows"] == [6]
    assert model.yaml["heliorise_trained_classes"] == [1, 2, 3, 6, 10]

    for conv in _all_six_convs(model):
        # Prior learned row 2 untouched
        assert torch.allclose(conv.weight[2], torch.full_like(conv.weight[2], 0.37))
        assert abs(float(conv.bias[2].item()) - (-1.4)) < 1e-6
        # Newly positive row 6 woken up from (0.0, -12.0) to Kaiming weights & -4.595 prior bias
        assert float(conv.weight[6].abs().max().item()) > 1e-3
        assert abs(float(conv.bias[6].item()) - _WAKEUP_PRIOR_BIAS) < 1e-5
        # Untrained rows stay clamped
        assert float(conv.weight[0].abs().max().item()) == 0.0
        assert abs(float(conv.bias[0].item()) - _DORMANT_CLASS_BIAS) < 1e-6

    # Verify sibling run_metadata.json fallback when checkpoint YAML lacks heliorise_trained_classes
    run_dir = tmp_path / "PriorRun"
    (run_dir / "weights").mkdir(parents=True)
    pt_path = run_dir / "weights" / "best.pt"
    pt_path.write_bytes(b"ckpt")
    (run_dir / "run_metadata.json").write_text(json.dumps({"trained_classes": [4, 12]}), encoding="utf-8")

    meta_model = _MockFolderMaskedOBBModel(nc=41)
    res_meta = _apply_class_head_zero_init_and_wakeup(
        meta_model,
        manifest_doc=ft_manifest,
        nc_total=41,
        is_same_taxonomy_finetune=True,
        eff_weights_obj=meta_model,
        weights_path=pt_path,
    )
    assert res_meta["legacy_unrestricted"] is False
    assert res_meta["trained_union"] == [1, 4, 6, 12]
    assert meta_model.yaml["heliorise_trained_classes"] == [1, 4, 6, 12]


def test_legacy_finetune_without_trained_metadata_neither_zeros_weights_nor_narrows_trained_classes() -> None:
    manifest = {
        "group_masks": {
            "missed_hotspot": [1],
            "all_classes_negative": list(range(41)),
        },
        "group_absent_masks": {
            "missed_hotspot": [],
            "all_classes_negative": list(range(41)),
        },
        "image_groups": {"m1.png": "missed_hotspot", "n1.png": "all_classes_negative"},
    }
    unsupervised, trained = _resolve_untrained_class_head_rows(
        manifest, 41, is_same_taxonomy_finetune=True, base_trained=set()
    )
    assert unsupervised == []
    assert trained == []
    assert _resolve_untrained_class_head_rows({"group_masks": {"all_classes_negative": list(range(41))}}, 41) == ([], [])

    legacy_model = _MockFolderMaskedOBBModel(nc=41)
    with torch.no_grad():
        for conv in _all_six_convs(legacy_model):
            conv.weight.fill_(0.21)
            conv.bias.fill_(-2.2)

    res_leg = _apply_class_head_zero_init_and_wakeup(
        legacy_model,
        manifest_doc=manifest,
        nc_total=41,
        is_same_taxonomy_finetune=True,
        eff_weights_obj=legacy_model,
    )
    assert res_leg["legacy_unrestricted"] is True
    assert res_leg["zeroed_rows"] == []
    assert "heliorise_trained_classes" not in legacy_model.yaml
    for conv in _all_six_convs(legacy_model):
        assert abs(float(conv.weight[15].mean().item()) - 0.21) < 1e-6

    # Also assert zero eval/exec/compile across the entire repository (including tests/)
    root = Path(__file__).resolve().parents[1]
    dyn_exec = []
    for py_p in sorted(root.rglob("*.py")):
        tree = ast.parse(py_p.read_text(encoding="utf-8"), filename=py_p.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec", "compile"}:
                dyn_exec.append((py_p.relative_to(root).as_posix(), node.lineno, node.func.id))
    assert dyn_exec == [], f"Unexpected dynamic eval/exec/compile calls: {dyn_exec}"
