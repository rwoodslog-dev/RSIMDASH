"""RSIM-TOOLS - serveur local (127.0.0.1:8891, ce PC uniquement).
Onglets : FFB (MOZA R12 V2 : preréglages Pit House a importer, profils volant, overlay en jeu ; aucun reglage direct de la base), Graphismes (reglages auto des jeux),
Assetto Corsa (graphismes, CSP, NeckFX, style de conduite), Montage (capture 1080p60+ native + telemetrie, export avec dashs).
Logique et donnees reprises de RSIM Dash d125 (extraction FFB / graphismes) et de la capture video de RSIM Dash.
Regle : on n'ecrit dans les fichiers d'un jeu que jeu ferme, avec une sauvegarde avant (voir optimize.py / acsuite.py / rigs.py)."""
import glob
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import acsuite
import capture
import devices
import exporter
import inputs
import optimize
import pithouse
import rigs
import studio
import telelink
import telemetry

BASE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
WEB = os.path.join(BASE, "web")
PORT = 8891                                  # 8888 = SimHub, 8890 = RSIM Dash
APP = {}                                     # fonctions de la fenetre (rsim_tools.py) : overlay FFB, ouvrir un dossier...

FFBP_FILE = os.path.join(BASE, "ffb_presets.json")    # presets FFB nommes (page Reglage FFB)
FFBS_FILE = os.path.join(BASE, "ffb_state.json")      # reglage FFB en cours + overlay FFB en jeu
FFBS_DEFAULT = {"S": None, "sel": 0, "on": False, "locked": True, "auto": True, "pos": "topright", "scale": 1.0, "x": None, "y": None}
FFB_GAME = {"Automobilista 2": "AMS2", "ACC / AC Rally": ""}
FFB_FEELS = ["weight", "road", "kerb", "front", "rear", "calm", "center"]      # meme ordre que FEELS dans web/ffb.html

MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css", ".json": "application/json", ".png": "image/png", ".svg": "image/svg+xml",
        ".woff2": "font/woff2", ".mp4": "video/mp4", ".webm": "video/webm", ".jpg": "image/jpeg", ".webp": "image/webp",
        ".ttf": "font/ttf", ".otf": "font/otf", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac",
        ".ogg": "audio/ogg", ".flac": "audio/flac", ".opus": "audio/ogg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".ico": "image/x-icon"}

SIM_WORDS = ("assetto", "mans", "automobilista", "raceroom", "rally", "rfactor", "iracing", "beamng", "f1", "dirt", "wrc", "forza",
             "gran", "project cars", "kart", "race", "racing", "drift")
_LAUNCH_CACHE = {"t": 0, "list": []}
_AC_DIR = {"d": None}
_AC_CARS = {"t": 0, "n": -1, "cars": []}


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ====================================================================== jeux Steam, Content Manager, voitures AC
def steam_games():
    """Lit les bibliotheques Steam du PC (appmanifest_*.acf) -> [(appid, nom, dossier)]."""
    if sys.platform != "win32":
        return []
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam")
        steam = winreg.QueryValueEx(k, "SteamPath")[0]
    except Exception:
        steam = r"C:\Program Files (x86)\Steam"
    libs = [steam]
    try:
        with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="ignore") as f:
            libs += [x.replace("\\\\", "\\") for x in re.findall(r'"path"\s+"([^"]+)"', f.read())]
    except OSError:
        pass
    out, seen = [], set()
    for lib in libs:
        for acf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            try:
                with open(acf, encoding="utf-8", errors="ignore") as f:
                    t = f.read()
                aid = re.search(r'"appid"\s+"(\d+)"', t).group(1)
                name = re.search(r'"name"\s+"([^"]+)"', t).group(1)
                idir = re.search(r'"installdir"\s+"([^"]+)"', t)
            except Exception:
                continue
            if aid in seen or aid == "228980" or re.search(r"redistributable|proton|runtime|steamworks", name, re.I):
                continue
            seen.add(aid)
            out.append((aid, name, os.path.join(lib, "steamapps", "common", idir.group(1)) if idir else ""))
    return out


def find_content_manager(ac_dir):
    home = os.path.expanduser("~")
    dirs = [ac_dir, os.path.join(home, "Desktop"), os.path.join(home, "Downloads"), os.path.join(home, "Documents"),
            os.path.join(home, "Documents", "Assetto Corsa"), os.path.join(os.environ.get("LOCALAPPDATA", ""), "AcTools Content Manager")]
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        for pat in ("Content Manager*.exe", "*/Content Manager*.exe"):
            hit = glob.glob(os.path.join(d, pat))
            if hit:
                return hit[0]
    return None


def launchers():
    if time.time() - _LAUNCH_CACHE["t"] < 120:
        return _LAUNCH_CACHE["list"]
    out = []
    games = steam_games()
    games.sort(key=lambda g: (not any(w in g[1].lower() for w in SIM_WORDS), g[1].lower()))
    ac = next((g for g in games if g[0] == "244210"), None)
    cm = find_content_manager(ac[2] if ac else "")
    if cm:
        out.append({"id": "cm", "name": "Content Manager (AC)", "path": cm, "sim": True})
    for aid, name, _ in games:
        out.append({"id": "steam" + aid, "name": name, "path": "steam://rungameid/" + aid, "sim": any(w in name.lower() for w in SIM_WORDS)})
    extra = load_json(os.path.join(BASE, "launchers.json"), [])
    if isinstance(extra, list):
        out = [x for x in extra if isinstance(x, dict) and x.get("id") and x.get("path")] + out
    _LAUNCH_CACHE.update(t=time.time(), list=out)
    return out


def launch(lid):
    """Lance uniquement une entree de la liste ci-dessus."""
    it = next((x for x in launchers() if x["id"] == lid), None)
    if not it:
        return False
    print("  > Lancement :", it["name"])
    if sys.platform == "win32":
        os.startfile(it["path"])
    return True


def _ac_dir():
    if _AC_DIR["d"] is None:
        try:
            _AC_DIR["d"] = next((g[2] for g in steam_games() if g[0] == "244210"), "") or ""
        except Exception:
            _AC_DIR["d"] = ""
    return _AC_DIR["d"]


def _lenient_json(path):
    """ui_car.json d'AC : souvent du JSON abime (retours a la ligne dans les textes, virgules en trop)."""
    try:
        raw = open(path, "rb").read().decode("utf-8-sig", "replace")
    except Exception:
        return {}
    try:
        return json.loads(raw, strict=False)
    except Exception:
        pass
    out = {}
    for k in ("name", "brand", "class", "author", "year"):
        m = re.search(r'"%s"\s*:\s*"?([^",\n]*)' % k, raw)
        if m:
            out[k] = m.group(1).strip()
    m = re.search(r'"tags"\s*:\s*\[([^\]]*)\]', raw)
    if m:
        out["tags"] = re.findall(r'"([^"]+)"', m.group(1))
    return out


def ac_cars():
    """Toutes les voitures installees dans Assetto Corsa (Kunos + mods)."""
    d = _ac_dir()
    root = os.path.join(d, "content", "cars") if d else ""
    if not root or not os.path.isdir(root):
        return {"cars": [], "found": False}
    try:
        ids = [x for x in os.listdir(root) if os.path.isdir(os.path.join(root, x))]
    except Exception:
        ids = []
    if len(ids) == _AC_CARS["n"] and time.time() - _AC_CARS["t"] < 600:
        return {"cars": _AC_CARS["cars"], "found": True}
    cars = []
    for cid in ids:
        j = _lenient_json(os.path.join(root, cid, "ui", "ui_car.json"))
        if not j and not os.path.isdir(os.path.join(root, cid, "skins")):
            continue
        tags = [str(t).lstrip("#").lower() for t in (j.get("tags") or []) if isinstance(t, str)]
        author = str(j.get("author") or "")
        kunos = cid.startswith("ks_") or "kunos" in author.lower()
        cls = str(j.get("class") or "")
        for t in ("gt3", "gt2", "gt4", "gte", "lmp1", "lmp2", "f1", "formula", "drift", "rally", "kart", "vintage", "touring", "dtm", "tcr"):
            if t in tags:
                cls = t.upper() if len(t) <= 4 else t.capitalize()
                break
        cars.append({"id": cid, "n": str(j.get("name") or cid), "b": str(j.get("brand") or ""), "c": cls or ("Route" if "street" in tags or "road" in tags else ""),
                     "y": j.get("year") or "", "k": kunos})
    cars.sort(key=lambda c: (c["b"].lower(), c["n"].lower()))
    _AC_CARS.update(t=time.time(), n=len(ids), cars=cars)
    return {"cars": cars, "found": True}


# ====================================================================== etat
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.link = telelink.Link()                       # telemetrie de RSIM Dash (videos + jeu en cours)
        self.ffbs = dict(FFBS_DEFAULT, **(load_json(FFBS_FILE, {}) or {}))
        self.ffbs["v"] = 0
        self.sims = None
        self.ac = acsuite.ACSuite(BASE, steam_games, self.frame, self.say, find_content_manager)
        self.rigs = rigs.Rigs(BASE, None, self.ac, lambda g: g == "ACC" and "acc.exe" in telemetry.running_processes())
        self.cap = capture.Capture(BASE, self.link, self.link.frame, self.on_cap)
        self.exp = exporter.Exporter(self.cap)
        self.studio = studio.Studio(BASE, self.cap)        # projets de montage (timeline) + musiques
        self.hk = inputs.Hotkeys(self.hotkey)
        self.set_hotkeys()

    def frame(self):
        f = self.link.frame()
        return f if f.get("connected") else {"connected": False}

    def say(self, text):
        print("  > RSIM-TOOLS :", text)

    def get_sims(self):
        if self.sims is None:
            self.sims = devices.installed_sims(steam_games())
        return self.sims

    # ---- capture : raccourcis clavier
    def set_hotkeys(self):
        c = self.cap.cfg
        self.hk.set({"rec_toggle": c.get("hotRec"), "clip": c.get("hotClip"), "snap": c.get("hotSnap"), "buffer_toggle": c.get("hotBuf")})

    def hotkey(self, act):
        if act in ("rec_toggle", "clip", "snap", "buffer_toggle"):
            threading.Thread(target=getattr(self.cap, act), daemon=True).start()

    def on_cap(self, kind, info):
        print("  > Capture :", kind, info)

    # ---- FFB partage page / overlay en jeu
    def ffb_out(self):
        f = self.link.frame()
        g = f.get("game") or "" if f.get("connected") else ""
        return dict(self.ffbs, live=FFB_GAME.get(g, g), app=bool(APP.get("ffbov")))

    def ffb_set(self, data, quiet=False):
        f = self.ffbs
        if isinstance(data.get("S"), dict):
            f["S"] = data["S"]
        for k, typ in (("sel", int), ("on", bool), ("locked", bool), ("auto", bool), ("pos", str), ("scale", float), ("x", int), ("y", int)):
            if k in data and data[k] is not None:
                try:
                    f[k] = typ(data[k])
                except (TypeError, ValueError):
                    pass
        f["sel"] %= len(FFB_FEELS)
        if f.get("pos") == "custom" and ((f.get("x") or 0) < -10000 or (f.get("y") or 0) < -10000):   # position perdue (fenetre minimisee)
            f.update(pos="topright", x=None, y=None)
        f["scale"] = max(0.6, min(2.0, f["scale"]))
        f["v"] = f.get("v", 0) + 1
        save_json(FFBS_FILE, {k: v for k, v in f.items() if k != "v"})
        if not quiet and APP.get("ffbov") and any(k in data for k in ("on", "locked", "pos", "scale", "x", "y")):
            try:
                APP["ffbov"](dict(f))
            except Exception as e:
                print("  ! Overlay FFB :", e)
        return self.ffb_out()

    def ffb_action(self, act):
        f = self.ffbs
        if act == "ffb_ov":
            return self.ffb_set({"on": not f.get("on")})
        if act == "ffb_lock":
            return self.ffb_set({"locked": not f.get("locked")})
        if act in ("ffb_next", "ffb_prev"):
            return self.ffb_set({"sel": f.get("sel", 0) + (1 if act == "ffb_next" else -1)})
        if act in ("ffb_plus", "ffb_minus"):
            S = dict(f.get("S") or {"game": "ACC", "car": "gt3", "force": "med", "f": {}, "p": {}})
            fe = dict(S.get("f") or {})
            k = FFB_FEELS[f.get("sel", 0) % len(FFB_FEELS)]
            fe[k] = max(-2, min(2, int(fe.get(k) or 0) + (1 if act == "ffb_plus" else -1)))
            S["f"] = fe
            return self.ffb_set({"S": S})
        return self.ffb_out()

    # ---- button box LMU (dash de RSIM Dash) pour la synchro des touches
    def lmu_box(self):
        try:
            return self.link.get("/api/dashboard?id=bbg_lmu")
        except Exception:
            return {}

    def shutdown(self):
        try:
            self.cap.shutdown()
        except Exception:
            pass


# ====================================================================== HTTP
def make_handler(st):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="application/json"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def static(self, rel):
            path = os.path.normpath(os.path.join(WEB, rel))
            if not path.startswith(WEB) or not os.path.isfile(path):
                return self.send(404, {"error": "introuvable"})
            with open(path, "rb") as f:
                self.send(200, f.read(), MIME.get(os.path.splitext(path)[1].lower(), "application/octet-stream"))

        def proxy(self, rest):
            """/r/... -> RSIM Dash (meme origine pour la page : les dashs se dessinent et s'exportent sans blocage du navigateur)."""
            if rest in ("render.html", ""):
                return self.static("render.html")
            url = st.link.url + "/" + rest + (("?" + urlparse(self.path).query) if urlparse(self.path).query else "")
            try:
                with urllib.request.urlopen(url, timeout=5) as r:
                    return self.send(r.status, r.read(), r.headers.get("Content-Type") or "application/octet-stream")
            except urllib.error.HTTPError as e:
                return self.send(e.code, e.read() or b"{}", e.headers.get("Content-Type") or "application/json")
            except Exception:
                return self.send(502, {"error": "RSIM Dash injoignable (lance RSIM Dash)"})

        def media(self, name, download=False, photo=False, music=False, apercu=False):
            path = (st.studio.music_path if music else st.cap.photo_path if photo else st.cap.safe)(unquote(name))
            if apercu and path:                       # apercu leger d'une video que le navigateur ne lit pas (HEVC...)
                path = st.cap.proxy_path(path)
            if not path or not os.path.isfile(path):
                return self.send(404, {"error": "introuvable"})
            size = os.path.getsize(path)
            start, end, code = 0, size - 1, 200
            m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                code = 206
            self.send_response(code)
            self.send_header("Content-Type", MIME.get(os.path.splitext(path)[1].lower(), "application/octet-stream"))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if code == 206:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            if download:
                self.send_header("Content-Disposition", 'attachment; filename="%s"' % os.path.basename(path))
            self.end_headers()
            try:
                with open(path, "rb") as f:
                    f.seek(start)
                    left = end - start + 1
                    while left > 0:
                        chunk = f.read(min(262144, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass

        # ------------------------------------------------------------------ GET
        def do_GET(self):
            u = urlparse(self.path)
            p, q = u.path, parse_qs(u.query)
            g = lambda k, d="": (q.get(k) or [d])[0]
            try:
                if p in ("/", "/index.html"):
                    return self.static("index.html")
                if p.startswith("/r/"):
                    return self.proxy(p[3:])
                if p.startswith("/media/"):
                    return self.media(p[7:], "dl" in q, apercu="apercu" in q)
                if p.startswith("/photo/"):
                    return self.media(p[7:], "dl" in q, photo=True)
                if p.startswith("/music/"):
                    return self.media(p[7:], "dl" in q, music=True)
                if p == "/api/ping":
                    return self.send(200, {"app": "rsim-tools", "version": 1})
                if p == "/api/link":
                    return self.send(200, st.link.status())
                # ---- graphismes
                if p == "/api/pcscan":
                    return self.send(200, {"pc": devices.pc_scan("force" in q), "sims": st.get_sims()})
                if p == "/api/optimize":
                    gname, mode = g("game", "Le Mans Ultimate"), g("mode", "bal")
                    pc = devices.pc_scan()
                    info = {"tier": pc.get("tier", 2), "gpu": pc.get("gpu"), "pc": pc, "mode": mode, "level": optimize.mode_level(pc.get("tier", 2), mode),
                            "modes": optimize.MODES, "games": ["Le Mans Ultimate"] + list(optimize.GAMES)}
                    if gname != "Le Mans Ultimate":
                        if gname not in optimize.GAMES:
                            return self.send(200, dict(info, error="Réglages auto pas encore disponibles pour ce jeu"))
                        return self.send(200, dict(info, running=optimize.game_running(gname),
                                                   gfx=optimize.game_plan(gname, pc.get("tier", 2), mode, pc.get("hz")), keys=None))
                    d = optimize.lmu_dir(st.get_sims())
                    if not d:
                        return self.send(200, dict(info, error="Le Mans Ultimate introuvable dans Steam"))
                    return self.send(200, dict(info, running=optimize.lmu_running(),
                                               gfx=optimize.lmu_plan(d, pc.get("tier", 2), mode, pc.get("hz")), keys=optimize.lmu_keys_plan(d, st.lmu_box())))
                # ---- FFB / volant
                if p == "/api/ffbstate":
                    return self.send(200, st.ffb_out())
                if p == "/api/ffbpresets":
                    l = load_json(FFBP_FILE, [])
                    return self.send(200, l if isinstance(l, list) else [])
                if p == "/api/pithouse/presets":
                    try:
                        return self.send(200, pithouse.listing())
                    except Exception as e:
                        return self.send(200, {"dirs": [], "presets": [], "error": str(e)})
                if p == "/api/rigs":
                    return self.send(200, st.rigs.out())
                # ---- Assetto Corsa
                if p == "/api/ac/cars":
                    return self.send(200, ac_cars())
                if p == "/api/ac/keys":
                    return self.send(200, {"voice": st.ac.keys_plan(), "all": st.ac.all_keys(), "running": st.ac.running()})
                if p == "/api/ac":
                    pc = devices.pc_scan()
                    r = st.ac.overview(pc.get("hz"))
                    r["pc"] = {"gpu": pc.get("gpu"), "hz": pc.get("hz"), "tier": pc.get("tier")}
                    style = g("style", st.ac.cfg.get("style", "gt3"))
                    r["gfx"] = st.ac.gfx_plan(g("gfx", st.ac.cfg.get("gfx", "bal")), pc.get("hz"))
                    r["ffb"] = st.ac.ffb_plan(style, (st.ac.cfg.get("over") or {}).get(style))
                    if "dl" in q:
                        r["downloads"] = st.ac.downloads()
                    return self.send(200, r)
                # ---- montage : capture, videos, photos, export
                if p == "/api/capture":
                    return self.send(200, dict(st.cap.status(), link=st.link.status(), hkFailed=st.hk.failed))
                if p == "/api/capture/audio":
                    return self.send(200, st.cap.audio_devices())
                if p == "/api/capture/mics":                 # micros de Windows (son en plus du jeu)
                    return self.send(200, capture.list_mics())
                if p == "/api/capture/diag":
                    return self.send(200, st.cap.diag())
                if p == "/api/capture/probe":
                    return self.send(200, st.cap.probe(force=True))
                if p == "/api/videos":
                    return self.send(200, st.cap.list())
                if p == "/api/teles":                     # telemetrie + son enregistres par RSIM Dash (sans ecran)
                    return self.send(200, st.cap.tele_list())
                if p == "/api/video":
                    path = st.cap.safe(g("f"))
                    j = os.path.splitext(path)[0] + ".json" if path else ""
                    return self.send(200, load_json(j, {})) if j and os.path.isfile(j) else self.send(404, {"error": "?"})
                if p == "/api/photos":
                    return self.send(200, st.cap.photo_list())
                if p == "/api/export":
                    return self.send(200, st.exp.status())
                if p == "/api/layouts":
                    return self.send(200, load_json(os.path.join(BASE, "montage_layouts.json"), []) or [])
                # ---- studio (montage sur timeline)
                if p == "/api/projects":
                    return self.send(200, st.studio.projects())
                if p == "/api/ensembles":                 # ensembles de dashs enregistres (placements reutilisables)
                    return self.send(200, load_json(os.path.join(BASE, "studio_ensembles.json"), []) or [])
                if p == "/api/project":
                    pr = st.studio.project(g("id"))
                    return self.send(200 if pr else 404, pr or {"error": "introuvable"})
                if p == "/api/music":
                    return self.send(200, st.studio.music())
                if p == "/api/transitions":
                    return self.send(200, studio.TRANSITIONS)
                return self.static(p.lstrip("/"))
            except Exception as e:
                print("  ! GET %s : %s" % (p, e))
                return self.send(500, {"error": str(e)})

        # ------------------------------------------------------------------ POST
        def do_POST(self):
            u = urlparse(self.path)
            p, q = u.path, parse_qs(u.query)
            n = int(self.headers.get("Content-Length") or 0)
            if p == "/api/export/frame":                  # image PNG brute (pas de JSON)
                return self.send(200, st.exp.frame((q.get("id") or [""])[0], self.rfile.read(n)))
            if p == "/api/video/upload":                  # video de l'exterieur, fichier brut lu par morceaux, nom dans ?name=
                try:
                    return self.send(200, st.cap.video_import(unquote((q.get("name") or [""])[0]), self.rfile, n))
                except Exception as e:
                    print("  ! import video : %s" % e)
                    return self.send(500, {"ok": False, "error": str(e)})
            if p == "/api/music/upload":                  # fichier son brut, nom dans ?name=
                return self.send(200, st.studio.music_save(unquote((q.get("name") or [""])[0]), self.rfile.read(n)))
            try:
                data = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                data = {}
            try:
                # ---- graphismes
                if p == "/api/optimize":
                    return self.send(200, self.optimize_post(data))
                # ---- FFB / volant
                if p == "/api/ffbstate":
                    return self.send(200, st.ffb_set(data))
                if p in ("/api/ffbpresets", "/api/ffbpresets/delete"):
                    l = load_json(FFBP_FILE, [])
                    l = [x for x in (l if isinstance(l, list) else []) if isinstance(x, dict) and x.get("id") != data.get("id")]
                    if p == "/api/ffbpresets":
                        if not str(data.get("name", "")).strip() or not data.get("game"):
                            return self.send(400, {"error": "Nom et jeu requis"})
                        l.append({k_: data.get(k_) for k_ in ("id", "name", "game", "car", "force", "method", "f", "p", "eqMan", "curveMan", "at")})
                    save_json(FFBP_FILE, l)
                    return self.send(200, l)
                if p == "/api/pithouse/export":
                    try:
                        return self.send(200, pithouse.export(data.get("name"), data.get("params") or {}, data.get("game")))
                    except Exception as e:
                        return self.send(400, {"error": str(e)})
                if p == "/api/rigs":
                    d_ = data.get("do")
                    if d_ == "apply":
                        return self.send(200, st.rigs.apply(data.get("game"), data.get("cat")))
                    if d_ == "save":
                        return self.send(200, st.rigs.set_over(data.get("game"), data.get("cat"), data.get("vals") or {}))
                    if d_ == "reset":
                        return self.send(200, st.rigs.set_over(data.get("game"), data.get("cat"), None))
                    return self.send(400, {"error": "action inconnue"})
                if p == "/api/action":
                    act = str(data.get("action") or "")
                    if act.startswith("ffb_"):
                        return self.send(200, st.ffb_action(act))
                    if act in ("rec_toggle", "rec_start", "rec_stop", "clip", "buffer_toggle", "snap"):
                        threading.Thread(target=getattr(st.cap, act), daemon=True).start()
                        return self.send(200, {"ok": True})
                    return self.send(400, {"error": "action inconnue"})
                # ---- Assetto Corsa
                if p == "/api/ac":
                    return self.send(200, self.ac_post(data))
                # ---- montage
                if p == "/api/capture/install":
                    return self.send(200, {"ok": st.cap.install_ffmpeg()})
                if p == "/api/capture/config":
                    st.cap.save_cfg(data)
                    st.set_hotkeys()
                    return self.send(200, st.cap.status())
                if p == "/api/video/delete":
                    return self.send(200, {"ok": st.cap.delete(data.get("f"))})
                if p == "/api/video/offset":
                    return self.send(200, {"ok": st.cap.set_offset(data.get("f"), data.get("offset", 0))})
                if p == "/api/video/layout":
                    return self.send(200, {"ok": st.cap.set_layout(data.get("f"), data.get("layout"), {k: data[k] for k in ("layoutTT", "fmt") if k in data})})
                if p == "/api/photo/upload":
                    return self.send(200, {"ok": True, "file": st.cap.photo_save(data.get("name"), data.get("data"), data.get("meta"))})
                if p == "/api/photo/delete":
                    return self.send(200, {"ok": st.cap.photo_delete(data.get("f"))})
                if p == "/api/export/start":
                    return self.send(200, st.exp.start(data))
                if p == "/api/project":
                    return self.send(200, st.studio.save(data))
                if p == "/api/project/delete":
                    return self.send(200, st.studio.delete(data.get("id")))
                if p == "/api/ensembles":                 # {name, items, fmt} : ajoute/remplace ; {name, delete:true} : supprime
                    f = os.path.join(BASE, "studio_ensembles.json")
                    lst = [e for e in (load_json(f, []) or []) if e.get("name") != data.get("name")]
                    if not data.get("delete"):
                        lst.insert(0, {"name": str(data.get("name") or "Ensemble")[:60], "items": data.get("items") or [], "fmt": data.get("fmt") or {},
                                       "t": int(time.time())})
                    save_json(f, lst)
                    return self.send(200, lst)
                if p == "/api/music/delete":
                    return self.send(200, st.studio.music_delete(data.get("f")))
                if p == "/api/project/export":
                    return self.send(200, st.exp.start_project(st.studio, data))
                if p == "/api/export/end":
                    return self.send(200, st.exp.end(data.get("id"), bool(data.get("cancel"))))
                if p == "/api/layouts":                      # modeles de placement des dashs (reutilisables d'une video a l'autre)
                    f = os.path.join(BASE, "montage_layouts.json")
                    l = [x for x in (load_json(f, []) or []) if isinstance(x, dict) and x.get("name") != data.get("name")]
                    if not data.get("delete") and data.get("name"):
                        l.append({"name": str(data["name"])[:60], "layout": data.get("layout") or []})
                    save_json(f, l)
                    return self.send(200, l)
                if p == "/api/open":                         # ouvre le dossier des videos (ou des preréglages Pit House) dans l'explorateur
                    if sys.platform == "win32":
                        os.startfile(pithouse.out_dir() if data.get("pithouse") else st.cap.photos if data.get("photos") else st.cap.folder)
                    return self.send(200, {"ok": True})
                return self.send(404, {"error": "introuvable"})
            except Exception as e:
                print("  ! POST %s : %s" % (p, e))
                return self.send(500, {"ok": False, "error": str(e)})

        def optimize_post(self, b):
            gname = b.get("game") or "Le Mans Ultimate"
            if gname != "Le Mans Ultimate":
                try:
                    if gname not in optimize.GAMES:
                        r = {"ok": False, "error": "jeu non pris en charge"}
                    elif b.get("do") == "gfx":
                        pc = devices.pc_scan()
                        r = optimize.game_apply(gname, pc.get("tier", 2), b.get("mode") or "bal", pc.get("hz"))
                    elif b.get("do") == "restore":
                        r = optimize.game_restore(gname, b.get("backup"))
                    else:
                        r = {"ok": False, "error": "action inconnue"}
                except Exception as e:
                    r = {"ok": False, "error": str(e)}
                if r.get("ok"):
                    print("  > Réglages %s :" % gname, b.get("do"), r)
                return r
            d = optimize.lmu_dir(st.get_sims())
            if not d:
                return {"ok": False, "error": "Le Mans Ultimate introuvable"}
            try:
                if b.get("do") == "gfx":
                    pc = devices.pc_scan()
                    r = optimize.lmu_apply_gfx(d, pc.get("tier", 2), b.get("mode") or "bal", pc.get("hz"))
                elif b.get("do") == "keys":
                    box = json.loads(json.dumps(st.lmu_box() or {}))
                    if not box.get("id"):
                        return {"ok": False, "error": "Button box LMU introuvable : lance RSIM Dash pour synchroniser les touches"}
                    r, box = optimize.lmu_keys_apply(d, box)
                    if box and r.get("box"):
                        try:                               # copie perso de la box LMU dans RSIM Dash (le modele d'origine ne bouge pas)
                            st.link.post("/api/dashboard", box)
                        except Exception as e:
                            r["warn"] = "Touches du jeu réglées, mais la box de RSIM Dash n'a pas été mise à jour (%s)" % e
                elif b.get("do") == "restore":
                    r = optimize.lmu_restore(d, b.get("backup"))
                else:
                    r = {"ok": False, "error": "action inconnue"}
            except Exception as e:
                r = {"ok": False, "error": str(e)}
            if r.get("ok"):
                print("  > Réglages LMU :", b.get("do"), r)
            return r

        def ac_post(self, b):
            ac, do = st.ac, b.get("do")
            try:
                hz = devices.pc_scan().get("hz")
                if do == "gfx":
                    return ac.gfx_apply(b.get("mode", "bal"), hz)
                if do == "neck":
                    return ac.neck_apply(b.get("on"), b.get("preset"), b.get("mul"))
                if do == "ffb":
                    return ac.ffb_apply(b.get("style", "gt3"), b.get("over"))
                if do == "keys":
                    return ac.keys_assign()
                if do == "test":
                    return ac.test(b.get("id"))
                if do == "mod":
                    return ac.mod_install(b.get("name"))
                if do == "session_save":
                    return ac.session_save(b.get("name"))
                if do == "session_launch":
                    return ac.session_launch(b.get("id"))
                if do == "session_del":
                    return ac.session_delete(b.get("id"))
                if do == "backup":
                    return ac.backup_now()
                if do == "restore":
                    return ac.backup_restore(b.get("name"))
                if do == "undo":
                    return ac.undo(b.get("name"))
                if do == "voice":
                    ac.cfg["voice"] = bool(b.get("on"))
                    ac._save()
                    return {"ok": True}
                if do == "launch":
                    lid = "cm" if any(x["id"] == "cm" for x in launchers()) else "steam" + acsuite.APPID
                    return {"ok": bool(launch(lid))}
                return {"ok": False, "error": "action inconnue"}
            except Exception as e:
                return {"ok": False, "error": str(e)}

    return H


def start(port=PORT):
    st = State()
    APP["st"] = st
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(st))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(" RSIM-TOOLS : http://127.0.0.1:%d/" % port)
    if not st.cap.ffmpeg:
        print(" Video : ffmpeg.exe absent (Montage > Installer ffmpeg)")
    return st, srv


def main():
    port = PORT
    if "--port" in sys.argv:
        port = int(sys.argv[sys.argv.index("--port") + 1])
    st, srv = start(port)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        st.shutdown()


if __name__ == "__main__":
    main()
