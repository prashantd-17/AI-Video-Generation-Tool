#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [ ! -x ".venv/bin/python" ]; then
  echo "[setup] Creating Python virtual environment..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r workers/requirements.txt
fi

if [ ! -f "backend/dist/index.js" ]; then
  echo "[setup] Building backend..."
  (cd backend && npm install && npm run build)
fi

if [ ! -f "frontend/dist/frontend/browser/index.html" ]; then
  echo "[setup] Building Angular frontend..."
  (cd frontend && npm install && npm run build)
fi

export PORT="${PORT:-3000}"
export WORKER_PORT="${WORKER_PORT:-8765}"
echo "[Local AI Video Studio] Launching unified studio on http://0.0.0.0:${PORT}"
exec node --no-warnings backend/dist/index.js
