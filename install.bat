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
rem Programma di avvio con la sua icona, compilato qui con il compilatore C# che Windows ha gia'.
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if exist "%CSC%" "%CSC%" /nologo /target:winexe /optimize /win32icon:launcher\livetrade-cod.ico /r:System.Windows.Forms.dll "/out:Avvia livetrade-cod.exe" launcher\Avvia.cs
if exist "Avvia livetrade-cod.exe" (
  powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\livetrade-cod.lnk'); $s.TargetPath='%~dp0Avvia livetrade-cod.exe'; $s.Arguments=''; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0launcher\livetrade-cod.ico'; $s.Description='Traduzione live della chat di gioco'; $s.Save()" && echo Collegamento "livetrade-cod" creato sul desktop.
) else (
  echo ATTENZIONE: programma di avvio non compilato, si usa "Avvia livetrade-cod.bat".
  powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\livetrade-cod.lnk'); $s.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $s.Arguments='-m livetrade_cod gui'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0launcher\livetrade-cod.ico'; $s.Description='Traduzione live della chat di gioco'; $s.Save()" && echo Collegamento "livetrade-cod" creato sul desktop.
)
echo.
echo Fatto. Apri "livetrade-cod" dal desktop, oppure "Avvia livetrade-cod" in questa cartella.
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
