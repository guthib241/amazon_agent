; amazon_agent Setup (NSIS 3, Unicode). Build it with installer/build.sh, which defines:
;   VERSION    the agent's version, e.g. 0.5.0 (from amazon_agent/__init__.py)
;   VERSION4   the same with four numbers, e.g. 0.5.0.0 (Windows file version)
;   STAGE      a folder holding the files to install, laid out as in the install folder
;   OUTFILE    where to write the Setup .exe
;
; Setup switches:  /S  /SCHEDULE=1|0  /PYTHON=auto|download  /NOLAUNCH  /D=<folder> (always last)
; Uninstaller:     /S  /KEEPDATA=1|0
; Exit codes: 0 = done, 1 = cancelled by the user, 2 = stopped (the reason was shown, or is in the setup log).
;
; Installs for the current Windows user only (no admin rights): %LOCALAPPDATA%\Programs\amazon_agent.
; An update is a newer Setup run over an existing install: data\, .env and the API key (Windows Credential
; Manager) are kept, and data\templates files are only added when missing.

Unicode true
ManifestDPIAware true
RequestExecutionLevel user
SetCompressor /SOLID lzma

!ifndef VERSION
  !error "VERSION is not defined. Build with installer/build.sh."
!endif
!ifndef VERSION4
  !error "VERSION4 is not defined. Build with installer/build.sh."
!endif
!ifndef STAGE
  !error "STAGE is not defined. Build with installer/build.sh."
!endif
!ifndef OUTFILE
  !error "OUTFILE is not defined. Build with installer/build.sh."
!endif

!define APP_NAME "amazon_agent"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\amazon_agent"
!define TASK_NAME "amazon_agent"
!define LOG_FILE "data\logs\install.log"
!define MAX_FOLDER_LENGTH 120

Name "${APP_NAME}"
Caption "${APP_NAME} ${VERSION} Setup"
UninstallCaption "${APP_NAME} Uninstall"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\amazon_agent"
InstallDirRegKey HKCU "${UNINST_KEY}" "InstallLocation"
BrandingText "${APP_NAME} ${VERSION}"
ShowInstDetails show
ShowUninstDetails show

!include MUI2.nsh
!include LogicLib.nsh
!include FileFunc.nsh
!include nsDialogs.nsh
!include WinVer.nsh
!include TextFunc.nsh

Var Schedule          ; "1" = set up the nightly run
Var ScheduleGiven     ; "1" = /SCHEDULE= was on the command line, so the box starts as it says
Var ScheduleDir       ; the folder the "Nightly run" page last looked at (the box is set once per folder)
Var TaskOn            ; "1" = updating, and the nightly run is on now (scheduled task there and not turned off)
Var ScheduleStart     ; how the box started for this folder ("1" = ticked)
Var RemoveTask        ; "1" = the seller unticked the box for a nightly run that is on now: turn it off
Var PythonMode        ; "auto" or "download"
Var NoLaunch          ; "1" = don't open the app at the end
Var ScheduleBox       ; the checkbox on the "Nightly run" page
Var InstallOk         ; "1" once everything is installed
Var PowerShell        ; full path of Windows PowerShell 5.1 (64-bit where Windows is 64-bit)
Var KeepData          ; uninstaller: "1" = keep data\ and .env
Var KeepDataGiven     ; uninstaller: "1" = /KEEPDATA was on the command line, so don't ask
Var LogStart          ; size of the setup log before install.ps1 ran: only what this run wrote is shown
Var Tail1
Var Tail2
Var Tail3
Var Tail4
Var Tail5
Var Tail6

; ------------------------------------------------------------------ pages
!define MUI_ICON "${STAGE}\amazon_agent.ico"
!define MUI_UNICON "${STAGE}\amazon_agent.ico"
!define MUI_ABORTWARNING
!define MUI_ABORTWARNING_TEXT "Stop setting up amazon_agent? You can run Setup again at any time."

!define MUI_WELCOMEPAGE_TITLE "Welcome to amazon_agent"
!define MUI_WELCOMEPAGE_TEXT "This sets up amazon_agent, your keyword research and listing helper, on this PC, for your Windows user only (no admin rights needed).$\r$\n$\r$\nSetup needs the internet for a few minutes: it downloads the packages the agent uses, and Python from python.org if this PC doesn't have it yet.$\r$\n$\r$\nAlready installed? Setup updates it and keeps your products, drafts, settings and API key."
!insertmacro MUI_PAGE_WELCOME

!define MUI_DIRECTORYPAGE_TEXT_TOP "Setup installs amazon_agent in this folder. Your products, drafts and logs are kept here too (in its data folder). Most people keep the folder suggested here."
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE DirectoryLeave
!insertmacro MUI_PAGE_DIRECTORY

Page custom SchedulePageShow SchedulePageLeave

!define MUI_INSTFILESPAGE_FINISHHEADER_TEXT "amazon_agent is installed"
!define MUI_INSTFILESPAGE_FINISHHEADER_SUBTEXT "Click Next to finish."
!define MUI_INSTFILESPAGE_ABORTHEADER_TEXT "Setup did not finish"
!define MUI_INSTFILESPAGE_ABORTHEADER_SUBTEXT "Nothing of yours was deleted. Fix the problem shown, then run Setup again."
!insertmacro MUI_PAGE_INSTFILES

!define MUI_FINISHPAGE_TITLE "amazon_agent is ready"
!define MUI_FINISHPAGE_TEXT "Open amazon_agent any time from the Start menu or the amazon_agent icon on your desktop. It opens in its own window.$\r$\n$\r$\nThe first time, it asks for your Anthropic API key."
!define MUI_FINISHPAGE_TEXT_LARGE
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Open amazon_agent now"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp
!define MUI_PAGE_CUSTOMFUNCTION_PRE FinishPagePre
!define MUI_PAGE_CUSTOMFUNCTION_SHOW FinishPageShow
!insertmacro MUI_PAGE_FINISH

!define MUI_UNCONFIRMPAGE_TEXT_TOP "amazon_agent will be removed from this PC. Your API key stays in Windows Credential Manager: to remove it, use Settings in the app before you uninstall."
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

VIProductVersion "${VERSION4}"
VIFileVersion "${VERSION4}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "ProductName" "${APP_NAME}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "FileDescription" "${APP_NAME} Setup"
VIAddVersionKey /LANG=${LANG_ENGLISH} "CompanyName" "${APP_NAME}"
VIAddVersionKey /LANG=${LANG_ENGLISH} "LegalCopyright" "${APP_NAME}"

; ------------------------------------------------------------------ helpers used by Setup and the uninstaller
!macro FIND_POWERSHELL un
Function ${un}FindPowerShell
  ; Setup is a 32-bit program: "Sysnative" reaches the 64-bit PowerShell on 64-bit Windows.
  StrCpy $PowerShell "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
  ${IfNot} ${FileExists} "$PowerShell"
    StrCpy $PowerShell "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe"
  ${EndIf}
FunctionEnd
!macroend
!insertmacro FIND_POWERSHELL ""
!insertmacro FIND_POWERSHELL "un."

!macro STOP_RUNNING_AGENT un
Function ${un}StopRunningAgent
  ; Closes a running control panel ("amazon_agent app --stop") and waits for a running nightly run, so no file
  ; is in use while it is replaced or removed. Answers of "app --stop": 0 = closed or nothing was open,
  ; 3 = a run is going (not closed), 1 = couldn't close. An older agent without "app" answers 2: nothing to close.
  ; First a quick check that the agent can start from its .venv at all: after a failed install (no packages yet)
  ; or with a broken .venv it can't, so no control panel can be open, and "app --stop" would fail with 1 too.
  ${If} ${FileExists} "$INSTDIR\.venv\Scripts\python.exe"
  ${AndIf} ${FileExists} "$INSTDIR\amazon_agent\__main__.py"
    SetOutPath "$INSTDIR"
    nsExec::ExecToStack /TIMEOUT=60000 '"$INSTDIR\.venv\Scripts\python.exe" -c "import amazon_agent.cli"'
    Pop $0
    Pop $1
    SetOutPath "$TEMP"
    ${If} $0 != "0"
    ${AndIf} $0 != "timeout"
      DetailPrint "(amazon_agent can't start from its .venv folder (answer $0), so it isn't open. Going on.)"
      Goto panel_done
    ${EndIf}
    panel_again:
    DetailPrint "Closing amazon_agent if it is open..."
    SetOutPath "$INSTDIR"
    nsExec::ExecToLog /TIMEOUT=90000 '"$INSTDIR\.venv\Scripts\python.exe" -m amazon_agent app --stop'
    Pop $0
    SetOutPath "$TEMP"
    ${If} $0 == "3"
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "amazon_agent is in the middle of a run (or a command in a command window) right now.$\r$\n$\r$\nWait until the run has finished (or pause it in the app), or close that command window, then click Retry.$\r$\nClick Cancel to stop here; you can run this again later." /SD IDCANCEL IDRETRY panel_again
      SetErrorLevel 2
      Abort "Stopped: amazon_agent is in the middle of a run (or a command in a command window). Try again when it has finished."
    ${ElseIf} $0 == "1"
    ${OrIf} $0 == "timeout"
      MessageBox MB_ABORTRETRYIGNORE|MB_ICONEXCLAMATION "amazon_agent couldn't be closed.$\r$\n$\r$\nRetry: close amazon_agent's window first, then try again.$\r$\nIgnore: go on anyway (a few files may stay in use until you restart the PC).$\r$\nAbort: stop here; you can run this again later." /SD IDABORT IDRETRY panel_again IDIGNORE panel_done
      SetErrorLevel 2
      Abort "Stopped: amazon_agent couldn't be closed."
    ${ElseIf} $0 != "0"
      DetailPrint "(Couldn't ask amazon_agent to close: answer $0. Going on.)"
    ${EndIf}
    panel_done:
  ${EndIf}

  task_again:
  nsExec::ExecToStack `"$PowerShell" -NoProfile -NonInteractive -InputFormat None -ExecutionPolicy Bypass -Command "$$t = Get-ScheduledTask -TaskName '${TASK_NAME}' -ErrorAction SilentlyContinue; if ($$t -and $$t.State -eq 'Running') { exit 3 }; exit 0"`
  Pop $0
  Pop $1
  ${If} $0 == "3"
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "amazon_agent is doing its nightly run right now.$\r$\n$\r$\nWait until it has finished (usually a few minutes), then click Retry.$\r$\nClick Cancel to stop here; you can run this again later." /SD IDCANCEL IDRETRY task_again
    SetErrorLevel 2
    Abort "Stopped: amazon_agent is doing its nightly run. Try again when it has finished."
  ${EndIf}
FunctionEnd
!macroend
!insertmacro STOP_RUNNING_AGENT ""
!insertmacro STOP_RUNNING_AGENT "un."

; ------------------------------------------------------------------ Setup
Function .onInit
  System::Call 'kernel32::CreateMutex(p 0, i 0, t "amazon_agent_setup") p .r1 ?e'
  Pop $0
  ${If} $0 = 183
    MessageBox MB_OK|MB_ICONINFORMATION "amazon_agent Setup is already open." /SD IDOK
    SetErrorLevel 2
    Quit
  ${EndIf}

  ${IfNot} ${AtLeastWin10}
    MessageBox MB_YESNO|MB_ICONEXCLAMATION "amazon_agent is made for Windows 10 and Windows 11. It may not work on this version of Windows.$\r$\n$\r$\nInstall it anyway?" /SD IDYES IDYES windows_ok
    SetErrorLevel 2
    Quit
    windows_ok:
  ${EndIf}

  StrCpy $InstallOk "0"
  StrCpy $PythonMode "auto"
  StrCpy $NoLaunch "0"
  StrCpy $Schedule "1"
  ${If} ${Silent}
    StrCpy $Schedule "0"
  ${EndIf}
  StrCpy $ScheduleGiven "0"
  StrCpy $ScheduleDir ""
  StrCpy $TaskOn "0"
  StrCpy $ScheduleStart "0"
  StrCpy $RemoveTask "0"

  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/SCHEDULE=" $R1
  ${IfNot} ${Errors}
    ${If} $R1 == "1"
    ${OrIf} $R1 == "0"
      StrCpy $Schedule $R1
      StrCpy $ScheduleGiven "1"
    ${Else}
      MessageBox MB_OK|MB_ICONSTOP "Unknown setting /SCHEDULE=$R1. Use /SCHEDULE=1 or /SCHEDULE=0." /SD IDOK
      SetErrorLevel 2
      Quit
    ${EndIf}
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/PYTHON=" $R1
  ${IfNot} ${Errors}
    ${If} $R1 == "auto"
      StrCpy $PythonMode "auto"
    ${ElseIf} $R1 == "download"
      StrCpy $PythonMode "download"
    ${Else}
      MessageBox MB_OK|MB_ICONSTOP "Unknown setting /PYTHON=$R1. Use /PYTHON=auto or /PYTHON=download." /SD IDOK
      SetErrorLevel 2
      Quit
    ${EndIf}
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/NOLAUNCH" $R1
  ${IfNot} ${Errors}
    StrCpy $NoLaunch "1"
  ${EndIf}

  Call FindPowerShell
FunctionEnd

Function IsInsideFolder
  ; $3 = "1" when $INSTDIR is inside the folder $2 (not the folder itself), else "0". Uses $4 and $5.
  StrCpy $3 "0"
  StrLen $4 "$2"
  ${If} $4 > 2
    StrCpy $5 "$INSTDIR" $4
    ${If} $5 == "$2"
      StrCpy $5 "$INSTDIR" 1 $4
      ${If} $5 == "\"
        StrCpy $3 "1"
      ${EndIf}
    ${EndIf}
  ${EndIf}
FunctionEnd

Function CheckInstallFolder
  ; $0 = "" when $INSTDIR can be used: a new or empty folder inside your own user folder, or an earlier
  ; amazon_agent there (also one whose program was uninstalled but whose data was kept). Otherwise the reason.
  StrCpy $0 ""
  StrLen $1 "$INSTDIR"
  ${If} $1 > ${MAX_FOLDER_LENGTH}
    StrCpy $0 "This folder path is too long for Python's files. Choose a shorter one, for example $LOCALAPPDATA\Programs\amazon_agent."
    Return
  ${EndIf}
  ; Only inside your own user folder: elsewhere (for example C:\amazon_agent or D:\amazon_agent) other Windows
  ; users of this PC could usually read your settings or change the agent's program files.
  StrCpy $2 0
  ${DoWhile} $2 < $1
    StrCpy $3 "$INSTDIR" 3 $2
    ${If} $3 == "\.."
      StrCpy $0 "Write the folder without '..' in it, for example $LOCALAPPDATA\Programs\amazon_agent."
      Return
    ${EndIf}
    IntOp $2 $2 + 1
  ${Loop}
  StrCpy $2 "$PROFILE"
  Call IsInsideFolder
  ${If} $3 != "1"
    StrCpy $2 "$LOCALAPPDATA"
    Call IsInsideFolder
  ${EndIf}
  ${If} $3 != "1"
    StrCpy $0 "Choose a folder inside your own Windows user folder ($PROFILE), for example $LOCALAPPDATA\Programs\amazon_agent.$\r$\n$\r$\nOther folders on this PC can usually be changed by other Windows users too, and amazon_agent keeps your settings in its folder."
    Return
  ${EndIf}
  ${If} ${FileExists} "$INSTDIR\.git"
    StrCpy $0 "This folder holds amazon_agent's source code (it has a .git folder). Choose another folder, for example $LOCALAPPDATA\Programs\amazon_agent."
    Return
  ${EndIf}
  ; An earlier amazon_agent: installed, or uninstalled with your data kept (data\ and .env are left then).
  ${If} ${FileExists} "$INSTDIR\amazon_agent\__init__.py"
  ${OrIf} ${FileExists} "$INSTDIR\uninstall.exe"
  ${OrIf} ${FileExists} "$INSTDIR\launch_app.pyw"
  ${OrIf} ${FileExists} "$INSTDIR\data\templates\product_card.yaml"
  ${OrIf} ${FileExists} "$INSTDIR\data\logs\install.log"
  ${OrIf} ${FileExists} "$INSTDIR\data\state\ledger.sqlite"
    Return
  ${EndIf}
  ClearErrors
  FindFirst $1 $2 "$INSTDIR\*.*"
  ${DoUntil} $2 == ""
    ${If} $2 != "."
    ${AndIf} $2 != ".."
      StrCpy $0 "This folder already has other files in it. Choose a new or empty folder, for example one that ends in \amazon_agent."
      ${Break}
    ${EndIf}
    FindNext $1 $2
  ${Loop}
  FindClose $1
FunctionEnd

Function DirectoryLeave
  Call CheckInstallFolder
  ${If} $0 != ""
    MessageBox MB_OK|MB_ICONEXCLAMATION "$0" /SD IDOK
    Abort
  ${EndIf}
FunctionEnd

Function CheckNightlyRun
  ; $TaskOn = "1" when the scheduled task "amazon_agent" is there and not turned off, else "0".
  StrCpy $TaskOn "0"
  nsExec::ExecToStack `"$PowerShell" -NoProfile -NonInteractive -InputFormat None -ExecutionPolicy Bypass -Command "$$t = Get-ScheduledTask -TaskName '${TASK_NAME}' -ErrorAction SilentlyContinue; if ($$t -and $$t.State -ne 'Disabled') { exit 0 }; exit 1"`
  Pop $0
  Pop $1
  ${If} $0 == "0"
    StrCpy $TaskOn "1"
  ${EndIf}
FunctionEnd

Function SchedulePageShow
  ; The box starts as the seller left things: on an update it shows whether the nightly run is on now (an
  ; update never turns it back on, or resets its time, by itself). A new install starts ticked.
  ${If} $ScheduleDir != $INSTDIR
    StrCpy $ScheduleDir $INSTDIR
    StrCpy $TaskOn "0"
    ${If} ${FileExists} "$INSTDIR\amazon_agent\__init__.py"
    ${OrIf} ${FileExists} "$INSTDIR\uninstall.exe"
      Call CheckNightlyRun
      ${If} $ScheduleGiven != "1"
        StrCpy $Schedule $TaskOn
      ${EndIf}
    ${ElseIf} $ScheduleGiven != "1"
      StrCpy $Schedule "1"
    ${EndIf}
    StrCpy $ScheduleStart $Schedule
  ${EndIf}

  !insertmacro MUI_HEADER_TEXT "Nightly run" "Choose whether amazon_agent works by itself every night."
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${NSD_CreateLabel} 0 0 100% 88u "Every night, and a few minutes after you log on (so a night when the PC was off is caught up), the agent can read your new keyword files and prepare new listing drafts by itself. It stays within your AI spending limits.$\r$\n$\r$\nIt never changes anything on Amazon: you approve and publish every listing yourself. You can change this later in the app under Settings > Schedule."
  Pop $0
  ${NSD_CreateCheckbox} 0 96u 100% 14u "Run the agent every night (recommended)"
  Pop $ScheduleBox
  ${If} $Schedule == "1"
    ${NSD_Check} $ScheduleBox
  ${EndIf}
  ${If} ${FileExists} "$INSTDIR\amazon_agent\__init__.py"
  ${OrIf} ${FileExists} "$INSTDIR\uninstall.exe"
    ${If} $TaskOn == "1"
      ${NSD_CreateLabel} 0 114u 100% 26u "amazon_agent is already installed and its nightly run is on. Untick the box to turn it off. Left ticked, it keeps the time you chose in the app."
    ${Else}
      ${NSD_CreateLabel} 0 114u 100% 26u "amazon_agent is already installed and its nightly run is off. Tick the box to turn it on."
    ${EndIf}
    Pop $0
  ${EndIf}
  nsDialogs::Show
FunctionEnd

Function SchedulePageLeave
  ; Unticking the box turns off a nightly run that is on now. Nothing else here ever removes it: not a
  ; silent install, and not /SCHEDULE=0.
  ${NSD_GetState} $ScheduleBox $0
  StrCpy $RemoveTask "0"
  ${If} $0 == ${BST_CHECKED}
    StrCpy $Schedule "1"
  ${Else}
    StrCpy $Schedule "0"
    ${If} $TaskOn == "1"
    ${AndIf} $ScheduleStart == "1"
      StrCpy $RemoveTask "1"
    ${EndIf}
  ${EndIf}
FunctionEnd

Function ReadLogTail
  ; $1 = the last 6 lines this run wrote to the setup log, without their time stamps (each cut to 105
  ; characters, so the message box stays under NSIS's 1024-character limit), or "" if there are none.
  ; install.ps1 writes its PROBLEM text as lines of at most 100 characters; its "Setup log: ..." line is left
  ; out (Setup shows the log's path anyway).
  StrCpy $Tail1 ""
  StrCpy $Tail2 ""
  StrCpy $Tail3 ""
  StrCpy $Tail4 ""
  StrCpy $Tail5 ""
  StrCpy $Tail6 ""
  StrCpy $1 ""
  ClearErrors
  FileOpen $2 "$INSTDIR\${LOG_FILE}" r
  ${If} ${Errors}
    Return
  ${EndIf}
  FileSeek $2 0 END $5
  ${If} $5 < $LogStart
    StrCpy $LogStart 0          ; install.ps1 started a new log (the old one was over 2 MB)
  ${EndIf}
  FileSeek $2 $LogStart SET
  ${Do}
    ClearErrors
    FileRead $2 $3
    ${If} ${Errors}
      ${Break}
    ${EndIf}
    ${TrimNewLines} $3 $3
    StrCpy $3 $3 105 21
    StrCpy $4 $3 11
    ${If} $4 == "Setup log: "
      ${Continue}
    ${EndIf}
    StrCpy $Tail1 $Tail2
    StrCpy $Tail2 $Tail3
    StrCpy $Tail3 $Tail4
    StrCpy $Tail4 $Tail5
    StrCpy $Tail5 $Tail6
    StrCpy $Tail6 "$3$\r$\n"
  ${Loop}
  FileClose $2
  StrCpy $1 "$Tail1$Tail2$Tail3$Tail4$Tail5$Tail6"
FunctionEnd

Section "amazon_agent" SecMain
  SectionIn RO

  Call CheckInstallFolder
  ${If} $0 != ""
    MessageBox MB_OK|MB_ICONSTOP "$0" /SD IDOK
    SetErrorLevel 2
    Abort "$0"
  ${EndIf}

  ; An update: close the running app first, so no file is in use.
  Call StopRunningAgent

  DetailPrint "Copying amazon_agent's files..."
  ; The agent's code is replaced as a whole, so no file from an older version stays behind.
  ; data\, .env, .venv and config\ (your own settings) are never removed here.
  RMDir /r "$INSTDIR\amazon_agent"
  RMDir /r "$INSTDIR\installer"

  SetOutPath "$INSTDIR\amazon_agent"
  File /r "${STAGE}\amazon_agent\*"
  SetOutPath "$INSTDIR\scripts"
  File /r "${STAGE}\scripts\*"
  SetOutPath "$INSTDIR\docs"
  File /r "${STAGE}\docs\*"
  SetOutPath "$INSTDIR\config"
  File "${STAGE}\config\store_overrides.example.yaml"
  SetOutPath "$INSTDIR\installer"
  File "${STAGE}\installer\install.ps1"
  SetOutPath "$INSTDIR"
  File "${STAGE}\README.md"
  File "${STAGE}\LICENSE"
  File "${STAGE}\requirements.txt"
  File "${STAGE}\pyproject.toml"
  File "${STAGE}\.env.example"
  File "${STAGE}\agent.bat"
  File "${STAGE}\Start amazon_agent.bat"
  File "${STAGE}\launch_app.pyw"
  File "${STAGE}\amazon_agent.ico"

  ; Templates: only files that aren't there yet, so your own edits are never replaced.
  SetOverwrite off
  SetOutPath "$INSTDIR\data\templates"
  File /r "${STAGE}\data\templates\*"
  SetOverwrite on

  ; Registered before the long step, so a half-finished install can still be removed in Settings > Apps.
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${APP_NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\amazon_agent.ico"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1

  ${If} $RemoveTask == "1"
    DetailPrint "Turning the nightly run off (you unticked it)..."
    nsExec::ExecToStack '"$SYSDIR\schtasks.exe" /Delete /TN ${TASK_NAME} /F'
    Pop $0
    Pop $1
    ${If} $0 == "0"
      DetailPrint "The nightly run is off now."
    ${Else}
      DetailPrint "The nightly run couldn't be turned off here (answer $0). You can turn it off in the app: Settings > Schedule."
    ${EndIf}
  ${EndIf}

  DetailPrint "Setting up Python and the packages amazon_agent needs. This needs the internet and can take a few minutes..."
  StrCpy $LogStart 0
  ClearErrors
  FileOpen $2 "$INSTDIR\${LOG_FILE}" r
  ${IfNot} ${Errors}
    FileSeek $2 0 END $LogStart
    FileClose $2
  ${EndIf}
  SetOutPath "$INSTDIR"
  nsExec::ExecToLog '"$PowerShell" -NoProfile -NonInteractive -InputFormat None -ExecutionPolicy Bypass -File "$INSTDIR\installer\install.ps1" -InstallDir "$INSTDIR" -Python $PythonMode -Schedule $Schedule'
  Pop $0
  SetOutPath "$TEMP"
  ${If} $0 == "10"
    MessageBox MB_OK|MB_ICONEXCLAMATION "amazon_agent is installed, but the nightly run couldn't be set up.$\r$\n$\r$\nYou can turn it on later in the app: Settings > Schedule." /SD IDOK
  ${ElseIf} $0 != "0"
    Call ReadLogTail
    ${If} $0 == "error"
      StrCpy $1 "Windows PowerShell couldn't be started.$\r$\n"
    ${ElseIf} $1 == ""
      StrCpy $1 "(Nothing. Windows may be blocking PowerShell scripts on this PC.)$\r$\n"
    ${EndIf}
    DetailPrint "Setup could not finish (answer $0). Setup log: $INSTDIR\${LOG_FILE}"
    MessageBox MB_OK|MB_ICONSTOP "Setup could not finish setting up amazon_agent.$\r$\n$\r$\nLast lines of the setup log:$\r$\n$1$\r$\nFull log: $INSTDIR\${LOG_FILE}$\r$\n$\r$\nYour files are kept. Fix the problem shown above (most often the internet connection), then run Setup again." /SD IDOK
    SetErrorLevel 2
    Abort "Setup could not finish. Setup log: $INSTDIR\${LOG_FILE}"
  ${EndIf}

  DetailPrint "Making the shortcuts..."
  SetOutPath "$INSTDIR"
  CreateShortcut "$SMPROGRAMS\amazon_agent.lnk" "$INSTDIR\.venv\Scripts\pythonw.exe" '"$INSTDIR\launch_app.pyw"' "$INSTDIR\amazon_agent.ico" 0 SW_SHOWNORMAL "" "Open amazon_agent"
  CreateShortcut "$DESKTOP\amazon_agent.lnk" "$INSTDIR\.venv\Scripts\pythonw.exe" '"$INSTDIR\launch_app.pyw"' "$INSTDIR\amazon_agent.ico" 0 SW_SHOWNORMAL "" "Open amazon_agent"
  CreateShortcut "$SMPROGRAMS\amazon_agent (command window).lnk" "$SYSDIR\cmd.exe" '/k agent.bat' "$INSTDIR\amazon_agent.ico" 0 SW_SHOWNORMAL "" "A command window for agent.bat commands"
  SetOutPath "$TEMP"

  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINST_KEY}" "EstimatedSize" "$0"

  StrCpy $InstallOk "1"
  DetailPrint "amazon_agent ${VERSION} is installed in $INSTDIR"
SectionEnd

Function FinishPagePre
  ${If} $InstallOk != "1"
    Abort
  ${EndIf}
FunctionEnd

Function FinishPageShow
  ${If} $NoLaunch == "1"
    ${NSD_Uncheck} $mui.FinishPage.Run
  ${EndIf}
FunctionEnd

Function LaunchApp
  ; Same as the Start-menu shortcut. Silent installs never get here (no finish page).
  ${If} $InstallOk == "1"
  ${AndIf} $NoLaunch != "1"
    SetOutPath "$INSTDIR"
    Exec '"$INSTDIR\.venv\Scripts\pythonw.exe" "$INSTDIR\launch_app.pyw"'
    SetOutPath "$TEMP"
  ${EndIf}
FunctionEnd

; ------------------------------------------------------------------ Uninstaller
!macro REMOVE_FOLDER path
  ; RMDir /r of a folder that isn't there would set the error flag, which here means "a file is in use".
  ${If} ${FileExists} "${path}\*.*"
    RMDir /r "${path}"
  ${EndIf}
!macroend

Function un.onInit
  StrCpy $KeepData "1"
  StrCpy $KeepDataGiven "0"
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/KEEPDATA=" $R1
  ${IfNot} ${Errors}
    ${If} $R1 == "1"
    ${OrIf} $R1 == "0"
      StrCpy $KeepData $R1
      StrCpy $KeepDataGiven "1"
    ${Else}
      MessageBox MB_OK|MB_ICONSTOP "Unknown setting /KEEPDATA=$R1. Use /KEEPDATA=1 (keep your data) or /KEEPDATA=0." /SD IDOK
      SetErrorLevel 2
      Quit
    ${EndIf}
  ${EndIf}
  Call un.FindPowerShell
FunctionEnd

Section "Uninstall"
  Call un.StopRunningAgent

  ${IfNot} ${Silent}
  ${AndIf} $KeepDataGiven != "1"
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Also delete your products, drafts and logs (the data folder) and your settings (.env)?$\r$\n$\r$\nClick No to keep them in $INSTDIR. Installing amazon_agent again in the same folder picks them up again." /SD IDNO IDYES delete_data
    StrCpy $KeepData "1"
    Goto data_decided
    delete_data:
    StrCpy $KeepData "0"
    data_decided:
  ${EndIf}

  DetailPrint "Removing the nightly run..."
  nsExec::ExecToStack '"$SYSDIR\schtasks.exe" /Delete /TN ${TASK_NAME} /F'
  Pop $0
  Pop $1
  ${If} $0 == "0"
    DetailPrint "Removed the nightly run (scheduled task '${TASK_NAME}')."
  ${Else}
    DetailPrint "There was no nightly run to remove."
  ${EndIf}

  Delete "$SMPROGRAMS\amazon_agent.lnk"
  Delete "$SMPROGRAMS\amazon_agent (command window).lnk"
  Delete "$DESKTOP\amazon_agent.lnk"
  DeleteRegKey HKCU "${UNINST_KEY}"

  DetailPrint "Removing amazon_agent's program files..."
  SetOutPath "$TEMP"
  ClearErrors
  !insertmacro REMOVE_FOLDER "$INSTDIR\amazon_agent"
  !insertmacro REMOVE_FOLDER "$INSTDIR\scripts"
  !insertmacro REMOVE_FOLDER "$INSTDIR\.venv"
  !insertmacro REMOVE_FOLDER "$INSTDIR\installer"
  !insertmacro REMOVE_FOLDER "$INSTDIR\docs"
  Delete "$INSTDIR\config\store_overrides.example.yaml"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\requirements.txt"
  Delete "$INSTDIR\pyproject.toml"
  Delete "$INSTDIR\.env.example"
  Delete "$INSTDIR\agent.bat"
  Delete "$INSTDIR\Start amazon_agent.bat"
  Delete "$INSTDIR\launch_app.pyw"
  Delete "$INSTDIR\amazon_agent.ico"
  ${If} ${Errors}
    DetailPrint "Some program files are still in use and were left in $INSTDIR. Restart the PC, then delete that folder."
  ${EndIf}
  ; Last, and not counted above: run in place with _?= (so a script can wait for it), it can't delete itself.
  Delete "$INSTDIR\uninstall.exe"

  ${If} $KeepData == "0"
    DetailPrint "Deleting your data folder and settings..."
    RMDir /r "$INSTDIR\data"
    Delete "$INSTDIR\.env"
    Delete "$INSTDIR\config\store_overrides.yaml"
  ${Else}
    DetailPrint "Kept your products, drafts, logs and settings in $INSTDIR"
  ${EndIf}
  RMDir "$INSTDIR\config"
  RMDir "$INSTDIR"

  DetailPrint "Your Anthropic API key stays in Windows Credential Manager (remove it there if you no longer need it)."
  ${If} $KeepData == "1"
  ${AndIfNot} ${Silent}
    MessageBox MB_OK|MB_ICONINFORMATION "amazon_agent is removed.$\r$\n$\r$\nYour products, drafts, logs and settings were kept in:$\r$\n$INSTDIR$\r$\n$\r$\nInstall amazon_agent again in the same folder to pick them up, or delete that folder if you don't need them." /SD IDOK
  ${EndIf}
SectionEnd
