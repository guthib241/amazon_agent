@echo off
rem Double-click to open the amazon_agent control panel in your browser.
cd /d "%~dp0"
title amazon_agent
if not exist ".venv\Scripts\python.exe" (
  echo First run scripts\setup_windows.bat once.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m amazon_agent ui
pause
