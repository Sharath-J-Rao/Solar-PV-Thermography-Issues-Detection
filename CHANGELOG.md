## V2.9.4 — Production audit & architecture hardening

- Aligned release version metadata to `2.9.4` across package, preflight, and Windows launcher scripts.
- Wired custom YOLO26-OBB training options (`se_attention`, `nwd_loss` with rotated 2D Gaussian Wasserstein distance, and epoch-warmed `incomplete_label_ignore`) into `FolderMaskOBBTrainer.get_model()` and checkpoint YAML reload.
- Fixed detached `--poll-queue` training worker hydration, heartbeat leasing (`heartbeat_worker_claim`), cooperative `cancel_file`/`pause_file` propagation, and lexical path safety.
- Fixed hosted-mode authentication & RBAC gaps: `PyJWT` dependency packaging, reviewer `/exclude` & `/undo` permissions, authenticated SSE job event streaming, VLM crop protected image loading, and `POST /api/v1/system/email/test` keyword argument call.
- Hardened SQLite backup/restore WAL handling, atomic schema migrations, bounded rate limiting, CUDA `torchvision` wheel pairing, and cloud object storage client/URI handling.

## V2.9.3 — Python 3.10 startup compatibility

Restored Python 3.10 startup and expanded optional component CI. Windows and GPU acceptance pending.

# Changelog

## 2.1.10.69.4

- Retains the existing Solar PV thermography inference and Detect & Review workflows.
- Includes the persisted inference project/run identity correction, Windows launcher and runtime regressions, raster display-profile cache invalidation, and bounded training worker selection documented in the release implementation record.
- Includes hosted chunked GeoTIFF upload sessions with resumable chunks, local-filesystem locking, storage admission checks and bounded concurrent streams.
- Keeps the 41-class thermal model contract and the existing YOLO26-OBB / ONNX inference paths.
- Does not claim production-ready RGB or multi-band reflectance inference, site-level precision/recall, clean Windows installation acceptance or target-hardware performance certification.

Subsequent production-audit corrections are recorded in later entries below as they are committed.
