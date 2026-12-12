"""RSIM-TOOLS - appli PC : FFB MOZA, graphismes des jeux, Assetto Corsa, montage video.
Lance le serveur local (127.0.0.1:8891) et l'affiche dans sa propre fenetre (pywebview / WebView2).
Overlay FFB en jeu : fenetre transparente par-dessus le jeu (reprise de RSIM Dash d125), invisible dans les videos.
Les .py et le dossier web poses a cote de l'exe passent avant ceux integres : une mise a jour = remplacer les fichiers."""
import os
import sys
import threading
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
os.chdir(BASE)
sys.path.insert(0, BASE)

LOG = open(os.path.join(BASE, "rsim_tools.log"), "a", encoding="utf-8", buffering=1)
if sys.stdout is None or getattr(sys, "frozen", False):
    sys.stdout = sys.stderr = LOG

PORT = 8891
URL = "http://127.0.0.1:%d/index.html" % PORT
TITLE = "RSIM-TOOLS"


def running():
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/api/ping" % PORT, timeout=0.6).read(1)
        return True
    except Exception:
        return False


def win_icon(title):
    try:
        import ctypes
        u = ctypes.windll.user32
        ico = os.path.join(BASE, "rsim.ico")
        if not os.path.isfile(ico):
            return
        big = u.LoadImageW(None, ico, 1, 256, 256, 0x10)
        small = u.LoadImageW(None, ico, 1, 32, 32, 0x10)
        for _ in range(60):
            h = u.FindWindowW(None, title)
            if h:
                u.SendMessageW(h, 0x80, 1, big)
                u.SendMessageW(h, 0x80, 0, small)
                return
            time.sleep(0.1)
    except Exception:
        pass


def main():
    if "--moza-worker" in sys.argv:        # processus SDK MOZA (lance par moza.py, sans fenetre)
        import moza
        moza.worker_main(sys.argv[sys.argv.index("--moza-worker") + 1])
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("RSIM.Tools")
    except Exception:
        pass
    import server                          # import explicite = PyInstaller embarque tout
    import acsuite, capture, devices, exporter, inputs, moza, optimize, pithouse, rigs, telelink, telemetry  # noqa: F401
    deja = running()
    try:
        import webview
    except ImportError:                    # pywebview absent : serveur + navigateur
        if not deja:
            st, _ = server.start(PORT)
        import webbrowser
        webbrowser.open(URL)
        if not deja:
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                st.shutdown()
        return
    if deja:                               # deja lance : on ouvre juste une fenetre de plus
        webview.create_window(TITLE, URL, width=1360, height=880, background_color="#0E0F12")
        webview.start()
        return
    st, _ = server.start(PORT)
    win = webview.create_window(TITLE, URL, width=1360, height=880, min_size=(900, 600), background_color="#0E0F12")

    # ------------------------------------------------------------------ overlay FFB en jeu (ffb.html?ov)
    FO = {"w": None, "cfg": {}}
    SOFF = -31000                          # hors ecran (show/hide casse la transparence de WebView2)

    def ov_place(c, w, h):
        try:
            sc = webview.screens[0]
            sw, sh = sc.width, sc.height
        except Exception:
            sw, sh = 1920, 1080
        if c.get("pos") == "custom" and c.get("x") is not None:
            x, y = int(c["x"]), int(c["y"])
            try:
                vis = any(s_.x - w + 60 <= x <= s_.x + s_.width - 60 and s_.y - 20 <= y <= s_.y + s_.height - 60 for s_ in webview.screens)
            except Exception:
                vis = -w + 60 <= x <= sw - 60 and -20 <= y <= sh - 60
            if vis:
                return x, y
        return {"top": ((sw - w) // 2, 40), "bottom": ((sw - w) // 2, sh - h - 90), "left": (30, (sh - h) // 3),
                "right": (sw - w - 30, (sh - h) // 3), "topleft": (30, 40), "topright": (sw - w - 30, 40)}.get(c.get("pos"), (sw - w - 30, 40))

    def ov_clickthrough(title, on):        # verrouillee = les clics traversent vers le jeu ; deverrouillee = on peut la deplacer
        try:
            import ctypes
            u = ctypes.windll.user32
            for _ in range(50):
                h = u.FindWindowW(None, title)
                if h:
                    ex = u.GetWindowLongW(h, -20) | 0x80000 | 0x80 | 0x8
                    ex = ex | 0x20 if on else ex & ~0x20
                    u.SetWindowLongW(h, -20, ex)
                    u.SetWindowPos(h, -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)
                    return
                time.sleep(0.1)
        except Exception:
            pass

    def ffb_moved(x, y):
        try:
            if not FO["cfg"].get("locked") and x > -10000 and y > -10000:
                st.ffb_set({"pos": "custom", "x": x, "y": y}, quiet=True)
        except Exception:
            pass

    def ffbov(c):
        old, FO["cfg"] = FO["cfg"], c
        w = FO["w"]
        if not c.get("on"):
            if w:
                FO["w"] = None
                try:
                    w.destroy()
                except Exception:
                    pass
            return
        k = float(c.get("scale") or 1)
        ww, hh = int(360 * k), int(700 * k)
        x, y = ov_place(c, ww, hh)
        if not w:
            kw = dict(width=ww, height=hh, x=x, y=y, frameless=True, on_top=True, easy_drag=True, transparent=True,
                      background_color="#000000", resizable=False, focus=False)
            url = URL.rsplit("/", 1)[0] + "/ffb.html?ov=%s" % k
            try:
                w = webview.create_window("RSIM FFB", url, **kw)
            except TypeError:
                kw.pop("focus", None)
                w = webview.create_window("RSIM FFB", url, **kw)
            FO["w"] = w
            try:
                w.events.moved += ffb_moved
            except Exception:
                pass
            w.events.shown += lambda: threading.Thread(target=ov_clickthrough, args=("RSIM FFB", c.get("locked", True)), daemon=True).start()
            return
        try:
            if old.get("scale") != c.get("scale"):
                w.resize(ww, hh)
            if (old.get("pos"), old.get("scale")) != (c.get("pos"), c.get("scale")) and c.get("pos") != "custom":
                w.move(x, y)
        except Exception:
            pass
        if old.get("locked") != c.get("locked"):
            threading.Thread(target=ov_clickthrough, args=("RSIM FFB", c.get("locked", True)), daemon=True).start()
    server.APP["ffbov"] = ffbov

    def nocapture_loop():
        """L'overlay FFB reste visible pour toi mais n'apparait pas dans les videos (WDA_EXCLUDEFROMCAPTURE)."""
        try:
            import ctypes
            u = ctypes.windll.user32
        except Exception:
            return
        done = {}
        while True:
            try:
                hide = bool(st.cap.cfg.get("hideOverlays", True))
                h = u.FindWindowW(None, "RSIM FFB")
                if h and done.get(h) != hide:
                    u.SetWindowDisplayAffinity(h, 0x11 if hide else 0)
                    done[h] = hide
            except Exception:
                pass
            time.sleep(2)

    def ov_start():
        time.sleep(1.5)
        if st.ffbs.get("on"):
            ffbov(dict(st.ffbs))

    def fin():                             # fenetre fermee : video en cours sauvee, ffmpeg ferme
        try:
            st.shutdown()
        except Exception:
            pass
        LOG.flush()
        os._exit(0)

    win.events.closed += fin
    win.events.shown += lambda: threading.Thread(target=win_icon, args=(TITLE,), daemon=True).start()
    threading.Thread(target=nocapture_loop, daemon=True).start()
    threading.Thread(target=ov_start, daemon=True).start()
    webview.start(private_mode=False)


if __name__ == "__main__":
    main()
