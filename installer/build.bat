@echo off
rem Compila il programma di installazione con il compilatore C# incluso in Windows.
rem Risultato: dist\livetrade-cod-setup.exe (da pubblicare tra le Release del repository).
cd /d "%~dp0.."
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" (echo Compilatore C# non trovato: %CSC% & exit /b 1)
if not exist dist mkdir dist
"%CSC%" /nologo /target:winexe /optimize /win32icon:launcher\livetrade-cod.ico /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll /out:dist\livetrade-cod-setup.exe installer\Setup.cs || exit /b 1
echo Creato dist\livetrade-cod-setup.exe
