@echo off
rem Double-click after an update was interrupted by a power cut or a closed window (docs\RUNNING.md, section 6b).
rem It goes back to the version and the data from before that update. Without an interrupted update it changes nothing.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The Python environment was not found in %CD%\.venv - ask the planning chat.
  pause
  exit /b 2
)
set PYTHONUTF8=1
if exist "data\logs\recover-update.py" (
  ".venv\Scripts\python.exe" -I data\logs\recover-update.py %*
) else (
  ".venv\Scripts\python.exe" -m tools.update_app --recover %*
)
set CODE=%ERRORLEVEL%
echo.
pause
exit /b %CODE%
