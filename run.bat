@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
if exist config.toml (python -m livetrade_cod run --config config.toml %*) else (python -m livetrade_cod run %*)
pause
