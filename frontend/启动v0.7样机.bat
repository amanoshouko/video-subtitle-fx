@echo off
setlocal
cd /d "%~dp0"
set PYTHONPATH=
set PYTHONHOME=
set PYTHONDONTWRITEBYTECODE=1
"%~dp0..\python\python.exe" -B -u "%~dp0server.py" --desktop
if errorlevel 1 pause
