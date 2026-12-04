@echo off
where node >nul 2>nul || (echo Node.js 22+ is required. & exit /b 1)
where ffmpeg >nul 2>nul || echo WARNING: Install FFmpeg and add it to PATH.
where pnpm >nul 2>nul || npm install -g pnpm
call pnpm install
call pnpm run setup
echo Setup complete. Run "pnpm dev" to start.
