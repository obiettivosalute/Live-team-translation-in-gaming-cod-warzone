@echo off
rem Installa livetrade-cod: ambiente Python, dipendenze, collegamento sul desktop.
rem Con /quiet (usato dal programma di installazione) non si ferma ad aspettare un tasto;
rem con /nolink non crea il collegamento sul desktop.
cd /d "%~dp0"
set "QUIET=0"
set "NOLINK=0"
for %%A in (%*) do (
  if /i "%%~A"=="/quiet" set "QUIET=1"
  if /i "%%~A"=="/nolink" set "NOLINK=1"
)
rem Serve Python 3.11, 3.12 o 3.13: con versioni piu' nuove alcune librerie non esistono ancora.
set "PY="
for %%V in (3.12 3.13 3.11) do if not defined PY (py -%%V -c "pass" >nul 2>nul && set "PY=py -%%V")
if not defined PY (python -c "import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)" >nul 2>nul && set "PY=python")
if not defined PY goto :getpython
echo Python usato: %PY%
%PY% -m venv .venv || goto :err
call .venv\Scripts\activate.bat || goto :err
python -m pip install --upgrade pip
pip install -r requirements.txt || goto :err
pip install -r requirements-parakeet.txt || echo ATTENZIONE: riconoscitore leggero non installato (resta disponibile Whisper).
pip install -r requirements-gpu.txt || echo ATTENZIONE: librerie GPU non installate, si usera' la CPU.
python -m livetrade_cod doctor
rem Programma di avvio con la sua icona, compilato qui con il compilatore C# che Windows ha gia'.
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if exist "%CSC%" "%CSC%" /nologo /target:winexe /optimize /win32icon:launcher\livetrade-cod.ico /r:System.Windows.Forms.dll "/out:Avvia livetrade-cod.exe" launcher\Avvia.cs
if "%NOLINK%"=="1" goto :done
if exist "Avvia livetrade-cod.exe" (
  powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\livetrade-cod.lnk'); $s.TargetPath='%~dp0Avvia livetrade-cod.exe'; $s.Arguments=''; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0launcher\livetrade-cod.ico'; $s.Description='Traduzione live della chat di gioco'; $s.Save()" && echo Collegamento "livetrade-cod" creato sul desktop.
) else (
  echo ATTENZIONE: programma di avvio non compilato, si usa "Avvia livetrade-cod.bat".
  powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\livetrade-cod.lnk'); $s.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $s.Arguments='-m livetrade_cod gui'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0launcher\livetrade-cod.ico'; $s.Description='Traduzione live della chat di gioco'; $s.Save()" && echo Collegamento "livetrade-cod" creato sul desktop.
)
:done
echo.
echo Fatto. Apri "livetrade-cod" dal desktop, oppure "Avvia livetrade-cod" in questa cartella.
if "%QUIET%"=="0" pause
exit /b 0
:getpython
echo Python 3.11-3.13 non trovato: provo a installare Python 3.12 con winget...
winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements || goto :nopython
echo Python installato.
if "%QUIET%"=="1" exit /b 3
echo Chiudi questa finestra e rilancia install.bat.
pause
exit /b 0
:nopython
echo Installa Python 3.12 da https://www.python.org/downloads/windows/ (spunta "Add python.exe to PATH") e rilancia install.bat.
if "%QUIET%"=="0" pause
exit /b 1
:err
echo Installazione non riuscita. Controlla che Python 3.11, 3.12 o 3.13 sia installato (python.org) e riprova.
if "%QUIET%"=="0" pause
exit /b 1
