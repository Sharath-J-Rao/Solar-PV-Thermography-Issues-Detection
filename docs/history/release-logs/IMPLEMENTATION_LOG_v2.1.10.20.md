# Implementation log — v2.1.10.20

## Scope

This increment addresses a source-level filesystem privacy/security boundary found while reviewing the existing backup and support-bundle workflows, and adds continuous static/dependency security scanning. It retains the v2.1.10.19 application behavior and defers the planned AI Review Assistant/Gemini work until the final implementation stage.

## Implemented

### 1. Backup and restore symlink boundary

- Added `filesystem.is_regular_nonsymlink_file()` as a shared lstat-based regular-file check that does not follow symbolic links.
- SQLite backup validation now rejects a database path that is a symbolic link or is not a regular file.
- Backup creation refuses linked/non-regular application settings files instead of silently following their targets.
- Restore checks every managed database/settings target before creating the safety backup or replacing files. A linked or non-regular target aborts safely.
- Rollback snapshots and rollback restoration use the same non-symlink regular-file rule.
- Backup retention now inventories only regular non-symlink ZIP files.

### 2. Support-bundle privacy boundary

- Application logging refuses a linked `logs/` directory and refuses to open a linked per-process log file.
- Support-bundle collection skips a linked log directory and records a warning in `diagnostics.json` rather than traversing it.
- Only regular non-symlink log files are considered for collection.
- Log-tail reading opens the file without following links where the platform supports `O_NOFOLLOW`, then compares the pre-open and opened file identities before reading. This closes the check/open replacement window on supported platforms and safely rejects changed/non-regular targets elsewhere.
- The support-bundle output path is checked for symlink traversal and resolved beneath the application home before writing.
- A linked database path is identified as unsafe in diagnostics rather than opened.

### 3. Automated security scanning

- Added `.github/workflows/security.yml`:
  - CodeQL Python and GitHub Actions analysis using the current v4 action.
  - High-severity/high-confidence Bandit scan over application source.
  - `pip-audit --local --strict` across the separate supported inference/imaging, training and localization dependency profiles.
  - Weekly scheduled runs and manual dispatch in addition to main/release pushes.
- Added `.github/codeql/codeql-config.yml` using the `security-extended` query suite and excluding tests/docs from source analysis.
- Added `.github/dependabot.yml` for weekly Python package and GitHub Actions update PRs.

### 4. Version/release metadata

- Updated package, UI, generated dataset header, pyproject metadata and four Windows launcher/installer banners to `2.1.10.20`.
- Updated README to identify `.20` as the current release.

## Files changed

- `thermoai/filesystem.py`
- `thermoai/backup.py`
- `thermoai/diagnostics.py`
- `thermoai/__init__.py`
- `thermoai/ui.py`
- `thermoai/dataset_builder.py`
- `pyproject.toml`
- `Launch_SolarPV_Thermography_AI.bat`
- `Launch_Solar_PV_Thermography_Detection_App.bat`
- `Install_Training_Components.bat`
- `Install_Advanced_Localization_Components.bat`
- `.github/workflows/security.yml`
- `.github/codeql/codeql-config.yml`
- `.github/dependabot.yml`
- `README.md`
- `IMPLEMENTATION_LOG_v2.1.10.20.md`
- `AUDIT_v2.1.10.20.md`
- `VALIDATION_v2.1.10.20.md`
- `RELEASE_NOTES_v2.1.10.20.md`
- `STATUS.md`
- `BUILDER_PACK_V2.1_IMPLEMENTATION_REGISTER.md`

## Deferred to the final implementation stage

- AI Review Assistant/chat integration, including Gemini connectivity and AI-proposed detection reclassification.
- No Gemini credentials, API calls, AI endpoints or chat UI were added in `.20`.

## Test policy

- No test files were modified, added or removed.
- No pytest/unittest suite was executed.
- Static Python compilation, structured-file parsing, release-metadata consistency and ZIP integrity checks are recorded in `VALIDATION_v2.1.10.20.md`.
- The CI scans have been added but cannot be represented as passed until GitHub Actions executes them.
