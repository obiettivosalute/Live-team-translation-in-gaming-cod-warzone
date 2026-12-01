@echo off
rem Party misto: spagnolo tradotto e parlato, italiano lasciato com'e' (sottotitolo senza voce).
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -m livetrade_cod run --device 1 --languages es,it --target it --silence-ms 400 --show-latency --speak
pause
