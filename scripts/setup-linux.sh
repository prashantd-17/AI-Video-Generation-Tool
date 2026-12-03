#!/usr/bin/env bash
set -euo pipefail
command -v node >/dev/null 2>&1 || { echo "Node.js 22+ is required."; exit 1; }
command -v ffmpeg >/dev/null 2>&1 || { echo "WARNING: Install ffmpeg (sudo apt install ffmpeg)."; }
command -v pnpm >/dev/null 2>&1 || npm install -g pnpm
pnpm install
pnpm run setup
echo "Setup complete. Run 'pnpm dev' to start."
