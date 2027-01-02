"""Path-jailed YOLO, VLM, and Parent-Folder data discovery & read-only inspection for MCP tools."""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty

import logging
import os
from pathlib import Path
from typing import Any

from .filesystem import (
    PathBoundaryError,
    is_link_or_reparse_point,
    is_real_directory,
    is_regular_nonsymlink_file,
    open_regular_file_verified,
    reject_linked_path_components,
    resolve_within_root,
)

logger = logging.getLogger(__name__)

_ALLOWED_READ_EXTS: frozenset[str] = frozenset({
    ".yaml", ".yml", ".json", ".jsonl", ".geojson", ".kml", ".xml", ".txt", ".csv", ".tsv",
    ".md", ".ini", ".cfg", ".log", ".toml", ".example",
    ".py", ".html", ".css", ".js", ".ts", ".tsx", ".bat", ".ps1", ".sh", ".spec", ".sql",
})
_SOURCE_CODE_LIKE_EXTS: frozenset[str] = frozenset({
    ".py", ".html", ".css", ".js", ".ts", ".tsx", ".bat", ".ps1", ".sh", ".spec", ".sql", ".md",
})
_BLOCKED_BASENAME_TOKENS: tuple[str, ...] = (
    "secret", "credential", "password", "token", ".env", "api_key", "apikey", "user_settings.json",
)
_BLOCKED_EXTS: frozenset[str] = frozenset({".enc", ".key", ".pem", ".p12", ".pfx", ".sqlite3", ".db"})
_IMAGE_EXTS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"})
_SKIP_DIR_NAMES: frozenset[str] = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv", ".pytest_cache"})


def _is_sensitive_filename(name: str) -> bool:
    low = str(name or "").strip().casefold()
    if not low:
        return True
    if low in {".env.example", ".env.sample", ".env.template"}:
        return False
    suffix = Path(low).suffix
    if suffix in _BLOCKED_EXTS:
        return True
    if suffix in _SOURCE_CODE_LIKE_EXTS:
        # Allow legitimate source/test files inside parent folders (e.g. secret_store.py, test_auth_tokens.py)
        return False
    return any(tok in low for tok in _BLOCKED_BASENAME_TOKENS)


_SOURCE_SAFE_EXACT_NAMES: frozenset[str] = frozenset({".env.example", ".env.sample", ".env.template"})
_SOURCE_BLOCKED_EXACT_NAMES: frozenset[str] = frozenset({
    ".env", "user_settings.json", "ui_state.json",
})
_SOURCE_BLOCKED_PREFIXES: tuple[str, ...] = (
    ".env.", ".ai_api_key", ".vlm_api_key", "email_credentials",
)


def _is_sensitive_source_path(rel_path: str) -> bool:
    """Block runtime credential, key, and SQLite DB files while allowing real code files like secret_store.py."""
    clean = str(rel_path or "").strip().replace("\\", "/").strip("/")
    if not clean:
        return True
    for part in Path(clean).parts:
        low = part.strip().casefold()
        if not low:
            return True
        if low in _SOURCE_SAFE_EXACT_NAMES:
            continue
        if Path(low).suffix in _BLOCKED_EXTS:
            return True
        if low in _SOURCE_BLOCKED_EXACT_NAMES or low.startswith(_SOURCE_BLOCKED_PREFIXES):
            return True
    return False


def resolve_configured_data_roots(
    app_home: Path,
    settings_dict: dict[str, Any] | None,
    *,
    hosted_data_root: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Resolve user-configured Settings -> PATHS folders plus app_home for MCP read-only inspection."""
    cfg = settings_dict if isinstance(settings_dict, dict) else {}
    paths_sec = dict_or_empty(cfg.get("PATHS"))
    train_sec = dict_or_empty(cfg.get("TRAINING"))
    home_resolved = Path(app_home).expanduser().resolve()
    hosted_resolved = Path(hosted_data_root).expanduser().resolve() if hosted_data_root is not None else None

    raw_map: dict[str, tuple[str, str]] = {
        "data_parent": ("PATHS.DataParentFolder", str(paths_sec.get("DataParentFolder") or "").strip()),
        "training_input": ("PATHS.TrainingInputFolder", str(paths_sec.get("TrainingInputFolder") or "").strip()),
        "testing_data": ("PATHS.TestingDataFolder", str(paths_sec.get("TestingDataFolder") or "").strip()),
        "vlm_training_data": ("PATHS.VlmTrainingDataFolder", str(paths_sec.get("VlmTrainingDataFolder") or "").strip()),
        "detect_input": ("PATHS.DetectInputFolder", str(paths_sec.get("DetectInputFolder") or "").strip()),
        "export_dataset": ("PATHS.ExportDatasetFolder", str(paths_sec.get("ExportDatasetFolder") or "").strip()),
        "weights_folder": ("PATHS.WeightsFolder", str(paths_sec.get("WeightsFolder") or "").strip()),
        "runs_dir": ("TRAINING.RunsDir", str(train_sec.get("RunsDir") or "").strip()),
        "app_home": ("SOLARPV_HOME", str(home_resolved)),
    }

    resolved_map: dict[str, dict[str, Any]] = {}
    for key, (setting_key, raw_val) in raw_map.items():
        if not raw_val:
            resolved_map[key] = {
                "setting_key": setting_key,
                "configured": False,
                "accessible": False,
                "label": "not set",
                "resolved_path": None,
                "reason": "not configured in Settings -> General & Paths",
            }
            continue
        raw_path = Path(raw_val).expanduser()
        if not raw_path.is_absolute() and key == "runs_dir":
            raw_path = home_resolved / raw_path
        try:
            if hosted_resolved is not None:
                reject_linked_path_components(hosted_resolved, raw_path, label=setting_key)
                cand = resolve_within_root(hosted_resolved, raw_path, label=setting_key, must_exist=True)
            else:
                if is_link_or_reparse_point(raw_path):
                    raise PathBoundaryError(f"{setting_key} cannot be a symbolic link or reparse point.")
                cand = raw_path.resolve(strict=True)
            if not is_real_directory(cand):
                raise ValueError("Path is not a regular directory.")
            resolved_map[key] = {
                "setting_key": setting_key,
                "configured": True,
                "accessible": True,
                "label": cand.name or str(cand),
                "resolved_path": cand,
                "reason": "ok",
            }
        except (OSError, ValueError, PathBoundaryError) as exc:
            resolved_map[key] = {
                "setting_key": setting_key,
                "configured": True,
                "accessible": False,
                "label": raw_path.name or raw_val,
                "resolved_path": None,
                "reason": str(exc),
            }
    return resolved_map


def _count_files_shallow(folder: Path, *, exts: frozenset[str] | None = None, cap: int = 20000) -> int:
    if not is_real_directory(folder) or is_link_or_reparse_point(folder):
        return 0
    total = 0
    try:
        for child in folder.iterdir():
            if is_regular_nonsymlink_file(child):
                if exts is None or child.suffix.casefold() in exts:
                    total += 1
                    if total >= cap:
                        break
    except OSError:
        return total
    return total


def _scan_root_for_artifacts(
    folder_key: str,
    root: Path,
    *,
    max_depth: int = 3,
    limit: int = 120,
) -> dict[str, list[dict[str, Any]]]:
    yolo_datasets: list[dict[str, Any]] = []
    vlm_datasets: list[dict[str, Any]] = []
    models: list[dict[str, Any]] = []

    depth_cap = max(1, min(6, int(max_depth)))
    item_cap = max(10, min(500, int(limit)))
    root_parts = len(root.parts)

    for cur_str, dirnames, filenames in os.walk(root, followlinks=False):
        cur = Path(cur_str)
        rel_depth = len(cur.parts) - root_parts
        kept_dirs: list[str] = []
        for dn in sorted(dirnames):
            if dn in _SKIP_DIR_NAMES or dn.startswith("."):
                continue
            dp = cur / dn
            if is_link_or_reparse_point(dp):
                continue
            if rel_depth < depth_cap:
                kept_dirs.append(dn)
        dirnames[:] = kept_dirs

        rel_dir = "." if cur == root else cur.relative_to(root).as_posix()
        lower_files = {fn.casefold(): fn for fn in filenames}

        if "data.yaml" in lower_files and len(yolo_datasets) < item_cap:
            yaml_fn = lower_files["data.yaml"]
            yaml_p = cur / yaml_fn
            if is_regular_nonsymlink_file(yaml_p):
                img_count = (
                    _count_files_shallow(cur / "images", exts=_IMAGE_EXTS)
                    + _count_files_shallow(cur / "images" / "train", exts=_IMAGE_EXTS)
                    + _count_files_shallow(cur / "images" / "val", exts=_IMAGE_EXTS)
                    + _count_files_shallow(cur / "train" / "images", exts=_IMAGE_EXTS)
                    + _count_files_shallow(cur / "val" / "images", exts=_IMAGE_EXTS)
                )
                lbl_count = (
                    _count_files_shallow(cur / "labels", exts=frozenset({".txt"}))
                    + _count_files_shallow(cur / "labels" / "train", exts=frozenset({".txt"}))
                    + _count_files_shallow(cur / "labels" / "val", exts=frozenset({".txt"}))
                    + _count_files_shallow(cur / "train" / "labels", exts=frozenset({".txt"}))
                    + _count_files_shallow(cur / "val" / "labels", exts=frozenset({".txt"}))
                )
                yolo_datasets.append({
                    "folder_key": folder_key,
                    "relative_dir": rel_dir,
                    "data_yaml_relative_path": f"{rel_dir}/{yaml_fn}" if rel_dir != "." else yaml_fn,
                    "name": cur.name,
                    "has_supervision_manifest": "supervision_manifest.json" in lower_files,
                    "has_dataset_manifest": "dataset_manifest.json" in lower_files,
                    "image_count": img_count,
                    "label_count": lbl_count,
                })

        for fn in sorted(filenames):
            low = fn.casefold()
            if _is_sensitive_filename(fn):
                continue
            fp = cur / fn
            if not is_regular_nonsymlink_file(fp):
                continue
            rel_file = f"{rel_dir}/{fn}" if rel_dir != "." else fn
            if len(vlm_datasets) < item_cap and (
                low.endswith(".jsonl")
                or low == "dataset_info.json"
                or low.startswith("modelfile")
                or low.endswith("_rules.json")
                or ("vlm" in low and low.endswith((".json", ".zip", ".yaml", ".yml")))
            ):
                try:
                    sz = int(fp.stat().st_size)
                except OSError:
                    sz = 0
                vlm_datasets.append({
                    "folder_key": folder_key,
                    "relative_path": rel_file,
                    "name": fn,
                    "size_bytes": sz,
                    "kind": (
                        "vlm_jsonl" if low.endswith(".jsonl")
                        else "vlm_rag_rules" if low.endswith("_rules.json")
                        else "vlm_modelfile" if low.startswith("modelfile")
                        else "vlm_dataset_meta"
                    ),
                })
            elif len(models) < item_cap and low.endswith((".pt", ".onnx")):
                try:
                    sz = int(fp.stat().st_size)
                except OSError:
                    sz = 0
                models.append({
                    "folder_key": folder_key,
                    "relative_path": rel_file,
                    "name": fn,
                    "format": "onnx" if low.endswith(".onnx") else "pt",
                    "size_bytes": sz,
                })

    return {"yolo_datasets": yolo_datasets, "vlm_datasets": vlm_datasets, "models": models}


def build_mcp_data_inventory(
    app_home: Path,
    settings_dict: dict[str, Any] | None,
    *,
    folder_key: str = "all",
    subpath: str = "",
    max_depth: int = 3,
    limit: int = 200,
    hosted_data_root: Path | None = None,
) -> dict[str, Any]:
    """Build a complete inventory of configured Settings folders, YOLO datasets, VLM training data, feedback pools, and optional directory listing."""
    roots = resolve_configured_data_roots(app_home, settings_dict, hosted_data_root=hosted_data_root)
    req_key = str(folder_key or "all").strip().casefold()
    if req_key != "all" and req_key not in roots:
        raise ValueError(f"Unknown folder_key {folder_key!r}. Valid keys: all, {', '.join(sorted(roots))}.")

    folders_summary = {
        k: {
            "setting_key": info["setting_key"],
            "configured": info["configured"],
            "accessible": info["accessible"],
            "label": info["label"],
            "reason": info["reason"],
        }
        for k, info in roots.items()
    }

    browse_result: dict[str, Any] | None = None
    if req_key != "all":
        root_info = roots[req_key]
        root_dir = root_info.get("resolved_path")
        if root_dir is None:
            raise ValueError(f"Folder {req_key!r} ({root_info['setting_key']}) is not configured or unavailable: {root_info['reason']}")
        rel_sub = str(subpath or "").strip().replace("\\", "/").lstrip("/")
        if ".." in Path(rel_sub).parts:
            raise ValueError("Relative subpath cannot contain '..'.")
        target_dir = root_dir if not rel_sub else (root_dir / rel_sub)
        reject_linked_path_components(root_dir, target_dir, label=req_key)
        resolved_target = resolve_within_root(root_dir, target_dir, label=req_key, must_exist=True)
        if not is_real_directory(resolved_target):
            raise ValueError("Requested subpath is not a directory.")

        entries: list[dict[str, Any]] = []
        cap = max(1, min(500, int(limit)))
        for child in sorted(resolved_target.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold())):
            if is_link_or_reparse_point(child):
                continue
            if child.name.startswith(".") or _is_sensitive_filename(child.name):
                continue
            try:
                is_dir = is_real_directory(child)
                is_file = (not is_dir) and is_regular_nonsymlink_file(child)
                if not (is_dir or is_file):
                    continue
                entries.append({
                    "name": child.name,
                    "relative_path": child.relative_to(root_dir).as_posix(),
                    "directory": is_dir,
                    "size_bytes": (0 if is_dir else int(child.stat().st_size)),
                    "readable_metadata": (not is_dir) and (child.suffix.casefold() in _ALLOWED_READ_EXTS),
                })
            except OSError:
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/mcp_data_access.py:325", exc_info=True)
                continue
            if len(entries) >= cap:
                break
        browse_result = {
            "folder_key": req_key,
            "setting_key": root_info["setting_key"],
            "root_label": root_info["label"],
            "subpath": "" if resolved_target == root_dir else resolved_target.relative_to(root_dir).as_posix(),
            "entry_count": len(entries),
            "entries": entries,
        }

    scan_keys = [req_key] if req_key != "all" else [
        "data_parent", "training_input", "testing_data", "vlm_training_data", "weights_folder", "export_dataset",
    ]
    yolo_all: list[dict[str, Any]] = []
    vlm_all: list[dict[str, Any]] = []
    models_all: list[dict[str, Any]] = []
    scanned_paths: set[str] = set()

    for k in scan_keys:
        r_dir = roots[k].get("resolved_path")
        if r_dir is None:
            continue
        rk_norm = os.path.normcase(str(r_dir))
        if rk_norm in scanned_paths:
            continue
        scanned_paths.add(rk_norm)
        found = _scan_root_for_artifacts(k, r_dir, max_depth=max_depth, limit=limit)
        yolo_all.extend(found["yolo_datasets"])
        vlm_all.extend(found["vlm_datasets"])
        models_all.extend(found["models"])

    home_dir = roots["app_home"].get("resolved_path")
    managed_pools: dict[str, Any] = {}
    if home_dir is not None and req_key in {"all", "app_home", "vlm_training_data"}:
        for pool_name, rel_sub_dir in (
            ("reviewed_confirmed_positives", "reviewed_confirmed_positives"),
            ("reviewed_missed_issues", "reviewed_missed_issues"),
            ("hard_negatives", "negative_samples/hard_negatives"),
            ("vlm_sft_packages", "vlm_sft_packages"),
            ("vlm_rag", "vlm_rag"),
            ("vlm_lora_workspaces", "models/vlm_lora"),
            ("models", "models"),
        ):
            p_dir = home_dir / rel_sub_dir
            if is_real_directory(p_dir) and not is_link_or_reparse_point(p_dir):
                managed_pools[pool_name] = {
                    "exists": True,
                    "relative_dir": rel_sub_dir,
                    "item_count": sum(1 for _ in p_dir.iterdir() if not is_link_or_reparse_point(_)),
                }
                if pool_name in {"vlm_sft_packages", "vlm_rag", "vlm_lora_workspaces", "models"}:
                    sub_found = _scan_root_for_artifacts("app_home", p_dir, max_depth=2, limit=60)
                    for item in sub_found["vlm_datasets"]:
                        item["relative_path"] = f"{rel_sub_dir}/{item['relative_path']}"
                        vlm_all.append(item)
                    for item in sub_found["models"]:
                        item["relative_path"] = f"{rel_sub_dir}/{item['relative_path']}"
                        models_all.append(item)
            else:
                managed_pools[pool_name] = {"exists": False, "relative_dir": rel_sub_dir, "item_count": 0}

    return {
        "folders": folders_summary,
        "yolo_datasets": yolo_all[:limit],
        "vlm_datasets": vlm_all[:limit],
        "models": models_all[:limit],
        "managed_pools": managed_pools,
        "browse": browse_result,
    }


def read_mcp_data_metadata_file(
    app_home: Path,
    settings_dict: dict[str, Any] | None,
    *,
    folder_key: str,
    relative_path: str,
    max_bytes: int = 32768,
    start_line: int | None = None,
    end_line: int | None = None,
    from_end: bool = False,
    hosted_data_root: Path | None = None,
) -> dict[str, Any]:
    """Safely read a bounded metadata/text/source file inside a user-configured Settings folder."""
    roots = resolve_configured_data_roots(app_home, settings_dict, hosted_data_root=hosted_data_root)
    req_key = str(folder_key or "").strip().casefold()
    if req_key not in roots:
        raise ValueError(f"Unknown folder_key {folder_key!r}.")
    root_info = roots[req_key]
    root_dir = root_info.get("resolved_path")
    if root_dir is None:
        raise ValueError(f"Folder {req_key!r} ({root_info['setting_key']}) is not configured or unavailable.")

    rel_clean = str(relative_path or "").strip().replace("\\", "/").lstrip("/")
    if not rel_clean or ".." in Path(rel_clean).parts:
        raise ValueError("A safe relative_path without '..' is required.")
    cand = root_dir / rel_clean
    if _is_sensitive_filename(cand.name) or any(_is_sensitive_filename(part) for part in Path(rel_clean).parts):
        raise PermissionError("Reading credential, secret, or database files through MCP is prohibited.")
    if cand.suffix.casefold() not in _ALLOWED_READ_EXTS:
        raise ValueError(f"Only metadata/source text files ({', '.join(sorted(_ALLOWED_READ_EXTS))}) can be read.")

    reject_linked_path_components(root_dir, cand, label=f"{req_key}/{rel_clean}")
    resolved = resolve_within_root(root_dir, cand, label=f"{req_key}/{rel_clean}", must_exist=True)
    if not is_regular_nonsymlink_file(resolved):
        raise ValueError("Target is not a regular file.")

    size_bytes = int(resolved.stat().st_size)
    if start_line is not None or end_line is not None:
        with open_regular_file_verified(resolved) as fh:
            raw_full = fh.read(_MAX_MCP_WRITE_BYTES + 1)
        if len(raw_full) > _MAX_MCP_WRITE_BYTES:
            raise ValueError("File exceeds 8 MiB line-read limit; read by byte window instead.")
        lines = raw_full.decode("utf-8", errors="replace").splitlines()
        s_i = max(1, int(start_line or 1))
        e_i = max(s_i, min(len(lines), int(end_line or (s_i + 399))))
        sliced = lines[s_i - 1 : e_i]
        return {
            "folder_key": req_key,
            "relative_path": resolved.relative_to(root_dir).as_posix(),
            "size_bytes": size_bytes,
            "total_lines": len(lines),
            "start_line": s_i,
            "end_line": e_i,
            "truncated": e_i < len(lines),
            "content": "\n".join(sliced),
        }

    cap = max(256, min(262144, int(max_bytes)))
    with open_regular_file_verified(resolved) as fh:
        if from_end and size_bytes > cap:
            fh.seek(max(0, size_bytes - cap))
            raw = fh.read(cap)
            truncated = True
        else:
            raw = fh.read(cap + 1)
            truncated = len(raw) > cap
    text = raw[:cap].decode("utf-8", errors="replace")
    return {
        "folder_key": req_key,
        "relative_path": resolved.relative_to(root_dir).as_posix(),
        "size_bytes": size_bytes,
        "truncated": truncated,
        "from_end": bool(from_end),
        "content": text,
    }


_ALLOWED_WRITE_DATA_EXTS: frozenset[str] = frozenset({
    ".yaml", ".yml", ".json", ".jsonl", ".geojson", ".kml", ".xml", ".txt", ".csv", ".tsv",
    ".md", ".ini", ".toml", ".cfg", ".log", ".example",
    ".py", ".html", ".css", ".js", ".ts", ".tsx", ".bat", ".ps1", ".sh", ".spec", ".sql",
})
_ALLOWED_SOURCE_EXTS: frozenset[str] = frozenset({
    ".py", ".html", ".css", ".js", ".ts", ".tsx", ".json", ".yaml", ".yml", ".toml", ".md", ".txt", ".tsv", ".ini", ".cfg", ".example", ".ps1", ".bat", ".sh", ".spec",
})
_MAX_MCP_WRITE_BYTES = 8 * 1024 * 1024  # 8 MiB atomic text edit cap (covers index.html)


def _atomic_write_text_no_follow(target: Path, content: str) -> int:
    """Atomically write UTF-8 text using O_NOFOLLOW|O_EXCL temp file + os.replace."""
    import uuid as _uuid

    raw_bytes = content.encode("utf-8")
    if len(raw_bytes) > _MAX_MCP_WRITE_BYTES:
        raise ValueError(f"File write exceeds {_MAX_MCP_WRITE_BYTES} byte limit.")
    target.parent.mkdir(parents=True, exist_ok=True)
    if is_link_or_reparse_point(target.parent) or is_link_or_reparse_point(target):
        raise PermissionError("Refusing to write through a symbolic link or reparse point.")
    tmp = target.parent / f".{target.name}.{os.getpid()}.{_uuid.uuid4().hex[:8]}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(tmp), flags, 0o600)
    try:
        os.write(fd, raw_bytes)
        os.fsync(fd)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            logging.getLogger(__name__).debug("Atomic MCP write fd close skipped during error cleanup")
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            logging.getLogger(__name__).debug("Atomic MCP write temp cleanup skipped")
        raise
    else:
        os.close(fd)
    from .core.filesystem import atomic_replace_with_retry
    atomic_replace_with_retry(tmp, target)
    return len(raw_bytes)


def write_mcp_data_file(
    app_home: Path,
    settings_dict: dict[str, Any] | None,
    *,
    folder_key: str,
    relative_path: str,
    content: str | None = None,
    search_text: str | None = None,
    replace_text: str | None = None,
    replace_all: bool = False,
    hosted_data_root: Path | None = None,
) -> dict[str, Any]:
    """Safely write or patch any non-sensitive text/data/source file inside a configured Settings folder (full MCP mode)."""
    import ast as _ast

    roots = resolve_configured_data_roots(app_home, settings_dict, hosted_data_root=hosted_data_root)
    req_key = str(folder_key or "").strip().casefold()
    if req_key not in roots:
        raise ValueError(f"Unknown folder_key {folder_key!r}.")
    root_info = roots[req_key]
    root_dir = root_info.get("resolved_path")
    if root_dir is None:
        raise ValueError(f"Folder {req_key!r} ({root_info['setting_key']}) is not configured or unavailable.")

    rel_clean = str(relative_path or "").strip().replace("\\", "/").lstrip("/")
    if not rel_clean or ".." in Path(rel_clean).parts:
        raise ValueError("A safe relative_path without '..' is required.")
    cand = root_dir / rel_clean
    if _is_sensitive_filename(cand.name) or any(_is_sensitive_filename(part) for part in Path(rel_clean).parts):
        raise PermissionError("Writing credential, secret, or database files through MCP is prohibited.")
    if cand.suffix.casefold() not in _ALLOWED_WRITE_DATA_EXTS:
        raise ValueError(f"Only text/data/source files ({', '.join(sorted(_ALLOWED_WRITE_DATA_EXTS))}) can be written.")

    reject_linked_path_components(root_dir, cand, label=f"{req_key}/{rel_clean}")
    resolved = resolve_within_root(root_dir, cand, label=f"{req_key}/{rel_clean}", must_exist=False)

    replacements_made = 0
    if content is not None:
        new_text = str(content)
        mode = "overwrite"
        replacements_made = 1
    elif search_text is not None and replace_text is not None:
        if not resolved.is_file():
            raise ValueError(f"Cannot patch non-existent file: {rel_clean}")
        old_text = resolved.read_text(encoding="utf-8")
        needle = str(search_text)
        if not needle or needle not in old_text:
            raise ValueError("search_text was not found in target file.")
        if replace_all:
            replacements_made = old_text.count(needle)
            new_text = old_text.replace(needle, str(replace_text))
            mode = "patch_all"
        else:
            replacements_made = 1
            new_text = old_text.replace(needle, str(replace_text), 1)
            mode = "patch"
    else:
        raise ValueError("Provide either 'content' or both 'search_text' and 'replace_text'.")

    if resolved.suffix.casefold() == ".py":
        try:
            _ast.parse(new_text, filename=str(resolved))
        except SyntaxError as exc:
            raise ValueError(f"Refused to write invalid Python syntax in {rel_clean}: {exc}") from exc

    written = _atomic_write_text_no_follow(resolved, new_text)
    return {
        "ok": True,
        "mode": mode,
        "folder_key": req_key,
        "relative_path": resolved.relative_to(root_dir).as_posix(),
        "bytes_written": written,
        "replacements": replacements_made,
    }


def read_mcp_source_file(
    app_root: Path,
    *,
    relative_path: str,
    start_line: int = 1,
    end_line: int = 400,
) -> dict[str, Any]:
    """Read a bounded slice of an application source file inside app_root."""
    root_dir = Path(app_root).expanduser().resolve()
    rel_clean = str(relative_path or "").strip().replace("\\", "/").lstrip("/")
    if not rel_clean or ".." in Path(rel_clean).parts:
        raise ValueError("A safe relative_path without '..' is required.")
    cand = root_dir / rel_clean
    if _is_sensitive_source_path(rel_clean):
        raise PermissionError("Reading credential, secret, or database files is prohibited.")
    if cand.suffix.casefold() not in _ALLOWED_SOURCE_EXTS:
        raise ValueError(f"Only source text files ({', '.join(sorted(_ALLOWED_SOURCE_EXTS))}) can be read.")
    reject_linked_path_components(root_dir, cand, label=f"source/{rel_clean}")
    resolved = resolve_within_root(root_dir, cand, label=f"source/{rel_clean}", must_exist=True)
    if not is_regular_nonsymlink_file(resolved):
        raise ValueError("Target is not a regular file.")
    text = resolved.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    s_i = max(1, int(start_line))
    e_i = max(s_i, min(len(lines), int(end_line)))
    sliced = lines[s_i - 1 : e_i]
    return {
        "ok": True,
        "relative_path": resolved.relative_to(root_dir).as_posix(),
        "total_lines": len(lines),
        "start_line": s_i,
        "end_line": e_i,
        "content": "\n".join(sliced),
    }


def write_mcp_source_file(
    app_root: Path,
    *,
    relative_path: str,
    content: str | None = None,
    search_text: str | None = None,
    replace_text: str | None = None,
    replace_all: bool = False,
) -> dict[str, Any]:
    """Atomically edit or patch an application source file inside app_root (validates Python AST before commit)."""
    import ast as _ast

    root_dir = Path(app_root).expanduser().resolve()
    rel_clean = str(relative_path or "").strip().replace("\\", "/").lstrip("/")
    if not rel_clean or ".." in Path(rel_clean).parts:
        raise ValueError("A safe relative_path without '..' is required.")
    cand = root_dir / rel_clean
    if _is_sensitive_source_path(rel_clean):
        raise PermissionError("Writing credential, secret, or database files is prohibited.")
    if cand.suffix.casefold() not in _ALLOWED_SOURCE_EXTS:
        raise ValueError(f"Only source text files ({', '.join(sorted(_ALLOWED_SOURCE_EXTS))}) can be edited.")
    reject_linked_path_components(root_dir, cand, label=f"source/{rel_clean}")
    resolved = resolve_within_root(root_dir, cand, label=f"source/{rel_clean}", must_exist=False)

    replacements_made = 0
    if content is not None:
        new_text = str(content)
        mode = "overwrite"
        replacements_made = 1
    elif search_text is not None and replace_text is not None:
        if not resolved.is_file():
            raise ValueError(f"Cannot patch non-existent source file: {rel_clean}")
        old_text = resolved.read_text(encoding="utf-8")
        needle = str(search_text)
        if not needle or needle not in old_text:
            raise ValueError("search_text was not found in target source file.")
        if replace_all:
            replacements_made = old_text.count(needle)
            new_text = old_text.replace(needle, str(replace_text))
            mode = "patch_all"
        else:
            replacements_made = 1
            new_text = old_text.replace(needle, str(replace_text), 1)
            mode = "patch"
    else:
        raise ValueError("Provide either 'content' or both 'search_text' and 'replace_text'.")

    if resolved.suffix.casefold() == ".py":
        try:
            _ast.parse(new_text, filename=str(resolved))
        except SyntaxError as exc:
            raise ValueError(f"Refused to write invalid Python syntax in {rel_clean}: {exc}") from exc

    written = _atomic_write_text_no_follow(resolved, new_text)
    return {
        "ok": True,
        "mode": mode,
        "relative_path": resolved.relative_to(root_dir).as_posix(),
        "bytes_written": written,
        "replacements": replacements_made,
    }


def delete_mcp_data_file(
    app_home: Path,
    settings_dict: dict[str, Any] | None,
    *,
    folder_key: str,
    relative_path: str,
    hosted_data_root: Path | None = None,
) -> dict[str, Any]:
    """Safely delete a non-sensitive text/label/GeoJSON/YAML/JSON file inside a configured Settings folder (full MCP mode only)."""
    roots = resolve_configured_data_roots(app_home, settings_dict, hosted_data_root=hosted_data_root)
    req_key = str(folder_key or "").strip().casefold()
    if req_key not in roots:
        raise ValueError(f"Unknown folder_key {folder_key!r}.")
    root_info = roots[req_key]
    root_dir = root_info.get("resolved_path")
    if root_dir is None:
        raise ValueError(f"Folder {req_key!r} ({root_info['setting_key']}) is not configured or unavailable.")
    rel_clean = str(relative_path or "").strip().replace("\\", "/").lstrip("/")
    if not rel_clean or ".." in Path(rel_clean).parts:
        raise ValueError("A safe relative_path without '..' is required.")
    cand = root_dir / rel_clean
    if _is_sensitive_filename(cand.name) or any(_is_sensitive_filename(part) for part in Path(rel_clean).parts):
        raise PermissionError("Deleting credential, secret, or database files through MCP is prohibited.")
    if cand.suffix.casefold() not in _ALLOWED_WRITE_DATA_EXTS:
        raise ValueError(f"Only text/data files ({', '.join(sorted(_ALLOWED_WRITE_DATA_EXTS))}) can be deleted via MCP.")
    reject_linked_path_components(root_dir, cand, label=f"{req_key}/{rel_clean}")
    resolved = resolve_within_root(root_dir, cand, label=f"{req_key}/{rel_clean}", must_exist=True)
    if not is_regular_nonsymlink_file(resolved):
        raise ValueError("Target is not a regular file.")
    resolved.unlink()
    return {
        "ok": True,
        "folder_key": req_key,
        "deleted_relative_path": resolved.relative_to(root_dir).as_posix(),
    }


def list_mcp_source_files(
    app_root: Path,
    *,
    subpath: str = "",
    limit: int = 300,
) -> dict[str, Any]:
    """List application source files inside app_root so AI agents can locate modules before reading/patching."""
    root_dir = Path(app_root).expanduser().resolve()
    rel_clean = str(subpath or "").strip().replace("\\", "/").strip("/")
    if rel_clean and ".." in Path(rel_clean).parts:
        raise ValueError("A safe subpath without '..' is required.")
    target = (root_dir / rel_clean) if rel_clean else root_dir
    reject_linked_path_components(root_dir, target, label=f"source/{rel_clean or '.'}")
    resolved_target = resolve_within_root(root_dir, target, label=f"source/{rel_clean or '.'}", must_exist=True)
    if not is_real_directory(resolved_target):
        raise ValueError("Target subpath is not a directory.")

    cap = max(1, min(2000, int(limit)))
    files_out: list[dict[str, Any]] = []
    truncated = False
    for cur_dir, dirnames, filenames in os.walk(resolved_target, followlinks=False):
        cur_p = Path(cur_dir)
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in _SKIP_DIR_NAMES and not d.startswith(".") and not is_link_or_reparse_point(cur_p / d)
        )
        for fn in sorted(filenames):
            fp = cur_p / fn
            rel_fp = fp.relative_to(root_dir).as_posix()
            if _is_sensitive_source_path(rel_fp) or fp.suffix.casefold() not in _ALLOWED_SOURCE_EXTS:
                continue
            if not is_regular_nonsymlink_file(fp):
                continue
            files_out.append({
                "relative_path": fp.relative_to(root_dir).as_posix(),
                "size_bytes": int(fp.stat().st_size),
            })
            if len(files_out) >= cap:
                truncated = True
                break
        if truncated:
            break
    return {
        "ok": True,
        "subpath": rel_clean,
        "count": len(files_out),
        "truncated": truncated,
        "files": files_out,
    }


def search_mcp_source(
    app_root: Path,
    *,
    query: str,
    subpath: str = "thermoai",
    max_matches: int = 60,
    case_sensitive: bool = False,
) -> dict[str, Any]:
    """Search application source files for an error string, symbol, or route so AI agents can pinpoint bugs fast."""
    q = str(query or "").strip()
    if len(q) < 2 or len(q) > 200:
        raise ValueError("Search query must be between 2 and 200 characters.")
    listed = list_mcp_source_files(app_root, subpath=subpath, limit=1500)
    root_dir = Path(app_root).expanduser().resolve()
    cap = max(1, min(200, int(max_matches)))
    q_cmp = q if case_sensitive else q.casefold()
    matches: list[dict[str, Any]] = []
    for item in listed["files"]:
        fp = root_dir / item["relative_path"]
        try:
            if int(item["size_bytes"]) > _MAX_MCP_WRITE_BYTES:
                continue
            raw_lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/mcp_data_access.py:736", exc_info=True)
            continue
        for lineno, line_txt in enumerate(raw_lines, start=1):
            hay = line_txt if case_sensitive else line_txt.casefold()
            if q_cmp in hay:
                matches.append({
                    "relative_path": item["relative_path"],
                    "line": lineno,
                    "text": line_txt[:220],
                })
                if len(matches) >= cap:
                    return {"ok": True, "query": q, "count": len(matches), "truncated": True, "matches": matches}
    return {"ok": True, "query": q, "count": len(matches), "truncated": False, "matches": matches}


def delete_mcp_source_file(
    app_root: Path,
    *,
    relative_path: str,
) -> dict[str, Any]:
    """Safely delete a non-sensitive source/test file inside app_root (full MCP connector mode only)."""
    root_dir = Path(app_root).expanduser().resolve()
    rel_clean = str(relative_path or "").strip().replace("\\", "/").lstrip("/")
    if not rel_clean or ".." in Path(rel_clean).parts:
        raise ValueError("A safe relative_path without '..' is required.")
    if _is_sensitive_source_path(rel_clean):
        raise PermissionError("Deleting credential, secret, or database files is prohibited.")
    cand = root_dir / rel_clean
    if cand.suffix.casefold() not in _ALLOWED_SOURCE_EXTS:
        raise ValueError(f"Only source text files ({', '.join(sorted(_ALLOWED_SOURCE_EXTS))}) can be deleted.")
    reject_linked_path_components(root_dir, cand, label=f"source/{rel_clean}")
    resolved = resolve_within_root(root_dir, cand, label=f"source/{rel_clean}", must_exist=True)
    if not is_regular_nonsymlink_file(resolved):
        raise ValueError("Target is not a regular file.")
    resolved.unlink()
    return {
        "ok": True,
        "deleted_relative_path": resolved.relative_to(root_dir).as_posix(),
    }


_MCP_BLOCKED_DIRECT_ROUTES: frozenset[str] = frozenset({
    "/api/v1/system/mcp/policy",
    "/api/v1/system/mcp/auto-configure",
    "/api/v1/backup/restore",
    "/api/v1/system/open-folder",
    "/api/v1/system/folder-path",
    "/api/v1/system/install-torch",
    "/api/v1/system/app-update/apply",
    "/api/v1/system/startup",
    "/api/v1/browse",
    "/api/v1/workspace/browse",
})
_MCP_LOCKED_COPILOT_KEYS: frozenset[str] = frozenset({
    "mcpautoapprovemode",
    "mcpunattendedlocalautoapprove",
    "mcpallowremoteautoapprove",
})
_MCP_PATH_FIELD_NAMES: frozenset[str] = frozenset({
    "path",
    "root",
    "asset",
    "asset_path",
    "source",
    "source_path",
    "source_root",
    "dataset",
    "dataset_path",
    "dataset_parent",
    "validation_dataset_dir",
    "prepared_dataset_dir",
    "replay_source_dir",
    "yolo_dataset_path",
    "local_yolo_dataset_path",
    "folder",
    "folder_path",
    "directory",
    "directory_path",
    "orthomosaic",
    "orthomosaic_path",
    "geojson_path",
    "master_geojson_path",
    "reflectance_map_path",
    "module_footprints_path",
    "image_path",
    "annotation_path",
    "input_path",
    "raw_folder_path",
    "raw_frames_dir",
    "model_path",
    "weights_path",
    "base_model",
    "basemodel",
    "base_model_override",
    "checkpoint_path",
    "resume_from_checkpoint",
    "data_yaml",
    "data_yaml_path",
    "expected_dataset_yamls",
    "out_dir",
    "output_dir",
    "runsdir",
    "zip_path",
    "selected_tif_paths",
    "training_only_yamls",
    "source_image",
    "yoloe_weights_path",
    "yoloeweightspath",
    "calibration_path",
    "tif_path",
    "parent_dir",
    "initial_dir",
    "archive_path",
    "destination",
    "dest_path",
    "target_path",
})


def _is_within_any_allowed_root(candidate: Path, allowed_roots: list[Path], *, label: str) -> bool:
    """Return True only when candidate resolves strictly inside at least one non-symlink allowed root."""
    from pathlib import PureWindowsPath

    raw_str = str(candidate)
    if "\x00" in raw_str:
        raise PermissionError(f"MCP path '{label}' contains an illegal null byte.")
    if raw_str.startswith(("\\\\", "//")):
        raise PermissionError(f"MCP path '{label}' cannot use UNC or Windows device prefixes.")
    if len(raw_str) >= 2 and raw_str[0].isalpha() and raw_str[1] == ":" and (len(raw_str) == 2 or raw_str[2] not in ("\\", "/")):
        raise PermissionError(f"MCP path '{label}' cannot use drive-relative Windows paths.")
    win_p = PureWindowsPath(raw_str)
    if os.name != "nt" and win_p.is_absolute() and not candidate.is_absolute():
        return False
    cand_exp = candidate.expanduser()
    if not cand_exp.is_absolute():
        return False
    if is_link_or_reparse_point(cand_exp):
        raise PermissionError(f"MCP path '{label}' cannot be a symbolic link or reparse point.")
    resolved = cand_exp.resolve(strict=False)
    for root in allowed_roots:
        try:
            resolved.relative_to(root)
        except ValueError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/mcp_data_access.py:854", exc_info=True)
            continue
        reject_linked_path_components(root, cand_exp, label=label)
        resolve_within_root(root, cand_exp, label=label, must_exist=False)
        return True
    return False


def validate_mcp_request_parent_folder_jail(
    app_home: Path,
    app_root: Path,
    settings_dict: dict[str, Any] | None,
    *,
    method: str,
    route_path: str,
    query_items: list[tuple[str, str]] | None = None,
    json_payload: Any = None,
    hosted_data_root: Path | None = None,
) -> None:
    """Strictly localize all MCP requests (even in full mode) to DataParentFolder + configured SolarPV workspace + app_root source."""
    import re as _re
    from urllib.parse import urlsplit as _urlsplit

    norm_path = str(route_path or "").rstrip("/") or "/"
    norm_method = str(method or "GET").upper()

    if norm_path in _MCP_BLOCKED_DIRECT_ROUTES or norm_path.startswith(
        ("/api/v1/system/local-tunnel", "/api/v1/system/docker-host", "/api/v1/system/setup/")
    ):
        raise PermissionError(
            f"Endpoint '{norm_path}' cannot be invoked by MCP; use Parent-Folder-jailed MCP tools or the local HelioRise UI."
        )

    # /api/v1/system/mcp-source/* already jails relative_path/subpath strictly inside app_root
    if norm_path.startswith("/api/v1/system/mcp-source/"):
        return

    home_resolved = Path(app_home).expanduser().resolve()
    roots_map = resolve_configured_data_roots(app_home, settings_dict, hosted_data_root=hosted_data_root)
    allowed_roots: list[Path] = []
    for rinfo in roots_map.values():
        rp = rinfo.get("resolved_path")
        if isinstance(rp, Path) and rp not in allowed_roots:
            allowed_roots.append(rp)
    if home_resolved not in allowed_roots:
        allowed_roots.append(home_resolved)
    ai_sec_full = (settings_dict.get("AI_COPILOT") or {}) if isinstance(settings_dict, dict) else {}
    if str(ai_sec_full.get("McpAutoApproveMode") or "").strip().casefold() == "full":
        app_root_resolved = Path(app_root).expanduser().resolve()
        if app_root_resolved not in allowed_roots:
            allowed_roots.append(app_root_resolved)

    data_parent_root = roots_map.get("data_parent", {}).get("resolved_path")
    settings_anchor_roots: list[Path] = []
    if isinstance(data_parent_root, Path):
        settings_anchor_roots.append(data_parent_root)
    settings_anchor_roots.append(home_resolved)

    # Guard settings reset / update against self-escalation or parent-folder escape
    if norm_path == "/api/v1/settings/reset" and norm_method == "POST":
        secs = json_payload.get("sections") if isinstance(json_payload, dict) else None
        if secs is None or (isinstance(secs, list) and any(str(s).strip().upper() in {"AI_COPILOT", "PATHS"} for s in secs)):
            raise PermissionError("MCP clients cannot reset AI_COPILOT approval policy or PATHS parent-folder boundaries.")
        return

    if norm_path == "/api/v1/settings" and norm_method in {"PUT", "POST", "PATCH"}:
        vals = json_payload.get("values") if isinstance(json_payload, dict) else None
        if isinstance(vals, dict):
            for sec_name, sec_body in vals.items():
                sec_up = str(sec_name).strip().upper()
                if not isinstance(sec_body, dict):
                    continue
                if sec_up == "AI_COPILOT":
                    for k in sec_body:
                        k_cf = str(k).strip().casefold()
                        if k_cf in _MCP_LOCKED_COPILOT_KEYS:
                            raise PermissionError("MCP clients cannot modify their own MCP approval policy.")
                        if k_cf == "apikey":
                            raise PermissionError("MCP clients cannot modify stored AI_COPILOT credentials.")
                elif sec_up == "VLM":
                    for k in sec_body:
                        if str(k).strip().casefold() == "apikey":
                            raise PermissionError("MCP clients cannot modify stored VLM credentials.")
                elif sec_up == "PATHS":
                    for pk, pv in sec_body.items():
                        if isinstance(pv, str) and pv.strip():
                            cand_p = Path(pv.strip()).expanduser()
                            if not _is_within_any_allowed_root(cand_p, settings_anchor_roots, label=f"PATHS.{pk}"):
                                raise PermissionError(
                                    f"MCP cannot set PATHS.{pk} outside the configured DataParentFolder / SolarPV workspace."
                                )
                elif sec_up == "TRAINING":
                    for tk, tv in sec_body.items():
                        tk_cf = str(tk).strip().casefold()
                        if tk_cf not in {"runsdir", "basemodel"} or not isinstance(tv, str) or not tv.strip():
                            continue
                        raw_tv = tv.strip()
                        if tk_cf == "basemodel" and _re.fullmatch(r"yolo[A-Za-z0-9._-]+\.pt", raw_tv):
                            continue
                        cand_tp = Path(raw_tv).expanduser()
                        if not cand_tp.is_absolute() and tk_cf == "runsdir":
                            cand_tp = home_resolved / cand_tp
                        check_roots = allowed_roots if tk_cf == "basemodel" else settings_anchor_roots
                        if not _is_within_any_allowed_root(cand_tp, check_roots, label=f"TRAINING.{tk}"):
                            raise PermissionError(
                                f"MCP cannot set TRAINING.{tk} outside the configured DataParentFolder / SolarPV workspace."
                            )
                elif sec_up == "DETECTION":
                    for dk, dv in sec_body.items():
                        dk_cf = str(dk).strip().casefold()
                        if dk_cf == "yoloeweightspath" and isinstance(dv, str) and dv.strip():
                            raw_dv = dv.strip()
                            if _re.fullmatch(r"yoloe-[A-Za-z0-9._-]+\.pt", raw_dv):
                                continue
                            cand_dp = Path(raw_dv).expanduser()
                            if not _is_within_any_allowed_root(cand_dp, allowed_roots, label=f"DETECTION.{dk}"):
                                raise PermissionError(
                                    f"MCP cannot set DETECTION.{dk} outside the configured DataParentFolder / SolarPV workspace."
                                )
                # Also guard any other path-like key inside any settings section
                for sk, sv in sec_body.items():
                    sk_cf = str(sk).strip().casefold()
                    if sec_up in {"PATHS", "TRAINING", "DETECTION"} and sk_cf in {"runsdir", "basemodel", "yoloeweightspath"}:
                        continue
                    if sec_up == "PATHS":
                        continue
                    if isinstance(sv, str) and sv.strip() and (
                        sk_cf in _MCP_PATH_FIELD_NAMES or sk_cf.endswith(("path", "paths", "dir", "dirs", "folder", "folders"))
                    ):
                        cand_any = Path(sv.strip()).expanduser()
                        if not _is_within_any_allowed_root(cand_any, allowed_roots, label=f"{sec_name}.{sk}"):
                            raise PermissionError(
                                f"MCP cannot set {sec_name}.{sk} outside the configured DataParentFolder / SolarPV workspace."
                            )
        return

    def _check_field(key_cf: str, val: Any) -> None:
        if not isinstance(val, str) or not val.strip():
            return
        if key_cf in {"relative_path", "subpath"} and norm_path.startswith("/api/v1/system/mcp-data/"):
            return
        is_path_key = key_cf in _MCP_PATH_FIELD_NAMES or key_cf.endswith(
            ("_path", "_paths", "_dir", "_dirs", "_folder", "_folders", "_root", "_roots", "_yaml", "_yamls", "_file", "_files")
        )
        if not is_path_key:
            return
        raw = val.strip()
        sp = _urlsplit(raw)
        if sp.scheme and sp.scheme.casefold() in {"http", "https", "s3", "gs"}:
            return
        # Allow HuggingFace repo IDs (Org/Model) and bare standard YOLO weight tags on base_model/BaseModel
        if key_cf in {"base_model", "basemodel", "base_model_override"}:
            if _re.fullmatch(r"yolo[A-Za-z0-9._-]+\.(?:pt|onnx)", raw):
                return
            if (
                _re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}/[A-Za-z0-9][A-Za-z0-9._-]{0,119}", raw)
                and not raw.startswith(("/", "\\", ".", "~"))
                and not Path(raw).expanduser().exists()
            ):
                return
        cand = Path(raw).expanduser()
        if not cand.is_absolute() and key_cf == "runsdir":
            cand = home_resolved / cand
        if not _is_within_any_allowed_root(cand, allowed_roots, label=key_cf):
            raise PermissionError(
                f"MCP filesystem access for '{key_cf}' is strictly localized to the configured Parent Folder (DataParentFolder) and SolarPV workspace."
            )

    def _walk(node: Any, cur_key: str = "") -> None:
        if isinstance(node, dict):
            for ck, cv in node.items():
                _walk(cv, str(ck).strip().casefold())
        elif isinstance(node, list):
            for item in node:
                _walk(item, cur_key)
        else:
            _check_field(cur_key, node)

    for qk, qv in (query_items or []):
        _check_field(str(qk).strip().casefold(), qv)
    if json_payload is not None:
        _walk(json_payload)
