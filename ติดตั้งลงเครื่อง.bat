@echo off
chcp 65001 >nul
title CRIMES AUTO - Install to C:\Crimes-Automate
cd /d "%~dp0"
echo ============================================
echo   CRIMES AUTO - Install to C:\Crimes-Automate
echo   (prepare runtime + browsers, then install)
echo   ** First run needs internet connection **
echo ============================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ติดตั้งลงเครื่อง.ps1"
if errorlevel 1 (
  echo.
  echo [X] install failed - see messages above
  pause
  exit /b 1
)
