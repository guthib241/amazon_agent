@echo off
rem Optional: pass a time, e.g.  install_windows_task.bat 03:15
if "%~1"=="" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_windows_task.ps1"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_windows_task.ps1" -Time "%~1"
)
pause
