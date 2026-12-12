@echo off
rem Lance RSIM-TOOLS sans fabriquer l'exe (pour tester une mise a jour des fichiers)
cd /d "%~dp0"
python -m pip install --quiet pywebview
python rsim_tools.py
