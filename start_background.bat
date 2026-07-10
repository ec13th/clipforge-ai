@echo off
:: ============================================================================
:: ClipForge AI — Start as Background Service (24/7)
:: Runs the Flask app + scheduler without requiring a visible console window.
:: The app will keep running even after you close this window or log out.
:: It also auto-restarts if the app crashes.
:: ============================================================================

title ClipForge AI — Background Launcher

set "SCRIPT_DIR=%~dp0"
set "PID_FILE=%SCRIPT_DIR%clipforge.pid"

:: Check if already running
if exist "%PID_FILE%" (
    set /p OLD_PID=<"%PID_FILE%"
    tasklist /FI "PID eq %OLD_PID%" 2>nul | find "%OLD_PID%" >nul
    if not errorlevel 1 (
        echo.
        echo [ClipForge] Already running with PID %OLD_PID%
        echo [ClipForge] Access at: http://localhost:5000
        echo [ClipForge] To restart, run stop_background.bat first.
        echo.
        pause
        exit /b 0
    ) else (
        del "%PID_FILE%" 2>nul
    )
)

:: Find pythonw.exe (windowless Python) or fall back to python.exe
set "PYTHONW="
where pythonw >nul 2>&1
if %errorlevel%==0 (
    set "PYTHONW=pythonw"
) else (
    where python >nul 2>&1
    if %errorlevel%==0 (
        :: Try to find pythonw next to python
        for /f "delims=" %%p in ('where python') do (
            set "PY_DIR=%%~dpp"
        )
        if exist "%PY_DIR%pythonw.exe" (
            set "PYTHONW=%PY_DIR%pythonw.exe"
        ) else (
            set "PYTHONW=python"
        )
    ) else (
        echo [ClipForge] ERROR: Python not found in PATH.
        pause
        exit /b 1
    )
)

echo.
echo  ============================================================
echo   ClipForge AI — 24/7 Background Service
echo  ============================================================
echo.
echo  [*] Starting server in background mode...
echo  [*] The server will auto-restart if it crashes.
echo  [*] You can safely close this window after launch.
echo.

cd /d "%SCRIPT_DIR%"

:: Launch the service runner with pythonw (no console window)
:: If pythonw is not available, use 'start /min' with python
if "%PYTHONW%"=="python" (
    start "ClipForge" /min %PYTHONW% run_service.py
) else (
    %PYTHONW% run_service.py
)

:: Wait for PID file to appear
timeout /t 3 /nobreak >nul

if exist "%PID_FILE%" (
    set /p PID=<"%PID_FILE%"
    echo.
    echo  =============================================
    echo   ClipForge is running! (PID: %PID%)
    echo   URL:  http://localhost:5000
    echo   Stop: run stop_background.bat
    echo  =============================================
) else (
    echo.
    echo  [*] Server is starting up...
    echo  [*] Check http://localhost:5000 in a few seconds.
    echo  [*] To stop: run stop_background.bat
)

echo.
echo  You can safely close this window now.
echo  The server will continue running in the background.
echo.
timeout /t 5
