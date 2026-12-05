@echo off
setlocal enabledelayedexpansion

echo ==============================================
echo     AutoEditor - Editor de Video Local
echo ==============================================
echo.

REM Refrescar PATH de usuario y sistema
for /f "tokens=2*" %%a in ('reg query "HKCU\Environment" /v Path 2^>nul') do set "U_PATH=%%b"
for /f "tokens=2*" %%a in ('reg query "HKLM\System\CurrentControlSet\Control\Session Manager\Environment" /v Path 2^>nul') do set "S_PATH=%%b"
if defined U_PATH (
    if defined S_PATH (
        set "PATH=%U_PATH%;%S_PATH%;%PATH%"
    ) else (
        set "PATH=%U_PATH%;%PATH%"
    )
)

where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python no encontrado. Instala Python 3.10+ y agregalo al PATH.
    pause
    exit /b 1
)

where ffmpeg >nul 2>&1
if %errorlevel% neq 0 (
    echo [AVISO] FFmpeg no fue detectado en el PATH actual.
    echo Puedes instalarlo ejecutando 'install_ffmpeg.bat' o con: winget install Gyan.FFmpeg
    echo.
) else (
    echo [OK] FFmpeg detectado correctamente.
)

cd /d "%~dp0"

if not exist "venv" (
    echo Creando entorno virtual Python...
    python -m venv venv
)

call venv\Scripts\activate.bat

echo Verificando dependencias...
pip install -r requirements.txt -q

if not exist "uploads" mkdir uploads
if not exist "output" mkdir output
if not exist "temp" mkdir temp

echo.
echo ==============================================
echo Iniciando AutoEditor en http://localhost:8000
echo Presiona Ctrl+C para detener.
echo ==============================================
echo.

start http://localhost:8000
python backend\main.py

pause
