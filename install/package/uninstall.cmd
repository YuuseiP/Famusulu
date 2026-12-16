@echo off
if not exist "%~dp0app\launch.ps1" goto unzip
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0app\launch.ps1" -Uninstall %*
pause
exit /b %errorlevel%

:unzip
chcp 65001 >nul
echo 请先把整个压缩包解压出来，再双击解压后的 uninstall.cmd。
echo Please extract the whole zip first, then run uninstall.cmd from the extracted folder.
pause
exit /b 1
