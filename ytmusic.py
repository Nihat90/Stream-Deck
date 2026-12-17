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
# Safari zuerst: Dort ist YouTube Music meist schon offen und angemeldet.
BROWSERS = [("Safari", "safari"), ("Google Chrome", "chrome"), ("Brave Browser", "chrome"),
            ("Microsoft Edge", "chrome")]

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


# Ruft die interne YouTube-Music-Schnittstelle (youtubei) im angemeldeten Tab auf, so wie die
# Seite selbst. Anmeldung per SAPISIDHASH aus dem Cookie, also nur im eigenen Browser moeglich.
JS_API = """(function(){
var cfg=window.ytcfg;if(!cfg||!cfg.get)return Promise.reject('YouTube Music ist noch nicht geladen');
var o='https://music.youtube.com',ts=Math.floor(Date.now()/1000);
var m=document.cookie.match(/(?:^|; )(?:SAPISID|__Secure-3PAPISID)=([^;]+)/);
function hex(b){return Array.prototype.map.call(new Uint8Array(b),function(x){return ('0'+x.toString(16)).slice(-2)}).join('')}
var auth=m?crypto.subtle.digest('SHA-1',new TextEncoder().encode(ts+' '+m[1]+' '+o)).then(function(b){return 'SAPISIDHASH '+ts+'_'+hex(b)}):Promise.resolve('');
return auth.then(function(a){
 var h={'Content-Type':'application/json','X-Goog-AuthUser':String(cfg.get('SESSION_INDEX')||0),'X-Origin':o};
 if(a){h.Authorization=a}
 var body=%(body)s;body.context=cfg.get('INNERTUBE_CONTEXT');
 return fetch('/youtubei/v1/%(endpoint)s?prettyPrint=false',{method:'POST',headers:h,body:JSON.stringify(body),credentials:'include'});
}).then(function(r){if(!r.ok)throw 'YouTube Music antwortet mit Fehler '+r.status;return r.text()});
})()"""

# Warteschlange aus der Seite lesen (ohne die doppelten Video-/Audio-Gegenstuecke).
JS_QUEUE = ("(function(){var out=[];var els=document.querySelectorAll('ytmusic-player-queue ytmusic-player-queue-item');"
            "for(var i=0;i<els.length&&out.length<80;i++){var e=els[i];if(e.closest('#counterpart-renderer'))continue;"
            "var t=e.querySelector('.song-title'),b=e.querySelector('.byline'),im=e.querySelector('img');"
            "out.push({title:t?t.textContent.trim():'',artist:b?b.textContent.trim():'',image:im?im.src:'',"
            "current:e.hasAttribute('selected')||e.getAttribute('play-button-state')==='playing'||"
            "e.getAttribute('play-button-state')==='paused'})}return JSON.stringify(out)})()")
JS_QUEUE_PLAY = ("(function(){var n=0,els=document.querySelectorAll('ytmusic-player-queue ytmusic-player-queue-item');"
                 "for(var i=0;i<els.length;i++){var e=els[i];if(e.closest('#counterpart-renderer'))continue;"
                 "if(n===%d){var c=e.querySelector('.song-info')||e;c.click();return 'ok'}n++}return 'missing'})()")


def _walk(node, key, out, skip=("menu",)):
    """Alle Werte unter `key` (rekursiv) sammeln, Kontextmenues auslassen."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in skip:
                continue
            if k == key:
                out.append(v)
            else:
                _walk(v, key, out, skip)
    elif isinstance(node, list):
        for v in node:
            _walk(v, key, out, skip)
    return out


def _first(node, key, skip=("menu",)):
    found = _walk(node, key, [], skip)
    return found[0] if found else None


def _runs(text):
    return "".join(r.get("text", "") for r in (text or {}).get("runs", []))


def _thumb(item):
    th = _first(item, "thumbnails")
    if not th:
        return ""
    url = th[-1].get("url", "")
    return url if url.startswith("https://") else ""


def play_url(item, skip=("menu",)):
    """Abspielbare Adresse fuer ein Element aus der youtubei-Antwort (oder None)."""
    we = _first(item, "watchEndpoint", skip)
    if we and we.get("videoId"):
        q = {"v": we["videoId"]}
        if we.get("playlistId"):
            q["list"] = we["playlistId"]
        return "https://%s/watch?%s" % (HOST, urlencode(q))
    wp = _first(item, "watchPlaylistEndpoint", skip)
    if wp and wp.get("playlistId"):
        return "https://%s/watch?%s" % (HOST, urlencode({"list": wp["playlistId"]}))
    if we and we.get("playlistId"):
        return "https://%s/watch?%s" % (HOST, urlencode({"list": we["playlistId"]}))
    be = _first(item, "browseEndpoint", skip)
    if be and str(be.get("browseId", "")).startswith("VL"):
        return "https://%s/watch?%s" % (HOST, urlencode({"list": be["browseId"][2:]}))
    return None


def parse_items(data, limit=60):
    """Playlists, Alben, Songs usw. aus einer youtubei-Antwort (browse oder search)."""
    out, seen = [], set()
    for kind in ("musicCardShelfRenderer", "musicTwoRowItemRenderer", "musicResponsiveListItemRenderer"):
        for it in _walk(data, kind, []):
            if kind == "musicResponsiveListItemRenderer":
                cols = [_runs(c.get("musicResponsiveListItemFlexColumnRenderer", {}).get("text"))
                        for c in it.get("flexColumns", [])]
                title, sub = (cols[0] if cols else ""), " · ".join(c for c in cols[1:] if c)
            else:
                title, sub = _runs(it.get("title")), _runs(it.get("subtitle"))
            # Beim Top-Ergebnis nicht die darunter gelisteten Songs nehmen
            url = play_url(it, ("menu", "contents") if kind == "musicCardShelfRenderer" else ("menu",))
            if not title or not url or url in seen:
                continue
            seen.add(url)
            out.append({"title": title, "sub": sub, "image": _thumb(it), "url": url,
                        "_order": 0 if kind == "musicCardShelfRenderer" else 1})
    # Top-Ergebnis der Suche zuerst, sonst Reihenfolge der Antwort
    out.sort(key=lambda x: x.pop("_order"))
    return out[:limit]


WEB_REMIX = {"clientName": "WEB_REMIX", "clientVersion": "1.20241211.01.00", "hl": "de", "gl": "DE"}


def search_direct(query, fetch=None):
    """Suche ohne Browser und ohne Anmeldung direkt bei YouTube Music."""
    from urllib.request import Request, urlopen
    q = (query or "").strip()[:200]
    if not q:
        return []
    body = json.dumps({"context": {"client": WEB_REMIX}, "query": q}).encode()
    if fetch:
        data = fetch(body)
    else:
        req = Request("https://music.youtube.com/youtubei/v1/search?prettyPrint=false", data=body,
                      headers={"Content-Type": "application/json", "Origin": "https://music.youtube.com",
                               "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131"})
        with urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
    return parse_items(data)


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


NOTAB_RETRY = 20  # Sekunden, bis nach "kein YouTube-Music-Tab" wieder gesucht wird


class YouTubeMusic:
    def __init__(self, osascript, log=print, app_dirs=None, player=None, player_mode=lambda: "browser"):
        """player: eigener Chrome-Player (player.Player); player_mode() liefert "browser"
        (Standard: den schon geoeffneten Browser steuern, meist Safari) oder "player" (eigenes
        Chrome-Fenster, nur fuer gesperrte Macs noetig). Das alte "auto" zaehlt als "browser"."""
        self.player = player
        self._player_mode = player_mode
        self._osa = osascript
        self._log = log
        self._dirs = app_dirs or ["/Applications", os.path.expanduser("~/Applications")]
        self._installed = None
        self._js_blocked_until = 0.0
        self._notab_until = 0.0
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

    def use_player(self):
        try:
            mode = self._player_mode()
        except Exception:  # noqa: BLE001
            mode = "browser"
        return mode == "player" and self.player is not None and self.player.available()

    def _player_js(self, js, timeout):
        try:
            return self.player.eval(js, timeout=max(timeout, 5))
        except OSError:
            raise NoTab()  # Player laeuft nicht
        except RuntimeError as e:
            if str(e) == "NOTAB":
                raise NoTab()
            raise

    def run_js(self, js, timeout=5):
        """Fuehrt JavaScript im YouTube-Music-Tab aus. Wirft NoTab, wenn keiner offen ist."""
        if self.use_player():
            return self._player_js(js, timeout)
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

    def run_js_async(self, promise_js, timeout=15):
        """JavaScript, das ein Promise liefert: starten, dann das Ergebnis abholen.
        (AppleScript wartet nicht auf Promises, darum in zwei Schritten.)"""
        if self.use_player():
            return self._player_js(promise_js, timeout)  # DevTools wartet selbst auf das Promise
        key = "__sd%d" % int(time.time() * 1000)
        start = ("(function(){window.%s={d:0};Promise.resolve(%s).then("
                 "function(r){window.%s={d:1,v:String(r)}},function(e){window.%s={d:1,e:String(e)}});return 'ok'})()"
                 % (key, promise_js, key, key))
        self.run_js(start)
        poll = ("(function(){var x=window.%s;if(!x||!x.d)return 'WAIT';delete window.%s;"
                "return x.e!==undefined?'ERR:'+x.e:'OK:'+x.v})()" % (key, key))
        end = time.time() + timeout
        while time.time() < end:
            time.sleep(0.3)
            r = self.run_js(poll, timeout=10)
            if r.startswith("OK:"):
                return r[3:]
            if r.startswith("ERR:"):
                raise RuntimeError(r[4:])
        raise RuntimeError("YouTube Music antwortet nicht")

    def api(self, endpoint, body):
        js = JS_API % {"endpoint": endpoint, "body": json.dumps(body)}
        return json.loads(self.run_js_async(js))

    def library(self):
        """Playlists aus der Mediathek (Lieblingssongs zuerst)."""
        items = parse_items(self.api("browse", {"browseId": "FEmusic_liked_playlists"}), limit=100)
        if not any("list=LM" in i["url"] for i in items):
            items.insert(0, {"title": "Mag ich", "sub": "Deine Lieblingssongs", "image": "", "url": DEFAULT_URL})
        return items

    def search(self, query):
        q = (query or "").strip()
        if not q:
            return []
        return parse_items(self.api("search", {"query": q[:200]}))

    def queue(self):
        try:
            return json.loads(self.run_js(JS_QUEUE) or "[]")
        except ValueError:
            return []

    def play_queue(self, index):
        if self.run_js(JS_QUEUE_PLAY % int(index)) != "ok":
            raise RuntimeError("Titel nicht mehr in der Warteschlange")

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

    def _open_new(self, url):
        """Kein YouTube-Music-Tab offen: im Browser oeffnen, der schon laeuft (zuletzt
        genutzter zuerst, sonst Safari vor Chrome). Laeuft keiner, der Standardbrowser."""
        order = self.installed()
        if self._last_browser:
            order = [b for b in order if b[0] == self._last_browser] + \
                    [b for b in order if b[0] != self._last_browser]
        for app, _kind in order:
            try:
                running = self._osa('return (application %s is running) as string' % as_str(app),
                                    timeout=5) == "true"
            except Exception:  # noqa: BLE001
                running = False
            if running:
                subprocess.run(["open", "-a", app, url], check=True, timeout=10)
                self._last_browser = app
                return
        subprocess.run(["open", url], check=True, timeout=10)

    # ------------------------------------------------------------ Aktionen
    def play(self, value):
        url = normalize_url(value)
        self._notab_until = 0.0
        if self.use_player():
            self.player.navigate(url)
        elif not self._navigate_existing(url):
            self._open_new(url)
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
        if time.time() < self._js_blocked_until or time.time() < self._notab_until:
            return None
        try:
            out = self.run_js(JS_STATUS, timeout=4)
        except NoTab:
            # Kein Tab offen: nicht bei jeder Abfrage alle Browser durchsuchen (spart Strom)
            self._notab_until = time.time() + NOTAB_RETRY
            return None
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
