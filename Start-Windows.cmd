@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_windows.ps1" %*
if errorlevel 1 (
  echo.
  echo Setup or startup failed. Check the message above, then run Start-Windows again.
  pause
  exit /b 1
)
