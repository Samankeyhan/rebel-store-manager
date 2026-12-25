@echo off
rem Double-click to make a manager, give a user a new password, or unlock a user. Works whether the app runs or not.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The Python environment was not found in %CD%\.venv - run start-rebel.cmd first.
  pause
  exit /b 2
)
".venv\Scripts\python.exe" -m tools.users %*
set CODE=%ERRORLEVEL%
echo.
pause
exit /b %CODE%
