"""YouTube Music im Browser des Mac starten und steuern.

Es gibt keine offizielle YouTube-Music-App fuer macOS. Darum:
- Abspielen: Link (Playlist, Album, Song, Mix) im Browser oeffnen. Ist schon ein
  YouTube-Music-Tab offen, wird er wiederverwendet statt einen neuen zu oeffnen.
- Steuern und Song anzeigen: per AppleScript JavaScript im YouTube-Music-Tab
  ausfuehren (Chrome, Brave, Edge oder Safari). Dafuer muss im Browser
  "JavaScript von Apple Events erlauben" eingeschaltet sein.
- Ohne diese Erlaubnis gehen Play/Pause/Weiter/Zurueck ueber die Medientasten
  des Mac (wie die Tasten F7-F9), die an den gerade spielenden Tab gehen.
"""
import json
import os
import re
import subprocess
import threading
import time
from urllib.parse import parse_qs, urlencode, urlparse

HOST = "music.youtube.com"
# Lieblingssongs ("Mag ich") des angemeldeten Kontos, wenn kein Link angegeben ist.
DEFAULT_URL = "https://music.youtube.com/watch?list=LM"

# (App-Name, Art): Chromium-Browser kennen "execute ... javascript", Safari "do JavaScript".
BROWSERS = [("Google Chrome", "chrome"), ("Brave Browser", "chrome"),
            ("Microsoft Edge", "chrome"), ("Safari", "safari")]

JS_ERROR_HINT = ("JavaScript von Apple Events ist im Browser aus. Chrome: Darstellung > Entwickler > "
                 "JavaScript von Apple Events erlauben. Safari: Einstellungen > Erweitert > "
                 "Funktionen fuer Webentwickler zeigen, dann Entwickler > JavaScript von Apple Events erlauben.")

# Liefert den Zustand des Players als JSON (oder "" wenn noch nichts geladen ist).
JS_STATUS = ("(function(){var v=document.querySelector('video');"
             "var m=navigator.mediaSession&&navigator.mediaSession.metadata;"
             "if(!v||!m||!m.title)return '';var a='';"
             "if(m.artwork&&m.artwork.length){a=m.artwork[m.artwork.length-1].src}"
             "return JSON.stringify({playing:!v.paused,title:m.title,artist:m.artist||'',"
             "pos:Math.floor(v.currentTime||0),len:Math.floor(v.duration||0),art:a})})()")

# Startet die Wiedergabe, falls der Browser das automatische Abspielen blockiert hat.
JS_ENSURE_PLAY = ("(function(){var v=document.querySelector('video');if(!v)return 'wait';"
                  "if(!v.paused)return 'playing';if(v.readyState<2)return 'wait';"
                  "var b=document.querySelector('ytmusic-player-bar #play-pause-button');"
                  "if(b){b.click()}else{v.play()}return 'clicked'})()")

JS_CONTROL = {
    "playpause": ("(function(){var v=document.querySelector('video');"
                  "var b=document.querySelector('ytmusic-player-bar #play-pause-button');"
                  "var was=v?v.paused:true;if(b){b.click()}else if(v){if(v.paused){v.play()}else{v.pause()}}"
                  "return was?'resume':'pause'})()"),
    "pause": ("(function(){var v=document.querySelector('video');"
              "if(v&&!v.paused){v.pause()}return 'ok'})()"),
    "next": ("(function(){var b=document.querySelector('ytmusic-player-bar .next-button');"
             "if(!b)return 'nobutton';b.click();return 'ok'})()"),
    "previous": ("(function(){var b=document.querySelector('ytmusic-player-bar .previous-button');"
                 "if(!b)return 'nobutton';b.click();return 'ok'})()"),
}
JS_PAUSED = "(function(){var v=document.querySelector('video');return v&&!v.paused?'playing':'paused'})()"

# Medientasten (NX_KEYTYPE_PLAY=16, NEXT=17, PREVIOUS=18) per JavaScript for Automation.
MEDIA_KEYS = {"playpause": 16, "next": 17, "previous": 18}
JXA_MEDIA_KEY = """
ObjC.import('Cocoa');
ObjC.import('CoreGraphics');
[0xa, 0xb].forEach(function (f) {
  var e = $.NSEvent.otherEventWithTypeLocationModifierFlagsTimestampWindowNumberContextSubtypeData1Data2(
    14, $.NSMakePoint(0, 0), f << 8, 0, 0, null, 8, (%d << 16) | (f << 8), -1);
  $.CGEventPost(0, e.CGEvent);
  delay(0.05);
});
"""


class NoTab(Exception):
    """Kein YouTube-Music-Tab offen."""


def as_str(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def normalize_url(value):
    """Macht aus Links, Playlist-IDs oder nichts eine abspielbare music.youtube.com-Adresse.

    - leer                                -> Lieblingssongs (watch?list=LM)
    - PL..., RD..., OLAK5uy_..., VL...    -> watch?list=ID
    - music.youtube.com/playlist?list=X   -> watch?list=X (startet direkt statt nur die Liste zu zeigen)
    - youtube.com/watch?v=..&list=..      -> gleiche Parameter auf music.youtube.com
    - youtu.be/ID                         -> watch?v=ID
    - music.youtube.com/browse/... usw.   -> unveraendert (oeffnet nur die Seite)
    """
    v = (value or "").strip()
    if not v:
        return DEFAULT_URL
    if re.match(r"^(PL|RD|OLAK5uy_|VL|LM$|UU|FL)[A-Za-z0-9_-]*$", v):
        lid = v[2:] if v.startswith("VL") else v
        return "https://%s/watch?%s" % (HOST, urlencode({"list": lid}))
    if "://" not in v:
        v = "https://" + v
    u = urlparse(v)
    host = (u.hostname or "").lower()
    q = parse_qs(u.query)
    keep = {}
    if host == "youtu.be":
        keep["v"] = u.path.strip("/")
        if q.get("list"):
            keep["list"] = q["list"][0]
        return "https://%s/watch?%s" % (HOST, urlencode(keep))
    if not (host == "youtube.com" or host.endswith(".youtube.com")):
        raise ValueError("YouTube-Music-Link erwartet, z. B. https://music.youtube.com/playlist?list=…")
    if u.path in ("/watch", "/playlist"):
        for k in ("v", "list"):
            if q.get(k):
                keep[k] = q[k][0]
        if not keep:
            return DEFAULT_URL
        return "https://%s/watch?%s" % (HOST, urlencode(keep))
    return "https://%s%s%s" % (HOST, u.path or "/", ("?" + u.query) if u.query else "")


class YouTubeMusic:
    def __init__(self, osascript, log=print, app_dirs=None):
        self._osa = osascript
        self._log = log
        self._dirs = app_dirs or ["/Applications", os.path.expanduser("~/Applications")]
        self._installed = None
        self._js_blocked_until = 0.0
        self._last_browser = None

    # ------------------------------------------------------------ Browser
    def installed(self):
        if self._installed is None:
            self._installed = [b for b in BROWSERS
                               if any(os.path.isdir(os.path.join(d, b[0] + ".app")) for d in self._dirs)
                               or b[0] == "Safari"]
        return self._installed

    def _tab_script(self, app, kind, body):
        """AppleScript, das den ersten YouTube-Music-Tab sucht und darin `body` ausfuehrt.
        In body steht `t` fuer den Tab. Startet den Browser nicht, wenn er nicht laeuft."""
        return ('if application %s is running then\n'
                '  tell application %s\n'
                '    repeat with w in windows\n'
                '      repeat with t in tabs of w\n'
                '        set u to ""\n'
                '        try\n'
                '          set u to (URL of t) as string\n'
                '        end try\n'
                '        if u starts with "https://%s" then\n'
                '          %s\n'
                '        end if\n'
                '      end repeat\n'
                '    end repeat\n'
                '  end tell\n'
                'end if\n'
                'return "NOTAB"') % (as_str(app), as_str(app), HOST, body)

    def _js_body(self, kind, js):
        if kind == "chrome":
            return "return (execute t javascript %s) as string" % as_str(js)
        return "return (do JavaScript %s in t) as string" % as_str(js)

    def run_js(self, js, timeout=5):
        """Fuehrt JavaScript im YouTube-Music-Tab aus. Wirft NoTab, wenn keiner offen ist."""
        if time.time() < self._js_blocked_until:
            raise RuntimeError(JS_ERROR_HINT)
        order = self.installed()
        if self._last_browser:
            order = [b for b in order if b[0] == self._last_browser] + \
                    [b for b in order if b[0] != self._last_browser]
        for app, kind in order:
            try:
                out = self._osa(self._tab_script(app, kind, self._js_body(kind, js)), timeout=timeout)
            except RuntimeError as e:
                msg = str(e)
                if "JavaScript" in msg or "Apple Events" in msg or "Apple-Events" in msg:
                    # Nicht alle 2 Sekunden erneut versuchen, das spart Rechenzeit.
                    self._js_blocked_until = time.time() + 30
                    self._last_browser = app
                    raise RuntimeError(JS_ERROR_HINT)
                raise
            if out != "NOTAB":
                self._last_browser = app
                return out
        raise NoTab()

    def _navigate_existing(self, url):
        for app, kind in self.installed():
            body = "set URL of t to %s\n          return \"OK\"" % as_str(url)
            try:
                if self._osa(self._tab_script(app, kind, body), timeout=5) == "OK":
                    self._last_browser = app
                    return True
            except RuntimeError:
                continue
        return False

    # ------------------------------------------------------------ Aktionen
    def play(self, value):
        url = normalize_url(value)
        if not self._navigate_existing(url):
            subprocess.run(["open", url], check=True, timeout=10)
        threading.Thread(target=self._ensure_playing, daemon=True).start()
        return url

    def _ensure_playing(self):
        """Wartet, bis die Seite geladen ist, und drueckt notfalls selbst auf Play."""
        time.sleep(3)
        clicks = 0
        for _ in range(15):
            try:
                r = self.run_js(JS_ENSURE_PLAY)
            except NoTab:
                r = "wait"
            except Exception as e:  # noqa: BLE001 - JS aus: Browser-Autoplay muss reichen
                self._log("YouTube Music:", e)
                return
            if r == "playing":
                return
            if r == "clicked":
                clicks += 1
                if clicks >= 3:
                    self._log("YouTube Music: Browser blockiert automatisches Abspielen")
                    return
            time.sleep(1)

    def control(self, cmd):
        if cmd not in JS_CONTROL:
            raise ValueError("YouTube Music: playpause, next, previous oder pause")
        try:
            r = self.run_js(JS_CONTROL[cmd])
        except NoTab:
            if cmd == "pause":
                return
            raise RuntimeError("Kein YouTube-Music-Tab offen")
        except RuntimeError:
            if cmd == "pause":
                return
            media_key(self._osa_jxa, cmd)  # Rueckfall: Medientaste
            return
        if r == "nobutton" or (cmd == "playpause" and r == "resume" and self._still_paused()):
            media_key(self._osa_jxa, cmd)

    def _still_paused(self):
        time.sleep(0.8)
        try:
            return self.run_js(JS_PAUSED) == "paused"
        except Exception:  # noqa: BLE001
            return False

    def _osa_jxa(self, script):
        r = subprocess.run(["osascript", "-l", "JavaScript", "-e", script],
                           capture_output=True, text=True, timeout=5)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "Medientaste fehlgeschlagen")

    def pause_quietly(self):
        try:
            self.control("pause")
        except Exception:  # noqa: BLE001
            pass

    def status(self):
        """Song-Infos aus dem Tab oder None (kein Tab, nichts geladen, JS aus)."""
        if time.time() < self._js_blocked_until:
            return None
        try:
            out = self.run_js(JS_STATUS, timeout=4)
        except Exception:  # noqa: BLE001
            return None
        if not out:
            return None
        try:
            d = json.loads(out)
        except ValueError:
            return None
        art = d.get("art") or ""
        return {"playing": bool(d.get("playing")), "title": d.get("title") or "",
                "artist": d.get("artist") or "", "pos": int(d.get("pos") or 0),
                "len": int(d.get("len") or 0), "art": art if art.startswith("https://") else ""}


def media_key(run_jxa, cmd):
    run_jxa(JXA_MEDIA_KEY % MEDIA_KEYS[cmd])
