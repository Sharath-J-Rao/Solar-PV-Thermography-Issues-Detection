"""Continue a completed, evaluated LoRA in a separate workspace with the exact prior split."""
from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from .filesystem import is_regular_nonsymlink_file, reject_linked_path_components, resolve_within_root


def prepare_completed_continuation(manager: Any, config: dict) -> tuple[dict, dict]:
    """Warm-start the verified adapter; never resume completed optimizer state or overwrite it."""
    import yaml
    from .vlm_candidate_runtime import _workspace
    from .vlm_trainer import VLMTrainerError, _render_simple_yaml

    if manager.hosted_mode:
        raise VLMTrainerError("Completed-adapter continuation requires the local desktop runtime.")
    root = manager.app_home / "models" / "vlm_lora"
    requested = str(config.get("resume_from_checkpoint") or "").strip()
    # A workspace name or its exact adapter_output directory is allowed; arbitrary checkpoints are not.
    if re.fullmatch(r"[A-Za-z0-9_-]{1,160}", requested):
        name = requested
    else:
        candidate = Path(requested)
        if not candidate.is_absolute() or candidate.name != "adapter_output":
            raise VLMTrainerError("Select a saved VLM workspace name or its adapter_output directory.")
        reject_linked_path_components(root, candidate, label="VLM continuation adapter")
        candidate = resolve_within_root(root, candidate, label="VLM continuation adapter", must_exist=True)
        if candidate.parent.parent != root.resolve():
            raise VLMTrainerError("Continuation adapter is outside the saved VLM workspace root.")
        name = candidate.parent.name
    source, manifest, adapter_cfg = _workspace(manager, name)
    prior = manager.store.get_job_status(str(manifest.get("job_id") or "")) or {}
    if prior.get("status") != "completed" or not prior.get("project_id"):
        raise VLMTrainerError("Continuation requires a completed registered training job.")

    def read_source(relative: str) -> Path:
        """Resolve each corpus member without accepting symlinks or out-of-root files."""
        path = Path(relative)
        if path.is_absolute() or ".." in path.parts:
            raise VLMTrainerError("Continuation corpus contains an unsafe relative path.")
        target = source / path
        reject_linked_path_components(source, target, label="VLM continuation corpus")
        target = resolve_within_root(source, target, label="VLM continuation corpus", must_exist=True)
        if not is_regular_nonsymlink_file(target):
            raise VLMTrainerError(f"Missing continuation corpus member: {relative}")
        return target

    original = json.loads(read_source("vlm_studio_config.json").read_text(encoding="utf-8"))
    if str(original.get("project_id")) != str(prior["project_id"]):
        raise VLMTrainerError("Continuation workspace project lineage does not match the training job.")
    train = yaml.safe_load(read_source("train_qwen25vl_lora.yaml").read_text(encoding="utf-8"))
    split = json.loads(read_source("site_split.json").read_text(encoding="utf-8"))
    if not split.get("leakage_verified") or set(split.get("train_site_ids", [])) & set(split.get("val_site_ids", [])) or int(split.get("eval_count", 0)) < 1:
        raise VLMTrainerError("Continuation requires a verified held-out site split.")
    if train.get("model_name_or_path") != adapter_cfg.get("base_model_name_or_path") or train.get("template") != manifest.get("template"):
        raise VLMTrainerError("Saved training base model or template differs from the adapter manifest.")
    dataset_info = json.loads(read_source("dataset_info.json").read_text(encoding="utf-8"))
    train_name = dataset_info["solarpv_thermal_vlm_sft"]["file_name"]
    eval_name = dataset_info["solarpv_heldout_site_eval"]["file_name"]
    if train_name not in {"qwen2_5_vl_sharegpt_sft.jsonl", "qwen3_vl_sharegpt_sft.jsonl"} or eval_name != "heldout_site_eval.jsonl":
        raise VLMTrainerError("Unexpected continuation dataset manifest.")
    files = {train_name, eval_name, "dataset_info.json", "site_split.json", "site_sample_lineage.json"}
    counts = []
    for dataset_name in (train_name, eval_name):
        count = 0
        for line in read_source(dataset_name).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            for image in row.get("images", []):
                read_source(str(image))
                files.add(str(image))
            count += 1
        counts.append(count)
    if counts != [int(original["sample_count"]), int(original["heldout_eval_count"])]:
        raise VLMTrainerError("Saved split row counts differ from the prior training record.")
    for optional in ("consolidated_corpus_report.json", "site_inspection_lineage.json", "rag_knowledge_base.json"):
        if (source / optional).is_file():
            files.add(optional)
    destination = root / f"{name[:80]}_continue_{uuid.uuid4().hex[:10]}"
    destination.mkdir(exist_ok=False)
    for relative in sorted(files):
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(read_source(relative), target)
    adapter = source / "adapter_output"
    output = destination / "adapter_output"
    merged = destination / "merged_model"
    lr = float(config.get("learning_rate") or 2.0e-5)
    epochs = float(config.get("num_train_epochs") or 1)
    train.update(dataset_dir=destination.as_posix(), output_dir=output.as_posix(), adapter_name_or_path=adapter.as_posix(), create_new_adapter=False,
                 learning_rate=lr, num_train_epochs=epochs, overwrite_output_dir=False, trust_remote_code=False)
    train.pop("resume_from_checkpoint", None)
    train_yaml = destination / "train_qwen25vl_lora.yaml"
    train_yaml.write_text(_render_simple_yaml(train), encoding="utf-8")
    merge = {"model_name_or_path": train["model_name_or_path"], "adapter_name_or_path": output.as_posix(), "template": train["template"],
             "finetuning_type": "lora", "trust_remote_code": False, "export_dir": merged.as_posix(), "export_size": 5, "export_device": "cpu", "export_legacy_format": False}
    merge_yaml = destination / "merge_qwen25vl_lora.yaml"
    merge_yaml.write_text(_render_simple_yaml(merge), encoding="utf-8")
    runtime = {**original, "lora_backend": "llamafactory", "base_model": train["model_name_or_path"], "template": train["template"],
               "learning_rate": lr, "num_train_epochs": epochs, "auto_merge_lora": False, "parent_workspace": name, "resume_from_checkpoint": None}
    (destination / "vlm_studio_config.json").write_text(json.dumps(runtime, indent=2) + "\n", encoding="utf-8")
    return runtime, {"project_id": prior["project_id"], "workspace_dir": str(destination), "sft_zip_path": original.get("sft_zip_path"),
                     "train_yaml_path": str(train_yaml), "merge_yaml_path": str(merge_yaml), "adapter_output_dir": str(output),
                     "merged_output_dir": str(merged), "sample_count": counts[0], "heldout_eval_count": counts[1], "template": train["template"]}
