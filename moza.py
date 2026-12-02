"""RSIM - pilotage direct de la base Moza (R5/R9/R12/R16/R21...) par son port serie USB.
Protocole Moza (retro-ingenierie du projet libre Boxflat) :
  trame = 0x7E, longueur (id + valeur), groupe (40 lecture / 41 ecriture), appareil (19 = base), id commande, valeur (big-endian), checksum
  checksum = (13 + somme des octets) % 256 ; la base repond groupe + 0x80, appareil 0x31.
Le port COM est exclusif sous Windows : Pit House doit etre FERME pendant la lecture / l'ecriture.
On ouvre le port juste le temps de l'operation, puis on le libere."""
import subprocess
import sys
import threading
import time

VID = 0x346E
START, MAGIC, BASE = 0x7E, 13, 19
READ, WRITE = 40, 41

# cle RSIM -> (ids commande, valeur RSIM -> brute, brute -> valeur RSIM)
CMDS = {
    "angle":     ([1],  lambda v: int(v) // 2,       lambda r: r * 2),
    "gameFfb":   ([2],  lambda v: int(v) * 10,       lambda r: round(r / 10)),
    "maxTorque": ([18], lambda v: int(v),            lambda r: r),
    "maxSpeed":  ([10], lambda v: int(v) * 10,       lambda r: round(r / 10)),
    "damper":    ([7],  lambda v: int(v) * 10,       lambda r: round(r / 10)),
    "friction":  ([8],  lambda v: int(v) * 10,       lambda r: round(r / 10)),
    "spring":    ([9],  lambda v: int(v) * 10,       lambda r: round(r / 10)),
    "inertia":   ([4],  lambda v: int(v) * 10,       lambda r: round(r / 10)),
    "speedDamp": ([25], lambda v: int(v),            lambda r: r),
    "roadSens":  ([12], lambda v: int(v) * 4 + 10,   lambda r: round((r - 10) / 4)),
}
EQ_IDS = [14, 15, 16, 17, 20, 44]                 # 10 / 15 / 25 / 40 / 60 / 100 Hz, en % (0-400)
LIMITS = {"angle": (90, 2700), "gameFfb": (0, 100), "maxTorque": (50, 100), "maxSpeed": (0, 200), "damper": (0, 100),
          "friction": (0, 100), "spring": (0, 100), "inertia": (100, 500), "speedDamp": (0, 100), "roadSens": (0, 10)}

_serial = None


def _lib():
    """pyserial : installe tout seul au premier usage (sauf dans l'exe, ou il est deja embarque)."""
    global _serial
    if _serial:
        return _serial
    try:
        import serial
        import serial.tools.list_ports  # noqa: F401
    except ImportError:
        if getattr(sys, "frozen", False):
            raise RuntimeError("pyserial absent de l'exe : refais build_exe.bat")
        print("  > Installation de pyserial (liaison directe Moza)...")
        subprocess.call([sys.executable, "-m", "pip", "install", "--quiet", "pyserial"])
        import serial
        import serial.tools.list_ports  # noqa: F401
    _serial = serial
    return serial


def frame(group, ids, raw=None, size=2):
    body = bytes([group, BASE]) + bytes(ids) + (int(raw or 0) & 0xFFFF).to_bytes(size, "big")
    msg = bytes([START, len(ids) + size]) + body
    return msg + bytes([(MAGIC + sum(msg)) % 256])


def parse(buf):
    """-> {(groupe, (ids...)): valeur} pour toutes les reponses completes de la base."""
    out, i = {}, 0
    while i < len(buf) - 4:
        if buf[i] != START:
            i += 1
            continue
        n = buf[i + 1]
        end = i + 5 + n
        if n < 2 or n > 16 or end > len(buf):
            i += 1
            continue
        fr = buf[i:end]
        if (MAGIC + sum(fr[:-1])) % 256 != fr[-1] or fr[3] != 0x31:
            i += 1
            continue
        grp, payload = fr[2] & 0x7F, fr[4:-1]
        for ids, *_ in list(CMDS.values()) + [([e],) for e in EQ_IDS]:
            k = len(ids)
            if list(payload[:k]) == ids and len(payload) - k == 2:
                out[(grp, tuple(ids))] = int.from_bytes(payload[k:], "big")
                break
        i = end
    return out


class MozaBase:
    def __init__(self):
        self.lock = threading.Lock()
        self.port = None
        self.error = None
        self.last = {}

    def ports(self):
        s = _lib()
        return [p.device for p in s.tools.list_ports.comports() if p.vid == VID]

    def _talk(self, msgs, wait=0.6):
        s = _lib()
        ports = ([self.port] if self.port else []) + [p for p in self.ports() if p != self.port]
        if not ports:
            raise RuntimeError("Base Moza introuvable (USB branché ? base allumée ?)")
        last_err = None
        for dev in ports:
            try:
                with s.Serial(dev, 115200, timeout=0.05, write_timeout=0.5) as ser:
                    ser.reset_input_buffer()
                    for m in msgs:
                        ser.write(m)
                        time.sleep(0.004)
                    buf, t0 = bytearray(), time.time()
                    while time.time() - t0 < wait:
                        buf += ser.read(512)
                    res = parse(bytes(buf))
                    if res or not msgs:
                        self.port, self.error = dev, None
                        return res
            except Exception as e:     # port occupe = Pit House ouvert
                last_err = e
        msg = str(last_err or "pas de réponse")
        if "denied" in msg.lower() or "access" in msg.lower() or "PermissionError" in msg:
            msg = "Port occupé : ferme MOZA Pit House puis réessaie"
        raise RuntimeError(msg)

    def read(self):
        with self.lock:
            try:
                msgs = [frame(READ, ids) for ids, *_ in CMDS.values()] + [frame(READ, [e]) for e in EQ_IDS]
                res = self._talk(msgs)
                base = {k: fr(res[(READ, tuple(ids))]) for k, (ids, to, fr) in CMDS.items() if (READ, tuple(ids)) in res}
                eq = [res.get((READ, (e,))) for e in EQ_IDS]
                self.last = {"base": base, "eq": eq, "at": int(time.time())}
                return dict(self.last, ok=True, port=self.port)
            except Exception as e:
                self.error = str(e)
                return {"ok": False, "error": self.error}

    def write(self, base=None, eq=None):
        with self.lock:
            try:
                msgs, sent = [], {}
                for k, v in (base or {}).items():
                    if k not in CMDS or v is None:
                        continue
                    lo, hi = LIMITS[k]
                    v = max(lo, min(hi, int(round(float(v)))))
                    ids, to, _ = CMDS[k]
                    msgs.append(frame(WRITE, ids, to(v)))
                    if k == "angle":
                        msgs.append(frame(WRITE, [23], to(v)))      # max-angle (butee logicielle) = meme valeur
                    sent[k] = v
                if base and "roadSens" in sent:
                    # la sensibilite route recharge un preset d'egaliseur dans la base : on renvoie l'EQ apres
                    msgs.sort(key=lambda m: 0 if m[4] == 12 else 1)
                for i, v in enumerate(eq or []):
                    if v is not None:
                        msgs.append(frame(WRITE, [EQ_IDS[i]], max(0, min(400, int(v)))))
                if not msgs:
                    return {"ok": True, "sent": {}}
                res = self._talk(msgs, wait=0.5)
                ok = sum(1 for (g, _) in res if g == WRITE)
                return {"ok": ok > 0, "sent": sent, "eq": eq, "acks": ok, "total": len(msgs), "port": self.port,
                        "error": None if ok else "La base n'a pas répondu"}
            except Exception as e:
                self.error = str(e)
                return {"ok": False, "error": self.error}

    def status(self):
        try:
            ports = self.ports()
        except Exception as e:
            return {"ok": False, "error": str(e), "ports": []}
        return {"ok": bool(ports), "ports": ports, "port": self.port, "error": self.error, "last": self.last}


if __name__ == "__main__":          # test : python moza.py
    m = MozaBase()
    print(m.status())
    print(m.read())
