"""Complete, untruncated inventory of every directory and database path used by SolarPV."""
from __future__ import annotations
import logging

import shutil
from pathlib import Path
from typing import Any

from .bundle_paths import bundle_root
from .filesystem import is_link_or_reparse_point, is_real_directory
from .store import DEFAULT_PROJECT_ID
from .ui_state import UIStateStore


def _inspect_target(target: Path | None, *, kind: str = "dir") -> dict[str, Any]:
    if target is None or not str(target).strip():
        return {
            "path": "",
            "configured": False,
            "exists": False,
            "kind": kind,
            "item_count": None,
            "size_bytes": None,
            "status_label": "Not set",
        }
    p = Path(target).expanduser()
    try:
        resolved = p.resolve(strict=False)
    except OSError:
        resolved = p
    full_str = str(resolved)
    if is_link_or_reparse_point(p):
        return {
            "path": full_str,
            "configured": True,
            "exists": False,
            "kind": kind,
            "item_count": None,
            "size_bytes": None,
            "status_label": "Rejected symlink/reparse",
        }
    if p.is_file():
        try:
            sz = int(p.stat().st_size)
        except OSError:
            sz = None
        return {
            "path": full_str,
            "configured": True,
            "exists": True,
            "kind": "file",
            "item_count": 1,
            "size_bytes": sz,
            "status_label": "Active file",
        }
    if is_real_directory(p):
        cnt = 0
        immediate_bytes = 0
        try:
            for idx, entry in enumerate(p.iterdir()):
                cnt = idx + 1
                if idx < 400 and entry.is_file() and not is_link_or_reparse_point(entry):
                    try:
                        immediate_bytes += int(entry.stat().st_size)
                    except OSError:
                        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 65")
                if idx >= 4999:
                    break
        except OSError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 69")
        return {
            "path": full_str,
            "configured": True,
            "exists": True,
            "kind": "dir",
            "item_count": cnt,
            "size_bytes": immediate_bytes if immediate_bytes > 0 else None,
            "status_label": f"Ready ({cnt}{'+' if cnt >= 5000 else ''} item{'s' if cnt != 1 else ''})",
        }
    return {
        "path": full_str,
        "configured": True,
        "exists": False,
        "kind": kind,
        "item_count": 0,
        "size_bytes": None,
        "status_label": "Created on demand",
    }


def build_application_folder_map(
    *,
    app_home: Path,
    settings: Any,
    store: Any | None = None,
    deploy_mode: str = "desktop",
    hosted_data_root: Path | None = None,
) -> dict[str, Any]:
    """Return a structured, full-path map of every folder and database file where SolarPV reads or writes data."""
    home = Path(app_home).expanduser().resolve(strict=False)
    db_path = Path(store.path).expanduser().resolve(strict=False) if (store is not None and getattr(store, "path", None)) else (home / "data" / "app.sqlite3")
    saved_settings = settings.get() if settings is not None else {}
    paths_cfg = saved_settings.get("PATHS") or {}
    train_cfg = saved_settings.get("TRAINING") or {}
    det_cfg = saved_settings.get("DETECTION") or {}

    try:
        ui_vals = UIStateStore(home / "ui_state.json").get()
    except Exception:
        ui_vals = {}

    raw_runs_dir = str(train_cfg.get("RunsDir") or "runs/obb").strip() or "runs/obb"
    runs_dir_p = Path(raw_runs_dir).expanduser()
    if not runs_dir_p.is_absolute():
        runs_dir_p = home / runs_dir_p

    upload_root = (Path(hosted_data_root).resolve(strict=False) if hosted_data_root is not None else home) / "uploads"
    proj_id = DEFAULT_PROJECT_ID
    if store is not None:
        try:
            proj = store.ensure_default_project()
            proj_id = str(proj.get("id") or DEFAULT_PROJECT_ID)
        except Exception:
            proj_id = DEFAULT_PROJECT_ID

    def _entry(key: str, category: str, label: str, target: Path | str | None, purpose: str, *, kind: str = "dir") -> dict[str, Any]:
        t_path = Path(str(target)) if (target is not None and str(target).strip()) else None
        meta = _inspect_target(t_path, kind=kind)
        return {
            "key": key,
            "category": category,
            "label": label,
            "purpose": purpose,
            **meta,
        }

    items: list[dict[str, Any]] = [
        # 1. Core Application Environment & Databases
        _entry("app_home", "Core Environment & Databases", "Application Data Home (SOLARPV_HOME)", home,
               "Master permanent folder holding settings, databases, models, training runs, caches, logs, and venv."),
        _entry("bundle_root", "Core Environment & Databases", "Running Application Source Tree", bundle_root(),
               "Versioned SolarPV Python backend & web UI source currently executing."),
        _entry("python_venv", "Core Environment & Databases", "Private Python Virtual Environment", home / "venv",
               "Isolated Python 3.10+ interpreter and installed runtime/GPU packages."),
        _entry("sqlite_db", "Core Environment & Databases", "Primary SQLite Database", db_path,
               "Projects, assets, runs, jobs, detections, review decisions, and dataset index.", kind="file"),
        _entry("user_settings", "Core Environment & Databases", "Global User Settings File", home / "user_settings.json",
               "Persisted configuration from the Settings & Train parameter panels.", kind="file"),
        _entry("ui_state", "Core Environment & Databases", "Saved UI State & Recent Paths", home / "ui_state.json",
               "Last-used browse paths, active model selection, module sizes, and workspace tabs.", kind="file"),
        _entry("ai_ledger", "Core Environment & Databases", "AI Advisor Pending Actions DB", home / "ai_pending_actions.sqlite3",
               "Staged AI Advisor mutations awaiting operator confirmation.", kind="file"),
        _entry("vlm_ledger", "Core Environment & Databases", "VLM Review Proposals DB", home / "vlm_review_proposals.sqlite3",
               "Advisory VLM triage & repeated-pattern review proposals.", kind="file"),
        _entry("email_outbox", "Core Environment & Databases", "Email Delivery Outbox DB", home / "email_outbox.sqlite3",
               "Durable queue for outgoing GeoJSON / Images-ZIP email notifications.", kind="file"),

        # 2. Models, Training Runs & Active-Learning Feedback Datasets
        _entry("models_dir", "Models, Training & Feedback Loops", "Registered & Uploaded Model Weights", home / "models",
               "Promoted and browser-uploaded YOLO26-OBB .pt and .onnx detector weights."),
        _entry("active_weights_ui", "Models, Training & Feedback Loops", "Currently Selected Detection Model", ui_vals.get("p.weightsPath") or ui_vals.get("weightsPath") or "",
               "Exact .pt / .onnx weights file currently selected in Detect & Review.", kind="file"),
        _entry("training_runs_dir", "Models, Training & Feedback Loops", "Training Runs & Checkpoints (RunsDir)", runs_dir_p,
               "Per-run Ultralytics weights (best.pt, last.pt), results.csv metrics, plots, and ONNX exports."),
        _entry("reviewed_confirmed_positives", "Models, Training & Feedback Loops", "Confirmed Positives (1.0× Feedback)", home / "reviewed_confirmed_positives",
               "Auto-graded or reviewer-confirmed 1.0× positive YOLO-OBB training tiles harvested during GeoJSON comparison."),
        _entry("hard_negatives_2x", "Models, Training & Feedback Loops", "Reviewer Hard Negatives (2.0× BCE)", home / "negative_samples" / "hard_negatives",
               "Human-rejected/excluded false-positive detection crops weighted at 2.0× negative-target BCE penalty during training."),
        _entry("reviewed_missed_issues", "Models, Training & Feedback Loops", "Reviewed Missed Issues (2.0× Retraining Dataset)", home / "reviewed_missed_issues" / proj_id,
               "1024×1024 tiles & YOLO-OBB labels auto-generated from manually drawn & GeoJSON-imported missed issues."),
        _entry("negative_samples", "Models, Training & Feedback Loops", "Curated Negative Samples", home / "negative_samples",
               "False-positive & clean background crops saved from Detect & Review (+ Negative Region) and Train → Negative Samples."),
        _entry("virtual_dataset_cache", "Models, Training & Feedback Loops", "Virtual Merged Training Split Cache", home / "cache" / "datasets",
               "Technology-isolated merged train/val splits assembled prior to training."),
        _entry("model_yamls_cache", "Models, Training & Feedback Loops", "Generated YOLO Model YAMLs", home / "cache" / "model_yamls",
               "Configured YOLO26-OBB architecture YAML files."),
        _entry("vlm_lora_models", "Models, Training & Feedback Loops", "VLM LoRA & Ollama Workspaces", home / "models" / "vlm_lora",
               "In-app Qwen2.5-VL LoRA fine-tuning workspaces, train_qwen25vl_lora.yaml, adapter checkpoints, merged models, and Modelfile.ollama builds."),
        _entry("vlm_sft_packages", "Models, Training & Feedback Loops", "Saved VLM LoRA SFT + RAG Training Packages", home / "vlm_sft_packages" / proj_id,
               "Persistent VLM fine-tuning ZIP packages (ShareGPT/Qwen2.5-VL JSONL, OpenAI Vision JSONL, 20%-padded thermal crops, rag_knowledge_base.json, and train_vlm_lora.py)."),
        _entry("vlm_rag_dir", "Models, Training & Feedback Loops", "VLM Site SOP & IEC RAG Rules", home / "vlm_rag",
               "Custom site-specific SOP rules retrieved during VLM review and SFT package export."),

        # 3. Detection Uploads, Deliverables & Anomaly Copies
        _entry("project_exports", "Detection Uploads, Exports & Evidence", "Project Exports & Reviewed Image ZIPs", home / "projects" / proj_id / "exports",
               "Generated reviewed image-detection ZIPs and registered project deliverable exports."),
        _entry("anomaly_images_app", "Detection Uploads, Exports & Evidence", "Anomalous Raw Images Copy Folder", home / "projects" / proj_id / "anomaly_images",
               f"Copied anomalous raw frames when AnomalyOutputMode='application' (current mode: {det_cfg.get('AnomalyOutputMode', 'sibling')})."),
        _entry("inference_evidence", "Detection Uploads, Exports & Evidence", "Compacted Inference Evidence Sidecars", home / "projects" / proj_id / "evidence" / "inference",
               "Compressed source-frame detection evidence archives."),
        _entry("uploads_complete", "Detection Uploads, Exports & Evidence", "Completed Browser Uploads", upload_root / "complete",
               "Orthomosaics, reflectance maps, raw thermal ZIPs/batches, and models uploaded from the browser."),
        _entry("uploads_staging", "Detection Uploads, Exports & Evidence", "In-Flight Chunked Upload Staging", upload_root / "staging",
               "Temporary chunk staging & spool directory during browser uploads."),
        _entry("uploads_plugin", "Detection Uploads, Exports & Evidence", "External / QGIS Plugin Uploads", upload_root / "plugin",
               "Assets uploaded via external client / QGIS plugin endpoints."),
        _entry("object_cache", "Detection Uploads, Exports & Evidence", "Cloud Object Storage Cache (s3://, gs://)", (Path(hosted_data_root) if hosted_data_root is not None else home) / ".object_cache",
               "Locally cached remote S3 / GCS rasters and model checkpoints."),

        # 4. Configured User Default Folders & Last-Used Workspace Paths
        _entry("cfg_training_input", "Configured Default & Workspace Folders", "Settings: Training Input Folder", paths_cfg.get("TrainingInputFolder") or ui_vals.get("p.datasetParent") or "",
               "Default training dataset parent folder (Settings → Folder Paths / Train workspace)."),
        _entry("cfg_testing_data", "Configured Default & Workspace Folders", "Settings: Testing / Validation Dataset Folder", paths_cfg.get("TestingDataFolder") or ui_vals.get("p.validationDatasetDir") or "",
               "Dedicated validation dataset folder when 'Testing dataset as validation' is enabled."),
        _entry("cfg_detect_input", "Configured Default & Workspace Folders", "Settings: Detect Input Folder", paths_cfg.get("DetectInputFolder") or ui_vals.get("p.batchDetectSourceRoot") or "",
               "Default source folder for single or batch orthomosaic detection runs."),
        _entry("cfg_export_dataset", "Configured Default & Workspace Folders", "Settings: Annotate / Make Dataset Output Folder", paths_cfg.get("ExportDatasetFolder") or ui_vals.get("p.mdOut") or "",
               "Output parent folder where Make Dataset writes Datasets/poly and Datasets/thin_film."),
        _entry("cfg_weights_folder", "Configured Default & Workspace Folders", "Settings: Default Model Weights Folder", paths_cfg.get("WeightsFolder") or "",
               "Default folder opened when browsing for .pt / .onnx weights."),

        # 5. Logs, Diagnostics, Backups & Package Caches
        _entry("logs_dir", "Logs, Diagnostics & Backups", "Application Logs Directory", home / "logs",
               "application.log, deployment preflight JSON reports, and component installer logs."),
        _entry("missed_diag_log", "Logs, Diagnostics & Backups", "Missed-Detection Root-Cause Log", home / "logs" / "missed_detections_diagnostics.log",
               "Human-readable log explaining why user-added & GeoJSON-imported defects were missed.", kind="file"),
        _entry("worker_logs_dir", "Logs, Diagnostics & Backups", "Inference Worker Logs", home / "logs" / "inference_workers",
               "Isolated persistent inference worker stdout/stderr logs."),
        _entry("backups_dir", "Logs, Diagnostics & Backups", "Application Backups", home / "backups",
               "Manual and automatic pre-restore database + settings backup ZIPs."),
        _entry("pip_cache_dir", "Logs, Diagnostics & Backups", "Persistent Pip Wheel Cache", home / "cache" / "pip",
               "Cached downloaded Python wheels reused across component installs and upgrades."),
        _entry("copilot_cache_dir", "Logs, Diagnostics & Backups", "AI Advisor Attachment & Staged Input Cache", home / "cache" / "ai_attachments",
               "Bounded-retention AI Advisor chat attachments."),
    ]

    if deploy_mode == "hosted" and hosted_data_root is not None:
        items.insert(1, _entry("hosted_data_root", "Core Environment & Databases", "Hosted Data Jail Root (SOLARPV_DATA_ROOT)", hosted_data_root,
                               "Enforced filesystem boundary for all client-supplied paths in hosted mode."))

    disk_info: dict[str, Any] = {}
    try:
        usage = shutil.disk_usage(home if home.exists() else home.parent)
        disk_info = {
            "total_bytes": int(usage.total),
            "used_bytes": int(usage.used),
            "free_bytes": int(usage.free),
            "free_gib": round(usage.free / (1024 ** 3), 2),
            "total_gib": round(usage.total / (1024 ** 3), 2),
        }
    except OSError:
        disk_info = {}

    return {
        "app_home": str(home),
        "database_path": str(db_path),
        "deploy_mode": deploy_mode,
        "can_open_in_explorer": deploy_mode == "desktop",
        "disk": disk_info,
        "total_locations": len(items),
        "existing_locations": sum(1 for it in items if it["exists"]),
        "items": items,
    }
