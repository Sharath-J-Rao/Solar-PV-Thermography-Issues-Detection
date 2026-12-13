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

## Chunked GeoTIFF uploads

Chunked GeoTIFF upload is available under `/api/v1/uploads/chunked`. Each file is limited to 100 GiB. The default chunk size is 8 MiB, configurable from 256 KiB to 16 MiB. Incoming request bodies are streamed into secure disk-backed temporary files and SHA-256 is updated incrementally; the service does not hold a complete chunk-sized `bytearray` in RAM. The default maximum is four simultaneous chunk streams per API process. Upload completion validates the declared total SHA-256 and opens the result through Rasterio before publication. COG conversion is opt-in.

The default quota is 8 active sessions and 200 GiB of reserved staging capacity. Operators can set:

- `SOLARPV_UPLOAD_MAX_ACTIVE_SESSIONS` (1–128; default 8)
- `SOLARPV_UPLOAD_MAX_STAGING_GIB` (1–4096; default 200)
- `SOLARPV_UPLOAD_MAX_CONCURRENT_CHUNKS` (1–16; default 4 per API process)

Sessions expire after 24 hours of inactivity. A client can resume after disconnect by querying:

```text
GET /api/v1/uploads/chunked/{upload_id}/status?offset=0&limit=1000
```

The response reports received, missing and invalid chunk indices for the requested page, with `next_offset` for pagination. The `limit` is bounded to 5,000. Re-uploading an identical chunk is idempotent; a different payload for an already received chunk index is rejected. The server validates the stored manifest and chunk type/length before reporting a chunk as received.

Upload quotas are coordinated across processes sharing the same local storage root. Per-session filesystem locks serialize chunk writes and completion across same-host API workers. This does **not** provide distributed locking or multi-node/object-storage semantics. Do not scale this Compose service horizontally against independent or network filesystems without adding a storage-native lease/transaction layer.

## Operational constraints

- Persist `/data` and include it in backup/restore procedures.
- Monitor staging, completed-upload and system temporary storage; keep application data on a volume with sufficient assembly and optional COG headroom. Admission is intentionally conservative when several sessions are active.
- Use TLS and a reverse proxy with request timeouts suitable for large chunk transfers.
- The local SQLite/job and lock model is single-host oriented; a durable distributed broker/database/object-store design is still a production workstream.

### Reverse-proxy forwarded headers

When hosted SolarPV is placed behind an HTTPS-terminating reverse proxy, configure
`SOLARPV_TRUSTED_PROXY_IPS` with the proxy container/host IPs or CIDRs only (for
example, `172.20.0.5` or `172.20.0.0/24`). Uvicorn uses this allowlist before
accepting `X-Forwarded-Proto` and related forwarded metadata, which is required so
the API can compare browser Origin scheme with the externally visible request scheme.
The default trusts loopback only (`127.0.0.1,::1`); an empty value disables forwarded
headers. Wildcard trust (`*` or `0.0.0.0/0`) is rejected. Ensure the proxy overwrites
client-supplied forwarded headers instead of passing them through unchanged. Do not
add a whole container subnet unless every workload in that subnet is trusted to
assert the external request scheme and client address.
