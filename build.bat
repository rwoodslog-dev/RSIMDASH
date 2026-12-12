@echo off
rem Fabrique "RSIM-TOOLS.exe" (une seule appli : preréglages Pit House, graphismes, Assetto Corsa, montage video)
cd /d "%~dp0"
where python >NUL 2>&1
if errorlevel 1 (
  echo Python introuvable : installe Python 3 depuis python.org en cochant "Add python.exe to PATH"
  pause
  exit /b
)
echo Installation des outils (1 seule fois)...
python -m pip install --upgrade pyinstaller pywebview
set ICON=
if exist rsim.ico set ICON=--icon rsim.ico
echo Fabrication de RSIM-TOOLS.exe (1-2 min)...
python -m PyInstaller --noconfirm --onefile --windowed --name "RSIM-TOOLS" %ICON% ^
  --hidden-import webview.platforms.edgechromium --collect-all webview ^
  --hidden-import server --hidden-import acsuite --hidden-import capture --hidden-import devices --hidden-import exporter ^
  --hidden-import inputs --hidden-import optimize --hidden-import pithouse --hidden-import rigs ^
  --hidden-import telelink --hidden-import telemetry --hidden-import winreg --hidden-import zipfile --hidden-import uuid ^
  --hidden-import unicodedata --hidden-import tempfile --hidden-import configparser --hidden-import xml.etree.ElementTree ^
  rsim_tools.py
if not exist "dist\RSIM-TOOLS.exe" (
  echo ECHEC : regarde les messages au-dessus
  pause
  exit /b
)
taskkill /f /im "RSIM-TOOLS.exe" >nul 2>&1
timeout /t 1 /nobreak >nul
copy /y "dist\RSIM-TOOLS.exe" "RSIM-TOOLS.exe" >nul
rmdir /s /q build >nul 2>&1
del /q "RSIM-TOOLS.spec" >nul 2>&1
echo Raccourci sur le Bureau...
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\RSIM-TOOLS.lnk');$s.TargetPath='%~dp0RSIM-TOOLS.exe';$s.WorkingDirectory='%~dp0';if(Test-Path '%~dp0rsim.ico'){$s.IconLocation='%~dp0rsim.ico'};$s.Save()"
echo.
echo Termine : RSIM-TOOLS.exe + raccourci sur le Bureau.
pause
