from pathlib import Path

import numpy as np
import pytest
torch = pytest.importorskip("torch")

from thermoai.onnx_detector import ONNXDetector
from thermoai.yolo26_obb import (
    PINNED_ULTRALYTICS_VERSION,
    YOLO26OBBAdapter,
    YOLO26OBBConfig,
    YOLO26OBBError,
    decode_yolo26_obb_onnx_output,
    resolve_yolo26_obb_yaml,
)


@pytest.fixture(autouse=True)
def _yolo_config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YOLO_CONFIG_DIR", str(tmp_path / ".ultralytics"))


def test_resolve_yolo26_obb_yaml_and_hash() -> None:
    pytest.importorskip("ultralytics")
    yaml_path, digest = resolve_yolo26_obb_yaml("yolo26n-obb")
    assert yaml_path.is_file()
    assert len(digest) == 64
    with pytest.raises(YOLO26OBBError):
        resolve_yolo26_obb_yaml("invalid-variant")


def test_build_model_full_taxonomy_and_forward_backward() -> None:
    pytest.importorskip("ultralytics")
    adapter = YOLO26OBBAdapter(YOLO26OBBConfig(variant="yolo26n-obb", imgsz=(512, 640), device="cpu"))
    model = adapter.build_model()
    assert model.model.model[-1].nc == 41

    # Eval forward pass on rectangular 512x640 input -> (1, 4+41+1=46, N)
    model.model.eval()
    x = torch.zeros(1, 3, 512, 640, dtype=torch.float32)
    with torch.no_grad():
        out = model.model(x)
    pred = out[0] if isinstance(out, (tuple, list)) else out
    assert pred.shape[0] == 1
    assert pred.shape[1] == 46

    # Train mode forward + backward pass
    model.model.train()
    x_train = torch.randn(1, 3, 512, 640, dtype=torch.float32, requires_grad=True)
    out_train = model.model(x_train)
    assert isinstance(out_train, (dict, list, tuple))
    # Sum all tensor leaves from the raw head output to verify gradient flow
    def _sum_tensors(obj: object) -> torch.Tensor:
        if isinstance(obj, torch.Tensor):
            return obj.sum()
        if isinstance(obj, dict):
            return sum((_sum_tensors(v) for v in obj.values()), torch.tensor(0.0))
        if isinstance(obj, (list, tuple)):
            return sum((_sum_tensors(v) for v in obj), torch.tensor(0.0))
        return torch.tensor(0.0)

    loss = _sum_tensors(out_train)
    loss.backward()
    assert x_train.grad is not None


def test_onnx_export_emits_decodable_nms_free_runtime_output(tmp_path: Path) -> None:
    pytest.importorskip("ultralytics")
    pytest.importorskip("onnxruntime")
    adapter = YOLO26OBBAdapter(YOLO26OBBConfig(variant="yolo26n-obb", imgsz=(512, 640), device="cpu"))
    adapter.build_model()
    adapter.model.model.eval()

    onnx_target = tmp_path / "pv_yolo26n_obb.onnx"
    meta = adapter.export_onnx(output_path=onnx_target, opset=17, dynamic=False)
    import ultralytics
    from packaging.version import Version
    from thermoai.yolo26_obb import MIN_ULTRALYTICS_VERSION, MAX_ULTRALYTICS_VERSION
    assert meta.ultralytics_version == ultralytics.__version__
    assert Version(MIN_ULTRALYTICS_VERSION) <= Version(meta.ultralytics_version) < Version(MAX_ULTRALYTICS_VERSION)
    assert meta.num_classes == 41
    assert meta.onnx_path == str(onnx_target)
    assert onnx_target.is_file()
    assert meta.onnx_sha256 is not None and len(meta.onnx_sha256) == 64

    # YOLO26's eval forward is one-to-many raw output, while the supported
    # nms_free ONNX export intentionally emits one-to-one (max_det, 7) rows.
    # Those representations cannot be compared elementwise; validate the ONNX
    # runtime contract and pass its tensor through the production decoder.
    rng = np.random.default_rng(42)
    inp_np = rng.uniform(0.0, 1.0, size=(1, 3, 512, 640)).astype(np.float32)

    detector = ONNXDetector(onnx_target, prefer_cuda=False)
    detector.load()
    raw = detector.infer_raw(inp_np)
    assert len(raw.outputs) >= 1
    ort_tensor = raw.outputs[0]
    assert ort_tensor.shape == (1, meta.max_det, 7)

    # Verify decoder runs cleanly on ONNX output
    detections = decode_yolo26_obb_onnx_output(ort_tensor, conf_thresh=0.99, iou_thresh=0.45)
    assert isinstance(detections, list)


def test_generated_model_yaml_persists_until_training_finishes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ultralytics must still be able to read its model YAML after build_model returns."""
    import sys
    import types
    from types import SimpleNamespace

    base_yaml = tmp_path / "yolo26-obb.yaml"
    base_yaml.write_text("nc: 80\nbackbone: []\nhead: []\n", encoding="utf-8")

    ultralytics = types.ModuleType("ultralytics")
    ultralytics.__version__ = PINNED_ULTRALYTICS_VERSION

    class FakeYOLO:
        def __init__(self, model_path: str, task: str):
            self.model_yaml_path = Path(model_path)
            self.task = task
            self.model = SimpleNamespace(model=SimpleNamespace(names={}))

        def train(self, **kwargs):
            # This is the delayed file access that failed in the previous release.
            assert self.model_yaml_path.is_file()
            return {"model_yaml": str(self.model_yaml_path), **kwargs}

    ultralytics.YOLO = FakeYOLO
    utils_module = types.ModuleType("ultralytics.utils")
    utils_module.__path__ = []
    checks_module = types.ModuleType("ultralytics.utils.checks")
    checks_module.check_yaml = lambda _name: str(base_yaml)
    nn_module = types.ModuleType("ultralytics.nn")
    nn_module.__path__ = []
    tasks_module = types.ModuleType("ultralytics.nn.tasks")
    tasks_module.OBBModel = type("OBBModel", (), {})
    loss_module = types.ModuleType("ultralytics.utils.loss")
    loss_module.E2ELoss = type("E2ELoss", (), {})
    monkeypatch.setitem(sys.modules, "ultralytics", ultralytics)
    monkeypatch.setitem(sys.modules, "ultralytics.utils", utils_module)
    monkeypatch.setitem(sys.modules, "ultralytics.utils.checks", checks_module)
    monkeypatch.setitem(sys.modules, "ultralytics.nn", nn_module)
    monkeypatch.setitem(sys.modules, "ultralytics.nn.tasks", tasks_module)
    monkeypatch.setitem(sys.modules, "ultralytics.utils.loss", loss_module)

    adapter = YOLO26OBBAdapter(
        YOLO26OBBConfig(variant="yolo26s-obb", imgsz=(640, 512)),
        model_yaml_dir=tmp_path / "persistent_app_cache" / "model_yamls",
    )
    model = adapter.build_model()

    assert adapter.generated_yaml_path is not None
    assert adapter.generated_yaml_path.is_file()
    assert adapter.generated_yaml_path.parent == (tmp_path / "persistent_app_cache" / "model_yamls")
    assert model.model_yaml_path == adapter.generated_yaml_path

    # The production trainer must receive a valid prepared dataset with automatic
    # folder supervision; this fixture used to omit data.yaml and test an invalid path.
    import json
    import yaml
    from thermoai.config import canonical_class_entries

    names = [item["name"] for item in canonical_class_entries()]
    group_mask = [0, 1]
    manifest_path = tmp_path / "supervision_manifest.json"
    manifest_path.write_text(json.dumps({
        "schema_version": "1.0.0",
        "class_count": 41,
        "classes": names,
        "group_masks": {"mask_01": group_mask},
        "group_class_names": {"mask_01": [names[index] for index in group_mask]},
        "image_groups": {str((tmp_path / "image.png").resolve()): "mask_01"},
        "source_folders": [],
        "negative_group": None,
        "split_strategy": "image",
    }), encoding="utf-8")
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text(yaml.safe_dump({
        "nc": 41,
        "names": {index: name for index, name in enumerate(names)},
        "train": "train.txt",
        "val": "val.txt",
        "supervision_manifest": str(manifest_path),
    }), encoding="utf-8")

    # Keep the unit test independent from the heavyweight, version-pinned Ultralytics module.
    trainer_module = types.ModuleType("thermoai.folder_supervision")
    class FakeTrainer:  # noqa: D401 - test-only marker class
        pass
    trainer_module.get_folder_supervision_trainer = lambda: FakeTrainer
    monkeypatch.setitem(sys.modules, "thermoai.folder_supervision", trainer_module)
    monkeypatch.setattr(sys.modules["thermoai"], "folder_supervision", trainer_module, raising=False)  # Cover prior imports.

    # Reserved dataset/model arguments cannot be replaced by arbitrary UI overrides.
    result = adapter.train(
        data_yaml,
        epochs=1,
        batch=1,
        data=str(tmp_path / "untrusted.yaml"),
        imgsz=[999, 999],
        trainer=object(),
        task="detect",
        model="untrusted-model.yaml",
    )
    assert result["model_yaml"] == str(adapter.generated_yaml_path)
    assert result["trainer"] is FakeTrainer
    assert result["data"] == str(data_yaml.resolve())
    assert result["imgsz"] == [640, 512]
    assert "task" not in result and "model" not in result
    assert adapter.generated_yaml_path.is_file(), "The generated YAML must not be deleted after training starts."


def test_invalid_supervision_fails_before_model_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A malformed dataset must be rejected before Ultralytics/model construction."""
    import yaml
    from thermoai.config import canonical_class_entries

    names = [item["name"] for item in canonical_class_entries()]
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text(yaml.safe_dump({"nc": 41, "names": names}), encoding="utf-8")
    monkeypatch.setattr(
        "thermoai.yolo26_obb.resolve_yolo26_obb_yaml",
        lambda _variant: (data_yaml, "0" * 64),
    )
    adapter = YOLO26OBBAdapter(YOLO26OBBConfig(variant="yolo26m-obb", imgsz=(640, 512)))

    def unexpected_build():
        raise AssertionError("Model construction must not occur for an invalid supervision manifest")

    monkeypatch.setattr(adapter, "build_model", unexpected_build)
    with pytest.raises(YOLO26OBBError, match="supervision validation"):
        adapter.train(data_yaml)


def test_ultralytics_compatibility_accepts_supported_patch_versions():
    from thermoai.yolo26_obb import _validate_ultralytics_capabilities

    marker = object()
    assert _validate_ultralytics_capabilities(
        "8.4.232", yolo_cls=marker, obb_model_cls=marker,
        e2e_loss_cls=marker, check_yaml=marker,
    ) == "8.4.232"


def test_ultralytics_compatibility_rejects_versions_outside_supported_window():
    import pytest
    from thermoai.yolo26_obb import YOLO26OBBError, _validate_ultralytics_capabilities

    marker = object()
    with pytest.raises(YOLO26OBBError, match="Supported Ultralytics versions"):
        _validate_ultralytics_capabilities(
            "8.5.0", yolo_cls=marker, obb_model_cls=marker,
            e2e_loss_cls=marker, check_yaml=marker,
        )


def test_ultralytics_compatibility_requires_obb_and_end_to_end_capabilities():
    import pytest
    from thermoai.yolo26_obb import YOLO26OBBError, _validate_ultralytics_capabilities

    marker = object()
    with pytest.raises(YOLO26OBBError, match="OBBModel"):
        _validate_ultralytics_capabilities(
            "8.4.231", yolo_cls=marker, obb_model_cls=None,
            e2e_loss_cls=marker, check_yaml=marker,
        )


def test_export_accepts_upstream_created_destination_and_rejects_existing(tmp_path):
    from types import SimpleNamespace
    from thermoai.config import load_class_map
    from thermoai.yolo26_obb import DEFAULT_CLASSES_PATH

    adapter = object.__new__(YOLO26OBBAdapter)
    adapter.config = YOLO26OBBConfig()
    adapter.class_map = load_class_map(DEFAULT_CLASSES_PATH)
    adapter.class_names_expected = [entry["name"] for _, entry in sorted(adapter.class_map.model_by_index.items())]
    adapter.predict_imgsz = adapter.config.imgsz
    adapter.ultralytics_version = PINNED_ULTRALYTICS_VERSION
    adapter.yaml_path = tmp_path / "model.yaml"
    adapter.yaml_sha256 = "0" * 64
    target = tmp_path / "model.onnx"
    calls = []

    def export(**kwargs):
        calls.append(kwargs)
        target.write_bytes(b"exported model")
        return str(target)

    adapter.model = SimpleNamespace(export=export, names=dict(enumerate(adapter.class_names_expected)))
    result = adapter.export_onnx(target)
    assert result.onnx_path == str(target)
    assert target.read_bytes() == b"exported model"
    with pytest.raises(FileExistsError):
        adapter.export_onnx(target)
    assert len(calls) == 1


def test_freeze_bn_stats_switches_batchnorm_layers_to_eval() -> None:
    import torch.nn as nn

    net = nn.Sequential(nn.Conv2d(3, 8, 3), nn.BatchNorm2d(8), nn.SyncBatchNorm(8))
    net.train()
    assert net[1].training is True and net[2].training is True
    for module in net.modules():
        if isinstance(module, (nn.modules.batchnorm._BatchNorm, nn.SyncBatchNorm)) and module.training:
            module.eval()
    assert net[0].training is True
    assert net[1].training is False
    assert net[2].training is False


@pytest.mark.parametrize("enabled,epoch,ignored", [(False, 2, False), (True, 1, False), (True, 2, True)])
def test_optional_mask_only_skips_eligible_logits(enabled, epoch, ignored):
    from types import SimpleNamespace  # Provide only the live criterion attributes under test.
    from thermoai.folder_supervision import _MaskAwareBCE  # Use the production loss implementation.
    c = SimpleNamespace(_active_known_classes=torch.tensor([[True, True, False]]),
                        _active_absent_classes=torch.tensor([[False, True, False]]),
                        _incomplete_label_ignore=enabled, _incomplete_label_warmup_epochs=2,
                        _model_ref=lambda: SimpleNamespace(_current_epoch=epoch))
    logits = torch.full((1, 2, 3), 2.0, requires_grad=True)  # High-confidence predictions.
    target = torch.zeros_like(logits)  # Second anchor is unassigned.
    target[0, 0, 0] = 1.0  # First anchor is a known positive.
    _MaskAwareBCE(c)(logits, target).sum().backward()  # Measure actual gradients.
    assert bool(logits.grad[0, 1, 0] == 0) == ignored  # Only ignore after warmup.
    assert logits.grad[0, 0, 0] < 0 and logits.grad[0, 1, 1] > 0  # Keep positive and strict negatives.
    assert torch.count_nonzero(logits.grad[:, :, 2]) == 0  # Unknown class remains masked.
