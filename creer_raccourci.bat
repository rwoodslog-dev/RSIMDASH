@echo off
rem Cree le raccourci "RSIM-TOOLS" sur le Bureau (vers RSIM-TOOLS.exe s'il existe, sinon lancement par Python sans fenetre noire)
cd /d "%~dp0"
set CIBLE=%~dp0RSIM-TOOLS.exe
set ARGS=
if not exist "%CIBLE%" (
  for /f "delims=" %%P in ('where pythonw 2^>nul') do if not defined PYW set PYW=%%P
  if not defined PYW (
    echo RSIM-TOOLS.exe absent et Python introuvable : lance d'abord build.bat
    pause
    exit /b
  )
  call set CIBLE=%%PYW%%
  set ARGS="%~dp0rsim_tools.py"
)
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\RSIM-TOOLS.lnk');$s.TargetPath='%CIBLE%';$s.Arguments='%ARGS%';$s.WorkingDirectory='%~dp0';if(Test-Path '%~dp0rsim.ico'){$s.IconLocation='%~dp0rsim.ico'};$s.Save()"
echo Raccourci RSIM-TOOLS cree sur le Bureau.
pause
