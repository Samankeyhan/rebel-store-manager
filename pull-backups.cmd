@echo off
rem Copies the backups of the server to this computer (docs\RUNNING-server.md). The first time it asks for the address and sets everything up;
rem from then on Windows runs it every 6 hours. It needs only itself and pull-backups.ps1, so a computer without the project can use the two files.
set SCRIPT=%~dp0tools\pull_backups\pull-backups.ps1
if not exist "%SCRIPT%" set SCRIPT=%~dp0pull-backups.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%" %*
set CODE=%ERRORLEVEL%
echo.
pause
exit /b %CODE%
