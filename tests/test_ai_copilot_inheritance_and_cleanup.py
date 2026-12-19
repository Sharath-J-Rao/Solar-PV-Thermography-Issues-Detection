from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path

import pytest

from thermoai.ai_attachments import ORPHAN_SECONDS, delete_attachment, sweep_attachments
from thermoai.ai_copilot import (
    apply_detection_context,
    apply_training_context,
    create_pending_action,
    discard_pending_action,
    pending_attachment_ids,
    resolve_setting_key,
    resolve_setting_section,
    sanitize_settings_section_values,
    sanitize_ui_context,
)
from thermoai.retention import cleanup_managed_artifacts
from thermoai.settings import SettingsStore
from thermoai.store import SQLiteStore


def _age(path: Path, seconds: float) -> None:
    stamp = datetime.now(timezone.utc).timestamp() - seconds
    os.utime(path, (stamp, stamp))


def test_settings_section_and_key_resolution_handles_training_queries_and_redacts_secrets(tmp_path):
    assert resolve_setting_section("training") == "TRAINING"
    assert resolve_setting_section("Training Parameters") == "TRAINING"
    assert resolve_setting_section("detect") == "DETECTION"
    assert resolve_setting_section("ai") == "AI_COPILOT"

    # Exact, case-insensitive, Ultralytics arg alias, label, and prefixed keys
    assert resolve_setting_key("TRAINING", "Epochs") == "Epochs"
    assert resolve_setting_key("TRAINING", "epochs") == "Epochs"
    assert resolve_setting_key("TRAINING", "TRAINING.batch") == "Batch"
    assert resolve_setting_key("TRAINING", "batch_size") == "Batch"
    assert resolve_setting_key("TRAINING", "lr0") == "LR0"
    assert resolve_setting_key("TRAINING", "weight_decay") == "Weight_Decay"
    assert resolve_setting_key("DETECTION", "nms_iou") == "NMS_IOU"

    # Secrets must be blocked from Co-Pilot read/write tools and masked in section dumps
    with pytest.raises(ValueError, match="encrypted secret"):
        resolve_setting_key("AI_COPILOT", "ApiKey", allow_secret=False)
    with pytest.raises(ValueError, match="encrypted secret"):
        resolve_setting_key("AI_COPILOT", "api_key", allow_secret=False)

    settings = SettingsStore(tmp_path / "settings.json")
    all_vals = settings.get()
    masked = sanitize_settings_section_values("AI_COPILOT", all_vals["AI_COPILOT"], has_secret_key=True)
    assert masked["ApiKey"] == "********"
    train_vals = sanitize_settings_section_values("TRAINING", all_vals["TRAINING"])
    assert train_vals["Epochs"] == 100
    assert train_vals["Batch"] == 8


def test_apply_detection_context_inherits_full_ui_selections_and_overrides_hallucinations():
    ui_ctx = sanitize_ui_context({
        "active_tab": "detection",
        "weights_path": "/models/site_best.onnx",
        "module_type": "thin_film",
        "mode": "orthomosaic_with_raw_fallback",
        "asset_path": "/data/ortho.tif",
        "raw_folder_path": "/data/raw_frames",
        "calibration_path": "/data/pos.csv",
        "calibration_crs": "EPSG:32643",
        "module_footprints_path": "/data/modules.geojson",
        "conf": "0.35",
        "iou": "0.55",
        "use_module_dimensions": "true",
        "multiple_module_dimensions": "false",
        "module_dimensions_json": json.dumps([{"name": "Panel A", "width_m": 2.2, "height_m": 1.1}]),
    })
    # Notice "v2.1.10.56" contains "0.56" and "10.5" contains "0.5" — numeric boundary check must NOT treat 0.5 as user-named!
    staged = apply_detection_context(
        {"weights_path": "/invented/yolo.pt", "conf": 0.5, "iou": 0.5},
        ui_ctx,
        "please run detection on plant_10.5 build v2.1.10.56 now",
        has_attachments=False,
    )
    assert staged["weights_path"] == "/models/site_best.onnx"
    assert staged["module_type"] == "thin_film"
    assert staged["mode"] == "orthomosaic_with_raw_fallback"
    assert staged["conf"] == pytest.approx(0.35)
    assert staged["iou"] == pytest.approx(0.55)
    assert staged["use_module_dimensions"] is True
    assert staged["module_dimensions"] == [{"name": "Panel A", "width_m": 2.2, "height_m": 1.1}]
    assert "module_dimensions" in staged["_inherited"]

    # Explicit standalone numeric override in current user message IS honored
    staged_override = apply_detection_context(
        {"conf": 0.5},
        ui_ctx,
        "run detection with conf 0.5",
        has_attachments=False,
    )
    assert staged_override["conf"] == pytest.approx(0.5)


def test_apply_training_context_inherits_dataset_parent():
    ui_ctx = sanitize_ui_context({"dataset_parent": "/datasets/plant_north"})
    staged = apply_training_context({"epochs": 50}, ui_ctx, "train for 50 epochs")
    assert staged["dataset_parent"] == "/datasets/plant_north"
    assert staged["_inherited"] == ["dataset_parent"]


def test_attachment_sweep_and_indexed_copilot_detection_input_retention(tmp_path):
    att_root = tmp_path / "app" / "cache" / "ai_attachments"
    att_root.mkdir(parents=True)

    id_expired = "1" * 32
    id_protected = "2" * 32
    id_recent = "3" * 32
    id_orphan = "4" * 32

    for aid in (id_expired, id_protected, id_recent):
        (att_root / f"{aid}.png").write_bytes(b"x" * 2048)
        (att_root / f"{aid}.json").write_text(json.dumps({"id": aid, "suffix": ".png"}), encoding="utf-8")
    (att_root / f"{id_orphan}.png").write_bytes(b"partial")

    _age(att_root / f"{id_expired}.png", 30 * 3600)
    _age(att_root / f"{id_expired}.json", 30 * 3600)
    _age(att_root / f"{id_protected}.png", 30 * 3600)
    _age(att_root / f"{id_protected}.json", 30 * 3600)
    _age(att_root / f"{id_orphan}.png", ORPHAN_SECONDS + 120)

    token = create_pending_action("start_detection", {"attachment_ids": [id_protected]})
    try:
        res = sweep_attachments(
            att_root,
            max_age_seconds=24 * 3600,
            max_total_bytes=10 * 1024 * 1024,
            protect=pending_attachment_ids(),
        )
        assert res.removed_attachments == 2
        assert not (att_root / f"{id_expired}.png").exists()
        assert not (att_root / f"{id_orphan}.png").exists()
        assert (att_root / f"{id_protected}.png").exists()
    finally:
        assert discard_pending_action(token) is True

    assert delete_attachment(att_root, id_recent) == 2

    home = tmp_path / "app"
    inputs_root = home / "cache" / "ai_detection_inputs"
    referenced_dir = inputs_root / ("a" * 32)
    unreferenced_old_dir = inputs_root / ("b" * 32)
    for folder in (referenced_dir, unreferenced_old_dir):
        folder.mkdir(parents=True)
        child = folder / ("f" * 32 + ".png")
        child.write_bytes(b"staged")
        _age(child, 20 * 86400)
        _age(folder, 20 * 86400)

    store = SQLiteStore(home / "solar.sqlite")
    project = store.ensure_default_project()
    run_id = store.create_run(project["id"], "images_only_batch", {"raw_folder_path": str(referenced_dir)})
    store.create_job("completed-chat-det", project["id"], run_id, "inference", {"raw_folder_path": str(referenced_dir)})
    store.update_job("completed-chat-det", status="completed", phase="completed")

    assert str(referenced_dir) in store.list_copilot_detection_input_references()
    report = cleanup_managed_artifacts(home, store, copilot_input_retention_days=14)
    assert referenced_dir.is_dir()
    assert not unreferenced_old_dir.exists()
    assert report["copilot_inputs_preserved"] == [str(referenced_dir.resolve())]
    assert report["copilot_inputs_removed"] == [str(unreferenced_old_dir.resolve())]
