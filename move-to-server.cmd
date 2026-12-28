@echo off
rem Move day, on the PC with the admin key: puts the last backup of the shop laptop on the server (docs\RUNNING-server.md, section 15).
rem   move-to-server.cmd --file "...\daily-....db"   the day before with --rehearse at the end. The data of this PC is never sent
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The Python environment was not found in %CD%\.venv - this is not the folder of the app.
  pause
  exit /b 2
)
set PYTHONUTF8=1
".venv\Scripts\python.exe" -m tools.server.move %*
set CODE=%ERRORLEVEL%
echo.
pause
exit /b %CODE%
