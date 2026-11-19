"""Windows Setup (installer/): files, line endings, the pinned Python, the file list and a real build (Linux).

The installer itself runs on Windows; these tests check everything that can be checked here. When makensis is
installed, the Setup .exe is really built and its build log must list exactly the files the contract names.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import struct
import subprocess
import sys
import types
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
INSTALLER = ROOT / "installer"
NSI = INSTALLER / "amazon_agent.nsi"
PS1 = INSTALLER / "install.ps1"
BUILD = INSTALLER / "build.sh"
ICON = INSTALLER / "amazon_agent.ico"
MAKE_ICON = INSTALLER / "make_icon.py"

# [I-8] in the installer contract
PYTHON_VERSION = "3.13.17"
PYTHON_URL = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe"
PYTHON_SHA256 = "5da012101ba2e17113a9a1cd901e9ce1441086f2b7ecb5de06ec94163899a190"
PYTHON_ARGS = ["/quiet", "InstallAllUsers=0", "Include_launcher=1", "InstallLauncherAllUsers=0", "Include_test=0",
               "Include_doc=0", "Shortcuts=0", "PrependPath=0"]

# [I-5]: what Setup puts in the install folder (install path -> repo path), besides whole folders
TOP_LEVEL_FILES = {
    "README.md": "README.md", "LICENSE": "LICENSE", "requirements.txt": "requirements.txt", "pyproject.toml": "pyproject.toml",
    ".env.example": ".env.example", "agent.bat": "agent.bat", "Start amazon_agent.bat": "Start amazon_agent.bat",
    "launch_app.pyw": "launch_app.pyw", "amazon_agent.ico": "installer/amazon_agent.ico",
    "config/store_overrides.example.yaml": "config/store_overrides.example.yaml",
    "installer/install.ps1": "installer/install.ps1",
}
FOLDERS = ("amazon_agent", "scripts", "docs", "data/templates")
MUST_INSTALL = set(TOP_LEVEL_FILES) | {
    "amazon_agent/__init__.py", "amazon_agent/__main__.py", "amazon_agent/cli.py", "amazon_agent/ui/server.py",
    "amazon_agent/ui/static/index.html", "amazon_agent/ui/static/app.js", "amazon_agent/ui/static/app.css",
    "scripts/install_windows_task.ps1", "docs/compliance_rules.md", "data/templates/product_card.yaml",
    "data/templates/badge_watch.csv",
}


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii").replace("\r\n", "\n")


def _code_lines(path: Path, comment: str) -> list[str]:
    return [ln.strip() for ln in _text(path).splitlines() if ln.strip() and not ln.strip().startswith(comment)]


def _have_build_tools() -> bool:
    # Setup is built on Linux (build.sh). On Windows, "bash" may be WSL's or Git Bash (which rewrites /tmp paths),
    # so the build tests are left to the Linux CI job there.
    return bool(sys.platform != "win32" and shutil.which("bash") and shutil.which("git") and (ROOT / ".git").exists())


def _build_list() -> dict[str, str]:
    """install path -> repo path, from build.sh --list."""
    r = subprocess.run(["bash", str(BUILD), "--list"], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    pairs = [ln.split("\t") for ln in r.stdout.splitlines() if ln]
    assert all(len(p) == 2 for p in pairs), r.stdout
    out = {dest: src for src, dest in pairs}
    assert len(out) == len(pairs)                                   # no install path twice
    return out


def _nsi_file_lines() -> tuple[set[str], set[str]]:
    """Single files and whole folders the .nsi installs from the stage folder, as install paths."""
    singles, folders = set(), set()
    for ln in _code_lines(NSI, ";"):
        m = re.fullmatch(r'File (/r )?"\$\{STAGE\}\\(.+)"', ln)
        if not m:
            continue
        path = m.group(2).replace("\\", "/")
        if m.group(1):
            assert path.endswith("/*"), ln
            folders.add(path[:-2])
        else:
            singles.add(path)
    return singles, folders


# ---------------------------------------------------------------- files and line endings
def test_installer_files_exist():
    for name in ("amazon_agent.nsi", "install.ps1", "build.sh", "make_icon.py", "amazon_agent.ico", "README.md"):
        assert (INSTALLER / name).is_file(), name


@pytest.mark.parametrize("path", [NSI, PS1], ids=lambda p: p.name)
def test_windows_files_are_ascii_with_crlf(path):
    data = path.read_bytes()
    data.decode("ascii")
    assert data.count(b"\n") == data.count(b"\r\n") > 0


def test_build_script_is_ascii_with_lf_and_strict_bash():
    data = BUILD.read_bytes()
    data.decode("ascii")
    assert b"\r" not in data
    lines = data.decode("ascii").splitlines()
    assert lines[0] == "#!/usr/bin/env bash"
    assert "set -euo pipefail" in lines


def test_git_keeps_the_line_endings_and_ignores_builds():
    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    for rule in ("*.nsi text eol=crlf", "*.ps1 text eol=crlf", "*.bat text eol=crlf", "*.sh text eol=lf",
                 "*.ico binary"):
        assert rule in attrs, rule
    assert "dist/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


# ---------------------------------------------------------------- install.ps1
def _ps_assignment(text: str, name: str) -> str:
    m = re.search(r"^\$" + name + r" = (.+)$", text, flags=re.M)
    assert m, name
    return m.group(1).strip()


def test_pinned_python_is_the_contract_one():
    text = _text(PS1)
    assert _ps_assignment(text, "PinnedPythonVersion") == f'"{PYTHON_VERSION}"'
    assert _ps_assignment(text, "PinnedPythonUrl") == f'"{PYTHON_URL}"'
    assert _ps_assignment(text, "PinnedPythonSha256") == f'"{PYTHON_SHA256}"'
    args = re.findall(r'"([^"]+)"', _ps_assignment(text, "PinnedPythonArgs"))
    assert args == PYTHON_ARGS
    assert _ps_assignment(text, "PinnedPythonExe") == 'Join-Path $env:LOCALAPPDATA "Programs\\Python\\Python313\\python.exe"'
    assert PYTHON_VERSION in PYTHON_URL and PYTHON_URL.startswith("https://www.python.org/ftp/python/")


def test_download_is_checked_before_it_runs():
    lines = _code_lines(PS1, "#")
    tls = next(i for i, ln in enumerate(lines) if "SecurityProtocol" in ln and "Tls12" in ln)
    download = next(i for i, ln in enumerate(lines) if ln.startswith("Invoke-WebRequest"))
    hashing = next(i for i, ln in enumerate(lines) if "Get-FileHash" in ln and "SHA256" in ln)
    compare = next(i for i, ln in enumerate(lines) if ln == "if ($hash -ne $PinnedPythonSha256) {")
    run = next(i for i, ln in enumerate(lines) if ln.startswith("$proc = Start-Process -FilePath $file"))
    assert tls < download < hashing < compare < run
    refuse = lines[compare:run]
    assert any(ln.startswith("Stop-Install ") for ln in refuse)       # a mismatch never reaches Start-Process
    assert any("Remove-Item" in ln for ln in refuse)
    assert "-UseBasicParsing" in lines[download]
    assert any(ln.startswith('$ProgressPreference = "SilentlyContinue"') for ln in lines[:tls])


def test_install_script_steps_and_exit_codes():
    text = _text(PS1)
    lines = _code_lines(PS1, "#")
    assert '[ValidateSet("auto", "download")][string]$Python = "auto",' in lines
    assert '[ValidateSet("0", "1")][string]$Schedule = "0"' in lines
    assert '$script:LogFile = Join-Path $script:LogDir "install.log"' in lines
    assert '$script:LogDir = Join-Path $InstallDir "data\\logs"' in lines
    # every program run through Invoke-Native has its exit code checked on the next line
    calls = [i for i, ln in enumerate(lines) if "Invoke-Native $" in ln and not ln.startswith("function")]
    assert len(calls) >= 5
    for i in calls:
        assert lines[i].startswith("$code = Invoke-Native "), lines[i]
        assert "$code -ne 0" in lines[i + 1], lines[i]
    # programs run directly read $LASTEXITCODE straight after
    for i, ln in enumerate(lines):
        if ln.startswith("& $Exe ") or " = & $Exe " in ln:
            assert "$LASTEXITCODE" in ln + lines[i + 1] + lines[i + 2], ln
    for step in ('@("-m", "venv", $VenvDir)', '@("-m", "venv", "--clear", $VenvDir)', '"install", "--upgrade", "pip"',
                 '"install", "-r", (Join-Path $InstallDir "requirements.txt")', '".env.example"',
                 '@("-m", "amazon_agent", "doctor")', '"scripts\\install_windows_task.ps1"'):
        assert step in text, step
    # doctor never stops Setup; the nightly task only warns (exit 10); everything else stops with exit 1
    doctor = next(i for i, ln in enumerate(lines) if '"amazon_agent", "doctor"' in ln)
    assert not any(ln.startswith("Stop-Install") for ln in lines[doctor:doctor + 4])
    assert "$ExitWarning = 10" in lines and "exit $result" in lines
    stop = lines[lines.index("function Stop-Install([string]$Message) {"):]
    assert "exit 1" in stop[:stop.index("}")]


def test_install_script_avoids_powershell_7_only_and_read_only_names():
    for ln in _code_lines(PS1, "#"):
        code = re.sub(r'"[^"]*"|\'[^\']*\'', '""', ln)                   # strings left out
        assert "&&" not in code and "||" not in code and "??" not in code, ln
        assert not re.search(r"\?\s*\S+\s*:\s*\S", code.replace("::", "")), ln   # no ternary
        assert not re.match(r"\$(home|host|input|args|error|pid|pwd)\s*=", code, flags=re.I), ln


def _python_probe() -> str:
    return re.search(r'& \$Exe @Extra -c "([^"]+)"', _text(PS1)).group(1)


def _run_probe(probe: str, *, version=(3, 13, 0), base_prefix=r"C:\Users\me\AppData\Local\Programs\Python\Python313",
               package_status=None) -> list:
    """Runs the probe with a stand-in sys (and, when package_status is given, a Windows-like ctypes whose
    GetCurrentPackageFullName answers it). Returns what it printed."""
    import builtins
    import ctypes

    printed = []
    fake_sys = types.SimpleNamespace(version_info=version, base_prefix=base_prefix)
    fake_ctypes = types.SimpleNamespace(c_uint32=ctypes.c_uint32, byref=ctypes.byref)
    if package_status is not None:
        kernel32 = types.SimpleNamespace(GetCurrentPackageFullName=lambda length, name: package_status)
        fake_ctypes.windll = types.SimpleNamespace(kernel32=kernel32)
    modules = {"sys": fake_sys, "ctypes": fake_ctypes}
    fake_builtins = dict(vars(builtins), print=printed.append, __import__=lambda name, *a, **k: modules[name])
    exec(compile(probe, "<probe>", "exec"), {"__builtins__": fake_builtins})
    return printed


def test_install_script_python_probe_is_valid_python():
    """The -c probe in Test-Python is plain Python (no $, backtick or double quote, which PowerShell would expand
    or break on) and prints 1 for Python 3.11+."""
    probe = _python_probe()
    assert "$" not in probe and "`" not in probe and '"' not in probe
    r = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0
    store = "windowsapps" in sys.base_prefix.lower()                  # a Microsoft Store Python running the tests
    assert r.stdout.strip() == ("0" if store else "1")


def test_install_script_refuses_a_microsoft_store_python():
    """A Store Python's new files under AppData are quietly put elsewhere, so its .venv would not be in the
    install folder: the probe says no to it (and to old Pythons), so Setup uses the pinned python.org one."""
    probe = _python_probe()
    no_package, packaged = 15700, 122               # APPMODEL_ERROR_NO_PACKAGE, ERROR_INSUFFICIENT_BUFFER
    assert _run_probe(probe, package_status=no_package) == [1]                      # python.org Python on Windows
    assert _run_probe(probe) == [1]                                                 # no windll (Linux)
    assert _run_probe(probe, package_status=packaged) == [0]                        # runs as a Store app
    store_home = r"C:\Program Files\WindowsApps\PythonSoftwareFoundation.Python.3.12_3.12.2800.0_x64__qbz5n2kfra8p0"
    assert _run_probe(probe, package_status=no_package, base_prefix=store_home) == [0]
    assert _run_probe(probe, package_status=no_package, version=(3, 10, 11)) == [0]  # too old
    # A Python found on the PC that still can't make a working .venv: in auto mode the pinned one is tried
    # before Setup gives up.
    lines = _code_lines(PS1, "#")
    fallback = lines.index('if (-not $venvOk -and $Python -eq "auto" -and $basePy -ne $PinnedPythonExe) {')
    give_up = lines.index("if (-not $venvOk) {")
    assert fallback < give_up
    assert "$pinned = Install-PinnedPython" in lines[fallback:give_up]
    assert "$venvOk = New-Venv $basePy $venvDir $true" in lines[fallback:give_up]
    assert lines[give_up + 1].startswith("Stop-Install ")


def test_install_script_finds_python_like_the_setup_script():
    lines = _code_lines(PS1, "#")
    loop = next(ln for ln in lines if ln.startswith("foreach ($v in"))
    versions = re.findall(r'"(-3(?:\.\d+)?)"', loop)
    assert versions[0] == "-3"
    minors = [int(v.split(".")[1]) for v in versions[1:]]
    assert minors == sorted(minors, reverse=True) and minors[-1] == 11 and minors[0] >= 14
    setup = (ROOT / "scripts" / "setup_windows.ps1").read_text(encoding="ascii")
    assert loop in setup                                             # the same list as the hand setup


# ---------------------------------------------------------------- amazon_agent.nsi
def test_nsi_basics_and_switches():
    text = _text(NSI)
    lines = _code_lines(NSI, ";")
    for line in ("Unicode true", "ManifestDPIAware true", "RequestExecutionLevel user", "!include MUI2.nsh",
                 'InstallDir "$LOCALAPPDATA\\Programs\\amazon_agent"',
                 '!define UNINST_KEY "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\amazon_agent"',
                 '!define TASK_NAME "amazon_agent"'):
        assert line in lines, line
    for switch in ('"/SCHEDULE="', '"/PYTHON="', '"/NOLAUNCH"', '"/KEEPDATA="'):
        assert switch in text, switch
    assert '"Run the agent every night (recommended)"' in text
    assert '!define MUI_FINISHPAGE_RUN_TEXT "Open amazon_agent now"' in lines
    # silent: no nightly run unless asked, the app never opens, keep data unless asked
    oninit = text.split("Function .onInit", 1)[1].split("FunctionEnd", 1)[0]
    assert re.search(r'StrCpy \$Schedule "1"\s+\$\{If\} \$\{Silent\}\s+StrCpy \$Schedule "0"', oninit)
    assert 'StrCpy $KeepData "1"' in text.split("Function un.onInit", 1)[1].split("FunctionEnd", 1)[0]
    # every message box has an answer for silent runs, so /S never waits for a click
    boxes = [ln for ln in lines if ln.startswith("MessageBox")]
    assert len(boxes) >= 10 and all("/SD " in ln for ln in boxes)


def test_nsi_runs_install_ps1_and_stops_the_app_first():
    lines = _code_lines(NSI, ";")
    run = ("nsExec::ExecToLog '\"$PowerShell\" -NoProfile -NonInteractive -InputFormat None -ExecutionPolicy Bypass "
           "-File \"$INSTDIR\\installer\\install.ps1\" -InstallDir \"$INSTDIR\" -Python $PythonMode -Schedule $Schedule'")
    assert run in lines
    stop = "nsExec::ExecToLog /TIMEOUT=90000 '\"$INSTDIR\\.venv\\Scripts\\python.exe\" -m amazon_agent app --stop'"
    assert stop in lines
    section = _text(NSI).split('Section "amazon_agent" SecMain', 1)[1].split("SectionEnd", 1)[0]
    assert section.index("Call StopRunningAgent") < section.index("File /r") < section.index("install.ps1")
    stopper = _text(NSI).split("Function ${un}StopRunningAgent", 1)[1].split("FunctionEnd", 1)[0]
    assert '${If} $0 == "3"' in stopper and "Wait until the run has finished" in stopper
    after = section.split("install.ps1", 1)[1]
    assert 'Call ReadLogTail' in after and "Abort" in after and "${LOG_FILE}" in after


def test_nsi_registry_and_shortcuts():
    lines = _code_lines(NSI, ";")
    for name in ("DisplayName", "DisplayVersion", "Publisher", "DisplayIcon", "InstallLocation", "UninstallString",
                 "QuietUninstallString"):
        assert any(ln.startswith(f'WriteRegStr HKCU "${{UNINST_KEY}}" "{name}"') for ln in lines), name
    for name in ("NoModify", "NoRepair"):
        assert f'WriteRegDWORD HKCU "${{UNINST_KEY}}" "{name}" 1' in lines
    assert 'WriteRegDWORD HKCU "${UNINST_KEY}" "EstimatedSize" "$0"' in lines
    assert 'WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${APP_NAME}"' in lines
    target = '"$INSTDIR\\.venv\\Scripts\\pythonw.exe" \'"$INSTDIR\\launch_app.pyw"\' "$INSTDIR\\amazon_agent.ico"'
    for lnk in ('"$SMPROGRAMS\\amazon_agent.lnk"', '"$DESKTOP\\amazon_agent.lnk"'):
        assert any(ln.startswith(f"CreateShortcut {lnk} {target}") for ln in lines), lnk
    assert "Exec '\"$INSTDIR\\.venv\\Scripts\\pythonw.exe\" \"$INSTDIR\\launch_app.pyw\"'" in lines


def test_nsi_install_and_uninstall_agree_and_data_is_only_deleted_when_asked():
    text = _text(NSI)
    singles, folders = _nsi_file_lines()
    assert singles == set(TOP_LEVEL_FILES)
    assert folders == set(FOLDERS)
    install, uninstall = text.split('Section "Uninstall"', 1)
    removed = set(re.findall(r'REMOVE_FOLDER "\$INSTDIR\\([^"]+)"', uninstall))
    removed |= {p.replace("\\", "/") for p in re.findall(r'Delete "\$INSTDIR\\([^"]+)"', uninstall)}
    for path in singles:
        assert path in removed or path.split("/")[0] in removed, path     # the file, or its whole folder
    for folder in folders - {"data/templates"}:
        assert folder in removed, folder
    assert {".venv", "installer", "uninstall.exe"} <= removed
    # Setup itself never deletes data or settings, only the agent's code folders before copying the new ones
    section = install.split('Section "amazon_agent" SecMain', 1)[1].split("SectionEnd", 1)[0]
    assert re.findall(r'RMDir /r "([^"]+)"', section) == ["$INSTDIR\\amazon_agent", "$INSTDIR\\installer"]
    assert "SetOverwrite off" in install and 'Delete "$INSTDIR\\.env"' not in install
    # the uninstaller deletes data\ and .env only in the "delete my data" branch
    branch = uninstall.split('${If} $KeepData == "0"', 1)[1].split("${Else}", 1)[0]
    for line in ('RMDir /r "$INSTDIR\\data"', 'Delete "$INSTDIR\\.env"'):
        assert uninstall.count(line) == 1 and line in branch, line
    assert "MB_DEFBUTTON2" in uninstall and "Also delete your products, drafts and logs" in uninstall
    assert '"$SYSDIR\\schtasks.exe" /Delete /TN ${TASK_NAME} /F' in uninstall
    assert "Windows Credential Manager" in uninstall


def _nsi_function(name: str) -> str:
    return _text(NSI).split(f"Function {name}\n", 1)[1].split("FunctionEnd", 1)[0]


def _after_uninstall(installed: set[str], keep_data: bool) -> set[str]:
    """What the uninstaller leaves of these files (install paths), going by its REMOVE_FOLDER/RMDir/Delete lines."""
    uninstall = _text(NSI).split('Section "Uninstall"', 1)[1].split("SectionEnd", 1)[0]
    data_branch = uninstall.split('${If} $KeepData == "0"', 1)[1].split("${Else}", 1)[0]
    always = uninstall.replace(data_branch, "")
    gone = set(re.findall(r'(?:REMOVE_FOLDER|RMDir /r|Delete) "\$INSTDIR\\([^"]+)"', always))
    if not keep_data:
        gone |= set(re.findall(r'(?:RMDir /r|Delete) "\$INSTDIR\\([^"]+)"', data_branch))
    gone = {g.replace("\\", "/") for g in gone}
    return {p for p in installed if not any(p == g or p.startswith(g + "/") for g in gone)}


def test_nsi_install_folder_check_takes_back_kept_data():
    """Uninstalling with "keep my data" (the default) leaves data\\ and .env. Setup must accept that folder again,
    as the uninstaller tells the seller, so their products and the AI spending ledger are picked up again."""
    check = _nsi_function("CheckInstallFolder")
    markers = {m.replace("\\", "/") for m in re.findall(r'\$\{FileExists\} "\$INSTDIR\\([^"]+)"', check)} - {".git"}
    assert {"amazon_agent/__init__.py", "uninstall.exe", "launch_app.pyw"} <= markers
    installed = set(TOP_LEVEL_FILES) | MUST_INSTALL | {
        "uninstall.exe", ".venv/Scripts/python.exe", ".venv/Scripts/pythonw.exe", ".env", "data/logs/install.log",
        "data/logs/agent.log", "data/state/ledger.sqlite", "data/products/mug/product_card.yaml",
        "config/store_overrides.yaml"}
    assert markers & installed == markers                            # every marker is something Setup leaves
    kept = _after_uninstall(installed, keep_data=True)
    assert kept == {p for p in installed if p.startswith("data/")} | {".env", "config/store_overrides.yaml"}
    assert kept & markers, "a folder kept by the uninstaller would be refused by Setup"
    assert _after_uninstall(installed, keep_data=False) == set()    # "delete my data": the folder can go
    uninstall = _text(NSI).split('Section "Uninstall"', 1)[1]
    assert "again in the same folder" in uninstall
    # a folder with only other files is still refused, and the markers are checked before that
    assert check.index('${FileExists} "$INSTDIR\\data\\templates\\product_card.yaml"') < check.index("FindFirst")
    assert "This folder already has other files in it." in check


def test_nsi_install_folder_must_be_inside_the_user_folder():
    """Outside the user's own folder (C:\\amazon_agent, D:\\amazon_agent) other Windows users can usually change
    files, and the agent's code and settings live in the install folder."""
    check = _nsi_function("CheckInstallFolder")
    inside = _nsi_function("IsInsideFolder")
    assert 'StrCpy $2 "$PROFILE"' in check and 'StrCpy $2 "$LOCALAPPDATA"' in check
    assert check.count("Call IsInsideFolder") == 2
    assert '${If} $3 == "\\.."' in check                              # no way out of the user folder with ..
    order = [check.index(s) for s in ("${MAX_FOLDER_LENGTH}", '"\\.."', "Call IsInsideFolder",
                                      '"$INSTDIR\\.git"', '"$INSTDIR\\amazon_agent\\__init__.py"', "FindFirst")]
    assert order == sorted(order)
    # "inside" means the folder's own path, then a backslash: C:\Users\bob2 is not inside C:\Users\bob
    assert 'StrCpy $5 "$INSTDIR" $4' in inside and 'StrCpy $5 "$INSTDIR" 1 $4' in inside
    assert '${If} $5 == "\\"' in inside
    assert 'InstallDir "$LOCALAPPDATA\\Programs\\amazon_agent"' in _text(NSI)   # the default passes


def test_nsi_stop_step_skips_an_agent_that_cannot_start():
    """After a failed install the .venv has no packages: "app --stop" would fail with 1 ("couldn't close") on
    every retry, so Setup could neither repair nor uninstall. A quick import check comes first."""
    stopper = _text(NSI).split("Function ${un}StopRunningAgent", 1)[1].split("FunctionEnd", 1)[0]
    probe = stopper.index('-c "import amazon_agent.cli"')
    stop = stopper.index("-m amazon_agent app --stop")
    assert probe < stop
    between = stopper[probe:stop]
    assert '${If} $0 != "0"' in between and '${AndIf} $0 != "timeout"' in between and "Goto panel_done" in between
    assert stopper.index("panel_done:") > stop
    # "couldn't be closed" can be retried, ignored (go on) or abandoned; silent runs abandon
    closed = next(ln for ln in _code_lines(NSI, ";") if ln.startswith("MessageBox") and "couldn't be closed" in ln)
    assert "MB_ABORTRETRYIGNORE" in closed and "/SD IDABORT" in closed
    assert "IDRETRY panel_again" in closed and "IDIGNORE panel_done" in closed


def test_nsi_nightly_box_shows_the_task_on_an_update():
    """An update keeps the seller's nightly-run choice: the box starts as the task is now (not always ticked),
    install.ps1 keeps the chosen time, and only unticking the box in the wizard turns the nightly run off."""
    show = _nsi_function("SchedulePageShow")
    leave = _nsi_function("SchedulePageLeave")
    update = show.split('${If} ${FileExists} "$INSTDIR\\amazon_agent\\__init__.py"', 1)[1].split("${ElseIf}", 1)[0]
    assert "Call CheckNightlyRun" in update and "StrCpy $Schedule $TaskOn" in update
    assert "$ScheduleGiven" in update                                   # /SCHEDULE= on the command line still wins
    assert "Get-ScheduledTask -TaskName '${TASK_NAME}'" in _nsi_function("CheckNightlyRun")
    assert "-ne 'Disabled'" in _nsi_function("CheckNightlyRun")
    assert 'StrCpy $RemoveTask "1"' in leave and "$TaskOn" in leave and "$ScheduleStart" in leave
    text = _text(NSI)
    assert text.count('StrCpy $RemoveTask "1"') == 1                     # only the page (never shown when silent)
    assert 'StrCpy $RemoveTask "0"' in text.split("Function .onInit", 1)[1].split("FunctionEnd", 1)[0]
    section = text.split('Section "amazon_agent" SecMain', 1)[1].split("SectionEnd", 1)[0]
    remove = section.index('${If} $RemoveTask == "1"')
    run = section.index('-File "$INSTDIR\\installer\\install.ps1"')
    delete = section.index('"$SYSDIR\\schtasks.exe" /Delete /TN ${TASK_NAME} /F', remove)
    assert section.index("Call StopRunningAgent") < remove < delete < run
    # install.ps1: a task that is there keeps its time; -Schedule 0 never removes it
    lines = _code_lines(PS1, "#")
    assert "$nightlyTime = Get-NightlyTime" in lines
    keep = lines.index("if ($nightlyTime) {")
    assert '$taskArgs = $taskArgs + @("-Time", $nightlyTime)' in lines[keep:keep + 3]
    assert "$code = Invoke-Native $powershell $taskArgs" in lines
    ps = _text(PS1)
    assert "Unregister-ScheduledTask" not in ps and "uninstall_windows_task" not in ps and "/Delete" not in ps
    assert '$kind -eq "MSFT_TaskDailyTrigger"' in ps


# ---------------------------------------------------------------- the file list ([I-5])
@pytest.mark.skipif(not _have_build_tools(), reason="needs bash, git and a git checkout")
def test_build_list_is_the_contract_list():
    files = _build_list()
    for dest, src in files.items():
        assert (ROOT / src).is_file(), src
        assert not src.startswith(("tests/", ".git/", ".venv/", "dist/")), src
        assert not src.startswith("data/") or src.startswith("data/templates/"), src
        assert src not in (".env",) and "__pycache__" not in src and not src.endswith((".pyc", ".pyo")), src
        if dest in TOP_LEVEL_FILES:
            assert src == TOP_LEVEL_FILES[dest], (dest, src)
        else:
            assert dest == src and any(dest.startswith(f + "/") for f in FOLDERS), (dest, src)
    assert MUST_INSTALL <= set(files)
    # every file of the agent's package that git knows goes in
    r = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "amazon_agent"], cwd=ROOT,
                       capture_output=True, text=True, timeout=60)
    package = {p for p in r.stdout.splitlines() if (ROOT / p).is_file() and "__pycache__" not in p}
    assert package <= set(files)
    # and every listed file is copied by a File line of the .nsi
    singles, folders = _nsi_file_lines()
    for dest in files:
        assert dest in singles or any(dest.startswith(f + "/") for f in folders), dest


# ---------------------------------------------------------------- icon
def _load_make_icon() -> types.ModuleType:
    module = types.ModuleType("make_icon")
    module.__file__ = str(MAKE_ICON)
    exec(compile(MAKE_ICON.read_text(encoding="utf-8"), str(MAKE_ICON), "exec"), module.__dict__)   # no .pyc
    return module


def _png_pixels(data: bytes) -> tuple[int, int, bytes]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, size = 8, b"", None
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        assert struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])[0] == zlib.crc32(kind + body)
        if kind == b"IHDR":
            w, h, depth, colour = struct.unpack(">IIBB", body[:10])
            assert (depth, colour) == (8, 6)
            size = (w, h)
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    w, h = size
    raw = zlib.decompress(idat)
    rows = [raw[r * (w * 4 + 1):(r + 1) * (w * 4 + 1)] for r in range(h)]
    assert all(row[0] == 0 for row in rows)                          # filter "none", as make_icon.py writes
    return w, h, b"".join(row[1:] for row in rows)


def test_icon_has_every_size_and_matches_make_icon():
    data = ICON.read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1)
    mod = _load_make_icon()
    sizes = []
    for i in range(count):
        w, h, _, _, planes, bits, length, offset = struct.unpack("<BBBBHHII", data[6 + 16 * i:22 + 16 * i])
        size = w or 256
        assert (h or 256) == size and (planes, bits) == (1, 32)
        pw, ph, pixels = _png_pixels(data[offset:offset + length])
        assert (pw, ph) == (size, size)
        assert pixels == mod.render(size), f"{size} px differs from make_icon.py: run python installer/make_icon.py"
        sizes.append(size)
    assert sizes == [16, 24, 32, 48, 64, 128, 256] == list(mod.SIZES)
    corner = mod.render(16)[:4]
    assert corner[3] < 255                                           # rounded corners are see-through


# ---------------------------------------------------------------- a real build
def _installed_paths_from_log(log: str) -> list[str]:
    """Install paths of every File line in a makensis -V4 log."""
    stage = re.search(r'"(/[^"]*?/amazon_agent-stage\.[^/"]+)/', log).group(1)      # build.sh's temp folder
    current, out = None, []
    for ln in log.splitlines():
        m = re.match(r'SetOutPath: "\$INSTDIR(?:\\(.+))?"$', ln)
        if m:
            current = (m.group(1) or "").replace("\\", "/")
            continue
        if ln.startswith("SetOutPath: "):
            current = None
            continue
        m = re.match(r'File: (?:Descending|Returning) to: "(.+?)/?"$', ln)
        if m:
            current = m.group(1)[len(stage):].strip("/")
            continue
        m = re.match(r'File: "([^"]+)" ', ln)
        if m and current is not None and "->" not in ln:
            out.append(f"{current}/{m.group(1)}" if current else m.group(1))
    return out


@pytest.mark.skipif(not (_have_build_tools() and shutil.which("makensis")), reason="needs makensis, bash and git")
def test_build_makes_a_setup_exe_with_the_expected_files(tmp_path):
    r = subprocess.run(["bash", str(BUILD), "--out-dir", str(tmp_path)], cwd=ROOT, capture_output=True, text=True,
                       timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    version = re.search(r'__version__ = "([^"]+)"', (ROOT / "amazon_agent" / "__init__.py").read_text()).group(1)
    exe = tmp_path / f"amazon_agent-Setup-{version}.exe"
    data = exe.read_bytes()
    assert data[:2] == b"MZ" and len(data) > 100_000
    sha = hashlib.sha256(data).hexdigest()
    assert f"SHA-256: {sha}" in r.stdout
    assert (tmp_path / (exe.name + ".sha256")).read_text() == f"{sha}  {exe.name}\n"
    assert data.count(b"\x89PNG\r\n\x1a\n") >= 7                       # the icon, in every size
    log = (tmp_path / f"amazon_agent-Setup-{version}.nsis.log").read_text(encoding="utf-8", errors="replace")
    assert not re.search(r"^\d+ warnings?:|^warning", log, flags=re.M | re.I)
    installed = _installed_paths_from_log(log)
    assert len(installed) == len(set(installed))
    assert set(installed) == set(_build_list())                      # exactly the contract list, nothing else
    assert MUST_INSTALL <= set(installed)
    assert not [p for p in installed if p.startswith(("tests/", ".git", ".venv")) or p == ".env"
                or (p.startswith("data/") and not p.startswith("data/templates/")) or "__pycache__" in p]
    assert "Generating uninstaller... Done!" in log
