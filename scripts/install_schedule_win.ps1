[CmdletBinding()]
param(
    [ValidatePattern("^\d{2}:\d{2}$")]
    [string]$Time = "09:30",

    [switch]$EnableBridgeAtLogon,

    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"

$DigestTaskName = "EmbodiedPaperHub-DailyDigest"
$BridgeTaskName = "EmbodiedPaperHub-BridgeServer"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$DigestScript = Join-Path $RepoRoot "scripts\daily_digest.py"
$BridgeScript = Join-Path $RepoRoot "scripts\start_bridge.ps1"
$LogDir = Join-Path $RepoRoot "cache\logs"
$LogFile = Join-Path $LogDir "daily_digest.log"

if ($Uninstall) {
    foreach ($taskName in @($DigestTaskName, $BridgeTaskName)) {
        $existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
        if ($null -ne $existing) {
            Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
            Write-Host "[OK] Unregistered scheduled task: $taskName"
        } else {
            Write-Host "[INFO] Scheduled task not found: $taskName"
        }
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $PythonExe)) {
    throw "Python virtualenv not found at: $PythonExe"
}
if (-not (Test-Path -LiteralPath $DigestScript)) {
    throw "Digest script not found at: $DigestScript"
}

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

$parts = $Time.Split(":")
$hour = [int]$parts[0]
$minute = [int]$parts[1]
if ($hour -lt 0 -or $hour -gt 23 -or $minute -lt 0 -or $minute -gt 59) {
    throw "Invalid -Time '$Time'. Expected 24-hour HH:mm format."
}
$triggerAt = (Get-Date -Hour $hour -Minute $minute -Second 0)

$digestCmd = @(
    "Set-Location -LiteralPath '$RepoRoot';",
    "New-Item -ItemType Directory -Force -Path '$LogDir' | Out-Null;",
    "`"=== [$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Daily Digest Start ===`" | Out-File -FilePath '$LogFile' -Append -Encoding utf8;",
    "& '$PythonExe' '$DigestScript' *>> '$LogFile'"
) -join " "

$digestAction = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -Command `"$digestCmd`"" `
    -WorkingDirectory $RepoRoot

$digestTrigger = New-ScheduledTaskTrigger -Daily -At $triggerAt

$digestSettings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2)

$principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $DigestTaskName `
    -Action $digestAction `
    -Trigger $digestTrigger `
    -Settings $digestSettings `
    -Principal $principal `
    -Description "Embodied Paper Hub daily arXiv/HF paper digest pipeline." `
    -Force | Out-Null

Write-Host "[OK] Registered daily task '$DigestTaskName' at $Time (local time)."
Write-Host "     Log file: $LogFile"

if ($EnableBridgeAtLogon) {
    if (-not (Test-Path -LiteralPath $BridgeScript)) {
        throw "Bridge start script not found at: $BridgeScript"
    }

    $bridgeAction = New-ScheduledTaskAction `
        -Execute "powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$BridgeScript`"" `
        -WorkingDirectory $RepoRoot

    $bridgeTrigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"

    $bridgeSettings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1)

    Register-ScheduledTask `
        -TaskName $BridgeTaskName `
        -Action $bridgeAction `
        -Trigger $bridgeTrigger `
        -Settings $bridgeSettings `
        -Principal $principal `
        -Description "Embodied Paper Hub local FastAPI Bridge server (127.0.0.1:8765)." `
        -Force | Out-Null

    Write-Host "[OK] Registered logon task '$BridgeTaskName'."
}
