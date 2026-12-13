# SolarPV status — v2.1.10.68

This release retains the `.67` dataset-preparation changes: independently stratified whole-folder holdout for Poly and Thin-film, Make Dataset grayscale mirrors with `_gray` image/label/sidecar naming, YAML/list/manifest path rewriting, byte-copy for already-grayscale images, palette-to-luminance conversion, skip/repair behavior, three-channel training loader compatibility and default batch size 8.

The `.68` increment adds source parent-defect identity metadata across tile labels and class-aware inference reconstruction for String Hot, String Short Circuit, Tracker Malfunction and Table Disorientation. It preserves PNG crops. A grouped inference result retains a logical defect ID, fragment count and contributing tile IDs. The four tile-spanning classes also remain eligible for clipping at internal dataset-tile seams.

Validation: 68 targeted regressions passed; Python compileall and active version-marker checks passed. The full test-suite attempt exceeded the execution limit, so no full-suite pass is claimed. Real RTX 4090 throughput/accuracy, target Windows/CUDA acceptance and labelled site-level evaluation remain open. The four larger MCP Co-Pilot, AI-controlled training, API modularization and independent-worker workstreams remain separate and incomplete.
