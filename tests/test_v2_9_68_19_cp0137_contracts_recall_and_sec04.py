"""Regression guards for v2.9.68.19 (cp0137) — SEC-04 Dual-Key Secret Rotation, Recall Recovery & Zero-Omission Contracts."""
from __future__ import annotations

import json
from pathlib import Path

from thermoai.recall_recovery import (
    MAX_BACKGROUND_NEGATIVE_TILE_FRACTION,
    RECALL_RECOVERY_DEFAULT_CLS_PW,
    calibrate_per_class_conf_thresholds,
    cap_hard_negative_tile_count,
    recommend_warm_finetune_hparams,
)
from thermoai.secret_store import SecretStore
from thermoai.training_live_metrics import write_classwise_metrics


def test_sec04_versioned_secret_store_dual_key_rotation_and_legacy_compat(tmp_path: Path) -> None:
    from cryptography.fernet import Fernet

    # 1. New secret writes v1: header and versioned JSON keyring
    ss = SecretStore(tmp_path / "s1", name="ai_api_key")
    ss.set("sk-live-secret-12345")
    assert ss.has_value() is True
    assert ss.key_version() == 1
    assert ss.enc_path.read_bytes().startswith(b"v1:")
    assert ss.get() == "sk-live-secret-12345"

    # 2. Zero-downtime dual-key rotation increments version to v2: while keeping previous_key readable
    old_token_v1 = ss.enc_path.read_bytes()
    new_ver = ss.rotate_key()
    assert new_ver == 2
    assert ss.key_version() == 2
    assert ss.enc_path.read_bytes().startswith(b"v2:")
    assert ss.get() == "sk-live-secret-12345"
    # Verify keyring retains previous_key so an in-flight v1 ciphertext still decrypts during transition!
    ring_doc = json.loads(ss.key_path.read_text(encoding="utf-8"))
    assert "previous_key" in ring_doc and ring_doc["previous_key"] != ring_doc["active_key"]
    ss.enc_path.write_bytes(old_token_v1)
    assert ss.get() == "sk-live-secret-12345"

    # 3. Legacy unversioned raw Fernet key + raw ciphertext remains 100% readable and rotatable
    leg = SecretStore(tmp_path / "legacy", name="vlm_api_key")
    leg.folder.mkdir(parents=True, exist_ok=True)
    raw_k = Fernet.generate_key()
    leg.key_path.write_bytes(raw_k)
    leg.enc_path.write_bytes(Fernet(raw_k).encrypt(b"legacy-vlm-key"))
    assert leg.key_version() == 0
    assert leg.get() == "legacy-vlm-key"
    assert leg.rotate_key() == 1
    assert leg.enc_path.read_bytes().startswith(b"v1:")
    assert leg.get() == "legacy-vlm-key"


def test_recall_recovery_helpers_and_class_conf_thresholds_export(tmp_path: Path) -> None:
    assert RECALL_RECOVERY_DEFAULT_CLS_PW == 1.45
    assert MAX_BACKGROUND_NEGATIVE_TILE_FRACTION == 0.10

    # Hard-negative cap: 900 positive tiles -> max 100 negative tiles (100 / 1000 = 10%)
    assert cap_hard_negative_tile_count(900, 500) == 100
    assert cap_hard_negative_tile_count(900, 40) == 40
    assert cap_hard_negative_tile_count(0, 50) == 0

    hp = recommend_warm_finetune_hparams("/models/poly_best.pt")
    assert hp["optimizer"] == "AdamW"
    assert hp["lr0"] == 2.0e-4
    assert hp["warmup_epochs"] == 0.5
    assert hp["val_period"] == 1
    assert hp["cls_pw"] == 1.45

    rows = [
        {"class_index": 5, "class_name": "string_failure", "instances": 40, "precision": 0.864, "recall": 0.32, "map50": 0.55, "map50_95": 0.35},
        {"class_index": 1, "class_name": "hotspot", "instances": 200, "precision": 0.40, "recall": 0.72, "map50": 0.62, "map50_95": 0.40},
        {"class_index": 2, "class_name": "diode_failure", "instances": 120, "precision": 0.70, "recall": 0.68, "map50": 0.72, "map50_95": 0.50},
    ]
    cal = calibrate_per_class_conf_thresholds(rows, default_conf=0.25)
    assert cal["thresholds_by_name"]["string_failure"] <= 0.20
    assert cal["thresholds_by_name"]["hotspot"] >= 0.30
    assert cal["thresholds_by_name"]["diode_failure"] == 0.25

    # write_classwise_metrics automatically writes class_conf_thresholds.json beside classwise_metrics.json
    write_classwise_metrics(None, tmp_path, extracted_payload={"epoch": 5, "classes": rows})
    assert (tmp_path / "classwise_metrics.json").is_file()
    assert (tmp_path / "class_conf_thresholds.json").is_file()
    exported = json.loads((tmp_path / "class_conf_thresholds.json").read_text(encoding="utf-8"))
    assert exported["thresholds_by_index"]["5"] <= 0.20
