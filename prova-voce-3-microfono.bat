@echo off
rem Tappa C: parli in italiano nel microfono predefinito, senti la traduzione inglese in cuffia.
rem Nessun driver: serve a giudicare ritardo e qualita' prima di installare VB-CABLE.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -m livetrade_cod run --mic-only --mic predefinito --mic-target en --mic-output "" --no-overlay
pause
