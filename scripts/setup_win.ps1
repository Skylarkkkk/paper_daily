[CmdletBinding()]
param(
    [switch]$SkipWebInstall,
    [switch]$ResetData
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

Write-Host "=== Embodied Paper Hub - Windows One-Click Setup ==="
Write-Host "Workspace: $RepoRoot"

# 1. Check Python & Node
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    throw "Python 3.11+ not found in PATH. Please install Python first: https://www.python.org/downloads/"
}
Write-Host ("[OK] Python: " + (& python --version 2>&1))

$uvCmd = Get-Command uv -ErrorAction SilentlyContinue
$venvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

# 2. Create .venv & install Python dependencies
Push-Location $RepoRoot
try {
    if ($uvCmd) {
        Write-Host "[1/4] Creating .venv and installing Python dependencies via uv..."
        if (-not (Test-Path $venvPython)) {
            & uv venv .venv
            if ($LASTEXITCODE -ne 0) { throw "uv venv failed" }
        }
        & uv pip install --python $venvPython -r requirements.txt
        if ($LASTEXITCODE -ne 0) { throw "uv pip install failed" }
    } else {
        Write-Host "[1/4] Creating .venv and installing Python dependencies via pip..."
        if (-not (Test-Path $venvPython)) {
            & python -m venv .venv
            if ($LASTEXITCODE -ne 0) { throw "python -m venv failed" }
        }
        & $venvPython -m pip install --upgrade pip
        & $venvPython -m pip install -r requirements.txt
        if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
    }

    # 3. Install frontend dependencies (use npm.cmd to avoid PowerShell ExecutionPolicy block on npm.ps1)
    if (-not $SkipWebInstall) {
        $npmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
        if (-not $npmCmd) {
            Write-Warning "npm.cmd not found. Install Node.js 20+ if you want to build/preview web/ locally."
        } else {
            Write-Host "[2/4] Installing web/ dependencies via npm.cmd..."
            Push-Location (Join-Path $RepoRoot "web")
            try {
                & npm.cmd install
                if ($LASTEXITCODE -ne 0) { throw "npm.cmd install failed" }
            } finally {
                Pop-Location
            }
        }
    }

    # 4. Initialize local config.yaml from config.example.yaml if missing
    $cfgPath = Join-Path $RepoRoot "config.yaml"
    $exampleCfg = Join-Path $RepoRoot "config.example.yaml"
    if (-not (Test-Path $cfgPath) -and (Test-Path $exampleCfg)) {
        Copy-Item $exampleCfg $cfgPath
        Write-Host "[3/4] Created local config.yaml from config.example.yaml (gitignored)."
        Write-Host "      Tip: Edit config.yaml to set your GitHub Pages origin (https://<your-username>.github.io)."
    } else {
        Write-Host "[3/4] Keeping existing local config.yaml."
    }

    # Optional: Reset historical sample data for fresh forks
    if ($ResetData) {
        Write-Host "[OPT] Resetting data/digests, data/figures, archive/, index.json, and pushed_papers.json..."
        Get-ChildItem (Join-Path $RepoRoot "data\digests") -Filter "*.json" -ErrorAction SilentlyContinue | Remove-Item -Force
        Get-ChildItem (Join-Path $RepoRoot "data\figures") -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
        Get-ChildItem (Join-Path $RepoRoot "archive") -Filter "*.md" -ErrorAction SilentlyContinue | Remove-Item -Force
        $nowIso = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
        @{ updated_at = $nowIso; total_days = 0; total_papers = 0; dates = @() } | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $RepoRoot "data\index.json") -Encoding UTF8
        @{ updated_at = $nowIso; entries = @() } | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $RepoRoot "data\pushed_papers.json") -Encoding UTF8
        Write-Host "[OK] Fresh empty data ledger initialized."
    }

    # 5. Check official local CLI (agy / gemini)
    Write-Host "[4/4] Checking official local CLI (agy / gemini)..."
    $agyFound = (Get-Command agy -ErrorAction SilentlyContinue) -or (Test-Path "$env:LOCALAPPDATA\agy\bin\agy.exe")
    $geminiFound = Get-Command gemini -ErrorAction SilentlyContinue
    if ($agyFound) {
        Write-Host "[OK] Antigravity CLI (agy) detected."
    } elseif ($geminiFound) {
        Write-Host "[OK] Gemini CLI (gemini) detected. Set cli.provider: 'gemini' in config.yaml to use it."
    } else {
        Write-Warning "Neither 'agy' nor 'gemini' CLI was detected on PATH."
        Write-Host "  Install Antigravity CLI (Windows PowerShell): irm https://antigravity.google/cli/install.ps1 | iex"
        Write-Host "  Then run 'agy' once to sign in."
    }

    Write-Host ""
    Write-Host "=== Setup Complete! Next Steps ==="
    Write-Host "  1. Start local Side Chat Bridge:  scripts\start_bridge.cmd"
    Write-Host "  2. Run a dry-run paper digest:    .venv\Scripts\python.exe scripts\daily_digest.py --dry-run --max-papers 4"
    Write-Host "  3. Enable 09:30 daily schedule:   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_schedule_win.ps1 -Time 09:30 -EnableBridgeAtLogon"
} finally {
    Pop-Location
}
