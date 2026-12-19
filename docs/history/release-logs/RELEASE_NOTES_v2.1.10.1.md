# Solar PV Thermography Detection App v2.1.10.1

## Selectable model variants

The training UI again exposes all five supported YOLO26-OBB scales: N, S, M, L and X. YOLO26-M-OBB is the default, not a restriction. The chosen scale is inserted into the pinned Ultralytics model YAML. When a checkpoint is supplied, its recorded scale must match the selected run scale; the app reports a mismatch instead of silently changing the architecture.

## Selectable optimizers

The previous optimizer choices are restored: Auto, SGD, Adam, AdamW, NAdam, RAdam and RMSProp. The custom folder-supervision trainer passes the selected optimizer through to Ultralytics and no longer forces AdamW. Inactive classifier rows and matching optimizer state remain protected after each optimizer step. The app records both the requested optimizer and the resolved optimizer in `run_metadata.json`.

Ultralytics 8.4.231 resolves `optimizer=auto` to AdamW or MuSGD depending on the estimated iteration count, and selects its own initial learning rate. Its source also documents that resume uses the optimizer state stored in the checkpoint; changing the optimizer selector does not replace a resumed optimizer. See the pinned implementation: https://github.com/ultralytics/ultralytics/blob/v8.4.231/ultralytics/engine/trainer.py

## Per-run virtual split strategy

The training dataset preparation screen exposes two choices:

- **Image-level (within folders):** preserves the existing behavior, splitting images separately within each source dataset folder. This can be useful when only one source folder is available, but spatially adjacent orthomosaic tiles may appear in both train and validation.
- **Source-folder holdout:** assigns entire dataset folders to either train or validation. Images from a source folder never cross the split. The split algorithm preserves at least one training source for every class active in a folder, including classes added by `known_absent_classes`. If the class-coverage constraint leaves no safe validation folder, preparation fails with an explanation rather than silently falling back to image-level splitting.

The same strategy is applied to registered negative samples, grouping crops from the same original source folder so they cannot leak across train and validation. If negative-category coverage cannot support a safe negative holdout, those samples remain in training and the app emits a warning.

The split selector is per preparation/run. The Train action checks that the selected strategy has not changed since preparation; when it has, the user must prepare the dataset again. The chosen strategy and actual folder/image fractions are saved in the dataset manifest and training run metadata.

## Compatibility and scope

- Folder-level partial-class supervision remains automatic and applies to each folder's image records in both split modes.
- Augmentation compatibility groups remain based on identical active-class masks.
- Option 2 image-primary inference and orthomosaic gap-fill behavior are carried forward unchanged.
- The Negative Samples crop editor and additional OpenCV/LightGlue/PyCOLMAP localization integration are not part of this release.

## Verification boundary

Static Python compilation, embedded JavaScript syntax validation and focused synthetic split checks are performed for this package. The full test suite is not run and test files are not modified. This package has not been run through a Windows GUI session, a real RTX/CUDA training job or a site-level validation benchmark in this environment.
