"""Shared, deterministic filesystem identity and hashing helpers."""
from __future__ import annotations
import logging

import hashlib
import os
import stat
from pathlib import Path


def canonical_image_key(path: str | Path) -> str:
    """RAD-02: Canonical slash/case/symlink-resolved image key shared across supervision manifests and dataloaders."""
    return os.path.normcase(os.path.realpath(os.path.expanduser(str(path)))).replace("\\", "/").casefold()


def normalized_path_key(path: str | Path) -> str:
    """Return a stable case-insensitive absolute path key for manifest matching."""
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(path)))).replace("\\", "/").casefold()


# Windows name-surrogate reparse tags that redirect path resolution. Ordinary
# cloud placeholder tags (including OneDrive Known Folder Move) are not links.
_LINK_REPARSE_TAGS = frozenset({
    0xA0000003,  # IO_REPARSE_TAG_MOUNT_POINT (junction / mounted folder)
    0xA000000C,  # IO_REPARSE_TAG_SYMLINK
    0xA000001D,  # IO_REPARSE_TAG_LX_SYMLINK (WSL symbolic link)
})


def is_link_or_reparse_stat(info: os.stat_result) -> bool:
    """Return whether a stat result is a symlink or a path-redirection reparse tag."""
    if stat.S_ISLNK(info.st_mode):
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    if not (getattr(info, "st_file_attributes", 0) & reparse_flag):
        return False
    # Python 3.10+ exposes st_reparse_tag on Windows. Do not reject all reparse
    # points: cloud hydration/placeholder tags are ordinary OneDrive storage.
    # All name-surrogate tags redirect name resolution, including future tags.
    # Non-surrogate cloud placeholders remain supported.
    tag = int(getattr(info, "st_reparse_tag", 0) or 0)
    return tag in _LINK_REPARSE_TAGS or bool(tag & 0x20000000)


def is_link_or_reparse_point(path: str | Path) -> bool:
    """Detect symlinks and junction-like path redirections without rejecting OneDrive."""
    try:
        info = Path(path).lstat()
    except FileNotFoundError:
        return False
    except (OSError, RuntimeError):
        # Fail closed when the path cannot be inspected (for example, access denied).
        return True
    return is_link_or_reparse_stat(info)


def is_real_directory(path: str | Path) -> bool:
    """Return True only for an actual directory, not a symlink or junction."""
    try:
        info = Path(path).lstat()
        return stat.S_ISDIR(info.st_mode) and not is_link_or_reparse_stat(info)
    except (OSError, RuntimeError):
        return False


def reject_linked_path_components(root: str | Path, candidate: str | Path, *,
                                  label: str = "Path") -> Path:
    """Reject existing symlink/reparse components between a real root and candidate.

    The candidate must be lexically inside ``root``. Missing final components are
    permitted so callers can create them after validating their existing parents.
    """
    root_path = Path(os.path.abspath(os.path.expanduser(str(root))))
    candidate_path = Path(os.path.abspath(
        os.path.expanduser(str(candidate)) if Path(candidate).is_absolute()
        else str(root_path / Path(candidate))
    ))
    try:
        relative = candidate_path.relative_to(root_path)
    except ValueError as exc:
        raise PathBoundaryError(f"{label} is outside the selected application directory.") from exc
    # Reject linked ancestors as well as the selected root itself.
    for ancestor in reversed(root_path.parents):
        if is_link_or_reparse_point(ancestor):
            raise PathBoundaryError(f"{label} root contains a linked ancestor.")
    if not is_real_directory(root_path):
        raise PathBoundaryError(f"{label} root must be a real directory, not a link or reparse point.")
    current = root_path
    for part in relative.parts:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/filesystem.py:94", exc_info=True)
            continue
        except OSError as exc:
            raise PathBoundaryError(f"{label} cannot be inspected safely: {exc}") from exc
        if is_link_or_reparse_stat(info):
            raise PathBoundaryError(f"{label} contains a symbolic link or Windows reparse point: {current.name}")
        if current != candidate_path and not stat.S_ISDIR(info.st_mode):
            raise PathBoundaryError(f"{label} has a non-directory parent component: {current.name}")
    return candidate_path


def open_regular_file_verified(path: str | Path):
    """Open a regular file without following links and verify opened file identity."""
    file_path = Path(path)
    before = file_path.lstat()
    if is_link_or_reparse_stat(before) or not stat.S_ISREG(before.st_mode):
        raise OSError(f"Not a regular, non-linked file: {file_path}")
    # O_NONBLOCK is harmless for regular files on POSIX. If a local attacker
    # replaces the checked regular file with a FIFO before open(), it prevents
    # an indefinite read-only FIFO open; fstat below still rejects the replacement.
    flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    descriptor = os.open(str(file_path), flags)
    try:
        opened = os.fstat(descriptor)
        opened_reparse = is_link_or_reparse_stat(opened)
        if (not stat.S_ISREG(opened.st_mode) or opened_reparse
                or not os.path.samestat(before, opened)):
            raise OSError(f"File identity changed while opening: {file_path}")
        return os.fdopen(descriptor, "rb")
    except Exception:
        os.close(descriptor)
        raise


def copy_regular_file_verified(source: str | Path, destination: str | Path, *,
                               max_bytes: int | None = None) -> int:
    """Copy from a verified file descriptor into a new destination file."""
    target = Path(destination)
    if is_link_or_reparse_point(target):
        raise OSError(f"Refusing to overwrite a linked destination: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    copied = 0
    with open_regular_file_verified(source) as reader:
        # Exclusive creation must succeed before we own any destination file.
        writer = target.open("xb")
        identity = None
        try:
            with writer:
                identity = os.fstat(writer.fileno())
                while chunk := reader.read(1024 * 1024):
                    copied += len(chunk)
                    if max_bytes is not None and copied > max_bytes:
                        raise OSError(f"File exceeds the allowed size of {max_bytes} bytes: {source}")
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())
        except BaseException:
            # Never remove a pre-existing or subsequently replaced destination.
            try:
                current = target.lstat()
                if identity is not None and os.path.samestat(identity, current):
                    target.unlink()
            except OSError:
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 151")
            raise
    return copied


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    """Hash a file incrementally so large thermal images never need loading into RAM."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer")
    digest = hashlib.sha256()
    with open_regular_file_verified(Path(path).expanduser()) as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


class PathBoundaryError(ValueError):
    """Raised when a resolved path escapes an explicitly selected root."""


def resolve_within_root(
    root: str | Path,
    candidate: str | Path,
    *,
    label: str = "Path",
    must_exist: bool = False,
) -> Path:
    """Resolve a path and enforce containment after symlink resolution.

    Relative candidates are rooted under ``root``; absolute candidates are
    accepted only when their resolved target remains inside that root.
    ``strict=False`` still resolves existing symlink prefixes, preventing a
    not-yet-created child under an escaping symlink from bypassing the check.
    """
    try:
        resolved_root = Path(root).expanduser().resolve(strict=True)
        if not resolved_root.is_dir():
            raise PathBoundaryError("Selected root is not a directory")
        candidate_path = Path(candidate).expanduser()
        target = (candidate_path if candidate_path.is_absolute() else resolved_root / candidate_path).resolve(
            strict=must_exist
        )
        target.relative_to(resolved_root)
        return target
    except PathBoundaryError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise PathBoundaryError(f"{label} cannot be resolved safely within the selected root: {exc}") from exc


def is_regular_nonsymlink_file(path: str | Path) -> bool:
    """Return True only for an existing regular file, without following symlinks."""
    try:
        info = Path(path).lstat()
        return stat.S_ISREG(info.st_mode) and not is_link_or_reparse_stat(info)
    except (OSError, RuntimeError):
        return False


def validate_private_directory(path: str | Path) -> Path:
    """Require service-owned, non-shared writable storage on POSIX."""
    directory = Path(path)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or is_link_or_reparse_stat(info):
        raise PathBoundaryError("Private storage must be a real directory.")
    if hasattr(os, "geteuid"):
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise PathBoundaryError("Private storage must be service-owned and not group/world writable.")
    if not os.access(directory, os.R_OK | os.W_OK | os.X_OK):
        raise PathBoundaryError("Private storage is not accessible to the service.")
    return directory


def resolve_jailed_worker_database_paths(
    app_home_input: Path,
    database_input: Path,
    *,
    create_app_home: bool = True,
    owner_label: str = "application",
) -> tuple[Path, Path]:
    """Validate and resolve a real non-symlinked app_home directory and contained SQLite database path."""
    title_lbl = owner_label.capitalize()
    if is_link_or_reparse_point(app_home_input):
        raise RuntimeError("The application data directory cannot be a symbolic link or Windows reparse point.")
    if create_app_home:
        app_home_input.mkdir(parents=True, exist_ok=True)
    elif not app_home_input.exists():
        raise RuntimeError("The application data directory no longer exists.")
    if not is_real_directory(app_home_input):
        raise RuntimeError("The application data path must be a real directory.")
    app_home = app_home_input.resolve(strict=True)
    try:
        relative_database = database_input.relative_to(app_home_input)
    except ValueError as exc:
        raise RuntimeError(f"The {owner_label} database must remain inside the selected application data directory.") from exc
    if is_link_or_reparse_point(database_input):
        raise RuntimeError(f"The {owner_label} database cannot be a symbolic link or Windows reparse point.")
    if database_input.exists() and not is_regular_nonsymlink_file(database_input):
        raise RuntimeError(f"The {owner_label} database must be a regular file.")
    resolved_db_in = app_home / relative_database
    try:
        reject_linked_path_components(app_home, resolved_db_in.parent, label=f"{title_lbl} database directory")
        resolved_db_in.parent.mkdir(parents=True, exist_ok=True)
        reject_linked_path_components(app_home, resolved_db_in, label=f"{title_lbl} database")
        if is_link_or_reparse_point(resolved_db_in):
            raise RuntimeError(f"The {owner_label} database cannot be a symbolic link or Windows reparse point.")
        if resolved_db_in.exists() and not is_regular_nonsymlink_file(resolved_db_in):
            raise RuntimeError(f"The {owner_label} database must be a regular file.")
    except PathBoundaryError as exc:
        raise RuntimeError(str(exc)) from exc
    return app_home, resolved_db_in.resolve(strict=False)
