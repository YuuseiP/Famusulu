@echo off
rem Dev launcher (source tree). Options: -CheckOnly, -NoLaunch, -Uninstall, or tracker arguments such as --camera 1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install\launch.ps1" %*
pause
