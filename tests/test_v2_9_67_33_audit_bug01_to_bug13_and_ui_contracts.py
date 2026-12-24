"""Regression guards for v2.9.67.65: BUG-01 through BUG-13 + Frontend CSS/OBB-angle-loss/Paused/AbortController contracts."""
from __future__ import annotations

import json
import re
from pathlib import Path

from thermoai.folder_supervision import (
    _align_nwd_stride_tensor,
    _resolve_model_training_options,
    active_training_model_options,
    folder_supervision_manifest_path,
)
from thermoai.mcp_server import _job_summary
from thermoai.training import _image_label_path, discover_dataset_yamls
from thermoai.training_live_metrics import write_classwise_metrics
from thermoai.yolo26_obb import YOLO26OBBConfig, _resolve_local_pretrained_obb_weights, resolve_is_cuda_device


def test_bug02_and_bug11_shared_cuda_device_resolver() -> None:
    # Auto/empty resolves False when CUDA unavailable (BUG-02) and True when CUDA available (BUG-11)
    assert resolve_is_cuda_device("auto", False) is False
    assert resolve_is_cuda_device("", False) is False
    assert resolve_is_cuda_device("auto", True) is True
    assert resolve_is_cuda_device("cuda:0", True) is True
    assert resolve_is_cuda_device("0,1", True) is True
    assert resolve_is_cuda_device("cpu", True) is False
    # Malformed "," must never evaluate True (BUG-11)
    assert resolve_is_cuda_device(",", True) is False
    assert resolve_is_cuda_device("0,", True) is False


def test_bug03_bug04_bug07_config_pretrained_and_durable_options(tmp_path: Path) -> None:
    cfg = YOLO26OBBConfig(technology_filter="crystalline_silicon", pretrained_backbone=True)
    assert cfg.technology_filter == "crystalline_silicon"
    assert cfg.pretrained_backbone is True

    # Local pretrained OBB weight discovery (no network download)
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    pt_file = models_dir / "yolo26m-obb.pt"
    pt_file.write_bytes(b"PK" + b"\x00" * 2048)
    assert _resolve_local_pretrained_obb_weights("yolo26m-obb", [models_dir]) == pt_file.resolve()
    assert _resolve_local_pretrained_obb_weights("yolo26s-obb", [models_dir]) is None

    # Durable YAML options survive when thread-local options are absent (DDP spawn workers, BUG-07)
    class _FakeModel:
        yaml = {"heliorise_train_options": {"se_attention": True, "nwd_loss": True, "freeze_bn_stats": True}}
    resolved = _resolve_model_training_options(_FakeModel())
    assert resolved["se_attention"] is True and resolved["nwd_loss"] is True and resolved["freeze_bn_stats"] is True
    with active_training_model_options(nwd_loss=False):
        overridden = _resolve_model_training_options(_FakeModel())
        assert overridden["nwd_loss"] is False and overridden["se_attention"] is False


def test_bug05_write_classwise_metrics_consolidates_and_matches_log(tmp_path: Path) -> None:
    extracted = {
        "epoch": 3,
        "updated_utc": "2026-12-20T00:00:00Z",
        "classes": [
            {"class_index": 1, "class_name": "hotspot", "images": 10, "instances": 20, "present": True, "precision": 0.8, "recall": 0.7, "map50": 0.75, "map50_95": 0.50},
            {"class_index": 8, "class_name": "dirt", "images": 5, "instances": 10, "present": True, "precision": 0.6, "recall": 0.5, "map50": 0.55, "map50_95": 0.30},
        ],
    }
    res = write_classwise_metrics(
        None,
        run_dir=tmp_path,
        epoch=3,
        technology_filter="crystalline_silicon",
        extracted_payload=extracted,
    )
    assert res is not None
    on_disk = json.loads((tmp_path / "classwise_metrics.json").read_text(encoding="utf-8"))
    assert on_disk["technology_filter"] == "crystalline_silicon"
    assert on_disk["summary_active"]["class_count"] == 1
    assert on_disk["summary_active"]["total_instances"] == 30


def test_bug06_nwd_stride_alignment_handles_1d_2d_batched_and_3d() -> None:
    import numpy as np

    class _FakeTensor:
        def __init__(self, arr):
            self._arr = np.asarray(arr, dtype=np.float32)
        @property
        def ndim(self): return self._arr.ndim
        @property
        def shape(self): return self._arr.shape
        def view(self, *s): return _FakeTensor(self._arr.reshape(*s))
        def unsqueeze(self, ax): return _FakeTensor(np.expand_dims(self._arr, axis=ax))
        def expand(self, *s): return _FakeTensor(np.broadcast_to(self._arr, tuple(s)))

    fg_mask = _FakeTensor(np.zeros((4, 16), dtype=np.float32))
    # 1D (A,)
    assert _align_nwd_stride_tensor(_FakeTensor(np.ones((16,))), fg_mask).shape == (4, 16, 1)
    # 2D (A, 1)
    assert _align_nwd_stride_tensor(_FakeTensor(np.ones((16, 1))), fg_mask).shape == (4, 16, 1)
    # 2D batched (B, A) — previously crashed with (B, B, A) IndexError!
    assert _align_nwd_stride_tensor(_FakeTensor(np.ones((4, 16))), fg_mask).shape == (4, 16, 1)
    # 3D (1, A, 1)
    assert _align_nwd_stride_tensor(_FakeTensor(np.ones((1, 16, 1))), fg_mask).shape == (4, 16, 1)


def test_bug12_posix_case_variant_dataset_yaml_and_labels(tmp_path: Path) -> None:
    ds = tmp_path / "site_case"
    (ds / "Images").mkdir(parents=True)
    (ds / "Labels").mkdir(parents=True)
    yaml_p = ds / "Data.yaml"
    yaml_p.write_text("path: .\ntrain: Images\nval: Images\n", encoding="utf-8")
    img_p = ds / "Images" / "tile_01.png"
    lbl_p = ds / "Labels" / "tile_01.TXT"
    img_p.write_bytes(b"png")
    lbl_p.write_text("1 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n", encoding="utf-8")

    assert discover_dataset_yamls(tmp_path) == [yaml_p.resolve()]
    assert discover_dataset_yamls(ds) == [yaml_p.resolve()]
    assert _image_label_path(img_p) == lbl_p


def test_bug01_bug08_bug09_bug10_runner_and_mcp_paused_contract() -> None:
    root = Path(__file__).resolve().parents[1]
    tjr = (root / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    assert 'role="reviewed_confirmed_positives"' in tjr
    assert "_copy.deepcopy(settings.get())" in tjr
    assert "_norm_mod_type(raw_tech_filter, allow_mixed=True)" in tjr
    assert "Cannot scan validation dataset for replay leak prevention" in tjr
    assert "_is_cuda_training_device(training_device, _cuda_available)" in tjr

    # MCP job summary paused contract
    s_paused = _job_summary({"id": "j1", "status": "running", "phase": "paused", "progress": {"pause_state": "paused"}})
    assert s_paused["effective_status"] == "paused"
    s_run = _job_summary({"id": "j2", "status": "running", "phase": "training"})
    assert s_run["effective_status"] == "running"


def test_phase3_frontend_zero_missing_css_angle_loss_and_abort_guards() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    css = html[html.index("<style"):html.index("</style>")]
    js = html[html.index("// src/lib/api.ts"):html.index("</script>", html.index("// src/main.tsx"))]

    # Zero missing layout/overflow/z-index/grid CSS classes
    missing = []
    for m in re.finditer(r'className:\s*(?:"([^"]+)"|`([^`]+)`)', js):
        raw = re.sub(r"\$\{[^}]+\}", " ", m.group(1) or m.group(2))
        for tok in raw.split():
            if re.match(r"^(?:max-h-|min-h-|h-\[|min-w-\[|max-w-\[|grid-cols-|z-|overflow-)", tok):
                esc = re.sub(r"([\[\]./:%])", r"\\\1", tok)
                if (f".{tok}" not in css) and (f".{esc}" not in css):
                    missing.append(tok)
    assert sorted(set(missing)) == [], f"Missing CSS classes: {sorted(set(missing))}"

    # 4th OBB angle_loss series & column in MetricsView
    assert 'angle_loss: numOrNaN(r?.["train/angle_loss"]' in js
    assert 'label: "train/angle_loss"' in js
    assert 'children: "TRAIN/ANGLE_LOSS"' in js

    # Review Map AbortController & generation race guard + subscribeJobLifecycle paused contract
    assert "new AbortController()" in js
    assert "reviewRunGenRef" in js
    assert 'effective_status: "paused"' in js


def test_v2_9_67_34_metrics_full_width_hidpi_charts_and_zero_missing_metrics_css() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    css = html[html.index("<style"):html.index("</style>")]
    mv = html[html.index("function normalizeEpochRows("):html.index("function TrainingParamsView(")]

    missing = []
    for m in re.finditer(r'className:\s*(?:"([^"]+)"|`([^`]+)`)', mv):
        raw = re.sub(r"\$\{[^}]+\}", " ", m.group(1) or m.group(2))
        for tok in raw.split():
            esc = re.sub(r"([\[\]()/:%.])", r"\\\1", tok)
            if (f".{tok}" not in css) and (f".{esc}" not in css):
                missing.append(tok)
    assert sorted(set(missing)) == [], f"Missing CSS classes in MetricsView: {sorted(set(missing))}"
    assert 'className: "grid grid-cols-1 gap-5"' in mv
    assert "window.devicePixelRatio" in mv
    assert "new ResizeObserver(" in mv
