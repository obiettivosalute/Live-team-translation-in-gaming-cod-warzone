@echo off
rem Come prova-voce-2-partita.bat ma per un party che parla solo spagnolo:
rem lingue attese spagnolo e italiano (l'italiano non viene tradotto ne' detto), frasi chiuse dopo 400 ms di silenzio invece di 250 (meno spezzoni).
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -m livetrade_cod run --device 1 --languages es,it --target it --silence-ms 400 --show-latency --speak
pause
