"""Validated application-database and settings backup/restore support.

The archive intentionally stores the SQLite application registry and small app
configuration files. It does not copy external source images, datasets, exported
rasters, or model weights; those locations are reported in the backup manifest.
"""
from __future__ import annotations
import logging

import hashlib
import gzip
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__ as APP_VERSION
from .core.filesystem import atomic_replace_with_retry
from .filesystem import sha256_file as _sha256_file
from .filesystem import (copy_regular_file_verified, is_link_or_reparse_point, is_real_directory,
                         is_regular_nonsymlink_file, open_regular_file_verified,
                         reject_linked_path_components)
from .store import SCHEMA_VERSION, SQLiteStore

BACKUP_FORMAT = "solarpv-thermography-app-backup"
BACKUP_VERSION = 1
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_MEMBER_BYTES = 1024 * 1024 * 1024
MAX_CONFIG_BYTES = 8 * 1024 * 1024
MAX_RETAINED_BACKUPS = 10
DB_NAME = "database.sqlite3"
VLM_DB_NAME = "vlm_review_proposals.sqlite3"
CONFIG_NAMES = ("user_settings.json", "ui_state.json")
LEDGER_JSON_MEMBERS = (
    "config/modules_state.json",
    "cache/training_scheduler/run_ledger.json",
)
ALLOWED_MEMBERS = {"manifest.json", DB_NAME, VLM_DB_NAME, *CONFIG_NAMES, *LEDGER_JSON_MEMBERS}
_EVIDENCE_MEMBER = re.compile(
    r"^(?:projects/[A-Za-z0-9_-]{1,128}/evidence/inference|"
    r"cache/inference_evidence/[A-Za-z0-9_-]{1,128})/[A-Za-z0-9_-]{1,128}\.json\.gz$"
)
_VLM_RAG_MEMBER = re.compile(r"^vlm_rag/[A-Za-z0-9._-]{1,128}_rules\.json$")
_CLASS_THRESH_MEMBER = re.compile(r"^models/(?:[A-Za-z0-9._-]{1,128}/){0,3}class_conf_thresholds\.json$")


class BackupError(ValueError):
    """Raised when a backup cannot be safely created, validated or restored."""


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    from .core.filesystem import atomic_write_json
    atomic_write_json(path, payload, indent=2, ensure_ascii=False, allow_nan=False, mode=0o644)


def _validate_config_file(path: Path, filename: str) -> None:
    try:
        with open_regular_file_verified(path) as stream:
            if os.fstat(stream.fileno()).st_size > MAX_CONFIG_BYTES:
                raise BackupError(f"Backup configuration file is too large: {filename}")
            raw = stream.read(MAX_CONFIG_BYTES + 1)
        if len(raw) > MAX_CONFIG_BYTES:
            raise BackupError(f"Backup configuration file is too large: {filename}")
        value = json.loads(raw.decode("utf-8"))
    except BackupError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupError(f"Backup configuration file is invalid: {filename}") from exc
    if not isinstance(value, dict):
        raise BackupError(f"Backup configuration must contain a JSON object: {filename}")


def _validate_vlm_rag_file(path: Path, filename: str) -> None:
    try:
        with open_regular_file_verified(path) as stream:
            if os.fstat(stream.fileno()).st_size > MAX_CONFIG_BYTES:
                raise BackupError(f"VLM RAG rules file is too large: {filename}")
            raw = stream.read(MAX_CONFIG_BYTES + 1)
        if len(raw) > MAX_CONFIG_BYTES:
            raise BackupError(f"VLM RAG rules file is too large: {filename}")
        value = json.loads(raw.decode("utf-8"))
    except BackupError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupError(f"VLM RAG rules file is invalid: {filename}") from exc
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise BackupError(f"VLM RAG rules file must contain a JSON list of rule objects: {filename}")


def _check_database(path: Path, *, allow_older_schema: bool = False) -> int:
    """Validate SQLite integrity and schema compatibility without mutating the file."""
    if not is_regular_nonsymlink_file(path):
        raise BackupError("Application database must be a regular, non-symlink file.")
    try:
        connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise BackupError(f"SQLite integrity check failed: {integrity}")
            migrations = int(connection.execute("SELECT MAX(id) FROM schema_migrations").fetchone()[0] or 0)
            compatible = (1 <= migrations <= SCHEMA_VERSION) if allow_older_schema else migrations == SCHEMA_VERSION
            if not compatible:
                expectation = f"1..{SCHEMA_VERSION}" if allow_older_schema else str(SCHEMA_VERSION)
                raise BackupError(
                    f"Database schema version {migrations!r} is incompatible; expected {expectation}."
                )
            foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchmany(1)
            if foreign_key_errors:
                raise BackupError("SQLite backup contains foreign-key violations.")
        finally:
            connection.close()
        return migrations
    except sqlite3.Error as exc:
        raise BackupError(f"Backup does not contain a readable application database: {exc}") from exc


def _prune_backups(backup_dir: Path) -> None:
    candidates = []
    for path in backup_dir.glob("application-backup-*.zip"):
        try:
            if is_regular_nonsymlink_file(path):
                candidates.append((path.lstat().st_mtime, path))
        except OSError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/backup.py:138", exc_info=True)
            continue
    candidates.sort(key=lambda item: item[0], reverse=True)
    for _, obsolete in candidates[MAX_RETAINED_BACKUPS:]:
        try:
            obsolete.unlink()
        except OSError:
            # Retention is best-effort; never turn a successful backup into a failure.
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 145")


def _referenced_evidence_files(
    database_copy: Path, home: Path, *, allow_missing: bool = False
) -> tuple[dict[str, Path], list[str]]:
    """Collect referenced sidecars; restore safety snapshots may record missing ones."""
    from .inference_evidence import evidence_relative_path, legacy_evidence_relative_path

    output: dict[str, Path] = {}
    missing: list[str] = []
    connection = sqlite3.connect(database_copy.resolve().as_uri() + "?mode=ro", uri=True, timeout=30.0)
    try:
        # Stream only the fields needed from the exact database snapshot.
        for project_id, job_id, raw_result in connection.execute(
            "SELECT project_id, id, result_json FROM jobs WHERE result_json IS NOT NULL"
        ):
            try:
                result = json.loads(raw_result)
            except (ValueError, TypeError) as exc:
                raise BackupError(f"Invalid job result in backup snapshot: {job_id}") from exc
            if not isinstance(result, dict):
                continue
            reference = str(result.get("image_detection_evidence_ref") or "").replace("\\", "/")
            if not reference:
                continue
            job_id = str(job_id)
            allowed = {evidence_relative_path(project_id, job_id), legacy_evidence_relative_path(project_id, job_id)}
            if reference not in allowed or not _EVIDENCE_MEMBER.fullmatch(reference):
                raise BackupError(f"Job {job_id} contains an invalid source-image evidence reference.")
            source = home / reference
            try:
                reject_linked_path_components(home, source, label="Inference evidence")
            except ValueError as exc:
                raise BackupError(str(exc)) from exc
            if not source.exists() and allow_missing:
                missing.append(reference)
                continue
            if not is_regular_nonsymlink_file(source):
                raise BackupError(f"Referenced inference evidence is missing or unsafe: {reference}")
            output[reference] = source
    finally:
        connection.close()
    return output, missing


MAX_EVIDENCE_UNCOMPRESSED_BYTES = 64 * 1024 * 1024


def _validate_evidence_file(path: Path, member_name: str, *, max_uncompressed_bytes: int = MAX_EVIDENCE_UNCOMPRESSED_BYTES) -> None:
    """Ensure a restored evidence sidecar is a bounded gzip JSON list of objects (anti-gzip-bomb)."""
    chunks: list[bytes] = []
    total = 0
    try:
        with gzip.open(path, "rb") as stream:
            while True:
                piece = stream.read(65536)
                if not piece:
                    break
                total += len(piece)
                if total > max_uncompressed_bytes:
                    raise BackupError(
                        f"Inference evidence sidecar exceeds the {max_uncompressed_bytes // (1024 * 1024)} MiB "
                        f"uncompressed safety limit: {member_name}"
                    )
                chunks.append(piece)
        payload = json.loads(b"".join(chunks).decode("utf-8"))
    except BackupError:
        raise
    except (OSError, EOFError, gzip.BadGzipFile, UnicodeError, json.JSONDecodeError) as exc:
        raise BackupError(f"Inference evidence sidecar is invalid: {member_name}") from exc
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise BackupError(f"Inference evidence sidecar has an invalid structure: {member_name}")



def _check_vlm_memory_database(path: Path) -> None:
    """Validate the optional site-pattern/proposal SQLite sidecar before backup or restore."""
    if not is_regular_nonsymlink_file(path):
        raise BackupError("VLM visual-pattern memory must be a regular, non-linked SQLite file.")
    try:
        connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise BackupError(f"VLM pattern-memory SQLite integrity check failed: {integrity}")
            tables = {
                str(row[0]) for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            required = {"proposals", "visual_patterns", "visual_pattern_examples"}
            if not required.issubset(tables):
                raise BackupError("VLM pattern-memory database is missing required tables.")
            connection.execute(
                "SELECT COUNT(*),COALESCE(SUM(length(crop_jpeg)),0) "
                "FROM visual_pattern_examples"
            ).fetchone()
        finally:
            connection.close()
    except BackupError:
        raise
    except sqlite3.Error as exc:
        raise BackupError(f"VLM pattern-memory database cannot be read: {exc}") from exc


def _backup_sqlite_database(source: Path, destination: Path, *, label: str) -> None:
    """Take a transactionally consistent SQLite online-backup snapshot."""
    if is_link_or_reparse_point(source) or not is_regular_nonsymlink_file(source):
        raise BackupError(f"{label} must be a regular, non-linked SQLite file.")
    before = source.lstat()
    try:
        read_connection = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
        try:
            write_connection = sqlite3.connect(destination, timeout=10)
            try:
                read_connection.backup(write_connection, pages=256, sleep=0.05)
                write_connection.commit()
            finally:
                write_connection.close()
        finally:
            read_connection.close()
        after = source.lstat()
        if is_link_or_reparse_point(source) or not os.path.samestat(before, after):
            raise BackupError(f"{label} identity changed during backup.")
    except BackupError:
        raise
    except sqlite3.Error as exc:
        raise BackupError(f"Could not snapshot {label}: {exc}") from exc

def create_backup_file(
    store: SQLiteStore, app_home: str | Path, destination: str | Path, *, allow_missing_evidence: bool = False
) -> Path:
    """Create a checksummed ZIP using SQLite's online backup API."""
    home_input = Path(app_home).expanduser().absolute()
    if is_link_or_reparse_point(home_input) or not is_real_directory(home_input):
        raise BackupError("Application home must be a real directory, not a symbolic link or Windows reparse point.")
    home = home_input.resolve(strict=True)
    output_input = Path(destination).expanduser().absolute()
    if is_link_or_reparse_point(output_input):
        raise BackupError("Backup destination cannot be a symbolic link or Windows reparse point.")
    if is_link_or_reparse_point(output_input.parent):
        raise BackupError("Backup destination directory cannot be a symbolic link or Windows reparse point.")
    try:
        output_input.parent.relative_to(home)
    except ValueError:
        output_inside_home = False
    else:
        output_inside_home = True
    if output_inside_home:
        try:
            reject_linked_path_components(home, output_input.parent, label="Backup output directory")
        except ValueError as exc:
            raise BackupError(str(exc)) from exc
    output_input.parent.mkdir(parents=True, exist_ok=True)
    output = output_input.parent.resolve(strict=True) / output_input.name

    database_path = Path(store.path).expanduser().absolute()
    if is_link_or_reparse_point(database_path) or (database_path.exists() and not is_regular_nonsymlink_file(database_path)):
        raise BackupError("Application database must be a regular file, not a symbolic link or Windows reparse point.")
    with tempfile.TemporaryDirectory(prefix="solarpv-backup-") as temp_dir:
        work = Path(temp_dir)
        database_copy = work / DB_NAME
        database_before = database_path.lstat() if database_path.exists() else None
        store.backup_to(database_copy)
        if database_before is not None:
            try:
                database_after = database_path.lstat()
            except OSError as exc:
                raise BackupError("Application database disappeared during backup creation.") from exc
            if (is_link_or_reparse_point(database_path)
                    or not os.path.samestat(database_before, database_after)):
                raise BackupError("Application database identity changed while the backup was being created.")
        _check_database(database_copy)
        files = {DB_NAME: {"sha256": _sha256_file(database_copy), "size": database_copy.stat().st_size}}
        staged_files = {DB_NAME: database_copy}

        # Include a consistent snapshot of saved site-pattern examples so VLM
        # memory survives backup, restore and migration to another host.
        vlm_memory_source = home / VLM_DB_NAME
        vlm_memory_copy = work / VLM_DB_NAME
        if vlm_memory_source.exists():
            _backup_sqlite_database(vlm_memory_source, vlm_memory_copy, label="VLM visual-pattern memory")
            _check_vlm_memory_database(vlm_memory_copy)
            staged_files[VLM_DB_NAME] = vlm_memory_copy
            files[VLM_DB_NAME] = {
                "sha256": _sha256_file(vlm_memory_copy), "size": vlm_memory_copy.stat().st_size
            }
        vlm_rag_dir = home / "vlm_rag"
        if vlm_rag_dir.exists():
            if is_link_or_reparse_point(vlm_rag_dir) or not is_real_directory(vlm_rag_dir):
                raise BackupError("VLM RAG rules directory cannot be a symbolic link or Windows reparse point.")
            for rag_source in sorted(vlm_rag_dir.glob("*_rules.json")):
                rel_rag = f"vlm_rag/{rag_source.name}"
                if not _VLM_RAG_MEMBER.fullmatch(rel_rag):
                    continue
                if is_link_or_reparse_point(rag_source) or not is_regular_nonsymlink_file(rag_source):
                    raise BackupError(f"VLM RAG rules file cannot be a symbolic link: {rag_source.name}")
                _validate_vlm_rag_file(rag_source, rel_rag)
                staged_rag = work / rel_rag
                staged_rag.parent.mkdir(parents=True, exist_ok=True)
                copy_regular_file_verified(rag_source, staged_rag)
                staged_files[rel_rag] = staged_rag
                files[rel_rag] = {"sha256": _sha256_file(staged_rag), "size": staged_rag.stat().st_size}

        # CBF-04: Archive Switchboard modules_state.json, Copilot run_ledger.json & model class_conf_thresholds.json
        for rel_ledger in LEDGER_JSON_MEMBERS:
            src_ledger = home / rel_ledger
            if is_link_or_reparse_point(src_ledger):
                raise BackupError(f"Application state ledger cannot be a symbolic link or reparse point: {rel_ledger}")
            if src_ledger.exists():
                if not is_regular_nonsymlink_file(src_ledger):
                    raise BackupError(f"Application state ledger must be a regular file: {rel_ledger}")
                staged_ledger = work / rel_ledger
                staged_ledger.parent.mkdir(parents=True, exist_ok=True)
                copy_regular_file_verified(src_ledger, staged_ledger, max_bytes=MAX_CONFIG_BYTES)
                _validate_config_file(staged_ledger, rel_ledger)
                staged_files[rel_ledger] = staged_ledger
                files[rel_ledger] = {"sha256": _sha256_file(staged_ledger), "size": staged_ledger.stat().st_size}
        models_dir = home / "models"
        if models_dir.exists() and not is_link_or_reparse_point(models_dir) and is_real_directory(models_dir):
            for ct_src in sorted(models_dir.rglob("class_conf_thresholds.json")):
                if is_link_or_reparse_point(ct_src) or not is_regular_nonsymlink_file(ct_src):
                    continue
                rel_ct = ct_src.relative_to(home).as_posix()
                if not _CLASS_THRESH_MEMBER.fullmatch(rel_ct):
                    continue
                staged_ct = work / rel_ct
                staged_ct.parent.mkdir(parents=True, exist_ok=True)
                copy_regular_file_verified(ct_src, staged_ct, max_bytes=MAX_CONFIG_BYTES)
                _validate_config_file(staged_ct, rel_ct)
                staged_files[rel_ct] = staged_ct
                files[rel_ct] = {"sha256": _sha256_file(staged_ct), "size": staged_ct.stat().st_size}

        for name in CONFIG_NAMES:
            source = home / name
            if is_link_or_reparse_point(source):
                raise BackupError(f"Application configuration cannot be a symbolic link or reparse point: {name}")
            if source.exists():
                if not is_regular_nonsymlink_file(source):
                    raise BackupError(f"Application configuration must be a regular file: {name}")
                staged = work / name
                try:
                    copy_regular_file_verified(source, staged, max_bytes=MAX_CONFIG_BYTES)
                    _validate_config_file(staged, name)
                except OSError as exc:
                    raise BackupError(f"Could not safely copy application configuration {name}: {exc}") from exc
                staged_files[name] = staged
                files[name] = {"sha256": _sha256_file(staged), "size": staged.stat().st_size}

        evidence_files, missing_evidence = _referenced_evidence_files(
            database_copy, home, allow_missing=allow_missing_evidence
        )
        for relative, source in evidence_files.items():
            staged = work / relative
            staged.parent.mkdir(parents=True, exist_ok=True)
            try:
                copy_regular_file_verified(source, staged, max_bytes=MAX_MEMBER_BYTES)
            except OSError as exc:
                raise BackupError(f"Could not safely copy inference evidence {relative}: {exc}") from exc
            staged_files[relative] = staged
            files[relative] = {"sha256": _sha256_file(staged), "size": staged.stat().st_size}

        manifest = {
            "format": BACKUP_FORMAT,
            "backup_version": BACKUP_VERSION,
            "app_version": APP_VERSION,
            "schema_version": SCHEMA_VERSION,
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "files": files,
            "external_references_included": False,
            "inference_evidence_included": bool(evidence_files),
            "vlm_pattern_memory_included": VLM_DB_NAME in staged_files,
            "missing_inference_evidence_references": missing_evidence,
            "external_references_note": (
                "Referenced compressed inference evidence sidecars are included. Source imagery, original thermal "
                "files, dataset folders, model weights, and exported outputs remain at their registered filesystem "
                "paths and are not embedded in this archive. Back up those external files separately."
            ),
        }
        manifest_path = work / "manifest.json"
        _atomic_json(manifest_path, manifest)
        temporary_output = output.with_name(f".{output.name}.{uuid.uuid4().hex}.tmp")
        try:
            with zipfile.ZipFile(temporary_output, "w", compression=zipfile.ZIP_DEFLATED,
                                 compresslevel=6, allowZip64=True) as archive:
                archive.write(manifest_path, "manifest.json")
                for name, staged in staged_files.items():
                    archive.write(staged, name, compress_type=(zipfile.ZIP_STORED if _EVIDENCE_MEMBER.fullmatch(name) else zipfile.ZIP_DEFLATED))
            if temporary_output.stat().st_size > MAX_ARCHIVE_BYTES:
                raise BackupError("Created backup exceeds the configured archive size limit.")
            # Apply the same integrity and size rules used during restore.
            _validate_archive(temporary_output)
            atomic_replace_with_retry(temporary_output, output)
        finally:
            temporary_output.unlink(missing_ok=True)

    if output.parent == home / "backups":
        _prune_backups(output.parent)
    return output


def _validate_archive(archive_path: Path) -> dict[str, Any]:
    if is_link_or_reparse_point(archive_path) or not is_regular_nonsymlink_file(archive_path):
        raise BackupError("Backup archive must be a regular, non-linked file.")
    try:
        with open_regular_file_verified(archive_path) as archive_stream:
            if os.fstat(archive_stream.fileno()).st_size > MAX_ARCHIVE_BYTES:
                raise BackupError("Backup archive exceeds the upload size limit.")
            with zipfile.ZipFile(archive_stream, "r") as archive:
                infos = archive.infolist()
                names = [info.filename for info in infos]
                if len(names) != len(set(names)):
                    raise BackupError("Backup contains duplicate archive entries.")
                total_uncompressed = 0
                for info in infos:
                    name = info.filename
                    if name.startswith(("/", "\\")) or ".." in Path(name).parts or "\\" in name:
                        raise BackupError("Backup contains an unsafe archive path.")
                    if info.is_dir() or ((info.external_attr >> 16) & 0o170000) not in (0, 0o100000):
                        raise BackupError("Backup cannot contain directories or symbolic links.")
                    if info.flag_bits & 0x1:
                        raise BackupError("Encrypted backup entries are not supported.")
                    member_limit = 1024 * 1024 if name == "manifest.json" else (
                        MAX_CONFIG_BYTES if (name in CONFIG_NAMES or _VLM_RAG_MEMBER.fullmatch(name)) else MAX_MEMBER_BYTES
                    )
                    if info.file_size > member_limit:
                        raise BackupError(f"Backup member is too large: {name}")
                    total_uncompressed += info.file_size
                unsupported = [name for name in names if name not in ALLOWED_MEMBERS and not _EVIDENCE_MEMBER.fullmatch(name) and not _VLM_RAG_MEMBER.fullmatch(name) and not _CLASS_THRESH_MEMBER.fullmatch(name)]
                if not names or unsupported or "manifest.json" not in names or DB_NAME not in names:
                    raise BackupError("Backup contains missing or unsupported archive entries.")
                if total_uncompressed > MAX_MEMBER_BYTES:
                    raise BackupError("Backup expands beyond the allowed total size.")
                try:
                    manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError, KeyError) as exc:
                    raise BackupError("Backup manifest is missing or invalid JSON.") from exc
                if not isinstance(manifest, dict) or manifest.get("format") != BACKUP_FORMAT:
                    raise BackupError("File is not a Solar PV Thermography application backup.")
                if manifest.get("backup_version") != BACKUP_VERSION:
                    raise BackupError("Backup format version is not supported by this application.")
                manifest_schema = manifest.get("schema_version")
                if isinstance(manifest_schema, bool) or not isinstance(manifest_schema, int) or not 1 <= manifest_schema <= SCHEMA_VERSION:
                    raise BackupError(
                        f"Backup schema version {manifest_schema!r} is not supported; "
                        f"this application can migrate schemas 1 through {SCHEMA_VERSION}."
                    )
                manifest_files = manifest.get("files")
                if not isinstance(manifest_files, dict) or set(manifest_files) != set(names) - {"manifest.json"}:
                    raise BackupError("Backup manifest file inventory does not match the ZIP contents.")
                for name, metadata in manifest_files.items():
                    expected_digest = metadata.get("sha256") if isinstance(metadata, dict) else None
                    if not isinstance(expected_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_digest):
                        raise BackupError(f"Backup checksum metadata is missing or malformed for {name}.")
                    if metadata.get("size") != archive.getinfo(name).file_size:
                        raise BackupError(f"Backup size metadata does not match {name}.")
                    digest = hashlib.sha256()
                    with archive.open(name, "r") as member:
                        while chunk := member.read(1024 * 1024):
                            digest.update(chunk)
                    if digest.hexdigest() != expected_digest:
                        raise BackupError(f"Backup checksum verification failed for {name}.")
                return manifest
    except BackupError:
        raise
    except Exception as exc:
        raise BackupError(f"Backup archive could not be read: {type(exc).__name__}: {exc}") from exc


def _restore_backup_file_locked(store: SQLiteStore, app_home: str | Path, archive_path: str | Path) -> dict[str, Any]:
    """Restore a validated backup, leaving a pre-restore safety archive and rollback copy."""
    home_input = Path(app_home).expanduser().absolute()
    if is_link_or_reparse_point(home_input) or not is_real_directory(home_input):
        raise BackupError("Application home must be a real directory, not a symbolic link or Windows reparse point.")
    home = home_input.resolve(strict=True)
    archive_input = Path(archive_path).expanduser().absolute()
    if is_link_or_reparse_point(archive_input) or not is_regular_nonsymlink_file(archive_input):
        raise BackupError("Restore source must be a regular, non-linked backup file.")
    archive_file = archive_input.resolve(strict=True)
    manifest = _validate_archive(archive_file)
    evidence_members = [name for name in manifest["files"] if _EVIDENCE_MEMBER.fullmatch(name)]
    rag_members = [name for name in manifest["files"] if _VLM_RAG_MEMBER.fullmatch(name)]
    ledger_members = [name for name in manifest["files"] if name in LEDGER_JSON_MEMBERS]
    class_thresh_members = [name for name in manifest["files"] if _CLASS_THRESH_MEMBER.fullmatch(name)]
    existing_local_rag = []
    if is_real_directory(home / "vlm_rag") and not is_link_or_reparse_point(home / "vlm_rag"):
        existing_local_rag = [
            f"vlm_rag/{p.name}" for p in sorted((home / "vlm_rag").glob("*_rules.json"))
            if _VLM_RAG_MEMBER.fullmatch(f"vlm_rag/{p.name}")
        ]
    includes_vlm_memory = VLM_DB_NAME in manifest["files"]
    managed_relative_names = list(dict.fromkeys([*CONFIG_NAMES, *ledger_members, *class_thresh_members, VLM_DB_NAME, *rag_members, *existing_local_rag, *evidence_members]))
    managed_paths = [Path(store.path), *(home / name for name in managed_relative_names)]
    for managed_path in managed_paths:
        try:
            managed_path.absolute().relative_to(home)
        except ValueError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 512")
        else:
            try:
                reject_linked_path_components(home, managed_path, label=f"Managed restore file {managed_path.name}")
            except ValueError as boundary_error:
                raise BackupError(str(boundary_error)) from boundary_error
        if is_link_or_reparse_point(managed_path) or (managed_path.exists() and not is_regular_nonsymlink_file(managed_path)):
            raise BackupError(
                f"Refusing to restore while a managed application file is not a regular, non-symlink file: "
                f"{managed_path.name}"
            )
    backup_dir = home / "backups"
    if is_link_or_reparse_point(backup_dir):
        raise BackupError("Backup retention directory cannot be a symbolic link or Windows reparse point.")
    backup_dir.mkdir(parents=True, exist_ok=True)
    reject_linked_path_components(home, backup_dir, label="Backup retention directory")

    # Snapshot current state before touching any active file. This safety ZIP is
    # retained separately so a user can recover even after a successful restore.
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    safety_path = backup_dir / f"application-backup-pre-restore-{timestamp}.zip"
    create_backup_file(store, home, safety_path, allow_missing_evidence=True)

    stage_dir = home / f".restore-stage-{uuid.uuid4().hex}"
    rollback_dir = home / f".restore-rollback-{uuid.uuid4().hex}"
    stage_dir.mkdir(mode=0o700)
    try:
        rollback_dir.mkdir(mode=0o700)
    except BaseException:
        stage_dir.rmdir()
        raise
    existed_before = {path: is_regular_nonsymlink_file(path) for path in managed_paths}
    apply_started = False
    preserve_rollback = False
    try:
        with open_regular_file_verified(archive_file) as archive_stream:
            with zipfile.ZipFile(archive_stream, "r") as archive:
                for name, member_metadata in manifest["files"].items():
                    if name not in ALLOWED_MEMBERS or name == "manifest.json":
                        if not _EVIDENCE_MEMBER.fullmatch(name) and not _VLM_RAG_MEMBER.fullmatch(name) and not _CLASS_THRESH_MEMBER.fullmatch(name):
                            raise BackupError("Unsupported restore member")
                    target = reject_linked_path_components(stage_dir, stage_dir / name, label="Restore archive member")
                    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    digest = hashlib.sha256()
                    size = 0
                    with archive.open(name, "r") as source, target.open("xb") as destination:
                        while chunk := source.read(1024 * 1024):
                            size += len(chunk)
                            if size > int(member_metadata["size"]):
                                raise BackupError(f"Backup member exceeds validated size: {name}")
                            destination.write(chunk)
                            digest.update(chunk)
                    if size != int(member_metadata.get("size", -1)) or digest.hexdigest() != member_metadata.get("sha256"):
                        raise BackupError(f"Backup member changed after validation: {name}")
                    if name == DB_NAME:
                        staged_schema = _check_database(target, allow_older_schema=True)
                        if staged_schema != int(manifest.get("schema_version", -1)):
                            raise BackupError("Backup manifest schema version does not match the embedded SQLite database.")
                    elif name in CONFIG_NAMES or name in LEDGER_JSON_MEMBERS or _CLASS_THRESH_MEMBER.fullmatch(name):
                        _validate_config_file(target, name)
                    elif name == VLM_DB_NAME:
                        _check_vlm_memory_database(target)
                    elif _EVIDENCE_MEMBER.fullmatch(name):
                        _validate_evidence_file(target, name)
                    elif _VLM_RAG_MEMBER.fullmatch(name):
                        _validate_vlm_rag_file(target, name)

        staged_db = stage_dir / DB_NAME
        if not staged_db.is_file():
            raise BackupError("Backup does not contain the application database.")

        # Fence external worker processes & active jobs before checkpointing/unlinking WAL sidecars (ISS-REL-01 / HR-73-BACKUP-HEARTBEAT-FENCE).
        # Inspect real worker heartbeat paths (`cache/training_workers/...`, `cache/inference_workers/...`) plus legacy `logs/...` paths.
        candidate_heartbeats = (
            home / "cache" / "training_workers" / "training_worker_heartbeat.json",
            home / "cache" / "inference_workers" / "worker_heartbeat.json",
            home / "logs" / "training_worker_heartbeat.json",
            home / "logs" / "inference_worker_heartbeat.json",
        )
        for hb_file in candidate_heartbeats:
            if not is_link_or_reparse_point(hb_file) and is_regular_nonsymlink_file(hb_file):
                try:
                    hb_doc = json.loads(hb_file.read_text(encoding="utf-8"))
                    if isinstance(hb_doc, dict):
                        hb_state = str(hb_doc.get("state") or "").strip().lower()
                        hb_active_jid = hb_doc.get("active_job_id")
                        hb_mode = str(hb_doc.get("mode") or "").strip().lower()
                        hb_age = time.time() - hb_file.stat().st_mtime
                        if (hb_state in {"running", "busy", "starting"} or hb_active_jid) and hb_age <= 45.0:
                            raise BackupError(
                                f"Active external worker ({hb_file.name}) is running job {hb_active_jid or hb_state}; stop workers before restoring."
                            )
                        if hb_mode == "poll_queue" and hb_state == "idle" and hb_age <= 15.0:
                            raise BackupError(
                                f"External queue-polling worker ({hb_file.name}) is actively attached to SQLite; stop external worker before restoring."
                            )
                except BackupError:
                    raise
                except (OSError, ValueError):
                    logging.getLogger(__name__).debug("Ignored unreadable worker heartbeat %s during restore check", hb_file, exc_info=True)

        # WAL must be checkpointed before replacing the main database file.
        store.close_pooled_connections()
        checkpoint_connection = store.connect(pooled=False)
        try:
            busy_job = checkpoint_connection.execute(
                "SELECT id, kind, status, phase FROM jobs "
                "WHERE status IN ('running', 'cancelling') "
                "OR phase IN ('cancelling', 'worker_starting', 'paused', 'pause_requested') LIMIT 1"
            ).fetchone()
            if busy_job is not None:
                raise BackupError(f"Cannot restore backup while {busy_job['kind']} job {busy_job['id']} is {busy_job['status']} ({busy_job['phase']}).")
            checkpoint = checkpoint_connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if checkpoint is None or checkpoint[0] != 0:
                raise BackupError("Database is busy; restore aborted before changing application data.")
        finally:
            # sqlite3's connection context manager commits/rolls back, but does
            # not close the handle. Close it before replacing the database and
            # WAL files; Windows refuses to unlink an open SQLite sidecar.
            checkpoint_connection.close()

        vlm_db_path = home / VLM_DB_NAME
        if is_regular_nonsymlink_file(vlm_db_path):
            vlm_checkpoint_conn = sqlite3.connect(str(vlm_db_path), timeout=5.0)
            try:
                vlm_checkpoint = vlm_checkpoint_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                if vlm_checkpoint is not None and vlm_checkpoint[0] != 0:
                    raise BackupError("VLM pattern memory database is busy; restore aborted.")
            finally:
                vlm_checkpoint_conn.close()

        # Keep byte-for-byte rollback copies for each managed file.
        for path in managed_paths:
            if is_regular_nonsymlink_file(path):
                try:
                    try:
                        relative = path.relative_to(home)
                    except ValueError:
                        relative = Path(path.name)
                    rollback_copy = rollback_dir / relative
                    rollback_copy.parent.mkdir(parents=True, exist_ok=True)
                    copy_regular_file_verified(path, rollback_copy)
                except OSError as copy_error:
                    raise BackupError(f"Could not safely create rollback copy for {path.name}: {copy_error}") from copy_error

        for suffix in ("-wal", "-shm"):
            Path(str(store.path) + suffix).unlink(missing_ok=True)
            Path(str(home / VLM_DB_NAME) + suffix).unlink(missing_ok=True)

        atomic_replace_with_retry(staged_db, store.path)
        apply_started = True
        for name in CONFIG_NAMES:
            target = home / name
            staged = stage_dir / name
            if staged.is_file():
                atomic_replace_with_retry(staged, target)
            else:
                target.unlink(missing_ok=True)
        if includes_vlm_memory:
            target = home / VLM_DB_NAME
            staged = stage_dir / VLM_DB_NAME
            reject_linked_path_components(home, target, label="Restored VLM pattern memory")
            _check_vlm_memory_database(staged)
            for suffix in ("-wal", "-shm"):
                Path(str(target) + suffix).unlink(missing_ok=True)
            atomic_replace_with_retry(staged, target)
        else:
            # Pre-VLM backups must not leave stale local VLM memory or WAL sidecars behind.
            vlm_target = home / VLM_DB_NAME
            for suffix in ("", "-wal", "-shm"):
                Path(str(vlm_target) + suffix).unlink(missing_ok=True)
        for stale_rag_rel in set(existing_local_rag) - set(rag_members):
            (home / stale_rag_rel).unlink(missing_ok=True)
        for name in rag_members:
            target = home / name
            staged = stage_dir / name
            target.parent.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(home, target, label="Restored VLM RAG rules")
            atomic_replace_with_retry(staged, target)
        for name in evidence_members:
            target = home / name
            staged = stage_dir / name
            target.parent.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(home, target, label="Restored inference evidence")
            atomic_replace_with_retry(staged, target)
        for name in (*ledger_members, *class_thresh_members):
            target = home / name
            staged = stage_dir / name
            target.parent.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(home, target, label="Restored state ledger")
            atomic_replace_with_retry(staged, target)

        # Clear any ephemeral Co-Pilot and VLM pending-action tokens from pre-restore sessions
        # so stale tokens cannot execute against restored database state.
        _ALLOWED_RESTORE_LEDGER_TABLES: frozenset[str] = frozenset({"pending_actions", "vlm_pending_actions"})
        for ledger_file, tbl_name in (
            (home / "ai_pending_actions.sqlite3", "pending_actions"),
            (home / VLM_DB_NAME, "vlm_pending_actions"),
        ):
            if tbl_name not in _ALLOWED_RESTORE_LEDGER_TABLES:
                raise BackupError(f"Disallowed restore ledger table: {tbl_name!r}")
            if is_regular_nonsymlink_file(ledger_file):
                try:
                    p_conn = sqlite3.connect(str(ledger_file), timeout=5.0)
                    try:
                        has_tbl = p_conn.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl_name,)
                        ).fetchone()
                        if has_tbl:
                            p_conn.execute(f"DELETE FROM {tbl_name}")
                            p_conn.commit()
                    finally:
                        p_conn.close()
                except sqlite3.Error:
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 702")

        # Re-open through the production store to validate schema/migrations.
        restored_store = SQLiteStore(store.path)
        restored_store.close_pooled_connections()
        _check_database(restored_store.path)
        _prune_backups(backup_dir)
        return {
            "restored": True,
            "schema_version": SCHEMA_VERSION,
            "backup_created_utc": manifest.get("created_utc"),
            "safety_backup": str(safety_path),
            "external_references_included": False,
            "vlm_pattern_memory_restored": includes_vlm_memory,
        }
    except Exception as exc:
        if not apply_started:
            raise BackupError(f"Backup restore aborted before replacing application data: {exc}") from exc
        preserve_rollback = True
        # Close any transient SQLite sidecars before restoring the previous main DB.
        # A WAL belonging to the failed incoming DB must never be replayed over the rollback copy.
        for suffix in ("-wal", "-shm"):
            Path(str(store.path) + suffix).unlink(missing_ok=True)
            Path(str(home / VLM_DB_NAME) + suffix).unlink(missing_ok=True)
        # Roll back each managed file if any apply/validation step failed.
        for path in managed_paths:
            try:
                relative = path.relative_to(home)
            except ValueError:
                relative = Path(path.name)
            backup_copy = rollback_dir / relative
            if is_regular_nonsymlink_file(backup_copy):
                path.parent.mkdir(parents=True, exist_ok=True)
                atomic_replace_with_retry(backup_copy, path)
            elif not existed_before.get(path, False):
                path.unlink(missing_ok=True)
        preserve_rollback = False
        if isinstance(exc, BackupError):
            raise
        raise BackupError(f"Backup restore failed and the previous app state was restored: {exc}") from exc
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)
        if not preserve_rollback:
            shutil.rmtree(rollback_dir, ignore_errors=True)


def restore_backup_file(store: SQLiteStore, app_home: str | Path, archive_path: str | Path) -> dict[str, Any]:
    """Serialize the complete restore transaction with all in-process DB writes."""
    with store.maintenance_lock:
        return _restore_backup_file_locked(store, app_home, archive_path)
