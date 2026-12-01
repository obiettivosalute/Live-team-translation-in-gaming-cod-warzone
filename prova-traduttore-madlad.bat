@echo off
rem Come prova-voce-separata.bat, ma con il traduttore MADLAD-400 (scarica circa 3 GB al primo avvio).
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -m livetrade_cod run --config config.madlad.toml --device 1 --languages en,es,fr,de --target it --show-latency
pause
