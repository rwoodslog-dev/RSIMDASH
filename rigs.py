"""RSIM-TOOLS - profils volant « 1 clic » : par JEU et par CATEGORIE de voiture.
Un clic = 1) un preréglage Pit House (.mzpreset) cree dans Bureau/ffb-RSIM, a importer dans Pit House
(aucun reglage direct de la base : pas de SDK MOZA)  2) les reglages FFB du jeu ecrits dans ses fichiers
(si le jeu les garde dans un fichier lisible : Assetto Corsa, ACC, jeu ferme) ; sinon la liste des valeurs a mettre a la main.
Les valeurs de depart viennent des guides MOZA / communaute (base neutre, filtres legers) et se reglent dans la page :
tes modifications sont gardees dans rigs_profiles.json (jamais ecrasees par une mise a jour).
"""
import copy
import json
import os
import re
import shutil
import time

import pithouse

CATS = {
    "gt3": "GT3", "gt4": "GT4", "proto": "Proto / LMH", "formula": "F1 / monoplace", "vintage": "Vintage",
    "dtm": "DTM / Tourisme", "rally": "Rallye", "kart": "Karting", "offroad": "Tout-terrain 4x4",
    "drift": "Drift", "road": "Route", "truck": "Camion",
}
GAMES = {
    "Assetto Corsa": ["gt3", "gt4", "proto", "formula", "vintage", "dtm", "rally", "kart", "offroad", "drift", "road", "truck"],
    "AC Rally": ["rally"],
    "ACC": ["gt3", "gt4"],
    "AC EVO": ["gt3", "gt4", "vintage", "road", "drift"],
    "RaceRoom": ["gt3", "gt4", "dtm", "formula", "vintage", "proto", "road", "truck"],
    "AMS2": ["gt3", "gt4", "proto", "formula", "vintage", "dtm", "kart", "offroad", "road", "truck"],
    "Le Mans Ultimate": ["proto", "gt3"],
    "DiRT Rally 2.0": ["rally", "offroad"],
    "EA WRC": ["rally"],
}
# base MOZA (unites du SDK) : angle Pit House (le jeu ramene l'angle de chaque voiture), intensite, couple, route,
# vitesse volant, amortissement, friction, inertie (100 = naturelle), amortissement selon vitesse (+ depart km/h),
# egaliseur 7,5 / 13 / 22,5 / 39 / 55 Hz (100 = neutre, 0-500) + 100 Hz (0-100)
BASE = {
    "gt3":     {"angle": 900,  "ffb": 100, "torque": 80, "road": 8,  "speed": 70,  "damper": 15, "friction": 10, "inertia": 100, "sdamp": 25, "sdampStart": 85,  "spring": 0, "eq": [100, 100, 95, 85, 70, 50]},
    "gt4":     {"angle": 900,  "ffb": 100, "torque": 75, "road": 8,  "speed": 70,  "damper": 15, "friction": 10, "inertia": 110, "sdamp": 20, "sdampStart": 80,  "spring": 0, "eq": [100, 100, 95, 85, 70, 50]},
    "proto":   {"angle": 900,  "ffb": 100, "torque": 85, "road": 7,  "speed": 70,  "damper": 15, "friction": 10, "inertia": 100, "sdamp": 35, "sdampStart": 120, "spring": 0, "eq": [100, 100, 90, 80, 65, 45]},
    "formula": {"angle": 900,  "ffb": 100, "torque": 90, "road": 7,  "speed": 70,  "damper": 15, "friction": 5,  "inertia": 100, "sdamp": 40, "sdampStart": 150, "spring": 0, "eq": [100, 100, 90, 80, 65, 45]},
    "vintage": {"angle": 900,  "ffb": 100, "torque": 70, "road": 9,  "speed": 60,  "damper": 15, "friction": 15, "inertia": 140, "sdamp": 10, "sdampStart": 80,  "spring": 0, "eq": [110, 100, 100, 90, 80, 60]},
    "dtm":     {"angle": 900,  "ffb": 100, "torque": 80, "road": 8,  "speed": 70,  "damper": 15, "friction": 10, "inertia": 110, "sdamp": 25, "sdampStart": 90,  "spring": 0, "eq": [100, 105, 95, 90, 75, 55]},
    "rally":   {"angle": 900,  "ffb": 100, "torque": 85, "road": 9,  "speed": 100, "damper": 10, "friction": 5,  "inertia": 100, "sdamp": 0,  "sdampStart": 0,   "spring": 0, "eq": [105, 105, 110, 95, 80, 55]},
    "kart":    {"angle": 270,  "ffb": 100, "torque": 70, "road": 10, "speed": 90,  "damper": 5,  "friction": 5,  "inertia": 100, "sdamp": 30, "sdampStart": 140, "spring": 0, "eq": [100, 100, 95, 100, 100, 80]},
    "offroad": {"angle": 900,  "ffb": 100, "torque": 80, "road": 9,  "speed": 90,  "damper": 15, "friction": 10, "inertia": 130, "sdamp": 0,  "sdampStart": 0,   "spring": 0, "eq": [115, 105, 110, 90, 75, 50]},
    "drift":   {"angle": 1080, "ffb": 100, "torque": 75, "road": 8,  "speed": 100, "damper": 5,  "friction": 5,  "inertia": 100, "sdamp": 0,  "sdampStart": 0,   "spring": 0, "eq": [100, 100, 95, 90, 75, 50]},
    "road":    {"angle": 900,  "ffb": 100, "torque": 65, "road": 7,  "speed": 50,  "damper": 20, "friction": 15, "inertia": 130, "sdamp": 20, "sdampStart": 80,  "spring": 0, "eq": [100, 100, 95, 85, 70, 50]},
    "truck":   {"angle": 1080, "ffb": 100, "torque": 70, "road": 7,  "speed": 45,  "damper": 25, "friction": 20, "inertia": 200, "sdamp": 15, "sdampStart": 60,  "spring": 0, "eq": [110, 100, 90, 80, 65, 45]},
}
# rallye : angle 540 dans les jeux qui ne ramenent pas l'angle tout seuls
GAME_ANGLE = {("DiRT Rally 2.0", "rally"): 540, ("EA WRC", "rally"): 540, ("DiRT Rally 2.0", "offroad"): 720}

# AC (controls.ini via acsuite.ffb_apply) : style par categorie
AC_STYLE = {"gt3": "gt3", "gt4": "gt", "proto": "proto", "dtm": "dtm", "formula": "formule", "vintage": "vintage",
            "rally": "rallye", "offroad": "offroad", "kart": "kart", "drift": "drift", "road": "route", "truck": "truck"}
# ACC (controls.json) : gain 0-1, amortissement dynamique 0-1, effets route 0-1, force mini 0-1
ACC = {"gt3": {"gain": .75, "dyn": 1.0, "road": 0.0, "min": 0.0}, "gt4": {"gain": .70, "dyn": 1.0, "road": 0.0, "min": 0.0}}

# reglages a la main (jeux qui gardent le FFB dans un format illisible) : (libelle, valeur)
MANUAL = {
    "AC Rally": [("Force du retour de force", "70 %"), ("Amortissement", "0"), ("Angle de braquage", "Auto (= Pit House 900°)")],
    "AC EVO": [("Gain FFB", "75 %"), ("Rotation du volant", "Auto (900°)"), ("Amortissement", "0"), ("Effets route / vibreurs", "40 %")],
    "RaceRoom": [("FFB Strength", "75 %"), ("Steering Rotation Mode", "Auto (Maximum = 900°)"), ("Vibration effects", "20 %"), ("Minimum force", "0")],
    "AMS2": [("FFB Gain", "65"), ("Volume", "65"), ("Tone", "50"), ("FX", "40"), ("Soft lock", "Auto (900°)")],
    "Le Mans Ultimate": [("Force Feedback Strength", "70 %"), ("Smoothing", "0"), ("Steering Torque Sensitivity", "100 %"), ("Steering Lock", "Auto (900°)")],
    "DiRT Rally 2.0": [("Vibration & FFB Strength", "110"), ("Self Aligning Torque", "100"), ("Wheel Friction", "10"), ("Tyre Friction", "60"), ("Suspension", "70"), ("Collisions", "40"), ("Rotation", "540°")],
    "EA WRC": [("Force Feedback Strength", "70 %"), ("Self Aligning Torque", "100"), ("Wheel Friction", "10"), ("Suspension", "60"), ("Rotation", "540°")],
}


def _gdoc():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            return os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0])
    except Exception:
        return os.path.join(os.path.expanduser("~"), "Documents")


class Rigs:
    def __init__(self, base, moza=None, ac=None, running_fn=None):
        self.base, self.ac, self.running = base, ac, running_fn
        self.file = os.path.join(base, "rigs_profiles.json")
        try:
            self.user = json.load(open(self.file, encoding="utf-8"))
        except Exception:
            self.user = {}
        self.user.setdefault("over", {})
        self.last = self.user.get("last")

    def _save(self):
        try:
            json.dump(self.user, open(self.file, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except Exception:
            pass

    # ------------------------------------------------------------------ profils
    def profile(self, game, cat):
        b = copy.deepcopy(BASE.get(cat) or BASE["gt3"])
        b["gameAngle"] = GAME_ANGLE.get((game, cat), b["angle"])
        if (game, cat) in GAME_ANGLE:
            b["angle"] = max(b["angle"], b["gameAngle"])
        over = self.user["over"].get("%s|%s" % (game, cat)) or {}
        b.update({k: v for k, v in over.items() if k in b or k == "gameAngle"})
        return b

    def game_plan(self, game, cat):
        if game == "Assetto Corsa":
            st = AC_STYLE.get(cat, "gt3")
            return {"auto": True, "file": "controls.ini", "style": st, "list": self._ac_list(st)}
        if game == "ACC":
            a = ACC.get(cat, ACC["gt3"])
            return {"auto": True, "file": "controls.json", "list": [("Gain", "%d %%" % round(a["gain"] * 100)), ("Amortissement dynamique", "%d %%" % round(a["dyn"] * 100)),
                                                                     ("Effets route", "%d %%" % round(a["road"] * 100)), ("Force minimale", "%d %%" % round(a["min"] * 100)), ("Angle", "900°")]}
        return {"auto": False, "list": MANUAL.get(game, [])}

    def _ac_list(self, st):
        try:
            import acsuite
            s = acsuite.STYLES.get(st) or {}
            return [("Gain", "%d %%" % round(s.get("g", 0) * 100)), ("Filtre", "%d %%" % round(s.get("fi", 0) * 100)), ("Force mini", "%d %%" % round(s.get("mn", 0) * 100)),
                    ("Vibreurs", "%d %%" % round(s.get("cu", 0) * 100)), ("Route", "%d %%" % round(s.get("ro", 0) * 100)), ("Patinage", "%d %%" % round(s.get("sl", 0) * 100))]
        except Exception:
            return []

    def out(self):
        prof = {}
        for g, cats in GAMES.items():
            for c in cats:
                prof["%s|%s" % (g, c)] = {"base": self.profile(g, c), "game": self.game_plan(g, c), "custom": "%s|%s" % (g, c) in self.user["over"]}
        try:
            ph = {"dirs": pithouse.dirs(), "out": pithouse.out_dir()}
        except Exception as e:
            ph = {"dirs": [], "out": "", "error": str(e)}
        return {"cats": CATS, "games": GAMES, "profiles": prof, "pithouse": ph, "last": self.last}

    def set_over(self, game, cat, vals):
        k = "%s|%s" % (game, cat)
        if vals is None:
            self.user["over"].pop(k, None)
        else:
            keep = {kk: vals[kk] for kk in vals if kk in BASE["gt3"] or kk == "gameAngle"}
            self.user["over"][k] = keep
        self._save()
        return self.out()

    # ------------------------------------------------------------------ 1 clic
    def apply(self, game, cat):
        if game not in GAMES or cat not in GAMES[game]:
            return {"ok": False, "error": "Profil inconnu"}
        rep = {"game": game, "cat": cat, "name": "%s · %s" % (game, CATS[cat])}
        p = self.profile(game, cat)
        try:
            rep["pithouse"] = pithouse.export("RSIM %s %s" % (game, CATS[cat].replace("/", "-")), pithouse_params(p), game)
        except Exception as e:
            rep["pithouse"] = {"ok": False, "error": str(e)}
        rep["pithouse"]["manual"] = [("Sensibilité route", str(p.get("road")))]   # pas dans le fichier Pit House : a regler dans Pit House
        rep["ingame"] = self.apply_game(game, cat)
        self.last = self.user["last"] = {"game": game, "cat": cat, "at": int(time.time())}
        self._save()
        rep["ok"] = bool(rep["pithouse"].get("ok")) and rep["ingame"].get("ok", True)
        return rep

    def apply_game(self, game, cat):
        plan = self.game_plan(game, cat)
        if not plan.get("auto"):
            return {"ok": True, "manual": plan["list"]}
        if self.running and self.running(game):
            return {"ok": False, "error": "%s est ouvert : ferme-le, ses réglages s'écrivent au démarrage" % game, "manual": plan["list"]}
        try:
            if game == "Assetto Corsa":
                if not self.ac:
                    return {"ok": False, "error": "Module Assetto Corsa indisponible"}
                r = self.ac.ffb_apply(plan["style"])
                return {"ok": not r.get("error"), "error": r.get("error"), "file": "controls.ini", "detail": r}
            if game == "ACC":
                return self._acc(ACC.get(cat, ACC["gt3"]))
        except Exception as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True}

    def _acc(self, a):
        f = os.path.join(_gdoc(), "Assetto Corsa Competizione", "Config", "controls.json")
        if not os.path.isfile(f):
            return {"ok": False, "error": "controls.json d'ACC introuvable (lance ACC une fois)"}
        raw = open(f, "rb").read()
        enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-16-le" if raw[1:2] == b"\x00" else "utf-8-sig" if raw[:3] == b"\xef\xbb\xbf" else "utf-8"
        j = json.loads(raw.decode(enc))
        n = 0
        for d in j.get("commandDevices") or []:
            if isinstance(d, dict) and "forceFeedbackGain" in d:
                d.update(forceFeedbackGain=a["gain"], dynamicDamping=a["dyn"], roadEffects=a["road"], minimumForceFeedback=a["min"], steerLock=900)
                n += 1
        if not n:
            return {"ok": False, "error": "Aucun volant dans controls.json d'ACC"}
        bk = f + ".rsim.bak"
        if not os.path.isfile(bk):
            shutil.copy2(f, bk)
        txt = json.dumps(j, indent="\t", ensure_ascii=False)
        with open(f, "wb") as fh:                             # meme encodage que le fichier d'origine (ACC : UTF-16 avec BOM)
            fh.write(b"\xff\xfe" + txt.encode("utf-16-le") if enc == "utf-16" else txt.encode("utf-16-le") if enc == "utf-16-le" else txt.encode("utf-8"))
        return {"ok": True, "file": "controls.json", "devices": n, "backup": bk}


def pithouse_params(p):
    """Profil RSIM -> cles du preréglage Pit House (memes conventions que l'export de la page Reglage FFB).
    Pit House stocke la moitie de l'angle ; egaliseur : 7,5 / 13 / 22,5 / 39 / 55 Hz -> equalizerGain1-5, 100 Hz -> equalizerAmp100."""
    out = {"maximumSteeringAngle": p["angle"] / 2, "maximumGameSteeringAngle": (p.get("gameAngle") or p["angle"]) / 2,
           "gameForceFeedbackStrength": p["ffb"], "maximumTorque": p["torque"], "maximumSteeringSpeed": p["speed"],
           "mechanicalDamper": p["damper"], "mechanicalFriction": p["friction"], "naturalInertiaV2": p["inertia"],
           "mechanicalSpringStrength": p.get("spring", 0), "speedDependentDamping": p["sdamp"], "initialSpeedDependentDamping": p["sdampStart"],
           "gameForceFeedbackReversal": False, "safeDrivingEnabled": True}
    eq = p.get("eq") or []
    for i in range(min(5, len(eq))):
        out["equalizerGain%d" % (i + 1)] = eq[i]
    if len(eq) > 5:
        out["equalizerAmp100"] = eq[5]
    return out
