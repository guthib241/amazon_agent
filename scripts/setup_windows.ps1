# One-time setup on the seller's Windows PC.
# Easiest: double-click scripts\setup_windows.bat
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
Write-Host "amazon_agent setup in $repo"

function Test-Python([string]$exe, [string[]]$extra) {
    try {
        $out = & $exe @extra -c "import sys; print(int(sys.version_info >= (3, 11)))" 2>$null
        return ($out -eq "1")
    } catch { return $false }
}

# 1. Find Python 3.11+ (the 'py' launcher comes with the python.org installer)
$pyExe = $null; $pyArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    foreach ($v in @("-3.13", "-3.12", "-3.11")) {
        if (Test-Python "py" @($v)) { $pyExe = "py"; $pyArgs = @($v); break }
    }
}
if (-not $pyExe -and (Get-Command python -ErrorAction SilentlyContinue)) {
    if (Test-Python "python" @()) { $pyExe = "python"; $pyArgs = @() }
}
if (-not $pyExe) {
    Write-Host "Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this again." -ForegroundColor Red
    exit 1
}
Write-Host "Using: $pyExe $pyArgs"

# 2. Private Python environment for the agent
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & $pyExe @pyArgs -m venv .venv
}
& ".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet
Write-Host "Packages installed."

# 3. Settings file for advanced options (the API key itself is entered in the app and kept in
#    Windows Credential Manager, not in this file)
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
}

& ".venv\Scripts\python.exe" -m amazon_agent doctor
Write-Host ""
Write-Host "Next: double-click 'Start amazon_agent.bat'. Your browser opens the control panel,"
Write-Host "which asks for your Anthropic API key the first time."
