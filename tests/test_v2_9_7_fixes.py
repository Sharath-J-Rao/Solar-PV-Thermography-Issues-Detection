"""Regression tests for v2.9.7 partial-supervision/SE/incomplete-label hardening & Detect-and-Review fixes."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml


def test_sqlite_list_detections_page_filters_search_and_min_confidence_before_limit(tmp_path: Path) -> None:
    from thermoai.store import SQLiteStore

    store = SQLiteStore(tmp_path / "app.sqlite3")
    proj = store.ensure_default_project()
    run_id = store.create_run(proj["id"], "images_only_batch", {})
    img_path = tmp_path / "frame.png"
    img_path.write_bytes(b"png")
    asset_id = store.register_asset(proj["id"], {"path": str(img_path), "coordinate_space": "image_pixels"})
    store.link_run_asset(run_id, asset_id, "inference_input")
    with store.transaction() as conn:
        for idx in range(5):
            conn.execute(
                "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,measurement_json,notes,review_status,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"det-{idx:03d}",
                    run_id,
                    asset_id,
                    1 if idx < 4 else 2,
                    101 if idx < 4 else 102,
                    0.35 if idx < 4 else 0.93,
                    '{"polygon":[[0,0],[8,0],[8,8],[0,8]]}',
                    json.dumps({"module_id": f"MOD-{idx:02d}"}),
                    "routine" if idx < 4 else "urgent_diode_fault",
                    "needs_review",
                    f"2026-12-16T00:00:0{idx}Z",
                ),
            )
    # With limit=2, post-LIMIT filtering would miss det-004; SQL-level filtering finds it immediately.
    hi_conf = store.list_detections_page(run_id, limit=2, min_confidence=0.90)
    assert [item["id"] for item in hi_conf["items"]] == ["det-004"]
    assert hi_conf["total_count"] == 1

    by_note = store.list_detections_page(run_id, limit=2, search="urgent_diode")
    assert [item["id"] for item in by_note["items"]] == ["det-004"]

    by_module = store.list_detections_page(run_id, limit=2, search="MOD-04")
    assert [item["id"] for item in by_module["items"]] == ["det-004"]


def test_technology_filter_and_replay_bank_preserve_partial_masks(tmp_path: Path) -> None:
    pytest.importorskip("PIL")
    from PIL import Image
    from thermoai.config import canonical_class_entries
    from thermoai.training import collect_replay_bank_yamls, prepare_virtual_dataset, update_replay_bank

    names = [str(item["name"]) for item in canonical_class_entries()]
    parent = tmp_path / "Datasets"
    for tech_folder, cls_idx in (("poly", 1), ("thin_film", names.index("cell_failure"))):
        ds = parent / tech_folder / f"{tech_folder}_site"
        (ds / "images").mkdir(parents=True)
        (ds / "labels").mkdir(parents=True)
        for i in range(3):
            Image.new("RGB", (32, 32), (40 + i, 50 + cls_idx, 60)).save(ds / "images" / f"img_{i}.png")
            (ds / "labels" / f"img_{i}.txt").write_text(
                f"{cls_idx} 0.10 0.10 0.40 0.10 0.40 0.40 0.10 0.40\n", encoding="utf-8"
            )
        (ds / "data.yaml").write_text(
            yaml.safe_dump({"path": str(ds), "train": "images", "val": "images", "nc": 41, "names": {i: n for i, n in enumerate(names)}}),
            encoding="utf-8",
        )

    only_poly = prepare_virtual_dataset(parent, tmp_path / "cache_poly", technology_filter="crystalline_silicon")
    assert all(src["module_type"] == "crystalline_silicon" for src in only_poly["sources"])

    both = prepare_virtual_dataset(parent, tmp_path / "cache_all", technology_filter="all")
    manifest = json.loads(Path(both["supervision_manifest"]).read_text(encoding="utf-8"))
    assert "group_absent_masks" in manifest
    bank_dir = tmp_path / "replay_bank"
    update_replay_bank(bank_dir, both["data_yaml"], seed=7)
    # The 12% cap permits two samples at 20. Check the cap independently of random group coverage.
    limited = collect_replay_bank_yamls(bank_dir, tmp_path / "limited", names, current_train_count=20, seed=7)
    assert sum(len((path.parent / "train.txt").read_text().splitlines()) for path in limited) == 2
    # A cap of six includes every exemplar in this four-image bank.
    replay_yamls = collect_replay_bank_yamls(bank_dir, tmp_path / "replay_stage", names, current_train_count=50, seed=7)
    assert len(replay_yamls) == 2
    loaded_types = {yaml.safe_load(p.read_text(encoding="utf-8"))["module_type"] for p in replay_yamls}
    assert loaded_types == {"crystalline_silicon", "thin_film"}


def test_se_attention_hook_is_idempotent_when_other_pre_hooks_exist() -> None:
    torch = pytest.importorskip("torch")
    from thermoai.yolo26_obb import _apply_head_se_pre_hook, attach_se_attention_to_nn_model

    class _DummyHead(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.cv3 = torch.nn.ModuleList([torch.nn.Sequential(torch.nn.Conv2d(16, 41, 1)) for _ in range(3)])

        def forward(self, feats):
            return feats

    class _DummyInner(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.yaml = {"scale": "n"}
            self.model = torch.nn.ModuleList([_DummyHead()])

    inner = _DummyInner()
    assert attach_se_attention_to_nn_model(inner) is True
    head = inner.model[-1]
    head._forward_pre_hooks.clear()
    head.register_forward_pre_hook(lambda mod, args: None)
    assert attach_se_attention_to_nn_model(inner) is True
    assert _apply_head_se_pre_hook in head._forward_pre_hooks.values()
