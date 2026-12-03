@echo off
echo Setting up Movie Recap Studio on Windows...
where node >nul 2>nul || (echo Node.js 22+ is required. & exit /b 1)
where pnpm >nul 2>nul || npm install -g pnpm
call pnpm install
call pnpm setup
echo Done! Run "pnpm dev" to start.
