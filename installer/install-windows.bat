@echo off
setlocal enabledelayedexpansion
title Local AI Video Studio — First-Time Windows Installer

echo ============================================================================
echo    LOCAL AI VIDEO STUDIO — WINDOWS DEPENDENCY ^& ENVIRONMENT INSTALLER
echo ============================================================================
echo.

cd /d "%~dp0.."

:: 1. Check Node.js
where node >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] Node.js v20+ is not installed or not on PATH.
    echo         Download free LTS installer from https://nodejs.org/
    pause
    exit /b 1
)
for /f "tokens=*" %%v in ('node -v') do echo [OK] Node.js detected: %%v

:: 2. Check Python 3.10+
where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] Python 3.10+ is not installed or not on PATH.
    echo         Download free installer from https://www.python.org/downloads/
    pause
    exit /b 1
)
for /f "tokens=*" %%p in ('python --version') do echo [OK] Python detected: %%p

:: 3. Create Python virtual environment and install offline AI/video dependencies
if not exist ".venv\Scripts\python.exe" (
    echo [STEP 1/4] Creating Python virtual environment (.venv)...
    python -m venv .venv
)
echo [STEP 2/4] Installing Python AI, TTS, OpenCV ^& FFmpeg packages...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r workers\requirements.txt
if %errorlevel% neq 0 (
    echo [ERROR] Python dependency installation failed.
    pause
    exit /b 1
)

:: 4. Install & build Backend
echo [STEP 3/4] Installing ^& compiling Node.js TypeScript Backend...
pushd backend
call npm install
call npm run build
popd

:: 5. Install & build Angular 20 Frontend
echo [STEP 4/4] Installing ^& building Angular 20 Desktop UI...
pushd frontend
call npm install
call npm run build
popd

:: 6. Run Hardware Audit
echo.
echo [AUDIT] Running Initial Hardware ^& AMD/CPU Compatibility Check...
set PYTHONPATH=%cd%
".venv\Scripts\python.exe" -c "import json; from workers.hardware import detect_hardware_and_runtimes; hw = detect_hardware_and_runtimes(); print(json.dumps({'cpu': hw['cpu'], 'gpu': hw['gpu'], 'ramMb': hw['memory']['totalMb'], 'recommendedProfile': hw['adaptiveProfile']}, indent=2))"

echo.
echo ============================================================================
echo  INSTALLATION COMPLETE! Run start-studio.bat to launch Local AI Video Studio
echo ============================================================================
pause
