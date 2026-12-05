@echo off
rem Compila il programma di installazione con il compilatore C# incluso in Windows.
rem Risultato: dist\livetrade-cod-setup.exe (da pubblicare tra le Release del repository).
cd /d "%~dp0.."
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" (echo Compilatore C# non trovato: %CSC% & exit /b 1)
if not exist dist mkdir dist
rem La versione scritta nell'eseguibile e' quella di version.json: stesso numero del programma.
powershell -NoProfile -Command "$v=(Get-Content version.json -Raw | ConvertFrom-Json).version; Set-Content -Encoding ASCII dist\Versione.cs ('[assembly: System.Reflection.AssemblyVersion(' + [char]34 + $v + '.0' + [char]34 + ')][assembly: System.Reflection.AssemblyFileVersion(' + [char]34 + $v + '.0' + [char]34 + ')][assembly: System.Reflection.AssemblyInformationalVersion(' + [char]34 + $v + [char]34 + ')]')" || exit /b 1
"%CSC%" /nologo /target:winexe /optimize /win32icon:launcher\livetrade-cod.ico /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll /out:dist\livetrade-cod-setup.exe installer\Setup.cs dist\Versione.cs || exit /b 1
echo Creato dist\livetrade-cod-setup.exe
