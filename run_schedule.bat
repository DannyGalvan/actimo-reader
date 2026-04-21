@echo off
echo Iniciando scheduler diario de Actimo Bot...
echo Presiona Ctrl+C para detener.
echo.
call .venv\Scripts\activate.bat
python main.py --schedule
pause
