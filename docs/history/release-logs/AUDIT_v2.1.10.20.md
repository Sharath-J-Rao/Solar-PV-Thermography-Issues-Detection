# Engineering audit — v2.1.10.20

## Result

The `.20` source increment hardens managed backup/configuration and support-bundle filesystem boundaries and adds automated dependency/code security scanning. It does not claim Windows/runtime certification or that the new GitHub workflows have already passed.

## Finding resolved

| Area | Finding | Resolution |
|---|---|---|
| Backup input | Managed configuration or database paths could be symbolic links; `is_file()` follows links. | Lstat-based regular-file checks now reject linked/non-regular managed files before backup/restore operations. |
| Restore rollback | Rollback copies also used `is_file()` and could read linked targets. | Rollback snapshots and restore use the same non-symlink regular-file guard. |
| Support-bundle collection | Linked log files/directories could cause collection of data outside the application's managed log folder. | Linked directories/files are skipped; reads verify opened file identity; output is resolved within application home. |
| Database diagnostics | A linked DB path could be opened during support diagnostics. | Linked/non-regular DB references are not opened and are marked unsafe/unavailable. |
| Security monitoring | No dedicated SAST or package vulnerability workflow was present. | Added CodeQL, Bandit, pip-audit and Dependabot configuration. |

## Compatibility retained

- Backup archive format/version and managed member inventory are unchanged.
- Restore still takes a safety backup, stages inputs, checkpoints WAL, validates SQLite and rolls back on failure.
- The 41-class taxonomy, YOLO26-OBB N/S/M/L/X, optimizer options, training supervision, all inference modes, Option 2 raw-image-primary behavior, geospatial outputs and `.19` feature set remain unchanged.
- AI Review Assistant/Gemini remains deferred to the final stage.

## Remaining acceptance work

1. Run the new CodeQL/Bandit/pip-audit workflows and review their actual results.
2. Exercise backup/restore on copies of representative older and current Windows databases; verify no DB rows, review events or lineage are lost.
3. Test log symlink/reparse-point behavior on supported Windows versions in addition to Linux CI.
4. Complete Windows clean-machine startup/install and child-process lifecycle acceptance.
5. Verify `.pt`/ONNX parity and CPU/CUDA provider behavior on target hardware.
6. Validate Make Dataset and Reviewed Missed Issues → training end to end using representative site data.
7. Validate DJI/FLIR/Sentera metadata/radiometry, LightGlue/PyCOLMAP localization, independent control points and real-site detection accuracy.
8. Complete throughput/memory benchmarks and field precision/recall assessment.

## Test policy

No tests were executed or changed. Static validation is not runtime/field acceptance.
