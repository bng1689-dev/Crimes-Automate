@echo off
chcp 65001 >nul
title CRIMES AUTO - Build Installer
cd /d "%~dp0"
echo ============================================
echo   CRIMES AUTO - Build offline installer
echo   (prepare runtime + browsers, then build)
echo   ** Requires internet connection **
echo ============================================
echo.
echo [1/2] Preparing runtime + browsers ^(first time may take several minutes^)...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-runtime.ps1"
if errorlevel 1 (
  echo.
  echo [X] setup-runtime failed - see messages above
  pause
  exit /b 1
)
echo.
echo [2/2] Building installer package...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1"
if errorlevel 1 (
  echo.
  echo [X] build failed - see messages above
  pause
  exit /b 1
)
echo.
echo ============================================
echo   [OK] Done!  Installer: dist\CRIMES_AUTO_offline.zip
echo   Next: extract that zip, then run the install .bat ^(ติดตั้ง.bat^)
echo ============================================
pause
