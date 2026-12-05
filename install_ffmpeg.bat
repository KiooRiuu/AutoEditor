@echo off
chcp 65001 >nul
echo ======================================================
echo    Instalador rapido de FFmpeg para Windows
echo ======================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Write-Host 'Instalando FFmpeg via winget...' -ForegroundColor Cyan; " ^
  "winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements; " ^
  "if ($LASTEXITCODE -eq 0) { Write-Host 'FFmpeg instalado exitosamente.' -ForegroundColor Green } else { Write-Host 'Intento completado.' -ForegroundColor Yellow }"

echo.
echo ======================================================
echo Si es la primera vez que se instala, reinicia tu terminal.
echo ======================================================
pause
