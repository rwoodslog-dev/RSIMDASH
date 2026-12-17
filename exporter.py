"""RSIM-TOOLS - export d'une video avec les dashs incrustes (hors temps reel, qualite native).
La page Montage dessine chaque image d'overlay (dashs RSIM avec les vraies valeurs du moment) et l'envoie ici en PNG ;
ffmpeg la pose sur la video d'origine (meme resolution, meme fps, son copie) et encode en AMD AMF (repli x264).
Seule la zone des dashs est envoyee (rectangle qui les contient tous) : beaucoup moins de donnees qu'une image entiere.
Formats : original (meme taille que la video) ou TikTok 9:16 (1080x1920) en recadrage (choix de la zone + zoom)
ou image entiere sur fond flou."""
import json
import os
import re
import subprocess
import sys
import threading
import time

WIN = sys.platform == "win32"
NOWIN = 0x08000000 if WIN else 0


class Exporter:
    def __init__(self, cap):
        self.cap = cap
        self.job = None
        self.lock = threading.Lock()
        self.last = None

    def encoder(self):
        ok = self.cap.probe_cache or []
        if any(p.endswith("amf") or p.endswith("amfrgb") for p in ok):
            # qualite constante elevee (QP 18) : pas de perte visible par rapport a la video d'origine
            return ["-c:v", "h264_amf", "-usage", "transcoding", "-quality", "balanced", "-rc", "cqp",
                    "-qp_i", "18", "-qp_p", "18", "-bf", "0", "-pix_fmt", "nv12"], "AMD AMF"
        if any(p.endswith("nvenc") for p in ok):
            return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "constqp", "-qp", "18"], "NVENC"
        return ["-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p"], "x264"

    @staticmethod
    def base_filter(fmt, vw, vh):
        """Image de fond de l'export (avant les dashs) -> (filtre ffmpeg, largeur, hauteur)."""
        mode = (fmt or {}).get("mode") or "orig"
        if mode == "orig" or not vw or not vh:
            return "[0:v]null[base]", vw, vh
        ow, oh = int(fmt.get("ow") or 1080), int(fmt.get("oh") or 1920)
        zoom = max(1.0, min(4.0, float(fmt.get("zoom") or 1)))
        pan = max(0.0, min(1.0, float(fmt.get("pan") if fmt.get("pan") is not None else 0.5)))
        pany = max(0.0, min(1.0, float(fmt.get("panY") if fmt.get("panY") is not None else 0.5)))
        ev = lambda v: max(2, int(round(v / 2.0)) * 2)
        if mode == "crop":                    # recadrage : la video remplit tout l'ecran 9:16
            s = max(ow / float(vw), oh / float(vh)) * zoom
            sw, sh = ev(vw * s), ev(vh * s)
            x, y = int(round((sw - ow) * pan)), int(round((sh - oh) * pany))
            return "[0:v]scale=%d:%d:flags=lanczos,crop=%d:%d:%d:%d,setsar=1[base]" % (sw, sh, ow, oh, x, y), ow, oh
        # fit : video entiere au milieu, fond = meme video agrandie et floutee
        fw = ev(min(ow * zoom, ow * 4))
        fh = ev(vh * fw / float(vw))
        fx, fy = (ow - fw) // 2, int(round((oh - fh) * pany))
        return ("[0:v]split[va][vb];[va]scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,gblur=sigma=28,eq=brightness=-0.08[bg];"
                "[vb]scale=%d:%d:flags=lanczos[fg];[bg][fg]overlay=%d:%d,setsar=1[base]" % (ow, oh, ow, oh, fw, fh, fx, fy)), ow, oh

    def start(self, d):
        """d = {file, fps, x, y, w, h, frames, name, layout, fmt: {mode: orig|crop|fit, ow, oh, pan, panY, zoom}, vw, vh}"""
        with self.lock:
            if self.job:
                return {"ok": False, "error": "Un export est déjà en cours"}
            src = self.cap.safe(d.get("file"))
            if not src or not os.path.isfile(src) or not self.cap.ffmpeg:
                return {"ok": False, "error": "Vidéo introuvable" if self.cap.ffmpeg else "ffmpeg introuvable"}
            fps = max(1.0, float(d.get("fps") or 60))
            x, y = int(d.get("x") or 0), int(d.get("y") or 0)
            base = os.path.splitext(os.path.basename(src))[0]
            fmt = d.get("fmt") or {}
            bf, ow, oh = self.base_filter(fmt, int(d.get("vw") or 0), int(d.get("vh") or 0))
            tag = "tiktok" if fmt.get("mode") in ("crop", "fit") else "overlay"
            out = os.path.join(self.cap.folder, "%s_%s_%s.mp4" % (base, tag, time.strftime("%H%M%S")))
            enc, enc_name = self.encoder()
            if int(d.get("w") or 0) > 0:
                fc = bf + ";[base][1:v]overlay=%d:%d:eof_action=pass:format=auto[v]" % (x, y)
                ins = ["-f", "image2pipe", "-framerate", "%.3f" % fps, "-c:v", "png", "-i", "pipe:0"]
            else:                                 # pas de dash : juste le recadrage
                fc, ins = bf.replace("[base]", "[v]"), []
            cmd = [self.cap.ffmpeg, "-hide_banner", "-y", "-loglevel", "error", "-stats", "-stats_period", "0.5",
                   "-i", src] + ins + ["-filter_complex", fc,
                   "-map", "[v]", "-map", "0:a?", "-c:a", "copy"] + enc + ["-movflags", "+faststart", out]
            print("  > Export :", " ".join(cmd[1:]))
            try:
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NOWIN)
            except Exception as e:
                return {"ok": False, "error": str(e)}
            self.job = {"id": str(int(time.time() * 1000)), "proc": proc, "nopipe": not ins, "out": out, "src": src, "n": 0, "frames": int(d.get("frames") or 0),
                        "t0": time.time(), "err": [], "enc": enc_name, "layout": d.get("layout") or []}
            threading.Thread(target=self._read_err, args=(self.job,), daemon=True).start()
            return {"ok": True, "id": self.job["id"], "enc": enc_name, "out": os.path.basename(out), "ow": ow, "oh": oh}

    def _fc_opt(self):
        """Filtre lu depuis un fichier : « -/filter_complex » depuis ffmpeg 7 (l'ancien -filter_complex_script a disparu en 8)."""
        if getattr(self, "_fco", None) is None:
            self._fco = "-filter_complex_script"
            try:
                out = subprocess.run([self.cap.ffmpeg, "-hide_banner", "-version"], capture_output=True, timeout=15, creationflags=NOWIN).stdout.decode("utf-8", "replace")
                m = re.search(r"ffmpeg version (?:n)?(\d+)\.", out)
                if not m or int(m[1]) >= 7:              # version 7+ ou build « git » (N-xxxx) : nouvelle syntaxe
                    self._fco = "-/filter_complex"
            except Exception:
                pass
        return self._fco

    def start_project(self, studio, d):
        """Export d'un projet du Studio. d = {project, x, y, w, h, frames} (w > 0 : la page envoie les images des dashs)."""
        with self.lock:
            if self.job:
                return {"ok": False, "error": "Un export est déjà en cours"}
            if not self.cap.ffmpeg:
                return {"ok": False, "error": "ffmpeg introuvable"}
            proj = d.get("project") or {}
            ov = {"x": int(d.get("x") or 0), "y": int(d.get("y") or 0)} if int(d.get("w") or 0) > 0 else None
            try:
                ins, fc, total, ow, oh, fps = studio.build(proj, ov)
            except Exception as e:
                return {"ok": False, "error": str(e)}
            name = re.sub(r"[^\w\-]+", "-", str(proj.get("name") or "projet")).strip("-")[:40] or "projet"
            out = os.path.join(self.cap.folder, "%s_studio_%s.mp4" % (time.strftime("%Y-%m-%d_%H-%M-%S"), name))
            script = out + ".filtre.txt"
            with open(script, "w", encoding="utf-8") as f:
                f.write(fc)
            enc, enc_name = self.encoder()
            dfps = float(d.get("dfps") or fps)                  # images des dashs (30 i/s max), repetees sur la video
            pipe = ["-f", "image2pipe", "-framerate", "%.3f" % dfps, "-c:v", "png", "-i", "pipe:0"] if ov else []
            cmd = [self.cap.ffmpeg, "-hide_banner", "-y", "-loglevel", "error", "-stats", "-stats_period", "0.5"] + ins + pipe + \
                  [self._fc_opt(), script, "-map", "[vout]", "-map", "[aout]"] + enc + \
                  ["-c:a", "aac", "-b:a", "192k", "-r", str(fps), "-t", "%.3f" % total, "-movflags", "+faststart", out]
            print("  > Export Studio :", " ".join(cmd[1:]))
            try:
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NOWIN)
            except Exception as e:
                return {"ok": False, "error": str(e)}
            first = (proj.get("clips") or [{}])[0]
            self.job = {"id": str(int(time.time() * 1000)), "proc": proc, "nopipe": not ov, "out": out, "src": self.cap.safe(first.get("file")) or "",
                        "n": 0, "frames": int(d.get("frames") or 0), "t0": time.time(), "err": [], "enc": enc_name, "layout": [], "script": script,
                        "studio": {"name": proj.get("name"), "id": proj.get("id")}}
            threading.Thread(target=self._read_err, args=(self.job,), daemon=True).start()
            return {"ok": True, "id": self.job["id"], "enc": enc_name, "out": os.path.basename(out), "ow": ow, "oh": oh, "fps": fps, "total": total}

    def _read_err(self, job):
        for line in iter(job["proc"].stderr.readline, b""):
            t = line.decode("utf-8", "replace").strip()
            if t and "frame=" not in t:
                job["err"] = (job["err"] + [t])[-10:]

    def frame(self, jid, data):
        job = self.job
        if not job or job["id"] != jid:
            return {"ok": False, "error": "Pas d'export en cours"}
        try:
            job["proc"].stdin.write(data)
            job["n"] += 1
            return {"ok": True, "n": job["n"]}
        except Exception as e:
            return {"ok": False, "error": "ffmpeg s'est arrêté : %s" % (" / ".join(job["err"][-2:]) or e)}

    def end(self, jid, cancel=False):
        with self.lock:
            job = self.job
            if not job or job["id"] != jid:
                return {"ok": False, "error": "Pas d'export en cours"}
            self.job = None
        try:
            job["proc"].stdin.close()
        except Exception:
            pass
        if cancel:
            job["proc"].kill()
            if job.get("script"):
                try:
                    os.remove(job["script"])
                except OSError:
                    pass
            try:
                os.remove(job["out"])
            except OSError:
                pass
            return {"ok": True, "cancel": True}
        try:
            job["proc"].wait(600)
        except Exception:
            job["proc"].kill()
        if job.get("script"):
            try:
                os.remove(job["script"])
            except OSError:
                pass
        ok = job["proc"].returncode == 0 and os.path.isfile(job["out"])
        if not ok:
            return {"ok": False, "error": "Export raté : " + (" / ".join(job["err"][-3:]) or "code %s" % job["proc"].returncode)}
        base = os.path.splitext(job["out"])[0]
        try:
            with open(os.path.splitext(job["src"])[0] + ".json", encoding="utf-8") as f:
                info = json.load(f)
        except Exception:
            info = {}
        info.update(kind="montage", file=os.path.basename(job["out"]), source=os.path.basename(job["src"]), layout=job["layout"], tele=[])
        if job.get("studio"):
            info.update(car=job["studio"].get("name") or info.get("car"), project=job["studio"].get("id"), layoutTT=[], fmt=None)
        with open(base + ".json", "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, separators=(",", ":"))
        self.cap.run(["-y", "-loglevel", "error", "-ss", "1", "-i", job["out"], "-frames:v", "1", "-vf", "scale=480:-2", base + ".jpg"], 30)
        self.last = {"file": os.path.basename(job["out"]), "sec": round(time.time() - job["t0"], 1), "frames": job["n"], "enc": job["enc"]}
        print("  > Export termine : %s (%d images, %.0f s)" % (self.last["file"], job["n"], self.last["sec"]))
        return dict(self.last, ok=True)

    def status(self):
        j = self.job
        if not j:
            return {"on": False, "last": self.last}
        return {"on": True, "id": j["id"], "n": j["n"], "frames": j["frames"], "sec": round(time.time() - j["t0"], 1), "enc": j["enc"], "err": j["err"][-3:]}
