# One-click automatic MT5 bridge launcher (no per-client code edits needed).
# Just have MetaTrader 5 open & logged into the client's account, then run this script.
$ErrorActionPreference = "Stop"
$BridgeDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $BridgeDir ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
  Write-Host "Creating MT5 bridge virtual environment..."
  python -m venv (Join-Path $BridgeDir ".venv")
  & $PythonExe -m pip install --quiet -r (Join-Path $BridgeDir "requirements.txt")
}

Write-Host "Starting automatic MT5 XAUUSD bridge (live quotes + M1..D1 completed candles)..."
& $PythonExe (Join-Path $BridgeDir "mt5_auto_bridge.py")
