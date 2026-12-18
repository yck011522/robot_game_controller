@echo off
rem Reuse installed tools or install missing tools locally, then open the valid side-games explorer.
rem Optional flags are forwarded, e.g. start.cmd -NoInstall -NoBrowser -Port 4320
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
set "launchExit=%ERRORLEVEL%"
pause
exit /b %launchExit%
