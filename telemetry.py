"""RSIM-TOOLS - savoir si un jeu tourne (repris de telemetry.py de RSIM Dash d125).
Utilise par optimize / acsuite / rigs : on n'ecrit dans les fichiers d'un jeu que jeu ferme."""
import subprocess
import sys

IS_WIN = sys.platform == "win32"


def running_processes():
    """Noms des exe en cours (minuscules). Windows uniquement."""
    if not IS_WIN:
        return set()
    try:
        raw = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True,
                             creationflags=0x08000000, timeout=5).stdout or b""
        out = raw.decode("mbcs" if IS_WIN else "utf-8", "replace")
        return {line.split('","')[0].strip('"').lower() for line in out.splitlines() if line}
    except Exception:
        return set()
