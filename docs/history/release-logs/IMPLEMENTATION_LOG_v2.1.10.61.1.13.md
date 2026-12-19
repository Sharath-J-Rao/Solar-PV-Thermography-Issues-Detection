# Implementation log — v2.1.10.61.1.13

## Item 1 — Rectangular `imgsz` support in RAM-aware prefetch

**Finding:** The dependency-light prefetch calculator accepted two-dimensional image sizes, but `FolderMaskOBBTrainer.get_dataloader` coerced `self.args.imgsz` with `int()`. This would fail for Ultralytics configurations that represent image size as `[height, width]`.

**Changes:** Extracted prefetch mutation into `configure_dataloader_prefetch`, passed through the trainer's configured `imgsz` without scalar coercion and retained the iterator-lazy update behavior. Added regressions for rectangular sizes and zero-worker loaders.

## Retained findings

- Cache invalidation uses `st_ctime_ns`, device and inode in addition to path/mtime/size.
- Palette-index invalidity and incomplete palette tables fail closed.
- RAM-aware prefetch uses native/cgroup probes.
