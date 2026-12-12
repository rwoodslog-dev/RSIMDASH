# RSIM - reglages automatiques des jeux (onglet PC & jeux).
# Le Mans Ultimate : graphismes (UserData/Config_DX11.ini + player/Settings.JSON) selon la carte graphique,
# et synchro des touches de la button box avec player/keyboard.json.
# Toujours : jeu ferme, sauvegarde avant d'ecrire (UserData/rsim_sauvegardes/<date>/), restauration possible.
import json
import os
import re
import shutil
import time

import inputs
import telemetry

# ------------------------------------------------------------------ graphismes LMU par niveau de carte (1..4)
#            (section/fichier, cle, [niv1, niv2, niv3, niv4], libelle)
LMU_GFX = [
    ("ini", "MSAA", [0, 2, 4, 8], "Anticrénelage MSAA (0 = off, 2x, 4x, 8x)"),
    ("ini", "UseFXAA", [1, 0, 0, 0], "FXAA (anticrénelage léger)"),
    ("ini", "EPostProcessingSettings", [1, 2, 3, 4], "Post-traitement"),
    ("ini", "VSyncMode", [0, 0, 0, 0], "Synchro verticale"),
    ("json", "Max Visible Vehicles", [10, 14, 20, 30], "Voitures visibles"),
    ("json", "Opponent Detail", [0, 1, 1, 2], "Détail adversaires (0 bas → 3 full)"),
    ("json", "Player Detail", [1, 2, 2, 3], "Détail de ta voiture"),
    ("json", "Track Detail", [0, 1, 1, 2], "Détail du circuit"),
    ("json", "Shadows", [1, 2, 3, 4], "Ombres (0 off → 4 ultra)"),
    ("json", "Shadow Blur", [1, 1, 2, 3], "Flou des ombres"),
    ("json", "Special FX", [1, 1, 2, 3], "Effets spéciaux"),
    ("json", "Texture Detail", [1, 2, 2, 3], "Textures"),
    ("json", "Texture Filter", [2, 4, 4, 5], "Filtrage anisotrope"),
    ("json", "Environment Reflections", [0, 1, 2, 3], "Reflets environnement"),
    ("json", "Road Reflections", [0, 1, 1, 2], "Reflets route mouillée"),
    ("json", "Rain FX Quality", [0, 1, 1, 2], "Effets de pluie"),
    ("json", "Soft Particles", [0, 1, 1, 2], "Particules douces"),
    ("json", "Garage Car Detail", [0.01, 0.01, 0.01, 0.01], "Détail voiture au garage (gain de FPS gratuit)"),
    ("json", "Wind and Crowd Motion", [False, False, False, True], "Vent / foule animés"),
    ("json", "Headlights On Cars", [False, True, True, True], "Phares éclairant les autres voitures"),
]
# FPS mini avant baisse auto des details (0 = off) : filet de securite dans les gros pelotons
LMU_AUTO_FPS = [45, 60, 75, 90]


# ------------------------------------------------------------------ modes (comme les reglages FFB : on choisit ce qu'on veut)
MODES = {
    "perf": ("Performance", "FPS max, au détriment de la qualité"),
    "bal": ("Équilibré", "FPS et qualité 50/50"),
    "qual": ("Qualité", "La plus belle image que ton PC tient"),
    "eco": ("Éco", "Graphismes légers + FPS bloqués à 60 : PC plus frais et silencieux"),
}


def mode_level(tier, mode):
    """Niveau de detail 1..4 selon la carte graphique (tier 1..4) et le mode choisi."""
    t = max(1, min(4, int(tier or 2)))
    return {"perf": max(1, t - 1), "qual": min(4, t + 1), "eco": max(1, t - 1)}.get(mode, t)


def fps_cap(mode, hz):
    """Limite d'images : 0 = illimite."""
    hz = int(hz or 0) or 144
    return {"perf": 0, "bal": min(hz, 120), "qual": min(hz, 90), "eco": 60}.get(mode, min(hz, 120))


def lmu_dir(sims):
    s = next((x for x in sims if x.get("name") == "Le Mans Ultimate" and x.get("dir")), None)
    return s["dir"] if s else None


def _paths(d):
    u = os.path.join(d, "UserData")
    return {"ini": os.path.join(u, "Config_DX11.ini"), "json": os.path.join(u, "player", "Settings.JSON"),
            "keys": os.path.join(u, "player", "keyboard.json"), "backup": os.path.join(u, "rsim_sauvegardes")}


def lmu_running():
    return any(p.startswith("le mans ultimate") or p.startswith("lemansultimate") for p in telemetry.running_processes())


def _read_ini(path):
    vals = {}
    for line in open(path, encoding="utf-8", errors="ignore").read().splitlines():
        m = re.match(r"^\s*(\w+)\s*=\s*([^/\r\n]*)", line)
        if m:
            vals[m.group(1)] = m.group(2).strip()
    return vals


def _num(v):
    try:
        f = float(v)
        return int(f) if f == int(f) else f
    except (TypeError, ValueError):
        return v


def lmu_plan(d, tier, mode="bal", hz=0):
    p = _paths(d)
    if not (os.path.isfile(p["ini"]) and os.path.isfile(p["json"])):
        return {"error": "Fichiers de réglages LMU introuvables (lance LMU une fois)."}
    ini = _read_ini(p["ini"])
    js = json.load(open(p["json"], encoding="utf-8")).get("Graphic Options", {})
    t = mode_level(tier, mode) - 1
    rows = []
    for src, key, vals, label in LMU_GFX:
        cur = _num(ini.get(key)) if src == "ini" else js.get(key)
        new = vals[t]
        rows.append({"src": src, "key": key, "label": label, "cur": cur, "new": new, "change": cur != new})
    cur = js.get("Auto Detail Framerate")
    af = {"perf": LMU_AUTO_FPS[min(3, t + 1)], "eco": 0, "qual": LMU_AUTO_FPS[max(0, t - 1)]}.get(mode, LMU_AUTO_FPS[t])
    rows.append({"src": "json", "key": "Auto Detail Framerate", "label": "Baisse auto des détails sous (FPS)", "cur": cur,
                 "new": af, "change": cur != af})
    return {"rows": rows, "res": "%sx%s @ %s Hz" % (ini.get("VideoResW"), ini.get("VideoResH"), ini.get("VideoRefreshRate")),
            "backups": lmu_backups(d)}


def _backup(d, files):
    p = _paths(d)
    dst = os.path.join(p["backup"], time.strftime("%Y-%m-%d_%H-%M-%S"))
    os.makedirs(dst, exist_ok=True)
    for f in files:
        if os.path.isfile(p[f]):
            shutil.copy2(p[f], os.path.join(dst, os.path.basename(p[f])))
    return dst


def lmu_backups(d):
    b = _paths(d)["backup"]
    return sorted(os.listdir(b), reverse=True)[:10] if os.path.isdir(b) else []


def lmu_apply_gfx(d, tier, mode="bal", hz=0):
    if lmu_running():
        return {"ok": False, "error": "Ferme LMU d'abord : le jeu réécrit ses réglages en quittant."}
    plan = lmu_plan(d, tier, mode, hz)
    if "error" in plan:
        return {"ok": False, "error": plan["error"]}
    p = _paths(d)
    bk = _backup(d, ("ini", "json", "keys"))
    # Config_DX11.ini : on remplace seulement les valeurs, le reste du fichier ne bouge pas
    txt = open(p["ini"], encoding="utf-8", errors="ignore").read()
    for r in plan["rows"]:
        if r["src"] == "ini" and r["change"]:
            txt = re.sub(r"(?m)^(\s*%s\s*=\s*)[^/\r\n]*" % re.escape(r["key"]), lambda m: m.group(1) + str(r["new"]), txt)
    with open(p["ini"], "w", encoding="utf-8", newline="") as f:
        f.write(txt)
    _write_json(p["json"], lambda js: [js.setdefault("Graphic Options", {}).__setitem__(r["key"], r["new"])
                                       for r in plan["rows"] if r["src"] == "json" and r["change"]])
    return {"ok": True, "backup": os.path.basename(bk), "changed": sum(1 for r in plan["rows"] if r["change"])}


def _write_json(path, fn):
    js = json.load(open(path, encoding="utf-8"))
    fn(js)
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:      # meme mise en forme que LMU (indentation 2, CRLF)
        f.write(json.dumps(js, indent=2, ensure_ascii=False))


def lmu_restore(d, name):
    if lmu_running():
        return {"ok": False, "error": "Ferme LMU d'abord."}
    p = _paths(d)
    src = os.path.join(p["backup"], os.path.basename(name or ""))
    if not name or not os.path.isdir(src):
        return {"ok": False, "error": "Sauvegarde introuvable"}
    for k in ("ini", "json", "keys"):
        f = os.path.join(src, os.path.basename(p[k]))
        if os.path.isfile(f):
            shutil.copy2(f, p[k])
    return {"ok": True}


# ------------------------------------------------------------------ touches : button box <-> keyboard.json de LMU
# texte du bouton de la box -> nom de l'action dans LMU
LMU_ACTIONS = {
    "IGNITION": "Ignition", "START": "Starter", "PIT LIMIT": "Speed Limiter", "PHARES": "Headlights", "ESSUIE-G.": "Wipers",
    "APPEL PHARES": "Headlights Pulse", "MFD SUIVANT": "Driver Overlay Next MFD", "MFD PRÉCÉDENT": "Driver Overlay Previous MFD",
    "MFD ▶": "Driver Overlay Next MFD", "MFD ◀": "Driver Overlay Previous MFD", "CAMÉRA": "Driving Cameras", "REGARD ARRIÈRE": "Rear Look",
    "REGARD ARR.": "Rear Look", "SIÈGE ▲ AVANT": "Adjust Seat Fore", "SIÈGE ▼ ARRIÈRE": "Adjust Seat Aft", "SIÈGE ⇧ HAUT": "Adjust Seat Up",
    "SIÈGE ⇩ BAS": "Adjust Seat Down", "CDV +": "Increase Vertical FOV", "CDV −": "Decrease Vertical FOV", "ATH / HUD": "Driver Overlay Toggle HUD",
    "RÉTROVISEUR": "Toggle Mirror", "CARTE CIRCUIT": "Driver Overlay Cycle Track Map", "CLASSEMENT +": "Driver Overlay Cycle Standings Data",
}
for _i in range(1, 10):
    LMU_ACTIONS["💬 %d" % _i] = "Quick Chat #%d" % _i
# boutons +/- : on les reconnait par ce qu'ils reglent (etiquette de la valeur voisine) -> voir _pm()
LMU_PM = {"TC": ("Traction Control Down", "Traction Control Up"), "ABS": ("Antilock Brake System Down", "Antilock Brake System Up"),
          "MOTEUR": ("Decrement Motor Map", "Increment Motor Map"), "FREIN AV/AR": ("Bias Rearward", "Bias Forward")}


def dik_to_key(dik):
    """Code DirectInput (keyboard.json) -> nom de touche RSIM."""
    for name, sc in inputs.SCAN.items():
        d = (sc & 0xFF) | (0x80 if sc > 0xFF else 0)
        if d == dik and not re.match(r"^F(1[3-9]|2\d)$", name):
            return name
    return None


def _pm(widgets):
    """Associe chaque bouton -/+ a la valeur affichee entre les deux (TC, ABS, MOTEUR...)."""
    out = {}
    vals = [w for w in widgets if w.get("type") == "value" and (w.get("label") or "") in LMU_PM]
    for v in vals:
        cy = v["y"] + v["h"] / 2
        near = [w for w in widgets if w.get("type") == "button" and w.get("text") in ("−", "+", "-")
                and abs(w["y"] + w["h"] / 2 - cy) < v["h"] / 2 and abs((w["x"] + w["w"] / 2) - (v["x"] + v["w"] / 2)) < v["w"] * 1.4]
        for w in near:
            out[w["id"]] = LMU_PM[v["label"]][0 if w.get("text") in ("−", "-") else 1]
    return out


def lmu_keys_plan(d, box):
    p = _paths(d)
    if not os.path.isfile(p["keys"]):
        return {"error": "keyboard.json introuvable"}
    inp = json.load(open(p["keys"], encoding="utf-8")).get("Input", {})
    rows = []
    for page in box.get("pages", []):
        pm = _pm(page.get("widgets", []))
        for w in page.get("widgets", []):
            if w.get("type") not in ("button", "switch") or w.get("act") != "key" or not w.get("key"):
                continue
            act = pm.get(w["id"]) or LMU_ACTIONS.get(w.get("text", ""))
            if not act:
                continue
            game = inp.get(act)
            gk = dik_to_key(game) if isinstance(game, int) else None
            rows.append({"page": page.get("name"), "id": w["id"], "text": w.get("text"), "action": act, "box": w["key"], "game": gk,
                         "status": "ok" if gk == w["key"] else ("box" if gk else "jeu")})
    return {"rows": rows}


def lmu_keys_apply(d, box):
    """1) bouton deja assigne dans LMU -> la box prend la touche du jeu ; 2) action libre dans LMU -> on y ecrit la touche de la box."""
    if lmu_running():
        return {"ok": False, "error": "Ferme LMU d'abord : il réécrit keyboard.json en quittant."}, None
    plan = lmu_keys_plan(d, box)
    if "error" in plan:
        return {"ok": False, "error": plan["error"]}, None
    p = _paths(d)
    bk = _backup(d, ("keys",))
    by_id = {r["id"]: r for r in plan["rows"]}
    nb_box = nb_game = 0
    used = {}
    inp = json.load(open(p["keys"], encoding="utf-8")).get("Input", {})
    for a, v in inp.items():
        used.setdefault(v, []).append(a)
    for page in box.get("pages", []):
        for w in page.get("widgets", []):
            r = by_id.get(w.get("id"))
            if r and r["status"] == "box":
                w["key"] = r["game"]
                nb_box += 1
    to_write = {}
    for r in plan["rows"]:
        if r["status"] == "jeu":
            sc = inputs.SCAN.get(r["box"])
            if sc is None:
                continue
            dik = (sc & 0xFF) | (0x80 if sc > 0xFF else 0)
            if any(a != r["action"] for a in used.get(dik, [])):      # touche deja prise par autre chose dans LMU : on ne casse rien
                continue
            to_write[r["action"]] = dik
    if to_write:
        _write_json(p["keys"], lambda js: js.setdefault("Input", {}).update(to_write))
        nb_game = len(to_write)
    return {"ok": True, "backup": os.path.basename(bk), "box": nb_box, "game": nb_game}, box


# ------------------------------------------------------------------ autres jeux (formats verifies sur les fichiers du PC de Remi)
# On ne modifie QUE des reglages deja presents dans le fichier du jeu, apres sauvegarde. Regle = (fichier, format, emplacement, [niv1..4], libelle)
LA = os.environ.get("LOCALAPPDATA", "")
DOCS = os.path.join(os.path.expanduser("~"), "Documents")
UE = "ScalabilityGroups"
WRCA = "/Script/WRC.OptionsAdvancedGraphicsSettings"
GAMES = {
    "Assetto Corsa Rally": {
        # le jeu garde ses graphismes dans sa sauvegarde (PlayerDataSaveSlot.sav) et reecrit ce fichier en quittant :
        # RSIM donne donc les valeurs a regler a la main dans Options > Graphismes (verifie le 06/12 : ini ecrase au lancement)
        "manual": True,
        "files": {"ini": [os.path.join(LA, "acr", "Saved", "Config", "Windows", "GameUserSettings.ini")]},
        "procs": ("acr", "rally"),
        "rules": [("ini", "ini", (UE, "sg.ViewDistanceQuality"), [1, 2, 3, 3], "Distance de vue"),
                  ("ini", "ini", (UE, "sg.AntiAliasingQuality"), [1, 2, 3, 3], "Anticrénelage"),
                  ("ini", "ini", (UE, "sg.ShadowQuality"), [0, 1, 2, 3], "Ombres"),
                  ("ini", "ini", (UE, "sg.GlobalIlluminationQuality"), [0, 1, 2, 3], "Illumination globale"),
                  ("ini", "ini", (UE, "sg.ReflectionQuality"), [0, 1, 2, 3], "Reflets"),
                  ("ini", "ini", (UE, "sg.PostProcessQuality"), [0, 1, 2, 3], "Post-traitement"),
                  ("ini", "ini", (UE, "sg.TextureQuality"), [1, 2, 3, 3], "Textures"),
                  ("ini", "ini", (UE, "sg.EffectsQuality"), [0, 1, 2, 3], "Effets"),
                  ("ini", "ini", (UE, "sg.FoliageQuality"), [0, 2, 2, 3], "Végétation"),
                  ("ini", "ini", (UE, "sg.ShadingQuality"), [1, 2, 2, 3], "Ombrage des matériaux"),
                  ("ini", "ini", (UE, "sg.LandscapeQuality"), [1, 2, 3, 3], "Terrain"),
                  ("ini", "ini", ("/Script/dmengine.DMGameUserSettings", "bUseVSync"), ["False"] * 4, "Synchro verticale"),
                  ("ini", "ini", ("/Script/dmengine.DMGameUserSettings", "FrameRateLimit"), ["@fps"] * 4, "Limite d'images (0 = aucune)")]},
    "Assetto Corsa Competizione": {
        "files": {"ini": [os.path.join(LA, "AC2", "Saved", "Config", "WindowsNoEditor", "GameUserSettings.ini")],
                  "json": [os.path.join(DOCS, "Assetto Corsa Competizione", "Config", "menuSettings.json")]},
        "procs": ("ac2-win64",),
        "rules": [("ini", "ini", (UE, "sg.ViewDistanceQuality"), [1, 2, 3, 3], "Distance de vue"),
                  ("ini", "ini", (UE, "sg.AntiAliasingQuality"), [1, 2, 3, 3], "Anticrénelage"),
                  ("ini", "ini", (UE, "sg.ShadowQuality"), [0, 2, 2, 3], "Ombres"),
                  ("ini", "ini", (UE, "sg.PostProcessQuality"), [0, 1, 2, 3], "Post-traitement"),
                  ("ini", "ini", (UE, "sg.TextureQuality"), [1, 2, 2, 3], "Textures"),
                  ("ini", "ini", (UE, "sg.EffectsQuality"), [0, 1, 2, 3], "Effets"),
                  ("ini", "ini", (UE, "sg.FoliageQuality"), [0, 1, 2, 3], "Végétation"),
                  ("json", "json", ("graphicOptions", "maxCarsVisible"), [12, 20, 28, 40], "Voitures visibles"),
                  ("json", "json", ("graphicOptions", "mirrorQualityLevel"), [0, 1, 2, 3], "Qualité rétros"),
                  ("json", "json", ("graphicOptions", "shadowDistanceQuality"), [1, 2, 3, 3], "Distance des ombres"),
                  ("json", "json", ("graphicOptions", "volumetricFog"), [0, 1, 2, 3], "Brouillard volumétrique"),
                  ("json", "json", ("graphicOptions", "bloomQuality"), [2, 3, 4, 5], "Halo lumineux (bloom)"),
                  ("json", "json", ("graphicOptions", "foliageLodQuality"), [0, 1, 2, 3], "Détail végétation"),
                  ("ini", "ini", ("/Script/Engine.GameUserSettings", "FrameRateLimit"), ["@fps"] * 4, "Limite d'images (0 = aucune)")]},
    "Assetto Corsa": {
        "files": {"ini": [os.path.join(DOCS, "Assetto Corsa", "cfg", "video.ini")]},
        "procs": ("acs.exe", "acs_x86"),
        "rules": [("ini", "ini", ("VIDEO", "VSYNC"), [0, 0, 0, 0], "Synchro verticale"),
                  ("ini", "ini", ("VIDEO", "AASAMPLES"), [2, 4, 4, 8], "Anticrénelage MSAA"),
                  ("ini", "ini", ("VIDEO", "ANISOTROPIC"), [4, 16, 16, 16], "Filtrage anisotrope"),
                  ("ini", "ini", ("VIDEO", "SHADOW_MAP_SIZE"), [1024, 2048, 2048, 4096], "Taille des ombres"),
                  ("ini", "ini", ("ASSETTOCORSA", "WORLD_DETAIL"), [3, 4, 5, 5], "Détail du monde"),
                  ("ini", "ini", ("CUBEMAP", "FACES_PER_FRAME"), [1, 2, 3, 6], "Reflets : faces par image"),
                  ("ini", "ini", ("CUBEMAP", "SIZE"), [512, 1024, 1024, 2048], "Reflets : taille"),
                  ("ini", "ini", ("MIRROR", "HQ"), [0, 0, 1, 1], "Rétro haute qualité"),
                  ("ini", "ini", ("EFFECTS", "SMOKE"), [1, 2, 3, 4], "Fumée"),
                  ("ini", "ini", ("EFFECTS", "MOTION_BLUR"), [0, 0, 0, 0], "Flou de mouvement"),
                  ("ini", "ini", ("POST_PROCESS", "QUALITY"), [1, 3, 4, 5], "Qualité post-traitement"),
                  ("ini", "ini", ("VIDEO", "FPS_CAP_MS"), ["@fpsms"] * 4, "Limite d'images (ms par image, 0 = aucune)")]},
    "Automobilista 2": {
        "files": {"xml": [os.path.join(DOCS, "Automobilista 2", "graphicsconfigdx11.xml")]},
        "procs": ("ams2",),
        "rules": [("xml", "attr", ("Vsync", "vsync"), [0, 0, 0, 0], "Synchro verticale"),
                  ("xml", "attr", ("MaxVisibleVehicles", "maxvisiblevehicles"), [10, 14, 20, 30], "Voitures visibles"),
                  ("xml", "attr", ("CarDetailLevel", "cardetaillevel"), [1, 2, 3, 4], "Détail voitures"),
                  ("xml", "attr", ("TrackDetailLevel", "trackdetaillevel"), [1, 2, 3, 4], "Détail circuit"),
                  ("xml", "attr", ("ShadowDetailLevel", "shadowdetaillevel"), [1, 2, 3, 4], "Ombres"),
                  ("xml", "attr", ("MotionblurLevel", "motionblurLevel"), [0, 0, 0, 0], "Flou de mouvement"),
                  ("xml", "attr", ("EffectsDetailLevel", "effectsdetaillevel"), [1, 2, 3, 4], "Effets"),
                  ("xml", "attr", ("ParticlesDetailLevel", "particlesdetaillevel"), [1, 1, 2, 3], "Particules"),
                  ("xml", "attr", ("EnvmapDetailLevel", "envmapdetaillevel"), [1, 2, 3, 4], "Reflets environnement"),
                  ("xml", "attr", ("EnvmapReflectionDetailLevel", "envmapreflectiondetaillevel"), [1, 2, 2, 3], "Qualité des reflets"),
                  ("xml", "attr", ("AntiAlias", "antialias"), [0, 1, 2, 3], "Anticrénelage"),
                  ("xml", "attr", ("TextureResolution", "textureresolution"), [1, 2, 2, 2], "Résolution des textures")]},
    "EA SPORTS WRC": {
        "files": {"ini": [os.path.join(LA, "WRC", "Saved", "Config", "WindowsNoEditor", "GameUserSettings.ini")],
                  "ini2": [os.path.join(LA, "WRC", "Saved", "Config", "WindowsNoEditor", "Scalability.ini")]},
        "procs": ("wrc.exe", "wrc_dx12.exe", "easportswrc"),
        "rules": [("ini", "ini", ("/Script/WRC.WRCGameUserSettings", "bUseVSync"), ["False"] * 4, "Synchro verticale"),
                  ("ini", "ini", ("/Script/WRC.WRCGameUserSettings", "FrameRateLimit"), ["@fps"] * 4, "Limite d'images (0 = aucune)"),
                  ("ini", "ini", ("/Script/WRC.WRCGameUserSettings", "bMotionBlurEnabled"), ["False"] * 4, "Flou de mouvement"),
                  ("ini", "ini", (UE, "sg.ViewDistanceQuality"), [1, 2, 3, 3], "Distance de vue"),
                  ("ini", "ini", (UE, "sg.ShadowQuality"), [0, 1, 2, 3], "Ombres"),
                  ("ini", "ini", (UE, "sg.PostProcessQuality"), [0, 1, 2, 3], "Post-traitement"),
                  ("ini", "ini", (UE, "sg.TextureQuality"), [1, 2, 3, 3], "Textures"),
                  ("ini", "ini", (UE, "sg.EffectsQuality"), [0, 1, 2, 3], "Effets"),
                  ("ini", "ini", (UE, "sg.FoliageQuality"), [0, 1, 2, 3], "Végétation"),
                  ("ini", "ini", (UE, "sg.ShadingQuality"), [1, 2, 3, 3], "Ombrage des matériaux"),
                  ("ini2", "ini", (WRCA, "ShadowQuality"), [0, 1, 2, 3], "Ombres (avancé)"),
                  ("ini2", "ini", (WRCA, "TextureQuality"), [1, 2, 3, 3], "Textures (avancé)"),
                  ("ini2", "ini", (WRCA, "PostProcessQuality"), [0, 1, 2, 3], "Post-traitement (avancé)"),
                  ("ini2", "ini", (WRCA, "DistanceQuality"), [1, 2, 3, 3], "Distance d'affichage"),
                  ("ini2", "ini", (WRCA, "Trees"), [1, 2, 3, 3], "Arbres"),
                  ("ini2", "ini", (WRCA, "Objects"), [1, 2, 3, 3], "Objets"),
                  ("ini2", "ini", (WRCA, "GroundCover"), [1, 2, 3, 4], "Végétation au sol"),
                  ("ini2", "ini", (WRCA, "Weather"), [1, 2, 3, 3], "Météo"),
                  ("ini2", "ini", (WRCA, "Track"), [1, 2, 2, 3], "Détail de la route"),
                  ("ini2", "ini", (WRCA, "Crowd"), [0, 0, 1, 2], "Spectateurs"),
                  ("ini2", "ini", (WRCA, "bMotionBlur"), ["False"] * 4, "Flou de mouvement (avancé)"),
                  ("ini2", "ini", (WRCA, "bSkidmarks"), ["False", "True", "True", "True"], "Traces de pneus")]},
    "RaceRoom": {
        "files": {"xml": [os.path.join(DOCS, "My Games", "SimBin", "RaceRoom Racing Experience", "UserData", "graphics_options.xml")]},
        "procs": ("rrre",),
        "rules": [("xml", "tag", "enableVSync", ["false"] * 4, "Synchro verticale"),
                  ("xml", "tag", "multiSampleLevel", [2, 4, 4, 8], "Anticrénelage MSAA"),
                  ("xml", "tag", "visibleCars", [10, 12, 20, 32], "Voitures visibles"),
                  ("xml", "tag", "enableMotionBlur", ["false"] * 4, "Flou de mouvement"),
                  ("xml", "tag", "shadowFilterDetail", [2, 3, 4, 4], "Filtrage des ombres"),
                  ("xml", "tag", "reflectionType", [1, 2, 3, 3], "Reflets"),
                  ("xml", "tag", "rearViewMirrorQuality", [0, 1, 2, 2], "Qualité rétro"),
                  ("xml", "tag", "shaderQuality", [1, 2, 2, 2], "Qualité shaders"),
                  ("xml", "tag", "allowedContactShadows", [4, 8, 16, 32], "Ombres de contact (voitures)"),
                  ("xml", "tag", "sharpeningFactor", ["0.50000000"] * 4, "Netteté de l'image"),
                  ("xml", "tag", "enableFXAA", ["false"] * 4, "FXAA (flou)"),
                  ("xml", "tag", "lodDetailLevel", [1, 2, 2, 3], "Niveau de détail (LOD)"),
                  ("xml", "tag", "lodTrackLevel", [1, 2, 2, 3], "Détail du circuit"),
                  ("xml", "tag", "particleDetailLevel", [0, 1, 2, 2], "Particules"),
                  ("xml", "tag", "enableSunRays", ["false", "true", "true", "true"], "Rayons du soleil"),
                  ("xml", "tag", "enableBloom", ["false", "true", "true", "true"], "Halo lumineux (bloom)"),
                  ("xml", "tag", "allowDynamicReflections", ["false", "true", "true", "true"], "Reflets dynamiques")]},
    "DiRT Rally 2.0": {
        "files": {"xml": [os.path.join(DOCS, "My Games", "DiRT Rally 2.0", "hardwaresettings", "hardware_settings_config.xml")]},
        "procs": ("dirtrally2",),
        "rules": [("xml", "el", ("resolution", "vsync"), [0, 0, 0, 0], "Synchro verticale"),
                  ("xml", "el", ("resolution", "multisampling"), ["off", "2xmsaa", "4xmsaa", "8xmsaa"], "Anticrénelage MSAA"),
                  ("xml", "el", ("textures", "quality"), [1, 2, 3, 3], "Textures"),
                  ("xml", "el", ("anisotropic", "target"), [4, 8, 16, 16], "Filtrage anisotrope"),
                  ("xml", "el", ("shadows", "size"), [1024, 2048, 3072, 4096], "Taille des ombres"),
                  ("xml", "el", ("shadows", "maskQuality"), [0, 1, 2, 2], "Qualité des ombres"),
                  ("xml", "el", ("weather", "quality"), [0, 1, 1, 2], "Météo"),
                  ("xml", "el", ("crowd", "detail"), [1, 2, 3, 4], "Spectateurs"),
                  ("xml", "el", ("vehicles", "lodQuality"), [1, 2, 3, 3], "Détail voitures"),
                  ("xml", "el", ("vehicles", "textureQuality"), [1, 2, 3, 3], "Textures voitures"),
                  ("xml", "el", ("trees", "lod"), [0.8, 1.0, 1.2, 1.5], "Détail des arbres"),
                  ("xml", "el", ("objects", "lod"), [0.8, 1.0, 1.02, 1.5], "Détail des objets"),
                  ("xml", "el", ("envmap", "facesPerFrame"), [1, 2, 3, 6], "Reflets : faces par image"),
                  ("xml", "el", ("envmap", "size"), [256, 512, 1024, 1024], "Reflets : taille"),
                  ("xml", "el", ("mirrors", "width"), [384, 512, 768, 768], "Rétros : largeur"),
                  ("xml", "el", ("mirrors", "height"), [128, 170, 256, 256], "Rétros : hauteur"),
                  ("xml", "el", ("dynamic_ambient_occ", "enabled"), ["false", "true", "true", "true"], "Occlusion ambiante"),
                  ("xml", "el", ("screenspace_reflections", "enabled"), ["false", "false", "true", "true"], "Reflets écran (SSR)"),
                  ("xml", "el", ("night_lighting", "shadowSize"), [512, 1024, 2048, 2048], "Ombres de nuit"),
                  ("xml", "el", ("motion_blur", "enabled"), ["false"] * 4, "Flou de mouvement"),
                  ("xml", "el", ("god_rays", "enabled"), ["false", "true", "true", "true"], "Rayons de lumière")]},
}


def game_files(name):
    g = GAMES.get(name) or {}
    return {k: next((f for f in v if os.path.isfile(f)), None) for k, v in g.get("files", {}).items()}


def _ini_get(txt, section, key):
    sec = None
    for line in txt.splitlines():
        s = line.strip()
        m = re.match(r"^\[(.+)\]$", s)
        if m:
            sec = m.group(1)
            continue
        m = re.match(r"^([^=;#]+?)\s*=\s*(.*)$", s)
        if m and sec == section and m.group(1) == key:
            return m.group(2).strip()
    return None


def _ini_set(txt, section, key, val):
    out, sec, done = [], None, False
    for line in txt.splitlines(keepends=True):
        s = line.strip()
        m = re.match(r"^\[(.+)\]$", s)
        if m:
            sec = m.group(1)
        else:
            m = re.match(r"^(\s*)([^=;#]+?)(\s*=\s*)(.*?)(\r?\n?)$", line)
            if m and sec == section and m.group(2) == key and not done:
                line = m.group(1) + m.group(2) + m.group(3) + str(val) + m.group(5)
                done = True
        out.append(line)
    return "".join(out)


def _xattr_re(prop, attr):
    return re.compile(r'(<prop\s+name="%s"[^>]*?\s%s=")([^"]*)(")' % (re.escape(prop), re.escape(attr)))


def _xel_re(tag, attr):
    return re.compile(r'(<%s\b[^>]*?\s%s=")([^"]*)(")' % (re.escape(tag), re.escape(attr)))


def _xtag_re(tag):
    return re.compile(r"(<%s(?:\s[^>]*)?>)([^<]*)(</%s>)" % (re.escape(tag), re.escape(tag)))


def _get(fmt, txt, loc):
    if fmt == "ini":
        return _ini_get(txt, *loc)
    if fmt == "json":
        try:
            o = json.loads(txt)
            for k in loc:
                o = o[k]
            return o
        except Exception:
            return None
    m = (_xattr_re(*loc) if fmt == "attr" else _xel_re(*loc) if fmt == "el" else _xtag_re(loc)).search(txt)
    return m.group(2) if m else None


def _set(fmt, txt, loc, val):
    if fmt == "ini":
        return _ini_set(txt, loc[0], loc[1], val)
    if fmt == "attr":
        return _xattr_re(*loc).sub(lambda m: m.group(1) + str(val) + m.group(3), txt, count=1)
    if fmt == "el":
        return _xel_re(*loc).sub(lambda m: m.group(1) + str(val) + m.group(3), txt, count=1)
    if fmt == "tag":
        return _xtag_re(loc).sub(lambda m: m.group(1) + str(val) + m.group(3), txt, count=1)
    return txt


def _same(a, b):
    return str(_num(a)).lower() == str(_num(b)).lower()


def game_running(name):
    if name == "Le Mans Ultimate":
        return lmu_running()
    procs = GAMES[name]["procs"]
    return any(any(p == x or (not x.endswith(".exe") and (p.startswith(x) or x in p)) for x in procs) for p in telemetry.running_processes())


def _read(f):
    raw = open(f, "rb").read()
    enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    return raw.decode(enc, errors="ignore"), enc


def game_plan(name, tier, mode="bal", hz=0):
    files = game_files(name)
    if not any(files.values()):
        return {"error": "Fichier de réglages introuvable (lance le jeu une fois)."}
    t = mode_level(tier, mode) - 1
    txts = {k: _read(f)[0] for k, f in files.items() if f}
    rows = []
    for fk, fmt, loc, vals, label in GAMES[name]["rules"]:
        if fk not in txts:
            continue
        cur = _get(fmt, txts[fk], loc)
        if cur is None:
            continue                                  # reglage absent : on n'invente rien
        new = vals[t]
        if new == "@fps":                              # limite d'images selon le mode et l'ecran
            new = "%.6f" % fps_cap(mode, hz)
        elif new == "@fpsms":                          # Assetto Corsa (CSP) : millisecondes par image
            fc = fps_cap(mode, hz)
            new = round(1000.0 / fc, 6) if fc else 0
        rows.append({"file": fk, "fmt": fmt, "loc": loc, "label": label, "cur": _num(cur) if not isinstance(cur, bool) else cur,
                     "new": new, "change": not _same(cur, new)})
    if not rows:
        return {"error": "Format du fichier non reconnu : rien n'est modifié."}
    if GAMES[name].get("manual"):                       # a regler dans le menu du jeu : valeurs lisibles
        for r in rows:
            if r["file"] == "ini" and str(r["loc"][1]).startswith("sg."):
                r["show"] = ["Bas", "Moyen", "Élevé", "Épique", "Cinématique"][max(0, min(4, int(_num(r["new"]) or 0)))]
            elif "FrameRateLimit" in str(r["loc"]):
                r["show"] = "Illimité" if float(r["new"]) == 0 else "%d i/s" % float(r["new"])
            elif str(r["new"]) in ("False", "True"):
                r["show"] = "Activé" if r["new"] == "True" else "Désactivé"
    return {"rows": rows, "files": [f for f in files.values() if f], "res": "", "backups": game_backups(name), "manual": bool(GAMES[name].get("manual"))}


def _gbk_dir(name):
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "sauvegardes_jeux", re.sub(r"\W+", "_", name))


def game_backups(name):
    d = _gbk_dir(name)
    return sorted(os.listdir(d), reverse=True)[:10] if os.path.isdir(d) else []


def game_apply(name, tier, mode="bal", hz=0):
    if GAMES[name].get("manual"):
        return {"ok": False, "error": "Ce jeu réécrit ses réglages au lancement : règle les valeurs affichées dans son menu Options > Graphismes."}
    if game_running(name):
        return {"ok": False, "error": "Ferme le jeu d'abord : il réécrit ses réglages en quittant."}
    plan = game_plan(name, tier, mode, hz)
    if "error" in plan:
        return {"ok": False, "error": plan["error"]}
    files = game_files(name)
    dst = os.path.join(_gbk_dir(name), time.strftime("%Y-%m-%d_%H-%M-%S"))
    os.makedirs(dst, exist_ok=True)
    index = {}
    for k, f in files.items():
        if f:
            shutil.copy2(f, os.path.join(dst, k + "_" + os.path.basename(f)))
            index[k + "_" + os.path.basename(f)] = f
    json.dump(index, open(os.path.join(dst, "chemins.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for k, f in files.items():
        rows = [r for r in plan["rows"] if r["file"] == k and r["change"]]
        if not f or not rows:
            continue
        txt, enc = _read(f)
        if k == "json":                                 # ACC : JSON reecrit proprement (tabulations comme le jeu)
            js = json.loads(txt)
            for r in rows:
                o = js
                for key in r["loc"][:-1]:
                    o = o[key]
                o[r["loc"][-1]] = r["new"]
                if r["loc"][0] == "graphicOptions" and isinstance(js.get("customGraphicOptions"), dict) and r["loc"][-1] in js["customGraphicOptions"]:
                    js["customGraphicOptions"][r["loc"][-1]] = r["new"]      # meme valeur dans le preset perso
            crlf = "\r\n" in txt[:200]
            txt = json.dumps(js, indent="\t", ensure_ascii=False)
            if crlf:
                txt = txt.replace("\n", "\r\n")
        else:
            for r in rows:
                txt = _set(r["fmt"], txt, r["loc"], r["new"])
        with open(f, "w", encoding="utf-16" if enc == "utf-16" else "utf-8", newline="") as o:
            o.write(txt)
    return {"ok": True, "backup": os.path.basename(dst), "changed": sum(1 for r in plan["rows"] if r["change"])}


def game_restore(name, bk):
    if game_running(name):
        return {"ok": False, "error": "Ferme le jeu d'abord."}
    src = os.path.join(_gbk_dir(name), os.path.basename(bk or ""))
    try:
        index = json.load(open(os.path.join(src, "chemins.json"), encoding="utf-8"))
        for fn, path in index.items():
            shutil.copy2(os.path.join(src, fn), path)
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": "Sauvegarde introuvable (%s)" % e}


# ======================================================================
# FPS DU JEU (PresentMon) (ex fpsmon.py)
# ======================================================================
# RSIM - FPS du jeu en cours, mesures par PresentMon (Intel, licence MIT) : tools/PresentMon.exe
# PresentMon lit les images affichees par le jeu (ETW) : il faut que RSIM tourne en administrateur.
import collections
import subprocess
import sys
import threading


# exe des jeux (minuscules) - le premier trouve en cours d'execution est mesure
GAME_EXES = ("le mans ultimate.exe", "lemansultimate.exe", "acr-win64-shipping.exe", "acr.exe", "ac2-win64-shipping.exe",
             "acs.exe", "ams2avx.exe", "ams2.exe", "rrre64.exe", "rrre.exe", "assettocorsaevo.exe")


class FpsMon:
    def __init__(self, base):
        self.exe = os.path.join(base, "tools", "PresentMon.exe")
        self.proc, self.target, self.status = None, None, "off"
        self.frames = collections.deque()          # (instant, ms entre 2 images)
        self.lock = threading.Lock()
        if sys.platform == "win32":
            threading.Thread(target=self._loop, daemon=True).start()

    def available(self):
        return os.path.isfile(self.exe)

    def _pick(self):
        procs = telemetry.running_processes()
        for e in GAME_EXES:
            if e in procs:
                return e
        return next((p for p in procs if p.startswith("acr") and p.endswith(".exe")), None)

    def _loop(self):
        if not self.available():
            self.status = "PresentMon absent"
        while True:
            try:
                tgt = self._pick() if self.available() else None
                dead = tgt and (not self.proc or self.proc.poll() is not None)
                if dead and tgt == self.target and time.time() - getattr(self, "fail_at", 0) < 30:
                    time.sleep(3)                         # PresentMon vient de s'arreter : on reessaie dans 30 s
                    continue
                if tgt != self.target or dead:
                    self._stop()
                    self.target = tgt
                    if tgt:
                        self._start(tgt)
            except Exception as e:
                self.status = "erreur : %s" % e
            time.sleep(3)

    def _start(self, tgt):
        args = [self.exe, "--process_name", tgt, "--output_stdout", "--v1_metrics", "--no_track_display", "--no_track_gpu",
                "--no_track_input", "--stop_existing_session", "--session_name", "RSIM_FPS", "--terminate_on_proc_exit"]
        self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.status = "démarrage (%s)" % tgt
        print("  > FPS : mesure de", tgt)
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def _read(self, proc):
        col, noise = None, 0
        for line in proc.stdout:
            parts = line.strip().split(",")
            if col is None:
                low_parts = [p.strip().lower() for p in parts]
                for name in ("msbetweenpresents", "frametime"):      # PresentMon 1.x / 2.x
                    if name in low_parts:
                        col = low_parts.index(name)
                        self.status = "ok"
                        break
                if col is not None:
                    continue
                if line.strip() and noise < 6:
                    noise += 1
                    print("  > PresentMon :", line.strip()[:200])
                    low = line.lower()
                    if "elevat" in low or "administra" in low or "access" in low or "privilege" in low:
                        self.status = "admin"
                    else:
                        self.status = line.strip()[:80]
                continue
            try:
                ms = float(parts[col])
            except (ValueError, IndexError):
                continue
            if 0.2 < ms < 1000:
                now = time.time()
                with self.lock:
                    self.frames.append((now, ms))
                    while self.frames and now - self.frames[0][0] > 10:
                        self.frames.popleft()

        try:
            code = proc.wait(timeout=3)
        except Exception:
            code = None
        print("  > PresentMon arrete (code %s)" % code)
        self.fail_at = time.time()

    def _stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:
                pass
        self.proc = None
        with self.lock:
            self.frames.clear()

    def read(self):
        """(fps sur 1 s, 1 % low sur 10 s) ou (None, None)."""
        now = time.time()
        with self.lock:
            fr = list(self.frames)
        if not fr or now - fr[-1][0] > 2:
            return None, None
        last = [ms for t, ms in fr if now - t <= 1]
        if not last:
            return None, None
        fps = 1000.0 / (sum(last) / len(last))
        all_ms = sorted(ms for _, ms in fr)
        p99 = all_ms[min(len(all_ms) - 1, int(len(all_ms) * 0.99))]
        return round(fps), round(1000.0 / p99)
