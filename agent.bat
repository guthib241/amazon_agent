@echo off
rem Shortcut: agent.bat <command>   e.g.  agent.bat new   agent.bat run   agent.bat status
cd /d "%~dp0"
".venv\Scripts\python.exe" -m amazon_agent %*
