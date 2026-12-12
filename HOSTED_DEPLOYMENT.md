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
