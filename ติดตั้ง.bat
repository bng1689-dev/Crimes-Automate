@echo off
chcp 65001 >nul
title CRIMES AUTO - Setup
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install.ps1"
if errorlevel 1 (
  echo.
  echo [X] Setup failed - see messages above
  pause
)
