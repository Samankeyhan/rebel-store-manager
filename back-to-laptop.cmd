@echo off
rem Closes the app on the server and brings its data back to this laptop (docs\RUNNING-server.md, section 16).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The Python environment was not found in %CD%\.venv - this is not the laptop with the app.
  pause
  exit /b 2
)
set PYTHONUTF8=1
".venv\Scripts\python.exe" -m tools.server.move --back %*
set CODE=%ERRORLEVEL%
echo.
pause
exit /b %CODE%
