@echo off
:: ============================================================================
:: ClipForge AI — Stop Background Service
:: Stops the Flask app that was started by start_background.bat
:: ============================================================================

title ClipForge AI — Stop Service

set "SCRIPT_DIR=%~dp0"
set "PID_FILE=%SCRIPT_DIR%clipforge.pid"

echo ============================================================
echo  ClipForge AI — Stopping Background Service
echo ============================================================
echo.

:: Method 1: Use PID file
if exist "%PID_FILE%" (
    set /p PID=<"%PID_FILE%"
    echo [ClipForge] Found PID file, stopping process %PID%...
    taskkill /PID %PID% /T /F >nul 2>&1
    if not errorlevel 1 (
        echo [ClipForge] Process %PID% stopped successfully.
    ) else (
        echo [ClipForge] Process %PID% was not running.
    )
    del "%PID_FILE%" 2>nul
) else (
    echo [ClipForge] No PID file found, searching for running instances...
)

:: Method 2: Kill any remaining Python processes running app.py
echo [ClipForge] Cleaning up any remaining ClipForge processes...
for /f "tokens=2 delims=," %%a in ('wmic process where "commandline like '%%app.py%%' and name like '%%python%%'" get processid /format:csv 2^>nul ^| findstr /r "[0-9]"') do (
    echo [ClipForge] Stopping process %%a...
    taskkill /PID %%a /T /F >nul 2>&1
)

:: Also kill any Huey consumer processes
for /f "tokens=2 delims=," %%a in ('wmic process where "commandline like '%%huey%%' and name like '%%python%%'" get processid /format:csv 2^>nul ^| findstr /r "[0-9]"') do (
    echo [ClipForge] Stopping Huey worker %%a...
    taskkill /PID %%a /T /F >nul 2>&1
)

:: Clean up PID file
if exist "%PID_FILE%" del "%PID_FILE%" 2>nul

echo.
echo [ClipForge] =============================================
echo [ClipForge]   Server stopped.
echo [ClipForge]   Run start_background.bat to restart.
echo [ClipForge] =============================================
echo.
timeout /t 3
