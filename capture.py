"""RSIM-TOOLS - capture video (FFmpeg) avec telemetrie synchronisee (repris de RSIM Dash).
Qualite native : resolution de l'ecran, 60 i/s minimum (plus si le jeu tourne plus vite), debit calcule pour la resolution.
Deux modes :
  - Enregistrement : demarrer / arreter (raccourci, bouton du volant ou du telephone).
  - Replay (comme ShadowPlay) : enregistre en continu les N dernieres secondes ; "Clip" sauvegarde ce passage.
Chaque video = videos/<date>_<voiture>.mp4 + .json (telemetrie 30 Hz alignee sur la video) + .jpg (miniature).
Capture d'ecran Windows : ddagrab (Desktop Duplication, GPU) + encodeur materiel AMD AMF / NVIDIA NVENC,
repli sur gdigrab + x264. Il faut ffmpeg.exe (voir README)."""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

WIN = sys.platform == "win32"
NOWIN = 0x08000000 if WIN else 0        # CREATE_NO_WINDOW

# raccourcis differents de RSIM Dash (CTRL+ALT+R/C/B/P) : les deux applis peuvent tourner ensemble
DEFAULT = {"hotSnap": "CTRL+ALT+F11", "fps": 60, "vfr": False, "bitrate": 40, "pipeline": "auto", "monitor": 0, "audio": "pc", "bufferSec": 60,
           "autoBuffer": False, "hotRec": "CTRL+ALT+F9", "hotClip": "CTRL+ALT+F10", "hotBuf": "CTRL+ALT+F12",
           "fpsGame": True, "bitrateAuto": True, "hideOverlays": True, "bar": True, "barX": -1, "barY": -1,
           "libs": "C:\\rsim-dash\\videos",     # autres dossiers de videos lus par la galerie (separes par ;)
           "mic": "", "micVol": 100, "gameVol": 100}   # micro en plus du son du jeu ("" = pas de micro), volumes en %
MIN_FPS = 60                     # jamais moins de 60 i/s
DASH_DIRS = ("C:\\rsim-dash",)   # ffmpeg.exe deja present dans RSIM Dash : pas besoin de le retelecharger

STD_FPS = [60, 75, 90, 100, 120, 144, 165, 180, 200, 240]


def screen_size():
    try:
        import ctypes
        u, g = ctypes.windll.user32, ctypes.windll.gdi32
        dc = u.GetDC(0)
        try:
            w, h = g.GetDeviceCaps(dc, 118), g.GetDeviceCaps(dc, 117)       # DESKTOPHORZRES / DESKTOPVERTRES : vraie resolution (sans mise a l'echelle)
        finally:
            u.ReleaseDC(0, dc)
        return (w, h) if w and h else (u.GetSystemMetrics(0), u.GetSystemMetrics(1))
    except Exception:
        return 1920, 1080

PIPES = [  # id, libelle, source, encodeur
    ("dda_amf", "Écran (GPU) → AMD AMF, zéro copie", "dda", "amf"),
    ("dda_nvenc", "Écran (GPU) → NVIDIA NVENC, zéro copie", "dda", "nvenc"),
    ("ddadl_amfrgb", "Écran (GPU) → AMD AMF, couleurs converties par la carte", "ddadl", "amfrgb"),
    ("ddadl_amf", "Écran (GPU) → AMD AMF", "ddadl", "amf"),
    ("ddadl_qsv", "Écran (GPU) → Intel QuickSync", "ddadl", "qsv"),
    ("gdi_amf", "Écran (GDI) → AMD AMF", "gdi", "amf"),
    ("ddadl_x264", "Écran (GPU) → processeur x264", "ddadl", "x264"),
    ("gdi_x264", "Écran (GDI) → processeur x264 (lent)", "gdi", "x264"),
    ("test_x264", "Mire de test (sans écran)", "test", "x264"),
]

def slug(s):
    return (re.sub(r"[^A-Za-z0-9]+", "-", s or "").strip("-") or "video")[:40]

class Capture:
    def __init__(self, base, ring, get_frame, on_event=None):
        self.base = base
        self.ring = ring
        self.get_frame = get_frame
        self.on_event = on_event or (lambda kind, info: None)
        self.folder = os.path.join(base, "videos")
        self.tmp = os.path.join(self.folder, ".buffer")
        self.photos = os.path.join(base, "photos")
        os.makedirs(self.photos, exist_ok=True)
        self.last_snap_at = 0
        os.makedirs(self.tmp, exist_ok=True)
        self.cfg_path = os.path.join(base, "capture.json")
        self.cfg = dict(DEFAULT)
        try:
            with open(self.cfg_path, encoding="utf-8") as f:
                self.cfg.update(json.load(f))
        except Exception:
            pass
        self.lock = threading.Lock()
        self.rec = None            # {"proc", "path", "t0", "start", "meta"}
        self.buf = None            # {"proc", "segs": {nom: debut}, ...}
        self.log = []
        self.error = ""
        self.last_file = ""
        self.last_clip_at = 0
        self.probe_cache = None
        self.ffmpeg = self.find_ffmpeg()
        self.probe_err = {}
        self.plock = threading.Lock()
        self.lb = Loopback(int(self.cfg.get("bufferSec", 60)) + 30)   # son du PC (jeu)
        self.mic = Loopback(int(self.cfg.get("bufferSec", 60)) + 30, mic=True)   # ton micro (choisi dans les reglages)
        self.mic.pref = self.cfg.get("mic") or ""
        if self.ffmpeg:   # teste les methodes de capture en arriere-plan (le 1er enregistrement demarre tout de suite)
            threading.Thread(target=self._boot, daemon=True).start()

    def _boot(self):
        try:
            self.probe()
        except Exception as e:
            self.error = "Test capture : %s" % e
        if self.cfg.get("autoBuffer"):
            self.buffer_start()

    # ------------------------------------------------------------ outils
    def find_ffmpeg(self):
        exe = "ffmpeg.exe" if WIN else "ffmpeg"
        cands = [os.path.join(self.base, exe), os.path.join(self.base, "ffmpeg", "bin", exe), os.path.join(self.base, "ffmpeg", exe)]
        cands += [os.path.join(d, exe) for d in DASH_DIRS]
        for p in cands:
            if os.path.isfile(p):
                return p
        return shutil.which("ffmpeg")

    # ------------------------------------------------------------ installation automatique de ffmpeg (Windows)
    FF_URLS = ["https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
               "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"]

    def install_ffmpeg(self):
        if getattr(self, "installing", None) or self.ffmpeg:
            return False
        self.installing = {"pct": 0, "msg": "Téléchargement…"}
        threading.Thread(target=self._install, daemon=True).start()
        return True

    def _install(self):
        import urllib.request
        import zipfile
        tmp = os.path.join(self.base, "ffmpeg_download.zip")
        try:
            last = None
            for url in self.FF_URLS:
                try:
                    self.installing["msg"] = "Téléchargement de ffmpeg (~100 Mo)…"
                    req = urllib.request.Request(url, headers={"User-Agent": "RSIM"})
                    with urllib.request.urlopen(req, timeout=30) as r, open(tmp, "wb") as f:
                        total = int(r.headers.get("Content-Length") or 0)
                        done = 0
                        while True:
                            chunk = r.read(1 << 20)
                            if not chunk:
                                break
                            f.write(chunk)
                            done += len(chunk)
                            self.installing["pct"] = round(done * 100.0 / total) if total else 0
                    last = None
                    break
                except Exception as e:
                    last = e
            if last:
                raise last
            self.installing["msg"] = "Extraction…"
            with zipfile.ZipFile(tmp) as z:
                name = next(n for n in z.namelist() if n.lower().endswith("/bin/ffmpeg.exe"))
                with z.open(name) as src, open(os.path.join(self.base, "ffmpeg.exe"), "wb") as dst:
                    shutil.copyfileobj(src, dst)
            self.ffmpeg = self.find_ffmpeg()
            self.error = ""
            self.installing = None
            print("  > ffmpeg installe :", self.ffmpeg)
            self._boot()
        except Exception as e:
            self.installing = None
            self.error = "Installation de ffmpeg impossible (%s). Fais-le à la main : gyan.dev → ffmpeg-release-essentials.zip → bin\\ffmpeg.exe à côté de rsim_tools.py." % e
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def save_cfg(self, new):
        for k, v in (new or {}).items():
            if k in DEFAULT:
                self.cfg[k] = type(DEFAULT[k])(v) if not isinstance(DEFAULT[k], str) else str(v)
        self.cfg["fps"] = max(MIN_FPS, int(self.cfg.get("fps") or MIN_FPS))
        self.mic.pref = self.cfg.get("mic") or ""
        with open(self.cfg_path, "w", encoding="utf-8") as f:
            json.dump(self.cfg, f, ensure_ascii=False, indent=1)

    def run(self, args, timeout=20):
        try:
            p = subprocess.run([self.ffmpeg, "-hide_banner"] + args, capture_output=True, timeout=timeout, creationflags=NOWIN)
            return p.returncode, (p.stderr or b"").decode("utf-8", "replace")
        except Exception as e:
            return -1, str(e)

    def audio_devices(self):
        if not (WIN and self.ffmpeg):
            return []
        _, err = self.run(["-list_devices", "true", "-f", "dshow", "-i", "dummy"], 10)
        return re.findall(r'"([^"]+)"\s*\(audio\)', err)

    def probe(self, force=False):
        """Teste chaque chaine de capture (1 s) et garde celles qui marchent."""
        with self.plock:
            if self.probe_cache is not None and not force:
                return self.probe_cache
            return self._probe()

    def _probe(self):
        ok, self.probe_err = [], {}
        for pid, label, src, enc in PIPES:
            if (src == "test") == WIN:
                continue
            args = self.video_in(src, 30)
            if src == "ddadl" and enc in ("amf", "qsv"):
                args += ["-pix_fmt", "nv12"]
            if src == "ddadl" and enc == "amfrgb":
                args += ["-pix_fmt", "bgr0"]
            args += self.encoder(enc, 30, 8) + ["-t", "1", "-f", "null", "-"]
            code, err = self.run(args, 25)
            if code == 0:
                ok.append(pid)
            else:
                self.probe_err[pid] = " | ".join([l for l in err.strip().splitlines() if l.strip()][-3:])[:400]
        self.probe_cache = ok
        print("  > Capture : methodes OK = %s" % (", ".join(ok) or "aucune"))
        for k, v in self.probe_err.items():
            print("    - %s : %s" % (k, v))
        return ok

    def diag(self):
        """Rapport complet pour comprendre pourquoi la capture ne marche pas."""
        r = {"ffmpeg": self.ffmpeg, "windows": WIN, "dossier": self.folder, "erreur": self.error, "journal": self.log[-15:]}
        if not self.ffmpeg:
            r["conseil"] = "ffmpeg.exe introuvable : copie bin\\ffmpeg.exe (gyan.dev, ffmpeg-release-essentials) a cote de server.py puis relance RSIM."
            return r
        _, out = self.run(["-version"], 10)
        r["version"] = (out.splitlines() or [""])[0]
        try:
            p = subprocess.run([self.ffmpeg, "-hide_banner", "-version"], capture_output=True, timeout=10, creationflags=NOWIN)
            r["version"] = (p.stdout or b"").decode("utf-8", "replace").splitlines()[0]
            e = subprocess.run([self.ffmpeg, "-hide_banner", "-encoders"], capture_output=True, timeout=10, creationflags=NOWIN)
            enc = (e.stdout or b"").decode("utf-8", "replace")
            r["encodeurs"] = [x for x in ("h264_amf", "hevc_amf", "h264_nvenc", "h264_qsv", "libx264") if x in enc]
            f = subprocess.run([self.ffmpeg, "-hide_banner", "-filters"], capture_output=True, timeout=10, creationflags=NOWIN)
            r["ddagrab"] = "ddagrab" in (f.stdout or b"").decode("utf-8", "replace")
        except Exception as ex:
            r["exception"] = str(ex)
        r["methodes_ok"] = self.probe(force=True)
        r["methodes_erreurs"] = getattr(self, "probe_err", {})
        r["methode_choisie"] = self.pipeline()
        r["dossier_ecrivable"] = os.access(self.folder, os.W_OK)
        return r

    def pipeline(self):
        if getattr(self, "force_pipe", None):     # repli apres des plantages repetes de la capture
            return self.force_pipe
        p = self.cfg.get("pipeline", "auto")
        if p != "auto":
            return p
        ok = self.probe()
        return ok[0] if ok else ("gdi_x264" if WIN else "test_x264")

    # ------------------------------------------------------------ construction de la commande
    def video_in(self, src, fps, vfr=False):
        mon = int(self.cfg.get("monitor", 0))
        # vfr : une image seulement quand l'ecran change -> la video suit les FPS du jeu (plafond = fps)
        dup = ":dup_frames=0" if vfr else ""
        if src == "dda":
            return ["-f", "lavfi", "-i", "ddagrab=output_idx=%d:framerate=%d:draw_mouse=0%s" % (mon, fps, dup)]
        if src == "ddadl":
            return ["-f", "lavfi", "-i", "ddagrab=output_idx=%d:framerate=%d:draw_mouse=0%s,hwdownload,format=bgra" % (mon, fps, dup)]
        if src == "gdi":
            return ["-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", "0", "-i", "desktop"]
        return ["-re", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=%d" % fps]

    def encoder(self, enc, fps, mbps):
        br, buf = "%dM" % mbps, "%dM" % (mbps * 2)
        g = ["-g", str(fps * 2), "-force_key_frames", "expr:gte(t,n_forced*2)"]
        if enc in ("amf", "amfrgb"):   # "balanced" : la qualite "quality" est trop lente a 60+ i/s et fait saccader
            return ["-c:v", "h264_amf", "-usage", "transcoding", "-quality", "balanced", "-rc", "vbr_peak",
                    "-b:v", br, "-maxrate", "%dM" % int(mbps * 1.5), "-bufsize", buf, "-bf", "0"] + g
        if enc == "nvenc":
            return ["-c:v", "h264_nvenc", "-preset", "p3", "-rc", "cbr", "-b:v", br, "-maxrate", br, "-bufsize", buf] + g
        if enc == "qsv":
            return ["-c:v", "h264_qsv", "-preset", "faster", "-b:v", br, "-maxrate", br] + g
        return ["-c:v", "libx264", "-preset", "veryfast", "-b:v", br, "-maxrate", br, "-bufsize", buf, "-pix_fmt", "yuv420p"] + g

    def build(self, out_args):
        pid = self.pipeline()
        _, _, src, enc = next(p for p in PIPES if p[0] == pid)
        fps, mbps = self.rec_params()
        vfr = bool(self.cfg.get("vfr")) and src in ("dda", "ddadl")
        args = ["-y", "-loglevel", "error", "-stats", "-stats_period", "0.5"] + self.video_in(src, fps, vfr)
        audio = self.cfg.get("audio") if WIN else ""
        if audio and audio != "pc":          # micro / peripherique dshow ; "pc" = son du jeu, capte a part (loopback)
            args += ["-f", "dshow", "-audio_buffer_size", "50", "-i", "audio=" + audio, "-map", "0:v", "-map", "1:a",
                     "-c:a", "aac", "-b:a", "192k"]
        if src == "ddadl" and enc in ("amf", "qsv"):
            args += ["-pix_fmt", "nv12"]
        if src == "ddadl" and enc == "amfrgb":      # pas de conversion par le processeur : AMF convertit sur la carte
            args += ["-pix_fmt", "bgr0"]
        if vfr:
            args += ["-fps_mode", "passthrough"]
        return [self.ffmpeg] + args + self.encoder(enc, fps, mbps) + out_args, pid

    def rec_params(self):
        """FPS et debit de la video : FPS du jeu (mesure PresentMon) arrondis a la cadence standard au-dessus,
        debit calcule pour la resolution native de l'ecran (qualite d'origine)."""
        fps, mbps = max(MIN_FPS, int(self.cfg["fps"])), int(self.cfg["bitrate"])
        if self.cfg.get("fpsGame", True):
            try:
                g = float((self.get_frame() or {}).get("fps") or 0)
            except Exception:
                g = 0
            if g >= 20:
                fps = next((f for f in STD_FPS if f >= g * 0.97), 240)
        if self.cfg.get("bitrateAuto", True):
            w, h = screen_size()
            mbps = int(max(40, min(200, w * h * fps * 0.30 / 1e6)))   # 1080p60 ~ 40 Mb/s, 1440p60 ~ 66 Mb/s
        self.cur_fps = fps
        return fps, mbps

    def spawn(self, cmd, state):
        self.log, self.error = [], ""
        print("  > ffmpeg :", " ".join('"%s"' % a if " " in a else a for a in cmd))
        prio = 0x00000080 if WIN else 0     # HIGH_PRIORITY_CLASS : la capture ne doit pas manquer d'images
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NOWIN | prio)
        state.update(proc=proc, spawned=time.time(), t0=None)
        threading.Thread(target=self.read_err, args=(proc, state), daemon=True).start()
        return proc

    def read_err(self, proc, state):
        """Lit la progression de ffmpeg : sert a dater la 1re image (synchro telemetrie) et a afficher les erreurs."""
        fps = int(self.cfg["fps"])
        acc = b""
        while True:
            ch = proc.stderr.read(1)
            if not ch:
                break
            if ch in b"\r\n":
                line = acc.decode("utf-8", "replace").strip()
                acc = b""
                if not line:
                    continue
                m = re.search(r"frame=\s*(\d+)", line)
                if m:
                    n = int(m.group(1))
                    tm = re.search(r"time=\s*(\d+):(\d+):([\d.]+)", line)
                    if n > 0 and state.get("t0") is None:
                        el = int(tm.group(1)) * 3600 + int(tm.group(2)) * 60 + float(tm.group(3)) if tm else n / float(fps)
                        state["t0"] = time.time() - el
                    fm = re.search(r"fps=\s*([\d.]+)", line)
                    if fm:
                        state["fpsNow"] = float(fm.group(1))
                else:
                    self.log = (self.log + [line])[-30:]
            else:
                acc += ch

    def stop_proc(self, proc):
        try:
            proc.stdin.write(b"q")
            proc.stdin.flush()
        except Exception:
            pass
        try:
            proc.wait(15)
        except Exception:
            proc.kill()

    def meta(self):
        f = self.get_frame() or {}
        return {"game": f.get("game", ""), "car": f.get("car", ""), "track": f.get("track", "")}

    # ------------------------------------------------------------ son du jeu (loopback)
    def pc_audio(self):
        return WIN and self.cfg.get("audio") == "pc"

    def use_mic(self):
        return WIN and bool(self.cfg.get("mic"))

    def mux_audio(self, video, wav, offset, tracks=None):
        """Ajoute le son a la video : le jeu (wav) et/ou ton micro. offset = secondes de son a sauter pour etre cale sur la 1re image.
        tracks = [(wav, offset, volume %)] : plusieurs sons melanges (jeu + micro)."""
        tracks = [t for t in (tracks or [(wav, offset, 100)]) if t and t[0] and os.path.isfile(t[0])]
        if not tracks:
            return
        tmp = os.path.splitext(video)[0] + ".av.mp4"
        a_in = []
        for w_, off_, _v in tracks:
            a_in += (["-ss", "%.3f" % off_] if off_ >= 0 else ["-itsoffset", "%.3f" % -off_]) + ["-i", w_]
        vols = [max(0, int(t[2] if t[2] is not None else 100)) / 100.0 for t in tracks]
        if len(tracks) == 1 and vols[0] == 1:
            amap = ["-map", "1:a"]
        elif len(tracks) == 1:
            amap = ["-filter_complex", "[1:a]volume=%.2f[am]" % vols[0], "-map", "[am]"]
        else:
            fc = ";".join("[%d:a]volume=%.2f[a%d]" % (i + 1, v, i) for i, v in enumerate(vols))
            fc += ";" + "".join("[a%d]" % i for i in range(len(tracks))) + "amix=inputs=%d:duration=longest:normalize=0[am]" % len(tracks)
            amap = ["-filter_complex", fc, "-map", "[am]"]
        code, err = self.run(["-y", "-loglevel", "error", "-i", video] + a_in + ["-map", "0:v"] + amap + ["-c:v", "copy",
                             "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", tmp], 600)
        if code == 0 and os.path.isfile(tmp):
            os.replace(tmp, video)
        else:
            self.error = "Son non ajouté : " + err.strip()[-200:]
            try:
                os.remove(tmp)
            except OSError:
                pass
        for w_, _o, _v in tracks:
            try:
                os.remove(w_)
            except OSError:
                pass

    # ------------------------------------------------------------ enregistrement
    def rec_start(self):
        """Enregistrement en morceaux .mkv (lisibles meme si ffmpeg plante) : si la capture s'arrete toute seule
        (jeu qui passe en plein ecran, Alt+Tab, pilote...), RSIM relance aussitot un nouveau morceau,
        puis tout est recolle en un seul .mp4 a l'arret."""
        if not self.ffmpeg:
            self.error = "ffmpeg introuvable : mets ffmpeg.exe dans le dossier RSIM (voir README)."
            return False
        with self.lock:
            if self.rec:
                return True
            resume = bool(self.buf)
            if resume:
                self.buffer_stop()
            m = self.meta()
            name = time.strftime("%Y-%m-%d_%H-%M-%S") + "_" + slug(m["car"] or m["game"])
            path = os.path.join(self.folder, name + ".mp4")
            state = {"path": path, "meta": m, "resume": resume, "kind": "record", "parts": [], "fails": [], "spawned": time.time()}
            self.rec = state
            if self.pc_audio():
                state["wav"] = self.lb.begin_file(os.path.splitext(path)[0] + ".wav")
            if self.use_mic():
                state["mwav"] = self.mic.begin_file(os.path.splitext(path)[0] + ".mic.wav")
                if not state["mwav"]:
                    self.error = "Micro introuvable : %s" % (self.mic.err or self.cfg.get("mic"))
            self._rec_part(state)
        threading.Thread(target=self._rec_watch, args=(state,), daemon=True).start()
        self.on_event("rec_start", {})
        return True

    def _rec_part(self, state):
        n = len(state["parts"]) + 1
        part = os.path.splitext(state["path"])[0] + ".part%02d.mkv" % n
        pst = {"kind": "part"}
        cmd, pid = self.build([part])
        self.spawn(cmd, pst)
        state["parts"].append({"file": part, "st": pst})
        state["proc"] = pst["proc"]
        print("  > Enregistrement video : %s (%s)" % (os.path.basename(part), pid))

    def _rec_watch(self, state):
        while self.rec is state:
            cur = state["parts"][-1]["st"]
            if cur["proc"].poll() is not None and self.rec is state:
                cur["end"] = time.time()
                why = " / ".join(self.log[-2:]) or "code %s" % cur["proc"].returncode
                print("  ! La capture s'est coupee (%s) : relance" % why)
                now = time.time()
                state["fails"] = [t for t in state["fails"] if now - t < 20] + [now]
                if len(state["fails"]) >= 3:          # plante en boucle : on passe a une autre methode de capture
                    alts = [p for p in (self.probe_cache or []) if p != self.pipeline()]
                    if alts:
                        self.force_pipe = alts[0]
                        self.error = "Capture instable : passage à « %s »" % next(p[1] for p in PIPES if p[0] == alts[0])
                        state["fails"] = []
                    else:
                        self.error = "La capture plante sans arrêt : " + why
                        time.sleep(3)
                time.sleep(0.4)
                if self.rec is state:
                    with self.lock:
                        self._rec_part(state)
            time.sleep(0.5)

    def rec_stop(self):
        with self.lock:
            st = self.rec
            self.rec = None
        if not st:
            return False
        end = time.time()
        cur = st["parts"][-1]["st"]
        self.stop_proc(cur["proc"])
        cur.setdefault("end", end)
        wav = self.lb.end_file() if st.get("wav") else None
        mwav = self.mic.end_file() if st.get("mwav") else None
        parts = [p for p in st["parts"] if os.path.isfile(p["file"]) and os.path.getsize(p["file"]) > 1000]
        if parts:
            lst = os.path.splitext(st["path"])[0] + ".parts.txt"
            with open(lst, "w", encoding="utf-8") as f:
                for p in parts:
                    f.write("file '%s'\n" % p["file"].replace("\\", "/").replace("'", "'\\''"))
            code, err = self.run(["-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy",
                                  "-movflags", "+faststart", st["path"]], 600)
            # telemetrie : chaque morceau garde son propre calage dans le temps
            tele, off = [], 0.0
            for p in parts:
                ps = p["st"]
                t0 = ps.get("t0") or ps["spawned"] + 0.5
                t1 = ps.get("end", end)
                tele += [[round(t + off, 3), fr] for t, fr in self.ring.window(t0, t1)]
                off += max(0.0, t1 - t0)
            if code == 0 and os.path.isfile(st["path"]):
                for p in parts:
                    try:
                        os.remove(p["file"])
                    except OSError:
                        pass
                os.remove(lst)
                if wav or mwav:
                    v0 = st["parts"][0]["st"].get("t0") or st["spawned"] + 0.5
                    tr = []
                    if wav:
                        tr.append((wav[0], v0 - wav[1], self.cfg.get("gameVol", 100)))
                    if mwav:
                        tr.append((mwav[0], v0 - mwav[1], self.cfg.get("micVol", 100)))
                    self.mux_audio(st["path"], None, 0, tr)
                self.finish(st["path"], st["parts"][0]["st"].get("t0") or st["spawned"], end, st["meta"], "record", tele=tele, dur=off)
                if len(parts) > 1:
                    print("  > %d morceaux recolles (la capture s'etait coupee %d fois)" % (len(parts), len(parts) - 1))
            else:
                self.error = "Assemblage de la vidéo impossible (les morceaux .mkv sont gardés dans videos) : " + err.strip()[-200:]
        else:
            self.error = "La capture a échoué : " + (" / ".join(self.log[-3:]) or "aucune image")
        if st.get("resume"):
            self.buffer_start()
        self.on_event("rec_stop", {"file": os.path.basename(st["path"])})
        return True

    def _check_alive(self, state):
        """ffmpeg s'est arrete tout seul juste apres le demarrage = echec : on le dit clairement."""
        p = state.get("proc")
        if p and p.poll() is not None and self.buf is state:
            self.error = "ffmpeg s'est arrêté (code %s) : %s" % (p.returncode, " / ".join(self.log[-3:]) or "?")
            print("  ! Capture :", self.error)
            self.buf = None
            if state.get("lb"):
                self.lb.release()
            if state.get("mic"):
                self.mic.release()

    def rec_toggle(self):
        return self.rec_stop() if self.rec else self.rec_start()

    # ------------------------------------------------------------ replay (tampon circulaire)
    def buffer_start(self):
        if not self.ffmpeg or self.buf or self.rec:
            return False
        for f in glob.glob(os.path.join(self.tmp, "seg_*.ts")):
            try:
                os.remove(f)
            except OSError:
                pass
        seg = 4
        n = int(self.cfg["bufferSec"]) // seg + 3
        state = {"segs": {}, "seg": seg, "kind": "buffer"}
        cmd, pid = self.build(["-f", "segment", "-segment_time", str(seg), "-segment_wrap", str(n), "-reset_timestamps", "1",
                               "-segment_format", "mpegts", os.path.join(self.tmp, "seg_%03d.ts")])
        self.spawn(cmd, state)
        self.buf = state
        if self.pc_audio():
            state["lb"] = True
            self.lb.acquire()
        if self.use_mic():
            state["mic"] = True
            self.mic.acquire()
        threading.Thread(target=self.watch_segs, args=(state,), daemon=True).start()
        threading.Timer(3, self._check_alive, args=(state,)).start()
        print("  > Replay actif (%d s)" % int(self.cfg["bufferSec"]))
        self.on_event("buf_start", {})
        return True

    def watch_segs(self, state):
        """Date le debut de chaque segment (pour retrouver la telemetrie correspondante).
        Si ffmpeg se coupe pendant le replay, il est relance tout seul."""
        sizes = {}
        threading.Thread(target=self._buf_guard, args=(state,), daemon=True).start()
        while self.buf is state and state["proc"].poll() is None:
            for f in glob.glob(os.path.join(self.tmp, "seg_*.ts")):
                try:
                    sz = os.path.getsize(f)
                except OSError:
                    continue
                nm = os.path.basename(f)
                if nm not in sizes or sz < sizes[nm]:
                    t = time.time() - 0.1
                    if not state["segs"] and state.get("t0"):
                        t = state["t0"]
                    state["segs"][nm] = t
                sizes[nm] = sz
            time.sleep(0.2)

    def _buf_guard(self, state):
        while self.buf is state:
            if state["proc"].poll() is not None:
                print("  ! Le replay s'est coupe : relance")
                self.buf = None
                if state.get("lb"):
                    self.lb.release()
                if state.get("mic"):
                    self.mic.release()
                time.sleep(1)
                if not self.rec:
                    self.buffer_start()
                return
            time.sleep(1)

    def buffer_stop(self):
        st, self.buf = self.buf, None
        if st:
            if st.get("lb"):
                self.lb.release()
            if st.get("mic"):
                self.mic.release()
            self.stop_proc(st["proc"])
            self.on_event("buf_stop", {})
        return True

    def buffer_toggle(self):
        return self.buffer_stop() if self.buf else self.buffer_start()

    def clip(self, seconds=None):
        """Sauvegarde les dernieres secondes du replay."""
        st = self.buf
        if not st:
            if self.rec:
                return False
            self.error = "Active d'abord le replay."
            return False
        sec = float(seconds or self.cfg["bufferSec"])
        now = time.time()
        segs = sorted(((t, nm) for nm, t in st["segs"].items() if t >= now - sec - st["seg"]), key=lambda x: x[0])
        segs = [(t, nm) for t, nm in segs if os.path.isfile(os.path.join(self.tmp, nm))]
        if not segs:
            self.error = "Replay vide (attends quelques secondes)."
            return False
        m = self.meta()
        name = time.strftime("%Y-%m-%d_%H-%M-%S") + "_clip_" + slug(m["car"] or m["game"])
        out = os.path.join(self.folder, name + ".mp4")
        lst = os.path.join(self.tmp, "list.txt")
        tmpdir = os.path.join(self.tmp, "c%d" % int(now))
        os.makedirs(tmpdir, exist_ok=True)
        with open(lst, "w", encoding="utf-8") as f:   # copie : ffmpeg continue d'ecrire dans le tampon
            for i, (_, nm) in enumerate(segs):
                dst = os.path.join(tmpdir, "%03d.ts" % i)
                shutil.copyfile(os.path.join(self.tmp, nm), dst)
                f.write("file '%s'\n" % dst.replace("\\", "/").replace("'", "'\\''"))
        args = ["-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart"]
        if self.cfg.get("audio") not in ("", "pc", None) and WIN:
            args += ["-bsf:a", "aac_adtstoasc"]
        code, err = self.run(args + [out], 120)
        shutil.rmtree(tmpdir, ignore_errors=True)
        if code != 0:
            self.error = "Clip : " + err.strip()[-300:]
            return False
        self.last_clip_at = now
        tr = []
        if st.get("lb"):
            wav = os.path.join(self.tmp, "clip.wav")
            a0 = self.lb.save_window(wav, segs[0][0] - 1, now + 1)
            if a0 is not None:
                tr.append((wav, segs[0][0] - a0, self.cfg.get("gameVol", 100)))
        if st.get("mic"):
            mw = os.path.join(self.tmp, "clip.mic.wav")
            m0 = self.mic.save_window(mw, segs[0][0] - 1, now + 1)
            if m0 is not None:
                tr.append((mw, segs[0][0] - m0, self.cfg.get("micVol", 100)))
        if tr:
            self.mux_audio(out, None, 0, tr)
        self.finish(out, segs[0][0], now, m, "clip")
        self.on_event("clip", {"file": os.path.basename(out)})
        return True

    # ------------------------------------------------------------ fin : telemetrie + miniature
    def finish(self, path, t0, t1, meta, kind, tele=None, dur=None):
        if tele is None:
            tele = self.ring.window(t0, t1)
        base = os.path.splitext(path)[0]
        info = dict(meta, kind=kind, start=int(t0), duration=round(dur if dur is not None else t1 - t0, 2), fps=int(getattr(self, "cur_fps", 0) or self.cfg["fps"]), offset=0.0,
                    tele=tele, file=os.path.basename(path))
        with open(base + ".json", "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, separators=(",", ":"))
        self.run(["-y", "-loglevel", "error", "-ss", "1", "-i", path, "-frames:v", "1", "-vf", "scale=480:-2", base + ".jpg"], 30)
        self.last_file = os.path.basename(path)
        print("  > Video enregistree : %s (%d s, %d points de telemetrie)" % (self.last_file, t1 - t0, len(tele)))

    # ------------------------------------------------------------ photos (capture d'ecran)
    def snap(self):
        """Photo de l'ecran (pleine resolution) + telemetrie du moment."""
        if not self.ffmpeg:
            self.error = "ffmpeg introuvable : impossible de prendre une photo."
            return False
        pid = self.pipeline()
        src = next(p for p in PIPES if p[0] == pid)[2]
        mon = int(self.cfg.get("monitor", 0))
        if src in ("dda", "ddadl"):
            vin = ["-f", "lavfi", "-i", "ddagrab=output_idx=%d:framerate=30:draw_mouse=0,hwdownload,format=bgra" % mon]
        elif src == "gdi":
            vin = ["-f", "gdigrab", "-draw_mouse", "0", "-i", "desktop"]
        else:
            vin = ["-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=1"]
        m = self.meta()
        name = time.strftime("%Y-%m-%d_%H-%M-%S") + "_" + slug(m["car"] or m["game"] or "photo")
        out = os.path.join(self.photos, name + ".png")
        code, err = self.run(["-y", "-loglevel", "error"] + vin + ["-frames:v", "1", out], 20)
        if code != 0 or not os.path.isfile(out):
            self.error = "Photo : " + err.strip()[-200:]
            return False
        f = self.get_frame() or {}
        self.photo_meta(out, dict(m, kind="screen", tele={k: f.get(k) for k in ("speed", "gear", "rpm", "lap", "pos", "cur", "best", "delta")}))
        self.last_snap_at = time.time()
        print("  > Photo :", os.path.basename(out))
        self.on_event("snap", {"file": os.path.basename(out)})
        return True

    def photo_meta(self, path, meta):
        meta = dict(meta, file=os.path.basename(path), at=int(time.time()))
        with open(os.path.splitext(path)[0] + ".json", "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        # miniature
        self.run(["-y", "-loglevel", "error", "-i", path, "-vf", "scale=480:-2", os.path.splitext(path)[0] + ".thumb.jpg"], 20)

    def photo_save(self, name, data_url, meta):
        """Photo envoyee par l'appli (image tiree d'une video, photo retouchee, import)."""
        import base64
        m = re.match(r"^data:image/(png|jpeg|webp);base64,(.+)$", data_url or "", re.S)
        if not m:
            return None
        ext = {"png": ".png", "jpeg": ".jpg", "webp": ".webp"}[m.group(1)]
        base = slug(os.path.splitext(name or "photo")[0])
        out = os.path.join(self.photos, time.strftime("%Y-%m-%d_%H-%M-%S") + "_" + base + ext)
        with open(out, "wb") as f:
            f.write(base64.b64decode(m.group(2)))
        self.photo_meta(out, meta or {})
        return os.path.basename(out)

    def photo_list(self):
        out = []
        for p in sorted(glob.glob(os.path.join(self.photos, "*.*")), reverse=True):
            if p.endswith((".json", ".thumb.jpg")):
                continue
            base = os.path.splitext(p)[0]
            info = {}
            try:
                with open(base + ".json", encoding="utf-8") as f:
                    info = json.load(f)
            except Exception:
                pass
            info.update(file=os.path.basename(p), size=os.path.getsize(p), mtime=int(os.path.getmtime(p)),
                        thumb=os.path.basename(base + ".thumb.jpg") if os.path.isfile(base + ".thumb.jpg") else None)
            out.append(info)
        return out

    def photo_path(self, name):
        name = os.path.basename(name or "")
        return os.path.join(self.photos, name) if re.match(r"^[\w.\-]+$", name) else None

    def photo_delete(self, name):
        p = self.photo_path(name)
        if not p:
            return False
        base = os.path.splitext(p)[0]
        for f in (p, base + ".json", base + ".thumb.jpg"):
            try:
                os.remove(f)
            except OSError:
                pass
        return True

    def video_save(self, name, data):
        """Montage ou export envoye par l'appli."""
        nm = slug(os.path.splitext(name or "montage")[0])
        ext = ".mp4" if (name or "").lower().endswith(".mp4") else ".webm"
        out = os.path.join(self.folder, time.strftime("%Y-%m-%d_%H-%M-%S") + "_" + nm + ext)
        with open(out, "wb") as f:
            f.write(data)
        with open(os.path.splitext(out)[0] + ".json", "w", encoding="utf-8") as f:
            json.dump({"kind": "montage", "start": int(time.time()), "car": nm, "tele": []}, f)
        if ext == ".mp4":
            self.run(["-y", "-loglevel", "error", "-ss", "1", "-i", out, "-frames:v", "1", "-vf", "scale=480:-2", os.path.splitext(out)[0] + ".jpg"], 30)
        return os.path.basename(out)

    IMPORT_EXT = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv", ".flv", ".mts", ".m2ts", ".ts", ".3gp")

    def video_import(self, name, rfile, n):
        """Video venue de l'exterieur (telephone, camera, autre logiciel...) : copiee par morceaux dans videos/,
        convertie en MP4 H.264/AAC si le navigateur ne sait pas la lire, puis .json + miniature comme les autres videos."""
        def drain(left):
            while left > 0:
                left -= len(rfile.read(min(1 << 20, left)) or b"\0" * left)
        ext = os.path.splitext(name or "")[1].lower()
        if ext not in self.IMPORT_EXT:
            drain(n)
            return {"ok": False, "error": "Format non pris en charge (mp4, mov, mkv, avi, webm, m4v, wmv, flv, mts, ts, 3gp)"}
        stem = os.path.splitext(os.path.basename(name))[0]
        base = os.path.join(self.folder, time.strftime("%Y-%m-%d_%H-%M-%S") + "_" + slug(stem))
        tmp = base + ".import" + ext
        left = n
        try:
            with open(tmp, "wb") as f:
                while left > 0:
                    chunk = rfile.read(min(1 << 20, left))
                    if not chunk:
                        break
                    f.write(chunk)
                    left -= len(chunk)
        except OSError as e:
            return {"ok": False, "error": "Ecriture impossible : %s" % e}
        if left > 0:
            os.remove(tmp)
            return {"ok": False, "error": "Envoi interrompu"}
        if not self.ffmpeg:
            if ext in (".mp4", ".webm"):                     # sans ffmpeg : on garde tel quel (pas de miniature)
                out = base + ext
                os.replace(tmp, out)
                with open(base + ".json", "w", encoding="utf-8") as f:
                    json.dump({"kind": "import", "start": int(time.time()), "car": stem, "tele": [], "file": os.path.basename(out)}, f, ensure_ascii=False)
                return {"ok": True, "file": os.path.basename(out), "converted": False}
            os.remove(tmp)
            return {"ok": False, "error": "ffmpeg introuvable : Montage > Réglages > Installer ffmpeg"}
        _, err = self.run(["-i", tmp], 60)
        vline = (re.search(r"Stream #\S+.*Video: .*", err) or [""])[0]
        v = (re.search(r"Video: (\w+)", vline) or [None, ""])[1]
        a = (re.search(r"Stream #\S+.*Audio: (\w+)", err) or [None, None])[1]
        if not v:
            os.remove(tmp)
            return {"ok": False, "error": "Aucune image vidéo dans ce fichier"}
        direct = (ext in (".mp4", ".m4v") and v == "h264" and "yuv420p" in vline and a in (None, "aac")) or (ext == ".webm" and v in ("vp8", "vp9", "av1"))
        converted, proxy = not direct, False
        if direct:
            out = base + (".webm" if ext == ".webm" else ".mp4")
            os.replace(tmp, out)
        elif v in ("h264", "hevc", "av1", "vp9", "mpeg4") and self._remux(tmp, base + ".mp4", v, a):
            # instantane : l'image n'est PAS reencodee (qualite d'origine pour l'export) ; apercu leger fait en fond si besoin
            out, converted = base + ".mp4", False
            proxy = not (v == "h264" and "yuv420p" in vline)
        else:
            out = base + ".mp4"
            code, err2 = self.run(["-y", "-loglevel", "error", "-i", tmp, "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                                   "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out], 7200)
            try:
                os.remove(tmp)
            except OSError:
                pass
            if code != 0 or not os.path.isfile(out):
                return {"ok": False, "error": "Conversion impossible : " + err2.strip()[-200:]}
        _, err = self.run(["-i", out], 60)
        m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", err)
        dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0
        fm = re.search(r"([\d.]+) fps", err)
        wh = re.search(r"Video: .*?, (\d{2,5})x(\d{2,5})", err)
        rot = re.search(r"rotate\s*:\s*-?(90|270)|rotation of -?(90|270)", err)
        vw, vh = (int(wh[1]), int(wh[2])) if wh else (0, 0)
        if rot:
            vw, vh = vh, vw
        with open(base + ".json", "w", encoding="utf-8") as f:
            json.dump({"kind": "import", "start": int(time.time()), "car": stem, "duration": round(dur, 2), "fps": int(round(float(fm[1]))) if fm else 0, "w": vw, "h": vh,
                       "offset": 0.0, "tele": [], "file": os.path.basename(out)}, f, ensure_ascii=False, separators=(",", ":"))
        self.run(["-y", "-loglevel", "error", "-ss", "1" if dur > 2 else "0", "-i", out, "-frames:v", "1", "-vf", "scale=480:-2", base + ".jpg"], 30)
        if proxy:
            threading.Thread(target=self._make_proxy, args=(out,), daemon=True).start()
        print("  > Video importee : %s (%s)" % (os.path.basename(out), "convertie" if converted else "copiee, apercu en preparation" if proxy else "copiee"))
        return {"ok": True, "file": os.path.basename(out), "converted": converted, "proxy": proxy}

    def _remux(self, tmp, out, v, a):
        """Change juste l'emballage en MP4 (secondes) : video copiee telle quelle, son en AAC si besoin."""
        tag = ["-tag:v", "hvc1"] if v == "hevc" else []
        ca = ["-c:a", "copy"] if a in (None, "aac") else ["-c:a", "aac", "-b:a", "192k"]
        code, _ = self.run(["-y", "-loglevel", "error", "-i", tmp, "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "copy"] + tag + ca + ["-movflags", "+faststart", out], 600)
        if code == 0 and os.path.isfile(out) and os.path.getsize(out) > 0:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return True
        try:
            os.remove(out)
        except OSError:
            pass
        return False

    @staticmethod
    def proxy_path(path):
        return os.path.join(os.path.dirname(path), ".apercu", os.path.splitext(os.path.basename(path))[0] + ".mp4")

    def _make_proxy(self, src):
        """Apercu 720p H.264 pour la lecture dans l'appli (HEVC, 10 bits...). L'export utilise toujours l'original."""
        dst = self.proxy_path(src)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmpo = dst + ".tmp.mp4"
        vf = ["-vf", "fps=30,scale=-2:'min(540,ih)':flags=fast_bilinear,format=yuv420p"]     # apercu : petit et 30 i/s = rapide
        tries = [["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "24", "-qp_p", "26"],
                 ["-c:v", "h264_nvenc", "-preset", "p1", "-cq", "26"],
                 ["-c:v", "h264_qsv", "-preset", "veryfast"],
                 ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "26"]]
        t0 = time.time()
        for enc in tries:
            code, _ = self.run(["-y", "-loglevel", "error"] + (["-hwaccel", "auto"] if enc[1] != "libx264" else []) + ["-i", src, "-map", "0:v:0", "-map", "0:a:0?"] + vf + enc +
                               ["-g", "30", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", tmpo], 7200)
            if code == 0 and os.path.isfile(tmpo):
                os.replace(tmpo, dst)
                print("  > Apercu pret : %s (%s, %.0f s)" % (os.path.basename(src), enc[1], time.time() - t0))
                return
        try:
            os.remove(tmpo)
        except OSError:
            pass
        print("  ! Apercu impossible : %s" % os.path.basename(src))

    # ------------------------------------------------------------ bibliotheque
    def libs(self):
        out = []
        for d in str(self.cfg.get("libs") or "").split(";"):
            d = d.strip()
            if d and os.path.isdir(d) and os.path.normcase(os.path.abspath(d)) != os.path.normcase(os.path.abspath(self.folder)):
                out.append(d)
        return out

    def tele_list(self):
        """Enregistrements « telemetrie + son » de RSIM Dash (*_telemetrie.json, son .m4a a cote) pour le Studio."""
        out = []
        files = glob.glob(os.path.join(self.folder, "*_telemetrie.json"))
        for d in self.libs():
            files += glob.glob(os.path.join(d, "*_telemetrie.json"))
        for p in sorted(files, key=os.path.getmtime, reverse=True):
            try:
                with open(p, encoding="utf-8") as f:
                    info = json.load(f)
            except Exception:
                continue
            tele = info.pop("tele", None) or []
            aud = info.get("audio") or ""
            if aud and not os.path.isfile(os.path.join(os.path.dirname(p), aud)):
                aud = ""
            mic = info.get("mic") or ""
            if mic and not os.path.isfile(os.path.join(os.path.dirname(p), mic)):
                mic = ""
            out.append({"file": os.path.basename(p), "audio": aud, "mic": mic, "points": len(tele), "duration": info.get("duration") or (tele[-1][0] if tele else 0),
                        "game": info.get("game", ""), "car": info.get("car", ""), "track": info.get("track", ""), "claps": info.get("claps") or [],
                        "mtime": int(os.path.getmtime(p))})
        return out

    def list(self):
        out = []
        files = glob.glob(os.path.join(self.folder, "*.mp4")) + glob.glob(os.path.join(self.folder, "*.webm"))
        for d in self.libs():
            files += glob.glob(os.path.join(d, "*.mp4"))
        for p in sorted(files, key=os.path.getmtime, reverse=True):
            base = os.path.splitext(p)[0]
            info = {}
            try:
                with open(base + ".json", encoding="utf-8") as f:
                    info = json.load(f)
            except Exception:
                pass
            info["telePts"] = len(info.pop("tele", None) or [])
            info.update(file=os.path.basename(p), size=os.path.getsize(p), thumb=os.path.isfile(base + ".jpg"),
                        mtime=int(os.path.getmtime(p)), lib="" if os.path.dirname(p) == self.folder else os.path.dirname(p))
            if self.rec and self.rec["path"] == p:
                info["recording"] = True
            out.append(info)
        return out

    def safe(self, name, own=False):
        name = os.path.basename(name or "")
        if not re.match(r"^[\w.\-]+$", name):
            return None
        p = os.path.join(self.folder, name)
        if own or os.path.exists(p) or os.path.exists(os.path.splitext(p)[0] + ".json"):
            return p
        for d in self.libs():                   # videos de RSIM Dash : lecture + calage, jamais supprimees d'ici
            q = os.path.join(d, name)
            if os.path.exists(q):
                return q
        return p

    def delete(self, name):
        p = self.safe(name, own=True)
        if not p or (self.rec and self.rec["path"] == p):
            return False
        for ext in (".mp4", ".webm", ".json", ".jpg"):
            try:
                os.remove(os.path.splitext(p)[0] + ext)
            except OSError:
                pass
        try:
            os.remove(self.proxy_path(p))
        except OSError:
            pass
        return True

    def set_layout(self, name, layout, extra=None):
        """Overlays places sur cette video (dashs, position, taille) : gardes dans son .json."""
        p = self.safe(name)
        if not p:
            return False
        j = os.path.splitext(p)[0] + ".json"
        try:
            with open(j, encoding="utf-8") as f:
                info = json.load(f)
        except Exception:
            info = {"file": os.path.basename(p), "tele": []}
        info["layout"] = layout if isinstance(layout, list) else []
        for k, v in (extra or {}).items():          # layoutTT (dashs du format TikTok), fmt (format et cadrage choisis)
            if k in ("layoutTT", "fmt"):
                info[k] = v
        with open(j, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, separators=(",", ":"))
        return True

    def set_offset(self, name, offset):
        p = self.safe(name)
        if not p:
            return False
        j = os.path.splitext(p)[0] + ".json"
        try:
            with open(j, encoding="utf-8") as f:
                info = json.load(f)
            info["offset"] = float(offset)
            with open(j, "w", encoding="utf-8") as f:
                json.dump(info, f, ensure_ascii=False, separators=(",", ":"))
            return True
        except Exception:
            return False

    def status(self):
        rec, buf = self.rec, self.buf
        cur = (rec["parts"][-1]["st"] if rec and rec.get("parts") else rec) or buf or {}
        return {"fpsNow": cur.get("fpsNow"), "ffmpeg": self.ffmpeg, "installing": getattr(self, "installing", None), "recording": bool(rec), "recFor": round(time.time() - rec["spawned"], 1) if rec else 0,
                "buffering": bool(buf), "bufferSec": self.cfg["bufferSec"], "lastFile": self.last_file, "error": self.error,
                "lastClipAt": self.last_clip_at, "cfg": self.cfg, "log": self.log[-8:], "mic": {"used": self.mic.used, "err": self.mic.err},
                "pipes": [{"id": p[0], "label": p[1]} for p in PIPES if (p[2] == "test") != WIN], "probe": self.probe_cache}

    def small(self):
        st = (self.rec["parts"][-1]["st"] if self.rec and self.rec.get("parts") else self.rec) or self.buf or {}
        return {"snapAt": self.last_snap_at, "on": bool(self.rec), "buf": bool(self.buf), "fps": st.get("fpsNow"), "clipAt": self.last_clip_at,
                "t": round(time.time() - self.rec["spawned"]) if self.rec else 0}

    def shutdown(self):
        if self.rec:
            self.rec_stop()
        self.buffer_stop()
        try:
            self.mic.release()
        except Exception:
            pass

# ======================================================================
# SON DU PC (WASAPI loopback) (ex loopback.py)
# ======================================================================
# RSIM - son du PC (ce que tu entends : le jeu) via WASAPI "loopback", en ctypes pur (aucune librairie a installer).
# Garde les dernieres secondes en memoire (pour les clips du replay) et ecrit un .wav pendant un enregistrement.
import collections
import ctypes
import struct


def _guid(s):
    import uuid
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)

class _WFX(ctypes.Structure):
    _fields_ = [("wFormatTag", ctypes.c_ushort), ("nChannels", ctypes.c_ushort), ("nSamplesPerSec", ctypes.c_uint),
                ("nAvgBytesPerSec", ctypes.c_uint), ("nBlockAlign", ctypes.c_ushort), ("wBitsPerSample", ctypes.c_ushort),
                ("cbSize", ctypes.c_ushort)]

def _call(obj, idx, *args, argtypes=()):
    vt = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vt[idx])
    hr = fn(obj, *args)
    if hr < 0:
        raise OSError("WASAPI 0x%08X (methode %d)" % (hr & 0xFFFFFFFF, idx))
    return hr

# --- choix du micro : le micro "mains libres" d'un casque Bluetooth bascule le casque en profil telephone et COUPE le son stereo du jeu
_BT_MIC = ("mains libres", "hands-free", "handsfree", "ag audio")

class _PK(ctypes.Structure):
    _fields_ = [("fmtid", ctypes.c_byte * 16), ("pid", ctypes.c_ulong)]

def _dev_name(dev):
    ps = ctypes.c_void_p()
    _call(dev, 4, 0, ctypes.byref(ps), argtypes=(ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)))        # OpenPropertyStore(lecture)
    key = _PK()
    key.fmtid = _guid("A45C254E-DF1C-4EFD-8020-67D146A850E0")                                            # PKEY_Device_FriendlyName
    key.pid = 14
    var = (ctypes.c_byte * 32)()                                                                         # PROPVARIANT
    _call(ps, 5, ctypes.byref(key), var, argtypes=(ctypes.c_void_p, ctypes.c_void_p))
    ptr = ctypes.c_void_p.from_buffer(var, 8).value
    name = ctypes.wstring_at(ptr) if ptr else ""
    try:
        ctypes.windll.ole32.PropVariantClear(var)
    except Exception:
        pass
    return name

def _capture_devices(enum):
    """[(IMMDevice, nom)] des micros actifs."""
    col = ctypes.c_void_p()
    _call(enum, 3, 1, 1, ctypes.byref(col), argtypes=(ctypes.c_int, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)))   # eCapture, actifs
    n = ctypes.c_uint()
    _call(col, 3, ctypes.byref(n), argtypes=(ctypes.POINTER(ctypes.c_uint),))
    out = []
    for i in range(n.value):
        d = ctypes.c_void_p()
        _call(col, 4, i, ctypes.byref(d), argtypes=(ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)))
        try:
            out.append((d, _dev_name(d)))
        except Exception:
            out.append((d, "micro %d" % (i + 1)))
    return out

def list_mics():
    """Noms des micros actifs (vide hors Windows ou en cas d'erreur)."""
    if not WIN:
        return []
    ole = ctypes.windll.ole32
    ole.CoInitializeEx(None, 0)
    try:
        enum = ctypes.c_void_p()
        if ole.CoCreateInstance(ctypes.byref(_guid("BCDE0395-E52F-467C-8E3D-C4579291692E")), None, 1,
                                ctypes.byref(_guid("A95664D2-9614-4F35-A746-DE8DB63617E6")), ctypes.byref(enum)) < 0:
            return []
        return [n for _, n in _capture_devices(enum)]
    except Exception:
        return []
    finally:
        ole.CoUninitialize()

def _pick_mic(enum, pref=""):
    """Micro choisi (reglage) sinon celui par defaut de Windows, sauf s'il est en mains libres Bluetooth : on prend un autre."""
    devs = []
    try:
        devs = _capture_devices(enum)
    except Exception:
        pass
    if pref:
        for d, n in devs:
            if pref.lower() in n.lower():
                return d, n
    dflt = ctypes.c_void_p()
    _call(enum, 4, 1, 0, ctypes.byref(dflt), argtypes=(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)))
    try:
        dn = _dev_name(dflt)
    except Exception:
        dn = ""
    if devs and any(b in dn.lower() for b in _BT_MIC):
        for d, n in devs:
            if not any(b in n.lower() for b in _BT_MIC):
                return d, n
        raise OSError("le seul micro est le micro mains libres du casque Bluetooth (il couperait le son du jeu) : branche un autre micro")
    return dflt, dn

class Loopback:
    def __init__(self, keep_sec=90, mic=False):
        self.keep = keep_sec
        self.mic = mic                       # True = micro par defaut de Windows (reconnaissance des speciales, ingenieur)
        self.chunks = collections.deque()    # (heure du 1er echantillon, octets)
        self.fmt = None                      # (tag, canaux, frequence, bits, blockalign)
        self.err = ""
        self.lock = threading.Lock()
        self.file = None                     # {"f", "path", "start", "bytes"}
        self.on = False
        self.users = 0
        self.pref = ""                       # micro voulu (morceau du nom) ; vide = auto
        self.used = ""                       # nom du micro reellement ouvert
        self.listeners = []                  # fonctions (heure, octets, format) : ex. ecoute du copilote (pacenotes)

    # ---------------------------------------------------------------- marche / arret (compteur d'utilisateurs)
    def acquire(self):
        if not WIN:
            return
        with self.lock:
            self.users += 1
            if not self.on:
                self.on = True
                threading.Thread(target=self._run, daemon=True).start()

    def release(self):
        with self.lock:
            self.users = max(0, self.users - 1)
            if self.users == 0:
                self.on = False

    # ---------------------------------------------------------------- capture
    def _run(self):
        ole = ctypes.windll.ole32
        ole.CoInitializeEx(None, 0)
        try:
            enum = ctypes.c_void_p()
            hr = ole.CoCreateInstance(ctypes.byref(_guid("BCDE0395-E52F-467C-8E3D-C4579291692E")), None, 1,
                                      ctypes.byref(_guid("A95664D2-9614-4F35-A746-DE8DB63617E6")), ctypes.byref(enum))
            if hr < 0:
                raise OSError("MMDeviceEnumerator 0x%08X" % (hr & 0xFFFFFFFF))
            if self.mic:
                dev, self.used = _pick_mic(enum, self.pref)
            else:
                dev = ctypes.c_void_p()
                _call(enum, 4, 0, 1, ctypes.byref(dev),
                      argtypes=(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)))  # son du PC : eRender/eMultimedia
            cli = ctypes.c_void_p()
            _call(dev, 3, ctypes.byref(_guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2")), 23, None, ctypes.byref(cli),
                  argtypes=(ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)))
            pwfx = ctypes.POINTER(_WFX)()
            _call(cli, 8, ctypes.byref(pwfx), argtypes=(ctypes.POINTER(ctypes.POINTER(_WFX)),))
            w = pwfx.contents
            tag = w.wFormatTag
            if tag == 0xFFFE:                        # WAVE_FORMAT_EXTENSIBLE : sous-format (float ou PCM) dans les 2 1ers octets du GUID
                sub = ctypes.string_at(ctypes.addressof(w) + 18 + 6, 2)
                tag = struct.unpack("<H", sub)[0]
            self.fmt = (tag, w.nChannels, w.nSamplesPerSec, w.wBitsPerSample, w.nBlockAlign)
            _call(cli, 3, 0, 0 if self.mic else 0x00020000, 20000000, 0, pwfx, None,
                  argtypes=(ctypes.c_int, ctypes.c_uint, ctypes.c_longlong, ctypes.c_longlong, ctypes.c_void_p, ctypes.c_void_p))  # partage, LOOPBACK, 2 s
            cap = ctypes.c_void_p()
            _call(cli, 14, ctypes.byref(_guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317")), ctypes.byref(cap),
                  argtypes=(ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)))
            _call(cli, 10)                           # Start
            self.err = ""
            print("  > %s capture (%d Hz, %d canaux)%s" % ("Micro" if self.mic else "Son du PC", w.nSamplesPerSec, w.nChannels, " : " + self.used if self.used else ""))
            rate, ba = w.nSamplesPerSec, w.nBlockAlign
            t0 = time.time()
            frames = 0                               # echantillons ecrits depuis t0 (silences compris)
            data, n, flags = ctypes.c_void_p(), ctypes.c_uint(), ctypes.c_uint()
            dp, qp, pk = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_uint()
            while self.on:
                got = False
                while True:
                    _call(cap, 5, ctypes.byref(pk), argtypes=(ctypes.POINTER(ctypes.c_uint),))
                    if pk.value == 0:
                        break
                    _call(cap, 3, ctypes.byref(data), ctypes.byref(n), ctypes.byref(flags), ctypes.byref(dp), ctypes.byref(qp),
                          argtypes=(ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint),
                                    ctypes.POINTER(ctypes.c_ulonglong), ctypes.POINTER(ctypes.c_ulonglong)))
                    nb = n.value * ba
                    buf = b"\0" * nb if (flags.value & 2) or not data.value else ctypes.string_at(data.value, nb)
                    _call(cap, 4, n.value, argtypes=(ctypes.c_uint,))
                    self._push(t0 + frames / rate, buf)
                    frames += n.value
                    got = True
                if not got:                          # rien ne joue : Windows n'envoie rien -> on comble par du silence
                    late = int((time.time() - t0) * rate) - frames - rate // 20
                    if late > 0:
                        self._push(t0 + frames / rate, b"\0" * (late * ba))
                        frames += late
                time.sleep(0.005)
            _call(cli, 11)                           # Stop
        except Exception as e:
            self.err = str(e)
            print("  ! %s indisponible :" % ("Micro" if self.mic else "Son du PC"), e)
            self.on = False
        finally:
            ole.CoUninitialize()

    def _push(self, t, buf):
        with self.lock:
            self.chunks.append((t, buf))
            while self.chunks and self.chunks[0][0] < t - self.keep:
                self.chunks.popleft()
            fo = self.file
            if fo:
                if fo["start"] is None:
                    fo["start"] = t
                fo["f"].write(buf)
                fo["bytes"] += len(buf)
        for fn in list(self.listeners):
            try:
                fn(t, buf, self.fmt)
            except Exception:
                pass

    # ---------------------------------------------------------------- fichiers .wav
    def _header(self, nbytes):
        tag, ch, rate, bits, ba = self.fmt
        tag = 3 if tag == 3 else 1
        return (b"RIFF" + struct.pack("<I", 36 + nbytes) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, tag, ch, rate, rate * ba, ba, bits)
                + b"data" + struct.pack("<I", nbytes))

    def begin_file(self, path):
        """Ecrit tout le son a partir de maintenant dans path (wav)."""
        self.acquire()
        for _ in range(40):                          # attend le format (demarrage de la capture)
            if self.fmt or self.err:
                break
            time.sleep(0.05)
        if not self.fmt:
            self.release()
            return False
        f = open(path, "wb")
        f.write(self._header(0))
        with self.lock:
            self.file = {"f": f, "path": path, "start": None, "bytes": 0}
        return True

    def end_file(self):
        """Ferme le wav. Renvoie (chemin, heure du 1er echantillon) ou None."""
        with self.lock:
            fo, self.file = self.file, None
        if not fo:
            return None
        f = fo["f"]
        f.seek(0)
        f.write(self._header(fo["bytes"]))
        f.close()
        self.release()
        if not fo["bytes"]:
            return None
        return fo["path"], fo["start"]

    def save_window(self, path, t0, t1):
        """Ecrit en wav le son entre t0 et t1 (heures PC) depuis la memoire. Renvoie l'heure du 1er echantillon."""
        if not self.fmt:
            return None
        rate, ba = self.fmt[2], self.fmt[4]
        with self.lock:
            sel = [(t, b) for t, b in self.chunks if t + len(b) / ba / rate >= t0 and t <= t1]
        if not sel:
            return None
        start = sel[0][0]
        body = b"".join(b for _, b in sel)
        with open(path, "wb") as f:
            f.write(self._header(len(body)))
            f.write(body)
        return start
