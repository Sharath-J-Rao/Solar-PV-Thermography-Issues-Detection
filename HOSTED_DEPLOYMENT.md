## [2.13.0.8] - cp0268 - Audit, final-map accuracy and operator guidance (2026-12-29)

- Fixed release-blocking duplicate mergeReviewedCorpus in bundled JS and missing state in the adjacent VLM component; all embedded scripts now parse.
- Corrected optional previous-scan chronology/status/job identity, class validation, same-class spatial matching, all-assets matching before retention, repeated-call ID safety. Unregistered raw frames cannot prove physical identity. Review Import includes explicit prior-scan compare/recheck and annotate-only actions.
- GeoJSON QC uses spatial STRtree indices instead of quadratic feature-pair scans; generic token/cookie redaction and blocking QC flags corrected.
- Batch accuracy aggregates pre-review polygon TP/FP/FN and class precision/recall/F1 across unique completed scored runs; observed confidence reliability bins report support and are diagnostic, not calibrated probabilities.
- Review > Exports > Final GeoJSON accuracy check compares actual exported polygons with independently hand-marked GeoJSON in EPSG:6933 using the existing one-to-one same-class IoU 0.50 matcher. Both inputs support declared CRS, require valid canonical issue classes and prediction confidence, and exclude layout/rejected features. Both Batch and final reports downloadable; instructions explain complete annotations, unseen sites, no leakage and distinction from pre-review scoring.
- Restored 30-minute successful detection upload expiry from requested earlier implementation, including owned raw ZIP inputs. Background minute checks preserve local originals, outputs, active/retryable jobs, in-progress uploads, shared/registered files and newer images; raw ZIP extraction caches not explicitly covered.
- Added separate no-Torch CI fast-test job, all-module syntax/Node check script and active-source version bump utility; full training/runtime CI remains separate and unchanged.

Verification: source Python 3.10 AST across all manifest Python files, production syntax and three bundled JS scripts passed. 23 targeted worker/retention/UI tests and 9 export tests passed; later field/upload/JS run 27 passed, one missing-defusedxml environment failure; rerun of field scorer excluding missing package 7 passed. Synthetic multi-asset temporal, idempotence, 999-feature indexed QC/redaction, actual final GeoJSON TP/FP/FN, aggregate/reliability and 30-minute raw archive/ortho cleanup passed. Windows raster dependency DLL and pyreadline cleanup warnings observed. No frozen tests altered; no full live CUDA/QGIS/host acceptance.

Outstanding: true independently validated per-class probability calibrator and confidence application, opt-in class-weight adaptation with leakage-safe training data, quantitative VLM-versus-human outcome audit, full operator preset workflow, explicit native GIS export (WGS84 is supported, reproject in GIS), frontend source splitting/API-based suite migration, full line-by-line verification, Cloudflare/Caddy live acceptance, and automatic inference-start temporal option wiring (manual Review action available). User deferred QGIS/website/future phases; preserve that scope. Prior-scan unmatched issues require evidence/human review; no automatic assertion of resolved status without current evidence.

# Hosted deployment notes

SolarPV defaults to the Windows desktop workflow. Hosted deployment is opt-in via `SOLARPV_DEPLOY_MODE=hosted` and requires `SOLARPV_DATA_ROOT`, `SOLARPV_API_TOKEN` and an explicit `SOLARPV_ALLOWED_HOSTS` list.

Build the CPU image with `docker compose build`. Optional NVIDIA CUDA deployment requires a compatible host driver and container runtime. TensorRT is not included.

## Authentication and provider secrets

Hosted UI and API requests support static bearer tokens (`SOLARPV_API_TOKEN`) as well as JWT and OIDC JWKS validation (`SOLARPV_JWT_SECRET`, `SOLARPV_JWT_PUBLIC_KEY`, `SOLARPV_JWT_JWKS_URL`) with role-based access control (`viewer`, `reviewer`, `operator`, `admin`), sliding-window rate limiting (`SOLARPV_RATE_LIMIT_RPM`), and structured `thermoai.auth` audit logging. Configure secrets through the host's secret environment mechanism, restrict network ingress, use TLS, and rotate credentials regularly.

AI and VLM provider credentials belong only in the API process environment (`SOLARPV_AI_API_KEY`, `SOLARPV_AI_MODEL`, optional `SOLARPV_AI_BASE_URL`). Email/SMTP/Gmail OAuth2 credentials saved via `/api/v1/system/email/config` are encrypted at rest via `SecretStore` (Fernet) rather than plaintext JSON.

## Single-host vs. cross-host deployment

- **Same-host multi-service Docker (`docker-compose.multi.yml`)**: Runs separate `api`, `inference-worker`, and `training-worker` containers sharing the persistent `solarpv_data` volume and SQLite database.
- **Cross-host / cloud object storage**: `thermoai/object_storage.py` and `/api/v1/storage/head` + `/api/v1/storage/presign` support `s3://` and `gs://` inputs/artifacts (staged automatically in `/api/v1/detect`). Cross-host worker scaling still requires replacing SQLite with an external network database and message broker (never mount SQLite over NFS across multiple hosts).

Within a deployment, VLM visual patterns are scoped by SolarPV project. Use a separate project per site when pattern memory must not cross site boundaries. The pattern-memory SQLite sidecar is included in application backup and restore.

## Chunked GeoTIFF uploads

Chunked GeoTIFF upload is available under `/api/v1/uploads/chunked`. Each file is limited to 100 GiB. The default chunk size is 8 MiB, configurable from 256 KiB to 16 MiB. Incoming request bodies are streamed into secure disk-backed temporary files and SHA-256 is updated incrementally; the service does not hold a complete chunk-sized byte array in RAM. The default maximum is four simultaneous chunk streams per API process. Upload completion validates the declared SHA-256 and opens the result through Rasterio before publication. COG conversion is opt-in.

The default quota is 8 active sessions and 200 GiB of reserved staging capacity. Operators can set `SOLARPV_UPLOAD_MAX_ACTIVE_SESSIONS`, `SOLARPV_UPLOAD_MAX_STAGING_GIB` and `SOLARPV_UPLOAD_MAX_CONCURRENT_CHUNKS`. Sessions expire after 24 hours of inactivity.

## Persistent Docker data volume

The default Compose deployment uses the named Docker volume `solarpv_data` (override its name with `SOLARPV_DATA_VOLUME`) rather than a host bind mount. Docker initializes a new named volume from the image's `/data` directory, retaining the image-provisioned ownership for the non-root application user (UID/GID 10001). This avoids fresh bind-mount directories being created as root and causing SQLite, logs or cache writes to fail. The application container itself continues to run as the non-root `solarpv` user.

If upgrading an older Compose deployment that used `./solarpv-data:/data`, stop the old container and back up that directory before switching. Copy its contents into the named volume before starting the new configuration; do not assume Docker migrates bind-mounted data automatically. For example, after creating the target volume with `docker volume create solarpv_data`, run:

```sh
docker run --rm \\
  -v "$(pwd)/solarpv-data:/from:ro" \\
  -v solarpv_data:/to \\
  alpine sh -c 'cp -a /from/. /to/ && chown -R 10001:10001 /to'
```

Verify the volume contents and retain the original backup before removing the old host directory. If a custom volume name is configured, use that exact name in the migration command.

## Operational constraints

- Persist the configured data volume and include it in backup/restore procedures.
- Monitor staging, completed-upload and temporary storage.
- Use TLS and reverse-proxy timeouts suitable for large chunk transfers.
- The local SQLite/job and lock model is single-host oriented; distributed broker/database/object-store semantics remain future work.
- Do not scale this service horizontally against independent or network filesystems without a storage-native lease/transaction layer.

## Temporary storage for large rasters

The Compose service deliberately does **not** mount `/tmp` as a 256 MiB tmpfs. The container's normal writable filesystem provides disk-backed temporary files; it is ephemeral and must not be used for application persistence. Managed upload staging and durable application state remain under the `/data` named volume. Monitor host Docker storage capacity when processing large orthomosaics and configure Docker storage on a sufficiently large disk. Large temporary processing files can exhaust the host if the host disk is undersized.

## Managed raw-image copies and retention

In **Settings → Detection**, choose **Detected raw-image copy location**:
- `sibling` (default) stores per-run anomaly copies beside the selected raw-image source, preserving previous behavior.
- `application` stores them under the current project in `SOLARPV_HOME/projects/<project-id>/anomaly_images/images detected with anomaly/run-*`, without writing beside the source.

Application startup conservatively removes unreferenced completed browser uploads older than 90 days and managed application backups older than 90 days. Configure `SOLARPV_COMPLETED_UPLOAD_RETENTION_DAYS` and `SOLARPV_BACKUP_RETENTION_DAYS` (positive integers) to change the periods. A referenced upload, a recent file, and all uploads while active jobs exist are preserved. Large/unsafe upload trees are retained for manual inspection. At least two most recent application backups are preserved regardless of age. This housekeeping does **not** delete user-named backups outside the managed backup directory or externally sourced images.

## Optional AI AI Advisor feature

`SOLARPV_ENABLE_AI_COPILOT=1` enables the AI AI Advisor chat, actions, attachment upload and training-advisor endpoints in hosted mode. Hosted defaults to **disabled** (`0`), returning HTTP 404 for `/api/v1/train/ai/` requests and hiding the AI tab/settings. Desktop defaults to enabled for compatibility with existing local installations. Set `SOLARPV_ENABLE_AI_COPILOT=0` to disable it on desktop too. The flag accepts `1/0`, `true/false`, `yes/no`, or `on/off` (case-insensitive). This feature flag does **not** replace OIDC, RBAC or isolation across deployments.

## Tenant Isolation Architecture (`HR-AUD-09`)

Each hosted HelioRise deployment operates as a dedicated **single-tenant** instance sharing one `SOLARPV_DATA_ROOT` and `app.sqlite3` database. When integrating with a shared enterprise OIDC/JWKS identity provider, set `SOLARPV_ALLOWED_TENANT_ID=<your-tenant-id>` in `.env` so `authenticate_bearer_token()` rejects JWTs issued for any other `tenant_id` / `org_id` with HTTP 403 before route execution. For multi-tenant SaaS separation, deploy one isolated container + volume stack per tenant.
