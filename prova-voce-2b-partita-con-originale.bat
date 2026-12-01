@echo off
rem Tappa B2: come la B, ma senti anche la voce originale dei compagni in diretta (abbassata mentre parla la traduzione).
rem Tappa B: chat vocale di Warzone su S/PDIF (dispositivo 1), voce tradotta sull'uscita predefinita (cuffie).
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -m livetrade_cod run --device 1 --languages en,es,fr,de,it --target it --show-latency --speak --passthrough
pause
