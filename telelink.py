"""RSIM-TOOLS - lien avec RSIM Dash (meme PC) : telemetrie des videos.
RSIM Dash garde 10 min de telemetrie compacte a 60 Hz (/api/tele/video). On la recopie ici en continu
(toutes les 2 s) : un enregistrement long ou un clip du replay retrouve toujours ses donnees.
Valeurs gardees : chrono (speciale ou tour en cours), rapport, angle volant, vitesse, TC, ABS, frein, embrayage, accelerateur."""
import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections import deque

DASH_URL = os.environ.get("RSIM_DASH_URL", "http://127.0.0.1:8890").rstrip("/")
KEEP_SEC = 20 * 60          # 20 min gardees ici


class Link:
    def __init__(self, url=DASH_URL):
        self.url = url
        self.buf = deque(maxlen=60 * KEEP_SEC)     # [heure, {valeurs}]
        self.keys = []
        self.meta = {}
        self.connected = False      # jeu connecte dans RSIM Dash
        self.online = False         # RSIM Dash joignable
        self.version_ok = True      # RSIM Dash a bien la route /api/tele/video
        self.last = 0.0
        self.lock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    def get(self, path, timeout=2.0):
        with urllib.request.urlopen(self.url + path, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def post(self, path, data, timeout=4.0):
        req = urllib.request.Request(self.url + path, data=json.dumps(data).encode("utf-8"), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def _loop(self):
        while True:
            try:
                j = self.get("/api/tele/video?since=%.3f" % self.last)
                self.online, self.version_ok = True, True
                self.connected = bool(j.get("connected"))
                self.meta = j.get("meta") or {}
                keys = j.get("keys") or []
                pts = j.get("pts") or []
                if pts:
                    with self.lock:
                        self.keys = keys
                        for r in pts:
                            if r[0] > self.last:
                                self.buf.append((r[0], dict(zip(keys, r[1:]))))
                                self.last = r[0]
            except urllib.error.HTTPError as e:
                self.online, self.connected = True, False
                self.version_ok = e.code != 404       # 404 = RSIM Dash pas encore mis a jour
            except Exception:
                self.online = self.connected = False
            time.sleep(2.0)

    # ---- interface attendue par capture.py (comme le Ring de RSIM Dash)
    def window(self, t0, t1):
        """Echantillons entre t0 et t1 (heure murale) -> [[t relatif, frame], ...]"""
        if time.time() - self.last < 10:          # derniers points pas encore recus : on les demande tout de suite
            try:
                j = self.get("/api/tele/video?since=%.3f" % self.last, 1.5)
                keys = j.get("keys") or []
                with self.lock:
                    for r in j.get("pts") or []:
                        if r[0] > self.last:
                            self.buf.append((r[0], dict(zip(keys, r[1:]))))
                            self.last = r[0]
            except Exception:
                pass
        with self.lock:
            return [[round(w - t0, 3), f] for w, f in self.buf if t0 <= w <= t1]

    def frame(self):
        """Infos du moment pour nommer les videos (jeu, voiture, circuit, fps du jeu)."""
        m = dict(self.meta or {})
        m["connected"] = self.connected
        return m

    def status(self):
        return {"url": self.url, "online": self.online, "connected": self.connected, "versionOk": self.version_ok,
                "meta": self.meta, "points": len(self.buf), "keys": self.keys}
