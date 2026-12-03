# Production Deployment (Linux VPS)

1. Install Docker & Docker Compose on Ubuntu 22.04+ / Debian 12+.
2. Copy `.env.example` to `.env`, set `NODE_ENV=production`, `AUTH_ENABLED=true`, `API_ACCESS_TOKEN`, and your real AI provider keys.
3. Optional: place royalty-free `.mp3`/`.wav` background music tracks in `storage/assets/music/`.
4. Launch server and persistent worker:
   ```bash
   docker compose up -d --build
   ```
5. Put Nginx/Caddy in front of port `4100` for HTTPS and set `client_max_body_size 4G;`.
6. Never deploy long-running FFmpeg jobs to serverless functions; scale `studio-worker` replicas horizontally instead.
