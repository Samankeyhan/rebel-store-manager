@echo off
rem Double-click to make the release file for the server: dist\rebel-release-....tar (docs\RUNNING-server.md).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The Python environment was not found in %CD%\.venv - run start-rebel.cmd first.
  pause
  exit /b 2
)
set PYTHONUTF8=1
".venv\Scripts\python.exe" -m tools.server.make_release %*
set CODE=%ERRORLEVEL%
echo.
pause
exit /b %CODE%
