@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run-experiment.ps1"
set "BOLT_RUN_EXIT=%ERRORLEVEL%"
echo.
pause
exit /b %BOLT_RUN_EXIT%
