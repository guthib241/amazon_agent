# amazon_agent Windows Setup

`amazon_agent-Setup-<version>.exe` installs amazon_agent on a Windows 10 or 11 PC for the current user (no admin rights) and makes it open like an app. The seller's instructions are in the main `README.md` ("Install") and in `docs/guide.md` ("Install on Windows (easiest)"). This page is for whoever builds the Setup file.

## Files

| File | What it is |
|---|---|
| `build.sh` | builds `dist/amazon_agent-Setup-<version>.exe` (Linux, NSIS 3) |
| `amazon_agent.nsi` | the installer and uninstaller (NSIS 3, Unicode, Modern UI 2) |
| `install.ps1` | the second half of Setup, run on the PC: Python, `.venv`, packages, `.env`, check, nightly run |
| `make_icon.py` | draws `amazon_agent.ico` (standard library only) |
| `amazon_agent.ico` | the app icon (16 to 256 px), committed; run `python installer/make_icon.py` after changing the drawing |

## Build

```bash
sudo apt-get install nsis        # NSIS 3 (Ubuntu 24.04 has 3.09)
installer/build.sh               # writes dist/amazon_agent-Setup-<version>.exe and prints its SHA-256
```

- The version comes from `amazon_agent/__init__.py`.
- The files come from git: committed files plus new files `.gitignore` doesn't exclude (the build lists those). `data/`, `.env`, `.venv`, `__pycache__` and `tests/` never get in. Use `--tracked-only` for a release build from committed files only.
- `--list` prints what Setup would carry (`repo path<TAB>install path`) without building. `--out-dir DIR` builds somewhere else.
- `makensis` runs with `-WX`: any warning stops the build. Its full output is next to the exe (`.nsis.log`), with a `.sha256` file.
- The same commit gives the same exe, byte for byte (file dates come from the last commit, or `SOURCE_DATE_EPOCH`).
- The installer isn't code-signed, so Windows SmartScreen warns the first time ("More info", then "Run anyway"). On Windows 11 with Smart App Control on, an unsigned Setup is blocked with no way to go on: the seller has to use the manual install there, unless the release job signs the Setup (Authenticode, e.g. `osslsigncode` on Linux). Signing it is the real fix for both warnings.

## What Setup does

1. Pages: Welcome, folder (default `%LOCALAPPDATA%\Programs\amazon_agent`), "Run the agent every night (recommended)" (ticked on a new install; on an update it shows whether the nightly task is on now), install progress, Finish with "Open amazon_agent now" (ticked).
2. Accepts a new or empty folder, an earlier install, or a folder an uninstall left with the seller's data kept (`data\templates\product_card.yaml`, `data\logs\install.log` or `data\state\ledger.sqlite` there). Refuses a folder that already holds other files, holds a git checkout (`.git`), has a path over 120 characters or with `\..` in it, or isn't inside the user's own folder (`%USERPROFILE%` or `%LOCALAPPDATA%`): elsewhere, for example `C:\amazon_agent` or `D:\amazon_agent`, other Windows users can usually change the agent's program files and read its settings.
3. Update: closes a running control panel first (`.venv\Scripts\python.exe -m amazon_agent app --stop`), but only if `.venv\Scripts\python.exe -c "import amazon_agent.cli"` works: after a failed install (no packages yet) the agent can't be running, and the step is skipped. If a run is going, or an `agent.bat` command is working in a command window (answer 3), or the nightly scheduled task is running, it asks the seller to wait and retry, or cancel. If the control panel can't be closed (answer 1), the seller can retry, ignore (go on) or abort; a silent run aborts.
4. Copies `amazon_agent\` (replaced as a whole), `scripts\`, `docs\`, `config\store_overrides.example.yaml`, `installer\install.ps1`, `README.md`, `requirements.txt`, `pyproject.toml`, `.env.example`, `agent.bat`, `Start amazon_agent.bat`, `launch_app.pyw` and `amazon_agent.ico`. Files in `data\templates\` are only added when missing. Nothing else in `data\`, and never `.env`.
5. Writes `uninstall.exe` and the Settings > Apps entry (`HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\amazon_agent`).
6. Runs `install.ps1` (Windows PowerShell 5.1) and shows its output: finds Python 3.11+ (`py` launcher newest first, the usual install folders, then `python`), or downloads the pinned Python below, makes or repairs `.venv`, installs `requirements.txt`, makes `.env` from `.env.example` if missing, runs `doctor` (shown, never fatal) and, if ticked, registers the nightly task with `scripts\install_windows_task.ps1`. Log: `data\logs\install.log`.
   - A Microsoft Store Python never counts (neither does the Store's "python" shortcut): it runs as a Store app, so Windows puts the new files it writes under AppData into `AppData\Local\Packages\...`, and its `.venv` would not be in the install folder. The probe skips any Python running with a package identity (`GetCurrentPackageFullName`) or with its home under `WindowsApps`. With `-Python auto`, if the Python found still can't make a working `.venv`, the pinned Python is installed and tried before Setup gives up.
   - Nightly task: a task that is already there keeps the daily time the seller chose in the app (read from the task and passed as `-Time`). `-Schedule 0` never removes a task; Setup removes it (`schtasks /Delete`) only when the seller unticks the box on an update while the nightly run is on.
7. If `install.ps1` fails, Setup shows the last lines of that log and stops. The copied files stay, so running Setup again repairs the install.
8. Shortcuts: Start menu and desktop "amazon_agent" (`.venv\Scripts\pythonw.exe "launch_app.pyw"`, which runs `amazon_agent app`), and Start menu "amazon_agent (command window)" (a command window in the install folder for `agent.bat` commands).

The uninstaller closes the control panel (same checks as an update), removes the nightly task, the shortcuts, the Settings > Apps entry and the program files, and asks "Also delete your products, drafts and logs (the data folder) and your settings (.env)?" (default No). The API key stays in Windows Credential Manager; the seller removes it in the app's Settings before uninstalling.

## Switches (silent installs and CI)

| Setup switch | Meaning |
|---|---|
| `/S` | silent: no pages, never opens the app |
| `/SCHEDULE=1` or `/SCHEDULE=0` | set up the nightly scheduled task or not. Default: ticked in the wizard (on an update: as the task is now), `0` when silent. `1` keeps the time of a task that is there; `0` never removes one |
| `/PYTHON=auto` or `/PYTHON=download` | `download` installs the pinned Python even when the PC has one (and remakes `.venv` with it). Default `auto` |
| `/NOLAUNCH` | don't tick "Open amazon_agent now" at the end |
| `/D=<folder>` | install folder, inside the user's own folder; must be the last switch, without quotes |

| Uninstaller switch | Meaning |
|---|---|
| `/S` | silent |
| `/KEEPDATA=1` or `/KEEPDATA=0` | keep or delete `data\`, `.env` and `config\store_overrides.yaml`. Default when silent: `1` (keep). Given without `/S`, the question isn't asked |

Examples:

```bat
amazon_agent-Setup-0.5.0.exe /S /SCHEDULE=0 /PYTHON=download
"%LOCALAPPDATA%\Programs\amazon_agent\uninstall.exe" /S /KEEPDATA=0
```

Exit codes. Setup and uninstaller: 0 = done, 1 = cancelled by the user, 2 = stopped by Setup (bad switch, folder refused, a run is going, `install.ps1` failed; the reason is in `data\logs\install.log` when it got that far). `install.ps1`: 0 = done, 10 = done but the nightly task couldn't be registered (Setup says so and carries on), 1 = failed. The uninstaller copies itself to `%TEMP%` and returns at once. To wait for it (CI), add `_?=<install folder>` as the very last argument, without quotes: it then runs in place and returns when done, but leaves `uninstall.exe` (and so the folder) behind.

## Pinned Python

For PCs without Python 3.11 or newer, `install.ps1` downloads Python 3.13.17 (64-bit) from python.org, checks its SHA-256 with `Get-FileHash` and refuses to run a file that doesn't match:

- URL: `https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe`
- SHA-256: `5da012101ba2e17113a9a1cd901e9ce1441086f2b7ecb5de06ec94163899a190`
- Installed for the user only: `/quiet InstallAllUsers=0 Include_launcher=1 InstallLauncherAllUsers=0 Include_test=0 Include_doc=0 Shortcuts=0 PrependPath=0`, then `%LOCALAPPDATA%\Programs\Python\Python313\python.exe` is used. Python's own log goes to `data\logs\python_install.log`.

To move the pin: change `$PinnedPythonVersion`, `$PinnedPythonUrl`, `$PinnedPythonSha256` (from python.org's release page) and `$PinnedPythonExe` in `install.ps1`, and the same values in `tests/test_installer_files.py`.

## Repair by hand

Run Setup again. Or, in the install folder: `powershell -NoProfile -ExecutionPolicy Bypass -File installer\install.ps1 -Python auto -Schedule 1`.

## Tests

`tests/test_installer_files.py` (Linux): line endings, the pinned Python, the file list against the contract, install and uninstall lists agreeing, the icon matching `make_icon.py`, and a real build when `makensis` is installed (the build log must list every expected file). The Windows behaviour itself is tested on a real Windows runner.
