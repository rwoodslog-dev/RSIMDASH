"""RSIM-TOOLS - Studio : projets de montage (plusieurs clips sur une timeline) et musiques.
Un projet = format de sortie + clips (coupes, volume, cadrage, transition avec le clip d'avant) + musiques + dashs/elements
places sur la timeline. L'export assemble tout en une commande ffmpeg (trim, xfade, acrossfade, amix) et pose
les dashs dessines par la page (images PNG envoyees comme pour l'export simple, voir exporter.py)."""
import json
import os
import re
import subprocess
import sys
import time

WIN = sys.platform == "win32"
NOWIN = 0x08000000 if WIN else 0
MUSIC_EXT = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus")
# transitions ffmpeg (xfade) proposees dans la page
TRANSITIONS = ["fade", "dissolve", "fadeblack", "fadewhite", "wipeleft", "wiperight", "wipeup", "wipedown", "slideleft", "slideright",
               "slideup", "slidedown", "circleopen", "circleclose", "radial", "pixelize", "smoothleft", "smoothright", "zoomin", "hblur"]


def safe_name(name, ext=""):
    base = re.sub(r"[^\w.\- ]+", "_", os.path.basename(name or "")).strip(" .") or "fichier"
    return base[:80] + ext


class Studio:
    def __init__(self, base, cap):
        self.cap = cap
        self.pdir = os.path.join(base, "projets")
        self.mdir = os.path.join(base, "musiques")
        os.makedirs(self.pdir, exist_ok=True)
        os.makedirs(self.mdir, exist_ok=True)
        self._audio = {}

    # ------------------------------------------------------------------ projets
    def projects(self):
        out = []
        for f in sorted(os.listdir(self.pdir)):
            if f.endswith(".json"):
                try:
                    with open(os.path.join(self.pdir, f), encoding="utf-8") as fh:
                        j = json.load(fh)
                    out.append({"id": j.get("id") or f[:-5], "name": j.get("name") or f[:-5], "clips": len(j.get("clips") or []),
                                "mtime": int(os.path.getmtime(os.path.join(self.pdir, f)))})
                except Exception:
                    pass
        return sorted(out, key=lambda x: -x["mtime"])

    def _ppath(self, pid):
        pid = re.sub(r"[^\w\-]", "_", str(pid or ""))
        return os.path.join(self.pdir, pid + ".json") if pid else None

    def project(self, pid):
        p = self._ppath(pid)
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def save(self, proj):
        proj = dict(proj or {})
        proj["id"] = re.sub(r"[^\w\-]", "_", str(proj.get("id") or "p%d" % int(time.time() * 1000)))
        proj["saved"] = int(time.time())
        tmp = self._ppath(proj["id"]) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(proj, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, self._ppath(proj["id"]))
        return {"ok": True, "id": proj["id"]}

    def delete(self, pid):
        p = self._ppath(pid)
        if p and os.path.isfile(p):
            os.remove(p)
            return {"ok": True}
        return {"ok": False}

    # ------------------------------------------------------------------ musiques (ou tout son a ajouter)
    def music(self):
        out = []
        for f in sorted(os.listdir(self.mdir)):
            if f.lower().endswith(MUSIC_EXT):
                p = os.path.join(self.mdir, f)
                out.append({"file": f, "size": os.path.getsize(p), "mtime": int(os.path.getmtime(p))})
        return out

    def music_path(self, name):
        n = os.path.basename(name or "")
        p = os.path.join(self.mdir, n)
        return p if n and os.path.isfile(p) else None

    def music_save(self, name, data):
        ext = os.path.splitext(name or "")[1].lower()
        if ext not in MUSIC_EXT:
            return {"ok": False, "error": "Format non pris en charge (mp3, wav, m4a, aac, ogg, flac, opus)"}
        fn = safe_name(os.path.splitext(name)[0], ext)
        with open(os.path.join(self.mdir, fn), "wb") as f:
            f.write(data)
        return {"ok": True, "file": fn}

    def music_delete(self, name):
        p = self.music_path(name)
        if p:
            os.remove(p)
            return {"ok": True}
        return {"ok": False}

    # ------------------------------------------------------------------ export
    def has_audio(self, path):
        if path not in self._audio:
            code, err = self.cap.run(["-i", path], 15)
            self._audio[path] = bool(re.search(r"Stream #\S+.*Audio:", err))
        return self._audio[path]

    @staticmethod
    def framing(i, c, ow, oh, mode):
        """Filtre d'un clip -> image ow x oh (meme calcul que l'apercu de la page)."""
        vw, vh = float(c.get("vw") or 1920), float(c.get("vh") or 1080)
        ev = lambda v: max(2, int(round(v / 2.0)) * 2)
        zoom = max(1.0, min(4.0, float(c.get("zoom") or 1)))
        pan = max(0.0, min(1.0, float(c.get("pan") if c.get("pan") is not None else 0.5)))
        pany = max(0.0, min(1.0, float(c.get("panY") if c.get("panY") is not None else 0.5)))
        fit = c.get("fit") or ("fit" if mode == "fit" else "crop" if mode == "crop" else "contain")
        if fit == "contain" and zoom == 1:          # format original : image entiere, bandes noires si besoin
            return "scale=%d:%d:force_original_aspect_ratio=decrease:flags=lanczos,pad=%d:%d:(ow-iw)/2:(oh-ih)/2,setsar=1" % (ow, oh, ow, oh), None
        if fit in ("crop", "contain"):
            # agrandie (zoom), on garde la zone choisie (cadrage), bandes noires si elle ne remplit pas tout
            s = max(ow / vw, oh / vh) * zoom if fit == "crop" else min(ow / vw, oh / vh) * zoom
            sw, sh = ev(vw * s), ev(vh * s)
            cw, ch = min(sw, ow), min(sh, oh)
            x, y = int(round((sw - cw) * pan)), int(round((sh - ch) * pany))
            return "scale=%d:%d:flags=lanczos,crop=%d:%d:%d:%d,pad=%d:%d:(ow-iw)/2:(oh-ih)/2,setsar=1" % (sw, sh, cw, ch, x, y, ow, oh), None
        fw = ev(min(ow * zoom, ow * 4))
        fh = ev(vh * fw / vw)
        fy = int(round((oh - fh) * pany))
        return None, ("split[a{i}][b{i}];[a{i}]scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,gblur=sigma=28,eq=brightness=-0.08[bg{i}];"
                      "[b{i}]scale=%d:%d:flags=lanczos[fg{i}];[bg{i}][fg{i}]overlay=%d:%d,setsar=1" % (ow, oh, ow, oh, fw, fh, (ow - fw) // 2, fy)).replace("{i}", str(i))

    def build(self, proj, ov=None):
        """-> (entrees ffmpeg, filtre, duree totale, ow, oh, fps). ov = {x, y} : zone des dashs (PNG par la page) ou None."""
        f = proj.get("fmt") or {}
        mode = f.get("mode") or "orig"
        ow, oh = (1080, 1920) if mode in ("crop", "fit") else (int(f.get("ow") or 1920), int(f.get("oh") or 1080))
        ow, oh = ow // 2 * 2, oh // 2 * 2
        fps = max(24, min(240, int(f.get("fps") or 60)))
        clips = [c for c in (proj.get("clips") or []) if float(c.get("out", 0)) - float(c.get("in", 0)) > 0.05]
        if not clips:
            raise ValueError("Aucun clip dans le projet")
        ins, fc, k = [], [], 0
        lens = []
        for i, c in enumerate(clips):
            src = self.cap.safe(c.get("file"))
            if not src or not os.path.isfile(src):
                raise ValueError("Vidéo introuvable : %s" % c.get("file"))
            a, b = float(c["in"]), float(c["out"])
            ins += ["-hwaccel", "auto", "-i", src]           # decodage par la carte graphique (HEVC du telephone...)
            chain, fitc = self.framing(i, c, ow, oh, mode)
            pre = "[%d:v]trim=start=%.3f:end=%.3f,setpts=PTS-STARTPTS,fps=%d" % (k, a, b, fps)
            if chain:
                fc.append(pre + "," + chain + ",format=yuv420p,settb=AVTB[v%d]" % i)
            else:
                fc.append(pre + "," + fitc + ",format=yuv420p,settb=AVTB[v%d]" % i)
            vol = max(0.0, float(c.get("vol") if c.get("vol") is not None else 1))
            if self.has_audio(src) and vol > 0:
                fc.append("[%d:a]atrim=start=%.3f:end=%.3f,asetpts=PTS-STARTPTS,aformat=sample_rates=48000:channel_layouts=stereo,volume=%.3f[a%d]" % (k, a, b, vol, i))
            else:
                fc.append("anullsrc=r=48000:cl=stereo,atrim=duration=%.3f[a%d]" % (b - a, i))
            lens.append(b - a)
            k += 1
        cv, ca, total = "v0", "a0", lens[0]
        for i in range(1, len(clips)):
            t = clips[i].get("trans") or {}
            typ = t.get("type") if t.get("type") in TRANSITIONS else None
            d = min(float(t.get("dur") or 0.5), lens[i - 1] * 0.9, lens[i] * 0.9) if typ else 0
            if typ and d >= 0.05:
                fc.append("[%s][v%d]xfade=transition=%s:duration=%.3f:offset=%.3f[vx%d]" % (cv, i, typ, d, max(0, total - d), i))
                fc.append("[%s][a%d]acrossfade=d=%.3f[ax%d]" % (ca, i, d, i))
                total += lens[i] - d
            else:
                fc.append("[%s][v%d]concat=n=2:v=1:a=0[vx%d]" % (cv, i, i))
                fc.append("[%s][a%d]concat=n=2:v=0:a=1[ax%d]" % (ca, i, i))
                total += lens[i]
            cv, ca = "vx%d" % i, "ax%d" % i
        mix = ["[%s]" % ca]
        tracks = []                                          # son du jeu (+ micro) enregistres avec la telemetrie (piste Telemetrie + son)
        for m in proj.get("teles") or []:
            tracks.append(dict(m, _f=m.get("audio"), _v=m.get("vol")))
            if m.get("mic"):
                tracks.append(dict(m, _f=m.get("mic"), _v=m.get("micVol")))
        for j, m in enumerate(tracks):
            mp = self.cap.safe(m.get("_f")) if m.get("_f") else None
            vol = max(0.0, float(m.get("_v") if m.get("_v") is not None else 1))
            if not mp or not os.path.isfile(mp) or vol <= 0:
                continue
            a, b = float(m.get("in") or 0), float(m.get("out") or 0)
            st = float(m.get("start") or 0)
            if b - a <= 0.05 or st >= total:
                continue
            b = min(b, a + (total - st))
            ins += ["-i", mp]
            ms = int(round(st * 1000))
            fc.append("[%d:a]atrim=start=%.3f:end=%.3f,asetpts=PTS-STARTPTS,aformat=sample_rates=48000:channel_layouts=stereo,volume=%.3f,adelay=%d|%d[te%d]" % (
                k, a, b, vol, ms, ms, j))
            mix.append("[te%d]" % j)
            k += 1
        for j, m in enumerate(proj.get("music") or []):
            mp = self.music_path(m.get("file"))
            if not mp:
                continue
            a, b = float(m.get("in") or 0), float(m.get("out") or 0)
            st = float(m.get("start") or 0)
            if b - a <= 0.05 or st >= total:
                continue
            b = min(b, a + (total - st))
            ln = b - a
            fi, fo = max(0.0, float(m.get("fadeIn") or 0)), max(0.0, float(m.get("fadeOut") or 0))
            ins += ["-i", mp]
            ch = "[%d:a]atrim=start=%.3f:end=%.3f,asetpts=PTS-STARTPTS,aformat=sample_rates=48000:channel_layouts=stereo,volume=%.3f" % (
                k, a, b, max(0.0, float(m.get("vol") if m.get("vol") is not None else 1)))
            if fi > 0:
                ch += ",afade=t=in:st=0:d=%.3f" % min(fi, ln)
            if fo > 0:
                ch += ",afade=t=out:st=%.3f:d=%.3f" % (max(0, ln - fo), min(fo, ln))
            ms = int(round(st * 1000))
            ch += ",adelay=%d|%d[mu%d]" % (ms, ms, j)
            fc.append(ch)
            mix.append("[mu%d]" % j)
            k += 1
        if len(mix) > 1:
            fc.append("".join(mix) + "amix=inputs=%d:duration=first:normalize=0:dropout_transition=0[aout]" % len(mix))
        else:
            fc.append("[%s]anull[aout]" % ca)
        if ov:
            fc.append("[%s][%d:v]overlay=%d:%d:eof_action=pass:format=auto[vout]" % (cv, k, int(ov.get("x") or 0), int(ov.get("y") or 0)))
        else:
            fc.append("[%s]null[vout]" % cv)
        return ins, ";\n".join(fc), round(total, 3), ow, oh, fps

    def duration(self, proj):
        try:
            return self.build(proj)[2]
        except Exception:
            return 0
