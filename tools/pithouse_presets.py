"""Fabrique les presets Pit House (.mzpreset) des profils volant RSIM, a importer a la main dans Pit House
(Base > Preset > Importer). Usage : python tools/pithouse_presets.py <modele.mzpreset> <dossier_sortie> [rigs_profiles.json]
Le modele = un preset Motor exporte par Pit House sur CETTE base (garde les champs propres a la base)."""
import copy
import datetime
import json
import os
import sys
import uuid
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import rigs  # noqa: E402

GAME_TAG = {"Assetto Corsa": "Assetto Corsa", "AC Rally": "Assetto Corsa Rally", "ACC": "Assetto Corsa Competizione",
            "AC EVO": "Assetto Corsa Evo", "RaceRoom": "RaceRoom Racing Experience", "AMS2": "Automobilista 2",
            "Le Mans Ultimate": "Le Mans Ultimate", "DiRT Rally 2.0": "DiRT Rally 2.0", "EA WRC": "EA SPORTS™ WRC"}


def profile(game, cat, over):
    b = copy.deepcopy(rigs.BASE.get(cat) or rigs.BASE["gt3"])
    b["gameAngle"] = rigs.GAME_ANGLE.get((game, cat), b["angle"])
    if (game, cat) in rigs.GAME_ANGLE:
        b["angle"] = max(b["angle"], b["gameAngle"])
    b.update((over or {}).get("%s|%s" % (game, cat)) or {})
    return b


def params(tpl, p):
    d = dict(tpl)
    d["maximumSteeringAngle"] = int(p["angle"] // 2)            # Pit House stocke le demi-angle (450 = 900°)
    d["maximumGameSteeringAngle"] = int(min(p["angle"], p["gameAngle"]) // 2)
    d["gameForceFeedbackStrength"] = int(p["ffb"])
    d["maximumTorque"] = int(p["torque"])
    d["maximumSteeringSpeed"] = int(p["speed"])
    d["mechanicalDamper"] = int(p["damper"])
    d["mechanicalFriction"] = int(p["friction"])
    d["mechanicalSpringStrength"] = int(p["spring"])
    d["naturalInertiaV2"] = int(p["inertia"])
    d["speedDependentDamping"] = int(p["sdamp"])
    d["initialSpeedDependentDamping"] = int(p["sdampStart"])
    eq = p.get("eq") or [100] * 6
    for i in range(5):
        d["equalizerGain%d" % (i + 1)] = int(eq[i])
    d["equalizerGain6"] = d["equalizerAmp100"] = int(eq[5])
    return d


def main(tpl_path, out_dir, over_path=None):
    with zipfile.ZipFile(tpl_path) as z:
        tpl = json.loads(z.read("preset.json"))
    over = {}
    if over_path and os.path.isfile(over_path):
        over = json.load(open(over_path, encoding="utf-8")).get("over") or {}
    os.makedirs(out_dir, exist_ok=True)
    now = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    meta = {"app_version": "1.4.2.7", "exported_at": now, "exported_by": "MOZA Pit House", "format_version": "1.0", "preset_version": 5}
    n = 0
    for game, cats in rigs.GAMES.items():
        for cat in cats:
            p = profile(game, cat, over)
            j = copy.deepcopy(tpl)
            pid = str(uuid.uuid4())
            j.update(id=pid, isOfficial=False, lastModified=now, name="RSIM · %s · %s" % (game, rigs.CATS[cat]),
                     tags=list(j.get("devices") or ["R12"]) + [GAME_TAG.get(game, game)], gameId=-1, games={}, carModels=[])
            j["deviceParams"] = params(tpl["deviceParams"], p)
            fn = "RSIM - %s - %s.mzpreset" % (game, rigs.CATS[cat].replace("/", "-"))
            with zipfile.ZipFile(os.path.join(out_dir, fn), "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("preset.json", json.dumps(j, indent=4, ensure_ascii=False))
                z.writestr("metadata.json", json.dumps(meta, indent=4))
            n += 1
    print(n, "presets dans", out_dir)


if __name__ == "__main__":
    main(*sys.argv[1:4])
