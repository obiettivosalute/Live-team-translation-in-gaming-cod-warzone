@echo off
rem Tappa A: file di prova, la traduzione italiana suona sull'uscita predefinita. Senza gioco.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
python -m livetrade_cod run --file samples\en_gaming.wav samples\es_gaming.wav --languages en,es --target it --no-overlay --speak
pause
