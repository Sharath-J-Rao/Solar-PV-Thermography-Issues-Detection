# Hosted SolarPV application; training and accelerator profiles are optional.
FROM python:3.12-slim

# Keep Python output visible to the container runtime and avoid bytecode clutter.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SOLARPV_DEPLOY_MODE=hosted \
    SOLARPV_HOME=/data \
    SOLARPV_DATA_ROOT=/data \
    PORT=8000

# Install only shared runtime libraries required by raster/image inference wheels.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates libgomp1 libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/*

# Choose exactly one ONNX Runtime provider profile at build time.
# CPU default: raster,image,inference; NVIDIA: raster,image,cuda.
ARG SOLARPV_EXTRAS=raster,image,inference,mcp,vector
# Explicit build-time wheel channel; GPU hardware need not be visible during build.
ARG SOLARPV_TORCH_CHANNEL=cpu
WORKDIR /opt/solarpv
COPY . .
RUN python -c "import sys; extras=sys.argv[1].split(chr(44)); providers=set(extras)&set(('inference','cuda','directml')); sys.exit(0 if len(providers)==1 and 'directml' not in providers else 'Select exactly one Linux ONNX provider: inference or cuda')" "${SOLARPV_EXTRAS}" \
    && python -m pip install --upgrade pip \
    && case ",${SOLARPV_EXTRAS}," in \
         *,training,*|*,localization,*) \
           case "${SOLARPV_TORCH_CHANNEL}" in cpu|cu126|cu130|cu132) ;; *) exit 2 ;; esac; \
           python -m pip install "torch==2.14.1" "torchvision==0.29.1" --index-url "https://download.pytorch.org/whl/${SOLARPV_TORCH_CHANNEL}" ;; \
         *) true ;; \
       esac \
    && python -m pip install ".[${SOLARPV_EXTRAS}]" \
    && case ",${SOLARPV_EXTRAS}," in \
         *,cuda,*) python -m pip install "onnxruntime-gpu[cuda,cudnn]>=1.21,<2" ;; \
         *) true ;; \
       esac \
    && python -m pip check \
    && useradd --create-home --uid 10001 solarpv \
    && mkdir -p /data \
    && chown -R solarpv:solarpv /data

# Keep installed application source root-owned; only persistent data is writable.

# Run without root; persistent project/model/database files live on /data.
USER solarpv
VOLUME ["/data"]
EXPOSE 8000

# The API health endpoint is intentionally public for orchestrator liveness checks.
HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/api/v1/healthz', headers={'Host': next((h.strip() for h in os.environ.get('SOLARPV_ALLOWED_HOSTS','').split(',') if h.strip()), '127.0.0.1')}), timeout=3).read()" || exit 1

# run_api.py enforces hosted token, host allowlist and data-root constraints.
CMD ["python", "run_api.py"]
