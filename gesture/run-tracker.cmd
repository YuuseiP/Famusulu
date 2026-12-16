@echo off
rem Dev launcher: runs the gesture tracker from source. Extra arguments are passed through,
rem e.g. run-tracker.cmd --dry-run   or   run-tracker.cmd --camera 1
cd /d "%~dp0"
uv run python -m famu_gesture %*
