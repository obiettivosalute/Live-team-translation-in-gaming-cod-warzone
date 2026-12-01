@echo off
rem Installa livetrade-cod: ambiente Python, dipendenze, collegamento sul desktop.
cd /d "%~dp0"
where py >nul 2>nul || where python >nul 2>nul || (
  echo Python non trovato: provo a installarlo con winget...
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements || goto :nopython
  echo Python installato. Chiudi questa finestra e rilancia install.bat.
  pause
  exit /b 0
)
py -3 -m venv .venv || python -m venv .venv || goto :err
call .venv\Scripts\activate.bat || goto :err
python -m pip install --upgrade pip
pip install -r requirements.txt || goto :err
pip install -r requirements-parakeet.txt || echo ATTENZIONE: riconoscitore leggero non installato (resta disponibile Whisper).
pip install -r requirements-gpu.txt || echo ATTENZIONE: librerie GPU non installate, si usera' la CPU.
python -m livetrade_cod doctor
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\livetrade-cod.lnk'); $s.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $s.Arguments='-m livetrade_cod gui'; $s.WorkingDirectory='%~dp0'; $s.Description='Traduzione live della chat di gioco'; $s.Save()" && echo Collegamento "livetrade-cod" creato sul desktop.
echo.
echo Fatto. Apri "livetrade-cod" dal desktop, oppure livetrade-cod.bat in questa cartella.
pause
exit /b 0
:nopython
echo Installa Python 3.11 o piu' recente da https://www.python.org/downloads/windows/ (spunta "Add python.exe to PATH") e rilancia install.bat.
pause
exit /b 1
:err
echo Installazione non riuscita. Controlla che Python 3.11+ sia installato (python.org) e riprova.
pause
exit /b 1
