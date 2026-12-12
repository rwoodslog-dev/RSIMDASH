"""RSIM - reglage DIRECT de la base MOZA via le SDK officiel MOZA Racing (MOZA_API_C.dll + MOZA_SDK.dll).

Les DLL ne sont PAS dans le depot (licence MOZA) : elles sont copiees sur le PC dans <RSIM>/moza_sdk/
(depuis MOZA_SDK.zip, dossier SDK_CSharp/x64). Pit House doit tourner (le SDK passe par lui).
API C (signatures lues dans MOZA_API_CSharp.dll) :
  void installMozaSDK_C() / removeMozaSDK_C()
  int  setMotorXxx_C(int v)                       -> ERRORCODE (0 = OK)
  int  setMotorLimitAngle_C(int limit, int game)
  int  getMotorXxx_C(int* err)
  void getMotorLimitAngle_C(int* limit, int* game, int* err)
  int  setMotorEqualizerAmp_C(StringIntMap)        StringIntMap {int size; KeyValuePair* data}, KeyValuePair {int value; char* key}
"""
import ctypes
import os
import threading
import time

ERR = {0: "OK", 1: "SDK non charge", 2: "base MOZA introuvable", 3: "valeur hors plage", 4: "parametre invalide",
       5: "donnees perdues", 6: "effet impossible", 7: "encodage", 8: "erreur FFB", 9: "firmware trop ancien",
       10: "Pit House pas pret"}

# cle RSIM -> (fonction SDK, min, max)
PARAMS = {
    "ffb":        ("FfbStrength", 0, 100),            # intensite FFB du jeu (%)
    "torque":     ("PeakTorque", 50, 100),            # limite de couple (%)
    "road":       ("RoadSensitivity", 0, 10),         # sensibilite route
    "speed":      ("LimitWheelSpeed", 10, 100),       # vitesse max du volant (%)
    "spring":     ("SpringStrength", 0, 100),         # ressort (retour au centre artificiel)
    "damper":     ("NaturalDamper", 0, 100),          # amortissement naturel
    "friction":   ("NaturalFriction", 0, 100),        # friction naturelle
    "inertia":    ("NaturalInertia", 100, 500),       # inertie naturelle
    "sdamp":      ("SpeedDamping", 0, 100),           # amortissement selon la vitesse
    "sdampStart": ("SpeedDampingStartPoint", 0, 400), # depart de l'amortissement selon la vitesse (km/h)
    "handsOff":   ("HandsOffProtection", 0, 1),
    "reverse":    ("FfbReverse", 0, 1),
}
EQ_KEYS = ("EqualizerAmp7_5", "EqualizerAmp13", "EqualizerAmp22_5", "EqualizerAmp39", "EqualizerAmp55", "EqualizerAmp100")
EQ_HZ = ("7,5 Hz", "13 Hz", "22,5 Hz", "39 Hz", "55 Hz", "100 Hz")


class _KV(ctypes.Structure):
    _fields_ = [("value", ctypes.c_int), ("key", ctypes.c_char_p)]


class _Map(ctypes.Structure):
    _fields_ = [("size", ctypes.c_int), ("data", ctypes.POINTER(_KV))]


class _Core:
    """SDK charge dans CE processus (utilise par le processus de travail, jamais par le serveur directement)."""
    def __init__(self, base):
        self.dir = os.path.join(base, "moza_sdk")
        self.dll = None
        self.ready = False
        self.error = ""
        self.lock = threading.RLock()
        self.t_install = 0.0
        self.found = False

    # ------------------------------------------------------------------ chargement
    def available(self):
        return os.path.isfile(os.path.join(self.dir, "MOZA_API_C.dll"))

    def _load(self):
        if self.dll:
            return True
        if not self.available():
            self.error = "SDK MOZA absent : copie MOZA_API_C.dll et MOZA_SDK.dll dans moza_sdk/"
            return False
        try:
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(self.dir)
            ctypes.WinDLL(os.path.join(self.dir, "MOZA_SDK.dll"))
            d = ctypes.WinDLL(os.path.join(self.dir, "MOZA_API_C.dll"))
            for name, _lo, _hi in PARAMS.values():
                getattr(d, "setMotor%s_C" % name).argtypes = [ctypes.c_int]
                getattr(d, "setMotor%s_C" % name).restype = ctypes.c_int
                getattr(d, "getMotor%s_C" % name).argtypes = [ctypes.POINTER(ctypes.c_int)]
                getattr(d, "getMotor%s_C" % name).restype = ctypes.c_int
            d.setMotorLimitAngle_C.argtypes = [ctypes.c_int, ctypes.c_int]
            d.setMotorLimitAngle_C.restype = ctypes.c_int
            d.getMotorLimitAngle_C.argtypes = [ctypes.POINTER(ctypes.c_int)] * 3
            d.getMotorLimitAngle_C.restype = None
            d.setMotorEqualizerAmp_C.argtypes = [_Map]
            d.setMotorEqualizerAmp_C.restype = ctypes.c_int
            d.installMozaSDK_C.restype = None
            d.removeMozaSDK_C.restype = None
            self.dll = d
            return True
        except Exception as e:
            self.error = "SDK MOZA : chargement impossible (%s)" % e
            return False

    def start(self, wait=True):
        """installMozaSDK puis (wait) attente de la base ; sans wait : on rend la main, probe() verifie ensuite."""
        with self.lock:
            if self.ready:
                return True
            if not self._load():
                return False
            try:
                self.dll.installMozaSDK_C()
                self.t_install = time.time()
            except Exception as e:
                self.error = "SDK MOZA : %s" % e
                return False
            if not wait:
                self.ready, self.found, self.error = True, False, ""
                return True
            # le SDK cherche Pit House puis la base en tache de fond : Pit House met jusqu'a ~45 s a repondre (max 60 s)
            err, a, g = ctypes.c_int(0), ctypes.c_int(0), ctypes.c_int(0)
            code = 1
            for _ in range(120):
                time.sleep(0.5)
                err.value = 0
                self.dll.getMotorLimitAngle_C(ctypes.byref(a), ctypes.byref(g), ctypes.byref(err))
                code = err.value
                if code == 0:
                    break
            print("  > SDK MOZA : %s (code %d, angle %d)" % (ERR.get(code, "?"), code, a.value))
            if code:
                self.error = ("SDK MOZA : Pit House ne répond pas encore (code 2) — le SDK réessaie tout seul, ou bouton « Reconnecter »"
                              if code == 2 else "SDK MOZA : %s (code %d)" % (ERR.get(code, "?"), code))
                self.ready = True                         # on garde le SDK charge : la base peut arriver plus tard
                self.found = False
                return True
            self.ready, self.found, self.error = True, True, ""
            return True

    def pithouse_sdk(self):
        """Le SDK parle a Pit House lance en MODE SDK (« MOZA Pit House.exe -m --sdk », il le lance lui-meme).
        Un Pit House ouvert normalement ne repond pas au SDK (code 2) : on le ferme puis on relance le SDK."""
        import subprocess
        with self.lock:
            self.reset()
            try:
                subprocess.run(["taskkill", "/IM", "MOZA Pit House.exe", "/F"], capture_output=True, timeout=10,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except Exception:
                pass
            time.sleep(2.5)
            self.error = ""
        ok = self.start()
        return dict(self.status(), ok=ok and self.found)

    def reset(self):
        """Pit House relance / base rebranchee : on recharge le SDK au prochain appel."""
        with self.lock:
            if self.dll and self.ready:
                try:
                    self.dll.removeMozaSDK_C()
                except Exception:
                    pass
            self.ready = False

    # ------------------------------------------------------------------ lecture / ecriture
    def read(self):
        if not self.start():
            return {"ok": False, "error": self.error}
        out, err = {}, ctypes.c_int(0)
        with self.lock:
            a, g = ctypes.c_int(0), ctypes.c_int(0)
            self.dll.getMotorLimitAngle_C(ctypes.byref(a), ctypes.byref(g), ctypes.byref(err))
            if err.value:
                code = err.value
                print("  ! SDK MOZA lecture : code %d" % code)
                return {"ok": False, "code": code, "error": ERR.get(code, "erreur %d" % code) + " (code %d)" % code}
            self.found, self.error = True, ""
            out["angle"], out["gameAngle"] = a.value, g.value
            for k, (name, _lo, _hi) in PARAMS.items():
                err.value = 0
                v = getattr(self.dll, "getMotor%s_C" % name)(ctypes.byref(err))
                if not err.value:
                    out[k] = v
        return {"ok": True, "values": out}

    def apply(self, p):
        """p = {angle, gameAngle, ffb, torque, road, speed, spring, damper, friction, inertia, sdamp, sdampStart, eq:[6]}"""
        if not self.start():
            return {"ok": False, "error": self.error}
        done, bad = [], []
        with self.lock:
            def chk(label, code):
                (done if code == 0 else bad).append(label if code == 0 else "%s : %s" % (label, ERR.get(code, code)))
                return code
            if p.get("angle"):
                lim = int(max(90, min(2000, p["angle"])))
                game = int(max(90, min(lim, p.get("gameAngle") or lim)))
                c_ = chk("angle", self.dll.setMotorLimitAngle_C(lim, game))
                if c_ in (1, 2, 10):
                    print("  ! SDK MOZA reglage : code %d" % c_)
                    return {"ok": False, "code": c_, "error": "%s (code %d)" % (ERR.get(c_), c_), "bad": bad}
            for k, (name, lo, hi) in PARAMS.items():
                if p.get(k) is None:
                    continue
                v = int(round(max(lo, min(hi, float(p[k])))))
                chk(k, getattr(self.dll, "setMotor%s_C" % name)(v))
            eq = p.get("eq")
            if isinstance(eq, (list, tuple)) and len(eq) == 6:
                keys = [ctypes.c_char_p(k.encode()) for k in EQ_KEYS]
                arr = (_KV * 6)(*[_KV(int(max(0, min(100 if i == 5 else 500, eq[i]))), keys[i]) for i in range(6)])
                chk("eq", self.dll.setMotorEqualizerAmp_C(_Map(6, ctypes.cast(arr, ctypes.POINTER(_KV)))))
        return {"ok": not bad, "done": done, "bad": bad}

    def probe(self):
        """La base repond-elle maintenant ? (le client du SDK se reconnecte tout seul a Pit House)"""
        if not (self.dll and self.ready):
            return self.status()
        err, a, g = ctypes.c_int(0), ctypes.c_int(0), ctypes.c_int(0)
        with self.lock:
            self.dll.getMotorLimitAngle_C(ctypes.byref(a), ctypes.byref(g), ctypes.byref(err))
        if err.value == 0:
            self.found, self.error = True, ""
        elif not self.found:
            self.error = ("SDK MOZA : en attente de Pit House (code %d) — il peut mettre 1 min ; sinon « Reconnecter »" % err.value)
        else:
            self.found = False
            self.error = "SDK MOZA : base perdue (code %d) — Pit House fermé ?" % err.value
        return self.status()

    def status(self):
        return {"sdk": self.available(), "ready": self.ready and self.found, "loaded": self.ready, "error": self.error, "dir": self.dir}


# ------------------------------------------------------------------ processus de travail
# Le SDK MOZA ne supporte pas remove/install dans le meme processus (son client CoAP ne redemarre pas) :
# il vit dans un processus a part (RSIM.exe --moza-worker), qu'on tue et relance pour « Reconnecter ».
def worker_main(base):
    import json
    import sys
    inp = sys.stdin if sys.stdin is not None else os.fdopen(0, "r", encoding="utf-8")
    out = sys.stdout if sys.stdout is not None else os.fdopen(1, "w", encoding="utf-8")
    sys.stdout = sys.stderr = open(os.devnull, "w")         # les print() du SDK ne doivent pas casser le dialogue
    logf = os.path.join(base, "moza_worker.log")

    def log(msg):
        try:
            with open(logf, "a", encoding="utf-8") as f:
                f.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
        except Exception:
            pass
    log("processus SDK demarre (pid %d, stdin=%s)" % (os.getpid(), type(sys.stdin).__name__))
    core = _Core(base)
    n = 0
    for line in inp:
        n += 1
        try:
            q = json.loads(line)
            op, arg = q.get("op"), q.get("arg")
            if op == "start":
                core.start(wait=False)
                r = core.status()
                log("installMozaSDK : %s" % (core.error or "ok"))
            elif op == "probe":
                was = core.found
                r = core.probe()
                if r.get("ready") != was:
                    log("base : %s" % ("connectee" if r.get("ready") else core.error or "pas encore"))
            elif op == "read":
                r = core.read()
            elif op == "apply":
                r = core.apply(arg or {})
            elif op == "quit":
                break
            else:
                r = core.status()
            r = {"id": q.get("id"), "r": r, "st": core.status()}
        except Exception as e:
            log("erreur : %s" % e)
            r = {"id": None, "r": {"ok": False, "error": "SDK MOZA : %s" % e}, "st": core.status()}
        out.write(json.dumps(r, ensure_ascii=False) + "\n")
        out.flush()
    log("processus SDK : fin (%d messages recus)" % n)
    try:
        if core.dll and core.ready:
            core.dll.removeMozaSDK_C()
    except Exception:
        pass
    os._exit(0)


class Moza:
    """Meme interface qu'avant pour le serveur ; le SDK tourne dans le processus de travail."""
    def __init__(self, base):
        self.base = base
        self.dir = os.path.join(base, "moza_sdk")
        self.proc = None
        self.lock = threading.RLock()
        self.n = 0
        self.st = {"sdk": self.available(), "ready": False, "loaded": False, "error": "", "dir": self.dir}
        self.busy = False
        self.t_probe = 0.0

    def available(self):
        return os.path.isfile(os.path.join(self.dir, "MOZA_API_C.dll"))

    def _spawn(self):
        import subprocess
        import sys
        if self.proc and self.proc.poll() is None:
            return True
        if time.time() - getattr(self, "t_spawn", 0) < 15:
            self.st.update(error=self.st.get("error") or "SDK MOZA : processus arrêté, nouvel essai dans quelques secondes")
            return False
        self.t_spawn = time.time()
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--moza-worker", self.base]
        else:
            cmd = [sys.executable, os.path.abspath(__file__), "--moza-worker", self.base]
        try:
            with open(os.path.join(self.base, "moza_worker.log"), "a", encoding="utf-8") as f:
                f.write("%s lancement : %s\n" % (time.strftime("%H:%M:%S"), " ".join(cmd)))
        except Exception:
            pass
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         text=True, encoding="utf-8", bufsize=1,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        except Exception as e:
            self.st.update(error="SDK MOZA : processus impossible a lancer (%s)" % e, loaded=False, ready=False)
            return False

    def _call(self, op, arg=None, timeout=75):
        import json
        import queue
        with self.lock:
            if not self.available():
                self.st.update(sdk=False, error="SDK MOZA absent : copie MOZA_API_C.dll et MOZA_SDK.dll dans moza_sdk/")
                return {"ok": False, "error": self.st["error"]}
            if not self._spawn():
                return {"ok": False, "error": self.st["error"]}
            self.n += 1
            p = self.proc
            try:
                p.stdin.write(json.dumps({"id": self.n, "op": op, "arg": arg}) + "\n")
                p.stdin.flush()
            except Exception as e:
                self._kill()
                return {"ok": False, "error": "SDK MOZA : %s" % e}
            box = queue.Queue()
            threading.Thread(target=lambda: box.put(p.stdout.readline()), daemon=True).start()
            try:
                line = box.get(timeout=timeout)
            except queue.Empty:
                self._kill()
                self.st.update(ready=False, error="SDK MOZA : pas de réponse (processus relancé au prochain essai)")
                return {"ok": False, "error": self.st["error"]}
            if not line:
                self._kill()
                self.st.update(ready=False, loaded=False, error="SDK MOZA : le processus s'est arrêté")
                return {"ok": False, "error": self.st["error"]}
            j = json.loads(line)
            self.st = dict(j.get("st") or self.st)
            return j.get("r") or {}

    def _kill(self):
        p, self.proc = self.proc, None
        if p:
            try:
                p.kill()
            except Exception:
                pass

    def _bg(self, op):
        if self.busy:
            return
        self.busy = True

        def run():
            try:
                self._call(op)
            finally:
                self.busy = False
        threading.Thread(target=run, daemon=True).start()

    def start(self):
        r = self._call("start", timeout=60)
        return bool(self.st.get("loaded")) and r is not None

    def _wait_base(self, sec=60):
        """La base repond-elle ? (Pit House peut mettre ~45 s a repondre au SDK)"""
        if not self.st.get("loaded"):
            self.start()
        t0 = time.time()
        while time.time() - t0 < sec:
            self._call("probe", timeout=10)
            if self.st.get("ready") or not self.st.get("loaded"):
                break
            time.sleep(1.5)
        return bool(self.st.get("ready"))

    def status(self):
        """Non bloquant : lance le SDK en fond la 1re fois, puis verifie la base toutes les 3 s."""
        if self.available() and not self.busy:
            if not self.st.get("loaded"):
                self._bg("start")
            elif time.time() - self.t_probe > 3:
                self.t_probe = time.time()
                self._bg("probe")
        return dict(self.st, busy=self.busy)

    def read(self):
        if not self._wait_base():
            return {"ok": False, "error": self.st.get("error") or "SDK MOZA : base pas encore connectée"}
        return self._call("read", timeout=20)

    def apply(self, p):
        if not self._wait_base():
            return {"ok": False, "error": self.st.get("error") or "SDK MOZA : base pas encore connectée"}
        return self._call("apply", p, timeout=30)

    def reset(self):
        with self.lock:
            self._kill()
            self.st.update(ready=False, loaded=False)

    def pithouse_sdk(self):
        """Reconnecter : processus SDK neuf + Pit House relance (le SDK le lance lui-meme en mode SDK, « -m --sdk »)."""
        import subprocess
        with self.lock:
            self._kill()
            try:
                subprocess.run(["taskkill", "/IM", "MOZA Pit House.exe", "/F"], capture_output=True, timeout=10,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except Exception:
                pass
            time.sleep(2.5)
            self.st.update(ready=False, loaded=False, error="")
            self._wait_base(75)
        return dict(self.st, ok=bool(self.st.get("ready")))


if __name__ == "__main__":
    import sys
    if "--moza-worker" in sys.argv:
        worker_main(sys.argv[sys.argv.index("--moza-worker") + 1])
