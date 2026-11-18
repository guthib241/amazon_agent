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

# 3. Settings file (secrets stay on this PC)
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env. Paste your Anthropic API key after LLM_API_KEY= and save." -ForegroundColor Yellow
    Start-Process notepad.exe ".env"
}

& ".venv\Scripts\python.exe" -m amazon_agent doctor
Write-Host ""
Write-Host "Next:"
Write-Host "  1. Put your key in .env (LLM_API_KEY=...) and save. Check it: agent.bat doctor --ping"
Write-Host "  2. Add a product:      agent.bat new"
Write-Host "  3. Schedule nightly:   scripts\install_windows_task.bat"
