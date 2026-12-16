"""Eigener YouTube-Music-Player: ein Chrome-Fenster, das der Server selbst startet.

Warum: Ist der Mac gesperrt oder der Bildschirm aus, gelten alle Browserfenster als
unsichtbar. Chrome startet Musik in unsichtbaren Tabs dann nicht und drosselt die Seite.
Dieser Player wird mit Schaltern gestartet, die genau das abschalten, und der Server
steuert ihn direkt ueber das Chrome-DevTools-Protokoll (kein AppleScript, keine
"JavaScript von Apple Events"-Erlaubnis noetig).

Der Player hat ein eigenes Profil (Ordner .player-profile): Dort meldest du dich einmal
bei YouTube Music an. Dein normaler Chrome bleibt davon unberuehrt.
"""
import itertools
import json
import os
import subprocess
import threading
import time
from urllib.request import urlopen

import simple_websocket

HOST = "music.youtube.com"
PORT = int(os.environ.get("STREAMDECK_PLAYER_PORT", "9333"))
CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]
# Schalter gegen Drosseln und Anhalten im Hintergrund bzw. bei gesperrtem Bildschirm
FLAGS = [
    "--autoplay-policy=no-user-gesture-required",
    "--disable-background-media-suspend",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
    "--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling",
    "--no-first-run",
    "--no-default-browser-check",
    "--window-size=1000,760",
]


class PlayerError(RuntimeError):
    pass


def find_chrome(candidates=None):
    env = os.environ.get("STREAMDECK_CHROME")
    for p in ([env] if env else []) + (candidates or CANDIDATES):
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


class Player:
    def __init__(self, base_dir, log=print, port=PORT, chrome=None):
        self.profile = os.path.join(base_dir, ".player-profile")
        self.log = log
        self.port = port
        self.chrome = chrome or find_chrome()
        self.proc = None
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    # ------------------------------------------------------------ Start
    def available(self):
        return bool(self.chrome)

    def _targets(self):
        with urlopen("http://127.0.0.1:%d/json" % self.port, timeout=2) as r:
            return json.loads(r.read().decode())

    def running(self):
        try:
            self._targets()
            return True
        except Exception:  # noqa: BLE001
            return False

    def start(self, url="https://%s/" % HOST, debug=True):
        """Startet den Player (falls noetig) und wartet, bis er antwortet."""
        if debug and self.running():
            return
        if self.proc and self.proc.poll() is None:
            # Laeuft noch im Anmelde-Modus (ohne Steuerung): beenden, Anmeldung bleibt im Profil
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except Exception:  # noqa: BLE001
                self.proc.kill()
        if not self.chrome:
            raise PlayerError("Google Chrome ist nicht installiert (https://www.google.com/chrome).")
        os.makedirs(self.profile, exist_ok=True)
        args = [self.chrome, "--user-data-dir=" + self.profile] + FLAGS
        if debug:
            args.append("--remote-debugging-port=%d" % self.port)
        self.proc = subprocess.Popen(args + [url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
        self.log("Player gestartet" + ("" if debug else " (Anmelde-Modus)"))
        if not debug:
            return
        for _ in range(40):
            if self.running():
                return
            time.sleep(0.25)
        raise PlayerError("Der Player startet nicht.")

    def stop(self):
        try:
            self.call_browser("Browser.close", {})
        except Exception:  # noqa: BLE001
            pass
        if self.proc:
            try:
                self.proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                self.proc.kill()
            self.proc = None

    def login_mode(self):
        """Startet den Player ohne Steuerung neu, damit die Google-Anmeldung sicher klappt
        (Google lehnt Anmeldungen in ferngesteuerten Browsern manchmal ab)."""
        self.stop()
        time.sleep(1)
        self.start("https://accounts.google.com/ServiceLogin?continue=https://%s/" % HOST, debug=False)

    # ------------------------------------------------------------ Steuerung
    def _page(self):
        pages = [t for t in self._targets() if t.get("type") == "page"]
        for t in pages:
            if HOST in t.get("url", ""):
                return t
        return pages[0] if pages else None

    def _call(self, ws_url, method, params, timeout):
        with self._lock:
            ws = simple_websocket.Client(ws_url, max_message_size=64 * 1024 * 1024)
            try:
                mid = next(self._ids)
                ws.send(json.dumps({"id": mid, "method": method, "params": params}))
                end = time.time() + timeout
                while time.time() < end:
                    raw = ws.receive(timeout=max(0.1, end - time.time()))
                    if raw is None:
                        continue
                    msg = json.loads(raw)
                    if msg.get("id") == mid:
                        if "error" in msg:
                            raise PlayerError(msg["error"].get("message", "Fehler im Player"))
                        return msg.get("result", {})
                raise PlayerError("Der Player antwortet nicht.")
            finally:
                try:
                    ws.close()
                except Exception:  # noqa: BLE001
                    pass

    def call_browser(self, method, params, timeout=5):
        with urlopen("http://127.0.0.1:%d/json/version" % self.port, timeout=2) as r:
            url = json.loads(r.read().decode())["webSocketDebuggerUrl"]
        return self._call(url, method, params, timeout)

    def has_tab(self):
        try:
            t = self._page()
        except Exception:  # noqa: BLE001
            return False
        return bool(t and HOST in t.get("url", ""))

    def eval(self, js, timeout=15):
        """JavaScript im YouTube-Music-Tab ausfuehren; wartet auch auf Promises."""
        t = self._page()
        if not t or HOST not in t.get("url", ""):
            raise PlayerError("NOTAB")
        res = self._call(t["webSocketDebuggerUrl"], "Runtime.evaluate",
                         {"expression": js, "awaitPromise": True, "returnByValue": True,
                          "userGesture": True}, timeout)
        if res.get("exceptionDetails"):
            d = res["exceptionDetails"]
            raise PlayerError((d.get("exception") or {}).get("description") or d.get("text") or "JS-Fehler")
        v = (res.get("result") or {}).get("value")
        return "" if v is None else str(v)

    def navigate(self, url):
        self.start(url)
        t = self._page()
        if not t:
            raise PlayerError("Kein Fenster im Player")
        self._call(t["webSocketDebuggerUrl"], "Page.navigate", {"url": url}, 10)
