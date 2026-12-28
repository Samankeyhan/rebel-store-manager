@echo off
rem Double-click to start the app. Extra options are passed on, e.g.: start-rebel.cmd --rebuild
cd /d "%~dp0"
rem After a power cut during an update, code and database may not fit together. This check needs nothing that could be broken then.
if not exist "data\logs\update-state.json" goto start
"%SystemRoot%\System32\findstr.exe" /r /c:".restarted.: true" "data\logs\update-state.json" >nul 2>&1 && goto start
echo THE APP WAS NOT STARTED: an update did not finish.
echo.
echo   If an update is running in another window, wait for it. It starts the app itself.
echo   If not ^(the power went off, or the window was closed^): double-click recover-rebel.cmd
echo   It goes back to the version and the data from before that update, and starts the app.
echo.
pause
exit /b 1
:start
rem After the move to the server the database here is old (a practice copy, with REBEL_DB, may still be opened).
if defined REBEL_DB goto python
if not exist "data\moved-to-server.json" goto python
echo THE APP WAS NOT STARTED: the shop's data is on the server now, and what is here is old.
echo.
echo   Work on the server, in the browser.
echo   If the move did not go through: double-click move-to-server.cmd again.
echo   To go back to this laptop: double-click back-to-laptop.cmd
echo.
pause
exit /b 1
:python
if not exist ".venv\Scripts\python.exe" (
  echo The Python environment was not found in %CD%\.venv
  echo Open PowerShell in this folder and run these two commands, then double-click this file again:
  echo   python -m venv .venv
  echo   .venv\Scripts\pip install -r requirements.txt
  pause
  exit /b 2
)
".venv\Scripts\python.exe" -m tools.run_app %*
set CODE=%ERRORLEVEL%
if not "%CODE%"=="0" (
  echo.
  echo Something went wrong ^(see the message above^). Nothing was changed in your data.
  pause
) else (
  timeout /t 6 >nul
)
exit /b %CODE%
