@echo off
chcp 65001 >nul
title CRIMES AUTO - Trust Certificate
cd /d "%~dp0"
echo.
echo ============================================
echo   Install CRIMES AUTO certificate (optional)
echo   Run as Administrator (right-click - Run as administrator)
echo ============================================
echo.
if not exist "%~dp0CRIMES-AUTO-cert.cer" (
  echo [X] CRIMES-AUTO-cert.cer not found in this folder
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Import-Certificate -FilePath '%~dp0CRIMES-AUTO-cert.cer' -CertStoreLocation Cert:\LocalMachine\TrustedPublisher -ErrorAction Stop | Out-Null; Import-Certificate -FilePath '%~dp0CRIMES-AUTO-cert.cer' -CertStoreLocation Cert:\LocalMachine\Root -ErrorAction Stop | Out-Null; Write-Host '[OK] Certificate installed' -ForegroundColor Green } catch { Write-Host ('[X] Failed: ' + $_.Exception.Message) -ForegroundColor Red; exit 1 }"
echo.
pause
