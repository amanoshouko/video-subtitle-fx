@echo off
setlocal
cd /d "%~dp0"
set PYTHONPATH=
set PYTHONHOME=
set PYTHONDONTWRITEBYTECODE=1
if not exist "%~dp0dist\index.html" (
  echo Offline frontend not found. Extract frontend-dist.zip at the project root.
  echo You can still launch the legacy GUI using the original launcher.
  pause
  exit /b 1
)
if exist "%~dp0..\python\pythonw.exe" (
  start "" "%~dp0..\python\pythonw.exe" -B "%~dp0server.py" --desktop
  exit /b 0
)
for %%P in (pythonw.exe) do if not "%%~$PATH:P"=="" (
  start "" "%%~$PATH:P" -B "%~dp0server.py" --desktop
  exit /b 0
)
echo Python not found. Use the project bundled Python or install Python 3.11.
pause
exit /b 1
