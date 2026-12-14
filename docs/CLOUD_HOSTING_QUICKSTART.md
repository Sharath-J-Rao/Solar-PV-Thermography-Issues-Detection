# Single-server cloud hosting

Use a Linux VM with local persistent block storage, Docker Compose 2.30+ and NVIDIA Container Toolkit for GPU mode. Do not use a shared network filesystem for SQLite or expose port 8000 publicly. This is a trusted-team deployment, not tenant-isolated SaaS.

1. Point your DNS hostname to the server. Permit inbound TCP 80/443 and optionally UDP 443; restrict SSH. Keep port 8000 private.
2. Copy .env.example to .env, set SOLARPV_DOMAIN and SOLARPV_ALLOWED_HOSTS to the same public hostname, and set SOLARPV_API_TOKEN to a random secret (openssl rand -hex 32). chmod 600 .env. Keep SOLARPV_BIND_ADDRESS=127.0.0.1.
3. Validate with docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.https.yml config --quiet.
4. Start with docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.https.yml up -d --build. For CPU inference omit the GPU overlay; the default CPU image does not include training.
5. Check docker compose ps and logs, then visit https://YOUR_DOMAIN and enter the token. Caddy obtains and renews TLS certificates automatically when DNS and ports are reachable.
6. Verify uploads, inference, review, training (GPU), cancellation, restart and restore before inviting users. Keep the named solarpv_data volume and TLS volumes; never use down -v for routine updates. Back up data off-server using a consistent application backup and verify restore.
7. If the ingress subnet conflicts with the VM network, set both SOLARPV_PROXY_SUBNET and SOLARPV_PROXY_IP to a non-conflicting private subnet and an address within it.

The optional detached inference worker overlays remain available; use one shared local volume. Do not scale API replicas or share SQLite across machines. The HTTPS overlay is source-configured but not yet deployed or acceptance-tested on a live server.
