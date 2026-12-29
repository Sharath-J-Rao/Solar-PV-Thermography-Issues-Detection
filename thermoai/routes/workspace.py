"""Workspace, hosted file-picker, native browse, and folder-path routes."""
from __future__ import annotations
import logging

import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException

from ..filesystem import PathBoundaryError, is_link_or_reparse_point, is_real_directory, is_regular_nonsymlink_file, reject_linked_path_components, resolve_within_root
from ..schemas import BrowseRequest, ChangeFolderRequest, ModuleFootprintsInspectRequest


def build_router(
    *,
    app_home: Path,
    deploy_mode: str,
    hosted_data_root: Path | None,
    run_native_dialog: Callable[[str, str, str], str],
    dialog_unavailable_cls: type[Exception],
    installation_path_state_files: Callable[[], tuple[Path, Path]],
    atomic_write_path: Callable[[Path, str], None],
    settings: Any | None = None,
) -> APIRouter:
    """Register workspace, hosted file-picker, and footprint-inspection endpoints."""
    router = APIRouter(tags=["workspace"])

    @router.get("/api/v1/hosted/files")
    def hosted_files(path: str = "") -> dict[str, Any]:
        """List only real entries within the configured hosted data root."""
        if deploy_mode != "hosted" or hosted_data_root is None:
            raise HTTPException(status_code=404, detail="Hosted picker is unavailable.")
        try:
            root = hosted_data_root.resolve(strict=True)
            raw_dir = Path(path).expanduser() if path else root
            candidate_dir = raw_dir if raw_dir.is_absolute() else (root / raw_dir)
            reject_linked_path_components(root, candidate_dir, label="Hosted picker directory")
            directory = resolve_within_root(root, candidate_dir, label="Hosted picker directory", must_exist=True)
            if not is_real_directory(directory):
                raise ValueError("Not a directory")
            entries = []
            for child in directory.iterdir():
                if is_link_or_reparse_point(child):
                    continue
                try:
                    child.resolve(strict=True).relative_to(root)
                    is_dir = is_real_directory(child)
                    if is_dir or is_regular_nonsymlink_file(child):
                        entries.append({"name": child.name, "path": str(child), "directory": is_dir})
                except (OSError, ValueError):
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/routes/workspace.py:50", exc_info=True)
                    continue
                if len(entries) >= 2000:
                    break
            return {
                "path": str(directory),
                "parent": str(directory.parent) if directory != root else None,
                "entries": sorted(entries, key=lambda entry: (not entry["directory"], entry["name"].casefold())),
            }
        except (OSError, ValueError, PathBoundaryError):
            raise HTTPException(status_code=400, detail="Directory is unavailable within the hosted data root.")

    @router.post("/api/v1/browse")
    def browse_path(request: BrowseRequest) -> dict[str, Any]:
        if deploy_mode == "hosted":
            raise HTTPException(status_code=403, detail="Native file dialogs are disabled in hosted mode.")
        start = request.initial_dir if request.initial_dir and Path(request.initial_dir).is_dir() else ""
        try:
            raw_sel = run_native_dialog(request.kind, request.title, start)
            if request.kind == "files":
                paths_out = [p.strip() for p in str(raw_sel or "").splitlines() if p.strip()]
                parent_d = str(Path(paths_out[0]).parent) if paths_out else ""
                return {"path": (paths_out[0] if paths_out else ""), "paths": paths_out, "parent_dir": parent_d}
            return {"path": raw_sel}
        except dialog_unavailable_cls as exc:
            raise HTTPException(status_code=500, detail=f"Browse dialog failed: {exc}") from exc

    @router.post("/api/v1/system/module-footprints/inspect")
    def inspect_module_footprints(request: ModuleFootprintsInspectRequest) -> dict[str, Any]:
        """Validate an individual-PV-module polygon layer before starting inference."""
        try:
            target_path = request.path
            if hosted_data_root is not None:
                raw = Path(target_path).expanduser()
                reject_linked_path_components(hosted_data_root, raw, label="module_footprints_path")
                target_path = str(resolve_within_root(hosted_data_root, raw, label="module_footprints_path", must_exist=True))
            from ..module_association import inspect_module_footprint_file
            return inspect_module_footprint_file(target_path)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Module-footprint layer is invalid: {exc}") from exc

    @router.get("/api/v1/system/folder-path")
    def get_application_folder_path() -> dict[str, Any]:
        return {"path": str(app_home), "restart_required": False}

    @router.post("/api/v1/system/folder-path")
    def change_application_folder_path(request: ChangeFolderRequest) -> dict[str, Any]:
        """Save a manually entered data/environment path for the next launch."""
        if deploy_mode == "hosted":
            raise HTTPException(status_code=403, detail="Application folder changes are disabled in hosted mode.")
        selected = request.path.strip()
        if not selected:
            raise HTTPException(status_code=422, detail="Enter an application folder path")
        target = Path(selected).expanduser()
        if not target.is_absolute():
            raise HTTPException(status_code=422, detail="The application folder must be an absolute path")
        try:
            target.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(prefix=".solarpv-write-check-", dir=target, delete=True):
                pass
            version_file, shared_file = installation_path_state_files()
            atomic_write_path(version_file, str(target.resolve()))
            atomic_write_path(shared_file, str(target.resolve()))
        except OSError as exc:
            raise HTTPException(status_code=422, detail=f"The application folder is not writable: {exc}") from exc
        return {
            "path": str(target.resolve()),
            "restart_required": True,
            "current_path": str(app_home),
            "data_moved": False,
            "message": "The folder path is saved for the next launch. Existing data was not moved; keep the previous folder until you have copied anything you still need.",
        }

    _workspace_browse_cache: dict[tuple[str, int, bool, bool], tuple[float, dict[str, Any]]] = {}
    _workspace_browse_lock = threading.Lock()

    def _collect_browsable_roots() -> list[dict[str, Any]]:
        """Collect validated, non-symlink Host Workstation roots (jailed to hosted_data_root in hosted mode)."""
        import os as _os
        import string as _string
        from ..mcp_data_access import resolve_configured_data_roots

        settings_dict = settings.get() if settings is not None else {}
        info = resolve_configured_data_roots(
            app_home,
            settings_dict,
            hosted_data_root=(hosted_data_root if deploy_mode == "hosted" else None),
        )
        roots: list[dict[str, Any]] = []
        seen_resolved: set[str] = set()

        def _add_root(root_id: str, label: str, cand: Path | None) -> None:
            if not isinstance(cand, Path):
                return
            try:
                if is_link_or_reparse_point(cand) or not is_real_directory(cand):
                    return
                res = cand.resolve(strict=True)
                if deploy_mode == "hosted" and hosted_data_root is not None:
                    h_root = hosted_data_root.resolve(strict=True)
                    reject_linked_path_components(h_root, res, label=label)
                    res.relative_to(h_root)
                key = _os.path.normcase(str(res))
                if key in seen_resolved:
                    return
                seen_resolved.add(key)
                roots.append({"id": root_id, "label": label, "resolved": res})
            except (OSError, ValueError, PathBoundaryError):
                return

        if deploy_mode == "hosted" and hosted_data_root is not None:
            _add_root("hosted_root", "Hosted Data Root", hosted_data_root)
            _add_root("uploads_complete", "Uploaded Files", hosted_data_root / "uploads" / "complete")

        friendly_labels = (
            ("data_parent", "Parent Data Folder"),
            ("training_input", "Training Datasets Folder"),
            ("testing_data", "Validation / Testing Folder"),
            ("vlm_training_data", "VLM Training Datasets"),
            ("detect_input", "Detection Input Folder"),
            ("export_dataset", "Make Dataset Output Folder"),
            ("weights_folder", "Model Weights Folder"),
            ("runs_dir", "Training Runs Folder"),
        )
        for r_key, r_lbl in friendly_labels:
            rp = (info.get(r_key) or {}).get("resolved_path")
            if isinstance(rp, Path):
                _add_root(r_key, f"{r_lbl} ({rp.name or str(rp)})", rp)

        if deploy_mode != "hosted":
            _add_root("uploads_complete", "Uploaded Files (uploads/complete)", app_home / "uploads" / "complete")
            _add_root("app_home", f"HelioRise App Home ({app_home.name})", app_home)
            try:
                user_home = Path.home()
                _add_root("user_home", f"Host User Home ({user_home.name or str(user_home)})", user_home)
            except Exception:
                import logging as _fallback_log
                _fallback_log.getLogger(__name__).debug('User home directory unavailable.')
            if _os.name == "nt":
                for letter in _string.ascii_uppercase:
                    drv = Path(f"{letter}:\\")
                    try:
                        if drv.exists():
                            _add_root(f"drive_{letter.lower()}", f"Host Local Disk ({letter}:\\)", drv)
                    except OSError:
                        continue
            else:
                _add_root("fs_root", "Host Filesystem Root (/)", Path("/"))
        return roots

    @router.get("/api/v1/workspace/browse")
    def browse_project_directories(path: str = "", include_files: bool = False) -> dict[str, Any]:
        """List actual directories (and optionally regular non-sensitive files) across authorized Host Workstation roots."""
        from ..mcp_data_access import _is_sensitive_filename

        roots = _collect_browsable_roots()
        if not roots:
            raise HTTPException(status_code=422, detail="No accessible Host Workstation folder is available.")

        hosted_rel = (deploy_mode == "hosted" and hosted_data_root is not None)
        primary_root: Path = (
            hosted_data_root.resolve(strict=True)
            if hosted_rel and hosted_data_root is not None
            else roots[0]["resolved"]
        )

        raw_q = str(path or "").strip()
        try:
            if not raw_q or raw_q == ".":
                active_root = primary_root
                directory = primary_root
            else:
                cand_in = Path(raw_q).expanduser()
                matched_root: Path | None = None
                if hosted_rel:
                    cand_abs = cand_in if cand_in.is_absolute() else (primary_root / cand_in)
                    reject_linked_path_components(primary_root, cand_abs, label="Hosted workspace directory")
                    directory = resolve_within_root(primary_root, cand_abs, label="Hosted workspace directory", must_exist=True)
                    matched_root = primary_root
                else:
                    if not cand_in.is_absolute():
                        cand_abs = primary_root / cand_in
                    else:
                        cand_abs = cand_in
                    if is_link_or_reparse_point(cand_abs):
                        raise PathBoundaryError("Symbolic links and reparse points cannot be browsed.")
                    cand_resolved = cand_abs.resolve(strict=True)
                    # Match the most specific allowed root on the Host Workstation
                    best_depth = -1
                    for r_entry in roots:
                        r_path: Path = r_entry["resolved"]
                        try:
                            cand_resolved.relative_to(r_path)
                            depth = len(r_path.parts)
                            if depth > best_depth:
                                best_depth = depth
                                matched_root = r_path
                        except ValueError:
                            continue
                    if matched_root is None:
                        raise PathBoundaryError("Requested path is outside accessible Host Workstation roots.")
                    reject_linked_path_components(matched_root, cand_abs, label="Host Workstation directory")
                    directory = resolve_within_root(matched_root, cand_abs, label="Host Workstation directory", must_exist=True)
                active_root = matched_root or primary_root

            if not is_real_directory(directory):
                raise ValueError("Not a directory")
            rel_dir = directory.relative_to(active_root)
            if any(_is_sensitive_filename(part) for part in rel_dir.parts):
                raise PermissionError("Sensitive folder is unavailable")

            inc_files = bool(include_files)
            dir_mtime_ns = int(directory.stat().st_mtime_ns)
            cache_key = (str(directory), dir_mtime_ns, hosted_rel, inc_files)
            now_mono = time.monotonic()

            def _fmt_browse_path(target: Path) -> str:
                if hosted_rel:
                    rel = target.relative_to(primary_root).as_posix()
                    return "." if rel in {"", "."} else rel
                return str(target)

            roots_payload = [
                {
                    "id": str(r["id"]),
                    "label": str(r["label"]),
                    "path": _fmt_browse_path(r["resolved"]),
                }
                for r in roots
            ]

            with _workspace_browse_lock:
                hit = _workspace_browse_cache.get(cache_key)
                if hit is not None and (now_mono - hit[0]) <= 5.0:
                    return {**hit[1], "roots": roots_payload, "active_root": _fmt_browse_path(active_root)}

            entries = []
            try:
                children_iter = list(directory.iterdir())
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=f"Permission denied reading host folder: {directory}") from exc

            for child in children_iter:
                if _is_sensitive_filename(child.name):
                    continue
                try:
                    if is_link_or_reparse_point(child):
                        continue
                    if is_real_directory(child):
                        entries.append({"name": child.name, "path": _fmt_browse_path(child), "directory": True})
                    elif inc_files and is_regular_nonsymlink_file(child):
                        entries.append({"name": child.name, "path": _fmt_browse_path(child), "directory": False})
                except OSError:
                    continue
                if len(entries) >= 2000:
                    break

            parent_out: str | None = None
            if directory != active_root and directory.parent != directory:
                try:
                    if hosted_rel:
                        directory.parent.relative_to(primary_root)
                    parent_out = _fmt_browse_path(directory.parent)
                except ValueError:
                    parent_out = None

            result_doc = {
                "path": _fmt_browse_path(directory),
                "parent": parent_out,
                "entries": sorted(entries, key=lambda item: (not bool(item.get("directory")), item["name"].casefold())),
            }
            with _workspace_browse_lock:
                if len(_workspace_browse_cache) >= 256:
                    _workspace_browse_cache.clear()
                _workspace_browse_cache[cache_key] = (now_mono, result_doc)
            return {**result_doc, "roots": roots_payload, "active_root": _fmt_browse_path(active_root)}
        except HTTPException:
            raise
        except (OSError, ValueError, PathBoundaryError, PermissionError) as exc:
            raise HTTPException(status_code=403, detail="Directory is unavailable within the project root.") from exc

    return router
