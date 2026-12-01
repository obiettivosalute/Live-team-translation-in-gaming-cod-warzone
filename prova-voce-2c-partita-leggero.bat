@echo off
rem Come la 2b, ma con il riconoscitore leggero (Parakeet su CPU): la scheda video resta tutta al gioco.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
pip install -q -r requirements-parakeet.txt
python -m livetrad run --asr parakeet --device 1 --languages en,es,fr,de,it --target it --show-latency --speak --passthrough
pause
