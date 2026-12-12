"""RSIM - lecture / ecriture des preréglages de base MOZA Pit House (fichiers .mzpreset).
Pit House range ses preréglages de base dans Documents/MOZA Pit House/Presets/Motor/ :
un .mzpreset = une archive zip avec preset.json ({id, name, devices, deviceParams}) + metadata.json.
(Anciennes versions : .json nu, parfois dans Documents/MOZA Pit House/PresetLibrary/.)
On ne modifie jamais un preréglage existant : l'export cree un nouveau fichier a partir d'un modele
de l'utilisateur et ne touche qu'aux cles deja presentes dans ce modele (aucune cle inventee).
"""
import io
import json
import os
import re
import uuid
import zipfile


def _docs():
    out = []
    try:
        import winreg                                  # dossier Documents reel (redirection OneDrive)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            out.append(os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0]))
    except Exception:
        pass
    home = os.path.expanduser("~")
    out += [os.path.join(home, "Documents"), os.path.join(home, "OneDrive", "Documents"), os.path.join(home, "OneDrive", "Documenti")]
    return [d for i, d in enumerate(out) if d and d not in out[:i]]


def dirs():
    """Dossiers de preréglages de base trouves (le premier = celui de Pit House 1.4)."""
    res = []
    for d in _docs():
        for sub in (("Presets", "Motor"), ("PresetLibrary",)):
            p = os.path.join(d, "MOZA Pit House", *sub)
            if os.path.isdir(p):
                res.append(p)
    return res


def _read(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            return json.loads(z.read("preset.json").decode("utf-8-sig"))
    return json.loads(raw.decode("utf-8-sig"))


def listing():
    out, seen = [], set()
    for d in dirs():
        for root, _ds, fs in os.walk(d):
            for fn in fs:
                if not fn.lower().endswith((".mzpreset", ".json")) or fn.lower() in ("favorites.json",):
                    continue
                p = os.path.join(root, fn)
                try:
                    j = _read(p)
                except Exception:
                    continue
                if not isinstance(j, dict) or not isinstance(j.get("deviceParams"), dict) or p in seen:
                    continue
                seen.add(p)
                out.append({"file": os.path.relpath(p, d), "dir": d, "name": j.get("name") or fn, "id": j.get("id"),
                            "devices": j.get("devices") or [], "params": j["deviceParams"], "mtime": int(os.path.getmtime(p))})
    out.sort(key=lambda x: -x["mtime"])
    return {"dirs": dirs(), "presets": out}


def _find(file):
    for d in dirs():
        p = os.path.normpath(os.path.join(d, file))
        if p.startswith(os.path.normpath(d) + os.sep) and os.path.isfile(p):
            return d, p
    return None, None


# Modele = preréglage de base exporte par Pit House 1.4.2.7 (R12). RSIM n'ecrit que les cles connues ci-dessous.
TEMPLATE = json.loads('{"carModels": [], "deviceParams": {"absVibrationAmp": 50, "absVibrationFreq": 15, "absVibrationSwitch": false, "constForceExtraMode": 40, "engineVibrationAmp": 50, "engineVibrationFreq": 100, "engineVibrationSwitch": false, "equalizerAmp100": 50, "equalizerGain1": 100, "equalizerGain2": 110, "equalizerGain3": 110, "equalizerGain4": 100, "equalizerGain5": 80, "equalizerGain6": 50, "forceFeedbackMaping": "\\u0000\\u0000\\u0014\\u0014((<<PP\\u0000d", "gameForceFeedbackFilter": 46, "gameForceFeedbackReversal": false, "gameForceFeedbackStrength": 100, "gearShiftVibrationAmp": 0, "gearShiftVibrationFreq": 50, "gearShiftVibrationSwitch": false, "initialSpeedDependentDamping": 0, "maximumGameSteeringAngle": 450, "maximumSteeringAngle": 450, "maximumSteeringSpeed": 100, "maximumTorque": 85, "mechanicalDamper": 10, "mechanicalFriction": 5, "mechanicalSpringStrength": 0, "naturalInertiaV2": 100, "roadEqLevel": 1, "roadEqualizerVersion": 3, "roadGainV3_1": 110, "roadGainV3_2": 100, "roadGainV3_3": 110, "roadGainV3_4": 110, "roadGainV3_5": 90, "roadGainV3_6": 100, "roadGainV3_7": 80, "roadGainV3_8": 80, "roadGainV3_9": 70, "safeDrivingEnabled": true, "safeDrivingMode": 2, "setGameDampingValue": 100, "setGameFrictionValue": 100, "setGameInertiaValue": 100, "setGameSpringValue": 100, "softLimitGameForceStrength": 20, "softLimitStrength": 100, "speedDependentDamping": 0, "version": 2}, "deviceType": "Motor", "devices": ["R12"], "gameId": -1, "games": {"56": {"cars": []}}, "isOfficial": false, "notes": {"0": {"0": {"imageNotePath": [], "textNote": ""}}}, "tags": ["R12", "Assetto Corsa Rally"], "version": 5}')
GAME_IDS = {"AC Rally": "56"}          # ids de jeu Pit House connus (le reste : sans jeu associe)


def desktop():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            d = os.path.expandvars(winreg.QueryValueEx(k, "Desktop")[0])
            if os.path.isdir(d):
                return d
    except Exception:
        pass
    for d in (os.path.join(os.path.expanduser("~"), "Desktop"), os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop"), os.path.expanduser("~")):
        if os.path.isdir(d):
            return d


def out_dir():
    d = os.path.join(desktop(), "ffb-RSIM")
    os.makedirs(d, exist_ok=True)
    return d


def export(name, params, game=None):
    """Fichier .mzpreset (comme l'export de Pit House) dans Bureau/ffb-RSIM -> a importer dans Pit House."""
    import copy
    import datetime
    name = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|]+', " ", str(name or ""))).strip()[:60] or "RSIM"
    j = copy.deepcopy(TEMPLATE)
    dp = j["deviceParams"]
    for k, v in (params or {}).items():
        if k in dp and not isinstance(dp[k], (dict, list, str)) and v is not None:
            dp[k] = bool(v) if isinstance(dp[k], bool) else int(round(float(v)))
    now = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    gid = GAME_IDS.get(game or "")
    j.update(id=str(uuid.uuid4()), name=name, lastModified=now, games={gid: {"cars": []}} if gid else {},
             tags=["R12"] + ([game] if game else []))
    meta = {"app_version": "1.4.2.7", "exported_at": now, "exported_by": "MOZA Pit House", "format_version": "1.0", "preset_version": 5}
    folder = out_dir()
    dst = os.path.join(folder, name + ".mzpreset")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("preset.json", json.dumps(j, ensure_ascii=False, indent=4, sort_keys=True))
        z.writestr("metadata.json", json.dumps(meta, indent=4) + "\n")
    with open(dst, "wb") as f:
        f.write(buf.getvalue())
    return {"ok": True, "file": os.path.basename(dst), "folder": folder, "path": dst}
