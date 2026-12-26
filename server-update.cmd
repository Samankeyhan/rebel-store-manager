@echo off
rem Double-click to send the newest release to the server and update it there (docs\RUNNING-server.md, section 9).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The Python environment was not found in %CD%\.venv - run start-rebel.cmd first.
  pause
  exit /b 2
)
set PYTHONUTF8=1
".venv\Scripts\python.exe" -m tools.server.send_update %*
set CODE=%ERRORLEVEL%
echo.
pause
exit /b %CODE%
