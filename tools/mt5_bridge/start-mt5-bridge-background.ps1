param(
    [switch]$RegisterStartup
)

$ErrorActionPreference = "Stop"
$BridgeDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Resolve-Path (Join-Path $BridgeDir "..\..")).Path
$VenvDir = Join-Path $BridgeDir ".venv"
$PythonExe = Join-Path $VenvDir "Scripts\python.exe"
$PythonWExe = Join-Path $VenvDir "Scripts\pythonw.exe"
$BridgeScript = Join-Path $BridgeDir "mt5_auto_bridge.py"
$LogFile = Join-Path $BridgeDir "mt5_bridge.log"
$ErrLogFile = Join-Path $BridgeDir "mt5_bridge.err.log"
$TaskName = "XAU-MT5-Auto-Bridge"

if (-not (Test-Path $PythonExe)) {
    python -m venv $VenvDir
    & $PythonExe -m pip install --upgrade pip | Out-Null
    & $PythonExe -m pip install -r (Join-Path $BridgeDir "requirements.txt") | Out-Null
}

# Keep log files bounded on fresh startup
foreach ($lf in @($LogFile, $ErrLogFile)) {
    if ((Test-Path $lf) -and ((Get-Item $lf).Length -gt 10MB)) {
        Clear-Content -Path $lf -ErrorAction SilentlyContinue
    }
}

$RunnerCmd = Join-Path $BridgeDir "run-mt5-bridge-service.cmd"
$RunnerContent = @"
@echo off
cd /d "$RepoRoot"
"$PythonExe" -u "$BridgeScript" >> "$LogFile" 2>> "$ErrLogFile"
"@
Set-Content -Path $RunnerCmd -Value $RunnerContent -Encoding ASCII

# Register Windows Scheduled Task (runs detached from any terminal/job object, auto-starts at logon, auto-restarts on failure)
$taskRegistered = $false
try {
    $action = New-ScheduledTaskAction `
        -Execute "wscript.exe" `
        -Argument "//B //Nologo `"$BridgeDir\launch-hidden.vbs`"" `
        -WorkingDirectory $RepoRoot

    $VbsHidden = Join-Path $BridgeDir "launch-hidden.vbs"
    $VbsHiddenContent = @"
Set WshShell = CreateObject("WScript.Shell")
WshShell.Run """$RunnerCmd""", 0, False
"@
    Set-Content -Path $VbsHidden -Value $VbsHiddenContent -Encoding ASCII

    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -MultipleInstances IgnoreNew

    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $action `
        -Trigger $trigger `
        -Settings $settings `
        -Principal $principal `
        -Description "XAU Trading Platform MetaTrader 5 Auto-Bridge (live quotes, candles, account telemetry, and execution)" `
        -Force | Out-Null

    $taskRegistered = $true
} catch {
    Write-Warning "Could not register Scheduled Task ($($_.Exception.Message)); falling back to Startup folder."
}

if ($RegisterStartup -and -not $taskRegistered) {
    $StartupDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
    if (Test-Path $StartupDir) {
        $VbsPath = Join-Path $StartupDir "XAU-MT5-Auto-Bridge.vbs"
        $PsScriptPath = $MyInvocation.MyCommand.Path
        $VbsContent = @"
Set WshShell = CreateObject("WScript.Shell")
WshShell.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""$PsScriptPath""", 0, False
"@
        Set-Content -Path $VbsPath -Value $VbsContent -Encoding ASCII
    }
}

$existing = Get-CimInstance Win32_Process | Where-Object {
    $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -like "*mt5_auto_bridge.py*"
}

if ($existing) {
    Write-Output "MT5 Auto-Bridge is already running (PID: $($existing[0].ProcessId))."
    exit 0
}

if ($taskRegistered) {
    # Remove duplicate Startup .vbs if Scheduled Task is active so it isn't launched twice at logon
    $oldStartupVbs = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup\XAU-MT5-Auto-Bridge.vbs"
    if (Test-Path $oldStartupVbs) {
        Remove-Item $oldStartupVbs -Force -ErrorAction SilentlyContinue
    }
    Start-ScheduledTask -TaskName $TaskName
} else {
    Start-Process `
        -FilePath $PythonExe `
        -ArgumentList @("-u", "`"$BridgeScript`"") `
        -WorkingDirectory $RepoRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $LogFile `
        -RedirectStandardError $ErrLogFile | Out-Null
}

Start-Sleep -Seconds 3

$started = Get-CimInstance Win32_Process | Where-Object {
    $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -like "*mt5_auto_bridge.py*"
}

if (-not $started) {
    Write-Error "MT5 Auto-Bridge failed to start. Check $LogFile and $ErrLogFile."
    exit 1
}

Write-Output "MT5 Auto-Bridge started persistently (PID: $($started[0].ProcessId), ScheduledTask: $taskRegistered). Logs: $ErrLogFile"
