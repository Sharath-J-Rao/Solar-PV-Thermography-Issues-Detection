# Hosted deployment notes

SolarPV defaults to the Windows desktop workflow. Hosted deployment is opt-in via `SOLARPV_DEPLOY_MODE=hosted` and requires `SOLARPV_DATA_ROOT`, `SOLARPV_API_TOKEN` and an explicit `SOLARPV_ALLOWED_HOSTS` list.

Build CPU image (default):

```bash
docker compose build
```

Build optional NVIDIA CUDA image (install a compatible host NVIDIA driver and configure the container runtime first):

```bash
SOLARPV_EXTRAS=raster,image,cuda docker compose build
```

TensorRT is not included. The current Compose file is a single hosted application service; it is not yet an independently scalable API/inference/training topology. The app uses a persistent `/data` volume. For public internet deployment, place it behind TLS/reverse proxy, rotate a high-entropy bearer token, restrict allowed hosts and network ingress, and perform a security review before use.

Chunked GeoTIFF upload is available under `/api/v1/uploads/chunked`. Upload completion validates the total SHA-256 and opens the assembled source through Rasterio before publication. COG conversion is opt-in.

Uploads can be resumed after a client disconnect: call `GET /api/v1/uploads/chunked/{upload_id}/status?offset=0&limit=1000`. The response identifies received, missing, and malformed chunks in that page, reports overall received-byte progress, and provides `next_offset` for pagination. The page size is bounded to 5,000 indexes. Re-uploading a previously accepted identical chunk remains idempotent; a different payload for the same index is rejected. Persist the returned `upload_id` client-side until completion. Session manifests are revalidated on every operation; invalid or linked chunk files are never counted as successfully received.

Default staging quotas are eight active sessions and 200 GiB reserved bytes per upload root. Configure `SOLARPV_UPLOAD_MAX_ACTIVE_SESSIONS` (1–128) and `SOLARPV_UPLOAD_MAX_STAGING_GIB` (1–4096) to match available persistent storage. Reservations are serialized across processes sharing the same filesystem root. The current storage is filesystem-backed; it is not a substitute for a durable object-storage service in a distributed deployment.
