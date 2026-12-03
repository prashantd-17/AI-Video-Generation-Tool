# Production Deployment Guide (Linux VPS)

## Prerequisites

- Ubuntu 22.04+ / Debian 12+ Linux VPS (4+ vCPU, 8+ GB RAM recommended)
- Docker & Docker Compose (or Node.js 22+ + FFmpeg + systemd)

## Docker Compose Deployment

1. Copy `.env.example` to `.env` and set:
   - `NODE_ENV=production`
   - `AUTH_ENABLED=true`
   - `API_ACCESS_TOKEN=<strong-random-token>`
   - Your AI provider API keys (`GEMINI_API_KEY`, `GROQ_API_KEY`, etc.)
2. Build and start both the API server and persistent worker:
   ```bash
   docker compose up -d --build
   ```
3. Verify health:
   ```bash
   curl http://127.0.0.1:4100/api/health
   ```
4. Place Nginx or Caddy in front of port `4100` for TLS/HTTPS and set `client_max_body_size 4G;` for large movie uploads.

## Scaling Workers

Never run long FFmpeg jobs inside serverless functions. Scale video processing horizontally by running additional `studio-worker` replicas pointed at shared storage and PostgreSQL (`DATABASE_DIALECT=postgresql`).
