@echo off
cd /d "%~dp0"
"%~dp0python\python.exe" "%~dp0make_shortcut.py"
if errorlevel 1 goto fail
echo.
echo 好了，桌面上应该有「字幕工具」了。
pause
exit /b 0

:fail
echo.
echo 创建失败，看看上面的提示。
pause
exit /b 1
