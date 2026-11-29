@echo off
setlocal
title Local AI Video Studio

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo First-time setup detected. Running installer\install-windows.bat...
    call installer\install-windows.bat
)

if not exist "frontend\dist\frontend\browser\index.html" (
    echo Building Angular Studio UI bundle...
    pushd frontend
    call npm run build
    popd
)

if not exist "backend\dist\index.js" (
    echo Building Backend server...
    pushd backend
    call npm run build
    popd
)

echo ============================================================================
echo   Starting Local AI Video Studio on http://localhost:3000
echo   (Python Worker auto-managed on 127.0.0.1:8765 — Press Ctrl+C to shut down)
echo ============================================================================

start "" cmd /c "timeout /t 3 >nul && start http://localhost:3000"
set PORT=3000
set WORKER_PORT=8765
node --no-warnings backend\dist\index.js
