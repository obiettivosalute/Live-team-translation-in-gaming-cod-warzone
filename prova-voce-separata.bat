@echo off
rem Ascolta solo l'uscita S/PDIF (dispositivo 1), dove Warzone manda la chat vocale.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -m livetrade_cod run --device 1 --languages en,es,fr,de --target it --show-latency
pause
