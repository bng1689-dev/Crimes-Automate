@echo off
chcp 65001 >nul
title CRIMES AUTO - Update
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Update.ps1"
if errorlevel 1 (
  echo.
  echo [X] Update failed - see messages above
  pause
)
