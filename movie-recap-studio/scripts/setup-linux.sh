#!/usr/bin/env bash
set -euo pipefail
echo "Setting up Movie Recap Studio on Linux..."
command -v node >/dev/null 2>&1 || { echo "Node.js 22+ is required."; exit 1; }
command -v pnpm >/dev/null 2>&1 || npm install -g pnpm
pnpm install
pnpm setup
echo "Done! Run 'pnpm dev' to start."
