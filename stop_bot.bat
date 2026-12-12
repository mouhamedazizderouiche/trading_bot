@echo off
setlocal
title XAU Trading Platform - Stop
cd /d "%~dp0"

echo Stopping XAU MT5 Auto-Bridge process (leaving unrelated Python processes untouched)...
powershell -NoProfile -Command ^
    "Stop-ScheduledTask -TaskName 'XAU-MT5-Auto-Bridge' -ErrorAction SilentlyContinue;" ^
    "$procs = Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -like '*mt5_auto_bridge.py*' };" ^
    "foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }"
taskkill /FI "WINDOWTITLE eq XAU MT5 Auto-Bridge*" /T /F >nul 2>&1

echo Stopping Docker containers (PostgreSQL, Backend, Frontend)...
docker compose down
if errorlevel 1 (
    echo [WARN] docker compose down returned a non-zero exit code. Check Docker Desktop.
)

echo.
echo Shutdown complete. Your PostgreSQL data volume and .env file are preserved.
pause
