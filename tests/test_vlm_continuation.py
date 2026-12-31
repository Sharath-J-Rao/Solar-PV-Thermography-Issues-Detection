"""Continuation preserves the champion and exact training/held-out set."""
import json
from types import SimpleNamespace

import pytest
import yaml

from thermoai.vlm_continuation import prepare_completed_continuation
from thermoai.vlm_trainer import VLMTrainerError


def test_completed_adapter_warm_start(tmp_path, monkeypatch):
    root = tmp_path / "models" / "vlm_lora"
    source = root / "candidate"
    (source / "adapter_output").mkdir(parents=True)
    (source / "adapter_output" / "adapter_model.safetensors").write_bytes(b"champion")
    (source / "images").mkdir()
    (source / "images" / "train.jpg").write_bytes(b"train")
    (source / "images" / "test.jpg").write_bytes(b"test")
    model = "Qwen/Qwen2.5-VL-7B-Instruct"
    (source / "train_qwen25vl_lora.yaml").write_text(yaml.safe_dump({"model_name_or_path": model, "template": "qwen2_vl", "output_dir": str(source / "adapter_output"), "quantization_bit": 4}))
    for name, data in {
        "vlm_studio_config.json": {"project_id": "p", "sample_count": 1, "heldout_eval_count": 1},
        "dataset_info.json": {"solarpv_thermal_vlm_sft": {"file_name": "qwen2_5_vl_sharegpt_sft.jsonl"}, "solarpv_heldout_site_eval": {"file_name": "heldout_site_eval.jsonl"}},
        "site_split.json": {"train_site_ids": ["a"], "val_site_ids": ["b"], "eval_count": 1, "leakage_verified": True},
        "site_sample_lineage.json": [],
    }.items():
        (source / name).write_text(json.dumps(data))
    for name, image in (("qwen2_5_vl_sharegpt_sft.jsonl", "train.jpg"), ("heldout_site_eval.jsonl", "test.jpg")):
        (source / name).write_text(json.dumps({"images": [f"images/{image}"]}) + "\n")
    monkeypatch.setattr("thermoai.vlm_candidate_runtime._workspace", lambda *args: (source, {"job_id": "j", "template": "qwen2_vl"}, {"base_model_name_or_path": model}))
    manager = SimpleNamespace(hosted_mode=False, app_home=tmp_path, store=SimpleNamespace(get_job_status=lambda _: {"status": "completed", "project_id": "p"}))
    config, prepared = prepare_completed_continuation(manager, {"resume_from_checkpoint": "candidate", "learning_rate": 2e-5, "num_train_epochs": 1})
    from pathlib import Path
    new = Path(prepared["workspace_dir"])
    train = yaml.safe_load(Path(prepared["train_yaml_path"]).read_text())
    assert new != source and train["adapter_name_or_path"] == (source / "adapter_output").as_posix()
    assert train["create_new_adapter"] is False and train["overwrite_output_dir"] is False
    assert train["output_dir"] == (new / "adapter_output").as_posix()
    assert (new / "heldout_site_eval.jsonl").read_bytes() == (source / "heldout_site_eval.jsonl").read_bytes()
    assert (source / "adapter_output" / "adapter_model.safetensors").read_bytes() == b"champion"
    assert config["auto_merge_lora"] is False
    with pytest.raises(VLMTrainerError):
        prepare_completed_continuation(manager, {"resume_from_checkpoint": "../outside"})
