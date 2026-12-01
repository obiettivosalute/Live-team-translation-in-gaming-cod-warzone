@echo off
rem Crea l'ambiente Python e installa le dipendenze. Richiede Python 3.11 o piu' recente.
cd /d "%~dp0"
py -3 -m venv .venv || python -m venv .venv || goto :err
call .venv\Scripts\activate.bat || goto :err
python -m pip install --upgrade pip
pip install -r requirements.txt || goto :err
pip install -r requirements-gpu.txt || echo ATTENZIONE: librerie GPU non installate, si usera' la CPU.
python -m livetrad doctor
echo.
echo Fatto. Avvia con run.bat
pause
exit /b 0
:err
echo Installazione non riuscita. Controlla che Python 3.11+ sia installato (python.org) e riprova.
pause
exit /b 1
