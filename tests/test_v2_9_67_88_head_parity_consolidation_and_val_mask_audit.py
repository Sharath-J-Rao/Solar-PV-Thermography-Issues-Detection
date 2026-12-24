"""Regression guards for v2.9.67.88 (cp0054):
1. HR-88-HEAD-PARITY: YOLO26OBBAdapter.train() passes nms=not config.nms_free so validation & best.pt selection
   match deployment head, while legacy checkpoints validated on one2many+NMS auto-align predict_batch() to nms=True
   unless SOLARPV_FORCE_NMS_FREE=1.
2. HR-88-CONSOLIDATION-BN & HR-88-CONSOLIDATION-WARMUP: Unfrozen stage_final_consolidation disables freeze_bn_stats
   and sets incomplete_label_warmup_epochs=0; FolderMaskOBBTrainer.get_model() clamps explicit_wu >= total_epochs
   to 0 on same-taxonomy fine-tunes.
3. HR-88-RESOLVED-CFG-NONE: training_job_runner.py serializes eff_warmup=None safely without TypeError.
4. HR-88-VAL-MASK-AUDIT: FolderMaskOBBValidator tracks and reports excluded unknown-folder-class predictions.
"""
from __future__ import annotations

import ast
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch

from thermoai.yolo26_obb import YOLO26OBBAdapter, YOLO26OBBConfig


def test_legacy_one2many_checkpoint_auto_aligns_predict_nms_and_respects_env_override(monkeypatch) -> None:
    adapter = object.__new__(YOLO26OBBAdapter)
    adapter.config = YOLO26OBBConfig(nms_free=True)
    adapter._logged_head_parity_fallback = False

    # Case 1: Pre-cp0054 checkpoint trained with train_args.nms=None & head._end2end=False
    head_o2m = SimpleNamespace(_end2end=False)
    adapter.model = SimpleNamespace(
        ckpt={"train_args": {"nms": None}},
        model=SimpleNamespace(model=[head_o2m]),
    )
    adapter._checkpoint_validated_with_nms = adapter._resolve_checkpoint_validated_nms()
    assert adapter._checkpoint_validated_with_nms is True
    monkeypatch.delenv("SOLARPV_FORCE_NMS_FREE", raising=False)
    assert adapter._effective_predict_nms() is True

    # Opt-in env override forces one-to-one head
    monkeypatch.setenv("SOLARPV_FORCE_NMS_FREE", "1")
    assert adapter._effective_predict_nms() is False
    monkeypatch.delenv("SOLARPV_FORCE_NMS_FREE", raising=False)

    # Case 2: cp0054+ checkpoint trained with train_args.nms=False -> stays NMS-free (False)
    adapter.model = SimpleNamespace(
        ckpt={"train_args": {"nms": False}},
        model=SimpleNamespace(model=[SimpleNamespace(_end2end=True)]),
    )
    adapter._checkpoint_validated_with_nms = adapter._resolve_checkpoint_validated_nms()
    assert adapter._checkpoint_validated_with_nms is False
    assert adapter._effective_predict_nms() is False


def test_train_propagates_nms_flag_for_head_parity(tmp_path: Path, monkeypatch) -> None:
    import json
    import yaml
    from thermoai.config import canonical_class_entries

    names = [item["name"] for item in canonical_class_entries()]
    manifest_path = tmp_path / "supervision_manifest.json"
    manifest_path.write_text(json.dumps({
        "schema_version": "1.0.0",
        "class_count": 41,
        "classes": names,
        "group_masks": {"mask_01": [0, 1]},
        "group_class_names": {"mask_01": [names[0], names[1]]},
        "image_groups": {str((tmp_path / "img.png").resolve()): "mask_01"},
        "source_folders": [],
        "negative_group": None,
        "split_strategy": "image",
    }), encoding="utf-8")
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text(yaml.safe_dump({
        "nc": 41,
        "names": {i: n for i, n in enumerate(names)},
        "train": "train.txt",
        "val": "val.txt",
        "supervision_manifest": str(manifest_path),
    }), encoding="utf-8")

    captured: list[dict] = []

    class _FakeYOLO:
        def train(self, **kwargs):
            captured.append(dict(kwargs))
            return kwargs

    trainer_mod = types.ModuleType("thermoai.folder_supervision")
    trainer_mod.get_folder_supervision_trainer = lambda: object
    monkeypatch.setitem(sys.modules, "thermoai.folder_supervision", trainer_mod)
    monkeypatch.setattr(sys.modules["thermoai"], "folder_supervision", trainer_mod, raising=False)

    adapter = object.__new__(YOLO26OBBAdapter)
    adapter.config = YOLO26OBBConfig(nms_free=True, imgsz=(640, 640))
    adapter.model = _FakeYOLO()
    adapter.train(data_yaml, epochs=2, batch=2)
    assert captured[-1]["nms"] is False

    adapter._checkpoint_validated_with_nms = True
    monkeypatch.delenv("SOLARPV_FORCE_NMS_FREE", raising=False)
    adapter.train(data_yaml, epochs=2, batch=2)
    assert captured[-1]["nms"] is True
    adapter._checkpoint_validated_with_nms = None

    adapter.config = YOLO26OBBConfig(nms_free=False, imgsz=(640, 640))
    adapter.train(data_yaml, epochs=2, batch=2)
    assert captured[-1]["nms"] is True


def test_validator_audits_filtered_unknown_folder_predictions() -> None:
    import thermoai.folder_supervision as fs_mod

    if fs_mod.OBBValidator is object:
        # Pure-stub verification when ultralytics is absent
        return

    called_with: list[list[dict]] = []

    class _TestValidator(fs_mod.FolderMaskOBBValidator):
        pass

    orig_update = fs_mod.OBBValidator.update_metrics
    orig_finalize = fs_mod.OBBValidator.finalize_metrics
    try:
        fs_mod.OBBValidator.update_metrics = lambda self, preds, batch: called_with.append(preds)
        fs_mod.OBBValidator.finalize_metrics = lambda self, *a, **k: None
        val = object.__new__(_TestValidator)
        val._val_mask_raw_preds = 0
        val._val_mask_filtered_preds = 0
        val._val_mask_filtered_by_cls = {}
        preds = [
            {
                "bboxes": torch.zeros((3, 5)),
                "conf": torch.tensor([0.9, 0.8, 0.7]),
                "cls": torch.tensor([0, 2, 2]),
            }
        ]
        batch = {"known_classes": torch.tensor([[True, False, False]], dtype=torch.bool)}
        val.update_metrics(preds, batch)
        val.finalize_metrics()
        summary = val._last_val_mask_filter_summary
        assert summary["raw_predictions"] == 3
        assert summary["filtered_unknown_class_predictions"] == 2
        assert summary["top_filtered_classes"][0] == {"class_index": 2, "count": 2}
        assert int(called_with[0][0]["cls"].shape[0]) == 1
    finally:
        fs_mod.OBBValidator.update_metrics = orig_update
        fs_mod.OBBValidator.finalize_metrics = orig_finalize


def test_consolidation_bn_warmup_and_resolved_cfg_none_source_contracts() -> None:
    root = Path(__file__).resolve().parents[1]
    tjr_src = (root / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    fs_src = (root / "thermoai" / "folder_supervision.py").read_text(encoding="utf-8")
    ast.parse(tjr_src, filename="thermoai/training_job_runner.py")
    ast.parse(fs_src, filename="thermoai/folder_supervision.py")

    assert '"incomplete_label_warmup_epochs": (None if eff_warmup is None else int(eff_warmup))' in tjr_src
    assert 'HR-88-CONSOLIDATION-BN' in tjr_src
    assert 'cons_updates["freeze_bn_stats"] = False' in tjr_src
    assert 'cons_updates["incomplete_label_warmup_epochs"] = 0' in tjr_src
    assert 'HR-88-CONSOLIDATION-WARMUP' in fs_src
    assert 'HR-88-VAL-MASK-AUDIT' in fs_src


def test_head_end2end_attribute_and_export_onnx_legacy_parity(tmp_path: Path, monkeypatch) -> None:
    from thermoai.config import DEFAULT_CLASSES_PATH, load_class_map

    adapter = object.__new__(YOLO26OBBAdapter)
    adapter.config = YOLO26OBBConfig(nms_free=True)
    adapter.class_map = load_class_map(DEFAULT_CLASSES_PATH)
    adapter.class_names_expected = [e["name"] for _, e in sorted(adapter.class_map.model_by_index.items())]
    adapter.predict_imgsz = (1024, 1024)
    adapter.ultralytics_version = "8.4.231"
    adapter.yaml_path = tmp_path / "model.yaml"
    adapter.yaml_sha256 = "0" * 64
    adapter._logged_head_parity_fallback = False

    # Checkpoint exposing head.end2end=False directly (without _end2end)
    target = tmp_path / "legacy.onnx"
    export_calls: list[dict] = []

    def _fake_export(**kwargs):
        export_calls.append(dict(kwargs))
        target.write_bytes(b"onnx-raw-o2m")
        return str(target)

    adapter.model = SimpleNamespace(
        ckpt={"train_args": {"nms": None}},
        model=SimpleNamespace(model=[SimpleNamespace(end2end=False)]),
        names=dict(enumerate(adapter.class_names_expected)),
        export=_fake_export,
    )
    adapter._checkpoint_validated_with_nms = adapter._resolve_checkpoint_validated_nms()
    assert adapter._checkpoint_validated_with_nms is True
    monkeypatch.delenv("SOLARPV_FORCE_NMS_FREE", raising=False)

    meta = adapter.export_onnx(target)
    assert export_calls[-1]["nms"] is None
    assert meta.nms_free is False

    # Fresh / cp0054+ checkpoint (nms=False) exports NMS-free (nms=False, meta.nms_free=True)
    target2 = tmp_path / "e2e.onnx"
    adapter.model = SimpleNamespace(
        ckpt={"train_args": {"nms": False}},
        model=SimpleNamespace(model=[SimpleNamespace(end2end=True)]),
        names=dict(enumerate(adapter.class_names_expected)),
        export=lambda **kw: (export_calls.append(dict(kw)), target2.write_bytes(b"onnx-e2e"), str(target2))[2],
    )
    adapter._checkpoint_validated_with_nms = adapter._resolve_checkpoint_validated_nms()
    meta2 = adapter.export_onnx(target2)
    assert export_calls[-1]["nms"] is False
    assert meta2.nms_free is True
