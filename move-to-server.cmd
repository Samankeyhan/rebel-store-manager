@echo off
rem Move day: closes the app here and moves its data to the server (docs\RUNNING-server.md, section 15). The day before: move-to-server.cmd --rehearse
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The Python environment was not found in %CD%\.venv - this is not the laptop with the app.
  pause
  exit /b 2
)
set PYTHONUTF8=1
".venv\Scripts\python.exe" -m tools.server.move %*
set CODE=%ERRORLEVEL%
echo.
pause
exit /b %CODE%
