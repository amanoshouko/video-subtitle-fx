@echo off
setlocal
cd /d "%~dp0"

rem 优先用项目自带的 Python，换到新电脑不用安装任何东西
if exist "%~dp0python\pythonw.exe" (
    start "" "%~dp0python\pythonw.exe" "%~dp0gui.py" %*
    exit /b 0
)

rem 自带的没了，退回系统里的 Python
set "PYW="
if exist "E:\python\pythonw.exe" set "PYW=E:\python\pythonw.exe"
if not defined PYW for %%P in (pythonw.exe) do if not "%%~$PATH:P"=="" set "PYW=%%~$PATH:P"
if not defined PYW goto nopyw
start "" "%PYW%" "%~dp0gui.py" %*
exit /b 0

:nopyw
echo.
echo   没找到 Python。
echo   项目应该自带 python\ 文件夹，如果它不见了，说明解压不完整。
echo.
pause
exit /b 1
