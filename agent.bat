@echo off
rem Shortcut: agent.bat <command>   e.g.  agent.bat new   agent.bat run   agent.bat status
rem Works from any folder: file names you type are looked up in the folder you are in.
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo First run scripts\setup_windows.bat once.
  exit /b 1
)
rem The agent's code is found next to this file. -P: never load Python code from the folder you are in.
set "PYTHONPATH=%~dp0."
"%~dp0.venv\Scripts\python.exe" -P -m amazon_agent %*
exit /b %ERRORLEVEL%
