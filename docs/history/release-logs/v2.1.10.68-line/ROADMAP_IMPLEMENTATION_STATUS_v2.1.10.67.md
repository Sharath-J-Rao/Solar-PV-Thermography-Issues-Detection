# SolarPV implementation roadmap — v2.1.10.67

Audit date: 13 December 2026. Source baseline: user-provided v2.1.10.65. This increment is limited to the dataset preparation requirements below; it does not close the four larger implementation workstreams.

| Area | v2.1.10.67 status | Remaining work |
|---|---|---|
| Poly / Thin-film source-folder holdout | Implemented in source; per-technology holdout fraction and per-technology class coverage | Verify achieved split proportions on the user's real source folder tree and labelled dataset. |
| Make Dataset grayscale mirror | Implemented for single and batch workflows | Run on full customer datasets and check disk-space headroom on the target Windows machine. |
| `_gray` names and reference rewriting | Implemented for images, labels, common world/projection/PAM sidecars, YAML, image lists and export manifest | Acceptance on unusual customer-specific metadata/list formats. |
| Already-grayscale handling | Implemented as byte-for-byte copy; non-gray colour/palette images are converted to luminance | Validate image visual parity on representative thermal imagery. |
| Grayscale/palette training inputs | Source mode counts and OpenCV three-channel decode regression implemented | Full pinned Ultralytics GPU training validation on target Windows/CUDA environment. |
| Training batch and thermal-safe image augmentations | Base setting and presets use batch 8; HSV hue/saturation are 0 and value is 0.2 | User may adjust batch or colour augmentation only after target-GPU/validation testing. |
| 26. MCP Co-Pilot | Partial in v2.1.10.65 baseline; retained | Full orchestration, identity/RBAC, external MCP host acceptance. |
| 27. AI-controlled training | Partial in v2.1.10.65 baseline; retained | Experiment scheduling, comprehensive comparison, model selection and validation-gated deployment workflow. |
| 1. API modularization | Partial in v2.1.10.65 baseline; retained | Complete extraction and explicit dependency injection. |
| 2. Independent worker architecture | Partial in v2.1.10.65 baseline; retained | API-free independent process composition and target lifecycle acceptance. |
| RTX 4090 / Windows / real-site acceptance | Not certified | Must be executed on the actual target PC with production data. |

## Validation policy

Only finished focused test selections, Python compilation, browser JavaScript syntax, and package integrity are claimed. The complete test suite did not finish within the execution limit. No target-GPU speed, production accuracy or Windows certification is inferred.


## v2.1.10.67 patch note

Make Dataset class-aware tile clipping now retains/labels internal tile fragments for Tracker Malfunction, String Hot, String Short Circuit and Table Disorientation. PNG output remains unchanged. Outer source-raster truncation and unsafe partial fragments from other issue classes remain protected by omission.
