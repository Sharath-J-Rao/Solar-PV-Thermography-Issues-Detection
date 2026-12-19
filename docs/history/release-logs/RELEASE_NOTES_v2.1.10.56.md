# SolarPV v2.1.10.56 — Co-Pilot settings inspection fix & audit hardening

## Included
- **Co-Pilot settings inspection & modification fix (`get_setting` / `list_settings` / `change_setting`):**
  - Added `list_settings(section=...)` and made `key` optional in `get_setting(section, key)` so asking *"check training settings"* or *"provide training settings?"* returns the entire `TRAINING` section cleanly instead of failing with `Unknown settings section or key.`
  - Added section and key alias normalization (`training` → `TRAINING`, `epochs` / `lr0` / `learning_rate` → `Epochs` / `LR0`, `TRAINING.Epochs` → `Epochs`) with clear valid-key hints if an unknown key is requested, while redacting and blocking `secret`-typed fields (`AI_COPILOT.ApiKey`).
  - Formatted settings tool output cleanly in the chat transcript and automatically refreshed client settings state after an approved `change_setting`.
- **Audit fixes (F-1 through F-7):**
  - **F-1:** Restored Windows `CRLF` (`\r\n`) line endings on all `.bat` launchers and original `CRLF` source files.
  - **F-2:** Fixed `build_effective_copilot_ui_context()` to call `ui_state.get()` and merge per-key (`saved_defaults | live`) so omitted browser fields always fall back to saved `ui_state` and `DETECTION` settings.
  - **F-3:** Persisted `p.inferMode` in `ui_state` and tightened single-vs-multiple module-dimension row validation.
  - **F-4:** Scoped UI-override checks to the latest user message only and enforced numeric token boundaries (`_user_named_number`) so prior chat turns or partial substrings cannot override current UI selections.
  - **F-5:** Forced immediate attachment sweep (`force=True`) when a pending action with attachments is declined.
  - **F-6:** Added `SQLiteStore.list_copilot_detection_input_references()` (`LIKE '%ai_detection_inputs%'`) and directory-existence fast-path in `cleanup_managed_artifacts()` to avoid full `assets`/`runs` table deserialization at startup.
  - **F-7:** Bound `staged_root` for rollback cleanup only after symlink/reparse checks and `mkdir(exist_ok=False)` succeed.
