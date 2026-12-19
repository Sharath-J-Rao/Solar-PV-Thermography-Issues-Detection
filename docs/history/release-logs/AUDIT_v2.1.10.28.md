# Engineering audit — v2.1.10.28

## Source-level findings addressed

| Area | Source change | Status |
|---|---|---|
| Inference startup | Added missing `Path` import in inference worker | Addressed |
| Worker ownership | Stop a spawned worker if process identity cannot be attached to its job | Addressed |
| Worker recovery | Persist unexpected exit/supervision/cancellation outcomes | Addressed in source |
| ONNX selection | Auto CUDA → DirectML → CPU; explicit accelerator requests fall back only to CPU | Implemented in source |
| ONNX transparency | Persist requested/selected/active providers and fallback reason | Implemented in source |
| Windows launcher | Remove byte-identical alternate launcher; retain canonical launcher | Addressed |
| First-run folder | Allow missing selected folder before creation and re-check after creation | Addressed in source |
| Managed folders | Launcher and preflight reject symlinks/junctions/reparse points | Implemented in source |
| Backup/restore | Verify regular-file identity, reject linked managed files, hash archive members on extraction | Hardened in source |
| Support bundle | Exclude linked/reparse log paths and verify opened file identity; constrain output | Hardened in source |

## Limitations / remaining acceptance

1. This is a source-code audit, not a runtime acceptance report.
2. No clean-machine Windows install/recovery exercise was performed.
3. No actual CUDA or DirectML hardware session was created and no cross-provider parity comparison was executed.
4. Windows reparse-point handling must still be accepted on a real supported Windows environment.
5. Full production security acceptance and remote CodeQL/Bandit/pip-audit workflow results were not generated in this session.
6. Photogrammetry calibration/registration for PIX4Dmapper, PIX4Dmatic and Metashape is expressly deferred to a later increment.

## User scope constraints preserved

- No access to or modification of Testing Data.
- No test files modified and no test suite executed.
- Items #10, #13, #16, #19 and #21 excluded/not required.
- AI Assistant, AI operations and MCP remain last.
