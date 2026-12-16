@echo off
setlocal
cd /d "%~dp0"
title 字幕工具 - 环境自检

echo ============================================
echo     字幕工具   环境自检
echo ============================================
echo.

if not exist "%~dp0python\python.exe" goto external

echo [1/3] 自带的 Python
"%~dp0python\python.exe" -c "import sys;print('        '+sys.version.split()[0]+'   '+sys.executable)"
if errorlevel 1 goto broken

echo [2/3] 依赖检查
"%~dp0python\python.exe" -c "import PIL,numpy,pykakasi,tkinter" 2>nul
if errorlevel 1 goto broken
echo         Pillow / numpy / pykakasi / tkinter  全部就位

echo [3/3] ffmpeg
if exist "%~dp0ffmpeg.exe" (
    echo         自带 ffmpeg.exe，没问题
) else (
    echo         [警告] 缺 ffmpeg.exe，出片会失败
)

echo.
echo ============================================
echo     一切就绪，双击「字幕工具.bat」就能用
echo ============================================
pause
exit /b 0

:broken
echo.
echo   [X] 自带的 Python 环境缺文件，通常是解压不完整。
echo       请重新解压一份完整的压缩包，不要在压缩包里直接双击运行。
echo.
pause
exit /b 1

:external
echo   [注意] 没找到自带的 python 文件夹，改查系统 Python。
echo.
set "PY="
where py >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if not defined PY (
    where python >nul 2>&1
    if not errorlevel 1 set "PY=python"
)
if not defined PY goto nopython

%PY% -c "import sys;print('       '+sys.version.split()[0]+'  '+sys.executable)"
%PY% -c "import PIL,numpy,pykakasi,tkinter" >nul 2>&1
if errorlevel 1 (
    echo       缺依赖，正在安装（需要联网）
    %PY% -m pip install pillow numpy pykakasi
    if errorlevel 1 goto pipfail
)
echo       依赖就绪
echo.
echo   可以去双击「字幕工具.bat」了。
pause
exit /b 0

:nopython
echo   这台电脑既没有自带 python 文件夹，也没装 Python。
echo   请重新解压完整的压缩包（正常包里应该带 python 文件夹）。
pause
exit /b 1

:pipfail
echo.
echo   [X] 依赖安装失败，一般是网络问题。换网络重试，或用国内镜像：
echo       python -m pip install pillow numpy pykakasi -i https://pypi.tuna.tsinghua.edu.cn/simple
pause
exit /b 1
