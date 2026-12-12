# RSIM - espace Assetto Corsa (Content Manager + Custom Shaders Patch).
# Graphismes par mode, NeckFX (presets), volant par style, touches auto + commandes vocales, mods, sessions, sauvegarde.
# Regle d'or : on ne cree jamais une cle que le jeu n'a pas deja ecrite (sauf NeckFX, dont on lit les cles dans le
# fichier par defaut de CSP), on sauvegarde avant d'ecrire, et on n'ecrit que jeu ferme.
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import zipfile

import optimize

IS_WIN = sys.platform == "win32"
DOCS = getattr(optimize, "DOCS", os.path.join(os.path.expanduser("~"), "Documents"))
CFG = os.path.join(DOCS, "Assetto Corsa", "cfg")
APPID = "244210"


def norm(t):
    t = unicodedata.normalize("NFD", str(t or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())


def _read(f):
    raw = open(f, "rb").read()
    enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    return raw.decode(enc, errors="ignore"), enc


def _write(f, txt, enc="utf-8"):
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f, "w", encoding="utf-16" if enc == "utf-16" else "utf-8", newline="") as o:
        o.write(txt)


def ini_parse(txt):
    """-> {SECTION: {KEY: valeur}} (ordre conserve)."""
    out, sec = {}, None
    for line in txt.splitlines():
        s = line.split(";", 1)[0].strip()
        m = re.match(r"^\[(.+)\]$", s)
        if m:
            sec = m.group(1).strip()
            out.setdefault(sec, {})
            continue
        m = re.match(r"^([^=#]+?)\s*=\s*(.*)$", s)
        if m and sec is not None:
            out[sec][m.group(1).strip()] = m.group(2).strip()
    return out


def ini_put(txt, section, key, val, create=False):
    """Remplace KEY dans [SECTION]. Absente : ajoutee sous la section si elle existe (ou section creee si create)."""
    nl = "\r\n" if "\r\n" in txt else "\n"
    lines = txt.splitlines(keepends=True)
    sec, head = None, None
    for i, line in enumerate(lines):
        s = line.strip()
        m = re.match(r"^\[(.+)\]$", s)
        if m:
            sec = m.group(1).strip()
            if sec == section and head is None:
                head = i
            continue
        m = re.match(r"^(\s*)([^=;#]+?)(\s*=\s*)(.*?)(\r?\n?)$", line)
        if m and sec == section and m.group(2).strip() == key:
            lines[i] = m.group(1) + m.group(2) + m.group(3) + str(val) + (m.group(5) or nl)
            return "".join(lines), True
    if head is not None:
        if not lines[head].endswith(("\n", "\r")):
            lines[head] += nl
        lines.insert(head + 1, "%s=%s%s" % (key, val, nl))
        return "".join(lines), True
    if create:
        t = "".join(lines)
        if t and not t.endswith(("\n", "\r")):
            t += nl
        return t + "%s[%s]%s%s=%s%s" % (nl if t else "", section, nl, key, val, nl), True
    return txt, False


def _f(v, d=0.0):
    try:
        return float(str(v).replace(",", "."))
    except Exception:
        return d


def _key(v):
    """KEY de controls.ini : « 65 », « 0x41 ; A » (CM ecrit en hexa avec un commentaire) -> code VK, -1 si aucun."""
    t = str(v if v is not None else "").split(";")[0].strip()
    try:
        return int(t, 0)
    except ValueError:
        return int(_f(t, -1))


def _fmt(v):
    return ("%.3f" % v).rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


# ====================================================================== graphismes (video.ini)
MODES5 = [("eco", "Éco", "Léger, 60 i/s : PC frais et silencieux"), ("perf", "Performance", "Le plus d'images possible"),
          ("bal", "Équilibré", "Fluide et propre"), ("qual", "Qualité", "Belle image, moins d'images"),
          ("cine", "Ciné / replay", "Le maximum pour les replays et photos")]
MI = {k: i for i, (k, _, _) in enumerate(MODES5)}
#        section, cle, [eco, perf, bal, qual, cine], libelle
GFX = [("VIDEO", "VSYNC", [0, 0, 0, 0, 0], "Synchro verticale"),
       ("VIDEO", "AASAMPLES", [1, 2, 4, 4, 8], "Anticrénelage MSAA"),
       ("VIDEO", "ANISOTROPIC", [4, 8, 16, 16, 16], "Filtrage anisotrope"),
       ("VIDEO", "SHADOW_MAP_SIZE", [512, 1024, 2048, 4096, 4096], "Ombres"),
       ("ASSETTOCORSA", "WORLD_DETAIL", [2, 3, 4, 5, 5], "Détail du monde"),
       ("CUBEMAP", "FACES_PER_FRAME", [1, 1, 1, 3, 6], "Reflets : faces par image"),
       ("CUBEMAP", "SIZE", [256, 512, 1024, 1024, 2048], "Reflets : taille"),
       ("CUBEMAP", "FARPLANE", [100, 150, 300, 600, 1000], "Reflets : distance"),
       ("MIRROR", "HQ", [0, 0, 0, 1, 1], "Rétro haute qualité"),
       ("EFFECTS", "SMOKE", [1, 1, 2, 3, 4], "Fumée"),
       ("EFFECTS", "RENDER_SMOKE_IN_MIRROR", [0, 0, 0, 1, 1], "Fumée dans les rétros"),
       ("EFFECTS", "MOTION_BLUR", [0, 0, 0, 0, 6], "Flou de mouvement"),
       ("POST_PROCESS", "QUALITY", [1, 2, 3, 4, 5], "Qualité post-traitement"),
       ("POST_PROCESS", "GLARE", [0, 0, 2, 3, 4], "Éblouissement"),
       ("POST_PROCESS", "DOF", [0, 0, 0, 0, 3], "Profondeur de champ"),
       ("POST_PROCESS", "RAYS_OF_GOD", [0, 0, 0, 1, 1], "Rayons de soleil"),
       ("POST_PROCESS", "HEAT_SHIMMER", [0, 0, 0, 1, 1], "Air chaud"),
       ("POST_PROCESS", "FXAA", [1, 1, 1, 1, 1], "FXAA (CSP s'en sert pour son anticrénelage : toujours actif)"),
       ("VIDEO", "FPS_CAP_MS", ["@fps"] * 5, "Limite d'images")]
# Custom Shaders Patch : a regler dans CM (les fichiers CSP n'existent qu'apres un premier changement) -> conseils affiches
CSP_TIPS = [("Extra FX", ["Off", "Off", "Léger", "Complet", "Complet"]),
            ("SSLR (reflets écran)", ["Off", "Off", "Off", "On", "On"]),
            ("Occlusion ambiante", ["Off", "Off", "On", "On", "On"]),
            ("Lumières dynamiques", ["Off", "Voiture", "Voiture + piste", "Tout", "Tout"]),
            ("Pluie (RainFX)", ["Simple", "Simple", "Normal", "Complet", "Complet"])]


def fps_for(mode, hz):
    hz = int(hz or 0) or 144
    return {"eco": 60, "perf": 0, "bal": min(hz, 120), "qual": min(hz, 90), "cine": 60}.get(mode, min(hz, 120))


# ====================================================================== volant par style (controls.ini)
FFB_KEYS = [("FF", "GAIN", "g", "Gain"), ("FF", "FILTER", "fi", "Filtre"), ("FF", "MIN_FF", "mn", "Force minimale"),
            ("FF_ENHANCEMENT", "CURBS", "cu", "Vibreurs"), ("FF_ENHANCEMENT", "ROAD", "ro", "Route"),
            ("FF_ENHANCEMENT", "SLIPS", "sl", "Patinage"), ("FF_ENHANCEMENT", "ABS", "ab", "ABS"),
            ("FF_ENHANCEMENT_2", "UNDERSTEER", "us", "Sous-virage"),
            ("FF_EXPERIMENTAL", "ENABLE_GYRO", "gy", "Gyroscope"), ("FF_EXPERIMENTAL", "DAMPER_GAIN", "dg", "Amortissement"),
            ("FF_EXPERIMENTAL", "DAMPER_MIN_LEVEL", "dm", "Amortissement mini")]
# rot = rotation du volant = celle du preset Pit House de la meme categorie (AC doit connaitre l'angle reel du volant ;
# CSP ramene ensuite chaque voiture a son propre angle). Les memes noms dans Pit House (« RSIM · Assetto Corsa · ... »).
STYLES = {           # meme liste et memes noms que les presets Pit House « RSIM - Assetto Corsa - ... »
    "gt3":     {"name": "GT3", "rot": 900, "g": .80, "fi": 0, "mn": .03, "cu": .20, "ro": .10, "sl": .05, "ab": .25, "us": 0, "gy": 0, "dg": 1.0, "dm": 0},
    "gt":      {"name": "GT4", "rot": 900, "g": .75, "fi": 0, "mn": .03, "cu": .20, "ro": .15, "sl": .10, "ab": .30, "us": 0, "gy": 0, "dg": 1.0, "dm": 0},
    "proto":   {"name": "Proto / LMH", "rot": 900, "g": .85, "fi": 0, "mn": .02, "cu": .25, "ro": .05, "sl": .02, "ab": .20, "us": 0, "gy": 0, "dg": .9, "dm": 0},
    "formule": {"name": "F1 / monoplace", "rot": 900, "g": .90, "fi": 0, "mn": .02, "cu": .30, "ro": .05, "sl": 0, "ab": .20, "us": 0, "gy": 0, "dg": .8, "dm": 0},
    "vintage": {"name": "Vintage", "rot": 900, "g": .75, "fi": 0, "mn": .04, "cu": .15, "ro": .25, "sl": .10, "ab": 0, "us": 0, "gy": 0, "dg": 1.0, "dm": 0},
    "dtm":     {"name": "DTM / Tourisme", "rot": 900, "g": .80, "fi": 0, "mn": .03, "cu": .25, "ro": .15, "sl": .10, "ab": .25, "us": 0, "gy": 0, "dg": 1.0, "dm": 0},
    "rallye":  {"name": "Rallye", "rot": 900, "g": .70, "fi": 0, "mn": .04, "cu": .10, "ro": .40, "sl": .15, "ab": .20, "us": 0, "gy": 0, "dg": 1.0, "dm": 0},
    "kart":    {"name": "Karting", "rot": 270, "g": .85, "fi": 0, "mn": .02, "cu": .30, "ro": .50, "sl": .10, "ab": 0, "us": 0, "gy": 0, "dg": 0, "dm": 0},
    "offroad": {"name": "Tout-terrain 4x4", "rot": 900, "g": .65, "fi": 0, "mn": .04, "cu": .10, "ro": .50, "sl": .15, "ab": .10, "us": 0, "gy": 0, "dg": 1.0, "dm": 0},
    "drift":   {"name": "Drift", "rot": 1080, "g": .65, "fi": 0, "mn": .03, "cu": .10, "ro": .10, "sl": .40, "ab": 0, "us": 0, "gy": 1, "dg": .6, "dm": 0},
    "route":   {"name": "Route", "rot": 900, "g": .60, "fi": .05, "mn": .03, "cu": .15, "ro": .15, "sl": .05, "ab": .30, "us": 0, "gy": 0, "dg": 1.0, "dm": .10},
    "truck":   {"name": "Camion", "rot": 1080, "g": .55, "fi": .08, "mn": .04, "cu": .10, "ro": .20, "sl": .05, "ab": .20, "us": 0, "gy": 0, "dg": 1.2, "dm": .15},
}


# ====================================================================== NeckFX (CSP neck.ini)
NECK_GROUPS = {"look": ("LOOK", "AHEAD", "YAW", "TURN", "APEX"), "tilt": ("TILT", "ROLL", "LEAN", "HORIZON", "PITCH"),
               "shake": ("SHAKE", "VIBRAT", "BUMP", "NOISE", "ROAD", "JITTER"), "g": ("G_", "GFORCE", "FORCE", "ACCEL", "INERTIA", "MOVE")}
NECK_PRESETS = {"leger": ("Léger", {"look": .6, "tilt": .5, "shake": .4, "g": .5}),
                "realiste": ("Réaliste", {"look": 1, "tilt": 1, "shake": 1, "g": 1}),
                "circuit": ("Circuit", {"look": 1.0, "tilt": .8, "shake": .7, "g": 1.0}),
                "drift": ("Drift", {"look": 1.6, "tilt": 1.1, "shake": .7, "g": .9}),
                "rallye": ("Rallye", {"look": 1.2, "tilt": 1.0, "shake": 1.4, "g": 1.1})}
NECK_SKIP = ("ENABLED", "KEY", "BUTTON", "MODE", "VERSION", "PRIORITY", "ACTIVE")
# reglages qui BOUGENT la tete (et seulement eux) : section -> {cle: groupe}. Le reste (regard manuel [LOOK]/[PAN],
# effets, casque, reglage du siege) n'est jamais touche. Valeurs en liste (« 0.06, 0.04, 0.08 ») gerees element par element.
NECK_MOTION = {
    "LOOKAHEAD": {"GAIN": "look"},
    "ALIGNMENT_BASE": {"ALIGN_WITH_VELOCITY": "look", "ALIGN_WITH_STEERING": "look", "G_TILT_X": "tilt", "G_TILT_Z": "tilt"},
    "ALIGNMENT_VR": {"ALIGN_WITH_VELOCITY": "look", "ALIGN_WITH_STEERING": "look", "G_TILT_X": "tilt", "G_TILT_Z": "tilt"},
    "GFORCES_BASE": {"LIMIT": "g", "SLOW_GAIN": "g", "FAST_MULT": "g"},
    "GFORCES_VR": {"LIMIT": "g", "SLOW_GAIN": "g", "FAST_MULT": "g"},
}
NECK_RESTORE = ("LOOK", "PAN", "LOOKAHEAD", "ALIGNMENT_BASE", "ALIGNMENT_VR", "GFORCES_BASE", "GFORCES_VR")


# ====================================================================== touches + phrases
# secs = sections possibles de controls.ini (on prend celle que TON fichier contient) ; kw = recherche souple ;
# hot = raccourci integre a AC si aucune section (codes VK) ; hold = maintenu (s) ; multi = « abs plus deux »
ACTIONS = [
    # ---- lumieres
    {"id": "lights", "cat": "Lumières", "label": "Phares on/off", "says": ["phares", "phare", "allume les phares", "eteins les phares"],
     "secs": ["ACTION_HEADLIGHTS", "HEADLIGHTS", "__EXT_LOW_BEAM", "__EXT_HEADLIGHTS"]},
    {"id": "highbeam", "cat": "Lumières", "label": "Pleins phares (CSP)", "says": ["plein phare", "pleins phares", "feux de route"],
     "secs": ["__EXT_HIGH_BEAM", "__EXT_LIGHT_HIGH_BEAM", "__EXT_HIGHBEAM", "HIGH_BEAM"], "kw": ["HIGH", "BEAM"]},
    {"id": "flash", "cat": "Lumières", "label": "Appel de phare", "says": ["appel de phare", "appel de phares", "flash"],
     "secs": ["ACTION_HEADLIGHTS_FLASH", "HEADLIGHTS_FLASH", "FLASH_LIGHTS", "__EXT_FLASH"], "kw": ["FLASH"]},
    {"id": "blink_l", "cat": "Lumières", "label": "Clignotant gauche (CSP)", "says": ["clignotant gauche", "clignote a gauche"],
     "secs": ["__EXT_TURNSIGNAL_LEFT", "__EXT_TURN_SIGNAL_LEFT", "TURNSIGNAL_LEFT"], "kw": ["TURN", "LEFT"]},
    {"id": "blink_r", "cat": "Lumières", "label": "Clignotant droit (CSP)", "says": ["clignotant droit", "clignote a droite"],
     "secs": ["__EXT_TURNSIGNAL_RIGHT", "__EXT_TURN_SIGNAL_RIGHT", "TURNSIGNAL_RIGHT"], "kw": ["TURN", "RIGHT"]},
    {"id": "hazard", "cat": "Lumières", "label": "Warning (CSP)", "says": ["warning", "warnings", "feux de detresse"],
     "secs": ["__EXT_HAZARDS", "__EXT_LIGHT_HAZARDS", "__EXT_HAZARD", "HAZARDS"], "kw": ["HAZARD"]},
    {"id": "rainlight", "cat": "Lumières", "label": "Feu de pluie (CSP)", "says": ["feu de pluie", "feux de pluie"],
     "secs": ["__EXT_RAIN_LIGHT", "__EXT_RAINLIGHT"], "kw": ["RAIN", "LIGHT"]},
    # ---- conduite
    {"id": "horn", "cat": "Conduite", "label": "Klaxon", "says": ["klaxon", "klaxonne"], "secs": ["ACTION_HORN", "HORN", "__EXT_HORN"], "hold": .6},
    {"id": "handbrake", "cat": "Conduite", "label": "Frein à main", "says": ["frein a main"], "secs": ["HANDBRAKE"], "hold": 1.0},
    {"id": "starter", "cat": "Conduite", "label": "Démarreur (CSP)", "says": ["demarre le moteur", "demarrage", "demarre"],
     "secs": ["__EXT_STARTER", "__EXT_ENGINE_START", "STARTER"], "kw": ["STARTER"], "hold": 1.2},
    {"id": "ignition", "cat": "Conduite", "label": "Contact (CSP)", "says": ["contact", "coupe le moteur", "coupe contact"],
     "secs": ["__EXT_IGNITION", "IGNITION"], "kw": ["IGNITION"]},
    {"id": "limiter", "cat": "Conduite", "label": "Limiteur stand (CSP)", "says": ["limiteur", "limiteur de stand", "limiteur pit"],
     "secs": ["__EXT_PIT_LIMITER", "PIT_LIMITER", "__EXT_SPEED_LIMITER"], "kw": ["LIMITER"]},
    {"id": "kers", "cat": "Conduite", "label": "KERS", "says": ["kers", "boost"], "secs": ["KERS"]},
    {"id": "drs", "cat": "Conduite", "label": "DRS", "says": ["drs", "d r s"], "secs": ["DRS"]},
    # ---- aides & reglages
    {"id": "abs_up", "cat": "Aides & réglages", "label": "ABS +", "says": ["abs plus", "a b s plus"], "secs": ["ABSUP", "ABS_UP"], "multi": True},
    {"id": "abs_dn", "cat": "Aides & réglages", "label": "ABS -", "says": ["abs moins", "a b s moins"], "secs": ["ABSDN", "ABS_DN", "ABSDOWN"], "multi": True},
    {"id": "abs_tog", "cat": "Aides & réglages", "label": "ABS on/off", "says": ["abs on", "abs off", "coupe l abs"], "secs": [], "hot": [17, 65]},
    {"id": "tc_up", "cat": "Aides & réglages", "label": "TC +", "says": ["tc plus", "t c plus", "traction plus"], "secs": ["TCUP", "TC_UP"], "multi": True},
    {"id": "tc_dn", "cat": "Aides & réglages", "label": "TC -", "says": ["tc moins", "t c moins", "traction moins"], "secs": ["TCDN", "TC_DN", "TCDOWN"], "multi": True},
    {"id": "tc_tog", "cat": "Aides & réglages", "label": "TC suivant", "says": ["change le tc", "tc suivant"], "secs": [], "hot": [17, 84]},
    {"id": "bb_up", "cat": "Aides & réglages", "label": "Répartiteur avant", "says": ["repartiteur avant", "repartiteur plus", "balance plus"],
     "secs": ["BALANCEUP", "BALANCE_UP"], "multi": True},
    {"id": "bb_dn", "cat": "Aides & réglages", "label": "Répartiteur arrière", "says": ["repartiteur arriere", "repartiteur moins", "balance moins"],
     "secs": ["BALANCEDN", "BALANCE_DN"], "multi": True},
    {"id": "eb_up", "cat": "Aides & réglages", "label": "Frein moteur +", "says": ["frein moteur plus"], "secs": ["ENGINE_BRAKE_UP"], "multi": True},
    {"id": "eb_dn", "cat": "Aides & réglages", "label": "Frein moteur -", "says": ["frein moteur moins"], "secs": ["ENGINE_BRAKE_DN", "ENGINE_BRAKE_DOWN"], "multi": True},
    {"id": "turbo_up", "cat": "Aides & réglages", "label": "Turbo +", "says": ["turbo plus"], "secs": ["TURBOUP", "TURBO_UP"], "multi": True},
    {"id": "turbo_dn", "cat": "Aides & réglages", "label": "Turbo -", "says": ["turbo moins"], "secs": ["TURBODN", "TURBO_DN"], "multi": True},
    {"id": "mguk_up", "cat": "Aides & réglages", "label": "MGU-K +", "says": ["mgu plus", "hybride plus"], "secs": ["MGUK_DELIVERY_UP", "MGUK_RECOVERY_UP"], "multi": True},
    {"id": "mguk_dn", "cat": "Aides & réglages", "label": "MGU-K -", "says": ["mgu moins", "hybride moins"], "secs": ["MGUK_DELIVERY_DN", "MGUK_RECOVERY_DN"], "multi": True},
    {"id": "ideal", "cat": "Aides & réglages", "label": "Trajectoire idéale", "says": ["trajectoire", "trajectoire ideale"], "secs": [], "hot": [17, 73]},
    # ---- visibilite
    {"id": "wipers_up", "cat": "Visibilité", "label": "Essuie-glaces + (CSP)", "says": ["essuie glace", "essuie glaces", "essuie glace plus"],
     "secs": ["__EXT_WIPERS_MORE", "__EXT_WIPERS_INCREASE", "__EXT_WIPERS_UP"], "kw": ["WIPER", "MORE"]},
    {"id": "wipers_dn", "cat": "Visibilité", "label": "Essuie-glaces - (CSP)", "says": ["essuie glace moins", "coupe les essuie glaces"],
     "secs": ["__EXT_WIPERS_LESS", "__EXT_WIPERS_DECREASE", "__EXT_WIPERS_DOWN"], "kw": ["WIPER", "LESS"]},
    {"id": "look_l", "cat": "Visibilité", "label": "Regard gauche", "says": ["regarde a gauche", "regard gauche"], "secs": ["GLANCELEFT", "GLANCE_LEFT"], "hold": 1.5},
    {"id": "look_r", "cat": "Visibilité", "label": "Regard droite", "says": ["regarde a droite", "regard droite"], "secs": ["GLANCERIGHT", "GLANCE_RIGHT"], "hold": 1.5},
    {"id": "look_b", "cat": "Visibilité", "label": "Regard arrière", "says": ["regarde derriere", "regard arriere"], "secs": ["GLANCEBACK", "GLANCE_BACK"], "hold": 1.5},
    # ---- cameras & ecran
    {"id": "cam", "cat": "Caméras & écran", "label": "Caméra suivante", "says": ["camera suivante", "change de camera", "change la vue"],
     "secs": ["ACTION_CHANGE_CAMERA"], "hot": [112]},
    {"id": "apps", "cat": "Caméras & écran", "label": "Cacher / montrer les applis", "says": ["cache les applis", "montre les applis", "cache le hud"],
     "secs": ["ACTION_HIDE_APPS", "HIDE_APPS"], "kw": ["HIDE", "APPS"]},
    {"id": "photo", "cat": "Caméras & écran", "label": "Capture d'écran", "says": ["photo", "capture", "prends une photo"], "secs": [], "hot": [119]},
    # ---- session
    {"id": "pause", "cat": "Session", "label": "Pause", "says": ["pause", "mets en pause"], "secs": ["ACTION_PAUSE"], "hot": [27]},
    {"id": "restart", "cat": "Session", "label": "Recommencer la session", "says": ["recommence", "recommencer", "restart"],
     "secs": ["__CM_RESET_SESSION", "ACTION_RESTART"], "hot": [17, 79]},
    {"id": "pits", "cat": "Session", "label": "Retour aux stands", "says": ["retour au stand", "retour aux stands", "teleporte au stand"],
     "secs": ["__CM_TO_PITS", "__CM_TELEPORT_TO_PITS", "ACTION_TO_PITS"], "kw": ["PITS"]},
    {"id": "replay", "cat": "Session", "label": "Replay", "says": ["replay", "ralenti"], "secs": ["ACTION_START_REPLAY"], "hot": [17, 82]},
    {"id": "nextlap", "cat": "Session", "label": "Tour suivant (replay)", "says": ["tour suivant"], "secs": ["ACTION_NEXT_LAP"]},
]
# « neck » peut manquer au vocabulaire du micro : « tête ... » marche toujours
NECK_SAYS = {"leger": ["neck leger", "tete legere", "neck light"], "realiste": ["neck realiste", "tete normale", "neck normal"],
             "circuit": ["neck circuit", "tete circuit"], "drift": ["neck drift", "tete drift"], "rallye": ["neck rallye", "tete rallye", "neck rally"],
             "_off": ["neck off", "coupe la tete", "coupe le neck"], "_on": ["neck on", "active la tete", "active le neck"]}
NUMS = {"deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10}

# touches libres pour l'assignation automatique : F13-F24 (absentes des claviers -> zero conflit), puis pave numerique
POOL = list(range(124, 136)) + [111, 106, 109, 107, 110] + list(range(96, 106))
MODVK = {16: "Maj", 17: "Ctrl", 18: "Alt"}
VKN = {**{i: "F%d" % (i - 111) for i in range(112, 136)}, **{i: "Num %d" % (i - 96) for i in range(96, 106)},
       106: "Num *", 107: "Num +", 109: "Num -", 110: "Num .", 111: "Num /", 27: "Échap", 32: "Espace", 13: "Entrée",
       37: "←", 38: "↑", 39: "→", 40: "↓", 33: "Page ↑", 34: "Page ↓", 35: "Fin", 36: "Début", 45: "Inser", 46: "Suppr",
       19: "Pause", 145: "Arrêt défil", 9: "Tab", 8: "Retour", 16: "Maj", 17: "Ctrl", 18: "Alt"}


ACCENTS = [("repartiteur", "répartiteur"), ("arriere", "arrière"), ("demarrage", "démarrage"), ("demarre", "démarre"),
           ("derriere", "derrière"), ("detresse", "détresse"), ("ideale", "idéale"), ("camera", "caméra"), (" a gauche", " à gauche"),
           (" a droite", " à droite"), ("legere", "légère"), ("leger", "léger"), ("realiste", "réaliste"), ("teleporte", "téléporte"), ("coupe l abs", "coupe l'abs"),
           ("eteins", "éteins"), ("essuie glaces", "essuie-glaces"), ("essuie glace", "essuie-glace"), ("frein a main", "frein à main")]


def pretty(t):
    """Phrase Vosk (sans accents) -> phrase lisible."""
    t = " " + t + " "
    for a, b in ACCENTS:
        t = t.replace(a, b)
    return t.strip()


def vk_name(vk):
    vk = int(vk)
    if 65 <= vk <= 90 or 48 <= vk <= 57:
        return chr(vk)
    return VKN.get(vk, "VK %d" % vk)


def combo_name(vks):
    return "+".join(vk_name(v) for v in vks) if vks else ""


# ====================================================================== touches envoyees au jeu (code virtuel, comme AC les lit)
EXT_VK = {33, 34, 35, 36, 37, 38, 39, 40, 45, 46, 111}


def send_vks(vks, hold=0.07):
    if not vks:
        return
    if not IS_WIN:
        print("  (simulation) AC touche :", combo_name(vks))
        time.sleep(hold)
        return
    import ctypes
    import inputs
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32", use_last_error=True)

    def key(vk, up):
        try:
            inputs._check_elevation()
        except Exception:
            pass
        i = inputs.INPUT(type=1)
        sc = u32.MapVirtualKeyW(vk, 0) & 0xFF
        fl = (0x2 if up else 0) | (0x1 if vk in EXT_VK else 0)
        i.u.ki = inputs.KEYBDINPUT(vk, sc, fl, 0, 0)
        u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(inputs.INPUT))
    for v in vks:
        key(v, False)
    time.sleep(hold)
    for v in reversed(vks):
        key(v, True)


class ACSuite:
    def __init__(self, base, steam_games_fn, frame_fn, say_fn=None, cm_fn=None):
        self.base, self.steam, self.frame_fn, self.say, self.cm_fn = base, steam_games_fn, frame_fn, say_fn, cm_fn
        self.cfg_path = os.path.join(base, "ac_suite.json")
        self.cfg = self._load()
        self.last = {}
        self._dir = None
        self._res = {"t": 0, "map": {}}
        self.q = []
        self.lock = threading.Lock()
        self.was_ac = False
        threading.Thread(target=self._watch, daemon=True).start()

    # ------------------------------------------------------------------ fichiers
    def _load(self):
        try:
            return json.load(open(self.cfg_path, encoding="utf-8"))
        except Exception:
            return {"gfx": "bal", "style": "gt3", "neck": "realiste", "neckOn": True, "neckMul": 1.0, "voice": True}

    def _save(self):
        try:
            json.dump(self.cfg, open(self.cfg_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except Exception:
            pass

    def ac_dir(self):
        if self._dir and os.path.isdir(self._dir):
            return self._dir
        try:
            hit = next((g[2] for g in self.steam() if g[0] == APPID), "")
        except Exception:
            hit = ""
        for d in (hit, r"C:\Program Files (x86)\Steam\steamapps\common\assettocorsa", r"C:\Program Files\Steam\steamapps\common\assettocorsa"):
            if d and os.path.isdir(d):
                self._dir = d
                return d
        return ""

    def running(self):
        try:
            import telemetry
            return "acs.exe" in telemetry.running_processes()
        except Exception:
            return False

    def _f_controls(self):
        return os.path.join(CFG, "controls.ini")

    def _backup(self, files, tag):
        dst = os.path.join(self.base, "sauvegardes_jeux", "Assetto_Corsa", time.strftime("%Y-%m-%d_%H-%M-%S") + "_" + tag)
        os.makedirs(dst, exist_ok=True)
        idx = {}
        for f in files:
            if f and os.path.isfile(f):
                n = os.path.basename(f)
                shutil.copy2(f, os.path.join(dst, n))
                idx[n] = f
        json.dump(idx, open(os.path.join(dst, "chemins.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return os.path.basename(dst)

    def undo_list(self):
        d = os.path.join(self.base, "sauvegardes_jeux", "Assetto_Corsa")
        return sorted(os.listdir(d), reverse=True)[:12] if os.path.isdir(d) else []

    def undo(self, name):
        if self.running():
            return {"ok": False, "error": "Ferme Assetto Corsa d'abord."}
        src = os.path.join(self.base, "sauvegardes_jeux", "Assetto_Corsa", os.path.basename(name or ""))
        try:
            for fn, path in json.load(open(os.path.join(src, "chemins.json"), encoding="utf-8")).items():
                shutil.copy2(os.path.join(src, fn), path)
            self._res["t"] = 0
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": "Retour arrière impossible (%s)" % e}

    # ------------------------------------------------------------------ etat
    def status(self):
        d = self.ac_dir()
        ext = os.path.join(d, "extension") if d else ""
        csp = bool(d and os.path.isdir(os.path.join(ext, "config")))
        ver = ""
        if csp:
            for f in ("version", "version.txt"):
                p = os.path.join(ext, f)
                if os.path.isfile(p):
                    ver = open(p, encoding="utf-8", errors="ignore").read().strip()[:20]
                    break
        sol = bool(d and (glob.glob(os.path.join(d, "content", "weather", "sol_*")) or os.path.isdir(os.path.join(ext, "weather", "sol"))))
        pure = bool(d and (glob.glob(os.path.join(d, "content", "weather", "pure*")) or os.path.isdir(os.path.join(ext, "weather", "pure"))
                           or os.path.isdir(os.path.join(ext, "config-ext", "weather_fx", "pure"))))
        cm = False
        try:
            cm = bool(self.cm_fn and self.cm_fn(d))
        except Exception:
            pass
        cm = cm or os.path.isdir(os.path.join(os.environ.get("LOCALAPPDATA", ""), "AcTools Content Manager"))
        m = self.mods_count()
        return {"installed": bool(d), "dir": d, "cm": cm, "csp": csp, "cspVer": ver, "sol": sol, "pure": pure,
                "running": self.running(), "cfg": os.path.isdir(CFG), "controls": os.path.isfile(self._f_controls()), **m}

    # ------------------------------------------------------------------ graphismes
    def gfx_plan(self, mode, hz=0):
        f = os.path.join(CFG, "video.ini")
        if not os.path.isfile(f):
            return {"error": "video.ini introuvable : lance Assetto Corsa une fois."}
        ini = ini_parse(_read(f)[0])
        i = MI.get(mode, 2)
        rows = []
        for sec, key, vals, label in GFX:
            cur = ini.get(sec, {}).get(key)
            if cur is None:
                continue
            new = vals[i]
            show = None
            if new == "@fps":
                fc = fps_for(mode, hz)
                new = _fmt(round(1000.0 / fc, 4)) if fc else 0
                show = "%d i/s" % fc if fc else "Illimité"
            rows.append({"sec": sec, "key": key, "label": label, "cur": cur, "new": str(new), "show": show,
                         "change": _f(cur, -1) != _f(new, -2)})
        tips = [{"label": l, "val": v[i]} for l, v in CSP_TIPS]
        return {"rows": rows, "csp": tips, "mode": mode}

    def gfx_apply(self, mode, hz=0):
        if self.running():
            return {"ok": False, "error": "Ferme Assetto Corsa d'abord : il réécrit ses réglages en quittant."}
        plan = self.gfx_plan(mode, hz)
        if "error" in plan:
            return {"ok": False, "error": plan["error"]}
        f = os.path.join(CFG, "video.ini")
        bk = self._backup([f], "graphismes")
        txt, enc = _read(f)
        n = 0
        for r in plan["rows"]:
            if r["change"]:
                txt, ok = ini_put(txt, r["sec"], r["key"], r["new"])
                n += ok
        _write(f, txt, enc)
        self.cfg["gfx"] = mode
        self._save()
        return {"ok": True, "changed": n, "backup": bk}

    # ------------------------------------------------------------------ NeckFX
    def _neck_files(self):
        d = self.ac_dir()
        return (os.path.join(d, "extension", "config", "neck.ini") if d else ""), os.path.join(CFG, "extension", "neck.ini")

    def neck_info(self):
        df, uf = self._neck_files()
        if not df or not os.path.isfile(df):
            return {"found": False, "on": False, "preset": self.cfg.get("neck"), "mul": self.cfg.get("neckMul", 1.0),
                    "presets": {k: v[0] for k, v in NECK_PRESETS.items()}}
        base = ini_parse(_read(df)[0])
        user = ini_parse(_read(uf)[0]) if os.path.isfile(uf) else {}
        en_sec = next((s for s in base if "ENABLED" in base[s]), None)
        on = _f((user.get(en_sec) or {}).get("ENABLED", (base.get(en_sec) or {}).get("ENABLED", 0))) > 0 if en_sec else False
        on = on and self.cfg.get("neckOn", True)            # coupe = effets a 0 (ENABLED reste a 1 pour le siege)
        groups = {g: 0 for g in NECK_GROUPS}
        for s, kv in base.items():
            for k in kv:
                g = self._neck_group(k, s)
                if g:
                    groups[g] += 1
        return {"found": True, "on": on, "preset": self.cfg.get("neck"), "mul": self.cfg.get("neckMul", 1.0), "groups": groups,
                "presets": {k: v[0] for k, v in NECK_PRESETS.items()}, "userFile": os.path.isfile(uf)}

    @staticmethod
    def _neck_group(k, sec=""):
        """Groupe d'un reglage NeckFX d'apres sa cle et sa section (ex. [LOOK_AHEAD] INTENSITY -> look)."""
        K = k.upper()
        if any(s in K for s in NECK_SKIP):
            return None
        for txt in (K, sec.upper()):
            for g, words in NECK_GROUPS.items():
                if any(w in txt for w in words):
                    return g
        return None

    def neck_apply(self, on=None, preset=None, mul=None):
        """« coupe » = TOUS les mouvements de tete a 0 + script Lua de camera coupe ; NeckFX reste ACTIVE ([BASIC] ENABLED=1)
        sinon CSP ne gere plus le reglage du siege. Les anciennes valeurs mises a 0 par erreur ([LOOK], seuils...) sont rendues."""
        df, uf = self._neck_files()
        if not df or not os.path.isfile(df):
            return {"ok": False, "error": "NeckFX introuvable : installe ou mets à jour Custom Shaders Patch (CM > Réglages > Custom Shaders Patch)."}
        if preset in NECK_PRESETS:
            self.cfg["neck"] = preset
        if mul is not None:
            self.cfg["neckMul"] = max(.3, min(1.8, float(mul)))
        if on is not None:
            self.cfg["neckOn"] = bool(on)
        self._save()
        base = ini_parse(_read(df)[0])
        if os.path.isfile(uf):
            txt, enc = _read(uf)
            bk = self._backup([uf], "neckfx")
        else:
            txt, enc, bk = "", "utf-8", None
        user = ini_parse(txt)
        mults = NECK_PRESETS.get(self.cfg.get("neck"), NECK_PRESETS["realiste"])[1]
        live_on = bool(self.cfg.get("neckOn", True))
        gm = float(self.cfg.get("neckMul", 1.0)) if live_on else 0.0
        clean = lambda v: str(v).split(";")[0].strip()
        n = 0
        # 1) reparer : valeurs mises a 0 par l'ancienne version hors des reglages de mouvement -> valeur d'origine
        for sec in NECK_RESTORE:
            for k, v in (user.get(sec) or {}).items():
                if k in (NECK_MOTION.get(sec) or {}):
                    continue
                bv = clean((base.get(sec) or {}).get(k, ""))
                if clean(v) in ("0", "0.0") and bv and _f(bv.split(",")[0], 0) != 0:
                    txt, _ = ini_put(txt, sec, k, bv)
                    n += 1
        # 2) NeckFX actif (siege), script de camera coupe quand la tete est coupee
        txt, _ = ini_put(txt, "BASIC", "ENABLED", 1, create=True)
        sc = clean((base.get("SCRIPT") or {}).get("ENABLED", "1")) or "1"
        txt, _ = ini_put(txt, "SCRIPT", "ENABLED", sc if live_on else 0, create=True)
        # 3) mouvements : valeur d'origine x preset x intensite (0 si coupe)
        for sec, keys in NECK_MOTION.items():
            for k, g in keys.items():
                bv = clean((base.get(sec) or {}).get(k, ""))
                if not bv:
                    continue
                vals = []
                for part in bv.split(","):
                    vals.append(_fmt(round(_f(part.strip(), 0.0) * mults[g] * gm, 4)))
                txt, _ = ini_put(txt, sec, k, ", ".join(vals), create=True)
                n += 1
        _write(uf, txt, enc)
        return {"ok": True, "changed": n, "backup": bk, "live": self.running()}

    # ------------------------------------------------------------------ volant
    def ffb_plan(self, style, over=None):
        f = self._f_controls()
        st = dict(STYLES.get(style) or STYLES["gt3"])
        st.update({k: v for k, v in (over or {}).items() if k in st})
        if not os.path.isfile(f):
            return {"error": "controls.ini introuvable : règle ton volant une fois dans CM > Réglages > Commandes.", "style": st}
        ini = ini_parse(_read(f)[0])
        rows = []
        for sec, key, k, label in FFB_KEYS:
            cur = ini.get(sec, {}).get(key)
            if cur is None:
                continue
            new = st[k]
            rows.append({"sec": sec, "key": key, "label": label, "cur": cur, "new": str(int(new)) if k == "gy" else _fmt(float(new)),
                         "change": abs(_f(cur, -9) - float(new)) > 1e-4})
        lock = ini.get("STEER", {}).get("LOCK")
        if lock is not None and st.get("rot"):
            rows.append({"sec": "STEER", "key": "LOCK", "label": "Rotation du volant", "cur": lock, "new": str(int(st["rot"])),
                         "change": abs(_f(lock, -9) - float(st["rot"])) > 0.5})
        return {"rows": rows, "style": st, "lock": lock}

    def _saved_dir(self):
        return os.path.join(CFG, "controllers", "savedsetups")

    def presets_write(self):
        """Un preset Content Manager par style (cfg/controllers/savedsetups/RSIM - <style>.ini) = TON controls.ini
        (touches, axes) avec le FFB et la rotation du style. Meme nom que le preset Pit House de la categorie."""
        f = self._f_controls()
        if not os.path.isfile(f):
            return {"ok": False, "error": "controls.ini introuvable"}
        d = self._saved_dir()
        os.makedirs(d, exist_ok=True)
        src, enc = _read(f)
        out = []
        for k, st0 in STYLES.items():
            st = dict(st0)
            st.update({kk: v for kk, v in (self.cfg.get("over") or {}).get(k, {}).items() if kk in st})
            txt = src
            for sec, key, kk, _label in FFB_KEYS:
                txt, _ = ini_put(txt, sec, key, str(int(st[kk])) if kk == "gy" else _fmt(float(st[kk])))
            txt, _ = ini_put(txt, "STEER", "LOCK", str(int(st["rot"])))
            name = "RSIM - Assetto Corsa - %s.ini" % st["name"].replace(" / ", " - ").replace("/", "-")
            _write(os.path.join(d, name), txt, enc)
            out.append(name)
        return {"ok": True, "dir": d, "files": out}

    def ffb_apply(self, style, over=None):
        if self.running():
            return {"ok": False, "error": "Ferme Assetto Corsa d'abord."}
        plan = self.ffb_plan(style, over)
        if "error" in plan:
            return {"ok": False, "error": plan["error"]}
        f = self._f_controls()
        bk = self._backup([f], "volant")
        txt, enc = _read(f)
        for r in plan["rows"]:
            if r["change"]:
                txt, _ = ini_put(txt, r["sec"], r["key"], r["new"])
        _write(f, txt, enc)
        self.cfg["style"] = style
        if over:
            self.cfg.setdefault("over", {})[style] = over
        self._save()
        try:
            pr = self.presets_write()                    # presets CM a jour (memes noms que les presets Pit House)
        except Exception as e:
            pr = {"ok": False, "error": str(e)}
        return {"ok": True, "changed": sum(r["change"] for r in plan["rows"]), "backup": bk, "presets": pr.get("files")}

    # ------------------------------------------------------------------ touches
    def _sec_for(self, a, ini):
        for s in a.get("secs") or []:
            if s in ini:
                return s
        kw = a.get("kw")
        if kw:
            for s in ini:
                if all(w in s.upper() for w in kw):
                    return s
        return None

    @staticmethod
    def _mods(kv):
        for k, v in kv.items():
            if k.upper().startswith("KEY_MOD"):
                return [int(x) for x in re.findall(r"\d+", v) if int(x) in MODVK]
        return []

    def resolve(self, force=False):
        """id -> {sec, vks, src} d'apres TON controls.ini (relu toutes les 10 s)."""
        if not force and time.time() - self._res["t"] < 10:
            return self._res["map"]
        f = self._f_controls()
        ini = ini_parse(_read(f)[0]) if os.path.isfile(f) else {}
        out = {}
        for a in ACTIONS:
            s = self._sec_for(a, ini)
            vks, src = [], ""
            if s:
                k = _key(ini[s].get("KEY", -1))
                if k > 0:
                    vks, src = self._mods(ini[s]) + [int(k)], "ini"
            if not vks and a.get("hot"):
                vks, src = list(a["hot"]), "ac"
            out[a["id"]] = {"sec": s, "vks": vks, "src": src}
        self._res.update(t=time.time(), map=out)
        return out

    def keys_plan(self):
        r = self.resolve(True)
        f = self._f_controls()
        txt = _read(f)[0] if os.path.isfile(f) else ""
        ini = ini_parse(txt)
        used = self._used(ini)
        mod_ok = "KEY_MOD" in txt.upper()
        free = [v for v in POOL if (v,) not in used]
        items, need = [], 0
        for a in ACTIONS:
            x = r[a["id"]]
            st = "ok" if x["vks"] else ("libre" if x["sec"] else "absent")
            if st == "libre":
                need += 1
            alt = [pretty(x) for x in a["says"][1:] if not re.search(r"\b[a-z] [a-z]\b", x)][:1]
            items.append({"id": a["id"], "cat": a["cat"], "label": a["label"], "says": pretty(a["says"][0]), "alt": alt,
                          "key": combo_name(x["vks"]), "src": x["src"], "sec": x["sec"], "state": st})
        items += [{"id": "neck_" + k, "cat": "NeckFX", "label": "NeckFX " + (NECK_PRESETS[k][0] if k in NECK_PRESETS else ("off" if k == "_off" else "on")),
                   "says": pretty(v[0]), "alt": [pretty(v[1]).replace("tete", "tête")], "key": "RSIM", "src": "rsim", "state": "ok"} for k, v in NECK_SAYS.items()]
        return {"items": items, "need": need, "free": len(free), "modifiers": mod_ok, "file": os.path.isfile(f)}

    AC_FR = {"ABS": "ABS on/off", "ABSDN": "ABS -", "ABSUP": "ABS +", "TCDN": "TC -", "TCUP": "TC +", "TRACTION_CONTROL": "TC on/off",
             "BALANCEDN": "Répartiteur arrière", "BALANCEUP": "Répartiteur avant", "ENGINE_BRAKE_DN": "Frein moteur -", "ENGINE_BRAKE_UP": "Frein moteur +",
             "TURBODN": "Turbo -", "TURBOUP": "Turbo +", "KERS": "KERS", "DRS": "DRS", "HANDBRAKE": "Frein à main", "ACTION_HORN": "Klaxon",
             "ACTION_HEADLIGHTS": "Phares", "ACTION_HEADLIGHTS_FLASH": "Appel de phare", "ACTION_CHANGE_CAMERA": "Caméra suivante",
             "HIDE_APPS": "Cacher les applis", "IDEAL_LINE": "Trajectoire idéale", "AUTO_SHIFTER": "Boîte auto", "GLANCELEFT": "Regard gauche",
             "GLANCERIGHT": "Regard droite", "GLANCEBACK": "Regard arrière", "START_REPLAY": "Replay", "PAUSE_REPLAY": "Pause replay",
             "NEXT_LAP": "Tour suivant", "PREVIOUS_LAP": "Tour précédent", "NEXT_CAR": "Voiture suivante", "PREVIOUS_CAR": "Voiture précédente",
             "PLAYER_CAR": "Ma voiture", "SLOWMO": "Ralenti", "FFWD": "Avance rapide", "REV": "Retour arrière", "SHOW_DAMAGE": "Afficher dégâts",
             "HIDE_DAMAGE": "Cacher dégâts", "DRIVER_NAMES": "Noms des pilotes", "ACTIVATE_AI": "Pilote IA", "MOUSE_STEERING": "Direction souris",
             "ACTION_CELEBRATE": "Célébrer", "ACTION_CLAIM": "Réclamation", "GEARUP": "Rapport +", "GEARDN": "Rapport -",
             "__CM_RESET_SESSION": "Recommencer la session", "__CM_TO_PITS": "Retour aux stands", "__EXT_FFB_INCREASE": "FFB +",
             "__EXT_FFB_DECREASE": "FFB -", "__EXT_ENGINEMAP_UP": "Cartographie moteur +", "__EXT_ENGINEMAP_DOWN": "Cartographie moteur -",
             "MGUK_DELIVERY_UP": "MGU-K +", "MGUK_DELIVERY_DN": "MGU-K -"}

    def all_keys(self):
        """Toutes les commandes de TON controls.ini qui ont une touche clavier (en plus des phrases RSIM)."""
        f = self._f_controls()
        ini = ini_parse(_read(f)[0]) if os.path.isfile(f) else {}
        voice = {x["sec"] for x in self.keys_plan()["items"] if x.get("sec")}
        out = []
        for s, kv in ini.items():
            k = _key(kv.get("KEY", -1))
            if k <= 0:
                continue
            vks = self._mods(kv) + [int(k)]
            name = s[6:] if s.startswith("__EXT_") else s[2:] if s.startswith("__") else s
            out.append({"sec": s, "label": self.AC_FR.get(s) or name.replace("_", " ").strip().capitalize(), "key": combo_name(vks), "csp": s.startswith("__"),
                        "voice": s in voice})
        out.sort(key=lambda x: (x["csp"], x["label"]))
        return {"file": os.path.isfile(f), "items": out}

    @staticmethod
    def _used(ini):
        used = set()
        for s, kv in ini.items():
            k = _key(kv.get("KEY", -1))
            if k > 0:
                used.add(tuple(ACSuite._mods(kv) + [int(k)]) if ACSuite._mods(kv) else (int(k),))
        return used

    def keys_assign(self):
        if self.running():
            return {"ok": False, "error": "Ferme Assetto Corsa d'abord : il réécrit controls.ini en quittant."}
        f = self._f_controls()
        if not os.path.isfile(f):
            return {"ok": False, "error": "controls.ini introuvable : ouvre CM > Réglages > Assetto Corsa > Commandes une fois, puis réessaie."}
        txt, enc = _read(f)
        ini = ini_parse(txt)
        used = self._used(ini)
        pool = [(v,) for v in POOL if (v,) not in used]
        if "KEY_MOD" in txt.upper():           # combinaisons Ctrl/Maj/Alt + F13-F24 si ton controls.ini les gere
            pool += [(m, v) for m in (17, 16, 18) for v in range(124, 136) if (m, v) not in used]
        bk = self._backup([f], "touches")
        done, full = [], []
        for a in ACTIONS:
            s = self._sec_for(a, ini)
            if not s or _key(ini[s].get("KEY", -1)) > 0:
                continue
            if not pool:
                full.append(a["label"])
                continue
            combo = pool.pop(0)
            txt, _ = ini_put(txt, s, "KEY", combo[-1])
            if len(combo) > 1:
                txt, _ = ini_put(txt, s, "KEY_MODIFICATOR", combo[0])
            done.append({"label": a["label"], "key": combo_name(list(combo))})
        _write(f, txt, enc)
        self._res["t"] = 0
        return {"ok": True, "assigned": done, "full": full, "backup": bk}

    # ------------------------------------------------------------------ voix
    def _index(self):
        pairs = [(norm(s), ("a", a["id"])) for a in ACTIONS for s in a["says"]]
        pairs += [(norm(s), ("n", k)) for k, v in NECK_SAYS.items() for s in v]
        return sorted(pairs, key=lambda p: -len(p[0]))

    def grammar(self):
        out = set()
        for a in ACTIONS:
            for s in a["says"]:
                out.add(norm(s))
                if a.get("multi"):
                    out |= {"%s %s" % (norm(s), w) for w in NUMS}
        for v in NECK_SAYS.values():
            out |= {norm(s) for s in v}
        return sorted(out)

    def active(self):
        f = self.frame_fn() or {}
        return bool(f.get("connected")) and f.get("game") == "Assetto Corsa" and self.cfg.get("voice", True)

    def handle(self, text):
        """Commande vocale en mode Assetto Corsa. True si reconnue."""
        t = " " + norm(text) + " "
        for s, (kind, ident) in self._index():
            m = re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(s), t)
            if not m:
                continue
            if kind == "n":
                threading.Thread(target=self._neck_voice, args=(ident,), daemon=True).start()
                return True
            a = next(x for x in ACTIONS if x["id"] == ident)
            n = 1
            if a.get("multi"):
                nxt = t[m.end():].split()
                if nxt and nxt[0] in NUMS:
                    n = NUMS[nxt[0]]
            x = self.resolve().get(ident) or {}
            if not x.get("vks"):
                self._say("#Pas de touche pour %s. Va dans Assetto Corsa, Touches et voix." % a["label"].replace("(CSP)", "").strip())
                self.last = {"ok": False, "label": a["label"], "at": time.time()}
                return True
            self.last = {"ok": True, "label": a["label"], "key": combo_name(x["vks"]), "n": n, "at": time.time()}
            print("  > AC vocal : %s (%s)%s" % (a["label"], combo_name(x["vks"]), " x%d" % n if n > 1 else ""))
            threading.Thread(target=self._press, args=(x["vks"], a.get("hold"), n), daemon=True).start()
            return True
        return False

    def _press(self, vks, hold, n):
        with self.lock:
            for i in range(max(1, min(10, n))):
                send_vks(vks, hold or 0.07)
                time.sleep(0.12)

    def test(self, aid):
        x = self.resolve(True).get(aid) or {}
        if not x.get("vks"):
            return {"ok": False, "error": "Aucune touche pour cette action"}
        a = next((y for y in ACTIONS if y["id"] == aid), {})
        threading.Thread(target=self._press, args=(x["vks"], a.get("hold"), 1), daemon=True).start()
        return {"ok": True, "key": combo_name(x["vks"])}

    def _neck_voice(self, ident):
        if ident in ("_on", "_off"):
            r = self.neck_apply(on=ident == "_on")
            msg = "NeckFX activé." if ident == "_on" else "NeckFX à zéro, siège toujours réglable."
        else:
            r = self.neck_apply(on=True, preset=ident)
            msg = "NeckFX %s." % NECK_PRESETS[ident][0]
        if not r.get("ok"):
            msg = "NeckFX introuvable."
        elif r.get("live"):
            msg += " Pris en compte quand CSP recharge sa config."
        self._say("#" + msg)

    def _say(self, txt):
        try:
            if self.say:
                self.say([txt], prio=4)
        except Exception:
            pass

    def _watch(self):
        while True:
            time.sleep(2)
            try:
                f = self.frame_fn() or {}
                is_ac = bool(f.get("connected")) and f.get("game") == "Assetto Corsa"
                if is_ac and not self.was_ac and self.cfg.get("voice", True):
                    n = sum(1 for v in self.resolve(True).values() if v["vks"])
                    self._say("#Mode Assetto Corsa. %d commandes vocales prêtes." % n)
                self.was_ac = is_ac
            except Exception:
                pass

    # ------------------------------------------------------------------ mods
    KUNOS_CARS = set("""abarth500 abarth500_s1 alfa_romeo_giulietta_qv alfa_romeo_giulietta_qv_le bmw_1m bmw_1m_s3 bmw_m3_e30
        bmw_m3_e30_drift bmw_m3_e30_dtm bmw_m3_e30_gra bmw_m3_e30_s1 bmw_m3_e92 bmw_m3_e92_drift bmw_m3_e92_s1 bmw_m3_gt2 bmw_z4
        bmw_z4_drift bmw_z4_gt3 bmw_z4_s1 ferrari_312t ferrari_458 ferrari_458_gt2 ferrari_458_s3 ferrari_599xxevo ferrari_f40
        ferrari_f40_s3 ferrari_laferrari ktm_xbow_r lotus_2_eleven lotus_2_eleven_gt4 lotus_49 lotus_98t lotus_elise_sc
        lotus_elise_sc_s1 lotus_elise_sc_s2 lotus_evora_gtc lotus_evora_gte lotus_evora_gte_carbon lotus_evora_gx lotus_evora_s
        lotus_evora_s_s2 lotus_exige_240 lotus_exige_240_s3 lotus_exige_s lotus_exige_s_roadster lotus_exige_scura
        lotus_exige_v6_cup lotus_exos_125 lotus_exos_125_s1 mclaren_mp412c mclaren_mp412c_gt3 mercedes_sls mercedes_sls_gt3
        p4-5_2011 pagani_huayra pagani_zonda_r ruf_yellowbird shelby_cobra_427sc tatuusfa1""".split())
    KUNOS_TRACKS = {"drift", "imola", "magione", "monza", "mugello", "spa", "trento-bondone"}

    def mods_count(self):
        d = self.ac_dir()
        if not d:
            return {"cars": 0, "carsMod": 0, "tracks": 0, "tracksMod": 0}
        cars = [os.path.basename(x) for x in glob.glob(os.path.join(d, "content", "cars", "*")) if os.path.isdir(x)]
        trk = [os.path.basename(x) for x in glob.glob(os.path.join(d, "content", "tracks", "*")) if os.path.isdir(x)]
        cm = [c for c in cars if not c.startswith("ks_") and c not in self.KUNOS_CARS]
        tm = [t for t in trk if not t.startswith("ks_") and t not in self.KUNOS_TRACKS]
        return {"cars": len(cars), "carsMod": len(cm), "tracks": len(trk), "tracksMod": len(tm), "modCars": sorted(cm)[:300], "modTracks": sorted(tm)[:300]}

    @staticmethod
    def _seven():
        for p in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe", shutil.which("7z") or ""):
            if p and os.path.isfile(p):
                return p
        return None

    def downloads(self):
        dl = os.path.join(os.path.expanduser("~"), "Downloads")
        out = []
        if os.path.isdir(dl):
            for f in os.listdir(dl):
                p = os.path.join(dl, f)
                if f.lower().endswith((".zip", ".7z", ".rar")) and os.path.isfile(p) and time.time() - os.path.getmtime(p) < 120 * 86400:
                    out.append({"name": f, "mb": round(os.path.getsize(p) / 1e6, 1), "t": os.path.getmtime(p),
                                "can": f.lower().endswith(".zip") or bool(self._seven())})
        return sorted(out, key=lambda x: -x["t"])[:40]

    def mod_install(self, name):
        d = self.ac_dir()
        if not d:
            return {"ok": False, "error": "Assetto Corsa introuvable"}
        src = os.path.join(os.path.expanduser("~"), "Downloads", os.path.basename(name or ""))
        if not os.path.isfile(src):
            return {"ok": False, "error": "Archive introuvable"}
        tmp = tempfile.mkdtemp(prefix="rsim_mod_")
        try:
            if src.lower().endswith(".zip"):
                with zipfile.ZipFile(src) as z:
                    for m in z.namelist():                         # pas de chemin qui sort du dossier temporaire
                        if m.startswith(("/", "\\")) or ".." in m.replace("\\", "/").split("/"):
                            return {"ok": False, "error": "Archive suspecte : rien n'est installé."}
                    z.extractall(tmp)
            else:
                sz = self._seven()
                if not sz:
                    return {"ok": False, "error": "Installe 7-Zip pour les .7z / .rar (ou passe par Content Manager)."}
                subprocess.run([sz, "x", "-y", "-o" + tmp, src], capture_output=True, timeout=600,
                               creationflags=0x08000000 if IS_WIN else 0)
            cars, tracks, ext = [], [], False
            for root, dirs, files in os.walk(tmp):
                rel = os.path.relpath(root, tmp)
                if any(rel == c or rel.startswith(c + os.sep) for c in cars + tracks):
                    continue
                low = {f.lower() for f in files}
                if "data.acd" in low or (os.path.isfile(os.path.join(root, "ui", "ui_car.json")) and ("data" in dirs or "data.acd" in low)):
                    cars.append(rel)
                elif os.path.isfile(os.path.join(root, "ui", "ui_track.json")) or (any(f.endswith(".kn5") for f in low) and
                                                                                   (os.path.isdir(os.path.join(root, "ui")) and
                                                                                    glob.glob(os.path.join(root, "ui", "*", "ui_track.json")))):
                    tracks.append(rel)
                if os.path.basename(root).lower() == "extension" and rel.count(os.sep) <= 1:
                    ext = True
            if not cars and not tracks:
                return {"ok": False, "error": "Ni voiture ni circuit trouvé dans l'archive" + (" (c'est une extension : installe-la via Content Manager)" if ext else "") + "."}
            done = []
            for kind, lst in (("cars", cars), ("tracks", tracks)):
                for rel in lst:
                    nm = os.path.basename(os.path.join(tmp, rel)) if rel != "." else os.path.splitext(os.path.basename(src))[0]
                    dst = os.path.join(d, "content", kind, nm)
                    if os.path.isdir(dst):
                        shutil.rmtree(dst)
                    shutil.copytree(os.path.join(tmp, rel), dst)
                    done.append({"kind": "voiture" if kind == "cars" else "circuit", "name": nm})
            return {"ok": True, "installed": done}
        except Exception as e:
            return {"ok": False, "error": "Installation impossible : %s" % e}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ------------------------------------------------------------------ sessions rapides (race.ini ecrit par CM)
    def _sdir(self):
        p = os.path.join(self.base, "ac_sessions")
        os.makedirs(p, exist_ok=True)
        return p

    def sessions(self):
        out = []
        for f in sorted(glob.glob(os.path.join(self._sdir(), "*.json"))):
            try:
                out.append(json.load(open(f, encoding="utf-8")))
            except Exception:
                pass
        last = os.path.join(CFG, "race.ini")
        info = None
        if os.path.isfile(last):
            r = ini_parse(_read(last)[0]).get("RACE", {})
            info = {"car": r.get("MODEL", ""), "track": r.get("TRACK", ""), "layout": r.get("CONFIG_TRACK", ""),
                    "t": os.path.getmtime(last)}
        return {"list": out, "last": info}

    def session_save(self, name):
        last = os.path.join(CFG, "race.ini")
        if not os.path.isfile(last):
            return {"ok": False, "error": "Aucune session à enregistrer : lance d'abord une session depuis Content Manager."}
        sid = re.sub(r"[^a-z0-9]+", "_", norm(name or "session")).strip("_")[:30] or "session"
        shutil.copy2(last, os.path.join(self._sdir(), sid + ".ini"))
        r = ini_parse(_read(last)[0]).get("RACE", {})
        meta = {"id": sid, "name": (name or "Session")[:40], "car": r.get("MODEL", ""), "track": r.get("TRACK", ""),
                "layout": r.get("CONFIG_TRACK", ""), "t": time.time()}
        json.dump(meta, open(os.path.join(self._sdir(), sid + ".json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return {"ok": True, "session": meta}

    def session_delete(self, sid):
        for ext in (".ini", ".json"):
            p = os.path.join(self._sdir(), os.path.basename(sid or "") + ext)
            if os.path.isfile(p):
                os.remove(p)
        return {"ok": True}

    def session_launch(self, sid):
        if self.running():
            return {"ok": False, "error": "Assetto Corsa tourne déjà."}
        d = self.ac_dir()
        src = os.path.join(self._sdir(), os.path.basename(sid or "") + ".ini")
        exe = os.path.join(d, "acs.exe") if d else ""
        if not os.path.isfile(src) or not os.path.isfile(exe):
            return {"ok": False, "error": "Session ou jeu introuvable"}
        dst = os.path.join(CFG, "race.ini")
        if os.path.isfile(dst):
            self._backup([dst], "session")
        shutil.copy2(src, dst)
        try:
            subprocess.Popen([exe], cwd=d, creationflags=0x00000008 if IS_WIN else 0)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": "Lancement impossible : %s" % e}

    # ------------------------------------------------------------------ sauvegarde complete de la config
    def _bdir(self):
        p = os.path.join(self.base, "sauvegardes_jeux", "Assetto_Corsa_complet")
        os.makedirs(p, exist_ok=True)
        return p

    def backups(self):
        return [{"name": os.path.basename(f), "mb": round(os.path.getsize(f) / 1e6, 1), "t": os.path.getmtime(f)}
                for f in sorted(glob.glob(os.path.join(self._bdir(), "*.zip")), reverse=True)[:15]]

    def backup_now(self):
        if not os.path.isdir(CFG):
            return {"ok": False, "error": "Dossier Documents\\Assetto Corsa\\cfg introuvable"}
        name = "AC_config_%s.zip" % time.strftime("%Y-%m-%d_%H-%M")
        p = os.path.join(self._bdir(), name)
        m = self.mods_count()
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _, files in os.walk(CFG):
                for f in files:
                    full = os.path.join(root, f)
                    if os.path.getsize(full) < 20e6:
                        z.write(full, os.path.join("cfg", os.path.relpath(full, CFG)))
            z.writestr("mods.json", json.dumps({"cars": m.get("modCars", []), "tracks": m.get("modTracks", [])}, ensure_ascii=False, indent=1))
            z.writestr("rsim_ac_suite.json", json.dumps(self.cfg, ensure_ascii=False, indent=1))
        return {"ok": True, "name": name}

    def backup_restore(self, name):
        if self.running():
            return {"ok": False, "error": "Ferme Assetto Corsa d'abord."}
        p = os.path.join(self._bdir(), os.path.basename(name or ""))
        if not os.path.isfile(p):
            return {"ok": False, "error": "Sauvegarde introuvable"}
        self.backup_now()                                   # filet : etat actuel sauvegarde avant de restaurer
        with zipfile.ZipFile(p) as z:
            for m in z.namelist():
                if not m.startswith("cfg/") or ".." in m.split("/") or m.endswith("/"):
                    continue
                dst = os.path.join(CFG, *m[4:].split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(m) as s, open(dst, "wb") as o:
                    shutil.copyfileobj(s, o)
            try:
                mods = json.loads(z.read("mods.json"))
            except Exception:
                mods = {}
        self._res["t"] = 0
        have = set(self.mods_count().get("modCars", [])) | set(self.mods_count().get("modTracks", []))
        missing = [x for x in mods.get("cars", []) + mods.get("tracks", []) if x not in have]
        return {"ok": True, "missing": missing[:200]}

    # ------------------------------------------------------------------ tout pour la page
    def overview(self, hz=0):
        st = self.status()
        return {"status": st, "cfg": self.cfg, "modes": [{"id": k, "name": n, "desc": d} for k, n, d in MODES5],
                "styles": {k: v for k, v in STYLES.items()}, "neck": self.neck_info(),
                "keys": self.keys_plan(), "sessions": self.sessions(), "backups": self.backups(), "undo": self.undo_list(),
                "last": self.last, "seven": bool(self._seven())}
