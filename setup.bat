@echo off
echo ============================================
echo  Actimo Bot — Instalacion
echo ============================================

:: Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python no encontrado. Instala Python 3.11+ desde python.org
    pause & exit /b 1
)

:: Create virtualenv
if not exist ".venv" (
    echo Creando entorno virtual...
    python -m venv .venv
)

:: Activate and install
call .venv\Scripts\activate.bat
echo Instalando dependencias...
pip install -r requirements.txt

:: Install Playwright browsers
echo Instalando navegador Chromium para Playwright...
playwright install chromium

echo.
echo ============================================
echo  Instalacion completada!
echo  Ejecuta:  run.bat
echo ============================================
pause
