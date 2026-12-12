@echo off
setlocal enabledelayedexpansion
title XAU Trading Platform - Launcher

cd /d "%~dp0"

echo ============================================================
echo   XAUUSD Automated Trading Platform - Local Launcher (RC1)
echo ============================================================
echo.

REM 1. Verify Docker CLI and Docker Desktop daemon readiness
where docker >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Application failed to initialize: Docker CLI not found.
    echo         Install Docker Desktop from https://www.docker.com/products/docker-desktop/
    pause
    exit /b 1
)

docker info >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Application failed to initialize: Docker Desktop daemon is not running.
    echo         Start Docker Desktop, wait until it shows "Engine running", then re-run start_bot.bat.
    pause
    exit /b 1
)

REM 2. Preserve existing .env or generate fresh random secrets on first run (never prints secrets)
if not exist ".env" (
    echo [1/7] First run detected: generating local .env with cryptographic random secrets...
    powershell -NoProfile -Command ^
        "$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create();" ^
        "$gen = { param($n) $b = New-Object byte[] $n; $rng.GetBytes($b); ([System.BitConverter]::ToString($b) -replace '-','').ToLower() };" ^
        "$pg = & $gen 16; $jwt = & $gen 32; $tok = & $gen 32;" ^
        "$lines = @(" ^
        "'POSTGRES_USER=trading'," ^
        "'POSTGRES_PASSWORD=' + $pg," ^
        "'POSTGRES_DB=trading'," ^
        "'DATABASE_URL=postgresql+asyncpg://trading:' + $pg + '@db:5432/trading'," ^
        "'APP_ENV=development'," ^
        "'APP_NAME=XAU Trading Platform'," ^
        "'JWT_SECRET_KEY=' + $jwt," ^
        "'JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60'," ^
        "'MT5_BRIDGE_TOKEN=' + $tok" ^
        ");" ^
        "Set-Content -Path '.env' -Value $lines -Encoding ASCII"
    if errorlevel 1 (
        echo [ERROR] Application failed to initialize: could not write .env file.
        pause
        exit /b 1
    )
    icacls ".env" /inheritance:r /grant:r "%USERNAME%:F" >nul 2>&1
) else (
    echo [1/7] Preserving existing .env configuration.
)

REM 3. Validate required .env keys (without printing any secret values)
powershell -NoProfile -Command ^
    "$req = @('POSTGRES_USER','POSTGRES_PASSWORD','POSTGRES_DB','DATABASE_URL','JWT_SECRET_KEY','MT5_BRIDGE_TOKEN');" ^
    "$keys = @{};" ^
    "foreach ($line in Get-Content '.env') { if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.+)$') { $keys[$matches[1]] = $matches[2].Trim() } };" ^
    "$missing = $req | Where-Object { -not $keys.ContainsKey($_) -or [string]::IsNullOrWhiteSpace($keys[$_]) };" ^
    "if ($missing.Count -gt 0) { Write-Host ('[ERROR] Missing required .env keys: ' + ($missing -join ', ')); exit 1 }"
if errorlevel 1 (
    echo [ERROR] Application failed to initialize: .env is missing required variables.
    echo         Compare your .env against .env.example (without deleting your existing credentials).
    pause
    exit /b 1
)

REM 4. Start Docker services (PostgreSQL, Backend, Frontend)
echo [2/7] Starting Docker services (PostgreSQL, Backend, Frontend)...
docker compose up -d --build
if errorlevel 1 (
    echo [ERROR] Application failed to initialize: docker compose up failed.
    pause
    exit /b 1
)

REM 5. Wait for PostgreSQL readiness and run Alembic migrations (abort on failure)
echo [3/7] Waiting for PostgreSQL and applying database migrations...
set "DB_READY=0"
for /L %%i in (1,1,20) do (
    docker compose exec -T db pg_isready -U trading >nul 2>&1
    if not errorlevel 1 (
        set "DB_READY=1"
        goto :db_ready
    )
    timeout /t 2 /nobreak >nul
)
:db_ready
if "%DB_READY%"=="0" (
    echo [ERROR] Application failed to initialize: PostgreSQL did not become ready in time.
    pause
    exit /b 1
)

docker compose exec -T backend alembic upgrade head
if errorlevel 1 (
    echo [ERROR] Application failed to initialize: database migration (alembic upgrade head) failed.
    echo         Refusing to start with an unmigrated database.
    pause
    exit /b 1
)

REM 6. Check if local administrator exists; if not, run one-time interactive bootstrap
echo [4/7] Verifying local administrator account...
for /f "usebackq delims=" %%c in (`docker compose exec -T db psql -U trading -d trading -tAc "SELECT count(*) FROM admin_credentials;" 2^>nul`) do set "ADMIN_COUNT=%%c"
if "%ADMIN_COUNT%"=="0" (
    echo       No local administrator found yet. Launching one-time administrator setup...
    docker compose exec backend python -m app.domains.authentication.bootstrap_admin
    if errorlevel 1 (
        echo [WARN] Administrator setup was skipped or failed.
        echo        Run this command later before logging in:
        echo        docker compose exec backend python -m app.domains.authentication.bootstrap_admin
    )
) else (
    echo       Local administrator account already provisioned.
)

REM 7. Verify Backend (/health) and Frontend (http://127.0.0.1:5173) readiness
echo [5/7] Verifying Backend API and Frontend UI health...
set "BE_OK=0"
for /L %%i in (1,1,20) do (
    powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 3; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>&1
    if not errorlevel 1 (
        set "BE_OK=1"
        goto :be_ready
    )
    timeout /t 2 /nobreak >nul
)
:be_ready
if "%BE_OK%"=="0" (
    echo [ERROR] Application failed to initialize: Backend API did not pass /health check.
    pause
    exit /b 1
)

set "FE_OK=0"
for /L %%i in (1,1,20) do (
    powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5173' -TimeoutSec 3; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>&1
    if not errorlevel 1 (
        set "FE_OK=1"
        goto :fe_ready
    )
    timeout /t 2 /nobreak >nul
)
:fe_ready
if "%FE_OK%"=="0" (
    echo [ERROR] Application failed to initialize: Frontend UI did not respond on http://127.0.0.1:5173.
    pause
    exit /b 1
)

REM 8. Prepare MT5 bridge Python virtual environment
echo [6/7] Preparing local MetaTrader 5 bridge environment...
set "BRIDGE_VENV=%~dp0tools\mt5_bridge\.venv"
set "BRIDGE_PY=%BRIDGE_VENV%\Scripts\python.exe"
if not exist "%BRIDGE_PY%" (
    where python >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] Application failed to initialize: Python 3.11+ not found in PATH.
        echo         Install Python from https://www.python.org/downloads/ and check "Add Python to PATH".
        pause
        exit /b 1
    )
    echo       Creating MT5 bridge virtual environment...
    python -m venv "%BRIDGE_VENV%"
    "%BRIDGE_PY%" -m pip install --upgrade pip >nul
    "%BRIDGE_PY%" -m pip install -r "%~dp0tools\mt5_bridge\requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Application failed to initialize: failed to install MT5 bridge dependencies.
        pause
        exit /b 1
    )
)

REM 9. Detect MT5 terminal (without assuming a fixed install directory), register auto-start, and start bridge in background
echo [7/7] Starting MetaTrader 5 Auto-Bridge (auto-start enabled)...
set "MT5_RUNNING=0"
powershell -NoProfile -Command "if (Get-Process -Name 'terminal64','terminal' -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }" >nul 2>&1
if not errorlevel 1 set "MT5_RUNNING=1"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\mt5_bridge\start-mt5-bridge-background.ps1" -RegisterStartup

set "BRIDGE_RUNNING=0"
powershell -NoProfile -Command "if (Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -like '*mt5_auto_bridge.py*' }) { exit 0 } else { exit 1 }" >nul 2>&1
if not errorlevel 1 set "BRIDGE_RUNNING=1"

echo.
echo ============================================================
if "%BRIDGE_RUNNING%"=="1" if "%MT5_RUNNING%"=="1" (
    echo   [OK] Application started successfully (MT5 terminal detected ^& bridge active).
) else (
    echo   [WARN] Application started with MT5 DISCONNECTED.
    echo          Open MetaTrader 5, log into a HEDGING Demo account, and enable "Algo Trading".
    echo          The MT5 Auto-Bridge will attach automatically once MetaTrader 5 is open.
)
echo   Dashboard: http://localhost:5173
echo   API Docs:  http://localhost:8000/docs
echo   Shutdown:  Double-click stop_bot.bat
echo ============================================================
start "" "http://localhost:5173"
pause
