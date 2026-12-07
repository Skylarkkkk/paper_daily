[CmdletBinding()]
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8765
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$EnvFile = Join-Path $RepoRoot ".env"

if (-not (Test-Path -LiteralPath $PythonExe)) {
    throw "Python virtualenv not found at: $PythonExe"
}

Write-Host "============================================================"
Write-Host " Embodied Paper Hub - Local Bridge Server"
Write-Host " Endpoint : http://${BindHost}:${Port}"
Write-Host " Env file : $EnvFile"
if (Test-Path -LiteralPath $EnvFile) {
    $hasToken = Select-String -Path $EnvFile -Pattern "^\s*BRIDGE_TOKEN\s*=" -Quiet
    if ($hasToken) {
        Write-Host " Token    : Found BRIDGE_TOKEN in .env (copy it into the Web UI Settings drawer)."
    } else {
        Write-Host " Token    : BRIDGE_TOKEN will be auto-generated into .env on startup."
    }
} else {
    Write-Host " Token    : .env not found yet; Bridge server will auto-generate BRIDGE_TOKEN into .env on first run."
}
Write-Host "============================================================"

Set-Location -LiteralPath $RepoRoot
& $PythonExe -m uvicorn backend.bridge_server:app --host $BindHost --port $Port
