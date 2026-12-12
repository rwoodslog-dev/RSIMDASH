# RSIM - appareils connectes (telephones / tablettes) : chacun a son adresse (http://PC:8888/d/<code>)
# et un role : dash voiture, button box ou telecommande. Tout se regle depuis le PC (onglet Appareils).
import json
import os
import re
import subprocess
import sys
import threading
import time

ROLES = ("dash", "box", "remote")
ROLE_NAMES = {"dash": "Dashboard", "box": "Button box", "remote": "Télécommande"}
# jeu detecte -> button box du jeu
GAME_BOX = [("rally", "bbg_acr"), ("competizione", "bbg_acc"), ("acc", "bbg_acc"), ("mans", "bbg_lmu"), ("automobilista", "bbg_ams2"),
            ("raceroom", "bbg_r3e"), ("assetto", "bbg_ac")]
# simulations reconnues dans les bibliotheques Steam
SIMS = [("Assetto Corsa Rally", r"assetto corsa rally", "bbg_acr"), ("Assetto Corsa EVO", r"assetto corsa evo", "bbg_ac"),
        ("Assetto Corsa Competizione", r"assetto corsa competizione", "bbg_acc"), ("Assetto Corsa", r"^assetto corsa$", "bbg_ac"),
        ("Le Mans Ultimate", r"le mans ultimate", "bbg_lmu"), ("Automobilista 2", r"automobilista 2", "bbg_ams2"),
        ("RaceRoom", r"raceroom", "bbg_r3e"), ("iRacing", r"iracing", None), ("rFactor 2", r"rfactor 2", None),
        ("DiRT Rally 2.0", r"dirt rally 2", None), ("EA SPORTS WRC", r"\bwrc\b", None), ("F1", r"^f1", None), ("BeamNG.drive", r"beamng", None)]


def box_for_game(game):
    g = (game or "").lower()
    for k, b in GAME_BOX:
        if k in g:
            return b
    return None


class Devices:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        try:
            self.d = json.load(open(path, encoding="utf-8"))
        except Exception:
            self.d = {"devices": []}
        self.seen = {}

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def get(self, code):
        return next((x for x in self.d["devices"] if x["code"] == code), None)

    def _new_code(self):
        used = {x["code"] for x in self.d["devices"]}
        k = 1
        while str(k) in used:
            k += 1
        return str(k)

    def add(self, role=None):
        with self.lock:
            code = self._new_code()
            dv = {"code": code, "name": "Appareil %s" % code, "role": role, "mode": "auto", "profile": "", "created": int(time.time())}
            self.d["devices"].append(dv)
            self.save()
            return dv

    def setup(self, count):
        """Assistant : 'combien d'appareils ?' -> complete la liste jusqu'a count."""
        count = max(1, min(8, int(count)))
        defaults = ["dash", "box", "remote"]
        while len(self.d["devices"]) < count:
            self.add(None)
        with self.lock:
            for i, dv in enumerate(self.d["devices"]):
                dv.setdefault("suggest", defaults[i] if i < 3 else "dash")
            self.save()
        return self.d["devices"]

    def update(self, code, fields):
        with self.lock:
            dv = self.get(code)
            if not dv:
                return None
            for k in ("name", "role", "mode", "profile"):
                if k in fields:
                    v = fields[k]
                    if k == "role" and v not in ROLES and v is not None:
                        continue
                    if k == "mode" and v not in ("auto", "manual"):
                        continue
                    dv[k] = (str(v)[:40] if isinstance(v, str) else v)
            dv["rev"] = dv.get("rev", 0) + 1
            self.save()
            return dv

    def delete(self, code):
        with self.lock:
            self.d["devices"] = [x for x in self.d["devices"] if x["code"] != code]
            self.save()

    def hello(self, code, ip, ua):
        self.seen[code] = {"at": time.time(), "ip": ip, "ua": (ua or "")[:160]}

    def resolve(self, dv, frame, last_game):
        """Ce que l'appareil doit afficher maintenant."""
        role = dv.get("role")
        out = {"code": dv["code"], "name": dv.get("name"), "role": role, "mode": dv.get("mode", "auto"), "rev": dv.get("rev", 0)}
        game = frame.get("game") if frame.get("connected") else last_game
        if role == "box":
            if dv.get("mode") == "manual" and dv.get("profile"):
                out["show"] = dv["profile"]
            else:
                b = box_for_game(game)
                out["show"] = "custom:" + b if b else (dv.get("profile") or "custom:bbg_acr")
        elif role == "dash":
            out["show"] = dv.get("profile") if dv.get("mode") == "manual" and dv.get("profile") else ""
        out["game"] = game or ""
        return out

    def listing(self):
        now = time.time()
        out = []
        for dv in self.d["devices"]:
            s = self.seen.get(dv["code"], {})
            out.append(dict(dv, online=now - s.get("at", 0) < 8, ip=s.get("ip", ""), ua=s.get("ua", "")))
        return out


def installed_sims(steam_games):
    out = []
    for aid, name, folder in steam_games:
        for label, rx, box in SIMS:
            if re.search(rx, name, re.I):
                out.append({"name": label, "steam": name, "appid": aid, "dir": folder, "box": box})
                break
    return out


# ------------------------------------------------------------------ scan materiel (onglet PC & jeux)
_SCAN = {"at": 0, "data": None}


def pc_scan(force=False):
    if _SCAN["data"] and not force:
        return _SCAN["data"]
    data = {"cpu": "", "cores": 0, "threads": 0, "ram_gb": 0, "gpu": "", "vram_gb": 0, "screen": "", "hz": 0, "os": ""}
    if sys.platform == "win32":
        ps = ("$c=Get-CimInstance Win32_Processor|Select -First 1;$m=(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory;"
              "$g=Get-CimInstance Win32_VideoController|Sort-Object AdapterRAM -Descending|Select -First 1;"
              "$v=0;try{$k=Get-ItemProperty 'HKLM:\\SYSTEM\\ControlSet001\\Control\\Class\\{4d36e968-e325-11ce-bfc1-08002be10318}\\0*' -Name 'HardwareInformation.qwMemorySize' -EA SilentlyContinue|Select -First 1;$v=$k.'HardwareInformation.qwMemorySize'}catch{};"
              "$o=(Get-CimInstance Win32_OperatingSystem).Caption;"
              "[pscustomobject]@{cpu=$c.Name;cores=$c.NumberOfCores;threads=$c.NumberOfLogicalProcessors;ram=$m;gpu=$g.Name;vram=$v;vram32=$g.AdapterRAM;"
              "w=$g.CurrentHorizontalResolution;h=$g.CurrentVerticalResolution;hz=$g.CurrentRefreshRate;os=$o}|ConvertTo-Json -Compress")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=25,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            j = json.loads(r.stdout.strip() or "{}")
            vram = j.get("vram") or j.get("vram32") or 0
            data.update(cpu=(j.get("cpu") or "").strip(), cores=j.get("cores") or 0, threads=j.get("threads") or 0,
                        ram_gb=round((j.get("ram") or 0) / 2 ** 30), gpu=j.get("gpu") or "", vram_gb=round(int(vram) / 2 ** 30, 1),
                        screen="%sx%s" % (j.get("w"), j.get("h")) if j.get("w") else "", hz=j.get("hz") or 0, os=j.get("os") or "")
        except Exception as e:
            data["error"] = str(e)
    data["tier"] = gpu_tier(data["gpu"], data["vram_gb"])
    _SCAN.update(at=time.time(), data=data)
    return data


GPU_TIERS = [  # (motif, niveau 1-4)  1 = entree de gamme ... 4 = haut de gamme
    (r"rtx\s*50[789]0|rtx\s*40[89]0|rx\s*7900|rx\s*9070", 4), (r"rtx\s*40[67]0|rtx\s*30[789]0|rx\s*6[89][05]0|rx\s*7[78]00|rtx\s*5060|arc\s*b580", 3),
    (r"rtx\s*20[678]0|rtx\s*30[56]0|gtx\s*1080|rx\s*5[67]00|rx\s*66[05]0|rx\s*7600|arc\s*a7", 2), (r".", 1)]


def gpu_tier(name, vram):
    n = (name or "").lower()
    for rx, t in GPU_TIERS:
        if re.search(rx, n):
            return t
    return 1
