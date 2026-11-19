# amazon_agent: second half of Setup. Setup.exe copies the agent's files, then runs this script to:
#   1. find Python 3.11 or newer on this PC (or download the pinned Python from python.org, checked by its SHA-256)
#   2. make the agent's private Python folder (.venv) and install the packages in requirements.txt
#   3. make the settings file (.env) from .env.example if there is none yet
#   4. run the agent's own check (doctor)
#   5. if asked, set up the nightly run (Windows scheduled task "amazon_agent"), keeping the time of one that is
#      already set up
# Safe to run again: it repairs what is missing and keeps your data, .env and API key.
# Windows PowerShell 5.1 (built into Windows 10 and 11). No admin rights needed.
# Log: <install folder>\data\logs\install.log
#
# Exit codes: 0 = done, 10 = done but the nightly run couldn't be set up, 1 = failed (the reason is in the log).
# By hand (repair): powershell -NoProfile -ExecutionPolicy Bypass -File installer\install.ps1 -Python auto -Schedule 1
param(
    [string]$InstallDir = "",
    [ValidateSet("auto", "download")][string]$Python = "auto",
    [ValidateSet("0", "1")][string]$Schedule = "0"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"     # Invoke-WebRequest is many times faster without its progress bar
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

# Pinned Python for PCs without Python 3.11+ (python.org, 64-bit, installed for this user only).
$PinnedPythonVersion = "3.13.17"
$PinnedPythonUrl = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe"
$PinnedPythonSha256 = "5da012101ba2e17113a9a1cd901e9ce1441086f2b7ecb5de06ec94163899a190"
$PinnedPythonArgs = @("/quiet", "InstallAllUsers=0", "Include_launcher=1", "InstallLauncherAllUsers=0", "Include_test=0", "Include_doc=0", "Shortcuts=0", "PrependPath=0")
$PinnedPythonExe = Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"

$ExitWarning = 10
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$script:LogFile = $null

function Write-Log([string]$Message) {
    # One line to the screen (Setup shows it) and to the log file.
    Write-Host $Message
    if ($script:LogFile) {
        # Always 21 characters before the message (Setup cuts them off when it shows the last lines).
        $stamp = [DateTime]::Now.ToString("yyyy-MM-dd HH:mm:ss", [Globalization.CultureInfo]::InvariantCulture)
        $line = $stamp + "  " + $Message + "`r`n"
        try { [System.IO.File]::AppendAllText($script:LogFile, $line, $Utf8NoBom) } catch { }
    }
}

function Write-Wrapped([string]$Message) {
    # A long message goes into the log as lines of at most 100 characters, so Setup can show it whole.
    $line = ""
    foreach ($word in ($Message -split " ")) {
        if ($line.Length -gt 0 -and ($line.Length + 1 + $word.Length) -gt 100) {
            Write-Log $line
            $line = $word
        } elseif ($line.Length -gt 0) {
            $line = $line + " " + $word
        } else {
            $line = $word
        }
    }
    if ($line) { Write-Log $line }
}

function Stop-Install([string]$Message) {
    # The last lines of the log are what Setup shows the seller when it stops.
    Write-Log ""
    Write-Wrapped ("PROBLEM: " + $Message)
    if ($script:LogFile) { Write-Log "Setup log: $($script:LogFile)" }
    exit 1
}

function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    # Runs a program, copies everything it prints into the log, and returns its exit code (-1 if it didn't start).
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"      # a program writing to stderr is not an error by itself
    $global:LASTEXITCODE = -1
    try {
        & $Exe @Arguments 2>&1 | ForEach-Object { Write-Log ("    " + "$_") }
        $code = $LASTEXITCODE
    } catch {
        Write-Log ("    " + $_.Exception.Message)
        $code = -1
    } finally {
        $ErrorActionPreference = $old
    }
    return $code
}

function Test-Python([string]$Exe, [string[]]$Extra) {
    # True only for a working Python 3.11 or newer. A version that isn't installed, or the Microsoft Store
    # "python" shortcut (no real Python behind it), just gives False.
    # A Python from the Microsoft Store gives False too: it runs as a Store app, so Windows quietly puts the new
    # files it writes under AppData somewhere else (AppData\Local\Packages\...), and the .venv it made would not be
    # in the install folder. It shows as a process with a package name, or a home under "WindowsApps".
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $out = & $Exe @Extra -c "import sys, ctypes; k = getattr(ctypes, 'windll', None); n = ctypes.c_uint32(0); s = k.kernel32.GetCurrentPackageFullName(ctypes.byref(n), None) if k else 15700; print(int(sys.version_info >= (3, 11) and s == 15700 and 'windowsapps' not in sys.base_prefix.lower()))" 2>$null
        return ($LASTEXITCODE -eq 0 -and "$out".Trim() -eq "1")
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $old
    }
}

function Get-PythonPath([string]$Exe, [string[]]$Extra) {
    # The full path of the python.exe behind a command such as "py -3.13".
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $out = & $Exe @Extra -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and "$out".Trim()) { return "$out".Trim() }
    } catch {
    } finally {
        $ErrorActionPreference = $old
    }
    return $null
}

function Find-Python {
    # Like scripts\setup_windows.ps1: the 'py' launcher (newest first), then the usual install folders, then 'python'.
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in @("-3", "-3.15", "-3.14", "-3.13", "-3.12", "-3.11")) {
            if (Test-Python "py" @($v)) {
                $path = Get-PythonPath "py" @($v)
                if ($path) { return $path }
            }
        }
    }
    $bases = @((Join-Path $env:LOCALAPPDATA "Programs\Python"), $env:ProgramW6432, $env:ProgramFiles)
    foreach ($minor in @(15, 14, 13, 12, 11)) {
        foreach ($base in $bases) {
            if (-not $base) { continue }
            $exe = Join-Path $base ("Python3" + $minor + "\python.exe")
            if ((Test-Path -LiteralPath $exe) -and (Test-Python $exe @())) { return $exe }
        }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        if (Test-Python "python" @()) {
            $path = Get-PythonPath "python" @()
            if ($path) { return $path }
        }
    }
    return $null
}

function Install-PinnedPython {
    # Downloads the pinned Python from python.org, checks its SHA-256 and installs it for this user only.
    # Returns the path of its python.exe, or $null if it couldn't be installed.
    if (-not [Environment]::Is64BitOperatingSystem) {
        Stop-Install "This PC runs 32-bit Windows, and Setup can only download the 64-bit Python. Install Python 3.11 or newer for 32-bit Windows from https://www.python.org/downloads/windows/ yourself, then run Setup again."
    }
    $file = Join-Path $env:TEMP ("amazon_agent-python-" + $PinnedPythonVersion + "-amd64.exe")
    Write-Log "Downloading Python $PinnedPythonVersion from python.org (about 30 MB)..."
    $downloaded = $false
    for ($try = 1; $try -le 3 -and -not $downloaded; $try++) {
        try {
            if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file -Force }
            Invoke-WebRequest -Uri $PinnedPythonUrl -OutFile $file -UseBasicParsing
            $downloaded = $true
        } catch {
            Write-Log ("    Try $try of 3 didn't work: " + $_.Exception.Message)
            if ($try -lt 3) { Start-Sleep -Seconds 5 }
        }
    }
    if (-not $downloaded) {
        Stop-Install "Couldn't download Python from python.org. Check your internet connection, then run Setup again."
    }
    $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
    if ($hash -ne $PinnedPythonSha256) {
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
        Write-Log "    Expected SHA-256: $PinnedPythonSha256"
        Write-Log "    Downloaded file:  $hash"
        Stop-Install "The Python installer that was downloaded is not the expected file (its SHA-256 fingerprint doesn't match), so Setup did not run it. Run Setup again later. If this keeps happening, something on your network is changing downloads."
    }
    Write-Log "Download checked (SHA-256 matches). Installing Python $PinnedPythonVersion for your user only. This takes a minute or two..."
    $pyLog = Join-Path $script:LogDir "python_install.log"
    $arguments = $PinnedPythonArgs + @("/log", ('"' + $pyLog + '"'))
    $proc = Start-Process -FilePath $file -ArgumentList $arguments -PassThru -WindowStyle Hidden
    $null = $proc.Handle                       # keeps the exit code readable after the program ends
    if (-not $proc.WaitForExit(1200000)) {
        Stop-Install "Python's installer didn't finish within 20 minutes. Restart the PC, then run Setup again."
    }
    $code = $proc.ExitCode
    Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
    Write-Log "    Python's installer finished (code $code). Its own log: $pyLog"
    if (Test-Python $PinnedPythonExe @()) {
        if ($code -ne 0) { Write-Log "    Python works anyway, so Setup goes on." }
        return $PinnedPythonExe
    }
    return $null
}

function New-Venv([string]$BasePy, [string]$VenvDir, [bool]$Clear) {
    # Makes the .venv folder with this Python. True only when the new .venv works from here.
    $venvArgs = @("-m", "venv", $VenvDir)
    if ($Clear) { $venvArgs = @("-m", "venv", "--clear", $VenvDir) }
    $code = Invoke-Native $BasePy $venvArgs
    if ($code -ne 0) { return $false }
    return (Test-Python (Join-Path $VenvDir "Scripts\python.exe") @())
}

function Get-NightlyTime {
    # The time of the nightly run that is set up now, e.g. "23:15" (chosen in the app: Settings > Schedule),
    # or "" when there is no nightly run (or its time can't be read).
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $task = Get-ScheduledTask -TaskName "amazon_agent" -ErrorAction Stop
        foreach ($trigger in @($task.Triggers)) {
            $kind = "$($trigger.CimClass.CimClassName)"
            if ($kind -eq "MSFT_TaskDailyTrigger" -and "$($trigger.StartBoundary)" -match 'T([01]\d|2[0-3]):([0-5]\d)') {
                return ($Matches[1] + ":" + $Matches[2])
            }
        }
    } catch {
    } finally {
        $ErrorActionPreference = $old
    }
    return ""
}

function Get-VenvHome([string]$VenvDir) {
    # The folder of the Python a .venv was made with ("home = ..." in pyvenv.cfg).
    $cfg = Join-Path $VenvDir "pyvenv.cfg"
    if (-not (Test-Path -LiteralPath $cfg)) { return "" }
    foreach ($line in (Get-Content -LiteralPath $cfg)) {
        if ($line -match '^\s*home\s*=\s*(.+?)\s*$') { return $Matches[1] }
    }
    return ""
}

function Install-Agent {
    if (-not $InstallDir) { $InstallDir = Split-Path -Parent $PSScriptRoot }
    $InstallDir = $InstallDir.TrimEnd("\")
    if (-not (Test-Path -LiteralPath (Join-Path $InstallDir "amazon_agent\__main__.py"))) {
        Write-Host "The agent's files were not found in $InstallDir. Run Setup again." -ForegroundColor Red
        exit 1
    }
    $script:LogDir = Join-Path $InstallDir "data\logs"
    [System.IO.Directory]::CreateDirectory($script:LogDir) | Out-Null
    $script:LogFile = Join-Path $script:LogDir "install.log"
    if ((Test-Path -LiteralPath $script:LogFile) -and (Get-Item -LiteralPath $script:LogFile).Length -gt 2MB) {
        Move-Item -LiteralPath $script:LogFile -Destination ($script:LogFile + ".old") -Force
    }
    Set-Location -LiteralPath $InstallDir
    [Environment]::CurrentDirectory = $InstallDir
    $env:PYTHONIOENCODING = "utf-8"
    try { [Console]::OutputEncoding = $Utf8NoBom } catch { }     # reads what Python prints (utf-8) correctly

    $version = "?"
    $init = Get-Content -LiteralPath (Join-Path $InstallDir "amazon_agent\__init__.py") -Raw
    if ($init -match '__version__\s*=\s*"([^"]+)"') { $version = $Matches[1] }
    Write-Log "=== Setting up amazon_agent $version in $InstallDir"
    Write-Log ("    Windows " + [Environment]::OSVersion.Version + ", PowerShell " + $PSVersionTable.PSVersion + ", options: -Python $Python -Schedule $Schedule")

    # 1. Python 3.11 or newer
    Write-Log "Step 1 of 5: Python"
    $basePy = $null
    if ($Python -eq "download") {
        Write-Log "Installing the Python that Setup brings (you chose /PYTHON=download)."
        $basePy = Install-PinnedPython
        if (-not $basePy) {
            Write-Log "    That didn't work. Looking for another Python 3.11 or newer on this PC instead..."
            $basePy = Find-Python
        }
    } else {
        $basePy = Find-Python
        if ($basePy) {
            Write-Log "Found Python: $basePy"
        } else {
            Write-Log "No Python 3.11 or newer that Setup can use was found on this PC (a Python from the Microsoft Store can't be used)."
            $basePy = Install-PinnedPython
        }
    }
    if (-not $basePy) {
        Stop-Install "Python couldn't be installed. Restart the PC and run Setup again. If it still doesn't work, install Python 3.11 or newer from https://www.python.org/downloads/ yourself, then run Setup again."
    }
    Write-Log "Using Python: $basePy"

    # 2. The agent's private Python folder (.venv) and its packages
    Write-Log "Step 2 of 5: the agent's private Python folder (.venv) and its packages"
    $venvDir = Join-Path $InstallDir ".venv"
    $venvPy = Join-Path $venvDir "Scripts\python.exe"
    $venvPyw = Join-Path $venvDir "Scripts\pythonw.exe"
    $remake = $false
    if (Test-Path -LiteralPath $venvPy) {
        if (-not (Test-Python $venvPy @())) {
            Write-Log "The .venv folder no longer works (the Python it was made with was probably removed). Making it again..."
            $remake = $true
        } elseif ($Python -eq "download" -and $basePy -eq $PinnedPythonExe) {
            $venvHome = Get-VenvHome $venvDir
            if ($venvHome.TrimEnd("\") -ne (Split-Path -Parent $PinnedPythonExe)) {
                Write-Log "Making the .venv folder again with the Python that Setup brings..."
                $remake = $true
            }
        }
    }
    $venvOk = $true
    if (-not (Test-Path -LiteralPath $venvPy)) {
        Write-Log "Making the .venv folder..."
        $venvOk = New-Venv $basePy $venvDir $false
    } elseif ($remake) {
        $venvOk = New-Venv $basePy $venvDir $true
    }
    if (-not $venvOk -and $Python -eq "auto" -and $basePy -ne $PinnedPythonExe) {
        # The Python found on this PC couldn't make a working .venv here: use the one Setup brings instead.
        Write-Log "The .venv folder couldn't be made with $basePy. Trying again with the Python that Setup brings..."
        $pinned = Install-PinnedPython
        if ($pinned) {
            $basePy = $pinned
            Write-Log "Using Python: $basePy"
            $venvOk = New-Venv $basePy $venvDir $true
        }
    }
    if (-not $venvOk) {
        Stop-Install "Couldn't make the agent's private Python folder (.venv). Close amazon_agent if it is open, delete the .venv folder in $InstallDir if there is one, then run Setup again."
    }
    $pipQuiet = @("--disable-pip-version-check", "--no-input", "--progress-bar", "off")
    Write-Log "Updating pip (Python's package installer)..."
    $code = Invoke-Native $venvPy (@("-m", "pip", "install", "--upgrade", "pip") + $pipQuiet)
    if ($code -ne 0) {
        Write-Log "    pip couldn't be updated (code $code). Setup goes on with the pip it has."
    }
    Write-Log "Installing the packages the agent needs. This can take a few minutes..."
    $code = Invoke-Native $venvPy (@("-m", "pip", "install", "-r", (Join-Path $InstallDir "requirements.txt")) + $pipQuiet)
    if ($code -ne 0) {
        Stop-Install "Couldn't install the packages the agent needs. Check your internet connection and close amazon_agent if it is open, then run Setup again."
    }
    $code = Invoke-Native $venvPy @("-c", "import amazon_agent.cli, anthropic, yaml, openpyxl, keyring, httpx, dotenv; print('The agent and its packages load.')")
    if ($code -ne 0 -or -not (Test-Path -LiteralPath $venvPyw)) {
        Stop-Install "The agent's packages didn't install correctly. Delete the .venv folder in $InstallDir, then run Setup again."
    }

    # 3. Settings file for advanced options. The API key itself is entered in the app and kept in
    #    Windows Credential Manager, never in this file.
    Write-Log "Step 3 of 5: settings file (.env)"
    $envFile = Join-Path $InstallDir ".env"
    if (Test-Path -LiteralPath $envFile) {
        Write-Log "Your settings file (.env) is kept as it is."
    } else {
        Copy-Item -LiteralPath (Join-Path $InstallDir ".env.example") -Destination $envFile
        Write-Log "Made the settings file (.env) from .env.example."
    }

    # 4. The agent's own check. Its findings are shown but never stop Setup (no API key yet is normal).
    Write-Log "Step 4 of 5: checking the setup (agent.bat doctor)"
    $code = Invoke-Native $venvPy @("-m", "amazon_agent", "doctor")
    if ($code -ne 0) {
        Write-Log "    The check found something to look at (code $code, see the lines above). Setup goes on."
    }

    # 5. Nightly run
    #    A nightly run that is already set up keeps the time chosen in the app (Settings > Schedule).
    #    -Schedule 0 never removes one (Setup itself turns it off only when the seller unticks the box).
    $result = 0
    $nightlyTime = Get-NightlyTime
    if ($Schedule -eq "1") {
        Write-Log "Step 5 of 5: setting up the nightly run (Windows scheduled task 'amazon_agent')"
        $powershell = Join-Path $PSHOME "powershell.exe"
        $task = Join-Path $InstallDir "scripts\install_windows_task.ps1"
        $taskArgs = @("-NoProfile", "-NonInteractive", "-InputFormat", "None", "-ExecutionPolicy", "Bypass", "-File", $task)
        if ($nightlyTime) {
            Write-Log "    It was already set up: keeping your time ($nightlyTime)."
            $taskArgs = $taskArgs + @("-Time", $nightlyTime)
        }
        $code = Invoke-Native $powershell $taskArgs
        if ($code -ne 0) {
            Write-Log "NOTE: the nightly run couldn't be set up (code $code). Everything else is installed. You can turn it on later in the app: Settings > Schedule."
            $result = $ExitWarning
        }
    } elseif ($nightlyTime) {
        Write-Log "Step 5 of 5: the nightly run you set up earlier ($nightlyTime) is left as it is."
    } else {
        Write-Log "Step 5 of 5: nightly run not chosen (you can turn it on later in the app: Settings > Schedule)."
    }

    Write-Log "amazon_agent $version is installed."
    exit $result
}

try {
    Install-Agent
} catch {
    Stop-Install ("Something unexpected went wrong: " + $_.Exception.Message + " Run Setup again; if it happens again, send the setup log to whoever helps you with amazon_agent.")
}
