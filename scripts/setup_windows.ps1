# One-time setup on the seller's Windows PC.
# Easiest: double-click scripts\setup_windows.bat
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
Write-Host "amazon_agent setup in $repo"

function Stop-Setup([string]$message) {
    Write-Host $message -ForegroundColor Red
    exit 1
}

function Test-Python([string]$exe, [string[]]$extra) {
    # True only for a working Python 3.11 or newer. A version that isn't installed, or the Microsoft Store
    # "python" shortcut (no real Python behind it), just gives False and never stops the script.
    $ErrorActionPreference = "Continue"
    try {
        $out = & $exe @extra -c "import sys; print(int(sys.version_info >= (3, 11)))" 2>$null
        return ($LASTEXITCODE -eq 0 -and "$out".Trim() -eq "1")
    } catch { return $false }
}

# 1. Find Python 3.11+ (the 'py' launcher comes with the python.org installer).
#    "py -3" is the newest Python 3 on this PC; if that one is too old, try each version, newest first.
$pyExe = $null; $pyArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    foreach ($v in @("-3", "-3.15", "-3.14", "-3.13", "-3.12", "-3.11")) {
        if (Test-Python "py" @($v)) { $pyExe = "py"; $pyArgs = @($v); break }
    }
}
if (-not $pyExe -and (Get-Command python -ErrorAction SilentlyContinue)) {
    if (Test-Python "python" @()) { $pyExe = "python"; $pyArgs = @() }
}
if (-not $pyExe) {
    Stop-Setup "Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this again."
}
Write-Host "Using: $pyExe $pyArgs"

# 2. Private Python environment for the agent. One that no longer starts (for example because the Python it
#    was made with was uninstalled) is made again; its packages are installed again below.
$venvPy = ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    & $pyExe @pyArgs -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Python $venvPy @())) {
        Stop-Setup "Couldn't create the agent's private Python folder (.venv). Delete the .venv folder if there is one, then run this again."
    }
} elseif (-not (Test-Python $venvPy @())) {
    Write-Host "The agent's private Python folder (.venv) no longer works (the Python it was made with was probably removed). Making it again..." -ForegroundColor Yellow
    & $pyExe @pyArgs -m venv --clear .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Python $venvPy @())) {
        Stop-Setup "The agent's private Python folder (.venv) doesn't work and couldn't be made again. Close the agent if it is open, delete the .venv folder, then run this again."
    }
}
& $venvPy -m pip install --upgrade pip --quiet
if ($LASTEXITCODE -ne 0) {
    Stop-Setup "Couldn't update pip (Python's installer). Check your internet connection and close the agent if it is open, then run this again."
}
& $venvPy -m pip install -r requirements.txt --quiet
if ($LASTEXITCODE -ne 0) {
    Stop-Setup "Couldn't install the packages the agent needs. Check your internet connection and close the agent if it is open, then run this again."
}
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
