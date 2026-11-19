# amazon_agent: smoke test for the Windows Setup, run by .github/workflows/windows.yml on a GitHub Windows runner
# (a throw-away PC), because nothing Windows-specific can be tested on Linux.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File installer\ci_smoke_test.ps1 -Setup <Setup.exe> -Python auto
#
# With the real Setup.exe, for the current Windows user, it checks:
#   1. a bad switch is refused (exit code 2) and nothing is installed
#   2. a silent install: /S /SCHEDULE=1 /NOLAUNCH /PYTHON=<auto|download>
#   3. the installed files, shortcuts, Settings > Apps entry, nightly scheduled task and which Python .venv uses
#   4. "amazon_agent doctor" works, and the nightly task runs once and finishes cleanly (if Windows on the runner
#      won't start the task at all, that is a note, not a failure: the agent never ran, so there is nothing to judge)
#   5. "app --no-window" starts the control panel, its link answers, "app --stop" closes it
#   6. the desktop shortcut's command (pythonw.exe launch_app.pyw) opens the control panel in an app window
#   7. an update (Setup again, over the top, with the control panel open) keeps products, .env and edited templates
#   8. "uninstall.exe /S /KEEPDATA=1" removes the program, shortcuts, registry entry and task, and keeps data\ and .env
#
# It changes the PC (installs, uninstalls, may install Python, closes Edge and Chrome), so it refuses to start where
# amazon_agent is installed already. Windows PowerShell 5.1 (built into Windows 10 and 11).
# Exit code: 0 = every check passed, 1 = at least one check failed (all failures are listed at the end).
param(
    [Parameter(Mandatory = $true)][string]$Setup,
    [ValidateSet("auto", "download")][string]$Python = "auto"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

# Paths from the installer contract ([I-1], [I-2], [I-5], [I-6]).
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$InstDir = Join-Path $env:LOCALAPPDATA "Programs\amazon_agent"
$VenvPy = Join-Path $InstDir ".venv\Scripts\python.exe"
$VenvPyw = Join-Path $InstDir ".venv\Scripts\pythonw.exe"
$DataDir = Join-Path $InstDir "data"
$SessionFile = Join-Path $DataDir "state\ui_session.json"
$LogsDir = Join-Path $DataDir "logs"
$InstallLog = Join-Path $LogsDir "install.log"
$UninstKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\amazon_agent"
$TaskName = "amazon_agent"
$Schtasks = Join-Path $env:SystemRoot "System32\schtasks.exe"
$StartMenuDir = [Environment]::GetFolderPath("Programs")
$DesktopDir = [Environment]::GetFolderPath("DesktopDirectory")
$AppShortcuts = @((Join-Path $StartMenuDir "amazon_agent.lnk"), (Join-Path $DesktopDir "amazon_agent.lnk"))
$CommandShortcut = Join-Path $StartMenuDir "amazon_agent (command window).lnk"
$UrlPattern = 'http://127\.0\.0\.1:([0-9]{1,5})/\?t=([A-Za-z0-9_\-]{16,128})'
$Marker = "ci-marker-" + [Guid]::NewGuid().ToString("N")

# Results Task Scheduler gives when it couldn't start the program at all. The agent never ran then, so it is a limit
# of the PC (on a CI runner: no logged-on desktop session), not a fault of the agent. Keys: "0x" + 8 hex digits.
$LaunchRefusals = @{
    "0x800704DD" = "the user isn't logged on, and the task runs only while they are"
    "0x800710E0" = "Windows refused to start it (no logged-on session, or a condition of the task wasn't met)"
    "0x8007052E" = "Windows couldn't log the user on for it"
    "0x80070569" = "the user isn't allowed to log on that way on this PC"
    "0x8004130F" = "the task has no account information"
}

$script:SetupExe = $Setup
$script:Passed = 0
$script:Failures = New-Object System.Collections.Generic.List[string]
$script:Notes = New-Object System.Collections.Generic.List[string]
$script:TaskOk = $false
$script:PanelOk = $false
$script:Installing = $false     # set once Setup runs for real: only then is there anything of ours to clean up
$script:ShowPythonLog = $false  # print python.org's installer log at the end even when no check failed

# ---------------------------------------------------------------- reporting
function Write-Phase([string]$Title) {
    Write-Host ""
    Write-Host ("== " + $Title) -ForegroundColor Cyan
}

function Write-Annotation([string]$Level, [string]$Text) {
    # A GitHub Actions annotation, so a failure shows on the run's summary page too.
    if ($env:GITHUB_ACTIONS -ne "true") { return }
    $escaped = $Text.Replace("%", "%25").Replace("`r", "%0D").Replace("`n", "%0A")
    Write-Host ("::" + $Level + " title=Setup.exe smoke test (Python " + $Python + ")::" + $escaped)
}

function Assert-Check([bool]$Ok, [string]$What, [string]$Detail = "") {
    if ($Ok) {
        $script:Passed++
        Write-Host ("  [PASS] " + $What)
        return
    }
    $text = $What
    if ($Detail) { $text = $What + " -- " + $Detail }
    $script:Failures.Add($text)
    Write-Host ("  [FAIL] " + $text) -ForegroundColor Red
    Write-Annotation "error" $text
}

function Assert-Required([bool]$Ok, [string]$What, [string]$Detail = "") {
    # Like Assert-Check, but the checks after this one make no sense without it: stop here.
    $before = $script:Failures.Count
    Assert-Check $Ok $What $Detail
    if ($script:Failures.Count -gt $before) { throw ("STOP: " + $What) }
}

function Write-Note([string]$Text) {
    # Worth knowing, but not a failure (for example a limit of the CI runner).
    $script:Notes.Add($Text)
    Write-Host ("  [NOTE] " + $Text) -ForegroundColor Yellow
    Write-Annotation "warning" $Text
}

# ---------------------------------------------------------------- small helpers
function Test-Contains([string]$Text, [string]$Part) {
    if (-not $Text -or -not $Part) { return $false }
    return ($Text.IndexOf($Part, [System.StringComparison]::OrdinalIgnoreCase) -ge 0)
}

function Read-Text([string]$Path) {
    # The whole file, or "" if it isn't there. Opened so that a program still writing it doesn't stop us.
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return "" }
    try {
        $stream = New-Object System.IO.FileStream($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]"ReadWrite, Delete")
        $reader = New-Object System.IO.StreamReader($stream, $Utf8NoBom, $true)
        try { return $reader.ReadToEnd() } finally { $reader.Close() }
    } catch {
        return ""
    }
}

function Wait-Until([scriptblock]$Condition, [int]$Seconds) {
    $deadline = [DateTime]::UtcNow.AddSeconds($Seconds)
    while ($true) {
        if (& $Condition) { return $true }
        if ([DateTime]::UtcNow -ge $deadline) { return $false }
        Start-Sleep -Milliseconds 500
    }
}

function Test-ProcessAlive($Id) {
    if ($null -eq $Id) { return $false }
    return [bool](Get-Process -Id ([int]$Id) -ErrorAction SilentlyContinue)
}

function Find-Url([string]$Text) {
    $m = [regex]::Match("" + $Text, $UrlPattern)
    if ($m.Success) { return $m.Value }
    return ""
}

function Read-Session {
    # data\state\ui_session.json ([I-2]), or $null.
    $text = Read-Text $SessionFile
    if (-not $text) { return $null }
    try { return ($text | ConvertFrom-Json) } catch { return $null }
}

function Get-VenvHome {
    # The folder of the Python that .venv was made with ("home = ..." in pyvenv.cfg).
    foreach ($line in ((Read-Text (Join-Path $InstDir ".venv\pyvenv.cfg")) -split "`r?`n")) {
        $m = [regex]::Match($line, '^\s*home\s*=\s*(.+?)\s*$')
        if ($m.Success) { return $m.Groups[1].Value.TrimEnd("\") }
    }
    return ""
}

function Get-PinnedPythonVersion {
    # Read from the installed install.ps1, so the pin lives in one place ([I-8]).
    $m = [regex]::Match((Read-Text (Join-Path $InstDir "installer\install.ps1")), '(?m)^\$PinnedPythonVersion\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"')
    if ($m.Success) { return $m.Groups[1].Value }
    return ""
}

function Get-PinnedPythonExe([string]$Version) {
    $parts = $Version.Split(".")
    return (Join-Path $env:LOCALAPPDATA ("Programs\Python\Python" + $parts[0] + $parts[1] + "\python.exe"))
}

function Clear-AgentEnvironment([System.Diagnostics.ProcessStartInfo]$Info) {
    # The seller's PC has none of these; a CI runner might.
    foreach ($name in @("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "AMAZON_AGENT_DATA_DIR", "AMAZON_AGENT_RUN_MODE")) {
        if ($Info.EnvironmentVariables.ContainsKey($name)) { $Info.EnvironmentVariables.Remove($name) }
    }
}

function ConvertTo-ArgumentString([string[]]$Arguments) {
    $parts = @()
    foreach ($a in $Arguments) {
        if ($a -eq "") {
            $parts += '""'
        } elseif ($a -notmatch '[\s"]') {
            $parts += $a
        } else {
            $quoted = ($a -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1'
            $parts += ('"' + $quoted + '"')
        }
    }
    return ($parts -join " ")
}

function Format-Result($Result) {
    if ($Result.TimedOut) { return "it didn't finish in time and was stopped" }
    if ($null -eq $Result.Code) { return ("it didn't start: " + $Result.Err) }
    return ("exit code " + $Result.Code)
}

function Invoke-Captured([string]$Exe, [string[]]$Arguments, [string]$WorkDir, [int]$TimeoutSec = 120) {
    # Runs a console program, waits at most $TimeoutSec, prints and returns what it wrote: Code, Out, Err, TimedOut.
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.Arguments = ConvertTo-ArgumentString $Arguments
    $psi.WorkingDirectory = $WorkDir
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = $Utf8NoBom
    $psi.StandardErrorEncoding = $Utf8NoBom
    Clear-AgentEnvironment $psi
    $psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"
    $result = New-Object PSObject -Property @{ Code = $null; Out = ""; Err = ""; TimedOut = $false }
    Write-Host ("  > " + $Exe + " " + $psi.Arguments)
    try {
        $proc = [System.Diagnostics.Process]::Start($psi)
    } catch {
        $result.Err = $_.Exception.Message
        Write-Host ("    could not start it: " + $result.Err)
        return $result
    }
    $proc.StandardInput.Close()
    $outTask = $proc.StandardOutput.ReadToEndAsync()
    $errTask = $proc.StandardError.ReadToEndAsync()
    if ($proc.WaitForExit($TimeoutSec * 1000)) {
        $result.Code = $proc.ExitCode
    } else {
        $result.TimedOut = $true
        try { $proc.Kill() } catch { }
    }
    if ($outTask.Wait(15000)) { $result.Out = $outTask.Result }
    if ($errTask.Wait(15000)) { $result.Err = $errTask.Result }
    foreach ($line in ($result.Out -split "`r?`n")) { if ($line) { Write-Host ("    " + $line) } }
    foreach ($line in ($result.Err -split "`r?`n")) { if ($line) { Write-Host ("    (stderr) " + $line) } }
    Write-Host ("    (" + (Format-Result $result) + ")")
    return $result
}

function Invoke-Program([string]$Exe, [string]$ArgumentString, [string]$WorkDir, [int]$TimeoutSec) {
    # Runs a windowed program (Setup, the uninstaller, pythonw) and returns its exit code, or $null if it didn't
    # finish within $TimeoutSec (it is stopped then). Its output isn't captured: it has no console.
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.Arguments = $ArgumentString
    $psi.WorkingDirectory = $WorkDir
    $psi.UseShellExecute = $false
    Clear-AgentEnvironment $psi
    Write-Host ("  > " + $Exe + " " + $ArgumentString)
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $proc = [System.Diagnostics.Process]::Start($psi)
    } catch {
        Write-Host ("    could not start it: " + $_.Exception.Message)
        return $null
    }
    if (-not $proc.WaitForExit($TimeoutSec * 1000)) {
        try { $proc.Kill() } catch { }
        Write-Host ("    still running after " + $TimeoutSec + " seconds: stopped")
        return $null
    }
    Write-Host ("    finished in {0:N0} seconds, exit code {1}" -f $watch.Elapsed.TotalSeconds, $proc.ExitCode)
    return $proc.ExitCode
}

function Invoke-Http([string]$Uri, $Session) {
    # Status (0 = no answer), Server header, Body and Error of a GET to the control panel.
    $out = New-Object PSObject -Property @{ Status = 0; Server = ""; Body = ""; Error = "" }
    try {
        if ($Session) {
            $resp = Invoke-WebRequest -Uri $Uri -WebSession $Session -UseBasicParsing -TimeoutSec 30 -MaximumRedirection 5
        } else {
            $resp = Invoke-WebRequest -Uri $Uri -UseBasicParsing -TimeoutSec 30 -MaximumRedirection 5
        }
        $out.Status = [int]$resp.StatusCode
        $out.Server = "" + $resp.Headers["Server"]
        if ($resp.Content -is [byte[]]) { $out.Body = $Utf8NoBom.GetString($resp.Content) } else { $out.Body = "" + $resp.Content }
    } catch {
        $err = $_
        $out.Error = $err.Exception.Message
        try {
            if ($err.Exception.Response) { $out.Status = [int]$err.Exception.Response.StatusCode }
        } catch { }
    }
    return $out
}

function Find-AppWindowProcess([int]$Port) {
    # The Edge or Chrome process the launcher started in app mode for this control panel ([I-1]), or $null.
    $needle = "--app=http://127.0.0.1:" + $Port + "/"
    foreach ($p in @(Get-CimInstance -ClassName Win32_Process -Filter "Name = 'msedge.exe' OR Name = 'chrome.exe'" -ErrorAction SilentlyContinue)) {
        if (Test-Contains $p.CommandLine $needle) { return $p }
    }
    return $null
}

function Close-Browsers {
    # Only on a throw-away CI machine: Edge and Chrome hand a new window to a running copy, so start clean.
    foreach ($name in @("msedge", "chrome")) {
        Get-Process -Name $name -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    }
}

function Invoke-Agent([string[]]$Arguments, [int]$TimeoutSec = 120) {
    # "<install folder>\.venv\Scripts\python.exe -m amazon_agent ..." in the install folder, as the shortcut and the
    # scheduled task run it.
    return (Invoke-Captured $VenvPy (@("-m", "amazon_agent") + $Arguments) $InstDir $TimeoutSec)
}

function Test-Doctor([string]$When) {
    $d = Invoke-Agent @("doctor") 120
    Assert-Check ($d.Code -eq 0 -or $d.Code -eq 1) ("'amazon_agent doctor' " + $When + " finishes (exit code 0 or 1)") (Format-Result $d)
    Assert-Check (-not (Test-Contains ($d.Out + $d.Err) "Traceback (most recent call last)")) ("'amazon_agent doctor' " + $When + " doesn't crash (no Python traceback)")
}

function Test-TaskThere {
    $q = Invoke-Captured $Schtasks @("/Query", "/TN", $TaskName) $env:TEMP 60
    return ($q.Code -eq 0)
}

function Get-AgentTrace {
    # What a run of the agent leaves behind: data\reports\STATUS.md (written at the end of every run) and
    # data\logs\agent.log (where an error lands, even one before the run starts). "" = not there.
    $trace = New-Object PSObject -Property @{ Status = ""; Log = "" }
    $status = Join-Path $DataDir "reports\STATUS.md"
    $log = Join-Path $LogsDir "agent.log"
    if (Test-Path -LiteralPath $status -PathType Leaf) {
        $item = Get-Item -LiteralPath $status
        $trace.Status = "" + $item.LastWriteTimeUtc.Ticks + "/" + $item.Length
    }
    if (Test-Path -LiteralPath $log -PathType Leaf) {
        $item = Get-Item -LiteralPath $log
        $trace.Log = "" + $item.LastWriteTimeUtc.Ticks + "/" + $item.Length
    }
    return $trace
}

function Get-AllUsersPython([string]$Minor) {
    # python.org's 64-bit Python <Minor> installed for all users on this PC (a GitHub runner has one in its tool
    # cache), as text; "" if there is none. python.org's installer won't add the same Python for one user next to it.
    $found = @()
    $key = "HKLM:\SOFTWARE\Python\PythonCore\" + $Minor + "\InstallPath"
    if (Test-Path -LiteralPath $key) {
        $found += ("Python " + $Minor + " in " + (Get-Item -LiteralPath $key).GetValue(""))
    }
    foreach ($view in @("HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall")) {
        foreach ($k in @(Get-ChildItem -LiteralPath $view -ErrorAction SilentlyContinue)) {
            $name = "" + $k.GetValue("DisplayName")
            if ($k.GetValue("BundleUpgradeCode") -and $name.StartsWith("Python " + $Minor + ".") -and $name.EndsWith("(64-bit)")) {
                $found += $name
            }
        }
    }
    return ($found -join "; ")
}

function Find-Line([string]$Text, [string[]]$Parts) {
    # The first line of $Text that contains one of $Parts (trimmed, at most 300 characters), or "".
    foreach ($line in ($Text -split "`r?`n")) {
        foreach ($part in $Parts) {
            if (Test-Contains $line $part) {
                $line = $line.Trim()
                if ($line.Length -gt 300) { $line = $line.Substring(0, 300) + "..." }
                return $line
            }
        }
    }
    return ""
}

# ---------------------------------------------------------------- the phases
function Test-Preflight {
    Write-Phase "Before installing"
    Write-Host ("  Windows " + [Environment]::OSVersion.Version + ", PowerShell " + $PSVersionTable.PSVersion + ", user " + $env:USERNAME + ", Python mode: " + $Python)
    Assert-Required (Test-Path -LiteralPath $script:SetupExe -PathType Leaf) "the Setup file is there" $script:SetupExe
    $script:SetupExe = (Resolve-Path -LiteralPath $script:SetupExe).ProviderPath
    $size = [math]::Round((Get-Item -LiteralPath $script:SetupExe).Length / 1MB, 1)
    $hash = (Get-FileHash -LiteralPath $script:SetupExe -Algorithm SHA256).Hash
    Write-Host ("  Setup: " + $script:SetupExe + " (" + $size + " MB, SHA-256 " + $hash + ")")
    Write-Host ("  Install folder: " + $InstDir)
    Assert-Required (-not (Test-Path -LiteralPath (Join-Path $InstDir "amazon_agent"))) "amazon_agent isn't installed on this PC yet (this test installs and uninstalls it)" ("found " + $InstDir + "; run this test on a throw-away PC only")
    Assert-Required (-not (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)) "there is no scheduled task 'amazon_agent' yet" "run this test on a throw-away PC only"
}

function Test-BadSwitch {
    Write-Phase "Setup refuses a bad switch"
    $code = Invoke-Program $script:SetupExe "/S /PYTHON=sometimes" $env:TEMP 120
    Assert-Check ($code -eq 2) "'Setup /S /PYTHON=sometimes' stops with exit code 2" ("exit code '" + $code + "'")
    Assert-Check (-not (Test-Path -LiteralPath (Join-Path $InstDir "amazon_agent"))) "... and installs nothing" $InstDir
}

function Install-Agent {
    Write-Phase ("Install: Setup /S /SCHEDULE=1 /NOLAUNCH /PYTHON=" + $Python)
    $script:Installing = $true
    $code = Invoke-Program $script:SetupExe ("/S /SCHEDULE=1 /NOLAUNCH /PYTHON=" + $Python) $env:TEMP 1200
    Assert-Required ($code -eq 0) "Setup finished with exit code 0" ("exit code '" + $code + "' (2 = Setup stopped; the reason is at the end of install.log, shown below; none = it didn't finish within 20 minutes)")
}

function Test-InstalledFiles {
    Write-Phase "Installed files"
    foreach ($dir in @("amazon_agent", "amazon_agent\ui\static", "scripts", "docs", "installer", "config", "data\templates", ".venv")) {
        Assert-Check (Test-Path -LiteralPath (Join-Path $InstDir $dir) -PathType Container) ("folder " + $dir)
    }
    $files = @("amazon_agent\__main__.py", "amazon_agent\ui\static\index.html", "launch_app.pyw", "amazon_agent.ico",
        "uninstall.exe", ".env", ".env.example", "agent.bat", "Start amazon_agent.bat", "README.md", "requirements.txt",
        "pyproject.toml", "installer\install.ps1", "config\store_overrides.example.yaml", "data\templates\product_card.yaml",
        ".venv\Scripts\pythonw.exe", "data\logs\install.log")
    foreach ($file in $files) {
        Assert-Check (Test-Path -LiteralPath (Join-Path $InstDir $file) -PathType Leaf) ("file " + $file)
    }
    Assert-Required (Test-Path -LiteralPath $VenvPy -PathType Leaf) "file .venv\Scripts\python.exe (the agent's private Python)"
    foreach ($absent in @("tests", ".git", "dist", "installer\amazon_agent.nsi", "installer\build.sh", "installer\ci_smoke_test.ps1")) {
        Assert-Check (-not (Test-Path -LiteralPath (Join-Path $InstDir $absent))) ("not installed: " + $absent)
    }
}

function Test-Shortcuts {
    Write-Phase "Shortcuts"
    $shell = $null
    try { $shell = New-Object -ComObject WScript.Shell } catch { Write-Host ("  (can't read shortcuts: " + $_.Exception.Message + ")") }
    foreach ($lnk in $AppShortcuts) {
        $there = Test-Path -LiteralPath $lnk -PathType Leaf
        Assert-Check $there ("shortcut " + $lnk)
        if ($there -and $shell) {
            $s = $shell.CreateShortcut($lnk)
            Assert-Check ($s.TargetPath -eq $VenvPyw) "  it starts the agent's pythonw.exe" ("it starts '" + $s.TargetPath + "'")
            Assert-Check (Test-Contains $s.Arguments (Join-Path $InstDir "launch_app.pyw")) "  with launch_app.pyw" ("arguments: " + $s.Arguments)
            Assert-Check (("" + $s.WorkingDirectory).TrimEnd("\") -eq $InstDir) "  in the install folder" ("working folder: " + $s.WorkingDirectory)
        }
    }
    Assert-Check (Test-Path -LiteralPath $CommandShortcut -PathType Leaf) ("shortcut " + $CommandShortcut)
}

function Test-UninstallEntry {
    Write-Phase "Settings > Apps entry"
    $there = Test-Path -LiteralPath $UninstKey
    Assert-Check $there ("registry key " + $UninstKey)
    if ($there) {
        $props = Get-ItemProperty -LiteralPath $UninstKey
        Assert-Check (("" + $props.InstallLocation).TrimEnd("\") -eq $InstDir) "InstallLocation is the install folder" ("InstallLocation: " + $props.InstallLocation)
        Assert-Check (Test-Contains $props.UninstallString (Join-Path $InstDir "uninstall.exe")) "UninstallString runs uninstall.exe" ("UninstallString: " + $props.UninstallString)
        Assert-Check ([bool]("" + $props.DisplayVersion)) "DisplayVersion is set" ("DisplayVersion: '" + $props.DisplayVersion + "'")
        Write-Host ("  " + $props.DisplayName + " " + $props.DisplayVersion)
    }
}

function Test-ScheduledTask {
    Write-Phase "Nightly scheduled task (/SCHEDULE=1)"
    $script:TaskOk = Test-TaskThere
    Assert-Check $script:TaskOk "'schtasks /Query /TN amazon_agent' finds the nightly task" "Setup didn't register it. install.log (below) has the reason from scripts\install_windows_task.ps1: it can be a limit of this CI runner or a real problem, so read it."
    if (-not $script:TaskOk) { return }
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    $action = $null
    if ($task) { $action = @($task.Actions)[0] }
    if (-not $action) {
        Assert-Check $false "Get-ScheduledTask shows what the task runs"
        return
    }
    Assert-Check ($action.Execute -eq $VenvPyw) "the task starts the agent's pythonw.exe" ("it starts '" + $action.Execute + "'")
    Assert-Check (Test-Contains $action.Arguments "-m amazon_agent run --all --unattended") "the task runs 'amazon_agent run --all --unattended'" ("arguments: " + $action.Arguments)
    Assert-Check (("" + $action.WorkingDirectory).TrimEnd("\") -eq $InstDir) "the task runs in the install folder" ("working folder: " + $action.WorkingDirectory)
}

function Test-PythonChoice {
    Write-Phase ("Python (/PYTHON=" + $Python + ")")
    $info = Invoke-Captured $VenvPy @("-c", "import sys; print(sys.version)") $InstDir 60
    Assert-Check ($info.Code -eq 0) "the agent's Python (.venv) starts" (Format-Result $info)
    $venvHome = Get-VenvHome
    Write-Host ("  .venv was made with the Python in: " + $venvHome)
    $pinned = Get-PinnedPythonVersion
    Assert-Check ($pinned -ne "") "installer\install.ps1 names its pinned Python version (`$PinnedPythonVersion)"
    if (-not $pinned) { return }
    $pinnedExe = Get-PinnedPythonExe $pinned
    $pinnedDir = Split-Path -Parent $pinnedExe
    if ($Python -eq "download") {
        # [I-8]: downloaded, checked by its SHA-256, then run. (Setup stops before running a download that differs.)
        $log = Read-Text $InstallLog
        Assert-Check (Test-Contains $log "SHA-256 matches") ("Setup downloaded Python " + $pinned + " from python.org and its SHA-256 matched") "install.log (below) doesn't say 'SHA-256 matches'"
        $there = Test-Path -LiteralPath $pinnedExe -PathType Leaf
        $ran = [regex]::Match($log, "installer finished \(code (-?[0-9]+)\)")
        $minor = $pinned.Split(".")[0] + "." + $pinned.Split(".")[1]
        $allUsers = ""
        if (-not $there) { $allUsers = Get-AllUsersPython $minor }
        if (-not $there -and $ran.Success -and $allUsers) {
            # Not a fault of Setup: python.org's installer can't add Python <minor> for one user while the same
            # Python is installed for all users (this runner's own). The seller's PC has none when Setup downloads.
            $script:ShowPythonLog = $true
            $why = Find-Line (Read-Text (Join-Path $LogsDir "python_install.log")) @("is preventing install", "already installed", "Detected related bundle")
            if ($why) { $why = " Its log says: " + $why }
            Write-Note ("python.org's installer ran (code " + $ran.Groups[1].Value + ") but didn't add Python " + $pinned + " for this user, because this runner already has it for all users (" + $allUsers + ")." + $why + " Setup then went on with another Python on the runner, as it should. On a PC without Python " + $minor + " this doesn't happen. The workflow step 'Remove the runner's own Python' is meant to prevent this: see why it didn't.")
            Assert-Check ($venvHome -ne "") "... and Setup went on with another Python 3.11 or newer on this PC" ("pyvenv.cfg home = '" + $venvHome + "'")
            return
        }
        Assert-Check $there ("Setup installed Python " + $pinned + " from python.org for this user (" + $pinnedExe + ")") "see install.log and python_install.log below"
        if ($there) {
            $v = Invoke-Captured $pinnedExe @("-c", "import platform; print(platform.python_version())") $env:TEMP 60
            Assert-Check ($v.Out.Trim() -eq $pinned) ("that Python is version " + $pinned) ("it says '" + $v.Out.Trim() + "'")
        }
        Assert-Check ($venvHome -eq $pinnedDir) "the agent's .venv was made with that Python" ("pyvenv.cfg home = '" + $venvHome + "'")
    } else {
        Assert-Check ($venvHome -ne "" -and $venvHome -ne $pinnedDir) "Setup used the Python already on this PC instead of downloading one" ("pyvenv.cfg home = '" + $venvHome + "'")
    }
}

function Test-NightlyRun {
    Write-Phase "Nightly run, started now (schtasks /Run /TN amazon_agent)"
    if (-not $script:TaskOk) {
        Write-Note "Skipped the nightly run: the scheduled task isn't there."
        return
    }
    $before = [DateTime]::Now
    $traceBefore = Get-AgentTrace
    $r = Invoke-Captured $Schtasks @("/Run", "/TN", $TaskName) $env:TEMP 60
    if ($r.Code -ne 0) {
        Assert-Check $false "'schtasks /Run' starts the nightly task" (Format-Result $r)
        return
    }
    $sawRunning = $false
    $stillGoing = $false
    $info = $null
    $startBy = [DateTime]::Now.AddSeconds(30)
    $deadline = [DateTime]::Now.AddSeconds(180)
    while ([DateTime]::Now -lt $deadline) {
        Start-Sleep -Seconds 2
        # The time and result first, then the state: a run that starts between the two reads shows as running.
        $info = Get-ScheduledTaskInfo -TaskName $TaskName -ErrorAction SilentlyContinue
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if (-not $task -or -not $info) { break }
        $state = "" + $task.State
        if ($state -eq "Running") { $sawRunning = $true }
        $stillGoing = ($state -eq "Running" -or $state -eq "Queued" -or [long]$info.LastTaskResult -eq 267009)   # 0x00041301 = running
        if ($stillGoing) { continue }
        if ($info.LastRunTime -and $info.LastRunTime -ge $before.AddSeconds(-2)) { break }   # Windows tried it, and it is over
        if (-not $sawRunning -and [DateTime]::Now -gt $startBy) { break }                   # nothing happened
    }
    $hex = "unknown"
    if ($info) { $hex = "0x{0:X8}" -f ([long]$info.LastTaskResult -band 4294967295) }
    if ($stillGoing) { $null = Invoke-Captured $Schtasks @("/End", "/TN", $TaskName) $env:TEMP 30 }

    # Only the agent's own trace proves it ran: Windows also records a run time when it refuses to start the program.
    $traceAfter = Get-AgentTrace
    $wroteStatus = ($traceAfter.Status -ne "" -and $traceAfter.Status -ne $traceBefore.Status)
    $wroteLog = ($traceAfter.Log -ne "" -and $traceAfter.Log -ne $traceBefore.Log)
    $lastRun = "never"
    if ($info -and $info.LastRunTime) { $lastRun = "" + $info.LastRunTime }
    Write-Host ("  Task Scheduler: last run " + $lastRun + ", result " + $hex + ", seen running: " + $sawRunning + ", still going: " + $stillGoing)
    Write-Host ("  The agent wrote data\reports\STATUS.md: " + $wroteStatus + ", data\logs\agent.log changed: " + $wroteLog)
    if ($wroteStatus -or $wroteLog) {
        if ($stillGoing) {
            Assert-Check $false "the nightly run finishes (there are no products yet, so it takes seconds)" "it was still running after 3 minutes and was stopped; see data\logs\agent.log below"
            return
        }
        Assert-Check ($hex -eq "0x00000000") "the nightly run (sandboxed worker, no products yet) finished cleanly (result 0)" ("result " + $hex + "; see data\logs\agent.log below")
        Assert-Check $wroteStatus "the nightly run wrote its status file (data\reports\STATUS.md)" "the agent started (agent.log changed) but didn't finish its run; see data\logs\agent.log below"
        return
    }

    # No trace of the agent: either Windows didn't start the program (a limit of this runner), or the program
    # stopped before the agent's own code ran (a real fault: wrong program or folder in the task, broken .venv).
    $refusal = $LaunchRefusals[$hex]
    if (-not $refusal -and ($hex.StartsWith("0x000413") -or $hex.StartsWith("0x800413"))) {
        $refusal = "Task Scheduler's own code: it didn't start the program"
    }
    if (-not $refusal -and $hex -eq "unknown") { $refusal = "Windows didn't say what happened" }
    if ($stillGoing -and $sawRunning) {
        Assert-Check $false "the nightly task's program writes to data\logs\agent.log" "Windows started it, but the agent wrote nothing in 3 minutes (it was stopped); check what the task runs, above"
    } elseif ($stillGoing) {
        Write-Note ("This runner kept the nightly task waiting to start for 3 minutes (result " + $hex + "). Windows starts it only while the user is logged on, which a CI runner may not be; on the seller's PC this is normal. Not counted as a failure: the agent never ran.")
    } elseif ($refusal) {
        Write-Note ("This runner didn't start the nightly task (result " + $hex + ": " + $refusal + "). Windows starts it only while the user is logged on, which a CI runner may not be; on the seller's PC this is normal. Not counted as a failure: the agent never ran.")
    } else {
        Assert-Check $false "the nightly task starts the agent" ("Windows started the task and it ended (result " + $hex + "), but the agent wrote nothing (no data\reports\STATUS.md, nothing new in data\logs\agent.log): usually the task's program or folder is wrong, .venv is broken, or another run was still going; check what the task runs, above")
    }
}

function Test-BackgroundPanel {
    Write-Phase "Control panel in the background: app --no-window, then app --stop"
    $r = Invoke-Agent @("app", "--no-window") 120
    $url = Find-Url ($r.Out + "`n" + $r.Err)
    $script:PanelOk = ($r.Code -eq 0 -and $url -ne "")
    Assert-Check $script:PanelOk "'app --no-window' starts the control panel and prints its link" (Format-Result $r)
    if (-not $script:PanelOk) { return }
    $m = [regex]::Match($url, $UrlPattern)
    $port = [int]$m.Groups[1].Value
    $token = $m.Groups[2].Value

    Assert-Check (Wait-Until { Test-Path -LiteralPath $SessionFile -PathType Leaf } 10) "its note data\state\ui_session.json is there"
    $note = Read-Session
    Assert-Check ($null -ne $note) "the note can be read (JSON)"
    if ($note) {
        Assert-Check ($note.url -ceq $url) "the note has the same link" ("note: " + $note.url)
        Assert-Check ([int]$note.port -eq $port) "the note has the same port" ("note: " + $note.port)
        Assert-Check (Test-ProcessAlive $note.pid) "the control panel's process is running" ("process " + $note.pid)
        Assert-Check (("" + $note.root).TrimEnd("\") -eq $InstDir) "the note names the install folder" ("root: " + $note.root)
    }

    # The link answers, as the app window would open it (it forwards to the page and sets the key cookie).
    $web = New-Object Microsoft.PowerShell.Commands.WebRequestSession
    $web.Cookies.Add((New-Object System.Uri("http://127.0.0.1:" + $port + "/")), (New-Object System.Net.Cookie("agent_token", $token, "/")))
    $page = Invoke-Http $url $web
    Assert-Check ($page.Status -eq 200) "Invoke-WebRequest to the link answers 200" ("answer " + $page.Status + " " + $page.Error)
    Assert-Check (Test-Contains $page.Server "amazon_agent") "... from amazon_agent" ("Server: '" + $page.Server + "'")
    $state = Invoke-Http ("http://127.0.0.1:" + $port + "/api/state") $web
    Assert-Check ($state.Status -eq 200 -and $state.Body.TrimStart().StartsWith("{")) "GET /api/state answers with JSON" ("answer " + $state.Status + " " + $state.Error)
    $locked = Invoke-Http ("http://127.0.0.1:" + $port + "/api/state") $null
    Assert-Check ($locked.Status -eq 401) "without the link's key the control panel stays locked (401)" ("answer " + $locked.Status + " " + $locked.Error)

    $again = Invoke-Agent @("app", "--no-window") 60
    Assert-Check ($again.Code -eq 0 -and (Find-Url $again.Out) -ceq $url) "a second 'app --no-window' uses the running control panel (same link)" (Format-Result $again)

    $stop = Invoke-Agent @("app", "--stop") 60
    Assert-Check ($stop.Code -eq 0) "'app --stop' closes it (exit code 0)" (Format-Result $stop)
    Assert-Check (Wait-Until { -not (Test-Path -LiteralPath $SessionFile) } 15) "the note data\state\ui_session.json is gone within 15 seconds"
    if ($note) {
        Assert-Check (Wait-Until { -not (Test-ProcessAlive $note.pid) } 15) "the control panel's process has ended" ("process " + $note.pid)
    }
    $stop2 = Invoke-Agent @("app", "--stop") 60
    Assert-Check ($stop2.Code -eq 0) "'app --stop' when nothing is open answers 0" (Format-Result $stop2)
}

function Test-ShortcutLaunch {
    Write-Phase "Open it like the desktop shortcut: pythonw.exe launch_app.pyw"
    if (-not $script:PanelOk) {
        Write-Note "Skipped opening it like the shortcut: the control panel didn't start in the step before."
        return
    }
    Close-Browsers
    $code = Invoke-Program $VenvPyw ('"' + (Join-Path $InstDir "launch_app.pyw") + '"') $env:TEMP 120
    Assert-Check ($code -eq 0) "the shortcut's command finishes with exit code 0" ("exit code '" + $code + "' (none = it didn't finish within 2 minutes, which usually means it was showing an error message; see data\logs\agent.log)")
    $note = $null
    if (Wait-Until { Test-Path -LiteralPath $SessionFile -PathType Leaf } 15) { $note = Read-Session }
    Assert-Check ($null -ne $note) "it started the control panel (data\state\ui_session.json is there)"
    if ($note) {
        $port = [int]$note.port
        $found = Wait-Until { $null -ne (Find-AppWindowProcess $port) } 20
        $seen = @(Get-CimInstance -ClassName Win32_Process -Filter "Name = 'msedge.exe' OR Name = 'chrome.exe'" -ErrorAction SilentlyContinue | Select-Object -First 5 | ForEach-Object { $_.Name + " " + $_.CommandLine })
        Assert-Check $found "it opened the control panel in an app window (Edge or Chrome with --app=<its link>)" ("browser processes: " + ($seen -join " | "))
    }
    Close-Browsers
    $stop = Invoke-Agent @("app", "--stop") 60
    Assert-Check ($stop.Code -eq 0) "'app --stop' closes it again" (Format-Result $stop)
    Assert-Check (Wait-Until { -not (Test-Path -LiteralPath $SessionFile) } 15) "its note is gone again"
}

function Test-Update {
    Write-Phase "Update: Setup again over the top, with the control panel open"
    # The seller's own things, which an update must keep ([I-5]).
    $cardDir = Join-Path $DataDir "products\keep"
    [System.IO.Directory]::CreateDirectory($cardDir) | Out-Null
    $card = Join-Path $cardDir "product_card.yaml"
    $cardText = "# " + $Marker + " (written by installer\ci_smoke_test.ps1: an update must keep this file)`r`n"
    [System.IO.File]::WriteAllText($card, $cardText, $Utf8NoBom)
    $envFile = Join-Path $InstDir ".env"
    [System.IO.File]::AppendAllText($envFile, "`r`n# " + $Marker + "`r`n", $Utf8NoBom)
    $script:CardPath = $card
    $script:CardText = $cardText
    $script:EnvFile = $envFile
    $template = Join-Path $DataDir "templates\product_card.yaml"
    $templateEdited = Test-Path -LiteralPath $template -PathType Leaf
    if ($templateEdited) { [System.IO.File]::AppendAllText($template, "`n# " + $Marker + " (the seller's own edit)`n", $Utf8NoBom) }
    $removedTemplate = Join-Path $DataDir "templates\badge_watch.csv"
    $templateRemoved = Test-Path -LiteralPath $removedTemplate -PathType Leaf
    if ($templateRemoved) { Remove-Item -LiteralPath $removedTemplate -Force }
    Write-Host ("  Wrote " + $card + ", added a line to .env and data\templates\product_card.yaml, removed data\templates\badge_watch.csv")

    $openNote = $null
    if ($script:PanelOk) {
        $r = Invoke-Agent @("app", "--no-window") 120
        if ($r.Code -eq 0) { $openNote = Read-Session }
        Assert-Check ($null -ne $openNote) "the control panel is open before the update" (Format-Result $r)
    }

    $code = Invoke-Program $script:SetupExe "/S /SCHEDULE=1 /NOLAUNCH" $env:TEMP 900
    Assert-Check ($code -eq 0) "the update (Setup /S /SCHEDULE=1 /NOLAUNCH over the install) finished with exit code 0" ("exit code '" + $code + "'; the reason is at the end of install.log, shown below")
    if ($openNote) {
        Assert-Check (-not (Test-ProcessAlive $openNote.pid)) "Setup closed the open control panel first" ("process " + $openNote.pid + " is still running")
        Assert-Check (-not (Test-Path -LiteralPath $SessionFile)) "... and its note is gone"
    }
    Assert-Check ((Read-Text $card) -ceq $cardText) "kept: your product (data\products\keep\product_card.yaml), unchanged"
    Assert-Check (Test-Contains (Read-Text $envFile) $Marker) "kept: your settings file (.env)"
    if ($templateEdited) {
        Assert-Check (Test-Contains (Read-Text $template) $Marker) "kept: your edit of data\templates\product_card.yaml"
    }
    if ($templateRemoved) {
        Assert-Check (Test-Path -LiteralPath $removedTemplate -PathType Leaf) "put back: the missing data\templates\badge_watch.csv"
    }
    Assert-Check (Test-Path -LiteralPath $VenvPy -PathType Leaf) "the agent's Python (.venv) is still there"
    Test-Doctor "after the update"
    if ($script:TaskOk) {
        Assert-Check (Test-TaskThere) "the nightly scheduled task is still there"
    }
    Assert-Check (Test-Path -LiteralPath $UninstKey) "the Settings > Apps entry is still there"
}

function Test-Uninstall {
    Write-Phase "Uninstall: uninstall.exe /S /KEEPDATA=1"
    $uninst = Join-Path $InstDir "uninstall.exe"
    Assert-Required (Test-Path -LiteralPath $uninst -PathType Leaf) "uninstall.exe is there"
    # The NSIS uninstaller normally copies itself to %TEMP% and returns at once. "_?=<folder>" (last, no quotes)
    # makes it run where it is and return when it is done; run from a copy, it can delete uninstall.exe too.
    $copy = Join-Path $env:TEMP ("amazon_agent-uninstall-" + $Marker + ".exe")
    Copy-Item -LiteralPath $uninst -Destination $copy -Force
    $code = Invoke-Program $copy ("/S /KEEPDATA=1 _?=" + $InstDir) $env:TEMP 300
    Remove-Item -LiteralPath $copy -Force -ErrorAction SilentlyContinue
    Assert-Check ($code -eq 0) "the uninstaller finished with exit code 0" ("exit code '" + $code + "'")

    $programFiles = @("amazon_agent", ".venv", "scripts", "docs", "installer", "launch_app.pyw", "amazon_agent.ico",
        "uninstall.exe", "agent.bat", "Start amazon_agent.bat", "README.md", "requirements.txt", "pyproject.toml",
        ".env.example", "config\store_overrides.example.yaml")
    foreach ($item in $programFiles) {
        Assert-Check (-not (Test-Path -LiteralPath (Join-Path $InstDir $item))) ("removed: " + $item)
    }
    foreach ($lnk in ($AppShortcuts + @($CommandShortcut))) {
        Assert-Check (-not (Test-Path -LiteralPath $lnk)) ("removed: shortcut " + $lnk)
    }
    Assert-Check (-not (Test-Path -LiteralPath $UninstKey)) "removed: the Settings > Apps entry (registry key)"
    $q = Invoke-Captured $Schtasks @("/Query", "/TN", $TaskName) $env:TEMP 60
    Assert-Check ($null -ne $q.Code -and $q.Code -ne 0) "removed: the nightly scheduled task" (Format-Result $q)

    Assert-Check (Test-Path -LiteralPath $DataDir -PathType Container) "kept: the data folder"
    Assert-Check (Test-Path -LiteralPath (Join-Path $DataDir "templates") -PathType Container) "kept: data\templates"
    if ($script:CardPath) {
        Assert-Check ((Read-Text $script:CardPath) -ceq $script:CardText) "kept: your product (data\products\keep\product_card.yaml)"
        Assert-Check (Test-Contains (Read-Text $script:EnvFile) $Marker) "kept: your settings file (.env)"
    }
    $left = @(Get-ChildItem -LiteralPath $InstDir -Force -ErrorAction SilentlyContinue | Where-Object { @("data", ".env", "config") -notcontains $_.Name } | ForEach-Object { $_.Name })
    Assert-Check ($left.Count -eq 0) "nothing else is left in the install folder" ("left: " + ($left -join ", "))
}

# ---------------------------------------------------------------- the end, pass or fail
function Stop-Leftovers {
    # Nothing this test started may keep running: files would stay in use, and the CI step could wait for it.
    # Never touches an amazon_agent this test didn't install (the checks before installing refuse to go on then).
    if (-not $script:Installing) { return }
    try {
        if ((Test-Path -LiteralPath $SessionFile) -and (Test-Path -LiteralPath $VenvPy)) {
            $null = Invoke-Agent @("app", "--stop") 30
        }
        $note = Read-Session
        if ($note) { Stop-Process -Id ([int]$note.pid) -Force -ErrorAction SilentlyContinue }
        $procs = @(Get-CimInstance -ClassName Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            (Test-Contains $_.CommandLine "amazon_agent ui --no-browser") -or (Test-Contains $_.ExecutablePath $InstDir) -or (Test-Contains $_.CommandLine "--app=http://127.0.0.1:")
        })
        foreach ($p in $procs) {
            Write-Host ("  stopping a leftover process " + $p.ProcessId + ": " + $p.CommandLine)
            Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
        }
    } catch {
        Write-Host ("  (cleaning up: " + $_.Exception.Message + ")")
    }
}

function Show-File([string]$Path, [int]$Tail, [string]$Title) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        Write-Host ("(" + $Title + ": not there)")
        return
    }
    $lines = @((Read-Text $Path) -split "`r?`n")
    if ($Tail -gt 0 -and $lines.Count -gt $Tail) { $lines = $lines[($lines.Count - $Tail)..($lines.Count - 1)] }
    $inCi = ($env:GITHUB_ACTIONS -eq "true")
    $stopToken = [Guid]::NewGuid().ToString("N")
    if ($inCi) {
        Write-Host ("::group::" + $Title)
        Write-Host ("::stop-commands::" + $stopToken)    # a log line must never be read as a workflow command
    } else {
        Write-Host ("--- " + $Title)
    }
    foreach ($line in $lines) { Write-Host $line }
    if ($inCi) {
        Write-Host ("::" + $stopToken + "::")
        Write-Host "::endgroup::"
    }
}

function Show-Logs {
    if (-not $script:Installing) { return }
    Write-Host ""
    Show-File $InstallLog 0 "Setup log: data\logs\install.log"
    if ($script:Failures.Count -gt 0) {
        Show-File (Join-Path $LogsDir "agent.log") 80 "data\logs\agent.log (last 80 lines)"
        Show-File (Join-Path $LogsDir "control_panel.log") 80 "data\logs\control_panel.log (last 80 lines)"
    }
    if ($Python -eq "download" -and ($script:Failures.Count -gt 0 -or $script:ShowPythonLog)) {
        Show-File (Join-Path $LogsDir "python_install.log") 60 "data\logs\python_install.log (last 60 lines)"
    }
}

function Write-Summary {
    $failed = $script:Failures.Count
    Write-Host ""
    Write-Host ("== Result (Python " + $Python + "): " + $script:Passed + " checks passed, " + $failed + " failed, " + $script:Notes.Count + " notes")
    foreach ($f in $script:Failures) { Write-Host ("  FAILED: " + $f) -ForegroundColor Red }
    foreach ($n in $script:Notes) { Write-Host ("  NOTE: " + $n) -ForegroundColor Yellow }
    if ($env:GITHUB_STEP_SUMMARY) {
        $lines = @("### amazon_agent Setup.exe on Windows (Python: " + $Python + ")", "", ("" + $script:Passed + " checks passed, " + $failed + " failed."), "")
        foreach ($f in $script:Failures) { $lines += ("- FAILED: " + $f) }
        foreach ($n in $script:Notes) { $lines += ("- Note: " + $n) }
        try { [System.IO.File]::AppendAllText($env:GITHUB_STEP_SUMMARY, (($lines -join "`n") + "`n"), $Utf8NoBom) } catch { }
    }
}

$script:CardPath = ""
$script:CardText = ""
$script:EnvFile = ""
try {
    Test-Preflight
    Test-BadSwitch
    Install-Agent
    Test-InstalledFiles
    Test-Shortcuts
    Test-UninstallEntry
    Test-ScheduledTask
    Test-PythonChoice
    Write-Phase "The agent's own check"
    Test-Doctor "after installing"
    Test-NightlyRun
    Test-BackgroundPanel
    Test-ShortcutLaunch
    Test-Update
    Test-Uninstall
} catch {
    $err = $_
    if (("" + $err.Exception.Message).StartsWith("STOP: ")) {
        Write-Host ""
        Write-Host "Stopped early: the checks after this one need it." -ForegroundColor Red
    } else {
        Assert-Check $false "the test script itself ran into an unexpected error" ($err.Exception.Message + " " + $err.InvocationInfo.PositionMessage)
    }
} finally {
    Stop-Leftovers
    Show-Logs
    Write-Summary
}
if ($script:Failures.Count -gt 0) { exit 1 }
exit 0
