"""User-editable application settings (Training Parameters + Global Settings).

The layout mirrors the FLIR thermal app's Settings and Training Parameters tabs, but every
field is declared once here so the browser UI is rendered from this schema and the backend
validates values with the same rules.

``wired`` marks whether the running engine already consumes the value.  Values that are only
stored (for upcoming radiometry / sensor-adapter work) are flagged so the UI never implies an
effect that does not exist yet.
"""
from __future__ import annotations

import json
import os
import logging
import threading
from pathlib import Path
from .core.filesystem import atomic_replace_with_retry
from typing import Any


class SettingsError(ValueError):
    """Raised when a settings value is invalid."""


def F(key, label, typ, default, hint="", **kw):
    """Execute f."""
    return {"key": key, "label": label, "type": typ, "default": default, "hint": hint, **kw}


_DEVICES = ["auto", "cpu", "cuda", "0", "1", "0,1"]
_OPTIMIZERS = ["auto", "SGD", "Adam", "AdamW", "NAdam", "RAdam", "RMSProp"]

# --------------------------------------------------------------------------- schema
# Each section: id, title, accent, groups -> [{title, fields}]
SCHEMA: list[dict[str, Any]] = [
    {
        "id": "TRAINING", "title": "Training Parameters", "accent": "#3498db", "page": "training",
        "groups": [
            {"title": "Base model & run", "fields": [
                F("Variant", "Model variant", "select", "yolo26m-obb", "Select the model scale for this training run. M is the default; N/S are smaller and L/X are larger.",
                  options=["yolo26n-obb", "yolo26s-obb", "yolo26m-obb", "yolo26l-obb", "yolo26x-obb"]),
                F("BaseModel", "Base model weights", "path", "",
                  "Optional .pt to start from (blank = pretrained-free build of the selected variant)", pathkind="file"),
                F("RunName", "Training run name", "str", "pv_yolo26m_obb", "Folder name inside the runs directory"),
                F("FineTune", "Fine-tune from saved model", "bool", False,
                  "Checked: start from Base model weights. Unchecked: fresh training"),
                F("ResumeFromLast", "Resume from last.pt", "bool", False, "Continue the previous run with the same name"),
            ]},
            {"title": "Basic training parameters", "fields": [
                F("Device", "Device", "select", "auto", "cpu / cuda / auto", options=_DEVICES),
                F("Epochs", "Epochs", "int", 100, "Total training epochs", min=1, max=2000, arg="epochs"),
                F("Batch", "Batch size", "int", 8, "Default 8 images per batch. Grayscale and palette images are expanded by the training loader to the model's standard three channels; reduce batch on GPU out-of-memory.", min=1, max=512, arg="batch"),
                F("LR0", "Learning rate (lr0)", "float", 0.01, "Initial learning rate", min=0, max=1, arg="lr0"),
                F("Patience", "Patience", "int", 8, "Early-stopping patience (epochs)", min=0, max=1000, arg="patience"),
            ]},
            {"title": "Optimizer & learning rate", "fields": [
                F("Optimizer", "Optimizer", "select", "auto", "Choose per new training run. Auto lets pinned Ultralytics choose the optimizer and learning rate from estimated iterations; resume restores the checkpoint optimizer.", options=_OPTIMIZERS, arg="optimizer"),
                F("Momentum", "Momentum", "float", 0.937, "SGD momentum", min=0, max=1, arg="momentum"),
                F("Weight_Decay", "Weight decay", "float", 0.0005, "L2 regularisation", min=0, max=1, arg="weight_decay"),
                F("LR_Final", "LR final (lrf)", "float", 0.01, "Final LR as a fraction of lr0", min=0, max=1, arg="lrf"),
                F("Workers", "Workers", "int", 0, "Manual DataLoader worker count. Used when AutoWorkers is off.", min=0, max=64, arg="workers"),
                F("AutoWorkers", "Auto-tune data workers", "bool", True,
                  "On CUDA, choose workers from CPUs available to this process (including container quotas; capped at 4 on Windows). Turn off to use Workers exactly."),
                F("NBS", "NBS (nominal batch)", "int", 64, "Nominal batch size for loss normalisation", min=1, max=4096, arg="nbs"),
                F("Cos_LR", "Cosine LR", "bool", False, "Use a cosine LR scheduler", arg="cos_lr"),
            F("OneCycleLR", "OneCycleLR (per-batch)", "bool", False,
              "Opt-in per-batch Leslie Smith 1cycle scheduler for faster convergence on fresh runs (60–80 epochs). Replaces linear warmup."),
            ]},
            {"title": "Data augmentation", "fields": [
                F("Mosaic", "Mosaic", "float", 1.0, "Mosaic probability (0-1)", min=0, max=1, arg="mosaic"),
                F("MixUp", "MixUp", "float", 0.0, "MixUp probability (0-1)", min=0, max=1, arg="mixup"),
                F("CopyPaste", "Copy-paste", "float", 0.0, "Copy-paste probability", min=0, max=1, arg="copy_paste"),
                F("Perspective", "Perspective", "float", 0.0, "Perspective transform (0-0.001)", min=0, max=0.001, arg="perspective"),
                F("Erasing", "Erasing", "float", 0.4, "Random erasing probability", min=0, max=0.9, arg="erasing"),
                F("CutMix", "CutMix", "float", 0.0, "CutMix probability", min=0, max=1, arg="cutmix"),
                F("HSV_H", "HSV hue", "float", 0.0, "Disabled by default for thermal/grayscale/palette data so hue changes cannot invent false thermal colours. Enable only for colour datasets after validation.", min=0, max=1, arg="hsv_h"),
                F("HSV_S", "HSV saturation", "float", 0.0, "Disabled by default for thermal/grayscale/palette data; avoid changing the source thermal colour map. Enable only for colour datasets after validation.", min=0, max=1, arg="hsv_s"),
                F("HSV_V", "HSV value", "float", 0.2, "Mild brightness/value augmentation. Increase only after checking grayscale and palette validation performance.", min=0, max=1, arg="hsv_v"),
                F("Degrees", "Rotation (deg)", "float", 0.0, "Random rotation degrees", min=0, max=180, arg="degrees"),
                F("Translate", "Translation", "float", 0.1, "Translation ratio", min=0, max=1, arg="translate"),
                F("Scale", "Scale", "float", 0.5, "Scaling ratio", min=0, max=1, arg="scale"),
                F("Shear", "Shear", "float", 0.0, "Shear degrees", min=0, max=180, arg="shear"),
                F("FlipLR", "Flip left-right", "float", 0.5, "Horizontal flip probability", min=0, max=1, arg="fliplr"),
                F("FlipUD", "Flip up-down", "float", 0.0, "Vertical flip probability", min=0, max=1, arg="flipud"),
                F("BGR", "BGR shuffle", "float", 0.0, "BGR channel shuffle probability", min=0, max=1, arg="bgr"),
                F("AutoAugment", "Auto augment", "select", "None", "Auto-augmentation policy",
                  options=["None", "randaugment", "autoaugment", "augmix"], arg="auto_augment"),
            ]},
            {"title": "Loss weights", "fields": [
                F("Box", "Box loss", "float", 7.5, "Box regression loss weight", min=0, max=100, arg="box"),
                F("Cls", "Cls loss", "float", 0.5, "Classification loss weight", min=0, max=100, arg="cls"),
                F("DFL", "DFL loss", "float", 1.5,
                  "Distribution focal loss weight (legacy: YOLO26 is DFL-free; sent only if changed)",
                  min=0, max=100, arg="dfl", legacy=True),
            ]},
            {"title": "Advanced settings", "fields": [
                F("Freeze", "Freeze layers", "int", 0, "Number of leading layers to freeze", min=0, max=500, arg="freeze"),
                F("Warmup_Epochs", "Warmup epochs", "float", 3.0, "Warmup duration", min=0, max=100, arg="warmup_epochs"),
                F("Warmup_Momentum", "Warmup momentum", "float", 0.8, "Warmup momentum", min=0, max=1, arg="warmup_momentum"),
                F("Warmup_Bias_LR", "Warmup bias LR", "float", 0.1, "Warmup bias learning rate", min=0, max=1, arg="warmup_bias_lr"),
                F("Label_Smoothing", "Label smoothing", "float", 0.0, "Label smoothing epsilon (legacy; sent only if non-zero)", min=0, max=1, arg="label_smoothing", legacy=True),
                F("Close_Mosaic", "Close mosaic", "int", 10, "Disable mosaic for the last N epochs", min=0, max=1000, arg="close_mosaic"),
                F("Dropout", "Dropout", "float", 0.0, "Dropout probability", min=0, max=1, arg="dropout"),
                F("AMP", "AMP", "bool", True,
                  "Automatic mixed precision (enabled by default on CUDA GPUs; automatically disabled on CPU)", arg="amp"),
                F("Fraction", "Dataset fraction", "float", 1.0, "Fraction of the dataset to use (0-1)", min=0.01, max=1, arg="fraction"),
                F("Multi_Scale", "Multi-scale", "bool", False, "Multi-scale training", arg="multi_scale"),
            ]},
            {"title": "Directory configuration", "fields": [
                F("RunsDir", "Runs directory", "path", "runs/obb", "Where training runs are written", pathkind="dir"),
            ]},
            {"title": "Training behaviour & reproducibility", "fields": [
                F("SavePlots", "Save plots", "bool", True, "Save training metric plots to the runs dir", arg="plots"),
                F("Rect", "Rectangular", "bool", False,
                  "Disabled by default for square 1024x1024 tiles; enable only when the dataset is consistently rectangular", arg="rect"),
                F("Deterministic", "Deterministic", "bool", False, "Off by default for CUDA throughput. Deterministic kernels can be slower; enable only when run-to-run reproducibility is required.", arg="deterministic"),
                F("Seed", "Random seed", "int", 42, "RNG seed (0 = random each run)", min=0, max=2**31 - 1),
                F("SavePeriod", "Save period", "int", -1, "Checkpoint every N epochs (-1 = off)", min=-1, max=1000, arg="save_period"),
            F("ValPeriod", "Validate every N epochs", "int", 1,
              "Optional validation interval (1 = validate every epoch, default). Setting 2–5 skips intermediate validation passes while always validating Epoch 1 and the final 2 epochs.",
              min=1, max=50),
                F("TimeLimit", "Time limit (h)", "float", 0.0, "Max training hours (0 = no limit)", min=0, max=1000),
                F("Cache", "Cache", "select", "False", "Cache images to RAM/disk", options=["False", "True", "ram", "disk"]),
                F("CopyPasteMode", "Copy-paste mode", "select", "flip", "Strategy when copy-paste > 0",
                  options=["flip", "mixup"], arg="copy_paste_mode"),
                F("Cls_PW", "Positive class BCE weight", "float", 1.45,
                  "Positive-anchor recall multiplier inside _MaskAwareBCE", min=0.5, max=4.0, wired=True),
                F("IncompleteIgnoreThresh", "Incomplete-label ignore prob", "float", 0.35,
                  "Sigmoid cutoff for ignoring unmarked positive-tile anchors", min=0.20, max=0.90, wired=True),
                F("TrainDevice", "Train device", "select", "auto", "Overrides Device above when not 'auto'", options=_DEVICES),
            ]},
        ],
    },
    {
        "id": "DETECTION", "title": "Detection Thresholds & Options", "accent": "#3498db", "page": "settings",
        "groups": [
            {"title": "Detection thresholds", "fields": [
                F("Conf", "Confidence threshold", "float", 0.25, "0.01-1.0 minimum confidence kept", min=0.01, max=1, wired=True),
                F("NMS_IOU", "NMS IoU threshold", "float", 0.45, "0.05-1.0 overlap above which boxes are merged",
                  min=0.05, max=1, wired=True),
                F("MaxDetections", "Max detections / tile", "int", 1000, "Upper bound per tile", min=1, max=10000, wired=True),
            ]},
            {"title": "Detection options", "fields": [
                F("Provider", "ONNX execution provider", "select", "auto",
                  "Used for .onnx inference. Auto tries CUDA, then DirectML, then CPU. An explicitly selected CUDA or DirectML provider falls back only to CPU if it is unavailable or cannot initialize. Actual selection and fallback are recorded on each inference job.",
                  options=["CPUExecutionProvider", "CUDAExecutionProvider", "DmlExecutionProvider", "auto"], wired=True),
                F("Device", "YOLO inference device", "select", "auto", "Auto selects CUDA when PyTorch reports an available NVIDIA GPU; choose CPU to force CPU inference.", options=_DEVICES, wired=True),
                F("RawBatchSize", "Raw-image GPU batch size", "int", 8, "Number of complete raw images sent together through the single loaded YOLO model (auto-scales to 24 on >=20 GB CUDA GPUs when left at 8).", min=1, max=64, wired=True),
                F("RawLoadWorkers", "Raw-image loading workers", "int", 4, "CPU threads that decode and prepare raw images in parallel before GPU batching. Does not create extra YOLO models.", min=1, max=16, wired=True),
                F("TileBatchSize", "Orthomosaic GPU tile batch size", "int", 24, "Number of orthomosaic tiles sent together to the single loaded YOLO model (24 initially on >=20 GiB GPUs such as RTX 4090; 16 on 11-19 GiB; 8 on <11 GiB).", min=1, max=64, wired=True),
                F("AnomalyOutputMode", "Detected raw-image copy location", "select", "sibling",
                  "Sibling keeps the traditional folder beside raw inputs. Application stores copies under the selected project in the application data folder (useful for read-only inputs).",
                  options=["sibling", "application"], wired=True),
                F("HybridInMemoryLoader", "Hybrid in-memory orthomosaic loader", "bool", False,
                  "Optional adaptive single-read RAM preload when peak working memory fits within the RAM ceiling (off by default to keep streaming windowed GDAL execution predictable).",
                  wired=True),
                F("HybridMaxRamMB", "Hybrid in-memory RAM cap (MB)", "int", 2048,
                  "Maximum uncompressed orthomosaic size (MB) eligible for single-read RAM slicing (also bounded to 25% of available host RAM).",
                  min=128, max=16384, wired=True),
                F("FastBatchLightweightZip", "Fast batch lightweight ZIP export", "bool", True,
                  "Write GeoJSON, KML, CSV, and manifest immediately during Batch Folder runs without blocking the GPU queue on 500 crop JPEGs (full image ZIP builds automatically on download).",
                  wired=True),
                F("AutoCreateExportZip", "Auto-create .zip export after detection", "bool", False,
                  "Disabled by default so .zip archives are created strictly on demand when requested or downloaded (prevents accumulating old .zip files on disk).",
                  wired=True),
                F("AutoYoloePass2", "Auto-run YOLOE-26 Pass-2", "bool", True,
                  "Automatically run full-orthomosaic YOLOE-26 visual-prompt Pass-2 + FP Gates A–C after Pass-1 YOLO26-OBB unless explicitly disabled per job or in Modules & Connectors.",
                  wired=True),
                F("YoloeAutoDownload", "Auto-download YOLOE-26 weights", "bool", True,
                  "Automatically download missing official YOLOE-26 visual-prompt weights (yoloe-26s-seg.pt) into models/yoloe on first run.",
                  wired=True),
                F("YoloeWeights", "YOLOE-26 visual-prompt weights", "str", "yoloe-26s-seg.pt",
                  "Default YOLOE-26 visual-prompt weights filename or local .pt path (*-seg.pt; prompt-free *-seg-pf.pt rejected).",
                  wired=True),
                F("YoloeMaxPromptsPerClass", "YOLOE-26 max prompts per class", "int", 5,
                  "Number of spatially dispersed Pass-1 positive exemplars per class passed to YOLOE-26 Pass-2 (1–12).",
                  min=1, max=12, wired=True),
            ]},
        ],
    },
    {
        "id": "AI_COPILOT", "title": "AI Advisor", "accent": "#f39c12", "page": "settings",
        "groups": [
            {"title": "Provider", "fields": [
                F("Provider", "AI provider", "select", "openai",
                  "Used by the built-in AI Advisor & Autonomous Copilot when no SOLARPV_AI_* environment variables are set.",
                  options=["openai", "gemini", "anthropic", "local"], wired=True),
                F("Model", "AI model", "str", "",
                  'Model name for the selected provider (e.g. "gpt-4o-mini", "gemini-2.5-flash", "claude-sonnet-4-20250514", or local Ollama model).',
                  wired=True),
                F("BaseUrl", "AI base URL (optional / custom gateway / local)", "str", "",
                  "Optional custom OpenAI-compatible or local Ollama endpoint (e.g. http://127.0.0.1:11434/v1). Leave blank for default cloud endpoint.",
                  wired=True),
                F("ApiKey", "AI API key", "secret", "",
                  "Stored encrypted on disk in its own file, separate from this settings file -- never written here in "
                  "plain text. Leave the mask unchanged to keep the current key; clear the field and save to remove it.",
                  wired=True),
            ]},
            {"title": "MCP automation (Antigravity / IDE)", "fields": [
                F("McpUnattendedLocalAutoApprove", "Allow unattended local MCP automation (AFK mode)", "bool", False,
                  "Loopback 127.0.0.1 / localhost only (always blocked for remote/hosted URLs). When enabled, connected MCP agents such as Antigravity can prepare/train YOLO & VLM models, build Ollama domain models, install VLM LoRA dependencies, and run Make Data/Inference without interactive permission prompts while you are AFK.",
                  wired=True),
    F("McpAutoApproveMode", "Saved MCP auto-approve mode", "select", "off",
      "Server-locked MCP approval mode: off (ask every time), scoped (train/detect/VLM/scheduler), or full (auto-approve all MCP tools).",
      options=["off", "scoped", "full"], wired=True),
    F("McpAllowRemoteAutoApprove", "Allow saved MCP auto-approve for remote/LAN/tunnel systems", "bool", False,
      "Explicit opt-in allowing remote systems, LAN browsers, Cloudflare tunnels, and ChatGPT/remote MCP clients to execute tools using your saved MCP auto-approve mode without requiring a local-only Accept prompt.",
      wired=True),
            ]},
            {"title": "Chat attachments", "fields": [
                F("AttachmentRetentionHours", "Attachment retention (hours)", "int", 24,
                  "Chat attachments older than this are deleted automatically (checked at startup, chat, and upload). "
                  "Files used by an approved detection are copied first, so a running job is not affected.",
                  min=1, max=720),
                F("AttachmentMaxTotalMiB", "Attachment storage cap (MiB)", "int", 4096,
                  "When attachments exceed this total, the oldest are deleted first. Recent uploads (last 10 minutes) are never removed.",
                  min=64, max=102400),
                F("DetectionInputRetentionDays", "Staged detection input retention (days)", "int", 14,
                  "Unreferenced attachment copies created for chat-approved detections under cache/ai_detection_inputs "
                  "are deleted after this many days. Copies referenced by active jobs or saved runs are preserved.",
                  min=1, max=365),
            ]},
        ],
    },
    {
        "id": "VLM", "title": "Vision-Language Model (VLM — Qwen3-VL 24GB GPU Ready)", "accent": "#a855f7", "page": "settings",
        "groups": [
            {"title": "VLM provider & Qwen3-VL A/B comparison", "fields": [
                F("BackendMode", "VLM backend mode", "select", "auto",
                  "Unified VLM routing mode: 'auto' uses Provider below, 'local' forces local Ollama/vLLM, 'cloud' forces cloud API key (ignoring loopback BaseUrl), 'hybrid' tries Local Primary first and falls back to Cloud Fallback on error/timeout.",
                  options=["auto", "local", "cloud", "hybrid"], wired=True),
                F("Provider", "VLM provider", "select", "local",
                  "Dedicated Stage-2 vision auditor — strictly separate from AI Advisor. Choose 'local' for Ollama / vLLM / LM Studio (recommended on 24GB GPU: qwen3-vl:8b-instruct at ~8-12GB VRAM, or qwen3-vl:32b-instruct 4-bit sequential) or cloud vision APIs.",
                  options=["openai", "gemini", "anthropic", "local"], wired=True),
                F("Model", "Primary VLM model", "str", "",
                  'Primary vision model (24GB GPU sweet spot: "qwen3-vl:8b-instruct" or "Qwen/Qwen3-VL-8B-Instruct"; cloud: "gemini-2.5-flash", "gpt-4o", "claude-sonnet-4-20250514").',
                  wired=True),
                F("CompareModel", "Comparison VLM model (8B vs 32B A/B test)", "str", "",
                  'Optional secondary VLM model on the same endpoint (e.g. "qwen3-vl:32b-instruct" when primary is "qwen3-vl:8b-instruct") for 1-click side-by-side accuracy & latency comparison.',
                  wired=True),
                F("BaseUrl", "VLM base URL (optional / local)", "str", "",
                  "Local or custom OpenAI-compatible endpoint (e.g. http://127.0.0.1:11434/v1 for Ollama, http://127.0.0.1:8000/v1 for vLLM, or https://... gateway). Leave blank for default.",
                  wired=True),
                F("CloudFallbackProvider", "Hybrid cloud fallback provider", "select", "gemini",
                  "Used automatically as secondary fallback when VLM BackendMode is set to 'hybrid' and the local VLM is offline or overloaded.",
                  options=["gemini", "openai", "anthropic"], wired=True),
                F("CloudFallbackModel", "Hybrid cloud fallback model", "str", "gemini-2.5-flash",
                  'Cloud vision model used when BackendMode is "hybrid" (e.g. "gemini-2.5-flash", "gpt-4o", "claude-sonnet-4-20250514").',
                  wired=True),
                F("ApiKey", "VLM API key", "secret", "",
                  "Stored encrypted on disk in its own SecretStore file, separate from user_settings.json and AI Advisor. Optional when Provider is 'local' on localhost/127.0.0.1.",
                  wired=True),
            ]},
            {"title": "Qwen3-VL spatial grounding (bbox_2d) & dynamic resolution", "fields": [
                F("EnableBBox2D", "Direct bounding-box output (bbox_2d 0–1000)", "bool", True,
                  "Instructs Qwen3-VL to emit structured [x1, y1, x2, y2] coordinates scaled 0–1000 for 1-click YOLO OBB box tightening without needing SAM2.", wired=True),
                F("DynamicResolution", "Native dynamic resolution (no aspect squashing)", "bool", True,
                  "Preserves exact aspect ratios on Qwen3-VL's 32px patch stride without squashing elongated solar cell hairline cracks or busbar interruptions.", wired=True),
                F("MaxPixels", "Dynamic visual pixel budget (max H×W)", "int", 1048576,
                  "Maximum pixel area (H×W) per crop/image sent to VLM (1048576 = ~1024×1024 equivalent at arbitrary aspect ratio; lower to 589824 if running 32B-4bit on 24GB VRAM).",
                  min=131072, max=4194304, wired=True),
                F("AutoReviewEnabled", "Auto VLM Review before GeoJSON export", "bool", True,
                  "Automatically run guarded Gate-D VLM verification on flagged detections before writing GeoJSON exports when a VLM provider is configured.", wired=True),
                F("AutoGateMode", "Auto VLM gate mode", "select", "smart",
                  "'smart' (default) checks Doubtful Queue (Pass-1 borderline 0.20–0.55 + YOLOE Pass-2) AND high-confidence Pass-1 confusion classes (diode_failure vs substring_short_circuit, hotspot, module_failure); 'doubtful_only' checks Doubtful Queue only to save quota; 'all' checks every detection.",
                  options=["smart", "doubtful_only", "all"], wired=True),
                F("FallbackToCopilotKey", "Reuse AI Advisor API key when dedicated VLM key is empty", "bool", False,
                  "When enabled, cloud VLM calls can securely reuse the encrypted AI Co-Pilot API key if VLM.ApiKey is left blank.", wired=True),
            ]},
        ],
    },
    {
        "id": "GENERAL", "title": "Tiling Defaults", "accent": "#1abc9c", "page": "settings",
        "groups": [
            {"title": "Tile defaults", "fields": [
                F("TileProfile", "Default tile profile", "select", "1024x1024", "Default YOLO26-OBB orthomosaic profile aligned with the 1024x1024 model input; camera-native profiles remain selectable",
                  options=["1024x1024", "640x512", "1280x1024"], wired=True),
                F("TileOverlapPct", "Default tile overlap (%)", "int", 20, "Used when opening a source", min=0, max=50, wired=True),
            ]},
        ],
    },
    {
        "id": "PATHS", "title": "Folder Paths", "accent": "#9b59b6", "page": "settings",
        "groups": [
            {"title": "Folder paths (persist across sessions)", "fields": [
                F("DataParentFolder", "Parent data folder (YOLO, VLM & MCP root)", "path", "",
                  "Master parent directory holding all training datasets, validation sets, VLM data, models, and project files. Exposed to connected MCP tools for safe inspection.", pathkind="dir", wired=True),
                F("TrainingInputFolder", "YOLO training data folder", "path", "", "Source folder for YOLO dataset preparation and training", pathkind="dir", wired=True),
                F("VlmTrainingDataFolder", "VLM training data folder", "path", "",
                  "Folder containing VLM SFT/LoRA training datasets, JSONL files, image strips, and RAG rules (optional; MCP also inspects Parent data folder & app VLM pools).", pathkind="dir", wired=True),
                F("TestingDataFolder", "Testing dataset (validation set)", "path", "",
                  "Separate dataset folder used for validation when 'Testing dataset as validation' is selected in Train.", pathkind="dir", wired=True),
                F("DetectInputFolder", "Detect input", "path", "", "Source folder for detection runs", pathkind="dir", wired=True),
                F("ExportDatasetFolder", "Export dataset", "path", "", "YOLO-OBB dataset export root (Annotate)", pathkind="dir", wired=True),
                F("WeightsFolder", "Model weights", "path", "", "Default folder for .pt / .onnx weights", pathkind="dir", wired=True),
                F("AutoClearDatasetCacheAfterRun", "Automatically clear temporary training dataset cache after each run", "bool", True,
                  "Removes only the generated virtual-merge folder after training succeeds or fails. Source datasets, runs, checkpoints and model weights are never deleted.", wired=True),
            ]},
        ],
    },
    {
        "id": "UI", "title": "UI Appearance", "accent": "#1abc9c", "page": "settings",
        "groups": [
            {"title": "UI appearance", "fields": [
                F("Theme", "Theme", "select", "dark", "Light or dark", options=["dark", "light"], wired=True),
                F("AccentColor", "Accent colour", "color", "#00adb5", "Active tab / button colour", wired=True),
                F("BGColor", "Background colour", "color", "#1a1a2e", "Window background (dark theme)", wired=True),
            ]},
        ],
    },
]

# Hard-coded presets taken from the thermal app (Quick Presets).
PRESETS: dict[str, dict[str, Any]] = {
    "ir_cpu": {"Device": "cpu", "FineTune": False, "ResumeFromLast": False, "Epochs": 75, "Batch": 8, "Workers": 4, "LR0": 0.005, "Mosaic": 0.5, "Degrees": 0.0, "FlipLR": 0.3, "HSV_H": 0.0, "HSV_S": 0.0, "HSV_V": 0.2},
    "ir_gpu": {"Device": "cuda", "FineTune": False, "ResumeFromLast": False, "Epochs": 150, "Batch": 8, "Workers": 8, "AutoWorkers": True, "AMP": True, "Cache": "False", "LR0": 0.005, "Warmup_Bias_LR": 0.0, "Mosaic": 0.5, "Degrees": 0.0, "FlipLR": 0.3, "HSV_H": 0.0, "HSV_S": 0.0, "HSV_V": 0.2},
    "ir_gpu_fast_2h": {
        "Device": "cuda", "TrainDevice": "auto", "FineTune": False, "BaseModel": "", "ResumeFromLast": False,
        "Epochs": 60, "Patience": 18, "Batch": 16, "Workers": 4, "AutoWorkers": True, "Cache": "False",
        "Optimizer": "AdamW", "LR0": 0.0005, "LR_Final": 0.01, "Cos_LR": True,
        "Warmup_Epochs": 3.0, "Warmup_Bias_LR": 0.0, "Weight_Decay": 0.0005, "Freeze": 0, "AMP": True,
        "Box": 7.5, "Cls": 0.5, "Label_Smoothing": 0.0, "AutoAugment": "None", "Erasing": 0.0,
        "Mosaic": 0.5, "Close_Mosaic": 10, "Degrees": 0.0, "Perspective": 0.0, "Shear": 0.0,
        "Translate": 0.1, "Scale": 0.5, "FlipLR": 0.5, "FlipUD": 0.0,
        "HSV_H": 0.0, "HSV_S": 0.0, "HSV_V": 0.2,
    },
    "ir_gpu_fresh": {
        "Device": "cuda", "TrainDevice": "auto", "FineTune": False, "BaseModel": "", "ResumeFromLast": False,
        "Epochs": 150, "Patience": 30, "Batch": 8, "Workers": 4, "AutoWorkers": True, "Cache": "False",
        "Optimizer": "AdamW", "LR0": 0.0005, "LR_Final": 0.01, "Cos_LR": True,
        "Warmup_Epochs": 5.0, "Warmup_Bias_LR": 0.0, "Weight_Decay": 0.0005, "Freeze": 0, "AMP": True,
        "Box": 7.5, "Cls": 0.5, "Label_Smoothing": 0.0, "AutoAugment": "None", "Erasing": 0.0,
        "Mosaic": 0.5, "Close_Mosaic": 15, "Degrees": 0.0, "Perspective": 0.0, "Shear": 0.0,
        "Translate": 0.1, "Scale": 0.5, "FlipLR": 0.5, "FlipUD": 0.0,
        "HSV_H": 0.0, "HSV_S": 0.0, "HSV_V": 0.2,
    },
    "ir_gpu_finetune": {
        "Device": "cuda", "TrainDevice": "auto", "FineTune": True, "ResumeFromLast": False,
        "Epochs": 25, "Patience": 8, "Batch": 8, "Workers": 4, "AutoWorkers": True, "Cache": "False",
        "Optimizer": "AdamW", "LR0": 0.0003, "LR_Final": 0.05, "Cos_LR": True,
        "Warmup_Epochs": 1.5, "Warmup_Bias_LR": 0.0, "Weight_Decay": 0.0005, "Freeze": 0, "AMP": True,
        "Box": 7.5, "Cls": 0.5, "Label_Smoothing": 0.0, "AutoAugment": "None", "Erasing": 0.0,
        "Mosaic": 0.25, "Close_Mosaic": 5, "Degrees": 0.0, "Perspective": 0.0, "Shear": 0.0,
        "Translate": 0.1, "Scale": 0.5, "FlipLR": 0.5, "FlipUD": 0.0,
        "HSV_H": 0.0, "HSV_S": 0.0, "HSV_V": 0.2,
    },
}


for _profile, _base in (("ir_recovery", "ir_gpu_finetune"), ("ir_baseline", "ir_gpu_fast_2h")):
    PRESETS[_profile] = {
        **PRESETS[_base],
        "Variant": "yolo26m-obb" if _profile == "ir_recovery" else "yolo26s-obb",
        "TimeLimit": 1.75, "ValPeriod": 1, "Batch": 8, "Patience": 10,
        "Seed": 42, "Fraction": 1.0, "Rect": False, "Multi_Scale": False,
        "MixUp": 0.0, "CutMix": 0.0, "CopyPaste": 0.0, "Scale": 0.2,
        "Mosaic": 0.0, "Close_Mosaic": 0,
    }


def _fields() -> dict[str, dict[str, dict[str, Any]]]:
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for sec in SCHEMA:
        out[sec["id"]] = {f["key"]: f for g in sec["groups"] for f in g["fields"]}
    return out


FIELDS = _fields()


def defaults() -> dict[str, dict[str, Any]]:
    """Execute defaults."""
    return {sid: {k: f["default"] for k, f in fs.items()} for sid, fs in FIELDS.items()}


def coerce(field: dict[str, Any], value: Any) -> Any:
    """Validate and convert one value to the field type. Raises SettingsError."""
    label, typ = field["label"], field["type"]
    try:
        if typ == "bool":
            if isinstance(value, bool):
                return value
            if str(value).strip().lower() in ("true", "1", "yes", "on"):
                return True
            if str(value).strip().lower() in ("false", "0", "no", "off"):
                return False
            raise ValueError("expected true/false")
        if typ in ("int", "float"):
            if isinstance(value, bool) or value is None or str(value).strip() == "":
                raise ValueError("expected a number")
            try:
                num = int(float(value)) if typ == "int" else float(value)
            except (ValueError, TypeError, OverflowError):
                raise ValueError("expected a number") from None
            if typ == "int" and float(value) != num:
                raise ValueError("expected a whole number")
            if num != num or num in (float("inf"), float("-inf")):
                raise ValueError("must be finite")
            if "min" in field and num < field["min"]:
                raise ValueError(f"must be >= {field['min']}")
            if "max" in field and num > field["max"]:
                raise ValueError(f"must be <= {field['max']}")
            return num
        if typ == "select":
            if str(value) not in [str(o) for o in field["options"]]:
                raise ValueError("choose one of: " + ", ".join(map(str, field["options"])))
            return str(value)
        if typ == "secret":
            s_sec = "" if value is None else str(value).strip()
            if s_sec:
                raise ValueError("secret credentials cannot be stored in plaintext settings; use SecretStore")
            return ""
        if typ == "color":
            s = str(value).strip()
            if len(s) != 7 or not s.startswith("#") or any(c not in "0123456789abcdefABCDEF" for c in s[1:]):
                raise ValueError("expected #RRGGBB")
            return s.lower()
        s = "" if value is None else str(value).strip()
        if len(s) > 1024:
            raise ValueError("too long")
        return s
    except (ValueError, TypeError) as exc:
        raise SettingsError(f"{label}: {exc}") from exc


class SettingsStore:
    """JSON-file backed settings with validation. Thread-safe, atomic writes."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def _read(self) -> dict[str, dict[str, Any]]:
        from .filesystem import is_link_or_reparse_point
        if is_link_or_reparse_point(self.path):
            raise SettingsError("Saved settings file cannot be a symbolic link or Windows reparse point.")
        data = defaults()
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return data
        except OSError as exc:
            raise SettingsError(f"Could not read saved settings: {exc}") from exc
        try:
            saved = json.loads(raw)
        except json.JSONDecodeError:
            # Keep the damaged file for diagnosis and recover with safe defaults.
            backup = self.path.with_name(f"{self.path.name}.corrupt-{os.getpid()}")
            try:
                atomic_replace_with_retry(self.path, backup)
            except OSError:
                logging.warning("Could not move corrupt settings file %s aside; defaults will be used.", self.path, exc_info=True)
            return data
        if not isinstance(saved, dict):
            # Preserve structurally invalid JSON (for example, a list at the root) for diagnosis.
            backup = self.path.with_name(f"{self.path.name}.invalid-{os.getpid()}")
            try:
                atomic_replace_with_retry(self.path, backup)
            except OSError:
                logging.warning("Could not move structurally invalid settings file %s aside; defaults will be used.", self.path, exc_info=True)
            return data
        for sid, vals in saved.items():
            if sid in data and isinstance(vals, dict):
                for k, v in vals.items():
                    if k in FIELDS[sid]:
                        try:
                            data[sid][k] = coerce(FIELDS[sid][k], v)
                        except SettingsError as exc:
                            logging.warning("Ignoring invalid persisted setting %s.%s and using its default: %s", sid, k, exc)
        return data

    def get(self) -> dict[str, dict[str, Any]]:
        """Execute get on ``SettingsStore``."""
        with self._lock:
            return self._read()

    def update(self, patch: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """Execute update on ``SettingsStore``."""
        with self._lock:
            data = self._read()
            clean: dict[str, dict[str, Any]] = {}
            for sid, vals in patch.items():
                if sid not in FIELDS or not isinstance(vals, dict):
                    raise SettingsError(f"Unknown settings section: {sid}")
                for k, v in vals.items():
                    if k not in FIELDS[sid]:
                        raise SettingsError(f"Unknown setting: {sid}.{k}")
                    clean.setdefault(sid, {})[k] = coerce(FIELDS[sid][k], v)
            for sid, vals in clean.items():
                data[sid].update(vals)
            self._write(data)
            return data

    def reset(self, sections: list[str] | None = None) -> dict[str, dict[str, Any]]:
        """Execute reset on ``SettingsStore``."""
        with self._lock:
            data = self._read()
            base = defaults()
            for sid in sections or list(base):
                if sid not in base:
                    raise SettingsError(f"Unknown settings section: {sid}")
                data[sid] = base[sid]
            self._write(data)
            return data

    def _write(self, data: dict[str, dict[str, Any]]) -> None:
        import tempfile
        from .filesystem import is_link_or_reparse_point
        if is_link_or_reparse_point(self.path) or is_link_or_reparse_point(self.path.parent):
            raise SettingsError("Settings destination cannot be a symbolic link or Windows reparse point.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{self.path.name}.", suffix=".tmp", dir=str(self.path.parent))
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            if is_link_or_reparse_point(self.path):
                raise SettingsError("Settings destination changed to a symbolic link before save.")
            atomic_replace_with_retry(tmp, self.path)
        except OSError as exc:
            raise SettingsError(f"Could not save settings to {self.path}: {exc}") from exc
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                logging.warning("Could not remove temporary settings file %s", tmp, exc_info=True)


def apply_preset(store: SettingsStore, name: str) -> dict[str, dict[str, Any]]:
    """Execute apply preset."""
    if name not in PRESETS:
        raise SettingsError(f"Unknown preset: {name}")
    return store.update({"TRAINING": {"TimeLimit": 0.0, **PRESETS[name]}})


def resolve_device(value: str) -> str | int | None:
    """Map a UI device string to an Ultralytics ``device`` argument."""
    if value in ("", "auto"):
        try:
            import torch

            return 0 if torch.cuda.is_available() else "cpu"
        except Exception:
            return "cpu"
    if value == "cuda":
        return 0
    if value.isdigit():
        return int(value)
    return value  # "cpu" or "0,1"


def _effective_cpu_count() -> int:
    """Return CPUs available to this process, respecting affinity and quotas."""
    process_cpu_count = getattr(os, "process_cpu_count", None)
    if callable(process_cpu_count):
        try:
            value = process_cpu_count()
            if value is not None and int(value) > 0:
                return int(value)
        except (OSError, TypeError, ValueError, NotImplementedError):
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 473")
    affinity = getattr(os, "sched_getaffinity", None)
    if callable(affinity):
        try:
            value = len(affinity(0))
            if value > 0:
                return value
        except (OSError, TypeError, ValueError, NotImplementedError):
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 481")
    return max(1, int(os.cpu_count() or 1))


def resolve_training_workers(
    train: dict[str, Any],
    device: str | int | None,
    *,
    cpu_count: int | None = None,
    platform_name: str | None = None,
) -> int:
    """Choose DataLoader workers from CPUs actually available to this process.

    ``Workers`` remains an explicit override when ``AutoWorkers`` is disabled. For
    CUDA runs, auto mode uses roughly half the process-visible CPU count, bounded
    to 1..8 (and at most four on Windows). ``process_cpu_count`` and CPU affinity
    are preferred over host-wide ``cpu_count`` so containers and constrained
    service deployments do not oversubscribe their assigned CPU quota. CPU-only
    training keeps the configured worker value because additional processes can
    make CPU-bound runs slower and increase memory use.
    """
    requested = max(0, int(train.get("Workers", 0) or 0))
    if not bool(train.get("AutoWorkers", True)):
        return requested
    # bool is a subclass of int in Python, but it is never a valid device id.
    # Explicit torch-style strings such as ``cuda:0`` can also be supplied by
    # saved settings/API clients even though the standard UI offers ``cuda``.
    if isinstance(device, bool):
        is_cuda = False
    elif isinstance(device, int):
        is_cuda = device >= 0
    elif isinstance(device, str):
        normalized_device = device.strip().casefold()
        is_cuda = (
            normalized_device in {"cuda", "0", "1", "0,1"}
            or (normalized_device.startswith("cuda:") and normalized_device[5:].isdigit())
        )
    else:
        is_cuda = getattr(device, "type", None) == "cuda"
    if not is_cuda:
        return requested
    cores = max(1, int(cpu_count if cpu_count is not None else _effective_cpu_count()))
    workers = max(1, min(8, cores // 2))
    platform_value = platform_name if platform_name is not None else os.name
    if str(platform_value).casefold() in {"nt", "windows", "win32"}:
        workers = min(workers, 4)
    return workers


def training_overrides(train: dict[str, Any]) -> dict[str, Any]:
    """Convert saved TRAINING settings to Ultralytics ``model.train`` keyword arguments.

    Seed 0 means "random each run". ``legacy`` arguments are only sent when changed from default so an
    Ultralytics build that dropped them (e.g. DFL in YOLO26) is not broken by an untouched default.
    """
    import random

    fields = FIELDS["TRAINING"]
    out: dict[str, Any] = {}
    for key, f in fields.items():
        arg = f.get("arg")
        if not arg:
            continue
        val = train.get(key, f["default"])
        if f.get("legacy") and val == f["default"]:
            continue
        if arg == "auto_augment":
            if val == "None":
                continue
        out[arg] = val
    seed = int(train.get("Seed", 42))
    out["seed"] = seed if seed > 0 else random.randint(1, 2**31 - 1)
    cache = str(train.get("Cache", "False"))
    out["cache"] = {"False": False, "True": True}.get(cache, cache)
    tl = float(train.get("TimeLimit", 0.0))
    if tl > 0:
        out["time"] = tl
    dev = train.get("TrainDevice", "auto")
    out["device"] = resolve_device(dev if dev != "auto" else train.get("Device", "auto"))
    out["workers"] = resolve_training_workers(train, out["device"])
    return out
