@echo off
rem Apre l'interfaccia grafica, senza finestra del terminale.
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (echo Prima esegui install.bat & pause & exit /b 1)
start "" .venv\Scripts\pythonw.exe -m livetrade_cod gui
